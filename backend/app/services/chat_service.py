from typing import AsyncIterator

from langchain_core.messages import BaseMessage
from openai import AsyncOpenAI

from app.core.config import settings


def _message_role(message: BaseMessage) -> str:
    msg_type = getattr(message, "type", "")
    if msg_type == "system":
        return "system"
    if msg_type in {"ai", "assistant"}:
        return "assistant"
    return "user"


def _to_openai_messages(lc_messages: list[BaseMessage]) -> list[dict[str, str]]:
    payload: list[dict[str, str]] = []
    for message in lc_messages:
        content = getattr(message, "content", "")
        if isinstance(content, list):
            content = "\n".join(str(item) for item in content)
        payload.append({
            "role": _message_role(message),
            "content": str(content),
        })
    return payload


async def stream_chat_response(lc_messages: list[BaseMessage], user_email: str) -> AsyncIterator[str]:
    """Stream an LLM response for a pre-built LangChain message list.

    *lc_messages* should already include the system prompt, conversation
    history (via ``build_message_context``), and the new human message.
    """
    client = AsyncOpenAI(
        api_key=settings.LITELLM_API_KEY,
        base_url=settings.LITELLM_PROXY_URL,
        timeout=60,
        max_retries=2,
    )
    stream = await client.chat.completions.create(
        model=settings.LLM_MODEL,
        messages=_to_openai_messages(lc_messages),
        stream=True,
        extra_body={"metadata": {"user_email": user_email}},
    )

    async for chunk in stream:
        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta
        content = getattr(delta, "content", None)
        if content:
            yield str(content)
