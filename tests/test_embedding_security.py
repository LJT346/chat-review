"""Credential-separation tests for the embedding provider."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from app import config
from app.knowledge.embeddings import dashscope


class EmbeddingCredentialIsolationTests(unittest.TestCase):
    """Embedding configuration must never reuse the chat-model credential."""

    def test_auto_provider_ignores_llm_key(self) -> None:
        with (
            patch.object(config, "EMBEDDING_PROVIDER", "auto"),
            patch.object(config, "EMBEDDING_API_KEY", ""),
            patch.object(config, "DASHSCOPE_API_KEY", ""),
            patch.object(config, "LLM_API_KEY", "chat-provider-only"),
        ):
            self.assertEqual("hash", dashscope._provider())

    def test_dashscope_call_requires_embedding_key(self) -> None:
        with (
            patch.object(config, "EMBEDDING_API_KEY", ""),
            patch.object(config, "DASHSCOPE_API_KEY", ""),
            patch.object(config, "LLM_API_KEY", "chat-provider-only"),
        ):
            with self.assertRaisesRegex(
                ValueError,
                "CHAT_EMBEDDING_API_KEY",
            ):
                dashscope._dashscope_embeddings(["test"])


if __name__ == "__main__":
    unittest.main()
