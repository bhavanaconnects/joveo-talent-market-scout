"""Logging configuration that cannot leak API secrets.

Two layers of protection:

1. Chatty HTTP libraries (httpx / httpcore) are forced to WARNING. At INFO,
   httpx logs the full request URL, and Adzuna authenticates with ``app_key`` in
   the query string, so an innocent-looking log line would print the key.
2. A redacting filter on the handler scrubs the exact secret values and any
   ``key=...`` / ``token=...`` query parameter from every record, including
   exception tracebacks, from ANY logger.
"""
from __future__ import annotations

import logging
import re
import sys
from typing import IO, Iterable, Optional

from scout.config import Settings, get_settings

REDACTED = "***REDACTED***"
_SECRET_PARAM = re.compile(
    r"(?i)\b(app_key|api_key|apikey|key|token|authorization)=([^&\s'\"]+)"
)
_NOISY_LOGGERS = ("httpx", "httpcore", "urllib3", "google", "google_genai", "grpc")
_HANDLER_FLAG = "_scout_handler"


class RedactingFilter(logging.Filter):
    """Replace secret values in log messages (and tracebacks) with a marker."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        super().__init__()
        # Very short strings would redact ordinary words, so ignore them.
        self._secrets = [s for s in secrets if s and len(s) >= 4]

    def redact(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, REDACTED)
        return _SECRET_PARAM.sub(lambda m: f"{m.group(1)}={REDACTED}", text)

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - never let logging crash the app
            message = str(record.msg)
        redacted = self.redact(message)
        if redacted != message:
            record.msg, record.args = redacted, ()
        if record.exc_info and not record.exc_text:
            # Pre-render the traceback so it can be scrubbed too.
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = self.redact(record.exc_text)
        return True


def configure_logging(
    settings: Optional[Settings] = None, *, stream: Optional[IO[str]] = None
) -> logging.Handler:
    """Install one redacting console handler on the root logger (idempotent)."""
    settings = settings or get_settings()
    level = getattr(logging, str(settings.log_level).upper(), logging.INFO)
    if not isinstance(level, int):
        level = logging.INFO

    handler = logging.StreamHandler(stream or sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(RedactingFilter([
        settings.adzuna_app_key.get_secret_value(),
        settings.google_api_key.get_secret_value(),
        settings.adzuna_app_id,
    ]))
    setattr(handler, _HANDLER_FLAG, True)

    root = logging.getLogger()
    for existing in [h for h in root.handlers if getattr(h, _HANDLER_FLAG, False)]:
        root.removeHandler(existing)  # calling twice must not duplicate output
    root.addHandler(handler)
    root.setLevel(level)
    for name in _NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    return handler
