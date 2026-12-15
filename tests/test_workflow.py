import json

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.database import migrate
from test_documents import BODY, upload


SETTINGS = {"contract_type": "sale", "parties": ["采购方", "供货方"], "stance": "neutral"}


def confirm(client, name="任务.txt"):
    document = upload(client, name, BODY.encode()).json()
    url = f'/api/documents/{document["id"]}/confirmation'
    response = client.put(url, json=SETTINGS)
    assert response.status_code == 200, response.text
    return f'/api/reviews/{response.json()["id"]}/workflow', url


def events(response):
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    return [
        (int(record.splitlines()[0][4:]), json.loads(record.splitlines()[-1][6:]))
        for record in response.text.split("\n\n") if record.startswith("id: ")
    ]


def test_workflow_replays_real_progress_and_snapshot_after_restart(tmp_path):
    db = tmp_path / "workflow.sqlite3"
    migrate(db)
    with TestClient(create_app(db), base_url="http://127.0.0.1") as client:
        url, confirmation = confirm(client)
        stream = events(client.get(f"{url}/events"))
        assert client.put(confirmation, json=SETTINGS).status_code == 200
        assert events(client.get(f"{url}/events")) == stream
        assert [seq for seq, _ in stream] == list(range(1, len(stream) + 1))
        assert stream[0][1]["status"] == "queued"
        assert any(snapshot["nodes"]["document"]["status"] == "running" for _, snapshot in stream)
        latest = client.get(url).json()
        assert stream[-1] == (latest["sequence"], latest)
        assert latest["status"] == "partial"
        assert latest["result_available"]
        assert latest["completed"] == 4
        assert latest["nodes"]["document"]["summary"].startswith("已校验")
        assert latest["nodes"]["document"]["elapsed_ms"] >= 0
        assert latest["nodes"]["result"]["status"] == "completed"
        assert latest["nodes"]["rules"]["status"] == "completed"
        for name in ("elements", "semantics", "retrieval", "verification"):
            assert latest["nodes"][name]["status"] == "skipped"
            assert latest["nodes"][name]["elapsed_ms"] is None
        assert BODY not in json.dumps(stream, ensure_ascii=False)

    with TestClient(create_app(db), base_url="http://127.0.0.1") as restarted:
        assert restarted.get(url).json() == latest
        assert events(restarted.get(f"{url}/events", headers={"Last-Event-ID": "2"})) == stream[2:]


def test_timeout_failure_and_retry_are_bounded(tmp_path):
    import sys

    def command(_database, _review_id, _node):
        return [sys.executable, "-c", "import time; time.sleep(30)"]

    db = tmp_path / "timeout.sqlite3"
    migrate(db)
    with TestClient(create_app(db, workflow_command=command, workflow_timeout=0.25),
                    base_url="http://127.0.0.1") as client:
        url, _ = confirm(client)
        stream = events(client.get(f"{url}/events"))
        assert stream[-1][1]["status"] == "failed"
        assert "超时" in stream[-1][1]["nodes"]["document"]["summary"]
        assert stream[-1][1]["nodes"]["result"]["status"] == "waiting"
        assert not stream[-1][1]["result_available"]
        for attempt in (2, 3):
            previous = stream[-1][0]
            assert client.put(f"{url}/retries/{attempt}").status_code == 200
            assert client.put(f"{url}/retries/{attempt}").status_code == 200
            stream = events(client.get(f"{url}/events", headers={"Last-Event-ID": str(previous)}))
            assert stream[0][1]["status"] == "queued"
            assert len([snapshot for _, snapshot in stream if snapshot["status"] == "queued"]) == 1
            assert stream[-1][1]["attempt"] == attempt
            assert stream[-1][1]["status"] == "failed"
        assert not stream[-1][1]["retryable"]
        assert client.put(f"{url}/retries/4").status_code == 409


def test_retry_preserves_completed_steps_and_returns_local_result(tmp_path):
    import sys

    from backend.workflow import step_command

    fail_once = True

    def command(database, review_id, node):
        nonlocal fail_once
        if node == "result" and fail_once:
            fail_once = False
            return [sys.executable, "-c", "raise SystemExit(1)"]
        return step_command(database, review_id, node)

    db = tmp_path / "failure.sqlite3"
    migrate(db)
    with TestClient(create_app(db, workflow_command=command), base_url="http://127.0.0.1") as client:
        url, _ = confirm(client)
        failed = events(client.get(f"{url}/events"))[-1][1]
        assert failed["status"] == "failed"
        assert failed["completed"] == 3
        assert failed["nodes"]["document"]["status"] == "completed"
        assert failed["result_available"]
        assert failed["nodes"]["result"]["status"] == "failed"
        assert client.put(f"{url}/retries/2").status_code == 200
        stream = events(client.get(f"{url}/events", headers={"Last-Event-ID": str(failed["sequence"])}))
        assert all(snapshot["nodes"]["document"] == failed["nodes"]["document"] for _, snapshot in stream)
        assert stream[-1][1]["status"] == "partial"
        assert stream[-1][1]["result_available"]
        replay = client.get(f"{url}/events")
        assert any(snapshot["status"] == "failed" for _, snapshot in events(replay))
        assert replay.text.count("event: settled\n") == 1
        assert replay.text.endswith("event: settled\ndata: {}\n\n")


