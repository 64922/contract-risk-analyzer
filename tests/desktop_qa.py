"""真实本机服务与 Edge 验证合同问答、流式、取消、引用定位、来源回查与重启恢复。"""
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
from urllib.error import URLError
from urllib.request import Request, urlopen

from playwright.sync_api import expect, sync_playwright

from desktop_import import ROOT, service


BODY = (
    "采购合同\n"
    "第一条 金额\n合同金额为人民币 128,000 元。\n"
    "第二条 付款\n甲方应于交付验收合格后31日内付款。\n"
    "第三条 保密\n双方应对商业秘密保密，期限为合同终止后5年。\n"
    "第四条 违约\n甲方应支付违约金。"
)
MOCK_ANSWER = (
    "根据当前合同原文片段，合同金额为人民币所引条款约定，请核对合同金额与付款条件后再行确认，"
    "必要时请咨询专业人员；为便于核对，请结合引用条款逐项确认金额、付款期限与违约责任。"
)
MOCK_ANSWER_JSON = json.dumps({"answer": MOCK_ANSWER, "evidence": [1]}, ensure_ascii=False)
SERVER_ENV = {
    "DEEPSEEK_API_KEY": "", "DEEPSEEK_PRICING_VERIFIED_AT": "",
    "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "CUDA_VISIBLE_DEVICES": "-1",
}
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
answer = os.environ["QA_MOCK_ANSWER"]
chunk_delay = float(os.environ.get("QA_MOCK_CHUNK_DELAY", "0.05"))
chunk_size = int(os.environ.get("QA_MOCK_CHUNK_SIZE", "2"))

def response(content):
    return httpx.Response(200, json={
        "model": "deepseek-flash",
        "usage": {"prompt_tokens": 50, "completion_tokens": 20, "total_tokens": 70},
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
    })

async def handle(request):
    body = json.loads(request.content)
    system = body["messages"][0]["content"]
    if "evidence" not in system:
        return response("[]")
    fragments = json.loads(body["messages"][1]["content"])
    focus = fragments[0] if fragments else ""
    if "违约" in focus:
        return response("不是 JSON")
    return response(answer)

storage.mkdir(parents=True, exist_ok=True)
app = create_app(
    storage / "runtime" / "contracts.sqlite3",
    Path.cwd() / "frontend" / "dist",
    migrate_schema=True,
    artifact_root=artifacts,
    storage_root=storage,
    cloud_transport=httpx.MockTransport(handle),
    qa_chunk_delay=chunk_delay,
    qa_chunk_size=chunk_size,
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


@contextmanager
def mock_service(storage: Path, artifacts: Path):
    with socket.socket() as resource:
        resource.bind(("127.0.0.1", 0))
        port = resource.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    environment = os.environ | SERVER_ENV | {
        "PYTHONUTF8": "1",
        "DEEPSEEK_API_KEY": "sk-test-desktop-qa",
        "DEEPSEEK_PRICING_VERIFIED_AT": datetime.now(UTC).isoformat(),
        "QA_MOCK_ANSWER": MOCK_ANSWER_JSON,
        "QA_MOCK_CHUNK_DELAY": "0.06",
        "QA_MOCK_CHUNK_SIZE": "4",
    }
    with (storage / f"mock-server-{port}.log").open("wb") as log:
        process = subprocess.Popen(
            [sys.executable, "-c", MOCK_SERVER, str(storage), str(artifacts), str(port)],
            cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, env=environment,
        )
        try:
            for _ in range(200):
                if process.poll() is not None:
                    raise RuntimeError(f"模拟问答服务启动失败，详见 {log.name}")
                try:
                    with urlopen(url, timeout=0.2):
                        break
                except (URLError, TimeoutError):
                    time.sleep(0.1)
            else:
                raise RuntimeError(f"模拟问答服务未就绪，详见 {log.name}")
            yield url
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)


