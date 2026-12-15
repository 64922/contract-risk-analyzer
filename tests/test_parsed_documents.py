"""通过本机文档 API 验证解析、定位与原件保留。"""

from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.database import migrate
from document_fixtures import sample_docx, sample_pdf
from test_documents import upload


SETTINGS = {"contract_type": "sale", "parties": ["测试采购方", "测试供货方"], "stance": "neutral"}


def test_txt_normalizes_offsets_and_keeps_repeated_evidence(tmp_path: Path):
    db = tmp_path / "contract.sqlite3"
    migrate(db)
    body = "第一条 标的\r\n" + "设" * 2050 + "Ａ款\r\n下一段" + "备" * 2050 + "Ａ款"
    with TestClient(create_app(db), base_url="http://127.0.0.1") as client:
        response = upload(client, "设备买卖.txt", body.encode("utf-8-sig"))
        assert response.status_code == 201
        data = response.json()
        assert data["body"] == body
        parsed = data["parsed"]
        assert parsed["normalized_text"].startswith("第一条 标的\n")
        assert parsed["normalized_text"].count("A款") == 2
        spans = [span["original"] for span in parsed["segments"]]
        assert [body[start:end] for start, end in spans] == body.splitlines()
        assert parsed["segments"][1]["chapter"] == "第一条 标的"

        chunks = parsed["chunks"]
        normalized = parsed["normalized_text"]
        owned = [segment for chunk in chunks if (segment := chunk["owned"])]
        assert "".join(normalized[s:e] for s, e in owned) == normalized
        assert chunks[1]["normalized"][0] < chunks[0]["normalized"][1]
        assert any("A款\n下一段" in normalized[s:e] for s, e in (c["normalized"] for c in chunks))
        for chunk in chunks:
            ns, ne = chunk["normalized"]
            os, oe = chunk["original"]
            assert body[os:oe].replace("\r\n", "\n").replace("Ａ", "A") == normalized[ns:ne]

        key = data["id"]
        assert client.put(f"/api/documents/{key}/confirmation", json=SETTINGS).status_code == 200
    with TestClient(create_app(db), base_url="http://127.0.0.1") as restarted:
        assert restarted.get(f"/api/reviews/{key}").json()["parsed"] == parsed


def test_reconciles_evidence_visible_only_in_neighboring_chunk(tmp_path):
    from backend.document_structure import reconcile_chunk_spans

    database = tmp_path / "evidence.sqlite3"
    migrate(database)
    evidence = "乙方" + "交" * 249 + "设备"
    body = "合同\r\n" + "甲" * 2044 + evidence + "完"
    with TestClient(create_app(database), base_url="http://127.0.0.1") as client:
        parsed = upload(client, "证据.txt", body.encode()).json()["parsed"]
    # [2047, 2300) 从左侧窗口的核心区开始，完整证据只出现在右窗。
    assert parsed["chunks"][0]["normalized"][1] < 2300
    right_start = parsed["chunks"][1]["normalized"][0]
    spans = reconcile_chunk_spans(parsed, [
        (1, 2047 - right_start, 2300 - right_start),
        (0, 2047, 2049),
        (1, 2047 - right_start, 2049 - right_start),
    ])
    assert spans == [(2048, 2050), (2048, 2301)]
    assert [body[start:end] for start, end in spans] == ["乙方", evidence]


def test_docx_keeps_heading_paragraph_order_table_and_original(tmp_path):
    db = tmp_path / "contract.sqlite3"
    migrate(db)
    original = sample_docx()
    with TestClient(create_app(db), base_url="http://127.0.0.1") as client:
        response = upload(client, "买卖.docx", original)
        assert response.status_code == 201, response.json()
        data = response.json()
        assert data["body"].count("到货验收") == 2
        parsed = data["parsed"]
        assert "跨段前\n跨段后" in parsed["normalized_text"]
        assert [segment["paragraph"] for segment in parsed["segments"]] == [1, 2, 3, 4, 5, 6]
        table = parsed["segments"][4]
        assert table["chapter"] == "交货约定"
        assert table["kind"] == "table"
        start, end = table["original"]
        assert data["body"][start:end] == "设备 | 十台"
        path = f"/api/documents/{data['id']}"
        assert client.get(path + "/original").content == original
        assert client.put(path + "/confirmation", json=SETTINGS).status_code == 200
    with TestClient(create_app(db), base_url="http://127.0.0.1") as restarted:
        raw = restarted.get(path + "/original")
        assert raw.content == original
        assert raw.headers["Content-Disposition"].startswith("attachment;")


