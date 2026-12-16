"""通过本机 API、Edge 预览和 A4 PDF 验证审查报告。"""

from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import re
from uuid import uuid4
from tempfile import mkdtemp

import pypdfium2 as pdfium
from playwright.sync_api import expect, sync_playwright

from desktop_import import service
from desktop_revisions import BODY as REVISION_BODY, get_bytes, get_json, mock_service
from desktop_risks import BODY

LIMITS = {"DEEPSEEK_API_KEY": "", "DEEPSEEK_PRICING_VERIFIED_AT": "", "CUDA_VISIBLE_DEVICES": "-1"}


def review(page, url, name, body, *, contract_type="sale", cloud=False, check_pending=False):
    extended_name = "𠮷" * 58 + "单位"
    extended_role = "𠮷" * 58 + "买方"
    page.goto(url)
    page.locator('input[type="file"]').set_input_files({
        "name": name, "mimeType": "text/plain", "buffer": body.encode(),
    })
    page.get_by_label("合同类型").select_option(contract_type)
    party_a = page.get_by_label("甲方", exact=True)
    if contract_type == "other":
        party_a.fill(extended_name + "超")
        expect(party_a).to_have_value(extended_name)
        role_a = page.get_by_label("甲方业务角色")
        role_a.fill(extended_role + "超")
        expect(role_a).to_have_value(extended_role)
    else:
        party_a.fill("采购企业")
    page.get_by_label("乙方", exact=True).fill("签约企业")
    if contract_type == "sale":
        page.get_by_label("甲方业务角色").fill("买方")
        page.get_by_label("乙方业务角色").fill("卖方")
    if cloud:
        page.get_by_role("checkbox", name="云端增强分析").check()
    page.get_by_role("button", name="确认并保存").click()
    if check_pending:
        expect(page).to_have_url(re.compile(r"#scan/[0-9a-f-]+$"))
        review_id = page.url.rsplit("/", 1)[1]
        assert get_json(f"{url}/api/reviews/{review_id}/report")["status"] == "pending"
        pending = page.context.browser.new_page()
        pending.goto(f"{url}/#report/{review_id}")
        expect(pending.get_by_role("button", name="刷新", exact=True)).to_be_visible()
        pending.get_by_role("button", name="刷新", exact=True).click()
        pending.close()
    expect(page.get_by_role("heading", name=re.compile("审查部分完成|审查完成"))).to_be_visible(timeout=120_000)
    page.get_by_role("button", name=re.compile("查看本地结果|查看审查结果")).click()
    return page.url.rsplit("/", 1)[1]


def preview(page):
    page.get_by_role("button", name="导出报告", exact=True).click(timeout=8_000)
    expect(page.get_by_role("button", name="打印 / 另存为 PDF")).to_be_enabled()
    return page.locator(".a4:visible")


