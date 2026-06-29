"""
Thin async wrapper around the Cerebras OpenAI-compatible API.
Models: GLM-4.7 (orchestrator), gemma2-9b-it placeholder until Gemma 4 31B is confirmed.
"""

import os
from typing import AsyncIterator

from openai import AsyncOpenAI

_client: AsyncOpenAI | None = None

ORCHESTRATOR_MODEL = os.getenv("ORCHESTRATOR_MODEL", "llama-4-scout-17b-16e-instruct")
EXECUTOR_MODEL = os.getenv("EXECUTOR_MODEL", "llama-4-scout-17b-16e-instruct")

CEREBRAS_BASE_URL = "https://api.cerebras.ai/v1"


def get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        api_key = os.getenv("CEREBRAS_API_KEY")
        if not api_key:
            raise RuntimeError("CEREBRAS_API_KEY environment variable not set")
        _client = AsyncOpenAI(api_key=api_key, base_url=CEREBRAS_BASE_URL)
    return _client


async def complete(
    model: str,
    messages: list[dict],
    temperature: float = 0.2,
    max_tokens: int = 4096,
) -> str:
    client = get_client()
    response = await client.chat.completions.create(
        model=model,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
    )
    return response.choices[0].message.content or ""


async def stream_complete(
    model: str,
    messages: list[dict],
    temperature: float = 0.2,
    max_tokens: int = 4096,
) -> AsyncIterator[str]:
    client = get_client()
    stream = await client.chat.completions.create(
        model=model,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
        stream=True,
    )
    async for chunk in stream:
        delta = chunk.choices[0].delta.content
        if delta:
            yield delta
