"""LangGraph node: write_brief (runs after analyze_market)."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Dict

from scout.report.builder import compose_brief
from scout.report.render import render_markdown

if TYPE_CHECKING:  # avoid a circular import at runtime
    from scout.nodes import Deps

logger = logging.getLogger(__name__)


def write_brief(state: Dict[str, Any], deps: "Deps") -> Dict[str, Any]:
    """Create the structured brief. A failure here must never lose the analysis already done,
    so errors are logged, noted and the run ends without a brief rather than crashing."""
    try:
        brief = compose_brief(state, deps)
        markdown = render_markdown(brief)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Brief generation failed")
        return {"run_notes": [f"Brief generation failed ({type(exc).__name__}); the statistics are still available."]}
    logger.info("Brief written: outlook=%s, confidence=%s, prose=%s.",
                brief.hiring_outlook.label, brief.overall_confidence, brief.narrative_source)
    new_notes = [n for n in brief.run_notes.notes if n not in (state.get("run_notes") or [])]
    return {"brief": brief.model_dump(mode="json"), "brief_markdown": markdown,
            "brief_source": brief.narrative_source, "run_notes": new_notes}
