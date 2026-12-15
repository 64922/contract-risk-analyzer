import os
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from backend.app import create_app
from backend.database import migrate
from backend.document_structure import text_structure
from backend.review_rules import evaluate_rules
from test_documents import upload
from test_workflow import events


def test_local_text_rules_publish_verified_evidence_without_a_model(tmp_path):
    body = '采购合同😀\n第一条 付款\n付款日期另行约定。'
    db = tmp_path / 'review.sqlite3'
    migrate(db)
    with TestClient(create_app(db), base_url='http://127.0.0.1') as client:
        doc = upload(client, '规则审查.txt', body.encode()).json()
        response = client.put(f'/api/documents/{doc["id"]}/confirmation', json={
            'contract_type': 'sale', 'parties': ['采购企业', '签约企业'],
            'party_roles': ['买方', '卖方'], 'stance': 'neutral', 'cloud_enabled': False,
        })
        assert response.status_code == 200, response.text
        review = f'/api/reviews/{response.json()["id"]}'
        final = events(client.get(f'{review}/workflow/events'))[-1][1]
        assert final['nodes']['rules']['status'] == 'completed'
        result = client.get(f'{review}/rules').json()
        assert result['coverage'] == 'reduced'
        finding = next(f for f in result['findings'] if f['rule_id'] == 'PAY-01')
        anchor, = finding['evidence']['anchors']
        assert anchor['text'] == body[anchor['start']:anchor['end']] == '付款日期另行约定。'
        assert finding['party'] == 'party_b'
    with TestClient(create_app(db), base_url='http://127.0.0.1') as restarted:
        assert restarted.get(f'{review}/rules').json() == result
        for changes, expected in [
            ({"stance": "party_a"}, None),
            ({"stance": "party_b"}, "party_b"),
            ({"stance": "party_a", "party_roles": ["卖方", "买方"]}, "party_a"),
            ({"contract_type": "other"}, None),
        ]:
            rerun_id = uuid4()
            rerun = f"/api/reviews/{rerun_id}"
            response = restarted.put(f"{review}/reruns/{rerun_id}", json={
                "contract_type": "sale", "parties": ["采购企业", "签约企业"],
                "party_roles": ["买方", "卖方"], "stance": "neutral", "cloud_enabled": False,
            } | changes)
            assert response.status_code == 200, response.text
            events(restarted.get(rerun + "/workflow/events"))
            findings = restarted.get(rerun + "/rules").json()["findings"]
            assert [item["party"] for item in findings if item["rule_id"] == "PAY-01"] == (
                [expected] if expected else [])
            assert restarted.delete(rerun).status_code == 200
            assert restarted.get(rerun + "/rules").status_code == 404
        assert restarted.get(f'{review}/rules').json() == result


POSITIONS = {
    "sale": ("买方", "卖方"),
    "service": ("委托方", "服务方"),
    "lease": ("承租方", "出租方"),
    "other": (None, None),
}


TEXT_CASES = (
    ("PAY-01", "sale", "付款期限待定。", "付款期限为验收后五日。", "other", "party_b"),
    ("PAY-06", "service", "收到业主款项后再支付服务费。", "收到发票后再支付服务费。", "other", "party_b"),
    ("ACC-01", "sale", "验收标准另行约定。", "验收标准见双方签署的清单。", "lease", "party_a"),
    ("ACC-02", "service", "无需进行验收，直接视为合格。", "经测试并签字后视为合格。", "lease", "party_a"),
    ("BRE-01", "other", "甲方不承担任何违约责任。", "甲方承担约定的违约责任。", "sale", "party_b"),
    ("BRE-02", "lease", "乙方有权收取违约金且不设上限。", "乙方收取违约金以100元为上限。", "other", "party_a"),
    ("TER-01", "other", "甲方可随时解除合同且无需通知。", "甲方解除应提前三日通知。", "service", "party_b"),
    ("TER-02", "service", "合同解除后，预付款项一律不退。", "合同解除后按未完成比例退还预付款项。", "other", "party_a"),
    ("CON-01", "other", "保密范围待定。", "保密范围包括技术图纸。", "lease", "both"),
    ("CON-02", "other", "乙方可任意披露甲方的商业秘密。", "乙方不得任意披露甲方的商业秘密。", "sale", "party_a"),
    ("DIS-01", "other", "管辖法院另行约定。", "争议由合同履行地法院处理。", "sale", "both"),
    ("SAL-01", "sale", "交货地点待定。", "交货地点为采购方仓库。", "service", "both"),
    ("SVC-01", "service", "服务范围待定。", "服务范围是门店巡检。", "sale", "both"),
    ("LSE-01", "lease", "维修责任待定。", "维修责任由出租人承担。", "sale", "both"),
    ("LSE-02", "lease", "押金退还时间待定。", "押金退还时间为返还钥匙后五日内。", "service", "party_a"),
    ("PAY-02", "lease", "收到发票后31个自然日内支付租金。", "收到发票后30个自然日内支付租金。", "other", "party_b"),
)


