"""
Thin wrapper around the official Cerebras Cloud SDK.
Sync client (matches the blocking pipeline). Streaming yields text deltas.
"""

from __future__ import annotations

import os
import threading

from cerebras.cloud.sdk import Cerebras

_clients: dict[str, Cerebras] = {}
_request_state = threading.local()


def set_request_api_key(api_key: str | None) -> None:
    """Bind an API key to the current worker thread."""
    _request_state.api_key = api_key


def clear_request_api_key() -> None:
    """Remove any thread-local API key override."""
    if hasattr(_request_state, "api_key"):
        delattr(_request_state, "api_key")


def _resolve_api_key(api_key: str | None = None) -> str | None:
    return api_key or getattr(_request_state, "api_key", None) or os.environ.get("CEREBRAS_API_KEY")


def get_client(api_key: str | None = None) -> Cerebras:
    resolved_key = _resolve_api_key(api_key)
    if not resolved_key:
        raise RuntimeError("CEREBRAS_API_KEY not set")
    client = _clients.get(resolved_key)
    if client is None:
        client = Cerebras(api_key=resolved_key)
        _clients[resolved_key] = client
    return client


def complete(model: str, messages: list[dict], temperature: float = 0.3,
             max_tokens: int = 8000, top_p: float = 0.95,
             api_key: str | None = None) -> str:
    """Non-streaming completion -> full text."""
    resp = get_client(api_key).chat.completions.create(
        messages=messages,
        model=model,
        stream=False,
        max_completion_tokens=max_tokens,
        temperature=temperature,
        top_p=top_p,
    )
    return resp.choices[0].message.content or ""


def stream(model: str, messages: list[dict], temperature: float = 0.3,
           max_tokens: int = 8000, top_p: float = 0.95,
           api_key: str | None = None):
    """Streaming completion -> yields text deltas as they arrive."""
    s = get_client(api_key).chat.completions.create(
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
