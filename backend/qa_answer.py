"""合同问答各终态的结果规格：本机线索、云端失败降级与模型引用校验。"""
from __future__ import annotations

from copy import deepcopy
import re

from backend.agents.qa_messages import (
    CLOUD_MESSAGES, CLOUD_REVIEW_NOTICE, DISABLED_NOTICE, INSUFFICIENT_LOCAL_NOTICE,
)
from backend.agents.validation import InvalidModelOutput, validate_question_output
from backend.qa_retrieval import build_local_summary, contract_anchor_valid


def _spec(
    *, status: str, terminal: str, mode: str, answer: str, citations: list[dict],
    notice: str = "", error: dict | None = None, evidence_status: str | None = None,
    review_required: bool = False, rejected: dict | None = None,
) -> dict:
    return {
        "status": status, "terminal": terminal, "mode": mode, "answer": answer,
        "citations": citations, "notice": notice, "error": error,
        "evidence_status": evidence_status, "review_required": review_required,
        "rejected": rejected or {"count": 0, "reasons": {}},
    }


def _clue_evidence(contract_citations: list[dict]) -> tuple[str, bool]:
    if contract_citations:
        return "sufficient", False
    return "insufficient", True


def local_fact_spec(question: str, citations: list[dict], body: str, parsed: dict | None) -> dict | None:
    # 数字在外发前统一替换，直接引用本机有明确数值和条件的完整句子。
    rules = (
        (r"合同(?:总金额|金额|总价|价款)(?:是|为)?多少(?:钱|元)?",
         r"合同(?:总金额|总价|价款)(?:为|是)?(?:人民币)?\d+(?:,\d{3})*(?:\.\d+)?元"),
        (r"保密期限(?:是|有)?多久", r"保密.*期限.{0,30}\d+(?:年|个月|日|天)"),
        (r"违约金(?:怎么|如何)(?:算|计算)", r"按.+\d+(?:\.\d+)?%.*违约金"),
        (r"(?:付款期限(?:是|有)?多久|什么时候付款|何时付款)",
         r"(?:\d+(?:日|天|个工作日)内|每月\d+日前)(?:支付|付款)"),
    )
    for query, pattern in rules:
        if not re.fullmatch(query, question.rstrip("？?")):
            continue
        hits = [c for c in citations if re.search(pattern, "".join(c["text"].split()))
                and contract_anchor_valid(body, parsed, c["start"], c["end"], c["text"])]
        if hits:
            return _spec(
                status="completed", terminal="done", mode="local",
                answer="\n".join(c["text"] for c in hits), citations=hits,
                notice="已直接引用本机合同原文，未向云端发送内容。", evidence_status="sufficient",
            )
    return None


def disabled_spec(*, question: str, contract_citations: list[dict],
                  knowledge_citations: list[dict]) -> dict:
    local = contract_citations + knowledge_citations
    evidence, required = _clue_evidence(contract_citations)
    return _spec(
        status="completed", terminal="done", mode="local",
        answer=build_local_summary(question, contract_citations, knowledge_citations),
        citations=local, notice=DISABLED_NOTICE, evidence_status=evidence,
        review_required=required,
    )


def insufficient_spec(*, question: str, contract_citations: list[dict],
                      knowledge_citations: list[dict]) -> dict:
    local = contract_citations + knowledge_citations
    return _spec(
        status="completed", terminal="done", mode="local",
        answer=build_local_summary(question, contract_citations, knowledge_citations),
        citations=local, notice=INSUFFICIENT_LOCAL_NOTICE,
        evidence_status="insufficient", review_required=True,
    )


