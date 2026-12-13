"""Assemble the MarketBrief from verified statistics, postings and the validated narrative."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from scout.analysis.llm_skills import merge_batches
from scout.analysis.schemas import MarketStats
from scout.models import HiringRequest, JobPosting, SearchPlan
from scout.report.facts import build_insights
from scout.report.narrative import Narrative, NarrativeContext, build_context, fallback_narrative, write_narrative
from scout.report.schemas import (
    Insight, MarketBrief, OutlookSummary, QuestionAnswer, Recommendations, RunNotes, SalaryBand,
    SourcePosting, TitleOption,
)

OUTLOOK_ADVICE = {
    "Favourable": "Talent looks plentiful relative to demand; a standard market-rate offer is likely to be competitive.",
    "Competitive": "Many employers are chasing the same profile, so pay and the quality of the job advert matter.",
    "Hard to fill": "Expect a long time-to-hire or a premium on pay.",
}


def title_options(stats: MarketStats) -> List[TitleOption]:
    return [TitleOption(title=i.name, postings=i.count) for i in stats.overview.title_distribution]


def build_salary_band(stats: MarketStats) -> Optional[SalaryBand]:
    s = stats.salary
    if s is None or not s.disclosed_count or s.median is None:
        return None
    level = stats.confidence.salary.level
    if s.p25 is not None and s.p75 is not None:
        note = f"Middle 50% of {s.disclosed_count} disclosed annual salaries ({s.currency})."
        if level == "Low":
            note += " Directional only: few postings disclose pay."
        if s.period_inferred_count:
            note += f" {s.period_inferred_count} figure(s) were converted from hourly or monthly pay."
        return SalaryBand(currency=s.currency, low=s.p25, high=s.p75, median=s.median,
                          based_on_postings=s.disclosed_count, confidence=level, note=note)
    return SalaryBand(currency=s.currency, median=s.median, based_on_postings=s.disclosed_count, confidence=level,
                      note=f"Only {s.disclosed_count} disclosed salary(ies): too few for a band, so only the median is shown.")


def _dedupe(items: Sequence[str]) -> List[str]:
    return list(dict.fromkeys(items))


def _run_notes(state: Dict[str, Any], stats: Optional[MarketStats], n: int, extra: Sequence[str]) -> RunNotes:
    info = state.get("fetch_info") or {}
    return RunNotes(
        questions_and_answers=[QuestionAnswer(question=c.get("question", ""), answer=c.get("answer", ""))
                               for c in state.get("clarifications", [])],
        clarification_rounds=int(state.get("clarification_rounds", 0) or 0),
        search_attempts=list(state.get("search_attempts", [])),
        postings_fetched=int(info.get("raw_fetched_total", 0) or 0),
        duplicates_removed=int(info.get("duplicates_removed_total", 0) or 0),
        postings_analysed=n,
        assumptions=list(stats.assumptions) if stats else [],
        notes=_dedupe(list(state.get("run_notes", [])) + list(extra)),
    )


def _sources(postings: Sequence[JobPosting]) -> List[SourcePosting]:
    return [SourcePosting(id=p.id, title=p.title, company=p.company, location=p.location, posted=p.created,
                          url=p.url, salary_disclosed=p.has_disclosed_salary) for p in postings]


def compose_brief(state: Dict[str, Any], deps: Any) -> MarketBrief:
    """Build the brief from graph state. Never raises for LLM problems (templates take over)."""
    request = HiringRequest.model_validate(state.get("request") or {})
    postings = [JobPosting.model_validate(p) for p in state.get("postings", [])]
    if not state.get("stats"):
        return no_data_brief(state, request, deps, postings)

    stats = MarketStats.model_validate(state["stats"])
    insights = build_insights(stats, postings, merge_batches(state.get("batch_results", [])))
    ctx = build_context(stats, insights, title_options(stats))
    narrative = write_narrative(ctx, deps)

    for ins in insights:
        ins.implication = narrative.implications.get(ins.id)
    untraceable = [i.id for i in insights if not i.traceable]
    extra = list(narrative.notes)
    if untraceable:
        extra.append("Self-check: the posting ids behind these insights did not reproduce the reported counts: "
                     + ", ".join(untraceable) + ".")

    notes_list = [OUTLOOK_ADVICE[stats.outlook.label]]
    if stats.outlook.insufficient_evidence:
        notes_list.append("The outlook is a neutral default because the evidence is thin; do not treat it as a finding.")
    recs = Recommendations(suggested_title=narrative.suggested_title, title_options=ctx.title_options,
                           salary_band=build_salary_band(stats), lead_skills=narrative.lead_skills,
                           rationale=narrative.rationale, notes=notes_list)
    return MarketBrief(
        generated_at=stats.generated_at, role=stats.role, location=stats.location, country=stats.country,
        currency=stats.currency, window_days=stats.window_days, request=request.model_dump(mode="json"),
        data_available=stats.overview.total_relevant > 0, summary=narrative.summary, insights=insights,
        recommendations=recs,
        hiring_outlook=OutlookSummary(label=stats.outlook.label, reason=narrative.outlook_reason,
                                      score=stats.outlook.score, max_score=stats.outlook.max_score,
                                      insufficient_evidence=stats.outlook.insufficient_evidence,
                                      confidence=stats.confidence.outlook.level),
        overall_confidence=stats.confidence.overall.level,
        overall_confidence_reasons=list(stats.confidence.overall.reasons),
        limitations=list(stats.limitations),
        run_notes=_run_notes(state, stats, stats.overview.total_relevant, extra),
        sources=_sources(postings), narrative_source=narrative.source)


def no_data_brief(state: Dict[str, Any], request: HiringRequest, deps: Any, postings: Sequence[JobPosting]) -> MarketBrief:
    """Used when the analysis step produced no statistics at all (it failed or was skipped)."""
    try:
        plan = SearchPlan.model_validate(state["search_plan"])
        location, country, currency, window = plan.location, plan.country, plan.currency, plan.max_days_old
    except Exception:  # noqa: BLE001 - no plan either (very early failure)
        location, country, currency, window = request.location, "", request.currency or "", 0
    role = request.role or "the requested role"
    now = deps.now() if hasattr(deps, "now") else datetime.now(timezone.utc)
    summary = (f"No market statistics could be produced for {role} in {location or 'the requested location'}. "
               "The notes below explain what happened, and no figures should be inferred from this brief.")
    insight = Insight(id="demand", topic="demand", finding="No statistics were available, so no finding can be reported.",
                      confidence="Low", confidence_reasons=["The analysis step produced no result."], postings_behind=0)
    reason = "Not enough evidence to judge hiring difficulty; Competitive is a neutral default, not a finding."
    return MarketBrief(
        generated_at=now, role=role, location=location, country=country, currency=currency, window_days=window,
        request=request.model_dump(mode="json"), data_available=False, summary=summary, insights=[insight],
        recommendations=Recommendations(suggested_title=role, rationale="No data to base a recommendation on.",
                                        notes=["Broaden the role or location and run the agent again."]),
        hiring_outlook=OutlookSummary(label="Competitive", reason=reason, score=0, max_score=0,
                                      insufficient_evidence=True, confidence="Low"),
        overall_confidence="Low", overall_confidence_reasons=["No statistics were produced."],
        limitations=["Adzuna lists job adverts, not hires or candidate supply: this brief describes employer demand."],
        run_notes=_run_notes(state, None, len(postings), []), sources=_sources(postings), narrative_source="fallback")
