"""需要比较数值或合并多个证据位置的规则。"""
from decimal import Decimal
import re

from backend.rule_catalog import PAID, Rule


MAX_PAYMENT_DAYS = 30
MAX_ADVANCE = Decimal("0.50")
NUMERIC_SOURCE = "契衡 V2 签约前业务核对清单 v1，见 docs/risk-rules.md"
DATE_CONTEXT = r"(?:合同|服务|租赁|履行)(?:期限|期间)?"


def long_payment(context):
    for row in context.rows:
        match = re.search(
            r"(?:交付|交货|验收合格|收到发票|开票)后\s*([0-9]{1,5})\s*(?:个)?(?:自然)?日内"
            r"\s*(?:一次性)?(?:付款|支付|付清|结算)", row.scan)
        if match and int(match[1]) > MAX_PAYMENT_DAYS:
            yield (row,), f"约定 {match[1]} 日内付款，超过 {MAX_PAYMENT_DAYS} 日的回款复核线。"


def advance_ratio(context):
    for row, entity, prefix in context.values("RATIO", "PAYMENT"):
        if (re.search(r"(?:预付款|首付款)(?:比例)?\s*(?:为|占|：|:)?\s*合同总价的\s*$", prefix)
                and Decimal(entity["normalized"]["value"]) > MAX_ADVANCE):
            yield (row,), "明确约定的预付款比例超过 50% 的付款复核线。"


def stage_total(context):
    stages = {}
    for row, entity, prefix in context.values("RATIO", "PAYMENT"):
        match = re.search(r"(首期|第二期|第三期|第四期|尾款)(?:付款|支付)?(?:比例)?\s*(?:为|占|：|:)?\s*"
                          r"合同总价的\s*$", prefix)
        if match:
            stages.setdefault(match[1], []).append((row, Decimal(entity["normalized"]["value"])))
    middle = tuple(label for label in ("第二期", "第三期", "第四期") if label in stages)
    if ("首期" not in stages or "尾款" not in stages or
            middle != ("第二期", "第三期", "第四期")[:len(middle)] or
            any(len(items) != 1 for items in stages.values())):
        return
    ordered = [stages[label][0] for label in ("首期", *middle, "尾款")]
    if [row.start for row, _ in ordered] != sorted(row.start for row, _ in ordered):
        return
    total = sum(value for _, value in ordered)
    if total != 1:
        yield tuple(dict.fromkeys(row for row, _ in ordered)), f"可定位的首期至尾款比例合计为 {total * 100:f}%，未等于 100%。"


def inverted_dates(context):
    found = {}
    pattern = rf"{DATE_CONTEXT}(?P<kind>开始|起始|生效|届满|截止|终止)(?:日期|时间)?\s*(?:为|自|：|:)?\s*$"
    for row, entity, prefix in context.values("DATE", "PERFORMANCE", "TERMINATION"):
        match = re.search(pattern, prefix)
        if match:
            moment = "start" if match["kind"] in {"开始", "起始", "生效"} else "end"
            subject = match.group()[:match.start("kind") - match.start()]
            found.setdefault(subject, {"start": [], "end": []})[moment].append((row, entity["normalized"]["value"]))
    for pair in found.values():
        if len(pair["start"]) != 1 or len(pair["end"]) != 1:
            continue
        start_row, start = pair["start"][0]
        end_row, end = pair["end"][0]
        if end < start:
            yield tuple(dict.fromkeys((start_row, end_row))), f"同一事项的截止日 {end} 早于起始日 {start}。"


def competing_disputes(context):
    # 仅比较两个无选择条件、针对全部合同争议、明确排他的救济约定。
    scope = r"因本合同产生的(?:一切|全部)争议\s*"
    arbitration_text = r"(?:均|仅)(?:提交|提请)[^，,：:]{1,24}(?:仲裁委员会|仲裁院)仲裁"
    court_text = r"(?:由|向)[^，,：:]{1,24}人民法院(?:管辖|起诉)"
    arbitration, court = [], []
    for row in context.rows:
        after_arbitration = False
        for sentence in row.sentences():
            text = sentence.scan.rstrip("。;!?")
            is_arbitration = re.fullmatch(scope + arbitration_text, text) is not None
            if is_arbitration:
                arbitration.append(sentence)
            if (re.fullmatch(scope + r"(?:均|仅|专属)" + court_text, text)
                    or (after_arbitration and re.fullmatch("专属" + court_text, text))):
                court.append(sentence)
            after_arbitration = is_arbitration
    if arbitration and court:
        yield (arbitration[0], court[0]), "同一范围的全部争议分别被指定为仲裁和法院诉讼，请核实适用顺序及双方约定。"


# 支付期限的纯文字表达和同范围争议的明确冲突可在模型缺席时独立核实。
COMPLEX_RULES = (
    (Rule("PAY-02", "payment", "付款周期较长", "medium", PAID, "recipient", NUMERIC_SOURCE),
     long_payment, False),
    (Rule("PAY-03", "payment", "预付款比例较高", "medium", PAID, "payer", NUMERIC_SOURCE),
     advance_ratio, True),
    (Rule("PAY-04", "payment", "完整分期比例合计有差异", "high", PAID, source=NUMERIC_SOURCE),
     stage_total, True),
    (Rule("TIM-01", "performance", "同一事项的起止日期倒置", "high", source=NUMERIC_SOURCE),
     inverted_dates, True),
    (Rule("DIS-03", "dispute", "合同争议处理方式冲突", "high"), competing_disputes, False),
)