def unsafe_fragments_spec(*, question: str, contract_citations: list[dict],
                          knowledge_citations: list[dict], detail: str | None) -> dict:
    message_text = CLOUD_MESSAGES["unsafe_fragments"]
    local = contract_citations + knowledge_citations
    evidence, required = _clue_evidence(contract_citations)
    return _spec(
        status="failed", terminal="failed", mode="local",
        answer=build_local_summary(question, contract_citations, knowledge_citations),
        citations=local, notice=message_text + " 已保留本机检索线索。",
        error={"code": "unsafe_fragments", "message": message_text,
               "retryable": False, "detail": detail},
        evidence_status=evidence, review_required=required,
    )


def cloud_failure_spec(*, question: str, status: str, contract_citations: list[dict],
                       knowledge_citations: list[dict]) -> dict:
    reason = "unavailable" if status in {"budget_unavailable", "budget_exhausted"} else status
    message_text = CLOUD_MESSAGES.get(reason, CLOUD_MESSAGES["request_failed"])
    local = contract_citations + knowledge_citations
    evidence, required = _clue_evidence(contract_citations)
    return _spec(
        status="failed", terminal="failed", mode="local",
        answer=build_local_summary(question, contract_citations, knowledge_citations),
        citations=local, notice=message_text + " 已保留本机检索线索。",
        error={"code": reason, "message": message_text,
               "retryable": reason not in {"disabled", "unsafe_fragments"}},
        evidence_status=evidence, review_required=required,
    )


def invalid_output_spec(*, question: str, contract_citations: list[dict],
                        knowledge_citations: list[dict], detail: str | None) -> dict:
    message_text = CLOUD_MESSAGES["invalid_output"]
    local = contract_citations + knowledge_citations
    evidence, required = _clue_evidence(contract_citations)
    return _spec(
        status="failed", terminal="failed", mode="local",
        answer=build_local_summary(question, contract_citations, knowledge_citations),
        citations=local, notice=message_text + " 已保留本机检索线索。",
        error={"code": "invalid_output", "message": message_text,
               "retryable": True, "detail": detail},
        evidence_status=evidence, review_required=required,
    )


def cloud_success_spec(
    *, content: object, outbound_citations: list[dict], knowledge_citations: list[dict],
    body: str, parsed: dict | None, question: str, contract_citations: list[dict],
) -> dict:
    try:
        validated = validate_question_output(content, len(outbound_citations))
    except InvalidModelOutput as error:
        return invalid_output_spec(
            question=question, contract_citations=contract_citations,
            knowledge_citations=knowledge_citations, detail=error.detail,
        )
    mapping = {index: citation for index, citation in enumerate(outbound_citations, start=1)}
    rejected = deepcopy(validated["rejected_evidence"])
    valid_contract: list[dict] = []
    for index in validated["evidence"]:
        citation = mapping.get(index)
        if citation is None or not contract_anchor_valid(
            body, parsed, citation["start"], citation["end"], citation["text"],
        ):
            reasons = rejected["reasons"]
            reasons["invalid_anchor"] = reasons.get("invalid_anchor", 0) + 1
            rejected["count"] += 1
            continue
        if any(
            item["start"] == citation["start"] and item["end"] == citation["end"]
            for item in valid_contract
        ):
            continue
        valid_contract.append(deepcopy(citation))
    final_citations = valid_contract + knowledge_citations
    notice = (
        CLOUD_REVIEW_NOTICE if valid_contract
        else "模型回答未引用可核验的合同原文或引用无效，已忽略无效引用；证据不足，已标为待复核。"
    )
    return _spec(
        status="completed", terminal="done", mode="cloud",
        answer=validated["answer"], citations=final_citations, notice=notice,
        evidence_status="pending_review", review_required=True, rejected=rejected,
    )


def retrieval_failure_spec() -> dict:
    message = "本机检索失败，未完成回答；请稍后重试。"
    return _spec(
        status="failed", terminal="failed", mode="local",
        answer="本机检索失败，未能取得当前合同原文或知识库依据。请稍后重试。",
        citations=[], notice=message,
        error={"code": "retrieval_failed", "message": message, "retryable": True},
        evidence_status="insufficient", review_required=True,
    )
