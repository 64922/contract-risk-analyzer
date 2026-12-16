"""中文检索分词：jieba 精确模式，规范化大小写并过滤纯标点。"""
import logging
import re
import unicodedata

_JIEBA = None
_TOKEN = re.compile(r"[0-9a-z\u4e00-\u9fff]")


def _segmenter():
    global _JIEBA
    if _JIEBA is None:
        import jieba

        jieba.setLogLevel(logging.WARNING)
        _JIEBA = jieba
    return _JIEBA


def tokenize(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", text).lower()
    tokens = []
    for piece in _segmenter().lcut(normalized):
        token = piece.strip()
        if token and _TOKEN.search(token):
            tokens.append(token)
    return tokens
