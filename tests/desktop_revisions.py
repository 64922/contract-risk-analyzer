"""真实本机服务与 Edge 验证按需条款修订、无密钥降级、采纳/忽略/恢复与三档布局。"""
from argparse import ArgumentParser
from contextlib import contextmanager
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import mkdtemp
import time
from urllib.error import URLError, HTTPError
from urllib.request import Request, urlopen

from playwright.sync_api import expect, sync_playwright

from desktop_import import ROOT, service


BODY = (
    "采购合同\n"
    "第一条 付款\n甲方应于交付验收合格后31日内付款。\n"
    "第二条 违约\n甲方不承担任何违约责任。"
)
SERVER_ENV = {"DEEPSEEK_API_KEY": "", "DEEPSEEK_PRICING_VERIFIED_AT": ""}
REVISION_TEXT = json.dumps({
    "replacement": "甲方应于验收合格后十个工作日内付款。",
    "reason": "明确付款起算节点与期限，避免回款周期过长。",
    "impact": "甲方需在验收后十个工作日内付款，逾期应协商违约责任。",
}, ensure_ascii=False)
MOCK_SERVER = r"""
import json
import os
from pathlib import Path
import sys

import httpx
import uvicorn

from backend.app import create_app

storage = Path(sys.argv[1])
artifacts = Path(sys.argv[2])
port = int(sys.argv[3])
revision_content = os.environ["REVISION_MOCK_REVISION"]
review_content = os.environ.get("REVISION_MOCK_REVIEW", "[]")

async def handle(request):
    body = json.loads(request.content)
    system = body["messages"][0]["content"]
    content = revision_content if "replacement" in system else review_content
    return httpx.Response(200, json={
        "model": "deepseek-flash",
        "usage": {"prompt_tokens": 50, "completion_tokens": 20, "total_tokens": 70},
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
    })

storage.mkdir(parents=True, exist_ok=True)
app = create_app(
    storage / "runtime" / "contracts.sqlite3",
    Path.cwd() / "frontend" / "dist",
    migrate_schema=True,
    artifact_root=artifacts,
    storage_root=storage,
    cloud_transport=httpx.MockTransport(handle),
)
uvicorn.run(
    app, host="127.0.0.1", port=port, access_log=False, proxy_headers=False,
    timeout_graceful_shutdown=2,
)
"""


