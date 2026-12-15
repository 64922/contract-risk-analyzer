"""执行本地提取，向审查工作流返回带原文位置、出处和规范值的结果。"""
from bisect import bisect_left
from datetime import date
from decimal import Decimal, localcontext
import re

from backend.document_structure import original_span
from contract_nlp.clauses import identify_clauses, line_segments
from contract_nlp.inference import ModelUnavailable, UNAVAILABLE_MESSAGE, load_locked_models


NUMBER = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?"
DATE = re.compile(r"(?<![0-9])([0-9]{4})(?:年([0-9]{1,2})月([0-9]{1,2})日|([-/.])([0-9]{1,2})\4([0-9]{1,2}))(?![0-9])")
CURRENCY = r"人民币|美元|[¥￥$]|CNY|USD"
AMOUNT = re.compile(rf"(?<![0-9.,+\-])(?:(?P<sign>[+-]?)(?P<currency>{CURRENCY})\s*"
                    rf"(?P<leading>[+-]?{NUMBER})(?:\s*(?P<scale>[万亿]?)[元圆]|(?P<unit>[万亿])?)"
                    rf"|(?P<trailing>[+-]?{NUMBER})\s*(?P<scale2>[万亿]?)(?P<suffix>美元|元|圆))(?![0-9])")
RATIO = re.compile(rf"(?<![0-9.,+\-])([+-]?{NUMBER})\s*%|百分之([+-]?{NUMBER}|[零〇一二两三四五六七八九十百]+(?:点[零〇一二两三四五六七八九]+)?)")
PATTERNS = {"DATE": DATE, "RATIO": RATIO, "AMOUNT": AMOUNT}
CN_NUMBERS = {digit: value for value, digit in enumerate("零一二三四五六七八九")} | {"〇": 0, "两": 2}


FINANCIAL_DIGITS = {digit: value for value, digit in enumerate("零壹贰叁肆伍陆柒捌玖")}
FINANCIAL_DIGIT = r"[壹贰叁肆伍陆柒捌玖]"
FINANCIAL_GROUP = re.compile(
    rf"(?:({FINANCIAL_DIGIT})仟)?(?:零?({FINANCIAL_DIGIT})佰)?"
    rf"(?:零?({FINANCIAL_DIGIT})拾)?(?:零?({FINANCIAL_DIGIT}))?"
)
FINANCIAL_AMOUNT = re.compile(
    rf"(?:人民币\s*)?([零壹贰叁肆伍陆柒捌玖拾佰仟万亿]+)[元圆]"
    rf"(?:(?:整|正)|(?:({FINANCIAL_DIGIT})角)?(?:零?({FINANCIAL_DIGIT})分)?)"
)


def financial_amount(text):
    match = FINANCIAL_AMOUNT.fullmatch(text)
    if match is None:
        return None
    integer, jiao, fen = match.groups()
    value = 0
    for unit, scale in (("亿", 100_000_000), ("万", 10_000), ("", 1)):
        if unit:
            group, found, rest = integer.partition(unit)
            if not found:
                continue
            integer = rest
        else:
            group = integer
        if group == "零" and value == 0 and not unit:
            continue
        if not group and value and not unit:
            continue
        if value:
            group = group.removeprefix("零")
        digits = FINANCIAL_GROUP.fullmatch(group)
        if not digits or not any(digits.groups()) or group.startswith("零"):
            return None
        value += scale * sum(FINANCIAL_DIGITS[digit] * place for digit, place in
                             zip(digits.groups(), (1000, 100, 10, 1)) if digit)
    fraction = f".{FINANCIAL_DIGITS.get(jiao, 0)}{FINANCIAL_DIGITS.get(fen, 0)}" if jiao or fen else ""
    return {"value": f"{value}{fraction}", "currency": "CNY"}


def number(text):
    return Decimal(text.replace(",", ""))


