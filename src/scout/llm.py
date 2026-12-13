"""LLM factory: Gemini (primary) or Ollama (local fallback).

Everything else in the app asks this module for a chat model and never imports
a provider SDK directly, so switching providers is a one-line .env change.
"""
from __future__ import annotations

import re
from typing import Any, Optional, Tuple

import httpx

from langchain_core.language_models.chat_models import BaseChatModel

from scout.config import Settings, get_settings

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def strip_think_tags(text: str) -> str:
    """Remove Qwen3-style <think>...</think> blocks that break JSON parsing."""
    return _THINK_RE.sub("", text).strip()


def message_text(content: object) -> str:
    """Return plain text from a model reply.

    Gemini returns a list of content blocks; Ollama returns a string. This
    handles both and also removes <think> blocks.
    """
    if isinstance(content, str):
        return strip_think_tags(content)
    parts = []
    if isinstance(content, list):
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
    return strip_think_tags("".join(parts))


def gemini_ignores_temperature(model: str) -> bool:
    """Gemini 3+ models use fixed sampling settings and warn if temperature is sent.

    Unknown names (e.g. the ``-latest`` aliases) keep the old behaviour of sending it.
    """
    m = re.match(r"gemini-(\d+)", model.lower())
    return bool(m) and int(m.group(1)) >= 3


def get_chat_model(
    provider: Optional[str] = None, settings: Optional[Settings] = None
) -> BaseChatModel:
    """Build a chat model for ``provider`` (defaults to LLM_PROVIDER)."""
    settings = settings or get_settings()
    provider = (provider or settings.llm_provider).lower()

    if provider == "gemini":
        settings.require_gemini()
        from langchain_google_genai import ChatGoogleGenerativeAI

        extra = {} if gemini_ignores_temperature(settings.gemini_model) else {"temperature": 0}
        return ChatGoogleGenerativeAI(
            model=settings.gemini_model,
            google_api_key=settings.google_api_key.get_secret_value(),
            max_retries=2,
            **extra,
        )

    if provider == "ollama":
        from langchain_ollama import ChatOllama

        kwargs = dict(
            model=settings.ollama_model,
            base_url=settings.ollama_base_url,
            temperature=0,
            num_ctx=settings.ollama_num_ctx,
        )
        try:  # `reasoning` switches off Qwen3 thinking in recent versions
            return ChatOllama(reasoning=False, **kwargs)
        except Exception:
            return ChatOllama(**kwargs)

    raise ValueError(f"Unknown LLM provider: {provider!r}")


def get_fallback_model(settings: Optional[Settings] = None) -> Optional[BaseChatModel]:
    """Second model used when the primary fails or runs out of quota (LLM_FALLBACK_PROVIDER).

    Building the model does not contact the server, so this is safe even if Ollama is not
    running yet. Returns None when disabled ("none") or when it would be the same provider
    as the primary (a fallback identical to the primary adds nothing).
    """
    settings = settings or get_settings()
    provider = (settings.llm_fallback_provider or "none").lower()
    if provider == "none" or provider == settings.llm_provider.lower():
        return None
    return get_chat_model(provider, settings)


def ollama_status(settings: Optional[Settings] = None, client: Optional[Any] = None) -> Tuple[bool, str]:
    """Is the local Ollama server reachable and is the configured model downloaded?

    Returns (ready, human_readable_message). Never raises; used for a friendly startup warning.
    """
    settings = settings or get_settings()
    base = settings.ollama_base_url.rstrip("/")
    wanted = settings.ollama_model
    own_client = client is None
    client = client or httpx.Client(timeout=3.0)
    try:
        resp = client.get(f"{base}/api/tags")
        resp.raise_for_status()
        names = [str(m.get("name", "")) for m in resp.json().get("models", [])]
    except Exception:  # noqa: BLE001 - any failure means "not ready"
        return False, (f"Ollama is not reachable at {base}. Start it (open the Ollama app or run "
                       f"`ollama serve`), then run `ollama pull {wanted}` if you have not already.")
    finally:
        if own_client:
            client.close()
    present = any(n == wanted or n == f"{wanted}:latest" or (":" not in wanted and n.startswith(wanted + ":"))
                  for n in names)
    if not present:
        return False, f"Ollama is running but model '{wanted}' is not downloaded. Run: ollama pull {wanted}"
    return True, f"Ollama ready with model '{wanted}'."
