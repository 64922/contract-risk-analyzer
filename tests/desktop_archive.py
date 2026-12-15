"""通过真实本机服务验证合同档案与独立重审。"""

from argparse import ArgumentParser
from pathlib import Path
from tempfile import mkdtemp

from playwright.sync_api import expect, sync_playwright

from desktop_import import BODY, service


def run(storage: Path):
    title = "设备档案.txt"
    with sync_playwright() as playwright, service(storage) as url:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(url)
        page.locator('input[type="file"]').set_input_files({
            "name": title, "mimeType": "text/plain", "buffer": BODY.encode(),
        })
        page.get_by_label("合同类型").select_option("sale")
        expect(page.get_by_label("乙方业务角色")).to_have_value("")
        page.get_by_role("button", name="确认并保存").click()
        expect(page.get_by_role("heading", name="审查部分完成")).to_be_visible(timeout=45_000)
        page.get_by_role("button", name="返回工作台").click()
        expect(page.get_by_role("button", name=f"{title} TXT 已保存")).to_be_visible()
        expect(page.locator(".stat").filter(has_text="本机已保存")).to_contain_text("1")
        expect(page.locator(".stat").filter(has_text="待处理风险")).to_contain_text("0")

        page.get_by_role("button", name="合同档案", exact=True).click()
        expect(page.get_by_role("row").filter(has_text=title)).to_have_count(1)
        page.get_by_label("合同名称").fill("不相干")
        expect(page.get_by_text("未找到匹配的合同。")).to_be_visible()
        page.get_by_label("合同名称").fill("设备")
        page.get_by_label("风险筛选").select_option("high")
        expect(page.get_by_text("未找到匹配的合同。")).to_be_visible()
        page.get_by_label("风险筛选").select_option("unavailable")
        expect(page.get_by_text("未找到匹配的合同。")).to_be_visible()
        page.get_by_label("风险筛选").select_option("low")
        expect(page.get_by_role("row").filter(has_text=title)).to_contain_text("部分覆盖")
        page.get_by_label("排序").select_option(label="待处理优先")
        page.get_by_role("button", name="重新审查").click()
        expect(page.get_by_role("heading", name="确认审查信息")).to_be_visible()
        page.get_by_label("合同类型").select_option("service")
        page.get_by_label("甲方", exact=True).fill("重新确认的甲方")
        page.get_by_label("乙方业务角色").fill("服务方")
        page.get_by_role("button", name="乙方 服务方").click()
        with page.expect_request("**/api/reviews/*/reruns/*") as submitted:
            page.get_by_role("button", name="确认并保存").click()
        assert submitted.value.post_data_json == {
            "contract_type": "service", "parties": ["重新确认的甲方", "测试供货方"],
            "party_roles": [None, "服务方"],
            "stance": "party_b", "cloud_enabled": False,
        }
        expect(page.get_by_role("heading", name="审查部分完成")).to_be_visible(timeout=45_000)
        page.get_by_role("button", name="返回合同档案").click()

        rows = page.get_by_role("row").filter(has_text=title)
        expect(rows).to_have_count(2)
        for width, height in ((1280, 720), (1366, 768), (1920, 1080)):
            page.set_viewport_size({"width": width, "height": height})
            assert page.evaluate("document.documentElement.scrollWidth") <= width
            page.screenshot(path=storage / f"archive-{width}.png")
        page.get_by_label("合同类型").select_option("sale")
        expect(rows).to_have_count(1)
        rows.get_by_role("button", name=title, exact=True).click()
        expect(page.get_by_label("甲方", exact=True)).to_have_value("测试采购方")
        expect(page.get_by_label("乙方业务角色")).to_have_value("")
        page.get_by_role("button", name="查看审查进度").click()
        expect(page.get_by_role("heading", name="审查部分完成")).to_be_visible()
        page.get_by_role("button", name="返回合同档案").click()

        page.get_by_label("合同类型").select_option("service")
        expect(rows).to_have_count(1)
        rows.get_by_role("button", name=f"删除{title}").click()
        rows.get_by_role("button", name="取消").click()
        expect(rows).to_have_count(1)
        rows.get_by_role("button", name=f"删除{title}").click()
        rows.get_by_role("button", name="确认删除").click()
        expect(page.get_by_text("未找到匹配的合同。")).to_be_visible()
        page.get_by_role("button", name="工作台", exact=True).click()
        expect(page.locator(".stat").filter(has_text="本机已保存")).to_contain_text("1")
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--test-root", required=True, type=Path)
    args = parser.parse_args()
    if not args.test_root.is_absolute():
        parser.error("--test-root 必须是隔离测试目录的绝对路径")
    args.test_root.mkdir(parents=True, exist_ok=True)
    storage = Path(mkdtemp(prefix="desktop-archive-", dir=args.test_root))
    run(storage)
    print(f"档案筛选、重审、删除和首页计数通过，产物目录：{storage}")