def test_cancel_releases_queue_and_queue_full_confirmation_is_retryable(tmp_path):
    import sys
    from threading import Event

    from backend.workflow import step_command

    active = Event()

    def command(database, review_id, node):
        if not active.is_set():
            active.set()
            return [sys.executable, "-c", "import time; time.sleep(30)"]
        return step_command(database, review_id, node)

    db = tmp_path / "queue.sqlite3"
    migrate(db)
    with TestClient(create_app(db, workflow_command=command), base_url="http://127.0.0.1") as client:
        running, _ = confirm(client)
        assert active.wait(5)
        queued = [confirm(client, f"排队{index}.txt")[0] for index in range(8)]
        document = upload(client, "超过队列.txt", BODY.encode()).json()
        confirmation = f'/api/documents/{document["id"]}/confirmation'
        assert client.put(confirmation, json=SETTINGS).status_code == 503
        assert client.get("/api/reviews").json()["total"] == 9
        assert client.put(f"{queued[-1]}/cancel").json()["status"] == "cancelled"
        assert client.put(confirmation, json=SETTINGS).status_code == 200
        for url in queued[1:-1]:
            assert client.put(f"{url}/cancel").json()["status"] == "cancelled"
        accepted = f'/api/reviews/{document["id"]}/workflow'
        assert client.put(f"{accepted}/cancel").json()["status"] == "cancelled"
        assert client.put(f"{running}/cancel").json()["status"] in ("cancelling", "cancelled")
        result = events(client.get(f"{running}/events"))[-1][1]
        assert result["status"] == "cancelled"
        assert result["nodes"]["document"]["status"] == "cancelled"
        assert result["nodes"]["result"]["status"] == "skipped"
        assert client.put(f"{running}/cancel").json() == result
        assert events(client.get(f"{queued[0]}/events"))[-1][1]["status"] == "partial"


def test_rerun_has_independent_workflow_and_delete_clears_events(tmp_path):
    from uuid import uuid4

    db = tmp_path / "rerun.sqlite3"
    migrate(db)
    with TestClient(create_app(db), base_url="http://127.0.0.1") as client:
        source, _ = confirm(client)
        original = source.rsplit("/", 1)[0]
        old_result = events(client.get(f"{source}/events"))
        assert old_result[-1][1]["result_available"]
        review_id = uuid4()
        rerun = f"{original}/reruns/{review_id}"
        assert client.put(rerun, json=SETTINGS | {"stance": "party_b"}).status_code == 200
        job = f"/api/reviews/{review_id}/workflow"
        stream = events(client.get(f"{job}/events"))
        assert client.put(rerun, json=SETTINGS).status_code == 200
        assert events(client.get(f"{job}/events")) == stream
        assert client.delete(f"/api/reviews/{review_id}").status_code == 200
        assert client.get(job).status_code == 404
        assert client.get(f"{job}/events").status_code == 404
        assert events(client.get(f"{source}/events")) == old_result



def test_running_task_can_retry_after_service_shutdown(tmp_path):
    import sys
    from threading import Event

    launched = Event()

    def command(_database, _review_id, _node):
        launched.set()
        return [sys.executable, "-c", "import time; time.sleep(30)"]

    db = tmp_path / "shutdown.sqlite3"
    migrate(db)
    with TestClient(create_app(db, workflow_command=command), base_url="http://127.0.0.1") as client:
        url, _ = confirm(client)
        assert launched.wait(5)

    with TestClient(create_app(db), base_url="http://127.0.0.1") as restarted:
        interrupted = restarted.get(url).json()
        assert interrupted["status"] == "failed"
        assert interrupted["nodes"]["document"]["status"] == "failed"
        assert restarted.put(f"{url}/retries/2").status_code == 200
        assert events(restarted.get(f"{url}/events"))[-1][1]["status"] == "partial"