def run(body, kind, *, extraction=None, stance="neutral", roles=None):
    if roles is None:
        roles = POSITIONS[kind]
    result = evaluate_rules(body, text_structure(body), kind, roles, stance, extraction)
    for finding in result["findings"]:
        assert finding["source"] and finding["title"] and finding["trigger"]
        assert finding["severity"] in {"high", "medium", "low"}
        evidence = finding["evidence"]
        for anchor in evidence["anchors"]:
            assert 0 <= anchor["start"] < anchor["end"] <= len(body)
            assert body[anchor["start"]:anchor["end"]] == anchor["text"]
    return result


def findings_by_id(result, identifier):
    return [finding for finding in result["findings"] if finding["rule_id"] == identifier]


def test_confirmed_desktop_role_names_identify_payment_recipient():
    finding, = findings_by_id(run("付款期限待定。", "sale", roles=("采购方", "供应商")), "PAY-01")
    assert finding["party"] == "party_b"
    finding, = findings_by_id(run("付款期限待定。", "service", roles=("服务商", "委托方")), "PAY-01")
    assert finding["party"] == "party_a"


@pytest.mark.parametrize("identifier,kind,abnormal,normal,boundary,party", TEXT_CASES, ids=[row[0] for row in TEXT_CASES])
def test_text_rules_normal_abnormal_and_applicability(identifier, kind, abnormal, normal, boundary, party):
    finding, = findings_by_id(run(abnormal, kind), identifier)
    assert finding["party"] == party
    assert finding["evidence"]["kind"] == "excerpt"
    assert not findings_by_id(run(normal, kind), identifier)
    if party != "both":
        opposite = "party_b" if party == "party_a" else "party_a"
        assert not findings_by_id(run(abnormal, kind, stance=opposite), identifier)
    if identifier in {"PAY-01", "PAY-06", "ACC-01", "ACC-02", "TER-02", "SAL-01", "SVC-01", "LSE-01", "LSE-02", "PAY-02"}:
        assert identifier not in run(abnormal, boundary)["evaluated_rule_ids"]
    else:
        assert findings_by_id(run(abnormal, boundary), identifier)


def extracted(body, labels=(), numbers=()):
    """手写 #11 结果，数字原文及规范值独立列出。"""
    clauses = []
    for text, label in labels:
        start = body.index(text)
        clauses.append({"start": start, "end": start + len(text), "text": text, "labels": [label]})
    entities = []
    for text, label, value in numbers:
        start = body.index(text)
        entities.append({"start": start, "end": start + len(text), "text": text, "label": label,
                         "normalized": {"value": value}})
    return {"status": "available", "clauses": clauses, "entities": entities}


@pytest.mark.parametrize("percentage,trigger", [("51", True), ("50", False), ("20", False)])
def test_advance_ratio_checks_threshold_scope_and_role(percentage, trigger):
    body = f"预付款比例为合同总价的{percentage}%。"
    model = extracted(body, [(body, "PAYMENT")], [(f"{percentage}%", "RATIO", f"0.{percentage}")])
    assert bool(findings_by_id(run(body, "sale", extraction=model, stance="party_a"), "PAY-03")) == trigger
    assert not findings_by_id(run(body, "sale", extraction=model, stance="party_b"), "PAY-03")
    assert not findings_by_id(run(body, "other", extraction=model), "PAY-03")
    if trigger:
        finding, = findings_by_id(run(body, "sale", extraction=model, roles=("卖方", "买方")), "PAY-03")
        assert finding["party"] == "party_b"
    missing_role = run(body, "sale", extraction=model, roles=(None, None))
    assert "PAY-03" not in missing_role["evaluated_rule_ids"]
    for roles in [(None, "卖方"), ("经办人", "卖方")]:
        assert "PAY-03" not in run(body, "sale", extraction=model, roles=roles)["evaluated_rule_ids"]
    other_basis = body.replace("合同总价", "首期工程款")
    model = extracted(other_basis, [(other_basis, "PAYMENT")], [(f"{percentage}%", "RATIO", f"0.{percentage}")])
    assert not findings_by_id(run(other_basis, "sale", extraction=model), "PAY-03")


