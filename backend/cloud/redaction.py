from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field


@dataclass(frozen=True)
class SensitiveValues:
    parties: tuple[str, ...] = field(default=(), repr=False)
    contacts: tuple[str, ...] = field(default=(), repr=False)
    banking: tuple[str, ...] = field(default=(), repr=False)
    other: tuple[str, ...] = field(default=(), repr=False)
    empty_categories_verified: bool = False


# 有限的合同词汇用于验证剩余内容。遇到新语义时扩展经审查的词汇，避免放行任意汉字。
_WORDS = """
甲方 乙方 双方 本合同 合同 当事人 买方 卖方 出租方 承租方 服务方
应 应当 需 须 为 是 在 内 后 前 于 自 至 与 及 向 由 的 将 按
付款 支付 预付 货款 租金 服务费 价款 尾款 保证金 押金 费用 金额 利息
全部合同款项 合同总额 每日 有权 随时 调整 履约内容 应予配合
银行账户 开户银行 开户行 银行 账户 账号 户名 收款人 收款 联系人 联系电话
电话 手机 手机号 电子邮件 邮箱 地址 项目 证件号 身份证 统一社会信用代码
确认 通知 书面通知 约定 变更 履行 解除 终止 有效 继续 双方协商
付款期限 期限 逾期 延迟 日 天 月 年 工作日 小时 交付 货物 服务
场地 交接 验收 合格 不合格 完成 提供 返还 退还 扣除 承担 赔偿 损失
违约金 违约责任 违约 争议 协商 诉讼 仲裁 保密 义务 不得 披露 信息
范围 出现 发生 签订 生效 签字 签署 盖章 姓名 公司 名称 主体 人民币 元
超过 不超过 以内 以上 以下 比例 合计 全额 按时 一次性 或 和 未 对
核验 已核验 待复核 复核 审核 依据 示范条款 示范 条款 状态 检查 检索 风险
来源 参考 说明 内容 结果 提示 人工 核对 意见 法律
""".split()
_SAFE = re.compile("|".join(sorted(map(re.escape, _WORDS), key=len, reverse=True)) + r"|[，。；：、！？,.!?:;()%]")
_NUMBERS = re.compile(r"[0-9]+(?:[.,][0-9]+)*")
_LABELED = (
    (re.compile(r"(?<![^,。;!?])(?:甲方|乙方|买方|卖方|出租方|承租方|公司名称):([^,。;!?]+)"), "【主体】"),
    (re.compile(r"(?<![^,。;!?])(?:联系人|姓名|电话|手机号|手机|邮箱|电子邮件|地址):([^,。;!?]+)"), "【联系人】"),
    (re.compile(r"(?<![^,。;!?])(?:开户银行|开户行|银行账户|账户|账号|户名|收款人):([^,。;!?]+)"), "【银行信息】"),
    (re.compile(r"(?<![^,。;!?])(?:证件号|身份证|统一社会信用代码|项目):([^,。;!?]+)"), "【敏感信息】"),
)
_IDENTITY_ASSIGNMENT = re.compile(
    r"(?:名称|姓名|联系人|联系电话|电话|手机号|手机|邮箱|电子邮件|地址|开户银行|开户行|"
    r"银行账户|账户|账号|户名|收款人|证件号|身份证|统一社会信用代码)"
    r"(?:为|是|系)"
    r"|(?<![^,。;!?])(?:甲方|乙方|买方|卖方|出租方|承租方|服务方)(?:为|是|系)"
)
_MAX_FRAGMENT = 400
_MAX_TOTAL = 600


def _normalize(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).split())


