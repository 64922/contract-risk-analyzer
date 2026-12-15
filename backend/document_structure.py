from bisect import bisect_left
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import islice
import re


CHAPTER = re.compile(r"^第[一二三四五六七八九十百千零〇\d]+[条章节](?:\s*.+)?$")
CHUNK_SIZE = 2048
CHUNK_OVERLAP = 192
MAX_BODY_CHARS = 1024 * 1024
MAX_SEGMENTS = 12_000
WIDTH = str.maketrans({**{code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)}, 0x3000: 32})


class InvalidDocument(ValueError):
    pass


@dataclass(frozen=True)
class Block:
    text: str
    kind: str = "paragraph"
    page: int | None = None
    paragraph: int | None = None


def structure(body: str, blocks: list[tuple[int, Block]]) -> dict:
    if len(body) > MAX_BODY_CHARS or len(blocks) > MAX_SEGMENTS:
        raise InvalidDocument("合同正文或段落超过解析上限，请拆分后重试。")
    # 按 Unicode 字符计数。宽度折叠不改变长度；只记录 CRLF 中省略的字符。
    removed = [match.start() for match in re.finditer(r"\r(?=\n)", body)]
    removed_at = [position - index for index, position in enumerate(removed)]
    normalized = body.replace("\r\n", "\n").replace("\r", "\n").translate(WIDTH)

    def normalized_offset(position: int) -> int:
        return position - bisect_left(removed, position)

    def original_offset(position: int) -> int:
        return position + bisect_left(removed_at, position)

    segments = []
    chapter = None
    for start, block in blocks:
        end = start + len(block.text)
        heading = block.text.strip()
        kind = block.kind
        if kind == "heading" or (kind == "paragraph" and len(heading) <= 100 and CHAPTER.fullmatch(heading)):
            chapter, kind = heading, "heading"
        segments.append({
            "kind": kind, "chapter": chapter, "page": block.page, "paragraph": block.paragraph,
            "original": [start, end],
            "normalized": [normalized_offset(start), normalized_offset(end)],
        })

    # 核心区只用于验证连续覆盖。证据可以由任一能完整容纳它的窗口产生。
    chunks = []
    for core_start in range(0, len(normalized), CHUNK_SIZE):
        core_end = min(core_start + CHUNK_SIZE, len(normalized))
        start = max(core_start - CHUNK_OVERLAP, 0)
        end = min(core_end + CHUNK_OVERLAP, len(normalized))
        chunks.append({
            "normalized": [start, end], "owned": [core_start, core_end],
            "original": [original_offset(start), original_offset(end)],
        })
    return {"normalized_text": normalized, "removed_cr_at": removed_at, "segments": segments, "chunks": chunks}


def original_span(parsed: dict, start: int, end: int) -> tuple[int, int]:
    removed = parsed["removed_cr_at"]
    return start + bisect_left(removed, start), end + bisect_left(removed, end)


def reconcile_chunk_spans(parsed: dict, spans: Iterable[tuple[int, int, int]]) -> list[tuple[int, int]]:
    """将同一类别的窗口内证据映射到原文，并按完整绝对跨度去重。"""
    chunks = parsed["chunks"]
    original_spans = set()
    for index, offset_start, offset_end in spans:
        if not 0 <= index < len(chunks):
            raise ValueError("证据分段不存在")
        start, end = chunks[index]["normalized"]
        if not 0 <= offset_start < offset_end <= end - start:
            raise ValueError("证据偏移超出分段")
        first, last = start + offset_start, start + offset_end
        original_spans.add(original_span(parsed, first, last))
    return sorted(original_spans)


def text_structure(body: str, *, legacy: bool = False) -> dict:
    lines = (match for match in re.finditer(r"[^\r\n]+", body) if match[0].strip())
    blocks = [(match.start(), Block(match[0], paragraph=index))
              for index, match in enumerate(islice(lines, MAX_SEGMENTS + 1), start=1)]
    if legacy and len(blocks) > MAX_SEGMENTS:
        # 历史 TXT 未限制段落数，保留整体正文和字符定位。
        blocks = [(0, Block(body, paragraph=1))]
    return structure(body, blocks)
