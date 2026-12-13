"""Graph nodes. Each node takes the state (and shared dependencies) and returns
a PARTIAL state update. Routing decisions are NOT made here; they live in
``graph.py`` as conditional edges.

Division of labour: the LLM judges ambiguity, proposes plans and calls the
search tool; plain Python validates, dedupes, filters and counts.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.types import interrupt
from pydantic import ValidationError

from scout import prompts
from scout.analysis.dedupe import dedupe_postings
from scout.analysis.relevance import filter_relevant
from scout.analysis.llm_skills import SYSTEM as BATCH_SYSTEM, BatchSkills, batch_prompt, ground, merge_batches
from scout.analysis.pipeline import analyze_postings
from scout.llm_resilience import (
    DAILY, TRANSIENT_COOLDOWN_SECONDS, TRANSIENT_KINDS, LLMHealth, classify_llm_error, describe_error, wait_seconds,
)
from scout.analysis.salary import COUNTRY_CURRENCY
from scout.config import Settings
from scout.memory import DEFAULT_USER, apply_preferences, load_preferences, save_preferences
from scout.models import (
    ClarityAssessment, HiringRequest, JobPosting, SearchPlan, SearchPlanDraft,
    TitleVariants,
)
from scout.structured import invoke_structured
from scout.tools.adzuna import SUPPORTED_COUNTRIES, search_jobs


logger = logging.getLogger(__name__)

MAX_PLAN_ATTEMPTS = 3  # invalid plan replies tolerated before the run is stopped
MAX_TITLE_VARIANTS = 8


@dataclass
class Deps:
    """Everything nodes need from the outside world (injected so tests can fake it)."""

    llm: Any
    settings: Settings
    fallback_llm: Any = None
    sleep: Callable[[float], None] = time.sleep
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)  # injectable for tests
    health: LLMHealth = field(default_factory=LLMHealth)  # remembers an exhausted primary model


def _structured(deps: Deps, schema: Any, system: str, human: str):
    return invoke_structured(
        deps.llm, schema, [SystemMessage(system), HumanMessage(human)],
        fallback_llm=deps.fallback_llm, retries=deps.settings.llm_retries,
        retry_delay=deps.settings.llm_retry_delay_seconds, sleep=deps.sleep, health=deps.health,
    )


def _request(state: Dict[str, Any]) -> HiringRequest:
    return HiringRequest.model_validate(state.get("request") or {})


def _plan(state: Dict[str, Any]) -> SearchPlan:
    return SearchPlan.model_validate(state["search_plan"])


# ------------------------------------------------------------------- intake
def intake(state: Dict[str, Any], deps: Deps, store: Any = None, user_id: str = DEFAULT_USER) -> Dict[str, Any]:
    notes: List[str] = []
    try:
        req = _request(state)
    except ValidationError:
        req = HiringRequest()
        notes.append("The submitted request was malformed; treating it as empty.")
    if store is not None:  # long-term memory: reuse earlier preferences, remember new ones
        saved = load_preferences(store, user_id)
        req, applied, explicit = apply_preferences(req, saved)
        if applied:
            notes.append("Applied your saved preference(s) from earlier runs: "
                         + ", ".join(f"{k.replace('_', ' ')} = {v}" for k, v in applied.items()) + ".")
        if explicit and any(saved.get(k) != v for k, v in explicit.items()):
            save_preferences(store, user_id, {**saved, **explicit})
    return {
        "request": req.model_dump(mode="json"),
        "retry_count": 0,
        "clarification_rounds": 0,
        "answers_unusable": False,
        "status": "running",
        "fetch_fatal": False,
        "plan_decision": "",
        "plan_attempts": 0,
        "plan_error": "",
        "run_notes": notes,
    }


# ---------------------------------------------------------------- clarify
def _generic_questions(missing: List[str]) -> List[str]:
    qs = {
        "role": "Which job role should I research (for example 'Data Analyst')?",
        "location": "Which city or region should I research?",
    }
    return [qs[m] for m in missing][:3]


def assess_request(state: Dict[str, Any], deps: Deps) -> Dict[str, Any]:
    """Decide whether to ask the user questions (LLM judgement + code guard rails)."""
    req = _request(state)
    rounds = state.get("clarification_rounds", 0)
    missing = req.missing_fields()

    if state.get("answers_unusable") and not missing:
        # Every answer in the last round was blank. Asking the same questions again would only
        # repeat the pause, so continue with the request as submitted and say so in the brief.
        return {
            "needs_clarification": False, "clarification_questions": [], "answers_unusable": False,
            "run_notes": [
                "No usable answer was given to the clarifying question(s), so the agent did not ask again. "
                f"It assumed the request as submitted: role '{req.role}', location '{req.location}'. "
                "Review the search plan before relying on this brief."
            ],
        }

    if rounds >= deps.settings.max_clarification_rounds:
        if missing:
            return {
                "needs_clarification": False, "status": "failed",
                "run_notes": [f"Still missing {', '.join(missing)} after {rounds} clarification rounds; cannot search."],
            }
        return {
            "needs_clarification": False, "clarification_questions": [],
            "run_notes": [
                f"Clarification limit ({rounds} rounds) reached; proceeding with the best available "
                f"interpretation: role '{req.role}', location '{req.location}'."
            ],
        }

    human = json.dumps({
        "request": req.model_dump(mode="json"),
        "previous_questions_and_answers": state.get("clarifications", []),
    })
    res = _structured(deps, ClarityAssessment, prompts.CLARITY_SYSTEM, human)
    notes = list(res.notes)

    if res.value is None:  # deterministic fallback
        if missing:
            return {"needs_clarification": True, "clarification_questions": _generic_questions(missing),
                    "run_notes": notes + ["Clarity check unavailable; asked for the missing required fields."]}
        return {"needs_clarification": False, "clarification_questions": [],
                "run_notes": notes + ["Clarity check unavailable; assumed the request is clear."]}

    questions = [q.strip() for q in res.value.questions if q and q.strip()][:3]
    needs = (not res.value.is_clear) and bool(questions)
    if missing and not needs:  # guard rail: never search without role and location
        needs, questions = True, _generic_questions(missing)
    return {"needs_clarification": needs,
            "clarification_questions": questions if needs else [],
            "run_notes": notes}


def _is_blank(answer: str) -> bool:
    """True for an answer with no content at all (empty, whitespace or punctuation only).

    Wording such as "any" or "whatever" is deliberately NOT treated as blank here: the LLM
    judges those (see CLARITY_SYSTEM and MERGE_SYSTEM). A blank answer cannot be judged by anyone.
    """
    return not any(ch.isalnum() for ch in answer)


def _normalise_answers(reply: Any, questions: List[str]) -> List[str]:
    if isinstance(reply, str):
        answers = [reply]
    elif isinstance(reply, dict):
        answers = [str(reply.get(q, "")) for q in questions]
    elif isinstance(reply, (list, tuple)):
        answers = [str(a) for a in reply]
    else:
        answers = []
    answers = (answers + [""] * len(questions))[: len(questions)]
    return [a.strip() for a in answers]


def ask_user(state: Dict[str, Any], deps: Deps) -> Dict[str, Any]:
    """HUMAN-IN-THE-LOOP pause #1. Nothing before interrupt() may have side effects:
    on resume LangGraph re-runs this node from the top and interrupt() returns the answer."""
    questions = state.get("clarification_questions", [])
    rounds = state.get("clarification_rounds", 0)
    reply = interrupt({"type": "clarification", "round": rounds + 1, "questions": questions})
    answers = _normalise_answers(reply, questions)
    return {
        "clarifications": [{"question": q, "answer": a} for q, a in zip(questions, answers)],
        "clarification_rounds": rounds + 1,
        "needs_clarification": False,
        "answers_unusable": bool(questions) and all(_is_blank(a) for a in answers),
    }


def merge_answers(state: Dict[str, Any], deps: Deps) -> Dict[str, Any]:
    old = _request(state)
    usable = [c for c in state.get("clarifications", []) if not _is_blank(str(c.get("answer", "")))]
    if not usable:  # nothing to merge: skip the LLM call (it would only burn quota)
        return {"run_notes": ["No usable answers to merge; the request is unchanged."]}
    human = json.dumps({
        "original_request": old.model_dump(mode="json"),
        "questions_and_answers": usable,
    })
    res = _structured(deps, HiringRequest, prompts.MERGE_SYSTEM, human)
    notes = list(res.notes)
    if res.value is None:
        return {"run_notes": notes + ["Could not merge the user's answers automatically; request unchanged."]}
    merged = res.value.model_dump()
    for key, new_value in merged.items():  # never let the LLM erase known facts
        if new_value in (None, ""):
            merged[key] = getattr(old, key)
    return {"request": HiringRequest.model_validate(merged).model_dump(mode="json"), "run_notes": notes}


# ------------------------------------------------------------------ planning
def plan_search(state: Dict[str, Any], deps: Deps) -> Dict[str, Any]:
    req = _request(state)
    notes: List[str] = []
    res = _structured(deps, SearchPlanDraft, prompts.PLAN_SYSTEM, json.dumps(req.model_dump(mode="json")))
    notes += res.notes

    if res.value is None:
        draft = SearchPlanDraft(title_variants=[req.role], location=req.location,
                                country=deps.settings.default_country)
        notes.append(f"Planner unavailable; searched only the literal role and assumed country "
                     f"'{deps.settings.default_country}'.")
    else:
        draft = res.value

    country = draft.country.strip().lower()
    if country not in SUPPORTED_COUNTRIES:
        notes.append(f"Location '{req.location}' is not covered by the jobs API (country {country!r}); no postings can be fetched.")
        country = ""

    variants: List[str] = []
    for title in [req.role] + list(draft.title_variants):
        title = title.strip()
        if title and title.lower() not in [v.lower() for v in variants]:
            variants.append(title)

    local_currency = COUNTRY_CURRENCY.get(country, "")
    if req.currency and local_currency and req.currency != local_currency:
        notes.append(f"Requested currency {req.currency}, but postings are priced in {local_currency}; "
                     f"no exchange-rate conversion is applied, so figures are reported in {local_currency}.")

    plan = SearchPlan(
        title_variants=variants[:6],
        location=(draft.location.strip() or req.location),
        country=country,
        broader_location=(draft.broader_location or None),
        currency=local_currency or (req.currency or ""),
    )
    return {"search_plan": plan.model_dump(mode="json"), "run_notes": notes}


def _clean_plan_edit(base: SearchPlan, edit: Dict[str, Any]) -> SearchPlan:
    """Validate a user's plan edit. Raises ValueError with a message safe to show the user."""
    merged: Dict[str, Any] = {**base.model_dump(), **edit}

    variants = merged.get("title_variants")
    if isinstance(variants, str):  # a UI text box may send "a, b, c"
        variants = variants.split(",")
    if isinstance(variants, list):
        cleaned: List[str] = []
        for v in variants:
            v = str(v).strip()
            if v and v.lower() not in [c.lower() for c in cleaned]:
                cleaned.append(v)
        merged["title_variants"] = cleaned[:MAX_TITLE_VARIANTS]
    for key in ("location", "country", "currency"):
        if isinstance(merged.get(key), str):
            merged[key] = merged[key].strip()
    if isinstance(merged.get("country"), str):
        merged["country"] = merged["country"].lower()

    try:
        plan = SearchPlan.model_validate(merged)
    except ValidationError as exc:
        fields = ", ".join(sorted({str(e["loc"][0]) for e in exc.errors() if e["loc"]}))
        raise ValueError(f"Invalid value for: {fields}.") from exc
    if not plan.location:
        raise ValueError("Location cannot be empty.")
    if "country" in edit and plan.country not in SUPPORTED_COUNTRIES:
        raise ValueError(
            f"Country {plan.country!r} is not supported. Use one of: {', '.join(sorted(SUPPORTED_COUNTRIES))}."
        )
    return plan


