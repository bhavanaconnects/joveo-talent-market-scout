import pytest

from scout.config import Settings
from scout.llm import gemini_ignores_temperature, get_chat_model, message_text


def test_plain_string():
    assert message_text("hello") == "hello"


def test_gemini_style_blocks():
    blocks = [{"type": "text", "text": "ready", "extras": {"signature": "abc"}}]
    assert message_text(blocks) == "ready"


def test_think_tags_removed():
    assert message_text("<think>hmm</think>{\"a\": 1}") == '{"a": 1}'


def test_unknown_content_gives_empty_string():
    assert message_text(None) == ""


@pytest.mark.parametrize("name,expected", [
    ("gemini-3.5-flash-lite", True), ("gemini-3.1-flash-lite", True), ("gemini-4-neon", True),
    ("gemini-2.5-flash", False), ("gemini-2.5-flash-lite", False),
    ("gemini-flash-latest", False), ("gemma-4-26b-a4b-it", False),
])
def test_which_gemini_models_ignore_temperature(name, expected):
    assert gemini_ignores_temperature(name) is expected


def gemini_settings(model):
    return Settings(_env_file=None, google_api_key="test-key-not-real", gemini_model=model)


def test_temperature_not_sent_to_models_that_ignore_it():
    assert get_chat_model("gemini", gemini_settings("gemini-3.5-flash-lite")).temperature is None


def test_temperature_zero_kept_for_older_models():
    assert get_chat_model("gemini", gemini_settings("gemini-2.5-flash")).temperature == 0


def test_llm_clients_get_timeouts_so_a_stuck_call_cannot_freeze_a_run():
    s = Settings(_env_file=None, google_api_key="test-key-not-real", gemini_model="gemini-3.5-flash-lite",
                 llm_timeout_seconds=42, ollama_timeout_seconds=99)
    assert get_chat_model("gemini", s).timeout == 42
    assert get_chat_model("ollama", s).client_kwargs == {"timeout": 99}
