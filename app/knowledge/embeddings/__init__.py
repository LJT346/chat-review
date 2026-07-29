"""知识库 Embedding 客户端入口。"""

from app.knowledge.embeddings.dashscope import embed_documents, embed_query

__all__ = ["embed_documents", "embed_query"]