def approve_plan(state: Dict[str, Any], deps: Deps) -> Dict[str, Any]:
    """HUMAN-IN-THE-LOOP pause #2. The reply must be one of:

    * ``{"action": "approve"}``
    * ``{"action": "edit", "plan": {...fields to change...}}``
    * ``{"action": "reject"}``

    Anything else (or an invalid edit) is NOT treated as approval: the node asks
    again with an explanation, and gives up after MAX_PLAN_ATTEMPTS bad replies.
    The graph routes on ``plan_decision`` (see ``route_after_approval``).
    """
    plan = _plan(state)
    attempts = state.get("plan_attempts", 0)
    payload: Dict[str, Any] = {"type": "plan_approval", "plan": plan.model_dump(mode="json"),
                               "attempt": attempts + 1}
    if state.get("plan_error"):
        payload["error"] = state["plan_error"]
    reply = interrupt(payload)

    if isinstance(reply, dict):
        action = reply.get("action")
    elif isinstance(reply, str):
        action = reply.strip().lower()
    else:
        action = None

    if action == "approve":
        logger.info("Search plan approved.")
        return {"plan_approved": True, "plan_decision": "approve", "plan_error": "",
                "run_notes": ["User approved the search plan."]}
    if action == "reject":
        logger.info("Search plan rejected by the user; stopping before any fetch.")
        return {"plan_approved": False, "plan_decision": "reject", "status": "rejected",
                "run_notes": ["User rejected the search plan; the run stopped before any jobs were fetched."]}

    error = "Reply must be 'approve', 'reject', or 'edit' with a plan object."
    if action == "edit" and isinstance(reply, dict) and isinstance(reply.get("plan"), dict):
        try:
            edited = _clean_plan_edit(plan, reply["plan"])
        except ValueError as exc:
            error = str(exc)
        else:
            logger.info("Search plan edited and approved.")
            return {"search_plan": edited.model_dump(mode="json"), "plan_approved": True,
                    "plan_decision": "approve", "plan_error": "",
                    "run_notes": ["User edited the search plan before fetching."]}

    attempts += 1
    if attempts >= MAX_PLAN_ATTEMPTS:
        return {"plan_approved": False, "plan_decision": "reject", "status": "rejected",
                "plan_attempts": attempts, "plan_error": error,
                "run_notes": [f"Plan not confirmed after {attempts} invalid replies ({error}); the run was stopped."]}
    return {"plan_decision": "retry", "plan_attempts": attempts, "plan_error": error,
            "run_notes": [f"Plan reply not accepted: {error}"]}


