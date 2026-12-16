"""合同问答的范围检索：只读取当前任务合同与允许的公开知识库，并校验引用锚点。"""
from __future__ import annotations

from bisect import bisect_right
from copy import deepcopy
import logging
from time import monotonic
import unicodedata

from backend.agents.evidence import quote_for, validate_citation
from backend.cloud.redaction import SensitiveValues, redact
from backend.document_structure import text_structure
from contract_knowledge.text import tokenize
from contract_nlp.clauses import line_segments


logger = logging.getLogger(__name__)
MAX_QUESTION = 300
MAX_QUESTION_FRAGMENT = 250
MAX_EXCERPT = 300
MAX_QUOTE = 160
MAX_ANSWER = 1500
MAX_FRAGMENTS = 3
MAX_FRAGMENT_CHARS = 400
MAX_TOTAL_FRAGMENT_CHARS = 600

_STOP_TOKENS = frozenset({
    "的", "了", "是", "在", "和", "与", "及", "或", "为", "对", "将", "按", "应", "应当",
    "需", "须", "有", "吗", "呢", "什么", "多少", "多久", "何时", "如何", "怎么", "怎样",
    "是否", "哪些", "这个", "这份", "一份", "请", "说明", "介绍", "一下", "条款", "规定",
    "问题", "合同", "本合同", "双方", "甲方", "乙方", "内容",
})
# (本地问题命中词, 用于合同原文定位与相关词扩展的固定词)
_TOPICS = (
    (("金额", "价款", "总价", "多少钱", "价格", "费用", "报价"),
     ("金额", "价款", "总价", "人民币", "费用")),
    (("保密", "秘密", "披露", "泄露"),
     ("保密", "商业秘密", "披露", "秘密")),
    (("违约金", "违约", "赔偿", "责任"),
     ("违约", "违约金", "违约责任", "赔偿", "损失")),
    (("期限", "多久", "何时", "日期", "时间", "有效期"),
     ("期限", "有效期", "付款期限")),
    (("付款", "支付", "回款", "货款", "尾款"),
     ("付款", "支付", "货款", "尾款")),
    (("验收", "合格", "检验", "查验"),
     ("验收", "检验", "合格")),
    (("解除", "终止", "撤销"),
     ("解除", "终止", "双方协商")),
    (("争议", "诉讼", "仲裁", "管辖", "法院"),
     ("争议", "协商", "诉讼", "仲裁", "法院")),
    (("履行", "交付", "服务", "货物", "供货"),
     ("履行", "交付", "货物", "服务")),
    (("租金", "押金", "租赁", "退租"),
     ("租金", "押金", "场地", "返还", "交付")),
    (("主体", "名称", "谁"),
     ("甲方", "乙方", "主体", "名称")),
)
# 固定且可通过脱敏边界的问题要点短语（不含用户自由文本、数字或标识信息）。
_FOCUS_PHRASES = (
    (("金额", "价款", "总价", "多少钱", "价格", "费用", "报价"), "合同、金额、费用"),
    (("保密", "秘密", "披露", "泄露"), "保密、信息、义务"),
    (("违约金", "违约", "赔偿", "责任"), "违约、违约金、违约责任"),
    (("期限", "多久", "何时", "日期", "时间", "有效期"), "期限、付款期限、日"),
    (("付款", "支付", "回款", "货款", "尾款"), "付款、支付、货款、期限"),
    (("验收", "合格", "检验", "查验"), "验收、合格、交付"),
    (("解除", "终止", "撤销"), "解除、终止、双方协商"),
    (("争议", "诉讼", "仲裁", "管辖", "法院"), "争议、协商、诉讼、仲裁"),
    (("履行", "交付", "服务", "货物", "供货"), "履行、交付、货物、服务"),
    (("租金", "押金", "租赁", "退租"), "租金、押金、场地、返还"),
    (("主体", "名称", "谁"), "甲方、乙方、主体、名称"),
)
_SAFE_WORDS = "合同 约定"


