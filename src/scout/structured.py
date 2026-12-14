"""Reliable structured output from a (possibly small or flaky) LLM."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, List, Optional, Sequence, Type, TypeVar

from langchain_core.messages import BaseMessage, HumanMessage
from pydantic import BaseModel

from scout.llm_resilience import (
    DAILY, OTHER, TRANSIENT_COOLDOWN_SECONDS, TRANSIENT_KINDS, LLMHealth,
    classify_llm_error, describe_error, wait_seconds,
)

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


@dataclass
class StructuredResult:
    value: Optional[Any]
    notes: List[str] = field(default_factory=list)


def invoke_structured(
    llm: Any,
    schema: Type[T],
    messages: Sequence[BaseMessage],
    *,
    fallback_llm: Any = None,
    retries: int = 2,
    retry_delay: float = 3.0,
    sleep: Callable[[float], None] = time.sleep,
    label: Optional[str] = None,
    health: Optional[LLMHealth] = None,
) -> StructuredResult:
    label = label or schema.__name__
    notes: List[str] = []

    for role, model in (("primary", llm), ("fallback", fallback_llm)):
        if model is None:
            continue
        if role == "primary" and health is not None and health.primary_blocked:
            notes.append(f"{label}: primary model skipped (recently unavailable or out of quota); using fallback.")
            continue
        msgs = list(messages)
        reason, last_kind = "unknown", OTHER
        for attempt in range(retries + 1):
            started = time.perf_counter()
            try:
                out = model.with_structured_output(schema).invoke(msgs)
                if isinstance(out, schema):
                    value = out
                elif isinstance(out, dict):
                    value = schema.model_validate(out)
                else:
                    raise ValueError("model returned no structured output")
                logger.info("%s: %s model answered in %.1fs (attempt %d).", label, role,
                            time.perf_counter() - started, attempt + 1)
                if attempt or role == "fallback":
                    notes.append(f"{label}: succeeded on {role} model, attempt {attempt + 1}.")
                return StructuredResult(value, notes)
            except Exception as exc:  # noqa: BLE001 - provider errors vary widely
                reason = describe_error(exc)
                last_kind = classify_llm_error(exc)
                logger.warning("%s: %s model failed after %.1fs (%s).", label, role,
                               time.perf_counter() - started, reason)
                if last_kind == DAILY:  # retrying cannot help and only burns more quota
                    break
                if last_kind == OTHER:  # bad/empty output: ask again with a repair hint
                    msgs = list(messages) + [
                        HumanMessage(
                            f"Your previous reply was invalid ({reason}). "
                            "Reply again with only valid data matching the schema."
                        )
                    ]
                elif attempt < retries:  # rate limit or transient outage: pause, no repair prompt
                    sleep(wait_seconds(exc, retry_delay, attempt))
        notes.append(f"{label}: {role} model failed ({reason}).")
        if role == "primary" and fallback_llm is not None:
            logger.warning("%s: primary model failed (%s); switching to the fallback model.", label, reason)
            if health is not None and last_kind == DAILY:
                health.block_primary(reason)
            elif health is not None and last_kind in TRANSIENT_KINDS:
                health.block_primary(reason, TRANSIENT_COOLDOWN_SECONDS)
    return StructuredResult(None, notes)
