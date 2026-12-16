"""智能体共享的证据与适用条件校验：回查来源、合同类型、适用前提与引用片段。"""
import unicodedata

from contract_knowledge.text import tokenize


MAX_CONDITION_CHARS = 200
DEFAULT_QUOTE_CHARS = 160
_VALID_TYPES = frozenset({"sale", "service", "lease", "common"})
_PAYER_ACTORS = ("机关", "事业单位", "大型企业")
_SMALL_ACTORS = ("中小企业",)
_ACTORS = _PAYER_ACTORS + _SMALL_ACTORS


def applicable(contract_types: object, contract_type: str) -> bool:
    if not isinstance(contract_types, list):
        return False
    wanted = contract_type if contract_type in {"sale", "service", "lease"} else "common"
    return wanted in contract_types or "common" in contract_types


def _mentioned_contract_types(condition: str) -> set[str]:
    mentioned: set[str] = set()
    if "通用合同" in condition:
        mentioned.add("common")
    if "买卖" in condition and "合同" in condition:
        mentioned.add("sale")
    if "租赁" in condition and "合同" in condition:
        mentioned.add("lease")
    if "服务" in condition and "合同" in condition:
        mentioned.add("service")
    return mentioned


def _premise_failure(condition: str, evidence: str) -> tuple[bool, str | None]:
    """核对明确写入适用条件的前提/主体，缺少可核实线索即拒绝引用。"""
    def require(terms: tuple[str, ...], label: str) -> tuple[bool, str | None]:
        if any(term in evidence for term in terms):
            return True, None
        return False, f"适用条件要求的{label}情形无法在当前合同或风险内容中核实，待复核。"

    if ("消费服务合同" in condition or "医疗美容" in condition) and not any(
        term in evidence for term in ("医疗美容", "美容", "消费服务")
    ):
        return False, "适用条件要求的医疗美容/消费服务情形无法在当前合同或风险内容中核实，待复核。"
    if "一般服务合同" not in condition:
        if "技术咨询" in condition and "技术服务" in condition:
            ok, reason = require(("技术咨询", "技术服务"), "技术咨询或技术服务")
        elif "技术咨询" in condition:
            ok, reason = require(("技术咨询",), "技术咨询")
        elif "技术服务" in condition:
            ok, reason = require(("技术服务",), "技术服务")
        else:
            ok, reason = True, None
        if not ok:
            return ok, reason
    if any(term in condition for term in _ACTORS):
        if "是否属于" in condition:
            ok, reason = require(_ACTORS, "主体")
        elif any(term in condition for term in _PAYER_ACTORS) and any(
            term in condition for term in _SMALL_ACTORS
        ):
            if not any(term in evidence for term in _PAYER_ACTORS) or not any(
                term in evidence for term in _SMALL_ACTORS
            ):
                return False, "适用条件要求的主体情形无法在当前合同或风险内容中核实，待复核。"
            ok, reason = True, None
        else:
            ok, reason = require(_ACTORS, "主体")
        if not ok:
            return ok, reason
    if "格式条款" in condition:
        ok, reason = require(("格式条款", "预先拟定", "重复使用"), "格式条款")
        if not ok:
            return ok, reason
    if "不可抗力" in condition:
        ok, reason = require(("不可抗力",), "不可抗力")
        if not ok:
            return ok, reason
    if "同时约定违约金和定金" in condition:
        if "违约金" not in evidence or "定金" not in evidence:
            return False, "适用条件要求的违约金和定金情形无法在当前合同或风险内容中核实，待复核。"
    elif "定金" in condition:
        ok, reason = require(("定金",), "定金")
        if not ok:
            return ok, reason
    if "约定检验或验收合格后付款" in condition:
        ok, reason = require(("检验", "验收"), "检验或验收")
        if not ok:
            return ok, reason
    if any(term in condition for term in ("商业汇票", "电子凭证", "非现金支付")):
        ok, reason = require(("商业汇票", "电子凭证", "非现金", "应收账款"), "非现金支付方式")
        if not ok:
            return ok, reason
    if ("城镇房屋" in condition or "房屋租赁" in condition) and not any(
        term in evidence for term in ("房屋", "出租房")
    ):
        return False, "适用条件要求的房屋租赁情形无法在当前合同或风险内容中核实，待复核。"
    if "工程建设" in condition and not any(term in evidence for term in ("工程", "建设")):
        return False, "适用条件要求的工程建设情形无法在当前合同或风险内容中核实，待复核。"
    return True, None


