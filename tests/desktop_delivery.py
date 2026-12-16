"""通过本机 Edge 验证公开文本、仿真样本、审查与 A4 报告。"""

from argparse import ArgumentParser
from hashlib import sha256
from html import escape
import json
import os
from pathlib import Path
from time import perf_counter
from uuid import uuid4
import re
import sys
from tempfile import mkdtemp

from docx import Document
import pypdfium2 as pdfium
from playwright.sync_api import expect, sync_playwright

from desktop_import import ROOT, service
from desktop_report import LIMITS, preview


def finish_review(page):
    page.get_by_role("button", name="确认并保存").click()
    expect(page).to_have_url(re.compile(r"#scan/[0-9a-f-]+$"))
    expect(page.get_by_role("heading", name=re.compile("审查部分完成|审查完成"))).to_be_visible(timeout=120_000)
    page.get_by_role("button", name=re.compile("查看本地结果|查看审查结果")).click()
    expect(page).to_have_url(re.compile(r"#reader/[0-9a-f-]+$"))
    return page.url.rsplit("/", 1)[1]


def make_file(browser, output, case):
    path = output / case["filename"]
    lines = [case["title"], *case["clauses"]]
    if path.suffix == ".pdf":
        with browser.new_page() as source:
            source.set_content('<meta charset="utf-8">' + "".join(f"<p>{escape(line)}</p>" for line in lines))
            source.pdf(path=path, format="A4")
    elif path.suffix == ".docx":
        document = Document()
        for line in lines:
            document.add_paragraph(line)
        document.save(path)
    else:
        path.write_text("\n".join(lines), encoding="utf-8")
    return path


def compact(text):
    return re.sub(r"\s+", "", text)


def score_risks(report, gold):
    """每个金标按类别、受影响主体及证据定位做一次匹配。"""
    body = report["review"]["body"]
    unmatched = [tuple(item) for item in gold]
    false_positives = []
    for risk in report["risks"]["risks"]:
        location = risk["location"]
        match_text = ("@" + location["clause_label"] if location["kind"] == "missing"
                      else compact(body[location["start"]:location["end"]]))
        matches = [item for item in unmatched if item[:2] == (risk["category"], risk["party"]) and
                   (item[2] == match_text if item[2].startswith("@") else compact(item[2]) in match_text)]
        if matches:
            unmatched.remove(matches[0])
        else:
            false_positives.append({"category": risk["category"], "party": risk["party"], "text": match_text})
    return {
        "tp": len(gold) - len(unmatched), "fp": len(false_positives), "fn": len(unmatched),
        "false_positives": false_positives, "false_negatives": unmatched,
    }


def public_cases():
    # 桌面脚本由 tests/ 直接启动，复用项目的官方原文处理器。
    sys.path.insert(0, str(ROOT))
    from contract_corpus.official import SOURCES, TEXT_SHA256, source_text

    refs = json.loads((ROOT / "knowledge_sources/contracts/clauses.json").read_text("utf-8"))["clauses"]
    selections = (
        ("sale", "samr-sales-2023", ".pdf", ["买方", "卖方"], {"payment", "breach"}),
        ("service", "samr-service-2023", ".docx", ["委托方", "服务方"], {"fee", "dispute"}),
        ("lease", "samr-lease-2025", ".txt", ["出租方", "承租方"], {"rent", "deposit"}),
    )
    cases = {}
    for kind, source_id, extension, roles, selected in selections:
        source = SOURCES[source_id]
        raw = (ROOT / "knowledge_sources/contracts" / source["file"]).read_bytes()
        text = source_text(raw)
        digest = sha256(text.encode()).hexdigest()
        assert digest == TEXT_SHA256[source_id]
        lines = text.splitlines()
        refs_in_excerpt = [ref for ref in refs if ref["source_id"] == source_id
                           and ref["id"].rsplit("-", 1)[-1] in selected]
        assert len(refs_in_excerpt) == len(selected)
        clauses = [lines[index] for ref in refs_in_excerpt for index in ref["lines"]]
        cases[kind] = {
            "title": f"{source['title']}（公开示范文本节选） · {source['publisher']}",
            "filename": "公开节选-" + source["title"] + extension, "clauses": clauses, "roles": roles,
            "source": {"id": source_id, "url": source["url"], "text_sha256": digest},
        }
    return cases


