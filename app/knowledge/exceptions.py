"""知识库业务异常类型。"""


class KnowledgeError(RuntimeError):
    """知识库业务异常基类。"""

    code = "KNOWLEDGE_ERROR"
    retryable = False


class RetryableKnowledgeError(KnowledgeError):
    """网络、限流或临时依赖故障，可由 Worker 重试。"""

    code = "DEPENDENCY_TEMPORARY_ERROR"
    retryable = True


class InvalidKnowledgeDocument(KnowledgeError):
    """文件格式、内容或清洗结果不合法，不应自动重试。"""

    code = "INVALID_DOCUMENT"
