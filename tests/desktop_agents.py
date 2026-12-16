"""真实本机服务与 Edge 验证受控智能体降级、真实进度与风险核验状态。"""
from argparse import ArgumentParser
import json
from pathlib import Path
from tempfile import mkdtemp
from urllib.request import Request, urlopen

from playwright.sync_api import expect, sync_playwright

from desktop_import import service


BODY = (
    "设备采购合同\n"
    "第一条 付款\n甲方应支付货款。\n付款日期另行约定。\n"
    "第二条 违约\n甲方不承担任何违约责任。\n"
    "第三条 验收\n验收标准另行约定。"
)
SERVER_ENV = {"DEEPSEEK_API_KEY": "", "DEEPSEEK_PRICING_VERIFIED_AT": ""}


def put_json(url: str, payload: dict):
    request = Request(
        url, data=json.dumps(payload).encode("utf-8"), method="PUT",
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def get_json(url: str):
    with urlopen(url, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def run(storage: Path, artifacts: Path):
    filename = "智能体降级.txt"
    with sync_playwright() as pw, pw.chromium.launch(channel="msedge", headless=True) as browser:
        with service(storage, artifacts, env=SERVER_ENV) as url:
            saved = put_json(url + "/api/settings", {"cloud_enhancement_default": True})
            assert saved["cloud_enhancement_default"] is True
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            page.set_default_timeout(120_000)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            with page.expect_response(
                lambda response: response.url.endswith("/api/settings") and response.request.method == "GET"
            ) as settings_response:
                page.goto(url)
            assert settings_response.value.ok
            page.wait_for_timeout(200)
            page.locator('input[type="file"]').set_input_files({
                "name": filename, "mimeType": "text/plain", "buffer": BODY.encode(),
            })
            expect(page.get_by_role("heading", name="确认审查信息")).to_be_visible()
            page.get_by_label("合同类型").select_option("sale")
            page.get_by_label("甲方", exact=True).fill("测试采购方")
            page.get_by_label("乙方", exact=True).fill("测试供货方")
            page.get_by_label("甲方业务角色").fill("买方")
            page.get_by_label("乙方业务角色").fill("卖方")
            cloud = page.get_by_role("checkbox", name="云端增强分析")
            expect(cloud).to_be_enabled()
            expect(cloud).to_be_checked()  # 来自真实 /api/settings 默认开关
            expect(page.get_by_text("脱敏后的必要片段", exact=False)).to_be_visible()
            # 用户可切换后恢复默认选择，并保存为任务固定的 cloud_enabled。
            cloud.uncheck()
            expect(cloud).not_to_be_checked()
            expect(page.get_by_text("跳过语义审查、依据检索与依据核验", exact=False)).to_be_visible()
            cloud.check()
            expect(cloud).to_be_checked()
            for width, height in ((1280, 720), (1366, 768), (1920, 1080)):
                page.set_viewport_size({"width": width, "height": height})
                assert page.evaluate("document.documentElement.scrollWidth") <= width
                expect(page.get_by_role("button", name="确认并保存")).to_be_visible()
                page.screenshot(path=storage / f"agents-confirm-{width}.png", full_page=True)
            with page.expect_request("**/confirmation") as submitted:
                page.get_by_role("button", name="确认并保存").click()
            assert submitted.value.post_data_json["cloud_enabled"] is True
            expect(page.get_by_role("heading", name="审查部分完成")).to_be_visible(timeout=120_000)
            expect(page.get_by_role("alert").filter(has_text="云端检查未完成：语义审查")).to_be_visible()
            page.locator("summary").filter(has_text="语义审查").click()
            expect(page.get_by_text("DEEPSEEK_API_KEY", exact=False)).to_be_visible()
            expect(page.get_by_text("未发送任何内容", exact=False)).to_be_visible()
            page.locator("summary").filter(has_text="混合检索").click()
            expect(page.get_by_text("未执行依据检索", exact=False)).to_be_visible()
            page.locator("summary").filter(has_text="依据核验").click()
            expect(page.get_by_text("相关来源标记待复核", exact=False)).to_be_visible()
            expect(page.get_by_text("本地模式", exact=False)).to_have_count(0)
            expect(page.get_by_text("已选择增强", exact=False)).to_have_count(0)
            for width, height in ((1280, 720), (1366, 768), (1920, 1080)):
                page.set_viewport_size({"width": width, "height": height})
                assert page.evaluate("document.documentElement.scrollWidth") <= width
                expect(page.get_by_role("button", name="查看本地结果")).to_be_visible()
                page.wait_for_function("""() => {
                    const graph = document.querySelector('.graph').getBoundingClientRect()
                    const nodes = [...document.querySelectorAll('.graph .react-flow__node')]
                    return nodes.length === 8 && nodes.every(node => {
                        const box = node.getBoundingClientRect()
                        return box.left >= graph.left - 1 && box.right <= graph.right + 1
                            && box.top >= graph.top - 1 && box.bottom <= graph.bottom + 1
                    })
                }""")
                page.screenshot(path=storage / f"agents-workflow-{width}.png", full_page=True)
            page.get_by_role("button", name="查看本地结果").click()
            expect(page.locator(".agentState")).to_contain_text("DEEPSEEK_API_KEY", timeout=30_000)
            expect(page.locator(".agentState")).to_contain_text("已保留本地规则结果")
            card = page.locator(".finding").filter(has_text="违约责任完全排除").first
            expect(card).to_be_visible()
            card.get_by_role("button", name="违约责任完全排除").click()
            card.locator("summary").click()
            expect(card.get_by_text("依据核验 · 待复核", exact=False)).to_be_visible()
            expect(card.get_by_text("云端依据核验未完成", exact=False)).to_be_visible()
            expect(page.locator(".scorebox summary")).to_contain_text("综合风险指数")
            for width, height in ((1280, 720), (1366, 768), (1920, 1080)):
                page.set_viewport_size({"width": width, "height": height})
                expect(page.get_by_role("button", name="查看原件")).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth") <= width
                page.screenshot(path=storage / f"agents-reader-{width}.png", full_page=True)
            assert not errors, errors
            assert not (storage / "runtime" / "deepseek-budget.sqlite3").exists()
            review_id = page.url.split("#reader/", 1)[1]
            agents = get_json(f"{url}/api/reviews/{review_id}/agents")
            assert agents["status"] == "partial"
            assert agents["semantic"]["reason"] == "missing_key"
            page.close()

        with service(storage, artifacts, env=SERVER_ENV) as url:
            archive = get_json(url + "/api/archive")
            assert len(archive) == 1 and archive[0]["cloud_enabled"] is True
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            page.set_default_timeout(30_000)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url)
            page.get_by_role("button", name=f"{filename} TXT 已保存").click()
            expect(page.get_by_role("heading", name="已确认的审查信息")).to_be_visible()
            fixed = page.get_by_role("checkbox", name="云端增强分析")
            expect(fixed).to_be_disabled()
            expect(fixed).to_be_checked()
            expect(page.get_by_text("此记录已固定开启云端增强", exact=False)).to_be_visible()
            page.get_by_role("button", name="合同档案", exact=True).click()
            page.get_by_role("button", name="重新审查").click()
            expect(page.get_by_role("heading", name="确认审查信息")).to_be_visible()
            rerun = page.get_by_role("checkbox", name="云端增强分析")
            expect(rerun).to_be_enabled()
            expect(rerun).to_be_checked()
            rerun.uncheck()
            expect(rerun).not_to_be_checked()
            rerun.check()
            expect(rerun).to_be_checked()
            assert not errors, errors
            browser.close()


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--test-root", required=True, type=Path)
    parser.add_argument("--artifact-root", required=True, type=Path)
    args = parser.parse_args()
    if not args.test_root.is_absolute() or not args.artifact_root.is_absolute():
        parser.error("测试目录和产物目录必须是绝对路径")
    args.test_root.mkdir(parents=True, exist_ok=True)
    storage = Path(mkdtemp(prefix="desktop-agents-", dir=args.test_root))
    run(storage, args.artifact_root)
    print(f"云端增强降级、真实进度、核验状态与三档布局通过，产物目录：{storage}")