def open_review(page, url: str, body: str, filename: str, *, cloud: bool, settings: dict):
    page.goto(url)
    page.locator('input[type="file"]').set_input_files({
        "name": filename, "mimeType": "text/plain", "buffer": body.encode(),
    })
    expect(page.get_by_role("heading", name="确认审查信息")).to_be_visible()
    page.get_by_label("合同类型").select_option("sale")
    page.get_by_label("甲方", exact=True).fill("测试采购方")
    page.get_by_label("乙方", exact=True).fill("测试供货方")
    page.get_by_label("甲方业务角色").fill("买方")
    page.get_by_label("乙方业务角色").fill("卖方")
    checkbox = page.get_by_role("checkbox", name="云端增强分析")
    if cloud:
        checkbox.check()
    else:
        checkbox.uncheck()
    page.get_by_role("button", name="确认并保存").click()
    expect(page.get_by_role("heading", name="审查部分完成")).to_be_visible(timeout=120_000)
    page.get_by_role("button", name="查看本地结果").click()
    expect(page.locator(".readerHead")).to_contain_text(filename)
    review_id = page.url.split("#reader/", 1)[1]
    page.get_by_role("button", name="AI 问答").click()
    expect(page.get_by_role("heading", name="询问这份合同")).to_be_visible()
    return review_id


