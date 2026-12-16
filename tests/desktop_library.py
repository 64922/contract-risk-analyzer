"""通过真实本机服务核对 V2 知识库检索、模式比较、筛选、来源回查与错误反馈。"""
from argparse import ArgumentParser
import json
from pathlib import Path
from tempfile import mkdtemp
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect, sync_playwright

from desktop_import import service


def query_of(response) -> dict[str, list[str]]:
    return parse_qs(urlparse(response.url).query)


def run(url: str, output: Path):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(url)

        with page.expect_response(lambda response: "/api/knowledge/search" in response.url) as first:
            page.get_by_role("button", name="知识库", exact=True).click()
        response = first.value
        assert response.status == 200
        payload = response.json()
        assert payload["version"] == "zh-contract-knowledge-v1"
        assert payload["mode"] == "hybrid" and payload["query"] == "付款"
        assert payload["items"] and payload["total"] == len(payload["items"])
        lead = payload["items"][0]
        expect(page.locator(".knowledge .paper h2")).to_have_text(lead["title"])
        paper = page.locator(".knowledge .paper")
        expect(paper).to_contain_text("来源 · 国务院")
        expect(paper).to_contain_text("条款锚点")
        expect(paper).to_contain_text("适用条件")
        expect(paper).to_contain_text("来源摘要")
        link = paper.get_by_role("link", name="查看公开来源")
        assert link.get_attribute("href").startswith("https://www.gov.cn/zhengce/")
        assert link.get_attribute("target") == "_blank"

        # 查询押金并比较三种模式：结果数量、标记与排序来自真实后端
        page.get_by_label("检索知识").fill("押金")
        page.wait_for_timeout(50)
        with page.expect_response(lambda response: "/api/knowledge/search" in response.url
                                  and query_of(response).get("mode") == ["keyword"]) as keyword_expected:
            page.get_by_role("button", name="关键词", exact=True).click()
        keyword = keyword_expected.value.json()
        assert keyword["mode"] == "keyword" and keyword["items"]
        assert all(item["matched_by"] == ["keyword"] for item in keyword["items"])
        results = page.locator(".knowledge .sheet").nth(1)
        expect(results.locator("button.datum")).to_have_count(len(keyword["items"]))
        expect(results).to_contain_text("关键词")
        expect(results.get_by_role("button").nth(1)).to_contain_text("押金")

        with page.expect_response(lambda response: "/api/knowledge/search" in response.url
                                  and query_of(response).get("mode") == ["vector"]) as vector_expected:
            page.get_by_role("button", name="向量", exact=True).click()
        vector = vector_expected.value.json()
        assert vector["mode"] == "vector" and vector["items"]
        assert all(item["matched_by"] == ["vector"] for item in vector["items"])
        assert len(vector["items"]) != len(keyword["items"])
        expect(results.locator("button.datum")).to_have_count(len(vector["items"]))
        expect(results).to_contain_text("语义相关")

        with page.expect_response(lambda response: "/api/knowledge/search" in response.url
                                  and query_of(response).get("mode") == ["hybrid"]) as hybrid_expected:
            page.get_by_role("button", name="混合检索", exact=True).click()
        hybrid = hybrid_expected.value.json()
        assert hybrid["mode"] == "hybrid" and hybrid["items"]
        assert any("vector" in item["matched_by"] for item in hybrid["items"])
        expect(results.locator("button.datum")).to_have_count(len(hybrid["items"]))
        expect(results).to_contain_text("语义相关")

        # 分类与合同类型过滤后选择示范条款，回查真实来源与版本
        with page.expect_response(lambda response: "/api/knowledge/search" in response.url
                                  and query_of(response).get("category") == ["model_clause"]) as category_expected:
            page.get_by_role("button", name="示范条款", exact=True).click()
        category_payload = category_expected.value.json()
        assert category_payload["items"] and all(
            item["category"] == "model_clause" for item in category_payload["items"])
        expect(results.locator("button.datum")).to_have_count(len(category_payload["items"]))

        with page.expect_response(lambda response: "/api/knowledge/search" in response.url
                                  and query_of(response).get("contract_type") == ["lease"]) as lease_expected:
            page.get_by_label("合同类型").select_option("lease")
        lease_payload = lease_expected.value.json()
        assert lease_payload["category"] == "model_clause" and lease_payload["contract_type"] == "lease"
        assert lease_payload["items"] and all(
            item["category"] == "model_clause" and "lease" in item["contract_types"]
            for item in lease_payload["items"])
        expect(results.locator("button.datum")).to_have_count(len(lease_payload["items"]))
        results.locator("button.datum").first.click()
        expect(paper.locator("h2")).to_have_text("城镇房屋租赁合同 · 押金支付")
        expect(paper).to_contain_text("国家市场监督管理总局")
        expect(paper).to_contain_text("市场监管总局2025版")
        expect(paper).to_contain_text("第六条 押金（一）")
        source_link = paper.get_by_role("link", name="查看公开来源")
        assert source_link.get_attribute("href").startswith("https://htsfwb.samr.gov.cn/View?id=")

        def screenshots(name: str):
            for width, height in ((1280, 720), (1366, 768), (1920, 1080)):
                page.set_viewport_size({"width": width, "height": height})
                assert page.evaluate("document.documentElement.scrollWidth") <= width
                page.screenshot(path=output / f"{name}-{width}.png", full_page=True)

        screenshots("library")

        # 清除分类与合同类型筛选，回到全量检索
        with page.expect_response(lambda response: "/api/knowledge/search" in response.url
                                  and "category" not in query_of(response)) as all_category:
            page.get_by_role("button", name="全部知识", exact=True).click()
        assert all_category.value.json()["items"]
        with page.expect_response(lambda response: "/api/knowledge/search" in response.url
                                  and "contract_type" not in query_of(response)) as all_types:
            page.get_by_label("合同类型").select_option("")
        assert all_types.value.json()["items"]
        with page.expect_response(lambda response: "/api/knowledge/search" in response.url
                                  and query_of(response).get("mode") == ["keyword"]) as keyword_again:
            page.get_by_role("button", name="关键词", exact=True).click()
        assert keyword_again.value.json()["items"]

        # 无结果反馈：关键词模式查询不存在的检索词
        page.get_by_label("检索知识").fill("qqqq wwww")
        expect(results).to_contain_text("未找到相关资料")
        expect(results.locator("button.datum")).to_have_count(0)
        expect(paper).to_contain_text("暂无资料可显示")

        # 请求失败反馈与重试：索引缺失时明确报错，重试后恢复真实结果
        page.route(
            "**/api/knowledge/search**",
            lambda route: route.fulfill(
                status=503, content_type="application/json",
                body=json.dumps({"detail": {
                    "message": "知识库索引缺失，请先构建知识库后重试。",
                    "code": "knowledge_index_missing", "retryable": True, "trace_id": "test-trace",
                }}, ensure_ascii=False),
            ),
            times=1,
        )
        page.get_by_label("检索知识").fill("违约金")
        alert = page.get_by_role("alert")
        expect(alert).to_contain_text("知识库索引缺失")
        expect(results.locator("button.datum")).to_have_count(0)
        with page.expect_response(lambda response: "/api/knowledge/search" in response.url
                                  and response.status == 200) as retried:
            alert.get_by_role("button", name="重试", exact=True).click()
        recovered = retried.value.json()
        assert recovered["items"]
        expect(results.locator("button.datum")).to_have_count(len(recovered["items"]))
        expect(page.get_by_role("alert")).to_have_count(0)

        # 详情请求失败反馈与重试：来源失效时不伪造正文
        page.get_by_role("button", name="混合检索", exact=True).click()
        expect(results.locator("button.datum").first).to_be_visible()
        page.route(
            "**/api/knowledge/items/*",
            lambda route: route.fulfill(
                status=503, content_type="application/json",
                body=json.dumps({"detail": {
                    "message": "知识库来源快照缺失或摘要不匹配，无法回查依据。",
                    "code": "knowledge_source_invalid", "retryable": True, "trace_id": "test-detail",
                }}, ensure_ascii=False),
            ),
            times=1,
        )
        # 切换选中项会触发详情回查
        results.locator("button.datum").nth(1).click()
        detail_alert = paper.get_by_role("alert")
        expect(detail_alert).to_contain_text("来源快照缺失或摘要不匹配")
        expect(paper.locator("h2")).to_have_count(0)
        detail_alert.get_by_role("button", name="重试", exact=True).click()
        expect(paper.locator("h2")).to_be_visible()

        screenshots("library-recovered")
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
    output = Path(mkdtemp(prefix="desktop-library-", dir=args.test_root))
    with service(output, args.artifact_root) as url:
        run(url, output)
    print(f"知识库检索、模式比较、过滤、来源回查与错误反馈通过，产物目录 {output}")
