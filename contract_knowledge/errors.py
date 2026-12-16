"""知识库可操作的错误类型，供 CLI 与后端 API 映射状态和提示。"""


class KnowledgeError(Exception):
    code = "knowledge_error"
    status = 503
    retryable = True

    def __init__(self, message: str | None = None, *, code: str | None = None,
                 status: int | None = None, retryable: bool | None = None):
        if message is not None:
            self.message = message
        if not hasattr(self, "message") or not self.message:
            self.message = "知识库暂时不可用，请稍后重试。"
        if code is not None:
            self.code = code
        if status is not None:
            self.status = status
        if retryable is not None:
            self.retryable = retryable
        super().__init__(self.message)


class IndexMissingError(KnowledgeError):
    code = "knowledge_index_missing"
    message = "知识库尚未构建或索引缺失。请先构建知识库版本后重试。"


class IndexCorruptError(KnowledgeError):
    code = "knowledge_index_corrupt"
    message = "知识库索引或文件摘要校验失败，请重新构建或恢复版本后重试。"


class SourceInvalidError(KnowledgeError):
    code = "knowledge_source_invalid"
    message = "知识库来源快照缺失或摘要不匹配，无法回查依据。请核对来源快照后重试。"


class ModelInvalidError(KnowledgeError):
    code = "knowledge_model_invalid"
    message = "知识库向量模型缺失或摘要校验失败，请检查本机模型缓存后重试。"


class ItemNotFoundError(KnowledgeError):
    code = "knowledge_item_missing"
    status = 404
    retryable = False
    message = "未找到该知识条目，请刷新检索结果后重试。"
