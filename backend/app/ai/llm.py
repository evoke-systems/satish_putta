"""
LiteLLM proxy client singletons.

Import `llm`, `openai_client`, and `embeddings` from this module.
Never instantiate AI clients elsewhere in the codebase.
"""
from __future__ import annotations

from typing import Any

from openai import OpenAI

from app.core.config import settings

# OpenAI SDK client — use for direct calls (image gen, etc.)
openai_client = OpenAI(
    api_key=settings.LITELLM_API_KEY,
    base_url=settings.LITELLM_PROXY_URL,
)

def get_chat_llm() -> Any:
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=settings.LLM_MODEL,
        base_url=settings.LITELLM_PROXY_URL,
        api_key=settings.LITELLM_API_KEY,
        timeout=30,
        max_retries=2,
    )


def get_embeddings() -> Any:
    from langchain_openai import OpenAIEmbeddings

    return OpenAIEmbeddings(
        model=settings.LITELLM_EMBEDDING_MODEL,
        base_url=settings.LITELLM_PROXY_URL,
        api_key=settings.LITELLM_API_KEY,
    )


class _LazyClient:
    def __init__(self, factory_name: str) -> None:
        self._factory_name = factory_name
        self._client: Any | None = None

    def _get_client(self) -> Any:
        if self._client is None:
            if self._factory_name == "llm":
                self._client = get_chat_llm()
            else:
                self._client = get_embeddings()
        return self._client

    def __getattr__(self, name: str) -> Any:
        return getattr(self._get_client(), name)


llm = _LazyClient("llm")
embeddings = _LazyClient("embeddings")
