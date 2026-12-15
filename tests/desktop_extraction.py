"""使用真实桌面工作台验证本地提取和证据双向定位。"""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import mkdtemp

from playwright.sync_api import expect, sync_playwright

from desktop_import import service


BODY = (
    "设备采购合同😀\r\n甲方：上海新科有限公司\r\n乙方：北京成宇有限公司\r\n"
    "第一条 交付\r\n乙方负责设备交付。\r\n"
    "第二条 付款\r\n应支付人民币３，２００元。\r\n"
    "第三条 违约责任\r\n逾期付款按合同金额的12.5%支付违约金。"
)


def run(storage: Path, artifacts: Path):
    with sync_playwright() as pw, service(storage, artifacts) as url:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1366, "height": 768})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(url)
        page.locator('input[type="file"]').set_input_files({
            "name": "设备采购合同.txt", "mimeType": "application/octet-stream", "buffer": BODY.encode(),
        })
        page.get_by_label("合同类型").select_option("sale")
        page.get_by_label("甲方", exact=True).fill("上海新科有限公司分部")
        page.get_by_label("甲方业务角色").fill("设备供应方")
        page.get_by_label("乙方业务角色").fill("采购方")
        page.get_by_role("button", name="确认并保存").click()
        expect(page.get_by_role("button", name="查看本地结果", exact=True)).to_be_visible(timeout=120_000)
        page.get_by_role("button", name="查看本地结果", exact=True).click()
        page.get_by_role("button", name="要素透视").click()
        expect(page.get_by_role("heading", name="关键条款", exact=False)).to_be_visible(timeout=120_000)
        amount = page.locator(".datum").filter(has_text="人民币３，２００元").filter(has_text="金额")
        paragraph = page.locator(".paragraph").filter(has_text="应支付人民币３，２００元。")
        outline = page.locator(".index button").filter(has_text="第二条 付款").nth(1)
        amount.click()
        expect(paragraph).to_have_class("paragraph selected")
        expect(outline).to_have_attribute("aria-pressed", "true")
        expect(paragraph.locator(".entity")).to_have_text("人民币３，２００元")
        first = page.locator(".index button").filter(has_text="第一条 交付").first
        first.click()
        expect(first).to_have_attribute("aria-pressed", "true")
        paragraph.locator(".entity").click()
        expect(amount).to_have_attribute("aria-pressed", "true")
        expect(outline).to_have_attribute("aria-pressed", "true")
        clause = page.locator(".datum").filter(has_text="条款语义模型").filter(has_text="12.5%").first
        clause.click()
        expect(page.locator(".paragraph.selected")).to_contain_text("逾期付款")
        for width, height in ((1280, 720), (1366, 768), (1920, 1080)):
            page.set_viewport_size({"width": width, "height": height})
            expect(page.get_by_role("button", name="查看原件")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth") <= width
            page.screenshot(path=storage / f"extraction-{width}.png")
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
    storage = Path(mkdtemp(prefix="extraction-", dir=args.test_root))
    run(storage, args.artifact_root)
    print(f"本地提取与原文联动桌面验证通过，产物目录：{storage}")
