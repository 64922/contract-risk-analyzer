"""不依赖训练数据的条款要素和关键条款规则基线。"""

import re

_NUMBER = r"[0-9０-９]+(?:[.．][0-9０-９]+)?"
_PATTERNS = (
    ("DATE", r"[0-9０-９]{4}年[0-9０-９]{1,2}月[0-9０-９]{1,2}日|[0-9]{4}[-/][0-9]{1,2}[-/][0-9]{1,2}"),
    ("RATIO", rf"{_NUMBER}[%％]|百分之[零一二三四五六七八九十百]+"),
    ("AMOUNT", rf"(?:人民币|[¥￥])?{_NUMBER}(?:亿|万)?(?:元|圆|万元|美元)|[¥￥]{_NUMBER}"),
    ("DURATION", rf"(?:{_NUMBER}|[零一二两三四五六七八九十百]+)(?:个工作日|工作日|个月|小时|日|天|周|月|年)"),
    ("PARTY", r"(?<=[：:])[^，。,；;\n：:]{2,35}(?:有限公司|有限责任公司|合作社)|甲方|乙方|买方|卖方|出租方|承租方"),
    ("SUBJECT", r"(?:标的|货物|租赁物|服务内容)[为：:]\s*([^。，；：\n]+)"),
    ("LOCATION", r"(?:交付地点|履行地点|服务地点|地址)[为：:]\s*([^。，；：\n]+)"),
)
_RULES = [(label, re.compile(pattern)) for label, pattern in _PATTERNS]
_CLAUSES = {
    "PAYMENT": r"支付|付款|价款|结算|预付|押金|租金|收款",
    "PERFORMANCE": r"交付|交货|履行|服务|交接|送达|施工|供货|维保|维修|使用",
    "ACCEPTANCE": r"验收|检验|质量标准|签收|确认单",
    "BREACH": r"违约|逾期|赔偿|赔付|罚款|损失|迟延",
    "CONFIDENTIALITY": r"保密|秘密|披露|泄露|未经授权",
    "TERMINATION": r"解除|终止|解约|退租",
    "DISPUTE": r"争议|纠纷|仲裁|人民法院|诉讼",
}


def predict(text, offset=0):
    entities = []
    for label, pattern in _RULES:
        for match in pattern.finditer(text):
            start, end = match.span(1 if match.lastindex else 0)
            start += offset
            end += offset
            if any(start < span["end"] and end > span["start"] for span in entities):
                continue
            entities.append({
                "label": label, "start": start, "end": end,
                "text": text[start - offset:end - offset],
            })
    return sorted(entities, key=lambda span: span["start"])


def clause_labels(text):
    return [label for label, pattern in _CLAUSES.items() if re.search(pattern, text)]
