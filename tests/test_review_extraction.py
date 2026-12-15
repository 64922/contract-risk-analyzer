from fastapi.testclient import TestClient

from backend.app import create_app
from backend.database import migrate
from test_documents import upload
from test_workflow import events


def test_missing_local_models_preserve_review_and_confirmed_roles(tmp_path):
    database = tmp_path / "reviews.sqlite"
    migrate(database)
    with TestClient(create_app(database), base_url="http://127.0.0.1") as client:
        original = "服务协议\r\n甲方：技术公司\r\n乙方：委托单位\r\n费用人民币３，２００元".encode()
        draft = upload(client, "服务.txt", original).json()
        review = client.put(f'/api/documents/{draft["id"]}/confirmation', json={
            "contract_type": "service", "parties": ["技术公司分部", "委托单位"],
            "party_roles": ["服务提供方", "委托方"], "stance": "party_a",
        }).json()
        url = f'/api/reviews/{review["id"]}'
        progress = events(client.get(url + "/workflow/events"))[-1][1]
        assert progress["status"] == "partial"
        assert "不可用" in progress["nodes"]["elements"]["summary"]
        assert client.get(url).json()["party_roles"] == ["服务提供方", "委托方"]
        assert client.get(url + "/extraction").json()["status"] == "unavailable"
        assert client.get(f'/api/documents/{draft["id"]}/original').content == original


def real_document(format, text):
    from io import BytesIO

    from docx import Document
    from document_fixtures import sample_pdf

    if format == "docx":
        document = Document()
        document.add_heading("第一条 服务与结算", level=1)
        for line in text.splitlines():
            document.add_paragraph(line)
        output = BytesIO()
        document.save(output)
        return output.getvalue()
    if format == "pdf":
        return sample_pdf(text=text)
    return text.encode()


def test_locked_models_extract_from_real_documents(tmp_path):
    import os
    from pathlib import Path
    from uuid import uuid4

    import pytest

    artifact_root = os.environ.get("CONTRACT_RISK_TEST_ARTIFACTS")
    if not artifact_root:
        pytest.skip("设置 CONTRACT_RISK_TEST_ARTIFACTS 后验证已验收的本地模型")
    expected = {
        "AMOUNT": {"value": "3200", "currency": "CNY"},
        "DATE": {"value": "2026-12-31"},
        "RATIO": {"value": "0.125"},
    }
    common = "甲方：上海新科有限公司\r\n乙方：北京成宇有限公司\r\n第一条 付款\r\n应支付人民币３，２００元。\r\n付款日期为2026年12月31日，违约金比例为12.5%。应付款-100元，付款比例-5%。"
    # 同一金额在两个独立位置出现，长句触发模型内部重叠窗口。
    long_doc = common + "\r\n" + ("履行约定。" * 405) + "还应支付人民币３，２００元。"
    cases = [
        ("txt", "sale", long_doc, expected),
        ("docx", "service", common, expected),
        ("pdf", "lease", "Payment due 2026-12-31, rent $3200, penalty 12.5%.", expected | {
            "AMOUNT": {"value": "3200", "currency": "USD"},
        }),
        ("txt", "other", common, expected),
    ]
    database = tmp_path / "real.sqlite"
    migrate(database)
    settings = {"parties": ["上海新科有限公司", "北京成宇有限公司"], "party_roles": ["提供方", "委托方"],
                "stance": "party_a", "cloud_enabled": False}
    with TestClient(create_app(database, artifact_root=Path(artifact_root)), base_url="http://127.0.0.1") as client:
        for format, kind, text, normalized in cases:
            original = real_document(format, text)
            draft = upload(client, f"合同.{format}", original)
            assert draft.status_code == 201, draft.text
            doc = draft.json()
            response = client.put(f'/api/documents/{doc["id"]}/confirmation', json=settings | {"contract_type": kind})
            assert response.status_code == 200, response.text
            review = response.json()
            path = f'/api/reviews/{review["id"]}'
            progress = events(client.get(path + "/workflow/events"))[-1][1]
            assert progress["nodes"]["elements"]["status"] == "completed", progress
            assert progress["nodes"]["semantics"]["status"] == "skipped"
            result = client.get(path + "/extraction").json()
            assert result["status"] == "available"
            assert result["models"]["entity_model"] == "macbert-softmax"
            assert result["models"]["clause_model"] == "macbert-linear"
            spans = result["entities"] + result["clauses"]
            assert all(review["body"][item["start"]:item["end"]] == item["text"] for item in spans)
            for label, value in normalized.items():
                assert any(item["normalized"] == value for item in result["entities"] if item["label"] == label)
            assert len({(item["start"], item["end"], item["label"]) for item in result["entities"]}) == len(result["entities"])
            if format != "pdf":
                assert any(item["text"] == "-100元" and item["normalized"] == {"value": "-100", "currency": "CNY"}
                           for item in result["entities"] if item["label"] == "AMOUNT")
                assert any(item["text"] == "-5%" and item["normalized"] == {"value": "-0.05"}
                           for item in result["entities"] if item["label"] == "RATIO")
                assert any(item["source"] == "macbert-softmax" for item in result["entities"])
                assert any("PAYMENT" in clause["labels"] for clause in result["clauses"]), result["clauses"]
            if text == long_doc:
                assert [item["text"] for item in result["entities"] if item["normalized"] == normalized["AMOUNT"]] == [
                    "人民币３，２００元", "人民币３，２００元",
                ]
            assert client.get(f'/api/documents/{doc["id"]}/original').content == original

        completed_review = client.get(path).json()
        completed_risks = client.get(path + "/risks").json()
        assert completed_risks["status"] == "available"
        assert completed_review["score"] == completed_risks["score"]
        revision = client.put(path + f"/reruns/{uuid4()}", json=settings | {
            "contract_type": "lease", "parties": ["修正主体", "新主体"], "party_roles": ["承租方", "出租方"],
        }).json()
        assert revision["contract_type"] == "lease"
        assert revision["party_roles"] == ["承租方", "出租方"]
        assert revision["parties"] == ["修正主体", "新主体"]
        assert revision["document_id"] == review["document_id"]
        revision_path = f'/api/reviews/{revision["id"]}'
        assert events(client.get(revision_path + "/workflow/events"))[-1][1]["status"] == "partial"
        assert client.get(path).json() == completed_review
        assert client.get(path + "/risks").json() == completed_risks
        assert client.get(f'/api/documents/{review["document_id"]}/original').content == original

def test_financial_uppercase_amount_preserves_exact_model_span():
    from backend.review_extraction import line_entities

    for amount, value in (("人民币伍万元整", "50000"), ("人民币壹万贰仟叁佰零肆元伍角陆分", "12304.56"),
                          ("人民币壹佰元零伍分", "100.05")):
        line = f"价款为{amount}。"
        entity = {"label": "AMOUNT", "start": 3, "end": 3 + len(amount), "text": amount}
        match, = line_entities(line, 0, lambda _text, _offset: [entity], "macbert-softmax")
        assert line[match["start"]:match["end"]] == amount
        assert match["source"] == "macbert-softmax"
        assert match["normalized"] == {"value": value, "currency": "CNY"}
