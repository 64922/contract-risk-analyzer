"""从本地快照重建市场监管部门公开示范文本。"""

import hashlib
import re
from html.parser import HTMLParser

from .annotation import make_clause

BLOCKS = {"div", "p", "br", "tr", "td", "h1", "h2", "h3", "li"}
BASE_URL = "https://htsfwb.samr.gov.cn/View?id="
USAGE = "公开供查阅下载和参照使用，保留署名与来源。本项目固定本地快照，仅输出本地语料。"
USAGE_URL = "https://htsfwb.samr.gov.cn/National"

# 渠道、发布机构和规范版本与网页核对。快照指纹由冻结后的正文计算。
SOURCES = {
    "samr-sales-2023": {
        "kind": "sales", "file": "sales.html",
        "url": BASE_URL + "8c9b5b96-d6f9-437a-b82d-7e1872ae50ab",
        "title": "京津冀地区工业品买卖合同", "version": "BTHF-2023-0102",
        "publisher": "北京市市场监督管理局、天津市市场监督管理委员会、河北省市场监督管理局",
    },
    "samr-service-2023": {
        "kind": "service", "file": "service.html",
        "url": BASE_URL + "bbcf53a7-ef29-4191-b8c4-fae70a85f284",
        "title": "医疗美容消费服务合同", "version": "市场监管总局2023版",
        "publisher": "国家市场监督管理总局",
    },
    "samr-lease-2025": {
        "kind": "lease", "file": "lease.html",
        "url": BASE_URL + "2340996b-882d-47a4-b74d-c30784628737",
        "title": "城镇房屋租赁合同", "version": "市场监管总局2025版",
        "publisher": "国家市场监督管理总局",
    },
}


class ContractBody(HTMLParser):
    def __init__(self):
        super().__init__()
        self.depth = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "div":
            if self.depth:
                self.depth += 1
            elif "samr-view-content" in dict(attrs).get("class", "").split():
                self.depth = 1
        if self.depth and tag in BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.depth and tag in BLOCKS:
            self.parts.append("\n")
        if self.depth and tag == "div":
            self.depth -= 1

    def handle_data(self, data):
        if self.depth:
            self.parts.append(data)


def source_text(raw):
    parser = ContractBody()
    parser.feed(raw.decode("utf-8-sig"))
    parser.close()
    return "\n".join(line.strip() for line in "".join(parser.parts).splitlines() if line.strip())

# 只纳入已核对条款边界的正文行。正文摘要固定后，行号始终指向同一段。
CHECKED_LINES = {
    "samr-sales-2023": {
        54: ("PAYMENT", "PERFORMANCE"), 55: ("PAYMENT",), 63: ("PERFORMANCE",),
        69: ("ACCEPTANCE",), 87: ("BREACH", "TERMINATION"), 88: ("BREACH", "TERMINATION"),
        96: ("PAYMENT", "BREACH", "TERMINATION"), 99: ("DISPUTE",), 100: ("DISPUTE",),
    },
    "samr-service-2023": {
        54: ("PAYMENT",), 63: ("TERMINATION",), 67: ("PAYMENT",), 71: ("PERFORMANCE",),
        75: ("PERFORMANCE",), 77: ("PAYMENT",), 80: ("PERFORMANCE",), 82: ("PERFORMANCE",),
        89: ("BREACH",), 95: ("ACCEPTANCE", "BREACH"), 96: ("BREACH",),
        100: ("DISPUTE",), 101: ("DISPUTE",),
    },
    "samr-lease-2025": {
        46: ("PERFORMANCE",), 53: ("PERFORMANCE",), 60: ("PERFORMANCE",), 64: ("PAYMENT",),
        73: ("PAYMENT",), 76: ("PAYMENT",), 87: ("PERFORMANCE", "BREACH", "TERMINATION"),
        88: ("PERFORMANCE", "TERMINATION"), 108: ("CONFIDENTIALITY", "BREACH"),
        110: ("PERFORMANCE",), 128: ("BREACH", "TERMINATION"), 130: ("BREACH", "TERMINATION"),
        160: ("DISPUTE",), 161: ("DISPUTE",),
    },
}

TEXT_SHA256 = {
    "samr-sales-2023": "52008bea98064bb18de1bfb47679ef49d0fd7db83a4b08dcdf0a3ba8a7e4ca8e",
    "samr-service-2023": "d7ac719f6ba3a8f81173d50a843c0400c7d67d1b9739da20f234d8d9aa4277dd",
    "samr-lease-2025": "c496a6dfb590922498cc63ea75e297c93970aa950e58b09c223ccfe5a311f142",
}

SIGNALS = {
    "PARTY": re.compile(r"甲方|乙方|买受人|出卖人"),
    "RATIO": re.compile(r"[一二三四五六七八九十百]+分之[一二三四五六七八九十]+"),
}


def document(source, group, raw):
    text = source_text(raw)
    if hashlib.sha256(text.encode("utf-8")).hexdigest() != TEXT_SHA256[source]:
        raise ValueError(f"官方正文版本有变化，请核对快照：{source}")
    clauses = []
    start = 0
    for line_no, line in enumerate(text.splitlines()):
        labels = CHECKED_LINES[source].get(line_no)
        if labels:
            entities = [
                (label, match.start(), match.end())
                for label, pattern in SIGNALS.items()
                for match in pattern.finditer(line)
            ]
            clauses.append(make_clause(source, len(clauses), line, start, labels, entities))
        start += len(line) + 1
    return {"id": source, "source": source, **group, "text": text, "clauses": clauses}