def normalize_question(raw: object) -> str:
    if not isinstance(raw, str):
        raise ValueError("请输入有效的合同问题。")
    question = raw.strip()
    if not question or len(question) > MAX_QUESTION:
        raise ValueError(f"请输入 1 至 {MAX_QUESTION} 字的合同问题。")
    if any((ord(char) < 32 and char not in "\r\n\t") or ord(char) == 127 for char in question):
        raise ValueError("合同问题包含无效控制字符，请重新输入。")
    return question


def _normalized(text: str) -> str:
    return unicodedata.normalize("NFKC", text).lower()


def _query_terms(question: str) -> tuple[set[str], list[str]]:
    tokens = {
        token for token in tokenize(question)
        if token and token not in _STOP_TOKENS
    }
    expansions: list[str] = []
    for triggers, terms in _TOPICS:
        if any(trigger in question for trigger in triggers):
            for term in terms:
                if term not in expansions:
                    expansions.append(term)
    return tokens, expansions


def question_focus(question: str, sensitive: SensitiveValues) -> str:
    """把自由问题转换成本机脱敏边界内的问题片段或固定要点短语。"""
    text = " ".join(question.split())
    if (
        0 < len(text) <= MAX_QUESTION_FRAGMENT and "\n" not in text and "\r" not in text
        and "\t" not in text and redact((text,), sensitive) is not None
    ):
        return text
    phrases: list[str] = []
    for triggers, phrase in _FOCUS_PHRASES:
        if any(trigger in question for trigger in triggers):
            phrases.append(phrase)
    candidate = "，".join(phrases)[:MAX_QUESTION_FRAGMENT] if phrases else "合同、约定"
    if redact((candidate,), sensitive) is not None:
        return candidate
    if redact((_SAFE_WORDS,), sensitive) is not None:
        return _SAFE_WORDS
    return "合同"


def _segments_for(body: str, parsed: dict | None) -> list[dict]:
    segments = (parsed or {}).get("segments") if isinstance(parsed, dict) else None
    if isinstance(segments, list) and segments:
        return segments
    return text_structure(body, legacy=True)["segments"]


def segment_row(segments: list[dict], start: int, end: int) -> int | None:
    if not segments:
        return None
    starts = [segment["original"][0] for segment in segments]
    index = bisect_right(starts, start) - 1
    if index < 0:
        index = 0
    for row in range(index, min(len(segments), index + 2)):
        segment = segments[row]
        left, right = segment["original"]
        if left <= start and end <= right:
            return row
    return None


def _paragraph(segment: dict, row: int) -> dict:
    page = segment.get("page")
    anchor = f"第{page}页" if page is not None else f"第{segment.get('paragraph') or row + 1}段"
    pieces = [anchor]
    if segment.get("chapter"):
        pieces.append(str(segment["chapter"]))
    if segment.get("kind") == "table":
        pieces.append("表格")
    return {
        "row": row,
        "label": " · ".join(pieces),
        "chapter": segment.get("chapter"),
        "kind": segment.get("kind"),
        "page": page,
        "paragraph": segment.get("paragraph"),
        "start": segment["original"][0],
        "end": segment["original"][1],
    }


def _clip_excerpt(body: str, start: int, end: int, text: str, terms: list[str]) -> tuple[int, int, str]:
    if len(text) <= MAX_EXCERPT:
        return start, end, text
    focus = None
    normalized = _normalized(text)
    for term in terms:
        found = normalized.find(_normalized(term))
        if found >= 0 and (focus is None or found < focus):
            focus = found
    if focus is None:
        focus = 0
    window_start = max(0, focus - 60)
    window_end = min(len(text), window_start + MAX_EXCERPT)
    window_start = max(0, window_end - MAX_EXCERPT)
    piece = text[window_start:window_end]
    ltrim = len(piece) - len(piece.lstrip())
    rtrim = len(piece) - len(piece.rstrip())
    window_start += ltrim
    window_end -= rtrim
    return start + window_start, start + window_end, body[start + window_start:start + window_end]


