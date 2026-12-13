"""Classify LLM provider failures and decide how to react.

Why this exists (seen in a real run on Gemini's free tier):
  * A per-DAY quota error cannot be fixed by retrying, so retries only burn time and more quota.
  * A per-MINUTE limit usually tells us how long to wait; guessing 3/6/9 seconds is wasteful.
  * 503 "service unavailable" is a transient server problem, not a bad answer from the model:
    it needs a pause, not a "your reply was invalid" repair prompt.

Classification is a best-effort reading of the error text, because providers word these
differently. Anything not recognised is "other" and keeps the previous behaviour.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Callable, Optional

from scout.logging_setup import RedactingFilter

DAILY, RATE_LIMIT, UNAVAILABLE, OTHER = "daily_quota", "rate_limit", "unavailable", "other"
TRANSIENT_KINDS = (RATE_LIMIT, UNAVAILABLE)
MAX_WAIT_SECONDS = 60.0
PRIMARY_COOLDOWN_SECONDS = 900.0  # after a daily-quota error, skip the primary model for 15 minutes
TRANSIENT_COOLDOWN_SECONDS = 120.0  # after repeated rate-limit/outage failures, skip it for 2 minutes

_DELAY = re.compile(r"retry(?:\s*in|delay['\"]?\s*:)\s*['\"]?(\d+(?:\.\d+)?)\s*s", re.IGNORECASE)
_QUOTA_ID = re.compile(r"quota_?id['\"]?\s*[:=]\s*['\"]?([A-Za-z0-9_.\-/]+)", re.IGNORECASE)
_redact = RedactingFilter().redact


def classify_llm_error(exc: Exception) -> str:
    text = str(exc).lower()
    squashed = text.replace("_", "").replace(" ", "").replace("-", "")
    quotaish = "429" in text or "resource_exhausted" in text or "quota" in text
    if quotaish and ("perday" in squashed or "dailylimit" in squashed or "requestsperday" in squashed):
        return DAILY
    if quotaish:
        return RATE_LIMIT
    if any(k in text for k in ("503", "unavailable", "overloaded", "deadline", "timed out", "timeout")):
        return UNAVAILABLE
    return OTHER


def suggested_delay(exc: Exception) -> Optional[float]:
    """Seconds the provider asked us to wait (e.g. 'Please retry in 22.5s'), if stated."""
    m = _DELAY.search(str(exc))
    return float(m.group(1)) if m else None


def wait_seconds(exc: Exception, base_delay: float, attempt: int) -> float:
    """Server-suggested wait if present (+1s margin, capped), else linear backoff."""
    hinted = suggested_delay(exc)
    if hinted is not None:
        return min(hinted + 1.0, MAX_WAIT_SECONDS)
    return min(base_delay * (attempt + 1), MAX_WAIT_SECONDS)


def describe_error(exc: Exception) -> str:
    """Short, secret-free description that keeps the part that matters (which quota was hit)."""
    kind = classify_llm_error(exc)
    if kind == DAILY:
        m = _QUOTA_ID.search(str(exc))
        return f"{type(exc).__name__}: daily quota exhausted" + (f" ({m.group(1)})" if m else "")
    if kind == RATE_LIMIT:
        return f"{type(exc).__name__}: per-minute rate limit"
    if kind == UNAVAILABLE:
        return f"{type(exc).__name__}: provider temporarily unavailable"
    return _redact(f"{type(exc).__name__}: {str(exc)[:120]}").replace("\n", " ")


@dataclass
class LLMHealth:
    """Remembers that the primary model is out of daily quota so later calls skip it for a while."""

    clock: Callable[[], float] = time.monotonic
    blocked_until: float = 0.0
    reason: str = ""

    @property
    def primary_blocked(self) -> bool:
        return self.clock() < self.blocked_until

    def block_primary(self, reason: str, cooldown: float = PRIMARY_COOLDOWN_SECONDS) -> None:
        self.blocked_until = self.clock() + cooldown
        self.reason = reason