# ------------------------------------------------------------------ fetching
def _make_call(i: int, what: str, plan: SearchPlan, pages: int) -> Dict[str, Any]:
    return {"name": "search_jobs", "id": f"call-{i}", "type": "tool_call",
            "args": {"what": what, "where": plan.location, "country": plan.country,
                     "max_days_old": plan.max_days_old, "max_pages": pages}}


def _tool_calls_from_model(plan: SearchPlan, deps: Deps, notes: List[str]) -> List[Dict[str, Any]]:
    """Let the model decide which search_jobs calls to make; validate every one."""
    cap = deps.settings.max_tool_calls
    raw_calls: List[Dict[str, Any]] = []
    messages = [SystemMessage(prompts.FETCH_SYSTEM.format(max_calls=cap)), HumanMessage(plan.model_dump_json())]
    candidates = []
    if deps.health.primary_blocked:
        notes.append("Tool-calling: primary model skipped (daily quota already exhausted).")
    else:
        candidates.append(("primary", deps.llm))
    if deps.fallback_llm is not None:
        candidates.append(("fallback", deps.fallback_llm))

    for role, model in candidates:
        for attempt in range(2):  # one retry, only for transient problems
            try:
                ai = model.bind_tools([search_jobs]).invoke(messages)
                raw_calls = list(getattr(ai, "tool_calls", None) or [])
                if role == "fallback":
                    notes.append("Tool-calling step used the fallback model.")
                break
            except Exception as exc:  # noqa: BLE001
                kind = classify_llm_error(exc)
                if kind in TRANSIENT_KINDS and attempt == 0:
                    deps.sleep(wait_seconds(exc, deps.settings.llm_retry_delay_seconds, 0))
                    continue
                if role == "primary" and deps.fallback_llm is not None:
                    if kind == DAILY:
                        deps.health.block_primary(describe_error(exc))
                    elif kind in TRANSIENT_KINDS:
                        deps.health.block_primary(describe_error(exc), TRANSIENT_COOLDOWN_SECONDS)
                    logger.warning("Tool-calling: primary model failed (%s); switching to the fallback model.",
                                   describe_error(exc))
                notes.append(f"Tool-calling step failed on {role} model ({describe_error(exc)}).")
                break
        if raw_calls:
            break
    if not raw_calls and any("Tool-calling step failed" in n for n in notes):
        notes.append("Ran the search plan directly.")

    calls: List[Dict[str, Any]] = []
    seen = set()
    overridden = False
    for rc in raw_calls:
        args = rc.get("args") or {}
        what = str(args.get("what", "")).strip()
        if rc.get("name") != "search_jobs" or not what or what.lower() in seen:
            continue
        seen.add(what.lower())
        try:
            pages = int(args.get("max_pages") or plan.max_pages_per_title)
        except (TypeError, ValueError):
            pages = plan.max_pages_per_title
        pages = max(1, min(pages, plan.max_pages_per_title))
        if (str(args.get("where", plan.location)) != plan.location
                or str(args.get("country", plan.country)).lower() != plan.country):
            overridden = True  # the model may choose titles; it may not move the search
        calls.append(_make_call(len(calls) + 1, what, plan, pages))
        if len(calls) >= cap:
            break
    if overridden:
        notes.append("The model proposed a different location/country; the approved plan's values were enforced.")
    if not calls:
        if not raw_calls and not any("Tool-calling step failed" in n for n in notes):
            notes.append("The model made no search_jobs calls; ran the search plan directly.")
        calls = [_make_call(i + 1, v, plan, plan.max_pages_per_title)
                 for i, v in enumerate(plan.title_variants[:cap])]
    return calls


