"""在 Edge 中验证三种原件的真实导入、正文定位与原件入口。"""

from argparse import ArgumentParser
from pathlib import Path
import re
from tempfile import mkdtemp

from playwright.sync_api import expect, sync_playwright

from desktop_import import service
from document_fixtures import sample_docx, sample_pdf


def run(storage: Path):
    txt = "测试合同😀\n甲方：测试甲方\n乙方：测试乙方\n第十条 验收后交付。".encode()
    cases = [
        ("买卖.pdf", sample_pdf(), "Device | Ten units"),
        ("买卖.docx", sample_docx(), "设备 | 十台"),
        ("买卖.txt", txt, "第十条 验收后交付。"),
    ]
    with sync_playwright() as pw, service(storage) as url:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(url)
        for filename, content, quote in cases:
            page.locator('input[type="file"]').set_input_files({
                "name": filename, "mimeType": "application/octet-stream", "buffer": content,
            })
            page.get_by_label("甲方", exact=True).fill("甲方测试")
            page.get_by_label("乙方", exact=True).fill("乙方测试")
            page.get_by_role("button", name="确认并保存").click()
            page.get_by_role("button", name="查看本地结果", exact=True).click()
            expected = page.locator(".paragraph").filter(has_text=quote)
            expect(expected).to_be_visible()
            expect(expected.locator("span")).to_have_text(quote)
            query = page.get_by_role("textbox", name="查找原文")
            query.fill(quote)
            query.press("Enter")
            expect(expected).to_have_class(re.compile(r"\bselected\b"))
            for width, height in ((1280, 720), (1366, 768), (1920, 1080)):
                page.set_viewport_size({"width": width, "height": height})
                expect(page.get_by_role("button", name="查看原件")).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth") <= width
            if filename.endswith(".pdf"):
                with page.context.expect_page() as popup:
                    page.get_by_role("button", name="查看原件").click()
                preview = popup.value
                preview.wait_for_url("**/original")
                original = page.request.get(preview.url)
                assert original.ok and original.body() == content
                preview.close()
            else:
                with page.expect_download() as download:
                    page.get_by_role("button", name="查看原件").click()
                assert download.value.suggested_filename == filename
                assert download.value.path().read_bytes() == content
            page.locator("nav").get_by_role("button", name="工作台").click()
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--test-root", required=True, type=Path)
    args = parser.parse_args()
    if not args.test_root.is_absolute():
        parser.error("--test-root 必须是隔离测试目录的绝对路径")
    args.test_root.mkdir(parents=True, exist_ok=True)
    storage = Path(mkdtemp(prefix="parsing-", dir=args.test_root))
    run(storage)
    print(f"PDF、DOCX、TXT 桌面阅读和原件回归通过，产物目录：{storage}")