def put_json(url: str, payload: dict | None = None):
    request = Request(
        url, data=json.dumps(payload or {}).encode("utf-8"), method="PUT",
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def get_json(url: str):
    with urlopen(url, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def get_bytes(url: str):
    with urlopen(url, timeout=30) as response:
        return response.read()


def wait_workflow(url: str, review_id: str, attempt: int, timeout: float = 120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        snapshot = get_json(f"{url}/api/reviews/{review_id}/workflow")
        if snapshot["attempt"] == attempt and snapshot["status"] in {
            "completed", "partial", "failed", "cancelled",
        }:
            return snapshot
        time.sleep(0.2)
    raise AssertionError("等待工作流结束超时")


@contextmanager
def mock_service(storage: Path, artifacts: Path):
    with socket.socket() as resource:
        resource.bind(("127.0.0.1", 0))
        port = resource.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    environment = os.environ | {
        "PYTHONUTF8": "1",
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "CUDA_VISIBLE_DEVICES": "-1",
        "DEEPSEEK_API_KEY": "sk-test-desktop-revision",
        "DEEPSEEK_PRICING_VERIFIED_AT": datetime.now(UTC).isoformat(),
        "REVISION_MOCK_REVISION": REVISION_TEXT,
        "REVISION_MOCK_REVIEW": "[]",
    }
    with (storage / f"mock-server-{port}.log").open("wb") as log:
        process = subprocess.Popen(
            [sys.executable, "-c", MOCK_SERVER, str(storage), str(artifacts), str(port)],
            cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, env=environment,
        )
        try:
            for _ in range(200):
                if process.poll() is not None:
                    raise RuntimeError(f"模拟修订服务启动失败，详见 {log.name}")
                try:
                    with urlopen(url, timeout=0.2):
                        break
                except (URLError, TimeoutError):
                    time.sleep(0.1)
            else:
                raise RuntimeError(f"模拟修订服务未就绪，详见 {log.name}")
            yield url
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)


def run(storage: Path, artifacts: Path):
    filename = "条款修订合同.txt"
    with sync_playwright() as pw, pw.chromium.launch(channel="msedge", headless=True) as browser:
        # 阶段一：无密钥的真实服务，验证按需请求给出清晰失败提示且原件不变。
        with service(storage, artifacts, env=SERVER_ENV) as url:
            assert put_json(url + "/api/settings", {"cloud_enhancement_default": True})[
                "cloud_enhancement_default"
            ] is True
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            page.set_default_timeout(120_000)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url)
            page.locator('input[type="file"]').set_input_files({
                "name": filename, "mimeType": "text/plain", "buffer": BODY.encode(),
            })
            expect(page.get_by_role("heading", name="确认审查信息")).to_be_visible()
            page.get_by_label("合同类型").select_option("sale")
            page.get_by_label("甲方", exact=True).fill("测试采购方")
            page.get_by_label("乙方", exact=True).fill("测试供货方")
            page.get_by_label("甲方业务角色").fill("买方")
            page.get_by_label("乙方业务角色").fill("卖方")
            expect(page.get_by_role("checkbox", name="云端增强分析")).to_be_checked()
            page.get_by_role("button", name="确认并保存").click()
            expect(page.get_by_role("heading", name="审查部分完成")).to_be_visible(timeout=120_000)
            page.get_by_role("button", name="查看本地结果").click()
            page.get_by_role("button", name="付款周期较长").click()
            page.get_by_role("button", name="修改建议").click()
            dialog = page.get_by_role("dialog")
            expect(dialog).to_be_visible()
            expect(dialog.get_by_role("alert")).to_contain_text("DEEPSEEK_API_KEY", timeout=60_000)
            expect(dialog.get_by_role("alert")).to_contain_text("未发送任何内容")
            expect(dialog.get_by_role("button", name="重试生成")).to_be_visible()
            expect(dialog.locator(".revisionDraft")).to_have_count(0)
            page.keyboard.press("Escape")
            expect(dialog).to_be_hidden()
            review_id = page.url.split("#reader/", 1)[1]
            assert not (storage / "runtime" / "deepseek-budget.sqlite3").exists()
            assert not errors, errors
            page.close()

        # 阶段二：使用本机模拟传输层重试审并与真实修订服务交互（无真实付费调用）。
        with mock_service(storage, artifacts) as url:
            review = get_json(f"{url}/api/reviews/{review_id}")
            document_id = review["document_id"]
            retried = put_json(f"{url}/api/reviews/{review_id}/workflow/retries/2")
            assert retried["attempt"] == 2
            snapshot = wait_workflow(url, review_id, 2)
            assert snapshot["status"] == "partial"
            assert snapshot["nodes"]["verification"]["status"] == "completed"
            assert get_bytes(f"{url}/api/documents/{document_id}/original") == BODY.encode()
            total_risks = len(get_json(f"{url}/api/reviews/{review_id}/risks")["risks"])
            assert total_risks >= 2

            page = browser.new_page(viewport={"width": 1366, "height": 768})
            page.set_default_timeout(120_000)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"{url}#reader/{review_id}")
            page.get_by_role("button", name="付款周期较长").click()
            page.get_by_role("button", name="修改建议").click()
            dialog = page.get_by_role("dialog")
            expect(dialog).to_be_visible()
            # 重启后保留上一轮失败记录，用户可显式重试生成。
            expect(dialog.get_by_role("button", name="重试生成")).to_be_visible()
            dialog.get_by_role("button", name="重试生成").click()
            expect(dialog.locator(".revisionDraft")).to_be_visible(timeout=120_000)
            expect(dialog).to_contain_text("甲方应于交付验收合格后31日内付款。")
            expect(dialog).to_contain_text("甲方应于验收合格后十个工作日内付款。")
            expect(dialog).to_contain_text("修改原因")
            expect(dialog).to_contain_text("潜在影响")
            expect(dialog).to_contain_text("依据充分")
            dialog.locator("summary").click()
            expect(dialog).to_contain_text("引用依据")
            for width, height in ((1280, 720), (1366, 768), (1920, 1080)):
                page.set_viewport_size({"width": width, "height": height})
                expect(dialog).to_be_visible()
                box = page.locator(".drawer").bounding_box()
                assert box and box["x"] >= 0 and box["x"] + box["width"] <= width + 1
                assert page.evaluate("document.documentElement.scrollWidth") <= width
                expect(dialog.get_by_role("button", name="采纳并记入报告")).to_be_visible()
                page.screenshot(path=storage / f"revisions-drawer-{width}.png")

            # 键盘可达：Escape 关闭，聚焦按钮后 Enter 可重新打开。
            page.keyboard.press("Escape")
            expect(dialog).to_be_hidden()
            page.get_by_role("button", name="修改建议").focus()
            page.keyboard.press("Enter")
            expect(dialog).to_be_visible()
            page.keyboard.press("Escape")
            expect(dialog).to_be_hidden()
            page.get_by_role("button", name="修改建议").focus()
            page.keyboard.press("Enter")
            expect(dialog).to_be_visible()

            page.set_viewport_size({"width": 1366, "height": 768})
            dialog.get_by_role("button", name="采纳并记入报告").click()
            expect(dialog).to_be_hidden()
            card = page.locator(".finding").filter(has_text="付款周期较长")
            expect(card).to_contain_text("已采纳")
            expect(page.locator(".readerHead")).to_contain_text(f"已处理 1/{total_risks}")
            view = get_json(f"{url}/api/reviews/{review_id}/revisions")
            entry = next(item for item in view["revisions"] if item["risk_id"] == card.get_attribute("id").removeprefix("risk-"))
            adoption = entry["adoption"]
            assert entry["state"] == "adopted" and adoption["source"] == "条款修订智能体"
            assert adoption["reason"] and adoption["impact"] and adoption["basis"]["status"] == "sufficient"
            assert adoption["diff"] == {
                "original": "甲方应于交付验收合格后31日内付款。",
                "replacement": "甲方应于验收合格后十个工作日内付款。",
            }
            risks_review = get_json(f"{url}/api/reviews/{review_id}/risks")
            risk = next(item for item in risks_review["risks"] if item["id"] == card.get_attribute("id").removeprefix("risk-"))
            assert risk["state"] == "adopted" and risk["adoption"] == adoption
            assert get_bytes(f"{url}/api/documents/{document_id}/original") == BODY.encode()
            assert not errors, errors
            page.close()

            # 重启后仍可读取草案与采纳记录，抽屉中恢复待处理与忽略可交互。
        with mock_service(storage, artifacts) as url:
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            page.set_default_timeout(60_000)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"{url}#reader/{review_id}")
            total_risks = len(get_json(f"{url}/api/reviews/{review_id}/risks")["risks"])
            expect(page.locator(".readerHead")).to_contain_text(f"已处理 1/{total_risks}")
            card = page.locator(".finding").filter(has_text="付款周期较长")
            expect(card).to_contain_text("已采纳")
            card.get_by_role("button", name="付款周期较长").click()
            page.get_by_role("button", name="修改建议").click()
            dialog = page.get_by_role("dialog")
            expect(dialog).to_contain_text("处理状态：已采纳")
            expect(dialog.locator(".revisionDraft")).to_be_visible()
            dialog.get_by_role("button", name="恢复待处理").click()
            expect(dialog).to_contain_text("处理状态：待处理")
            expect(page.locator(".readerHead")).to_contain_text(f"已处理 0/{total_risks}")
            dialog.get_by_role("button", name="忽略建议").click()
            expect(dialog).to_be_hidden()
            expect(page.locator(".readerHead")).to_contain_text(f"已处理 1/{total_risks}")
            card.get_by_role("button", name="付款周期较长").click()
            page.get_by_role("button", name="修改建议").click()
            expect(dialog).to_contain_text("处理状态：已忽略")
            dialog.get_by_role("button", name="恢复待处理").click()
            expect(dialog).to_contain_text("处理状态：待处理")
            expect(page.locator(".readerHead")).to_contain_text(f"已处理 0/{total_risks}")
            page.keyboard.press("Escape")
            expect(dialog).to_be_hidden()
            state = get_json(f"{url}/api/reviews/{review_id}/revisions")
            entry = next(item for item in state["revisions"] if item["risk_id"] == card.get_attribute("id").removeprefix("risk-"))
            assert entry["state"] == "pending" and entry["adoption"] is not None
            assert entry["draft"]["suggestion"]["replacement"] == "甲方应于验收合格后十个工作日内付款。"

            # 用路由模拟无充分依据草案，核对不足提示与差异仍可显示。
            risks_review = get_json(f"{url}/api/reviews/{review_id}/risks")
            breach = next(item for item in risks_review["risks"] if item["category"] == "breach")
            anchor = breach["sources"][0]["evidence"]["anchors"][0]
            mock_entry = {
                "risk_id": breach["id"], "risk_title": breach["title"],
                "risk_severity": breach["severity"], "risk_category": breach["category"],
                "local_suggestion": None, "status": "completed",
                "draft": {
                    "source": "条款修订智能体", "generated_at": datetime.now(UTC).isoformat(),
                    "suggestion": {**anchor, "replacement": "甲方应按合同总额每日万分之五承担违约责任。"},
                    "reason": "避免违约责任完全排除。", "impact": "双方按比例承担违约责任。",
                    "basis": {
                        "status": "insufficient", "sufficient": False,
                        "note": "无充分依据：未检索到可回查的示范条款依据，修改建议仅供复核，请人工核对。不构成法律意见。",
                        "contract_evidence": [anchor],
                        "risk_sources": [{
                            "source": "本地规则", "identifier": "BRE-01", "title": breach["title"],
                            "status": "pending_review", "note": "未完成核验。", "citation_ids": [],
                        }],
                        "citations": [],
                        "retrieval": {"status": "failed", "version": None, "note": "法律知识库不可用。"},
                    },
                },
                "error": None, "attempts": 1, "updated_at": datetime.now(UTC).isoformat(),
                "state": breach["state"], "revision": breach["revision"], "adoption": None,
                "audit": [], "model_calls": 1, "tool_calls": 4,
            }
            page.route(
                "**/api/reviews/*/risks/*/revision",
                lambda route: route.fulfill(json=mock_entry) if route.request.method == "POST" else route.continue_(),
            )
            breach_card = page.locator(".finding").filter(has_text="违约责任完全排除")
            breach_card.get_by_role("button", name="违约责任完全排除").click()
            breach_card.get_by_role("button", name="修改建议").click()
            expect(dialog).to_be_visible()
            expect(dialog).to_contain_text("原文　甲方不承担任何违约责任。")
            expect(dialog).to_contain_text("甲方应按合同总额每日万分之五承担违约责任。")
            expect(dialog).to_contain_text("无充分依据")
            expect(dialog).to_contain_text("待复核")
            expect(dialog).to_contain_text("未检索到可回查的示范条款依据")
            for width, height in ((1280, 720), (1366, 768), (1920, 1080)):
                page.set_viewport_size({"width": width, "height": height})
                assert page.evaluate("document.documentElement.scrollWidth") <= width
                page.screenshot(path=storage / f"revisions-insufficient-{width}.png")
            assert not errors, errors
            page.close()


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--test-root", required=True, type=Path)
    parser.add_argument("--artifact-root", required=True, type=Path)
    args = parser.parse_args()
    if not args.test_root.is_absolute() or not args.artifact_root.is_absolute():
        parser.error("测试目录和产物目录必须是绝对路径")
    args.test_root.mkdir(parents=True, exist_ok=True)
    storage = Path(mkdtemp(prefix="desktop-revisions-", dir=args.test_root))
    run(storage, args.artifact_root)
    print(f"按需条款修订、失败提示、采纳/忽略/恢复、依据与三档布局通过，产物目录：{storage}")
