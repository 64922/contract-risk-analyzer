"""通过真实本机服务与 Edge 核对系统设置、运行状态和重启持久化。"""
from argparse import ArgumentParser
import json
from pathlib import Path
import sys
from tempfile import mkdtemp
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

from desktop_import import ROOT, service

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.database import connect, migrate  # noqa: E402
from backend.models import Document, Review, Workflow  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402


REVIEW_ID = "00000000-0000-4000-8000-0000000000a1"
SNAPSHOT = {
    "sequence": 1, "attempt": 1, "result_available": True, "status": "completed",
    "completed": 8, "nodes": {},
}
SERVER_ENV = {"DEEPSEEK_API_KEY": "", "DEEPSEEK_PRICING_VERIFIED_AT": ""}


def fetch_json(url: str):
    with urlopen(url, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def seed_history(storage: Path):
    database = storage / "runtime" / "contracts.sqlite3"
    database.parent.mkdir(parents=True, exist_ok=True)
    migrate(database)
    engine = connect(database)
    try:
        with Session(engine) as db:
            db.add(Document(
                id=REVIEW_ID, filename="历史合同.txt", original="历史合同正文".encode(),
                body="历史合同正文", parsed=None,
            ))
            db.add(Review(
                id=REVIEW_ID, document_id=REVIEW_ID, contract_type="sale",
                party_a="采购方", party_b="供货方", stance="neutral",
                created_at="2026-12-15T08:00:00.000+00:00", cloud_enabled=True,
                risk_level="medium", risk_count=2, risk_coverage="reduced",
                score=16, pending_count=2,
            ))
            db.add(Workflow(
                review_id=REVIEW_ID, status="completed",
                queued_at="2026-12-15T08:00:00.000+00:00", snapshot=SNAPSHOT,
            ))
            db.commit()
    finally:
        engine.dispose()


def screenshots(page, output: Path, name: str):
    for width, height in ((1280, 720), (1366, 768), (1920, 1080)):
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(120)
        assert page.evaluate("document.documentElement.scrollWidth") <= width
        page.screenshot(path=output / f"settings-{name}-{width}.png", full_page=True)


def run(storage: Path, artifact_root: Path | None):
    seed_history(storage)
    with sync_playwright() as pw, pw.chromium.launch(channel="msedge", headless=True) as browser:
        with service(storage, artifact_root, env=SERVER_ENV) as url:
            expected_status = fetch_json(url + "/api/system/status")
            archive_before = fetch_json(url + "/api/archive")
            assert len(archive_before) == 1 and archive_before[0]["cloud_enabled"] is True
            settings_before = fetch_json(url + "/api/settings")
            assert settings_before["cloud_enhancement_default"] is False
            assert settings_before["source"] == "default"

            page = browser.new_page(viewport={"width": 1366, "height": 768})
            page.set_default_timeout(20_000)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route(
                "**/api/system/status",
                lambda route: route.fulfill(status=503, json={"detail": {
                    "message": "本机状态暂时不可用，请重试。", "retryable": True, "trace_id": "test",
                }}),
                times=1,
            )
            page.goto(url)
            page.get_by_role("button", name="设置", exact=True).click()
            expect(page.get_by_role("heading", name="系统设置")).to_be_visible()
            expect(page.get_by_role("alert")).to_contain_text("本机状态暂时不可用，请重试。")
            page.get_by_role("button", name="重试", exact=True).click()
            gpu = expected_status["gpu"]
            expect(page.get_by_text(gpu["source"], exact=False)).to_be_visible()
            if gpu["status"] == "available":
                expect(page.get_by_text(gpu["device"], exact=False)).to_be_visible()
                expect(page.get_by_text(f"CUDA {gpu['cuda_version']}", exact=False)).to_be_visible()
            else:
                expect(page.get_by_text(gpu["reason"], exact=False)).to_be_visible()
            model_rows = page.locator(".bar.record")
            expect(model_rows).to_have_count(len(expected_status["models"]))
            for index, model in enumerate(expected_status["models"]):
                row = model_rows.nth(index)
                expect(row).to_contain_text(model["name"])
                expect(row).to_be_visible()
                if not model["available"]:
                    expect(row).to_contain_text("不可用")
                elif model["loaded"]:
                    expect(row).to_contain_text("已加载")
                else:
                    expect(row).to_contain_text("已就绪 · 尚未加载")
            expect(page.get_by_text("模型状态来源", exact=False)).to_be_visible()
            screenshots(page, storage, "models")

            page.get_by_role("button", name="云端与隐私", exact=True).click()
            checkbox = page.get_by_role("checkbox", name="默认启用云端增强")
            expect(checkbox).not_to_be_checked()
            expect(page.get_by_text("默认关闭，历史审查记录不受影响", exact=False)).to_be_visible()
            with page.expect_response(
                lambda response: response.url.endswith("/api/settings") and response.request.method == "PUT"
            ) as saved:
                checkbox.check()
            assert saved.value.ok
            assert saved.value.json()["cloud_enhancement_default"] is True
            expect(checkbox).to_be_checked()
            expect(checkbox).to_be_enabled()
            assert json.loads((storage / "runtime" / "settings.json").read_text("utf-8")) == {
                "cloud_enhancement_default": True,
            }
            assert fetch_json(url + "/api/archive") == archive_before

            with page.expect_response(
                lambda response: response.url.endswith("/api/cloud/test") and response.request.method == "POST"
            ) as tested:
                page.get_by_role("button", name="检查 DeepSeek 连接").click()
            assert tested.value.ok
            result = tested.value.json()
            assert set(result) == {"status", "message"}
            assert result["status"] == "missing_key"
            assert "未检测到本机 DEEPSEEK_API_KEY" in result["message"]
            expect(page.get_by_text("未检测到本机 DEEPSEEK_API_KEY", exact=False)).to_be_visible()
            assert "未发送" in result["message"]
            assert not (storage / "runtime" / "deepseek-budget.sqlite3").exists()
            visible = page.locator("body").inner_text()
            for forbidden in ("预算", "费用", "sk-", "deepseek-budget", "token"):
                assert forbidden not in visible
            screenshots(page, storage, "cloud")
            assert not errors, errors

            page.get_by_role("button", name="本机存储", exact=True).click()
            expect(page.get_by_text("审查记录 · 1 份", exact=True)).to_be_visible()
            expect(page.get_by_text("待处理风险 · 2 项", exact=False)).to_be_visible()
            expect(page.get_by_text("本机存储盘 · 可用", exact=False)).to_be_visible()
            expect(page.get_by_text("本机 SQLite 审查记录", exact=False)).to_be_visible()
            screenshots(page, storage, "storage")
            assert not errors, errors
            page.close()

        with service(storage, artifact_root, env=SERVER_ENV) as url:
            restored = fetch_json(url + "/api/settings")
            assert restored["cloud_enhancement_default"] is True
            assert restored["source"] == "stored"
            assert fetch_json(url + "/api/archive") == archive_before
            # 先预热本机状态探测（首次导入 PyTorch 可能超过前端断言默认等待时间）。
            fetch_json(url + "/api/system/status")
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            page.set_default_timeout(20_000)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url + "#settings")
            expect(page.get_by_role("heading", name="系统设置")).to_be_visible()
            page.get_by_role("button", name="云端与隐私", exact=True).click()
            expect(page.get_by_role("checkbox", name="默认启用云端增强")).to_be_checked()
            assert not errors, errors
            page.close()


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--test-root", required=True, type=Path)
    parser.add_argument("--artifact-root", type=Path)
    args = parser.parse_args()
    if not args.test_root.is_absolute():
        parser.error("--test-root 必须是隔离测试目录的绝对路径")
    if args.artifact_root is not None and not args.artifact_root.is_absolute():
        parser.error("--artifact-root 必须是绝对路径")
    args.test_root.mkdir(parents=True, exist_ok=True)
    output = Path(mkdtemp(prefix="desktop-settings-", dir=args.test_root))
    run(output, args.artifact_root)
    print(f"系统设置、状态读取、开关持久化与连接测试降级通过，产物目录：{output}")
