import io
import logging

import pytest

from scout.config import Settings
from scout.logging_setup import REDACTED, RedactingFilter, configure_logging

SECRET = "SUPER-SECRET-KEY-123"


@pytest.fixture
def clean_logging():
    yield
    root = logging.getLogger()
    for h in [h for h in root.handlers if getattr(h, "_scout_handler", False)]:
        root.removeHandler(h)
    for name in ("httpx", "httpcore", "urllib3", "google", "google_genai", "grpc"):
        logging.getLogger(name).setLevel(logging.NOTSET)
    root.setLevel(logging.WARNING)


def settings(**kw):
    return Settings(_env_file=None, adzuna_app_id="myappid", adzuna_app_key=SECRET, **kw)


def test_filter_scrubs_secret_values_and_key_params():
    f = RedactingFilter([SECRET])
    assert SECRET not in f.redact(f"failed with {SECRET}")
    out = f.redact("GET https://api/x?app_id=1&app_key=abc123&what=x")
    assert "abc123" not in out and REDACTED in out and "what=x" in out


def test_short_secrets_are_ignored_to_avoid_mangling_text():
    assert RedactingFilter(["ab"]).redact("table about") == "table about"


def test_end_to_end_httpx_info_line_never_reaches_output(clean_logging):
    buf = io.StringIO()
    configure_logging(settings(log_level="DEBUG"), stream=buf)
    logging.getLogger("httpx").info("HTTP Request: GET https://x?app_key=%s", SECRET)  # blocked by level
    logging.getLogger("scout.other").warning("oops %s", SECRET)  # blocked by filter
    try:
        raise RuntimeError(f"url had app_key={SECRET}")
    except RuntimeError:
        logging.getLogger("scout.other").exception("boom")
    text = buf.getvalue()
    assert SECRET not in text and "HTTP Request" not in text
    assert "oops" in text and "boom" in text


def test_configure_twice_does_not_duplicate_output(clean_logging):
    buf = io.StringIO()
    configure_logging(settings(), stream=buf)
    configure_logging(settings(), stream=buf)
    logging.getLogger("scout.x").info("once")
    assert buf.getvalue().count("once") == 1


def test_invalid_log_level_falls_back_to_info(clean_logging):
    configure_logging(settings(log_level="NOPE"), stream=io.StringIO())
    assert logging.getLogger().level == logging.INFO


def test_config_problems_lists_missing_keys():
    s = Settings(_env_file=None)
    problems = s.config_problems()
    assert any("ADZUNA" in p for p in problems) and any("GOOGLE_API_KEY" in p for p in problems)


def test_config_problems_empty_when_complete_and_ollama_needs_no_google_key():
    ok = Settings(_env_file=None, adzuna_app_id="a", adzuna_app_key="k", llm_provider="ollama")
    assert ok.config_problems() == []


def test_gemini_sdk_info_chatter_is_silenced(clean_logging):
    buf = io.StringIO()
    configure_logging(settings(log_level="INFO"), stream=buf)
    logging.getLogger("google_genai.models").info("AFC is enabled with max remote calls: 10.")
    logging.getLogger("scout.x").info("kept")
    assert "AFC" not in buf.getvalue() and "kept" in buf.getvalue()
