"""在可终止的子进程内执行本地审查步骤。"""
import json
from pathlib import Path
import sys

from sqlalchemy import select
from sqlalchemy.orm import Session, defer

from backend.database import connect
from backend.document_structure import reconcile_chunk_spans, text_structure
from backend.models import Document, Review


def run_step(database: Path, review_id: str, node: str) -> str:
    engine = connect(database)
    try:
        with Session(engine) as db:
            document = db.scalar(
                select(Document).options(defer(Document.original)).join(Review)
                .where(Review.id == review_id)
            )
            if document is None:
                raise ValueError("合同不可用")
            parsed = document.parsed or text_structure(document.body, legacy=True)
            if node == "document":
                normalized = parsed["normalized_text"]
                segments = parsed["segments"]
                chunks = parsed["chunks"]
                if (not document.body.strip() or not normalized.strip() or not segments or not chunks
                        or any(not (0 <= start < end <= len(document.body))
                               for start, end in (segment["original"] for segment in segments))
                        or chunks[0]["owned"][0] != 0 or chunks[-1]["owned"][1] != len(normalized)
                        or any(previous["owned"][1] != current["owned"][0]
                               for previous, current in zip(chunks, chunks[1:]))):
                    raise ValueError("文档分段或原文位置无效")
                windows = [
                    (index, 0, chunk["normalized"][1] - chunk["normalized"][0])
                    for index, chunk in enumerate(chunks)
                ]
                mapped = reconcile_chunk_spans(parsed, windows)
                if mapped != sorted({tuple(chunk["original"]) for chunk in chunks}):
                    raise ValueError("正文分段与原文位置不一致")
                return f"已校验 {len(segments)} 个原文段落与 {len(chunks)} 个正文分段。"
            if node == "result":
                segments = parsed["segments"]
                headings = sum(segment["kind"] == "heading" for segment in segments)
                pages = {segment["page"] for segment in segments if segment["page"] is not None}
                locations = f"、{len(pages)} 个页面定位" if pages else ""
                return f"已整理 {len(segments)} 个原文段落、{headings} 个章节标题{locations}。风险审查尚未运行。"
            raise ValueError("未知步骤")
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        _, database, review_id, node = sys.argv
        summary = run_step(Path(database), review_id, node)
    except Exception:
        sys.exit(1)
    print(json.dumps(summary))