def check_applicable_conditions(
    item: object, contract_type: str, *, evidence_text: str = "",
) -> tuple[bool, str | None]:
    """核对字段格式、条目合同类型/当前合同类型与明确适用前提，无法核实即拒绝。"""
    if not isinstance(item, dict):
        return False, "适用条件缺失或格式无效，待复核。"
    condition = item.get("applicable_conditions")
    if (
        not isinstance(condition, str)
        or not condition.strip()
        or condition != condition.strip()
        or len(condition) > MAX_CONDITION_CHARS
        or not condition.startswith("适用于")
        or any(ord(char) < 32 or ord(char) == 127 for char in condition)
    ):
        return False, "适用条件缺失或格式无效，待复核。"
    contract_types = item.get("contract_types")
    if (
        not isinstance(contract_types, list)
        or not contract_types
        or any(not isinstance(kind, str) or kind not in _VALID_TYPES for kind in contract_types)
        or not applicable(contract_types, contract_type)
    ):
        return False, "适用条件与当前合同类型不符，待复核。"
    mentioned = _mentioned_contract_types(condition)
    if mentioned:
        if "common" in mentioned and "common" not in contract_types:
            return False, "适用条件与条目合同类型记录不一致，待复核。"
        specific = mentioned - {"common"}
        if specific and not (specific & set(contract_types)):
            return False, "适用条件与条目合同类型记录不一致，待复核。"
        wanted = contract_type if contract_type in {"sale", "service", "lease"} else "common"
        if "common" not in mentioned and wanted not in mentioned:
            return False, "适用条件与当前合同类型不符，待复核。"
    normalized = unicodedata.normalize("NFKC", evidence_text or "")
    return _premise_failure(condition, normalized)


def relevant(finding: dict, item: dict) -> bool:
    """要求引用与风险文本存在词面重叠，避免仅按向量邻域硬塞依据。"""
    anchors = finding.get("evidence", {}).get("anchors", [])
    query = " ".join([
        finding.get("title", ""), finding.get("trigger", ""),
        *[anchor.get("text", "") for anchor in anchors if isinstance(anchor, dict)],
    ])
    text = " ".join([
        str(item.get("title", "")), str(item.get("body", "")),
        str(item.get("applicable_conditions", "")),
    ])
    return bool(set(tokenize(query)) & set(tokenize(text)))


def finding_evidence_text(finding: object, body: str) -> str:
    if not isinstance(finding, dict):
        return body
    anchors = finding.get("evidence", {}).get("anchors", []) if isinstance(finding.get("evidence"), dict) else []
    parts = [
        body if isinstance(body, str) else "",
        finding.get("title") if isinstance(finding.get("title"), str) else "",
        finding.get("trigger") if isinstance(finding.get("trigger"), str) else "",
    ]
    for anchor in anchors if isinstance(anchors, list) else []:
        if isinstance(anchor, dict) and isinstance(anchor.get("text"), str):
            parts.append(anchor["text"])
    return "\n".join(part for part in parts if part)


def quote_for(body: object, max_chars: int = DEFAULT_QUOTE_CHARS) -> str | None:
    if not isinstance(body, str):
        return None
    stripped = body.strip()
    if not stripped:
        return None
    quote = stripped[:max_chars]
    return quote if quote and quote in body else None


def valid_anchor(anchor: object, body: str) -> bool:
    if not isinstance(anchor, dict):
        return False
    start, end, text = anchor.get("start"), anchor.get("end"), anchor.get("text")
    return (
        isinstance(start, int) and isinstance(end, int) and isinstance(text, str)
        and not isinstance(start, bool) and not isinstance(end, bool)
        and 0 <= start < end <= len(body) and body[start:end] == text
    )


def _source_fields_valid(source: object) -> bool:
    if not isinstance(source, dict):
        return False
    if not all(isinstance(source.get(key), str) and source.get(key) for key in (
        "publisher", "title", "snapshot", "snapshot_sha256", "retrieved_at", "summary",
    )):
        return False
    return source.get("url") is None or isinstance(source.get("url"), str)


def validate_citation(
    real: object, snapshot: object, item_id: str, contract_type: str, *,
    evidence_text: str = "", strict_fields: bool = False,
) -> tuple[bool, str | None]:
    """统一核对检索快照与真实条目，并检查适用条件与来源摘要。"""
    if not isinstance(real, dict) or real.get("source_verified") is not True:
        return False, "引用来源未通过回查。"
    if not isinstance(snapshot, dict):
        return False, "引用与检索快照不一致。"
    real_source = real.get("source")
    snapshot_source = snapshot.get("source")
    if not isinstance(real_source, dict) or not isinstance(snapshot_source, dict):
        return False, "引用来源信息不完整。"
    if strict_fields:
        if not _source_fields_valid(real_source) or not _source_fields_valid(snapshot_source):
            return False, "引用来源字段不完整。"
        if snapshot.get("id") != item_id:
            return False, "引用与检索快照标识不一致。"
        for key in (
            "title", "category", "version", "clause_anchor",
            "applicable_conditions", "body", "contract_types",
        ):
            if real.get(key) != snapshot.get(key):
                return False, "引用与检索快照不一致。"
        if real_source != snapshot_source:
            return False, "引用与检索快照来源不一致。"
    elif (
        real.get("id") != item_id
        or real.get("title") != snapshot.get("title")
        or real.get("body") != snapshot.get("body")
    ):
        return False, "引用与检索快照不一致。"
    if real_source.get("snapshot_sha256") != snapshot_source.get("snapshot_sha256"):
        return False, "引用来源摘要不一致。"
    ok, reason = check_applicable_conditions(real, contract_type, evidence_text=evidence_text)
    if not ok:
        return False, reason
    return True, None
