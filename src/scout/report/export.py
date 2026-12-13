"""Write a finished run to disk: brief.json, brief.md and questions.md (the sample-run format)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List


def questions_markdown(state: Dict[str, Any]) -> str:
    pairs: List[Dict[str, str]] = state.get("clarifications", []) or []
    req = state.get("request") or {}
    lines = ["# Clarifying questions", "",
             f"Original request: role '{req.get('role', '')}', location '{req.get('location', '')}'.", ""]
    if not pairs:
        lines.append("The agent asked no questions: the request was clear, so the graph skipped the pause.")
    else:
        lines.append(f"The graph paused {state.get('clarification_rounds', len(pairs))} time(s) with these questions:")
        lines.append("")
        for p in pairs:
            answer = (p.get("answer") or "").strip() or "_(no answer given)_"
            lines += [f"- **Q:** {p.get('question', '')}", f"  - **A:** {answer}"]
    return "\n".join(lines) + "\n"


def save_run(state: Dict[str, Any], out_dir: str) -> List[Path]:
    """Save the brief (JSON + Markdown) and the questions asked. Returns the written paths."""
    brief = state.get("brief")
    if not brief:
        raise ValueError("This run produced no brief to save.")
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    files = {
        "brief.json": json.dumps(brief, indent=2, ensure_ascii=False) + "\n",
        "brief.md": (state.get("brief_markdown") or "") + "\n",
        "questions.md": questions_markdown(state),
    }
    written = []
    for name, text in files.items():
        path = folder / name
        path.write_text(text, encoding="utf-8")
        written.append(path)
    return written