def check_formats(browser, page, url, output, cases, *, cloud_case=None):
    records = {}
    for contract_type, case in cases.items():
        path = make_file(browser, output, case)
        page.goto(url)
        start = perf_counter()
        page.locator('input[type="file"]').set_input_files(path)
        page.get_by_label("合同类型").select_option(contract_type)
        for party, role in zip(("甲方", "乙方"), case["roles"]):
            page.get_by_label(party, exact=True).fill(f"演示{party}")
            page.get_by_label(f"{party}业务角色").fill(role)
        cloud = contract_type == cloud_case
        if cloud:
            page.get_by_role("checkbox", name="云端增强分析").check()
        review_id = finish_review(page)
        wall_ms = round(1000 * (perf_counter() - start))
        endpoint = f"{url}/api/reviews/{review_id}"
        report = page.request.get(endpoint + "/report").json()
        workflow = page.request.get(endpoint + "/workflow").json()
        metadata = report["review"]
        assert metadata["filename"] == path.name and metadata["contract_type"] == contract_type
        assert report["extraction"]["status"] == "available"
        assert report["risks"]["status"] == "available"
        assert report["risks"]["rule_coverage"] == "full"
        for clause in case["clauses"]:
            assert compact(clause) in compact(metadata["body"]), (path.name, clause)
        assert workflow["nodes"]["result"]["status"] == "completed"
        if cloud:
            assert workflow["status"] == "partial"
            assert report["risks"]["coverage"] == "reduced"
            agents = page.request.get(endpoint + "/agents").json()
            assert agents["semantic"]["reason"] == "unsafe_fragments"
            assert report["enhancement"]
        else:
            assert workflow["status"] == "partial"
            assert workflow["nodes"]["semantics"]["status"] == "skipped"

        original = page.request.get(f"{url}/api/documents/{metadata['document_id']}/original")
        assert original.ok and original.body() == path.read_bytes()
        summary = preview(page)
        expect(summary).to_contain_text(path.name)
        expect(summary).to_contain_text("已执行适用的本地规则")
        expect(summary).not_to_contain_text("本地规则部分覆盖")
        if cloud:
            expect(summary).to_contain_text(report["enhancement"])
        pdf = output / f"{path.stem}-审查报告.pdf"
        page.pdf(path=pdf, prefer_css_page_size=True)
        with pdfium.PdfDocument(pdf) as document:
            first = document[0]
            width, height = first.get_size()
            assert abs(width - 595.28) < 1 and abs(height - 841.89) < 1
            assert compact(path.name) in compact(first.get_textpage().get_text_range())
        records[contract_type] = {
            "review_id": review_id, "source_sha256": sha256(path.read_bytes()).hexdigest(),
            "upload_to_reader_ms": wall_ms, "nodes": workflow["nodes"],
            "source": case["source"],
            **(score_risks(report, case["risks"]) if "risks" in case else {}),
        }
    assert len({record["review_id"] for record in records.values()}) == len(cases)
    for contract_type, record in records.items():
        report_url = f"{url}/api/reviews/{record['review_id']}/report"
        assert page.request.get(report_url).json()["review"]["filename"] == cases[contract_type]["filename"]
    assert page.request.get(f"{url}/api/reviews/{uuid4()}/report").status == 404
    return records


def check_cancel(page, url):
    page.goto(url)
    body = "甲方：演示甲方\n乙方：演示乙方\n" + "\n".join(
        f"第{i}条 乙方应于交付后五日内验收，甲方依约支付人民币1000元。" for i in range(1, 100)
    )
    page.locator('input[type="file"]').set_input_files({
        "name": "演示-取消审查.txt", "mimeType": "text/plain", "buffer": body.encode(),
    })
    page.get_by_label("甲方", exact=True).fill("演示甲方")
    page.get_by_label("乙方", exact=True).fill("演示乙方")
    page.get_by_role("button", name="确认并保存").click()
    page.get_by_role("button", name="取消审查").click()
    expect(page.get_by_role("heading", name="审查已取消")).to_be_visible(timeout=60_000)
    review_id = page.url.rsplit("/", 1)[1]
    assert page.request.get(f"{url}/api/reviews/{review_id}/report").json()["status"] == "unavailable"


def run(output, artifacts):
    cases_path = Path(__file__).with_name("delivery_cases.json")
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    for case in cases.values():
        case["title"] = "合同演示材料 · 仿真数据"
    with sync_playwright() as pw, pw.chromium.launch(channel="msedge", headless=True) as browser:
        with service(output, artifacts, LIMITS) as url:
            page = browser.new_page()
            for bare_route in ("confirm", "scan", "reader", "edit"):
                page.goto(f"{url}/#{bare_route}")
                page.reload()
                expect(page.get_by_role("heading", name="今天，审查哪份合同？")).to_be_visible()
            records = check_formats(browser, page, url, output, cases)
            tp, fp, fn = [sum(record[key] for record in records.values()) for key in ("tp", "fp", "fn")]
            evidence = {"samples": records, "micro": {
                "tp": tp, "fp": fp, "fn": fn, "precision": tp / (tp + fp) if tp + fp else 0,
                "recall": tp / (tp + fn), "f1": 2 * tp / (2 * tp + fp + fn),
            }, "annotation_sha256": sha256(cases_path.read_text(encoding="utf-8").encode()).hexdigest(), "device": "cpu",
                "processor": os.environ.get("PROCESSOR_IDENTIFIER")}
            (output / "risk-evaluation.json").write_text(
                json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            public = check_formats(browser, page, url, output, public_cases(), cloud_case="lease")
            (output / "public-excerpts.json").write_text(
                json.dumps(public, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            assert not (output / "runtime" / "deepseek-budget.sqlite3").exists()
            check_cancel(page, url)
            review_ids = set()
            for label, contract_type, title in (
                ("买卖合同", "sale", "办公设备采购合同"),
                ("服务合同", "service", "软件技术服务合同"),
                ("租赁合同", "lease", "商业房屋租赁合同"),
            ):
                page.goto(url)
                with page.expect_response("**/api/documents") as uploaded:
                    page.get_by_role("button", name=label, exact=True).click()
                assert uploaded.value.ok
                expect(page.get_by_label("合同类型")).to_have_value(contract_type)
                expect(page.locator(".setup .paper")).to_contain_text("仿真示例")
                expect(page.get_by_label("甲方", exact=True)).to_have_value("云舟科技有限公司")
                expect(page.get_by_role("checkbox", name="云端增强分析")).not_to_be_checked()
                review_id = finish_review(page)
                review_ids.add(review_id)
                expect(preview(page)).to_contain_text(f"仿真示例-{title}.txt")
            assert len(review_ids) == 3


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--test-root", required=True, type=Path)
    parser.add_argument("--artifact-root", required=True, type=Path)
    args = parser.parse_args()
    if not args.test_root.is_absolute() or not args.artifact_root.is_absolute():
        parser.error("测试目录和产物目录须为绝对路径")
    args.test_root.mkdir(parents=True, exist_ok=True)
    output = Path(mkdtemp(prefix="desktop-delivery-", dir=args.test_root))
    run(output, args.artifact_root)
    print(f"交付路径已通过，产物目录：{output}")
