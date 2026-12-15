"""通过真实本机服务核对锁定实验、BIO 样本及四组模型。"""

from argparse import ArgumentParser
from pathlib import Path
from tempfile import mkdtemp

from playwright.sync_api import expect, sync_playwright

from desktop_import import service


def run(url: str, output: Path):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(url)
        page.get_by_role("button", name="实验中心", exact=True).click()
        expect(page.get_by_text("77.27%", exact=True)).to_be_visible(timeout=30_000)
        expect(page.get_by_text("batch03-recovery-01", exact=False)).to_be_visible()
        expect(page.locator(".plot svg")).to_have_count(4)

        def screenshots(view):
            for width, height in ((1280, 720), (1366, 768), (1920, 1080)):
                page.set_viewport_size({"width": width, "height": height})
                assert page.evaluate("document.documentElement.scrollWidth") <= width
                page.screenshot(path=output / f"{view}-{width}.png", full_page=True)

        screenshots("lab")
        page.get_by_role("button", name="数据集分析").click()
        sample = page.get_by_label("标注样本")
        expect(sample.locator("option")).to_have_count(12)
        first = page.locator(".bio").inner_text()
        sample.select_option(index=1)
        assert page.locator(".bio").inner_text() != first
        expect(page.locator(".bio").get_by_text("B-DURATION", exact=True).first).to_be_visible()
        screenshots("data")

        page.get_by_role("button", name="模型竞技场").click()
        compare = page.get_by_role("button", name="运行对比")
        expect(compare).to_be_enabled(timeout=60_000)
        text = "😀买方应于2027年2月3日付款人民币8600元，逾期按5%赔偿。"
        page.get_by_label("对比文本").fill(text)
        with page.expect_response("**/api/lab/arena", timeout=30_000) as compared:
            compare.click()
        result = compared.value.json()
        assert result["text"] == text
        assert set(result["methods"]) == {"rules", "bilstm-crf", "macbert-softmax", "macbert-crf"}
        counts = set()
        for method in result["methods"].values():
            assert set(method) == {"entities", "ms", "provenance"}
            assert method["ms"] >= 0
            assert all(text[span["start"]:span["end"]] == span["text"] for span in method["entities"])
            counts.add(len(method["entities"]))
        assert len(counts) > 1
        expect(page.locator(".arena small").filter(has_text="个实体")).to_have_count(4)
        expect(page.get_by_text("准确率")).to_have_count(0)
        full = page.locator(".arena .tag").count()
        page.get_by_role("checkbox", name="仅显示差异").check()
        assert 0 < page.locator(".arena .tag").count() < full
        screenshots("arena")
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--test-root", required=True, type=Path)
    parser.add_argument("--artifact-root", required=True, type=Path)
    args = parser.parse_args()
    if not args.test_root.is_absolute() or not args.artifact_root.is_absolute():
        parser.error("测试目录和产物目录必须为绝对路径")
    args.test_root.mkdir(parents=True, exist_ok=True)
    output = Path(mkdtemp(prefix="desktop-lab-", dir=args.test_root))
    with service(output, args.artifact_root) as url:
        run(url, output)
    print(f"实验总览、数据集分析和模型竞技场通过，产物目录 {output}")