@pytest.mark.parametrize("last,value,trigger", [("45", "0.45", True), ("40", "0.40", False), ("35", "0.35", True)])
def test_complete_payment_schedule_is_checked_with_both_original_anchors(last, value, trigger):
    first = "首期付款比例为合同总价的60%。"
    closing = f"尾款比例为合同总价的{last}%。"
    body = first + "\r\n" + closing
    model = extracted(body, [(first, "PAYMENT"), (closing, "PAYMENT")],
                      [("60%", "RATIO", "0.60"), (f"{last}%", "RATIO", value)])
    findings = findings_by_id(run(body, "lease", extraction=model), "PAY-04")
    assert bool(findings) == trigger
    if trigger:
        assert [row["text"] for row in findings[0]["evidence"]["anchors"]] == [first, closing]
    first_only = extracted(first, [(first, "PAYMENT")], [("60%", "RATIO", "0.60")])
    assert not findings_by_id(run(first, "lease", extraction=first_only), "PAY-04")
    assert not findings_by_id(run(body, "lease"), "PAY-04")


@pytest.mark.parametrize("end,trigger", [("2027-05-02", True), ("2027-05-03", False), ("2027-05-04", False)])
def test_date_order_requires_same_subject_and_two_extractable_dates(end, trigger):
    first, closing = "租赁开始日期为2027-05-03。", f"租赁截止日期为{end}。"
    for target, expected in [(closing, trigger), (closing.replace("租赁", "服务"), False)]:
        body = first + "\n" + target
        model = extracted(body, [(first, "PERFORMANCE"), (target, "TERMINATION")],
                          [("2027-05-03", "DATE", "2027-05-03"), (end, "DATE", end)])
        if end == "2027-05-03":
            duplicate = body.rindex(end)
            model["entities"][1].update(start=duplicate, end=duplicate + len(end))
        findings = findings_by_id(run(body, "lease", extraction=model), "TIM-01")
        assert bool(findings) == expected
        if expected:
            assert [row["text"] for row in findings[0]["evidence"]["anchors"]] == [first, target]


def test_competing_dispute_venues_require_the_same_exclusive_scope():
    arbitration = "因本合同产生的一切争议均提交甲市仲裁委员会仲裁。"
    court = "因本合同产生的全部争议仅由乙市人民法院管辖。"
    found, = findings_by_id(run(arbitration + "\n" + court, "other"), "DIS-03")
    assert [row["text"] for row in found["evidence"]["anchors"]] == [arbitration, court]
    assert not findings_by_id(run(arbitration, "other"), "DIS-03")
    assert not findings_by_id(run(arbitration + "\n" + court.replace("全部争议", "保全事项"), "other"), "DIS-03")


def test_same_line_can_conflict_but_consent_and_preservation_carveouts_do_not():
    arbitration = "因本合同产生的一切争议均提交甲市仲裁委员会仲裁；"
    court = "专属由乙市人民法院管辖。"
    found, = findings_by_id(run(arbitration + court, "other"), "DIS-03")
    assert [row["text"] for row in found["evidence"]["anchors"]] == [arbitration, court]
    for alternative in (
        "申请保全时，专属由乙市人民法院管辖。",
        "也可以向乙市人民法院起诉。",
        "若仲裁协议无效，因本合同产生的一切争议均由乙市人民法院管辖。",
        "因本合同产生的保全事项仅由乙市人民法院管辖。",
    ):
        assert not findings_by_id(run(arbitration + alternative, "other"), "DIS-03")


