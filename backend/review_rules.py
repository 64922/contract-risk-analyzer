"""按已确认的合同类型与立场执行本地规则，统一生成可回查的原文证据。"""
from bisect import bisect_right
from dataclasses import dataclass
import re
from unicodedata import normalize

from backend.rule_catalog import MISSING_RULES, TEXT_RULES, VERSION
from backend.rule_checks import COMPLEX_RULES
from contract_nlp.clauses import line_segments


SIDES = ("party_a", "party_b")
OTHER_SIDE = dict(zip(SIDES, reversed(SIDES)))
ACTOR = dict(zip(("甲方", "乙方"), SIDES))
PAYMENT_PENALTY = re.compile(r"违约金|滞纳金|赔偿金|罚金|赔偿款")
CONSIDERATION = re.compile(r"货款|价款|服务费|租金|合同总价|尾款|无偿|免费")
# 左边支付，右边收款。角色以任务当时确认的名称为准。
ROLES = {
    "sale": ({"买方", "买受人", "采购方", "需方"}, {"卖方", "出卖人", "供货方", "供应方", "供方", "供应商"}),
    "service": ({"委托方", "客户方", "采购方", "需求方", "服务接受方"},
                {"受托方", "服务方", "服务提供方", "服务商", "承接方", "承揽方"}),
    "lease": ({"承租方", "承租人", "租户"}, {"出租方", "出租人"}),
}


@dataclass(frozen=True)
class Row:
    start: int
    end: int
    text: str

    @property
    def scan(self):
        return normalize("NFKC", self.text)

    def anchor(self):
        return {"start": self.start, "end": self.end, "text": self.text}

    def sentences(self):
        for match in re.finditer(r"[^。；;！？!?]+[。；;！？!?]?", self.text):
            text = match.group().strip()
            if text:
                start = self.start + match.start() + len(match.group()) - len(match.group().lstrip())
                yield Row(start, start + len(text), text)


class Context:
    def __init__(self, body, parsed, extraction):
        self.body = body
        self.rows = [Row(*line) for line in line_segments(body)]
        self.starts = [row.start for row in self.rows]
        self.headings = [
            Row(start, end, body[start:end])
            for segment in parsed["segments"] if segment["kind"] == "heading"
            for start, end in (segment["original"],)
        ]
        self.available = bool(extraction and extraction["status"] == "available")
        self.labels = {}
        self.entities = extraction["entities"] if self.available else []
        for clause in extraction["clauses"] if self.available else ():
            index = bisect_right(self.starts, clause["start"]) - 1
            if index >= 0:
                row = self.rows[index]
                if row.start <= clause["start"] < clause["end"] <= row.end:
                    self.labels.setdefault(row, set()).update(clause["labels"])

    def values(self, label, *clauses):
        for entity in self.entities:
            if entity["label"] != label or not entity["normalized"]:
                continue
            index = bisect_right(self.starts, entity["start"]) - 1
            if index >= 0:
                row = self.rows[index]
                if (entity["end"] <= row.end
                        and self.labels.get(row, set()).intersection(clauses)):
                    prefix = self.body[max(row.start, entity["start"] - 96):entity["start"]]
                    yield row, entity, normalize("NFKC", prefix)

    def related_sections(self, labels):
        rows = [row for row, found in self.labels.items() if found.intersection(labels)]
        positions = [heading.start for heading in self.headings]
        relevant = {}
        for row in rows:
            index = bisect_right(positions, row.start) - 1
            anchor = self.headings[index] if index >= 0 else row
            relevant[anchor.start] = anchor
        # 首尾章节提供全文核对入口，合同可能没有标题或相关条款。
        if not relevant and self.headings:
            relevant = {row.start: row for row in (self.headings[0], self.headings[-1])}
        return sorted(relevant.values(), key=lambda row: row.start)[:4]


def role_sides(contract_type, roles):
    aliases = ROLES.get(contract_type)
    if aliases is None:
        return {}
    assigned = {}
    for side, label in zip(SIDES, roles):
        if label:
            for role, names in zip(("payer", "recipient"), aliases):
                if normalize("NFKC", label).strip() in names:
                    if role in assigned:
                        return {}
                    assigned[role] = side
    return assigned


def evaluate_rules(body, parsed, contract_type, roles, stance, extraction):
    context = Context(body, parsed, extraction)
    roles = role_sides(contract_type, roles)
    findings = []
    evaluated = []

    def applies(rule):
        if contract_type not in rule.types:
            return False
        if rule.party in {"payer", "recipient"} and roles.get(rule.party) is None:
            return False
        evaluated.append(rule.id)
        return True

    def emit(rule, rows, trigger, *, actor=None, missing_label=None):
        party = OTHER_SIDE[ACTOR[actor]] if actor else roles.get(rule.party, rule.party)
        if party != "both" and stance not in {"neutral", party}:
            return
        evidence = {"kind": "excerpt", "anchors": [row.anchor() for row in rows]}
        if missing_label:
            evidence.update(kind="missing", scope={"start": 0, "end": len(body), "clause_label": missing_label})
        findings.append({
            "rule_id": rule.id, "category": rule.category, "title": rule.title, "party": party,
            "severity": rule.severity, "source": rule.source, "trigger": trigger, "evidence": evidence,
        })

    for declaration in TEXT_RULES:
        if applies(declaration.rule):
            for row in context.rows:
                reported = set()
                for sentence in re.split(r"[。；;！？!?]", row.scan):
                    match = declaration.expression.search(sentence)
                    actor = match.groupdict().get("actor") if match else None
                    if match and actor not in reported:
                        emit(declaration.rule, (row,), f"正文明确约定「{match.group()}」。", actor=actor)
                        reported.add(actor)

    for rule, check, requires_model in COMPLEX_RULES:
        if (context.available or not requires_model) and applies(rule):
            for rows, trigger in check(context):
                emit(rule, rows, trigger)

    if context.available:
        for declaration in MISSING_RULES:
            if not applies(declaration.rule):
                continue
            if declaration.label == "PAYMENT":
                # 罚金支付与交易对价是不同义务，模型标签也可能同时命中。
                covered = any(
                    (declaration.label in context.labels.get(row, ()) and not PAYMENT_PENALTY.search(row.scan))
                    or any(
                        declaration.cue.search(sentence.scan)
                        and (not PAYMENT_PENALTY.search(sentence.scan) or CONSIDERATION.search(sentence.scan))
                        for sentence in row.sentences()
                    )
                    for row in context.rows
                )
            else:
                covered = any(declaration.label in context.labels.get(row, ()) or declaration.cue.search(row.scan)
                              for row in context.rows)
            if not covered:
                rows = context.related_sections(declaration.related)
                emit(declaration.rule, rows, f"全文未定位到可确认为「{declaration.rule.title[3:]}」的内容，请核对原件及引用附件。",
                     missing_label=declaration.label)

    roles_incomplete = contract_type in ROLES and len(roles) < 2
    message = ("已结合本地模型提取和原文执行适用规则。" if context.available
               else "本地模型不可用，仅执行可独立核实的文字及数值检查；已跳过依赖模型的检查。")
    if roles_incomplete:
        message += "付款方或收款方业务角色无法确认，已跳过相应检查。"
    return {
        "status": "available", "version": VERSION, "coverage": "full" if context.available and not roles_incomplete else "reduced",
        "message": message, "evaluated_rule_ids": sorted(evaluated), "findings": findings,
    }