def contract_anchor_valid(body: str, parsed: dict | None, start: object, end: object, text: object) -> bool:
    if (
        not isinstance(body, str) or not isinstance(parsed, (dict, type(None)))
        or not isinstance(start, int) or isinstance(start, bool)
        or not isinstance(end, int) or isinstance(end, bool)
        or not isinstance(text, str) or not text
        or not 0 <= start < end <= len(body) or body[start:end] != text
    ):
        return False
    segments = _segments_for(body, parsed)
    return segment_row(segments, start, end) is not None


def find_contract_citations(body: str, parsed: dict | None, question: str, *, limit: int = 3) -> list[dict]:
    segments = _segments_for(body, parsed)
    query_tokens, expansions = _query_terms(question)
    probe = sorted(query_tokens | set(expansions), key=len, reverse=True)
    if not probe:
        return []
    scored = []
    for start, end, text in line_segments(body):
        normalized = _normalized(text)
        score = sum(3 for token in query_tokens if token in normalized)
        score += sum(2 for term in expansions if _normalized(term) in normalized)
        if score <= 0:
            continue
        row = segment_row(segments, start, end)
        if row is None:
            continue
        scored.append((-score, start, end, text, row))
    scored.sort(key=lambda item: (item[0], item[1]))
    citations: list[dict] = []
    seen: set[tuple[int, int]] = set()
    for _score, start, end, text, row in scored:
        if segments[row].get("kind") == "heading":
            continue
        anchor_start, anchor_end, anchor_text = _clip_excerpt(body, start, end, text, probe)
        if not anchor_text or (anchor_start, anchor_end) in seen:
            continue
        if body[anchor_start:anchor_end] != anchor_text:
            continue
        segment = segments[row]
        if not (segment["original"][0] <= anchor_start < anchor_end <= segment["original"][1]):
            continue
        seen.add((anchor_start, anchor_end))
        citations.append({
            "kind": "contract",
            "id": f"contract-{anchor_start}-{anchor_end}",
            "start": anchor_start,
            "end": anchor_end,
            "text": anchor_text,
            "paragraph": _paragraph(segment, row),
        })
        if len(citations) >= limit:
            break
    return citations


def _relevant_knowledge(item: dict, probe_terms: set[str]) -> bool:
    if not probe_terms:
        return True
    text = _normalized(" ".join([
        str(item.get("title", "")), str(item.get("body", "")), str(item.get("applicable_conditions", "")),
    ]))
    return any(_normalized(term) in text for term in probe_terms)


def find_knowledge_citations(
    searcher, question: str, contract_type: str, *, limit: int = 3, contract_text: str = "",
) -> list[dict]:
    knowledge_type = contract_type if contract_type in {"sale", "service", "lease"} else "common"
    results = searcher.search(question, mode="hybrid", contract_type=knowledge_type, limit=max(limit * 2, 6))
    query_tokens, expansions = _query_terms(question)
    probe_terms = query_tokens | set(expansions)
    citations: list[dict] = []
    seen: set[str] = set()
    for snapshot in results:
        if not isinstance(snapshot, dict):
            continue
        item_id = snapshot.get("id")
        if not isinstance(item_id, str) or not item_id or item_id in seen:
            continue
        try:
            real = searcher.get_item(item_id)
        except Exception:
            continue
        ok, _reason = validate_citation(
            real, snapshot, item_id, contract_type,
            evidence_text=contract_text, strict_fields=True,
        )
        if not ok or not isinstance(real, dict):
            continue
        if not _relevant_knowledge(real, probe_terms):
            continue
        quote = quote_for(real.get("body"), MAX_QUOTE)
        if quote is None:
            continue
        source = deepcopy(real["source"])
        citations.append({
            "kind": "knowledge",
            "id": f"knowledge-{item_id}",
            "item_id": item_id,
            "title": real["title"],
            "category": real["category"],
            "version": real["version"],
            "clause_anchor": real["clause_anchor"],
            "applicable_conditions": real["applicable_conditions"],
            "quote": quote,
            "source": source,
            "source_verified": True,
        })
        seen.add(item_id)
        if len(citations) >= limit:
            break
    return citations


