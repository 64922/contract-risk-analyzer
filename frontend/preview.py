"""将原型构建为可双击的本地预览，并验证审查流程。"""
from pathlib import Path
import re
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parent / "dist"
html = (root / "index.html").read_text("utf8")
js = next((root / "assets").glob("*.js")).read_text("utf8")
css = next((root / "assets").glob("*.css")).read_text("utf8")
html = re.sub('<script[^>]*></script>', lambda _: '<script type="module">'+js+'</script>', html)
html = re.sub('<link rel="stylesheet"[^>]*>', lambda _: '<style>'+css+'</style>', html)
preview = root / "review.html"
preview.write_text(html, encoding="utf8")
with sync_playwright() as pw:
    browser = pw.chromium.launch(channel="msedge", headless=True)
    page = browser.new_page()
    page.set_default_timeout(3500)
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.goto(preview.as_uri(), wait_until="networkidle")
    def click(label):
        page.get_by_role("button",name=label,exact=True).click()

    def shot(name):
        for width,height in ((1280,720),(1920,1080),(1366,768)):
            page.set_viewport_size({"width":width,"height":height})
            page.wait_for_timeout(160)
            assert page.evaluate("document.documentElement.scrollWidth") <= width, (name,width)
            if name=="scan":
                assert page.evaluate("""() => {
                    const box=document.querySelector('.graph').getBoundingClientRect()
                    return [...document.querySelectorAll('.react-flow__node')].every(node=>{
                        const r=node.getBoundingClientRect()
                        return r.left>=box.left-1 && r.right<=box.right+1
                    })
                }""")
            if name=="confirm":
                assert page.locator('.confirm .primary').evaluate('e=>e.getBoundingClientRect().bottom') <= height
            page.screenshot(path=root/f"{name}-{width}.png",full_page=True)
        print(name,"OK")

    shot("home")
    page.locator("select").select_option("高")
    assert page.locator(".row").count()==1
    page.locator("select").select_option("")
    for ext in ("txt","exe"):
        page.locator("input").set_input_files({"name":"test."+ext,"mimeType":"text/plain","buffer":b"test"})
        page.get_by_text("已选择文件" if ext=="txt" else "无法选择合同").wait_for()
        page.keyboard.press("Escape")
    click("买卖合同")
    shot("confirm")
    page.locator("select").select_option("2")
    click("甲方 出租方")
    page.get_by_label("甲方", exact=True).fill("新甲方")
    click("开始模拟审查")
    page.wait_for_timeout(1450)
    shot("scan")
    click("模拟核验失败")
    click("重试核验")
    page.get_by_text("查看审查结果").click(timeout=6500)
    assert "商业房屋租赁合同" in page.locator(".readerHead").inner_text()
    assert "押金结算条件缺失" in page.locator(".finding").first.inner_text()
    click("修改建议")
    click("采纳并记入报告")
    page.locator("nav").get_by_role("button",name="工作台").click()
    page.locator(".row").first.click()
    assert "甲方视角" in page.locator(".readerHead").inner_text()
    assert "新甲方" in page.locator(".paper").inner_text()
    assert "已采纳" in page.locator(".finding").first.inner_text()
    page.locator("nav").get_by_role("button",name="工作台").click()
    page.locator(".row").nth(1).click()
    assert "乙方视角" in page.locator(".readerHead").inner_text()
    assert "已采纳" not in page.locator(".finding").first.inner_text()
    shot("reader")
    click("要素透视")
    page.locator(".datum").nth(2).click()
    assert "合同价款" in page.locator(".paragraph.selected").inner_text()
    click("AI 问答")
    click("合同金额是多少？")
    assert "128,000" in page.locator(".answer").inner_text()
    click("风险审查")
    page.get_by_label("风险级别").select_option("中")
    assert page.locator(".finding").count()==1
    page.get_by_label("风险级别").select_option("")
    page.get_by_label("查找原文").fill("违约金")
    page.get_by_label("查找原文").press("Enter")
    assert "违约责任" in page.locator(".selected").inner_text()
    page.locator(".finding button").first.click()
    click("修改建议")
    shot("edit")
    click("采纳并记入报告")
    click("导出报告")
    shot("report")
    click("下一页")
    assert page.locator(".a4:visible table").count()==1
    click("上一页")
    page.pdf(path=root/"sample.pdf",format="A4",print_background=True)
    assert len(re.findall(rb"/Type /Page\b",(root/"sample.pdf").read_bytes()))==5
    for title,name in zip(["合同档案","知识库","实验中心","设置"],["archive","library","lab","settings"]):
        click(title)
        if name=="library":
            page.get_by_role("alert").get_by_text("无法连接本机服务", exact=False).wait_for()
            assert page.get_by_role("button", name="重试", exact=True).is_visible()
            assert page.locator(".knowledge .sheet").nth(1).locator("button.datum").count()==0
        shot(name)
        if name=="archive":
            page.get_by_text("重新审查").first.click()
            click("开始模拟审查")
            page.get_by_text("跳过演示，仅看本地结果").click(timeout=6500)
            assert page.locator(".finding").count()==2
            assert "仅本地" in page.locator(".readerHead").inner_text()
        if name=="library":
            click("向量")
            page.get_by_role("alert").get_by_text("无法连接本机服务", exact=False).wait_for()
            assert page.locator(".knowledge .sheet").nth(1).locator("button.datum").count()==0
        if name=="lab":
            click("数据集分析")
            shot("data")
            click("模型竞技场")
            shot("arena")
            page.get_by_role("alert").get_by_text("无法连接本机服务", exact=False).wait_for()
            assert page.get_by_label("仅显示差异").is_disabled()
        if name=="settings":
            page.get_by_text("离线预览 · 无法连接本机服务", exact=False).wait_for()
            click("云端与隐私")
            assert page.get_by_role("checkbox", name="默认启用云端增强").is_visible()
            page.get_by_text("离线预览 · 无法连接本机服务", exact=False).wait_for()
    assert not errors, errors
    page.close()

    # 单独核对已冻结的示例交互，正式构建继续验证离线失败与重试路径。
    frozen = Path(__file__).resolve().parents[1] / "docs" / "ui-v2" / "review.html"
    page = browser.new_page()
    page.set_default_timeout(3500)
    page.on('pageerror', lambda e: errors.append(str(e)))
    for width, height in ((1280,720),(1920,1080),(1366,768)):
        page.set_viewport_size({"width":width,"height":height})
        page.goto(frozen.as_uri(), wait_until="networkidle")
        click("知识库")
        click("关键词")
        results = page.locator(".knowledge .sheet").nth(1).locator("button")
        assert results.count() == 1
        click("向量")
        assert results.count() == 3
        assert page.evaluate("document.documentElement.scrollWidth") <= width
        page.screenshot(path=root/f"frozen-library-{width}.png",full_page=True)
        click("实验中心")
        click("模型竞技场")
        assert page.locator(".tag4").count() > 0
        page.get_by_text("仅显示差异").click()
        assert page.locator(".tag4").count() == 0
        assert page.evaluate("document.documentElement.scrollWidth") <= width
        page.screenshot(path=root/f"frozen-arena-{width}.png",full_page=True)
        print(f"V2 冻结交互 知识库 / 模型竞技场 {width}×{height} OK")
    assert not errors, errors
    browser.close()
