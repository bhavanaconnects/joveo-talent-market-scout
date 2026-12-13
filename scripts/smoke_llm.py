"""Manual check of the configured LLM.  Run: python scripts/smoke_llm.py [gemini|ollama]"""
import sys

from scout.config import get_settings
from scout.llm import get_chat_model, message_text
from scout.models import HiringRequest

provider = sys.argv[1] if len(sys.argv) > 1 else None
print("provider:", provider or get_settings().llm_provider)
llm = get_chat_model(provider)

reply = llm.invoke("Reply with the single word: ready")
print("1) plain reply:", message_text(reply.content))

structured = llm.with_structured_output(HiringRequest)
out = structured.invoke(
    "Extract the hiring request: we need a senior data analyst in Bangalore, hybrid, paying in INR."
)
print("2) structured output:", out)
