"""九个独立仿真模板。方括号字段由程序填充并同步标注。"""

import random
import re

from .annotation import make_clause

FIELD_LABELS = {
    "buyer": "PARTY", "seller": "PARTY", "amount": "AMOUNT", "date": "DATE",
    "duration": "DURATION", "ratio": "RATIO", "item": "SUBJECT", "place": "LOCATION",
}
FIELD = re.compile(r"\[([a-z]+)\]")
PAY = ("PAYMENT",)
DO = ("PERFORMANCE",)
ACCEPT = ("ACCEPTANCE",)
BREACH = ("BREACH",)
SECRET = ("CONFIDENTIALITY",)
END = ("TERMINATION",)
DISPUTE = ("DISPUTE",)

# 各家族拥有独立场景与条款结构，数字和虚构名称替换始终留在原组。
TEMPLATES = {
    "sales-equipment": ("sales", "离心调试台", (
        ((), "工业设备购置书\n订购人：[buyer]；制造方：[seller]。"),
        (DO, "制造方须在[date]之前将[item]运至[place]，装卸及试机由制造方安排。"),
        (ACCEPT, "在现场通电试机，双方记录连续运转情况并在交付单签字。"),
        (PAY + BREACH, "交付单签署后[duration]内结清设备款[amount]。逾期每日按欠款的[ratio]计收违约金。"),
        (SECRET, "调试参数和设备原理图仅可供项目技术人员查阅。"),
        (END, "设备两次调试仍无法达到工况要求，订购人可书面通知解除。"),
        (DISPUTE, "设备交付争议协商不成的，向交货地有管辖权的法院起诉。"),
    )),
    "sales-farm": ("sales", "烘干紫谷", (
        ((), "[seller]收获季订单　认购方为[buyer]。"),
        (PAY, "本季锁价为[amount]，认购方在订货当日通过网银缴款。"),
        (DO + ACCEPT, "采收批次于[date]送达[place]。门岗过磅后，仓管员按留样测[item]含水率。"),
        (BREACH + END, "超过[duration]仍无法补齐缺量的，认购方可撤销未供部分并要求赔付该批货值的[ratio]。"),
        (SECRET, "双方对种植记录和加工配方承担保密义务。"),
        (DISPUTE, "过磅结果引发的争议先提请行业协会调解，再依书面约定仲裁。"),
    )),
    "sales-office": ("sales", "归档装订组件", (
        ((), "办公耗材定购确认单\n采购单位为[buyer]，经销单位为[seller]。"),
        (DO, "经销单位按清单把[item]送进[place]物资间，预约日期为[date]。"),
        (ACCEPT + PAY, "按单逐箱清点合格即确认收货，采购单位确认后[duration]内汇付[amount]。"),
        (PAY + BREACH, "无理由拒付的，另加发票余额[ratio]作为违约金。"),
        (END, "开票前可协商撤回尚未出库的数量。"),
        (DISPUTE, "交接单争议提交采购单位所在地人民法院审理。"),
        (SECRET, "经销单位不得披露采购人员名单和办公场所平面图。"),
    )),
    "service-software": ("service", "巡检数据整理服务", (
        ((), "项目委托单　委托：[buyer]　承接：[seller]。"),
        (DO + SECRET, "承接方赴[place]实施[item]并隔离客户资料，禁止将原始文件带离项目网络。"),
        (ACCEPT, "[date]进行成果抽检，随机选择三十条记录与纸质原件比对。"),
        (PAY + BREACH, "确认合格后[duration]内支付[amount]，拖欠款项须另付本金[ratio]的违约金。"),
        (END, "私自转包即构成委托方单方终止的事由。"),
        (DISPUTE, "成果验收争议交由签约地仲裁委员会裁决。"),
    )),
    "service-maintenance": ("service", "冷链测温巡护", (
        ((), "设施委保事项　值守单位[seller]，申报单位[buyer]。"),
        (DO, "自[date]到[place]启动[item]；高温告警应在[duration]内处置。"),
        (PAY, "季度巡护预算为[amount]，每季据工单和票据报付。"),
        (ACCEPT, "月末提报巡护记录，申报单位按点位逐个检查记录是否齐备。"),
        (BREACH + END, "频繁漏报将扣减当月巡护费[ratio]，再次漏报可撤销委保。"),
        (DISPUTE, "如协商未果，任何一方得申请属地法院裁判。"),
        (SECRET, "设施钥匙编码及现场监控图像禁止对外传播。"),
    )),
    "service-event": ("service", "研讨会现场统筹", (
        ((), "活动委办清单\n主办单位为[buyer]，协力单位为[seller]。"),
        (PAY + BREACH, "执行费为[amount]，超出[duration]未拨付则追加价款[ratio]为滞纳费用。"),
        (DO, "协力单位于[date]到[place]完成[item]，备妥签到台和入场指引。"),
        (ACCEPT + END, "验场时核对人员、器材和席位，缺项整改无果的主办单位可以取消委办。"),
        (SECRET, "报名联系方式仅用于安排席位，不得转发给第三方。"),
        (DISPUTE, "费用核销争议由双方指定的仲裁机构处理。"),
    )),
    "lease-residential": ("lease", "北侧单间", (
        ((), "住宅出租约定\n出租人[seller]，承租人[buyer]。"),
        (DO + ACCEPT, "[date]在[place]点交[item]并记录现有物件、水表读数及门禁卡数。"),
        (PAY + BREACH, "月租每期[amount]，超过[duration]未付则按欠付租金的[ratio]承担违约责任。"),
        (SECRET, "租客证件影像限备案人员查阅。"),
        (END, "租客擅自拆除承重构件的，房主可以提前收回房屋。"),
        (DISPUTE, "租住期间的纠纷由房屋所在地法院管辖。"),
    )),
    "lease-workshop": ("lease", "小型装配工坊", (
        ((), "场地占用合同　场地方[seller]；入驻方[buyer]。"),
        (DO, "入驻方从[date]起使用[place]的[item]，限无焊接作业。"),
        (ACCEPT, "入驻时按钥匙和消防设施清册核对，缺失事项记入交接清单。"),
        (PAY + BREACH, "入驻费共计[amount]，账单发出[duration]内到账，拖欠的须按应付额[ratio]赔偿。"),
        (END, "约满不续租时，入驻方须清走设备并腾空工位。"),
        (SECRET, "入驻方不得复制、转交园区门禁授权资料。"),
        (DISPUTE, "占用范围发生争议的，先由园区管理部门组织调解。"),
    )),
    "lease-machinery": ("lease", "搬运叉车", (
        ((), "[buyer]向设备管理人[seller]借租机械。"),
        (DO, "设备管理人于[date]在[place]提供[item]，约定租用[duration]。"),
        (ACCEPT, "领用人员须检查轮胎和刹车，查验记录双方各执一份。"),
        (PAY + BREACH, "设备收回后应向管理人交租[amount]；无故迟延归还的，另按租金[ratio]补偿。"),
        (SECRET, "承租人的作业记录由双方交接人员保管。"),
        (END, "发生故障且无法提供代机时，借租关系即行终止。"),
        (DISPUTE, "机械事故赔付的争议交设备移交地仲裁。"),
    )),
}