@pytest.mark.parametrize("identifier,kind,label,normal", [
    ("PAY-05", "lease", "PAYMENT", "租金每月五日支付。"),
    ("ACC-03", "sale", "ACCEPTANCE", "收货方应按清单验收。"),
    ("DIS-02", "other", "DISPUTE", "合同争议提交本地仲裁委员会。"),
    ("BRE-03", "other", "BREACH", "拒绝履行的一方赔偿合理损失。"),
    ("TER-03", "service", "TERMINATION", "书面通知后可以解除。"),
])
def test_missing_terms_return_real_section_anchors_and_scope(identifier, kind, label, normal):
    heading = "第一条 履行事项"
    text = "双方按清单履行。"
    incomplete = heading + "\n" + text
    model = extracted(incomplete, [(text, "PERFORMANCE")])
    finding, = findings_by_id(run(incomplete, kind, extraction=model), identifier)
    evidence = finding["evidence"]
    assert evidence["kind"] == "missing"
    assert evidence["scope"] == {"start": 0, "end": len(incomplete), "clause_label": label}
    assert evidence["anchors"][0]["text"] == heading
    complete = incomplete + "\n" + normal
    assert not findings_by_id(run(complete, kind, extraction=extracted(complete, [(normal, label)])), identifier)
    # 仅有词面线索时优先留给复核，模型漏标也不会虚报缺失。
    assert not findings_by_id(run(complete, kind, extraction=extracted(complete)), identifier)
    assert identifier not in run(incomplete, kind)["evaluated_rule_ids"]
    no_sections, = findings_by_id(run(text, kind, extraction=extracted(text)), identifier)
    assert no_sections["evidence"]["anchors"] == []


@pytest.mark.parametrize("kind,special,line", [
    ("sale", "SAL-01", "交货地点待定。"),
    ("service", "SVC-01", "服务范围待定。"),
    ("lease", "LSE-01", "维修责任待定。"),
])
def test_locked_models_run_local_rules_for_each_contract_type(tmp_path, kind, special, line):
    root = os.environ.get("CONTRACT_RISK_TEST_ARTIFACTS")
    if not root:
        pytest.skip("设置 CONTRACT_RISK_TEST_ARTIFACTS 后使用锁定模型验收")
    body = ("合同\n第一条 金额与付款\n预付款比例为合同总价的80%。\n"
            "第二条 履行义务\n" + line + "\n验收合格后45日内支付余款。")
    db = tmp_path / "real-rules.sqlite"
    migrate(db)
    with TestClient(create_app(db, artifact_root=Path(root)), base_url="http://127.0.0.1") as client:
        doc = upload(client, "合同.txt", body.encode()).json()
        response = client.put(f'/api/documents/{doc["id"]}/confirmation', json={
            "contract_type": kind, "parties": ["示例一", "示例二"], "party_roles": POSITIONS[kind],
            "stance": "neutral", "cloud_enabled": False,
        })
        assert response.status_code == 200, response.text
        review = f'/api/reviews/{response.json()["id"]}'
        flow = events(client.get(review + "/workflow/events"))[-1][1]
        assert flow["nodes"]["elements"]["status"] == "completed", flow
        assert flow["nodes"]["rules"]["status"] == "completed", flow
        assert flow["nodes"]["semantics"]["status"] == "skipped"
        result = client.get(review + "/rules").json()
        assert result["coverage"] == "full"
        assert {"PAY-02", "PAY-03", special} <= {item["rule_id"] for item in result["findings"]}
        for finding in result["findings"]:
            for anchor in finding["evidence"]["anchors"]:
                assert body[anchor["start"]:anchor["end"]] == anchor["text"]

@pytest.mark.parametrize("restriction", ["不可", "不得", "无权", "没有权", "并非有权"])
def test_confidentiality_permission_does_not_match_restrictions(restriction):
    body = f"乙方{restriction}无条件披露甲方的商业秘密。"
    assert not findings_by_id(run(body, "sale"), "CON-02")


@pytest.mark.parametrize("actual_payment", ["", "货款由采购方验收后五日内支付。", "本合同为无偿交付。", "月租金为三千元。"])
def test_penalty_only_is_not_payment_coverage(actual_payment):
    delivery = "买方签收设备。"
    penalty = "逾期应支付违约金。"
    body = f"第一条 交付\n{delivery}\n第二条 违约\n{penalty}\n{actual_payment}"
    model = extracted(body, [(delivery, "PERFORMANCE"), (penalty, "PAYMENT")])
    result = run(body, "sale", extraction=model)
    assert bool(findings_by_id(result, "PAY-05")) == (not actual_payment)


def test_unconfirmed_roles_reduce_rule_coverage_with_available_model():
    body = "付款日期另行约定。"
    model = extracted(body, [(body, "PAYMENT")])
    result = run(body, "sale", extraction=model, roles=("买方", "设备供应方"))
    assert result["coverage"] == "reduced"
    assert "业务角色" in result["message"]
    assert "PAY-01" not in result["evaluated_rule_ids"]
    assert run(body, "other", extraction=model)["coverage"] == "full"