def test_second_service_cannot_recover_an_active_worker_job(tmp_path):
    import sys
    from threading import Event

    import pytest

    started = Event()

    def command(_database, _review_id, _node):
        started.set()
        return [sys.executable, "-c", "import time; time.sleep(30)"]

    database = tmp_path / "shared.sqlite3"
    migrate(database)
    with TestClient(create_app(database, workflow_command=command), base_url="http://127.0.0.1") as active:
        url, _ = confirm(active)
        assert started.wait(5)
        with pytest.raises(RuntimeError, match="本机审查服务"):
            with TestClient(create_app(database), base_url="http://127.0.0.1"):
                pass
        assert active.get(url).json()["status"] == "running"
    with TestClient(create_app(database), base_url="http://127.0.0.1") as restarted:
        assert restarted.get(url).json()["status"] == "failed"

def test_retry_resumes_old_skipped_rule_step_and_keeps_queue_running(tmp_path):
    from sqlite3 import connect
    from time import monotonic, sleep

    database = tmp_path / "legacy.sqlite"
    migrate(database)
    client = TestClient(create_app(database), base_url="http://127.0.0.1")
    waiting, _ = confirm(client, "升级前融合待执行.txt")
    skipped, _ = confirm(client, "升级前融合已跳过.txt")
    terminal, _ = confirm(client, "升级前已结束.txt")
    records = [(url, client.get(url).json(), merge, status) for url, merge, status in
               ((waiting, "waiting", "failed"), (skipped, "skipped", "failed"), (terminal, "skipped", "partial"))]

    with connect(database) as connection:
        for url, snapshot, merge, status in records:
            snapshot.update(sequence=2, status=status, completed=1, retryable=status == "failed",
                            result_available=True)
            snapshot["nodes"]["document"].update(status="completed", summary="已校验旧任务原文。")
            for step in ("elements", "rules", "semantics"):
                snapshot["nodes"][step].update(status="skipped", summary="旧版本尚未接入。")
            snapshot["nodes"]["merge"].update(status=merge)
            review_id = url.split("/")[-2]
            connection.execute("UPDATE review_workflows SET status = ?, snapshot = ? WHERE review_id = ?",
                               (status, json.dumps(snapshot), review_id))
            connection.execute("INSERT INTO review_workflow_events (review_id, sequence, snapshot) VALUES (?, ?, ?)",
                               (review_id, 2, json.dumps(snapshot)))

    with TestClient(create_app(database, migrate_schema=True), base_url="http://127.0.0.1") as client:
        historical = client.get(terminal).json()
        assert historical["nodes"]["rules"]["status"] == "skipped"
        for url in (waiting, skipped):
            assert client.put(f"{url}/retries/2").status_code == 200
        newcomer, _ = confirm(client, "升级后新任务.txt")
        for url in (waiting, skipped, newcomer):
            expires = monotonic() + 60
            snapshot = client.get(url).json()
            while snapshot["status"] in {"queued", "running"} and monotonic() < expires:
                sleep(0.05)
                snapshot = client.get(url).json()
            assert snapshot["status"] == "partial", snapshot
            assert snapshot["nodes"]["rules"]["status"] == "completed"
            assert snapshot["nodes"]["merge"]["status"] == "completed"
            assert client.get(url.rsplit("/", 1)[0] + "/risks").json()["status"] == "available"
        assert client.get(terminal).json() == historical
        assert events(client.get(waiting + "/events"))[1][1]["nodes"]["rules"]["status"] == "skipped"

def test_unreadable_model_lock_does_not_stall_local_review_queue(tmp_path, monkeypatch):
    from pathlib import Path
    from time import monotonic, sleep

    from contract_nlp.inference import runtime_lock_path

    lock_path = runtime_lock_path(tmp_path)
    exists = Path.exists

    def unreadable(path):
        if path == lock_path:
            raise PermissionError("模型锁当前不可读")
        return exists(path)

    monkeypatch.setattr(Path, "exists", unreadable)
    with TestClient(create_app(tmp_path / "queue.sqlite", artifact_root=tmp_path, migrate_schema=True),
                    base_url="http://127.0.0.1") as client:
        for name in ("模型锁不可读.txt", "队列继续.txt"):
            url, _ = confirm(client, name)
            expires = monotonic() + 60
            snapshot = client.get(url).json()
            while snapshot["status"] in {"queued", "running"} and monotonic() < expires:
                sleep(0.05)
                snapshot = client.get(url).json()
            assert snapshot["status"] == "partial"
            assert snapshot["nodes"]["elements"]["status"] == "skipped"
            assert snapshot["nodes"]["rules"]["status"] == "completed"