def render(template, values):
    pieces, spans = [], []
    cursor = length = 0
    for match in FIELD.finditer(template):
        field = match[1]
        value = values[field]
        prefix = template[cursor:match.start()]
        pieces.extend((prefix, value))
        start = length + len(prefix)
        length = start + len(value)
        spans.append((FIELD_LABELS[field], start, length))
        cursor = match.end()
    pieces.append(template[cursor:])
    return "".join(pieces), spans


def documents(source, group, seed, variants):
    _, item, template = TEMPLATES[source]
    rng = random.Random(f"{seed}:{source}")
    for number in range(variants):
        identifier = f"{source}-{number:03}"
        values = {
            "buyer": f"仿真采购方{number + 1:02}号",
            "seller": f"仿真供应方{number + 1:02}号",
            "amount": f"{rng.randrange(1, 900) * 100}元",
            "date": f"20{rng.randint(27, 39)}年{rng.randint(1, 12)}月{rng.randint(1, 28)}日",
            "duration": f"{rng.randint(2, 60)}日",
            "ratio": f"{rng.randint(1, 20)}%",
            "item": item,
            "place": f"虚构园区{rng.randrange(1, 100):02}号场地",
        }
        clauses, parts = [], []
        offset = 0
        for index, (labels, pattern) in enumerate(template):
            text, spans = render(pattern, values)
            clauses.append(make_clause(identifier, index, text, offset, labels, spans))
            parts.append(text)
            offset += len(text) + 1
        yield {"id": identifier, "source": source, **group, "text": "\n".join(parts), "clauses": clauses}