def redact(fragments: tuple[str, ...], sensitive: SensitiveValues) -> list[str] | None:
    if not isinstance(fragments, tuple) or not 1 <= len(fragments) <= 3:
        return None
    if any(not isinstance(part, str) or not 0 < len(part) <= _MAX_FRAGMENT for part in fragments):
        return None
    if sum(map(len, fragments)) > _MAX_TOTAL or any(len(part.splitlines()) != 1 for part in fragments):
        return None
    if not isinstance(sensitive, SensitiveValues):
        return None

    groups = (
        (sensitive.parties, "【主体】"),
        (sensitive.contacts, "【联系人】"),
        (sensitive.banking, "【银行信息】"),
        (sensitive.other, "【敏感信息】"),
    )
    if any(not isinstance(values, tuple) or len(values) > 32 for values, _ in groups):
        return None
    if sensitive.empty_categories_verified is not True and any(not values for values, _ in groups):
        return None
    replacements = []
    for values, marker in groups:
        for value in values:
            if not isinstance(value, str) or not 0 < len(value) <= _MAX_FRAGMENT:
                return None
            normalized = _normalize(value)
            if not normalized:
                return None
            replacements.append((normalized, marker))

    result = []
    normalized_size = 0
    for fragment in fragments:
        text = _normalize(fragment)
        normalized_size += len(text)
        if not 0 < len(text) <= _MAX_FRAGMENT or normalized_size > _MAX_TOTAL:
            return None

        # 合并重叠的识别结果，以免替换较短别名时留下另一敏感值的尾部。
        covered = [""] * len(text)
        field_delimiters = set()
        for pattern, marker in _LABELED:
            for match in pattern.finditer(text):
                start, end = match.span(1)
                field_delimiters.add(start - 1)
                covered[start:end] = [marker] * (end - start)
        if _IDENTITY_ASSIGNMENT.search(text):
            return None
        if any(char == ":" and index not in field_delimiters and not covered[index]
               for index, char in enumerate(text)):
            return None
        for value, marker in replacements:
            start = text.find(value)
            while start != -1:
                covered[start:start + len(value)] = [marker] * len(value)
                start = text.find(value, start + 1)

        safe_parts = []
        pos = 0
        words = 0
        while pos < len(text):
            if covered[pos]:
                end = pos + 1
                while end < len(text) and covered[end]:
                    end += 1
                markers = set(covered[pos:end])
                safe_parts.append(covered[pos] if len(markers) == 1 else "【敏感信息】")
                pos = end
                continue

            match = _SAFE.match(text, pos) or _NUMBERS.match(text, pos)
            if match is None or any(covered[pos:match.end()]):
                return None
            token = match.group()
            if token[0].isdigit():
                safe_parts.append("【数值】")
            else:
                safe_parts.append(token)
                words += token in _WORDS
            pos = match.end()

        if not words:
            return None
        result.append("".join(safe_parts))
    return result


def safe_excerpt(text: str, *, max_chars: int = 160) -> str | None:
    """截取仅由脱敏白名单词汇、标点与数字组成的最长连续片段，供本机拼接审核上下文。

    返回值保证通过 `redact` 结构与词汇校验（数字外发时仍会替换为占位符），不会放行
    未知字词、冒号表达式、身份字段赋值或超长内容。
    """
    if (
        not isinstance(text, str) or not isinstance(max_chars, int)
        or isinstance(max_chars, bool) or max_chars <= 0
    ):
        return None
    limit = min(max_chars, _MAX_FRAGMENT)
    normalized = _normalize(text)
    segments: list[list[str]] = []
    current: list[str] = []
    current_words = 0

    def finish() -> None:
        nonlocal current, current_words
        if current_words and not _IDENTITY_ASSIGNMENT.search("".join(current)):
            segments.append(current)
        current, current_words = [], 0

    pos = 0
    while pos < len(normalized):
        match = _SAFE.match(normalized, pos) or _NUMBERS.match(normalized, pos)
        if match is None:
            finish()
            pos += 1
            continue
        token = match.group()
        if token == ":":
            finish()
            pos += 1
            continue
        current.append(token)
        if token in _WORDS:
            current_words += 1
        pos = match.end()
    finish()
    if not segments:
        return None
    best = max(segments, key=lambda tokens: (sum(map(len, tokens)), -len(tokens)))
    selected: list[str] = []
    length = 0
    for token in best:
        if length + len(token) > limit:
            break
        selected.append(token)
        length += len(token)
    while selected:
        excerpt = "".join(selected)
        if (
            any(token in _WORDS for token in selected)
            and redact((excerpt,), SensitiveValues(empty_categories_verified=True)) is not None
        ):
            return excerpt
        selected.pop()
    return None