def local_retrieval(
    *, body: str, parsed: dict | None, question: str, contract_type: str,
    searcher_loader, review_id: str = "",
) -> dict:
    started = monotonic()
    contract_citations = find_contract_citations(body, parsed, question, limit=3)
    retrieval = {
        "mode": "hybrid", "version": None, "status": "completed",
        "contract_hits": len(contract_citations), "knowledge_hits": 0, "note": "",
    }
    knowledge_citations: list[dict] = []
    try:
        searcher = searcher_loader()
        verified = getattr(searcher, "verified", None)
        retrieval["version"] = getattr(verified, "version", None)
        knowledge_citations = find_knowledge_citations(
            searcher, question, contract_type, limit=3, contract_text=body,
        )
        retrieval["knowledge_hits"] = len(knowledge_citations)
        if contract_citations or knowledge_citations:
            retrieval["note"] = "已在本机检索当前合同原文与知识库。"
        else:
            retrieval["note"] = "未在当前合同或知识库检索到直接相关资料。"
    except Exception as error:
        retrieval["status"] = "failed"
        retrieval["note"] = "法律知识库检索不可用，未附知识来源。"
        logger.info("合同问答知识检索失败 review=%s error=%s", review_id, type(error).__name__)
    logger.info(
        "合同问答本机检索 review=%s contract=%s knowledge=%s status=%s elapsed_ms=%s",
        review_id, len(contract_citations), len(knowledge_citations), retrieval["status"],
        max(0, round((monotonic() - started) * 1000)),
    )
    return {
        "contract_citations": contract_citations,
        "knowledge_citations": knowledge_citations,
        "retrieval": retrieval,
        "elapsed_ms": max(0, round((monotonic() - started) * 1000)),
    }


def build_local_summary(
    question: str, contract_citations: list[dict], knowledge_citations: list[dict],
) -> str:
    lines: list[str] = []
    if contract_citations:
        lines.append("本机检索到的当前合同原文：")
        for citation in contract_citations[:3]:
            lines.append(f"- {citation['paragraph']['label']}：{citation['text']}")
    else:
        lines.append("未在当前合同中检索到与该问题直接相关的原文片段。")
    if knowledge_citations:
        lines.append("本机知识库相关资料：")
        for citation in knowledge_citations[:2]:
            summary = str(citation["source"].get("summary", "")).strip()
            if len(summary) > 120:
                summary = summary[:120] + "…"
            lines.append(
                f"- 《{citation['title']}》{citation['clause_anchor']}（{citation['version']}）：{summary}"
            )
    else:
        lines.append("本机知识库未检索到直接相关资料。")
    lines.append("以上仅为本机检索线索，未生成云端综合回答；请人工核对原文与来源，不构成法律意见。")
    return "\n".join(lines)[:MAX_ANSWER]


def select_outbound_fragments(
    question: str, contract_citations: list[dict], sensitive: SensitiveValues,
) -> tuple[tuple[str, ...] | None, list[dict], str | None]:
    """选择最多三个经本地脱敏校验的单行片段；返回 (片段, 对应合同引用, 失败原因)。"""
    question_fragment = question_focus(question, sensitive)
    fragments = [question_fragment]
    chosen: list[dict] = []
    total = len(question_fragment)
    for citation in contract_citations:
        text = citation.get("text")
        if (
            not isinstance(text, str) or not text or len(text) > MAX_FRAGMENT_CHARS
            or any(char in text for char in "\n\r\t")
            or len(chosen) >= 2
        ):
            continue
        if total + len(text) > MAX_TOTAL_FRAGMENT_CHARS:
            continue
        if redact((text,), sensitive) is None:
            continue
        fragments.append(text)
        chosen.append(citation)
        total += len(text)
    if not chosen:
        return None, [], "unsafe_fragments"
    candidate = tuple(fragments)
    if len(candidate) > MAX_FRAGMENTS or redact(candidate, sensitive) is None:
        return None, [], "unsafe_fragments"
    return candidate, chosen, None
