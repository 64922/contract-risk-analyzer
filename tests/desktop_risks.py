"""使用真实本机服务和 Edge 检查风险工作台。"""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import mkdtemp

from playwright.sync_api import expect, sync_playwright

from desktop_import import service


BODY = (
    "设备采购合同😀\n第一条 付款\n付款日期另行约定。\n"
    "第二条 验收\n验收标准另行约定。无需进行验收，直接视为合格。\n"
    "第三条 违约\n甲方不承担任何违约责任。"
)


def run(storage: Path):
    with sync_playwright() as pw, pw.chromium.launch(channel="msedge", headless=True) as browser:
        with service(storage) as url:
            page = browser.new_page(viewport={"width": 1366, "height": 768})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url)
            page.locator('input[type="file"]').set_input_files({
                "name": "风险闭环.txt", "mimeType": "text/plain", "buffer": BODY.encode(),
            })
            page.get_by_label("合同类型").select_option("sale")
            page.get_by_label("甲方", exact=True).fill("采购企业")
            page.get_by_label("乙方", exact=True).fill("签约企业")
            page.get_by_label("甲方业务角色").fill("买方")
            page.get_by_label("乙方业务角色").fill("卖方")
            page.get_by_role("button", name="确认并保存").click()
            expect(page.get_by_role("heading", name="审查部分完成")).to_be_visible(timeout=45_000)
            page.get_by_role("button", name="查看本地结果").click()
            score = page.locator(".scorebox summary")
            expect(score).to_contain_text("80")
            expect(score).to_contain_text("高风险 2 项")
            score.click()
            expect(page.get_by_text("封顶前合计 80 分。")).to_be_visible()
            score.click()
            cards = page.locator(".finding")
            expect(cards).to_have_count(3)
            expect(cards.first).to_contain_text("高风险")
            page.get_by_role("button", name="风险优先").click()
            expect(cards.first).to_contain_text("付款期限待确定")
            page.get_by_label("风险级别").select_option("高")
            expect(cards).to_have_count(2)
            acceptance = cards.filter(has_text="无条件视为验收合格")
            acceptance.get_by_role("button", name="无条件视为验收合格").click()
            expect(page.locator(".paragraph.selected")).to_contain_text("验收标准另行约定")
            rule = acceptance.locator("summary")
            expect(rule).to_contain_text("ACC-01")
            expect(rule).to_contain_text("ACC-02")
            rule.click()
            expect(acceptance.locator(".datum")).to_have_count(2)
            breach = page.locator(".paragraph").filter(has_text="甲方不承担任何违约责任")
            breach.locator(".flag").click()
            expect(cards.filter(has_text="违约责任完全排除")).to_have_attribute("data-active", "true")
            expect(page.get_by_label("风险级别")).to_have_value("")
            acceptance.get_by_role("button", name="无条件视为验收合格").click()
            expect(acceptance.get_by_role("button", name="修改建议")).to_be_disabled()
            acceptance.get_by_role("button", name="忽略", exact=True).click()
            expect(page.locator(".readerHead")).to_contain_text("已处理 1/3")
            page.get_by_label("处理状态").select_option("已忽略")
            expect(cards).to_have_count(1)
            expect(score).to_contain_text("80")
            for width, height in ((1280, 720), (1366, 768), (1920, 1080)):
                page.set_viewport_size({"width": width, "height": height})
                expect(page.get_by_role("button", name="查看原件")).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth") <= width
                page.screenshot(path=storage / f"risks-{width}.png")
            route = page.url.split("#", maxsplit=1)[1]
            assert not errors, errors
            page.close()
        with service(storage) as url:
            page = browser.new_page()
            page.goto(url + "#" + route)
            cards = page.locator(".finding")
            expect(page.locator(".readerHead")).to_contain_text("已处理 1/3")
            page.get_by_label("处理状态").select_option("已忽略")
            expect(cards).to_have_count(1)
            cards.first.get_by_role("button", name="无条件视为验收合格").click()
            cards.first.get_by_role("button", name="恢复待处理").click()
            expect(cards).to_have_count(0)
            expect(page.locator(".readerHead")).to_contain_text("已处理 0/3")
            expect(page.locator(".scorebox summary")).to_contain_text("80")


            # 模拟规则服务提供带范围的缺失条款输出，同时保留真实审查与原文。
            title = "未定位争议解决约定"
            heading = "第二条 验收"
            start = BODY.index(heading)
            evidence = {
                "kind": "missing",
                "scope": {"start": 0, "end": len(BODY), "clause_label": "DISPUTE"},
                "anchors": [{"start": start, "end": start + len(heading), "text": heading}],
            }
            risk = {
                "id": "1" * 64, "party": "both", "title": title, "severity": "medium", "points": 16,
                "location": {"kind": "missing", "clause_label": "DISPUTE"},
                "state": "pending", "revision": 0, "adoption": None,
                "sources": [{"rule_id": "DIS-02", "source": "本地规则", "title": title,
                             "trigger": "请核对合同及引用附件。", "evidence": evidence}],
            }
            result = {"status": "available", "coverage": "full", "message": "", "score": 16,
                      "uncapped_score": 16, "high_count": 0, "pending_count": 1, "risks": [risk]}
            for with_section in (True, False):
                if not with_section:
                    evidence["anchors"] = []
                page.route("**/api/reviews/*/risks", lambda route: route.fulfill(json=result), times=1)
                page.reload()
                card = page.locator(".finding").filter(has_text=title)
                card.get_by_role("button", name=title).click()
                card.locator("summary").click()
                expect(card.get_by_text(f"核查范围 · 原文第 1–{len(BODY)} 字符")).to_be_visible()
                expect(page.locator(".paragraph .flag")).to_have_count(0)
                if with_section:
                    expect(card.get_by_text("相关章节 · 核对入口")).to_be_visible()
                    card.get_by_role("button", name=heading).click()
                    expect(page.locator(".paragraph.selected")).to_contain_text(heading)
                else:
                    expect(card.get_by_text("暂无相关章节")).to_be_visible()


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--test-root", required=True, type=Path)
    args = parser.parse_args()
    if not args.test_root.is_absolute():
        parser.error("--test-root 必须是隔离测试目录的绝对路径")
    args.test_root.mkdir(parents=True, exist_ok=True)
    storage = Path(mkdtemp(prefix="desktop-risks-", dir=args.test_root))
    run(storage)
    print(f"风险融合、算分、原文联动与处置通过，产物目录：{storage}")
