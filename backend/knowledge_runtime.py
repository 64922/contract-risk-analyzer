"""进程内共享知识检索器：单例缓存、每请求清单校验、失败清缓存并标记 BGE 已加载。"""
from pathlib import Path
from threading import Lock

from backend.model_state import mark_model_loaded
from contract_knowledge import DEFAULT_VERSION
from contract_knowledge.searcher import load_searcher
from contract_knowledge.store import verify_version


class KnowledgeRepository:
    """按请求校验产物摘要并复用内存检索器；索引缺失或损坏后恢复可重新加载。"""

    def __init__(self, storage: Path, version: str = DEFAULT_VERSION, embedder=None):
        self.storage = Path(storage)
        self.version = version
        self.embedder = embedder
        self._searcher = None
        self._lock = Lock()

    def get(self):
        with self._lock:
            try:
                if self._searcher is None:
                    self._searcher = load_searcher(self.storage, self.version, embedder=self.embedder)
                else:
                    verify_version(self.storage, self.version)
            except Exception:
                self._searcher = None
                raise
            mark_model_loaded("bge")
            return self._searcher