def fetch_postings(state: Dict[str, Any], deps: Deps) -> Dict[str, Any]:
    plan = _plan(state)
    info = dict(state.get("fetch_info") or {})
    notes: List[str] = []

    if not plan.country:
        notes.append("Fetch skipped: no supported country for this location.")
        return {"fetch_fatal": True, "run_notes": notes}

    pool = [JobPosting.model_validate(p) for p in state.get("candidate_postings", [])]
    new: List[JobPosting] = []
    errors: List[str] = []
    warnings: List[str] = []
    total_available = 0

    calls = _tool_calls_from_model(plan, deps, notes)
    for i, call in enumerate(calls):
        if i:
            deps.sleep(deps.settings.adzuna_request_delay_seconds)
        msg = search_jobs.invoke(call)
        artifact = getattr(msg, "artifact", None) or {}
        if artifact.get("error"):
            errors.append(artifact["error"])
            continue
        warnings += artifact.get("warnings", [])
        total_available += artifact.get("total_available") or 0
        for raw in artifact.get("postings", []):
            try:
                new.append(JobPosting.model_validate(raw))
            except ValidationError:
                warnings.append("Dropped one posting that failed validation.")

    fatal = bool(errors) and not new
    for err in dict.fromkeys(errors):
        notes.append(f"Jobs API problem: {err}")
    notes += list(dict.fromkeys(warnings))
    if fatal:
        notes.append("No postings could be fetched this round, so no further retries will be attempted.")

    deduped = dedupe_postings(pool + new)
    logger.info("Fetch round: %d tool call(s), %d new postings, %d duplicates removed, %d error(s).",
                len(calls), len(new), deduped.total_removed, len(errors))
    info.update({
        "raw_fetched_total": info.get("raw_fetched_total", 0) + len(new),
        "duplicates_removed_total": info.get("duplicates_removed_total", 0) + deduped.total_removed,
        "api_total_available_last_round": total_available,
        "tool_calls_last_round": len(calls),
    })
    return {
        "candidate_postings": [p.model_dump(mode="json") for p in deduped.unique],
        "fetch_info": info,
        "fetch_fatal": fatal,
        "run_notes": notes,
    }