def run(storage, artifacts):
    with sync_playwright() as pw, pw.chromium.launch(channel="msedge", headless=True) as browser:
        with service(storage, artifacts, LIMITS) as url:
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            assert page.request.get(f'{url}/api/reviews/{uuid4()}/report').status == 404
            page.goto(url + '#report/无效编号')
            expect(page.get_by_role('alert')).to_contain_text('有效的审查任务编号')
            expect(page.get_by_role('button', name='打印 / 另存为 PDF')).to_have_count(0)
            long_text = "".join(f"第{n:04d}款履约资料已存档。" for n in range(65))
            body = BODY.replace("付款日期另行约定。", "付款日期另行约定。" + long_text)
            review_id = review(page, url, "真实审查报告.txt", body, cloud=True, check_pending=True)
            review_url = f"{url}/api/reviews/{review_id}"
            metadata = get_json(review_url)
            original_url = f"{url}/api/documents/{metadata['document_id']}/original"
            digest = sha256(get_bytes(original_url)).hexdigest()
            assert get_json(review_url + '/report')['status'] == 'available'
            risks = get_json(review_url + "/risks")
            visible = preview(page)
            expect(visible).to_contain_text(review_id)
            expect(visible).to_contain_text("真实审查报告.txt")
            expect(visible).to_contain_text("采购企业")
            expect(visible).to_contain_text("签约企业")
            expect(visible).to_contain_text("部分")
            assert risks["coverage"] == "reduced" and risks["rule_coverage"] == "full"
            expect(visible).to_contain_text("已执行适用的本地规则")
            expect(visible).not_to_contain_text("本地规则部分覆盖")
            expect(visible).to_contain_text(f"{risks['score']} / 100")
            route = page.url
            page.reload()
            expect(visible).to_contain_text(review_id)
            page.get_by_label("预览比例").select_option("85%")
            assert visible.evaluate("(sheet) => getComputedStyle(sheet).zoom") == "0.85"
            page.get_by_role("button", name="下一页", exact=True).click()
            expect(page.get_by_role('button', name='上一页', exact=True)).to_be_enabled()
            page.get_by_role('button', name=re.compile(r'^\d+\s+关键条款$')).click()
            expect(visible.get_by_role("heading", name="关键条款")).to_be_visible()
            for width, height in ((1280, 720), (1366, 768), (1920, 1080)):
                page.set_viewport_size({"width": width, "height": height})
                assert page.evaluate("document.documentElement.scrollWidth") <= width
                page.screenshot(path=storage / f"report-{width}.png")
                print_button = page.get_by_role("button", name="打印 / 另存为 PDF")
                bottom = print_button.evaluate("(button) => button.getBoundingClientRect().bottom")
                assert bottom <= height, (width, height, bottom)
            page_count = page.locator(".pages .a4").count()
            assert page_count > 2 + len(risks["risks"])
            path = storage / "真实审查报告.pdf"
            page.pdf(path=path, prefer_css_page_size=True, print_background=True)
            with pdfium.PdfDocument(path) as pdf:
                assert len(pdf) == page_count
                contents = []
                for sheet in pdf:
                    width, height = sheet.get_size()
                    assert abs(width - 595.28) < 1 and abs(height - 841.89) < 1
                    contents.append(sheet.get_textpage().get_text_range())
            text = re.sub(r"\s+", "", "".join(contents))
            for phrase in ("真实审查报告.txt", "综合风险指数", "第0000款履约资料已存档。", "第0064款履约资料已存档。",
                           "无条件视为验收合格", "ACC-01", "原件未修改"):
                assert phrase in text, phrase
            assert "\ufffd" not in text
            assert sha256(get_bytes(original_url)).hexdigest() == digest == sha256(body.encode()).hexdigest()
            page.get_by_role("button", name="返回审查", exact=True).click()
            assert page.url == route.replace("#report/", "#reader/")

            digits = "37921584" + "1234567890" * 480 + "58714629"
            amount = f"人民币{digits}万元"
            amount_id = review(page, url, "长金额报告.txt", "付款协议\n第一条 付款\n应支付" + amount + "。")
            extracted = get_json(f"{url}/api/reviews/{amount_id}/report")["extraction"]
            assert any(
                item["text"] == amount and item["normalized"]["value"] == digits + "0000"
                for item in extracted["entities"]
                if item["label"] == "AMOUNT"
            )
            preview(page)
            elements = page.locator(".pages .reportElements")
            assert 1 < elements.count() <= 12
            cells = "".join(elements.locator("tbody td:nth-child(3)").all_text_contents())
            assert amount in cells
            assert digits + "0000" in cells
            page.emulate_media(media="print")
            assert elements.evaluate_all("""tables => tables.every(table => {
                const footer = table.closest('.a4').querySelector('footer')
                return table.getBoundingClientRect().bottom <= footer.getBoundingClientRect().top
            })""")
            amount_path = storage / "长金额报告.pdf"
            page.pdf(path=amount_path, prefer_css_page_size=True, print_background=True)
            with pdfium.PdfDocument(amount_path) as pdf:
                assert len(pdf) == page.locator(".pages .a4").count()
                amount_pdf = re.sub(r"\s+", "", "".join(sheet.get_textpage().get_text_range() for sheet in pdf))
            assert "人民币37921584" in amount_pdf and "58714629万元" in amount_pdf
            assert "587146290000" in amount_pdf
            page.emulate_media(media="screen")

            no_risk = ("交付协作约定\n第一条 争议解决\n合同争议由北京市海淀区人民法院管辖。\n"
                       "第二条 违约责任\n违约方赔偿守约方实际损失。")
            clean_id = review(page, url, "无风险示例.txt", no_risk, contract_type="other")
            clean = get_json(f"{url}/api/reviews/{clean_id}/report")
            assert clean["risks"]["status"] == "available" and clean["risks"]["risks"] == []
            assert clean["review"]["parties"][0] == "𠮷" * 58 + "单位"
            assert clean["review"]["party_roles"][0] == "𠮷" * 58 + "买方"
            visible = preview(page)
            expect(visible).to_contain_text("0 / 100")
            expect(visible).to_contain_text("𠮷" * 58 + "单位")
            page.get_by_role("button", name="合同档案", exact=True).click()
            page.get_by_role("button", name="无风险示例.txt", exact=True).click()
            expect(page.get_by_label("甲方", exact=True)).to_have_value("𠮷" * 58 + "单位")
            expect(page.get_by_label("甲方业务角色")).to_have_value("𠮷" * 58 + "买方")
            page.goto(f"{url}/#report/{clean_id}")
            page.reload()
            expect(visible).to_contain_text("0 / 100")
            assert "在本次审查覆盖范围内未发现风险点" in "".join(page.locator(".pages .a4").all_text_contents())
            assert sha256(get_bytes(original_url)).hexdigest() == digest

        adoption_storage = storage / "adoption"
        adoption_storage.mkdir()
        with mock_service(adoption_storage, artifacts) as url:
            page = browser.new_page()
            review_id = review(page, url, "采纳报告.txt", REVISION_BODY, cloud=True)
            report_url = f"{url}/api/reviews/{review_id}/report"
            page.get_by_role("button", name="付款周期较长").click()
            page.get_by_role("button", name="修改建议").click()
            adopt = page.get_by_role("button", name="采纳并记入报告")
            expect(adopt).to_be_enabled(timeout=60_000)
            adopt.click()
            expect(page.locator(".finding").filter(has_text="付款周期较长")).to_contain_text("已采纳")
            report = get_json(report_url)
            payment = next(risk for risk in report["risks"]["risks"] if risk["title"] == "付款周期较长")
            assert payment["state"] == "adopted"
            assert payment["adoption"]["diff"] == {
                "original": "甲方应于交付验收合格后31日内付款。",
                "replacement": "甲方应于验收合格后十个工作日内付款。",
            }
            visible = preview(page)
            page.get_by_role("button", name=re.compile(r"^\d+\s+付款周期较长$")).click()
            expect(visible).to_contain_text("已采纳")
            path = storage / "采纳报告.pdf"
            page.pdf(path=path, prefer_css_page_size=True, print_background=True)
            with pdfium.PdfDocument(path) as pdf:
                text = re.sub(r"\s+", "", "".join(sheet.get_textpage().get_text_range() for sheet in pdf))
            assert "甲方应于验收合格后十个工作日内付款。" in text
            assert "甲方应于交付验收合格后31日内付款。" in text
            assert "已采纳的建议" in text
            document_id = report["review"]["document_id"]
            assert get_bytes(f"{url}/api/documents/{document_id}/original") == REVISION_BODY.encode()


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--test-root", required=True, type=Path)
    parser.add_argument("--artifact-root", required=True, type=Path)
    args = parser.parse_args()
    if not args.test_root.is_absolute() or not args.artifact_root.is_absolute():
        parser.error("测试目录和产物目录须为绝对路径")
    args.test_root.mkdir(parents=True, exist_ok=True)
    output = Path(mkdtemp(prefix="desktop-report-", dir=args.test_root))
    run(output, args.artifact_root)
    print(f"A4 报告预览和 PDF 验证通过，产物目录：{output}")