def new_page(browser):
    page = browser.new_page(viewport={"width": 1366, "height": 768})
    page.set_default_timeout(120_000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    return page, errors


def run(storage: Path, artifacts: Path):
    with sync_playwright() as pw, pw.chromium.launch(channel="msedge", headless=True) as browser:
        # 阶段一：无密钥的真实服务，验证云端关闭时的本地检索回答与无密钥降级。
        with service(storage, artifacts, env=SERVER_ENV) as url:
            page, errors = new_page(browser)
            local_id = open_review(
                page, url, BODY, "问答合同本地.txt", cloud=False,
                settings={"contract_type": "sale", "parties": ["测试采购方", "测试供货方"]},
            )
            expect(page.get_by_text("还没有问答记录", exact=False)).to_be_visible()
            page.get_by_role("button", name="合同金额是多少？").click()
            local_message = page.locator('.qaMessage[data-status="completed"]').first
            expect(local_message).to_be_visible(timeout=120_000)
            expect(local_message).to_contain_text("未开启云端增强")
            expect(local_message).to_contain_text("未发送任何内容")
            expect(local_message.locator(".qaAnswer")).to_contain_text("128,000")
            citation_button = local_message.locator(".qaCitationButton").first
            expect(citation_button).to_be_visible()
            citation_text = citation_button.inner_text()
            citation_button.click()
            expect(page.locator(".paragraph.selected")).to_be_visible()
            highlight = page.locator(".qaHighlight")
            expect(highlight).to_be_visible()
            assert highlight.inner_text() in citation_text
            knowledge = local_message.locator(".qaKnowledge").first
            expect(knowledge).to_be_visible()
            expect(knowledge).to_contain_text("知识依据")
            expect(knowledge).to_contain_text("来源摘要")
            knowledge.get_by_role("button", name="回查来源").click()
            expect(knowledge.get_by_role("status")).to_contain_text("来源已核验")
            # 键盘输入并发送自由问题。
            input_box = page.get_by_label("合同问题")
            input_box.fill("保密期限有多久？")
            input_box.press("Enter")
            expect(page.locator('.qaMessage[data-status="completed"]')).to_have_count(2, timeout=120_000)
            expect(page.locator('.qaMessage[data-status="completed"]').last).to_contain_text("5年")
            for width, height in ((1280, 720), (1366, 768), (1920, 1080)):
                page.set_viewport_size({"width": width, "height": height})
                expect(page.get_by_role("button", name="合同金额是多少？")).to_be_visible()
                expect(page.get_by_label("合同问题")).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth") <= width
                page.screenshot(path=storage / f"qa-local-{width}.png")
            assert not errors, errors
            page.close()

            # 开启默认云端增强后上传，因无密钥提示限制并保留本机检索线索。
            saved = put_json(url + "/api/settings", {"cloud_enhancement_default": True})
            assert saved["cloud_enhancement_default"] is True
            page, errors = new_page(browser)
            nokey_id = open_review(
                page, url, BODY, "问答合同无密钥.txt", cloud=True,
                settings={"contract_type": "sale", "parties": ["测试采购方", "测试供货方"]},
            )
            page.get_by_role("button", name="合同金额是多少？").click()
            failed = page.locator('.qaMessage[data-status="failed"]').first
            expect(failed).to_be_visible(timeout=120_000)
            expect(failed).to_contain_text("DEEPSEEK_API_KEY")
            expect(failed).to_contain_text("未发送任何内容")
            expect(failed).to_contain_text("已保留本机检索线索")
            expect(failed.get_by_role("button", name="重试")).to_be_visible()
            expect(failed.locator(".qaCitationButton").first).to_be_visible()
            assert not (storage / "runtime" / "deepseek-budget.sqlite3").exists()
            assert not errors, errors
            page.close()

        # 阶段二：本机模拟传输层（无真实网络请求），验证流式、取消、失败、引用与重启。
        with mock_service(storage, artifacts) as url:
            page, errors = new_page(browser)
            page.goto(f"{url}#reader/{nokey_id}")
            expect(page.locator(".readerHead")).to_contain_text("问答合同无密钥.txt")
            page.get_by_role("button", name="AI 问答").click()
            expect(page.locator('.qaMessage[data-status="failed"]')).to_contain_text("DEEPSEEK_API_KEY")
            # 重启后仍可读取历史，并可用模拟服务继续提问。
            page.get_by_role("button", name="合同金额是多少？").click()
            expect(page.locator('.qaMessage[data-status="running"]')).to_be_visible()
            expect(page.get_by_role("button", name="取消回答")).to_be_visible()
            completed = page.locator('.qaMessage[data-status="completed"]').last
            expect(completed).to_be_visible(timeout=120_000)
            expect(completed.locator(".qaAnswer")).to_contain_text("合同金额")
            expect(completed).to_contain_text("待复核")
            expect(completed).to_contain_text("请据引文复核模型结论")
            expect(completed.locator(".qaCitationButton").first).to_be_visible()
            expect(completed.locator(".qaKnowledge").first).to_be_visible()
            source = completed.locator(".qaKnowledge").first
            source.get_by_role("button", name="回查来源").click()
            expect(source.get_by_role("status")).to_contain_text("来源已核验")
            contract_button = completed.locator(".qaCitationButton").first
            contract_button.click()
            expect(page.locator(".qaHighlight")).to_be_visible()
            assert page.locator(".qaHighlight").inner_text() in contract_button.inner_text()

            # 取消流式回答并保留已产生的部分内容。
            page.get_by_role("button", name="合同金额是多少？").click()
            expect(page.locator('.qaMessage[data-status="running"]')).to_be_visible()
            page.wait_for_function("""() => {
                const el = document.querySelector('.qaMessage[data-status="running"] .qaAnswer')
                return el && (el.textContent || '').trim().length >= 4
            }""", timeout=30_000)
            page.get_by_role("button", name="取消回答").click()
            cancelled = page.locator('.qaMessage[data-status="cancelled"]').last
            expect(cancelled).to_be_visible()
            expect(cancelled).to_contain_text("已取消")
            expect(cancelled).to_contain_text("取消")
            partial = cancelled.locator(".qaAnswer").inner_text().strip()
            assert 0 < len(partial) < len(MOCK_ANSWER), (len(partial), len(MOCK_ANSWER))
            history_now = get_json(f"{url}/api/reviews/{nokey_id}/qa")["messages"]
            saved_cancel = next(item for item in history_now if item["status"] == "cancelled")
            assert saved_cancel["answer"] == partial

            # 模型输出无效时进入失败态，保留本机线索并可重试。
            page.get_by_role("button", name="违约金怎么算？").click()
            failure = page.locator('.qaMessage[data-status="failed"]').last
            expect(failure).to_contain_text("模型输出未通过结构化校验", timeout=120_000)
            expect(failure).to_contain_text("已丢弃")
            expect(failure).to_contain_text("已保留本机检索线索")
            expect(failure.get_by_role("button", name="重试")).to_be_visible()
            expect(failure.locator(".qaCitationButton").first).to_be_visible()

            expected_count = page.locator(".qaMessage").count()
            page.reload()
            expect(page.locator(".readerHead")).to_contain_text("问答合同无密钥.txt")
            page.get_by_role("button", name="AI 问答").click()
            expect(page.locator(".qaMessage")).to_have_count(expected_count)
            expect(page.locator(".qaMessage").filter(has_text="已取消")).to_be_visible()
            expect(page.locator('.qaMessage[data-status="completed"]').last).to_contain_text("待复核")
            expect(page.locator('.qaMessage[data-status="completed"]').last).to_contain_text("请据引文复核模型结论")

            for width, height in ((1280, 720), (1366, 768), (1920, 1080)):
                page.set_viewport_size({"width": width, "height": height})
                expect(page.get_by_role("button", name="合同金额是多少？")).to_be_visible()
                expect(page.get_by_label("合同问题")).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth") <= width
                page.screenshot(path=storage / f"qa-cloud-{width}.png")

            # 前端不展示篡改/无法定位的引用为可点击依据。
            tampered_page, tampered_errors = new_page(browser)
            mock_history = {
                "status": "available", "review_id": local_id, "cloud_enabled": False,
                "messages": [{
                    "id": "00000000-0000-4000-8000-000000000001", "review_id": local_id,
                    "sequence": 1, "question": "篡改引用测试", "answer": "不应展示可定位伪造引用。",
                    "status": "completed", "mode": "local", "cloud_enabled": False,
                    "evidence_status": "sufficient", "review_required": False, "notice": "",
                    "citations": [{
                        "kind": "contract", "id": "contract-0-3", "start": 0, "end": 3,
                        "text": "不存在", "paragraph": {
                            "row": 0, "label": "第1段", "chapter": None, "kind": "paragraph",
                            "page": None, "paragraph": 1, "start": 0, "end": 10,
                        },
                    }, {
                        "kind": "knowledge", "id": "knowledge-fake", "item_id": "law-fake",
                        "title": "伪造知识", "category": "law", "version": "v1",
                        "clause_anchor": "伪造", "applicable_conditions": "", "quote": "伪造",
                        "source_verified": False, "source": {},
                    }],
                    "rejected_citations": {"count": 2, "reasons": {"tampered": 2}},
                    "error": None, "retrieval": None, "audit": [], "model_calls": 0,
                    "created_at": "2026-12-16T00:00:00+00:00", "updated_at": "2026-12-16T00:00:00+00:00",
                    "completed_at": "2026-12-16T00:00:00+00:00",
                }],
            }
            tampered_page.route(
                f"**/api/reviews/{local_id}/qa",
                lambda route: route.fulfill(json=mock_history) if route.request.method == "GET" else route.continue_(),
                times=1,
            )
            tampered_page.goto(f"{url}#reader/{local_id}")
            expect(tampered_page.locator(".readerHead")).to_contain_text("问答合同本地.txt")
            tampered_page.get_by_role("button", name="AI 问答").click()
            expect(tampered_page.get_by_text("篡改引用测试")).to_be_visible()
            expect(tampered_page.locator(".qaCitationButton")).to_have_count(0)
            expect(tampered_page.locator(".qaKnowledge")).to_have_count(0)
            assert not tampered_errors, tampered_errors
            tampered_page.close()

            # 重启前再次确认本地任务的历史仍在且正常显示。
            assert not errors, errors
            page.close()
            local_page, local_errors = new_page(browser)
            local_page.goto(f"{url}#reader/{local_id}")
            expect(local_page.locator(".readerHead")).to_contain_text("问答合同本地.txt")
            local_page.get_by_role("button", name="AI 问答").click()
            expect(local_page.locator('.qaMessage[data-status="completed"]')).to_have_count(2)
            assert not local_errors, local_errors
            local_page.close()

        with mock_service(storage, artifacts) as url:
            page, errors = new_page(browser)
            page.goto(f"{url}#reader/{nokey_id}")
            expect(page.locator(".readerHead")).to_contain_text("问答合同无密钥.txt")
            page.get_by_role("button", name="AI 问答").click()
            expect(page.locator(".qaMessage")).to_have_count(expected_count)
            expect(page.locator('.qaMessage[data-status="completed"]').last).to_contain_text("合同金额")
            expect(page.locator('.qaMessage[data-status="completed"]').last).to_contain_text("待复核")
            expect(page.locator('.qaMessage[data-status="completed"]').last).to_contain_text("请据引文复核模型结论")
            expect(page.locator('.qaMessage[data-status="cancelled"]').last).to_contain_text("已取消")
            expect(page.locator('.qaMessage[data-status="failed"]').filter(
                has_text="DEEPSEEK_API_KEY")).to_be_visible()
            assert not errors, errors
            page.close()
            page, errors = new_page(browser)
            page.goto(f"{url}#reader/{local_id}")
            expect(page.locator(".readerHead")).to_contain_text("问答合同本地.txt")
            page.get_by_role("button", name="AI 问答").click()
            expect(page.locator('.qaMessage[data-status="completed"]')).to_have_count(2)
            expect(page.locator('.qaMessage').first).to_contain_text("未开启云端增强")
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
    storage = Path(mkdtemp(prefix="desktop-qa-", dir=args.test_root))
    run(storage, args.artifact_root)
    print(f"合同问答、流式取消、引用定位、来源回查、重启恢复与三档布局通过，产物目录：{storage}")
