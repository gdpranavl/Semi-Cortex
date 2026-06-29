"""
Thin wrapper around the official Cerebras Cloud SDK.
Sync client (matches the blocking pipeline). Streaming yields text deltas.
"""

import os

from cerebras.cloud.sdk import Cerebras

_client: Cerebras | None = None


def get_client() -> Cerebras:
    global _client
    if _client is None:
        if not os.environ.get("CEREBRAS_API_KEY"):
            raise RuntimeError("CEREBRAS_API_KEY not set")
        _client = Cerebras(api_key=os.environ.get("CEREBRAS_API_KEY"))
    return _client


def complete(model: str, messages: list[dict], temperature: float = 0.3,
             max_tokens: int = 8000, top_p: float = 0.95) -> str:
    """Non-streaming completion -> full text."""
    resp = get_client().chat.completions.create(
        messages=messages,
        model=model,
        stream=False,
        max_completion_tokens=max_tokens,
        temperature=temperature,
        top_p=top_p,
    )
    return resp.choices[0].message.content or ""


def stream(model: str, messages: list[dict], temperature: float = 0.3,
           max_tokens: int = 8000, top_p: float = 0.95):
    """Streaming completion -> yields text deltas as they arrive."""
    s = get_client().chat.completions.create(
        messages=messages,
        model=model,
        stream=True,
        max_completion_tokens=max_tokens,
        temperature=temperature,
        top_p=top_p,
    )
    for chunk in s:
        delta = chunk.choices[0].delta.content
        if delta:
            yield delta