def filter_postings(state: Dict[str, Any], deps: Deps) -> Dict[str, Any]:
    """Keep only relevant postings and record this attempt."""
    plan = _plan(state)
    pool = [JobPosting.model_validate(p) for p in state.get("candidate_postings", [])]
    relevant, irrelevant = filter_relevant(pool, plan.title_variants)
    enough = len(relevant) >= deps.settings.min_relevant_postings
    logger.info("Relevance filter: %d relevant / %d irrelevant (need %d).",
                len(relevant), len(irrelevant), deps.settings.min_relevant_postings)
    attempt = {
        "attempt": state.get("retry_count", 0), "titles": plan.title_variants,
        "location": plan.location, "max_days_old": plan.max_days_old,
        "pool_size": len(pool), "relevant": len(relevant), "irrelevant": len(irrelevant),
    }
    return {
        "postings": [p.model_dump(mode="json") for p in relevant],
        "search_sufficient": enough,
        "search_attempts": [attempt],
    }


def broaden_search(state: Dict[str, Any], deps: Deps) -> Dict[str, Any]:
    """Widen the plan. Retry 1: longer date window and more pages.
    Retry 2: wider location and extra title synonyms."""
    plan = _plan(state)
    attempt = state.get("retry_count", 0) + 1
    notes: List[str] = []
    if attempt == 1:
        plan.max_days_old = min(plan.max_days_old * 2, 90)
        plan.max_pages_per_title = min(plan.max_pages_per_title * 2, 6)
        notes.append(f"Broadening 1/{deps.settings.max_search_retries}: date window widened to "
                     f"{plan.max_days_old} days and up to {plan.max_pages_per_title} pages per title.")
    else:
        plan.max_days_old = 90
        if plan.broader_location and plan.broader_location != plan.location:
            notes.append(f"Broadening {attempt}/{deps.settings.max_search_retries}: location widened from "
                         f"'{plan.location}' to '{plan.broader_location}'.")
            plan.location = plan.broader_location
        res = _structured(deps, TitleVariants, prompts.BROADEN_SYSTEM,
                          json.dumps({"role": _request(state).role, "current_titles": plan.title_variants}))
        notes += res.notes
        if res.value:
            known = {v.lower() for v in plan.title_variants}
            extra = [v.strip() for v in res.value.variants if v.strip() and v.strip().lower() not in known][:3]
            plan.title_variants = (plan.title_variants + extra)[:8]
            if extra:
                notes.append(f"Added title variants: {', '.join(extra)}.")
    return {"search_plan": plan.model_dump(mode="json"), "retry_count": attempt, "run_notes": notes}


