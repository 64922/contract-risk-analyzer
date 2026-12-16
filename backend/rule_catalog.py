"""本地规则声明。阈值依据及适用范围见 docs/risk-rules.md。"""
from dataclasses import dataclass
import re


VERSION = "local-rules-1"
ALL = ("sale", "service", "lease", "other")
PAID = ("sale", "service", "lease")
DELIVERABLE = ("sale", "service")
BUSINESS = "契衡 V2 签约前业务核对清单 v1"


@dataclass(frozen=True)
class Rule:
    id: str
    category: str
    title: str
    severity: str
    types: tuple[str, ...] = ALL
    party: str = "both"
    source: str = BUSINESS


@dataclass(frozen=True)
class TextRule:
    rule: Rule
    expression: re.Pattern


def text_rule(rule, expression):
    return TextRule(rule, re.compile(expression))


TEXT_RULES = (
    text_rule(Rule("PAY-01", "payment", "付款期限待确定", "medium", PAID, "recipient"),
              r"(?:付款|支付|付清|结算|租金)(?:日期|期限|时间|周期).{0,8}(?:另[行议]|待定|未定)"),
    text_rule(Rule("PAY-06", "payment", "回款依赖第三方到账", "high", PAID, "recipient"),
              r"(?:收到|收取)(?:第三方|上游|业主).{0,12}(?:款项|付款|货款|服务费).{0,8}(?:才|后方可|后再)(?:支付|付款|结算)"),
    text_rule(Rule("ACC-01", "acceptance", "验收标准待确定", "medium", DELIVERABLE, "payer"),
              r"(?:验收|验收质量)(?:标准|依据).{0,8}(?:另[行议]|待定|未定)"),
    text_rule(Rule("ACC-02", "acceptance", "无条件视为验收合格", "high", DELIVERABLE, "payer"),
              r"(?:无需|无须|不经)(?:进行)?(?:任何)?(?:验收|检验).{0,10}(?:直接)?视为(?:验收|检验)?(?:通过|合格)"),
    text_rule(Rule("BRE-01", "breach", "违约责任完全排除", "high", party="counterparty"),
              r"(?P<actor>甲方|乙方).{0,12}(?:无需|无须|不)(?:对任何.{0,8})?承担(?:任何|全部)违约责任"),
    text_rule(Rule("BRE-02", "breach", "违约费用计收无上限", "medium", party="counterparty"),
              r"(?P<actor>甲方|乙方).{0,18}(?:收取|计收)(?:违约金|滞纳金).{0,8}(?:不设|没有|无)上限"),
    text_rule(Rule("TER-01", "termination", "单方可无因解除且无需通知", "high", party="counterparty"),
              r"(?P<actor>甲方|乙方).{0,8}(?:有权|可)随时(?:解除|终止).{0,10}(?:无需|无须|不必)通知"),
    text_rule(Rule("TER-02", "termination", "解除后已付款项一律不退", "high", PAID, "payer"),
              r"(?:解除|终止).{0,12}(?:已付|支付的|预付).{0,12}(?:一律|概)(?:不予|不)退"),
    text_rule(Rule("CON-01", "confidentiality", "保密范围待确定", "medium"),
              r"(?:保密|秘密信息)(?:范围|定义).{0,8}(?:另[行议]|待定|未定)"),
    text_rule(Rule("CON-02", "confidentiality", "一方可无条件披露对方保密信息", "high", party="counterparty"),
              r"(?P<actor>甲方|乙方).{0,8}(?<![不无非没])(?:有权|可)(?:任意|无条件)(?:公开|披露)(?:对方|乙方|甲方)(?:的)?(?:保密信息|商业秘密)"),
    text_rule(Rule("DIS-01", "dispute", "争议解决机构待确定", "medium"),
              r"(?:仲裁机构|仲裁委员会|管辖法院|争议解决方式).{0,8}(?:另[行议]|待定|未定)"),
    text_rule(Rule("SAL-01", "performance", "交货地点待确定", "medium", ("sale",)),
              r"(?:交货|交付|送货)地点.{0,8}(?:另[行议]|待定|未定)"),
    text_rule(Rule("SVC-01", "performance", "服务范围待确定", "medium", ("service",)),
              r"(?:服务|工作)范围.{0,8}(?:另[行议]|待定|未定)"),
    text_rule(Rule("LSE-01", "performance", "租赁物维修责任待确定", "medium", ("lease",)),
              r"(?:维修|修缮)(?:责任|义务|费用承担).{0,8}(?:另[行议]|待定|未定)"),
    text_rule(Rule("LSE-02", "payment", "租赁押金退还期限待确定", "medium", ("lease",), "payer"),
              r"(?:押金|保证金)(?:的)?退还(?:日期|期限|时间).{0,8}(?:另[行议]|待定|未定)"),
)


@dataclass(frozen=True)
class MissingRule:
    rule: Rule
    label: str
    cue: re.Pattern
    related: tuple[str, ...]


MISSING_RULES = (
    MissingRule(Rule("PAY-05", "payment", "未定位付款约定", "high", PAID), "PAYMENT",
                re.compile(r"支付|付款|租金|价款|汇款|结算|结清|货款|服务费|无偿|免费"), ("PERFORMANCE",)),
    MissingRule(Rule("ACC-03", "acceptance", "未定位验收约定", "medium", DELIVERABLE), "ACCEPTANCE",
                re.compile(r"验收|验货|检验|签收|核验|试机"), ("PERFORMANCE",)),
    MissingRule(Rule("DIS-02", "dispute", "未定位争议解决约定", "medium"), "DISPUTE",
                re.compile(r"争议|纠纷|管辖|法院|仲裁"), ("TERMINATION", "BREACH")),
    MissingRule(Rule("BRE-03", "breach", "未定位违约责任约定", "medium"), "BREACH",
                re.compile(r"违约|滞纳金|赔偿|补救|承担损失"), ("PERFORMANCE", "TERMINATION")),
    MissingRule(Rule("TER-03", "termination", "未定位解除约定", "low", PAID), "TERMINATION",
                re.compile(r"解除|终止|提前退租"), ("PERFORMANCE", "BREACH")),
)