def test_pdf_extracts_table_and_reopens_original(tmp_path):
    db = tmp_path / "contract.sqlite3"
    migrate(db)
    original = sample_pdf()
    with TestClient(create_app(db), base_url="http://127.0.0.1") as client:
        response = upload(client, "买卖.pdf", original)
        assert response.status_code == 201, response.json()
        data = response.json()
        assert data["body"].count("Accept delivery") == 2
        assert "delivery\nAccept" in data["parsed"]["normalized_text"]
        assert {segment["page"] for segment in data["parsed"]["segments"]} == {1}
        table, = [segment for segment in data["parsed"]["segments"] if segment["kind"] == "table"]
        start, end = table["original"]
        assert data["body"][start:end] == "Device | Ten units"
        assert data["body"].count("Device") == 1
        path = f"/api/documents/{data['id']}"
        assert client.put(path + "/confirmation", json=SETTINGS).status_code == 200
    with TestClient(create_app(db), base_url="http://127.0.0.1") as restarted:
        raw = restarted.get(path + "/original")
        assert raw.content == original
        assert raw.headers["Content-Type"] == "application/pdf"
        assert raw.headers["Content-Disposition"].startswith("inline;")


def test_disguised_and_blank_files_offer_retry(tmp_path):
    db = tmp_path / "contract.sqlite3"
    migrate(db)
    with TestClient(create_app(db), base_url="http://127.0.0.1") as client:
        for filename, data, reason in [
            ("伪装.docx", sample_pdf(), "文件内容"),
            ("伪装.pdf", sample_docx(), "文件内容"),
            ("空白.pdf", sample_pdf(empty=True), "扫描件"),
            ("扫描.pdf", sample_pdf(scan=True), "扫描件"),
            ("加密.pdf", sample_pdf(encrypted=True), "加密"),
            ("加密.docx", bytes.fromhex("d0cf11e0a1b11ae1"), "加密"),
        ]:
            response = upload(client, filename, data)
            assert response.status_code == 422
            error = response.json()["detail"]
            assert reason in error["message"] and error["retryable"] and error["trace_id"]
        oversize = upload(client, "过大.pdf", b" " * (8 * 1024 * 1024 + 1))
        assert oversize.status_code == 413 and oversize.json()["detail"]["retryable"]
        assert client.get("/api/reviews").json() == {"total": 0, "recent": [], "pending_count": None, "high_count": None}
        assert upload(client, "可重试.pdf", sample_pdf()).status_code == 201


def test_upgrade_keeps_existing_txt_and_original(tmp_path):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text
    from backend.database import connect

    db = tmp_path / "contract.sqlite3"
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "backend/migrations"))
    engine = connect(db)
    key = str(uuid4())
    body = "设备合同\r\n第一条 保留旧库。"
    original = body.encode("gb18030")
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, "0001_contract_import")
        conn.execute(text("INSERT INTO documents VALUES (:id,'旧版.txt',:original,:body)"),
                     {"id": key, "original": original, "body": body})
        conn.execute(text("INSERT INTO reviews VALUES (:id,:id,'sale','甲','乙','neutral','2026-01-01T00:00:00Z')"),
                     {"id": key})
    engine.dispose()
    migrate(db)
    with TestClient(create_app(db), base_url="http://127.0.0.1") as client:
        assert client.get(f"/api/reviews/{key}").json()["parsed"]["normalized_text"] == "设备合同\n第一条 保留旧库。"
        assert client.get(f"/api/documents/{key}/original").content == original


def test_docx_keeps_nested_table_text_in_order(tmp_path):
    from io import BytesIO

    from docx import Document

    document = Document()
    cell = document.add_table(rows=1, cols=1).cell(0, 0)
    cell.text = "嵌套前"
    cell.add_table(rows=1, cols=1).cell(0, 0).text = "嵌套设备及金额"
    cell.paragraphs[-1].text = "嵌套后"
    source = BytesIO()
    document.save(source)

    database = tmp_path / "nested.sqlite3"
    migrate(database)
    with TestClient(create_app(database), base_url="http://127.0.0.1") as client:
        result = upload(client, "嵌套表格.docx", source.getvalue())
        assert result.status_code == 201
        assert result.json()["body"] == "嵌套前\n嵌套设备及金额\n嵌套后"