def fetch_complete(state: Dict[str, Any], deps: Deps) -> Dict[str, Any]:
    """End of the fetch stage (analysis and the brief are added in the next phase)."""
    n = len(state.get("postings", []))
    notes: List[str] = []
    if not state.get("search_sufficient"):
        notes.append(
            f"Only {n} relevant postings were found (target {deps.settings.min_relevant_postings}) after "
            f"{state.get('retry_count', 0)} broadening attempt(s); conclusions rest on limited evidence."
        )
    return {"status": "fetched", "run_notes": notes}


# ----------------------------------------------------------------- analysis
def analyze_batch(state: Dict[str, Any], deps: Deps) -> Dict[str, Any]:
    """One parallel branch (LangGraph Send): the LLM reads one batch of postings."""
    number = state["batch_number"]
    postings = [JobPosting.model_validate(p) for p in state["batch_postings"]]
    res = _structured(deps, BatchSkills, BATCH_SYSTEM, batch_prompt(postings))
    skills = ground(postings, res.value) if res.value else {}
    notes = list(res.notes)
    if res.value is None:
        notes.append(f"Skill batch {number}: the LLM was unavailable; only the curated skill list was used for it.")
    return {"batch_results": [{"batch": number, "ok": res.value is not None, "skills": skills}],
            "run_notes": notes}


def analyze_market(state: Dict[str, Any], deps: Deps) -> Dict[str, Any]:
    """Deterministic market analysis (no LLM). A failure here must never lose the fetched data,
    so errors are logged, noted, and the run continues with empty stats."""
    try:
        plan = _plan(state)
        postings = [JobPosting.model_validate(p) for p in state.get("postings", [])]
        stats = analyze_postings(
            postings, plan=plan, request=_request(state),
            fetch_info=state.get("fetch_info") or {},
            search_sufficient=bool(state.get("search_sufficient")),
            retry_count=state.get("retry_count", 0),
            min_target=deps.settings.min_relevant_postings, now=deps.now(),
            llm_skills=merge_batches(state.get("batch_results", [])),
        )
    except Exception as exc:  # noqa: BLE001 - analysis must not crash the graph
        logger.exception("Market analysis failed")
        return {"stats": {}, "run_notes": [f"Market analysis failed ({type(exc).__name__}); no statistics were produced."]}
    logger.info("Analysis done: %d postings, outlook=%s.", stats.overview.total_relevant, stats.outlook.label)
    return {"stats": stats.model_dump(mode="json")}
