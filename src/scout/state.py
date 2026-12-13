"""Typed LangGraph state.

Design decision: the state holds only JSON-serialisable data (dicts, lists,
strings, numbers). Pydantic models are used *inside* nodes for validation and
converted with ``model_dump(mode="json")`` before being written to state. This
keeps checkpoints (SQLite) portable and avoids serializer allow-list problems
when the app restarts between a pause and a resume.

Fields marked with a reducer (``Annotated[..., operator.add]``) are appended to
instead of overwritten, so several nodes can contribute run notes.
"""
from __future__ import annotations

import operator
from typing import Annotated, Any, Dict, List, TypedDict


class ScoutState(TypedDict, total=False):
    # --- Intake and clarification (human-in-the-loop) ---
    request: Dict[str, Any]  # HiringRequest as dict
    needs_clarification: bool
    clarification_questions: List[str]
    clarifications: Annotated[List[Dict[str, str]], operator.add]  # {question, answer}
    clarification_rounds: int  # cap so we never loop forever on vague answers
    answers_unusable: bool  # the latest round was answered with nothing at all (blank / punctuation only)

    # --- Search planning and fetching ---
    search_plan: Dict[str, Any]  # SearchPlan as dict
    plan_approved: bool
    plan_decision: str  # "approve" | "retry" (invalid reply, ask again) | "reject"
    plan_attempts: int  # invalid replies so far (capped)
    plan_error: str  # why the last reply was not accepted (shown on the re-ask)
    retry_count: int  # broadening attempts used (max 2)
    candidate_postings: List[Dict[str, Any]]  # deduplicated pool, relevant or not
    postings: List[Dict[str, Any]]  # the relevant subset used for analysis
    search_attempts: Annotated[List[Dict[str, Any]], operator.add]  # one record per fetch round
    fetch_fatal: bool  # API unusable (bad key, outage, unsupported country): do not retry
    fetch_info: Dict[str, Any]  # totals, duplicates removed, warnings
    search_sufficient: bool

    # --- Analysis ---
    batch_results: Annotated[List[Dict[str, Any]], operator.add]  # {batch, ok, skills} per LLM batch
    stats: Dict[str, Any]  # all deterministic numbers (salary, skills, employers)

    # --- Output ---
    brief: Dict[str, Any]  # MarketBrief as dict (Phase 5)
    brief_markdown: str  # the same brief rendered as Markdown
    brief_source: str  # how the prose was written: "llm" | "mixed" | "fallback"
    run_notes: Annotated[List[str], operator.add]
    status: str  # e.g. "running", "waiting_for_user", "done", "failed"