def chinese_ratio(text):
    integer, _, fraction = text.partition("点")
    value, current = 0, None
    for character in integer:
        if character in CN_NUMBERS:
            if current is not None:
                return None
            current = CN_NUMBERS[character]
        else:
            value += (1 if current is None else current) * {"十": 10, "百": 100}[character]
            current = None
    digits = "".join(str(CN_NUMBERS[character]) for character in fraction)
    return Decimal(f"{value + (current or 0)}.{digits}")


def decimal_string(value, scale):
    with localcontext() as context:
        context.prec = max(context.prec, len(value.as_tuple().digits))
        return format(value.scaleb(scale), "f")


def normalized_value(label, match):
    if label == "DATE":
        year, month, day, _, numeric_month, numeric_day = match.groups()
        try:
            return {"value": date(int(year), int(month or numeric_month), int(day or numeric_day)).isoformat()}
        except ValueError:
            return None
    if label == "AMOUNT":
        parts = match.groupdict()
        text = (parts["sign"] or "") + (parts["leading"] or parts["trailing"])
        if text[:1] in {"+", "-"} and text[1:2] in {"+", "-"}:
            return None
        scale = parts["scale"] or parts["unit"] or parts["scale2"] or ""
        currency = parts["currency"] or parts["suffix"]
        return {
            "value": decimal_string(number(text), {"": 0, "万": 4, "亿": 8}[scale]),
            "currency": "USD" if currency in {"美元", "USD", "$"} else "CNY",
        }
    percent = match[1] or match[2]
    value = number(percent) if percent[0].isascii() else chinese_ratio(percent)
    return None if value is None else {"value": decimal_string(value, -2)}


def line_entities(text, offset, predict, model):
    numeric = []
    for label, pattern in PATTERNS.items():
        for match in pattern.finditer(text.replace("−", "-")):
            value = normalized_value(label, match)
            if value is not None:
                numeric.append({"label": label, "start": offset + match.start(), "end": offset + match.end(),
                                "source": "rule", "normalized": value})
    numeric.sort(key=lambda item: item["start"])
    ends = [item["end"] for item in numeric]
    for entity in predict(text, offset):
        # 可确定的数字原文格式补足模型漏掉的单位，保留规则或模型来源。
        if entity["label"] in {"AMOUNT", "DATE", "RATIO", "DURATION"}:
            index = bisect_left(ends, entity["start"] + 1)
            if index < len(numeric) and numeric[index]["start"] < entity["end"]:
                if (numeric[index]["label"], numeric[index]["start"], numeric[index]["end"]) == (
                        entity["label"], entity["start"], entity["end"]):
                    numeric[index]["source"] = model
                continue
        if entity["text"].strip():
            value = financial_amount(entity["text"]) if entity["label"] == "AMOUNT" else None
            yield entity | {"source": model, "normalized": value}
    yield from numeric


def extract_review(body, parsed, storage):
    if storage is None:
        return {"status": "unavailable", "message": UNAVAILABLE_MESSAGE}
    try:
        models = load_locked_models(storage)
    except ModelUnavailable:
        return {"status": "unavailable", "message": UNAVAILABLE_MESSAGE}

    normalized = parsed["normalized_text"]

    def restore(item):
        start, end = original_span(parsed, item["start"], item["end"])
        return item | {"start": start, "end": end, "text": body[start:end]}

    # 模型在行内长文本的重叠窗口按中心区域合并字符预测，随后只解码一次。
    # 按绝对跨度与类别唯一化，保留正文中不同位置出现的同一文本。
    found = {}
    for start, _, line in line_segments(normalized):
        for entity in line_entities(line, start, models.predict, models.provenance["entity_model"]):
            original = restore(entity)
            found[original["start"], original["end"], original["label"]] = original
    clauses = []
    for clause in identify_clauses(normalized, models.classify):
        clause.pop("entities")
        clauses.append(restore(clause))
    return {
        "status": "available", "models": models.provenance,
        "entities": [found[key] for key in sorted(found)], "clauses": clauses,
    }
