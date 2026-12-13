"""Orchestrates the deterministic analysis: relevant postings in, ``MarketStats`` out.

No LLM is involved and no I/O happens here, so the whole module is trivially
testable and cannot invent a number. The LangGraph node ``analyze_market`` is a
thin wrapper around ``analyze_postings``.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from scout.analysis.confidence import build_confidence
from scout.analysis.employers import analyze_employers
from scout.analysis.market import build_overview
from scout.analysis.outlook import assess_outlook
from scout.analysis.salary import HOURS_PER_YEAR, MONTHS_PER_YEAR, PERIOD_THRESHOLDS
from scout.analysis.salary_stats import compute_salary_stats
from scout.analysis.schemas import MarketStats, SalaryStats
from scout.analysis.skills import analyze_skills
from scout.models import HiringRequest, JobPosting, SearchPlan

logger = logging.getLogger(__name__)


def _assumptions(currency: str) -> List[str]:
    hourly, monthly = PERIOD_THRESHOLDS.get(currency, PERIOD_THRESHOLDS["default"])
    return [
        "All postings in a run come from one Adzuna country and therefore one currency"
        f"{' (' + currency + ')' if currency else ''}; no currency conversion is performed and currencies are never mixed.",
        "Each posting contributes one annual figure: the midpoint of its stated range (or its single stated figure).",
        f"The pay period is inferred from the number's size (below {hourly:,.0f} = hourly, below {monthly:,.0f} = "
        f"monthly, otherwise annual, for {currency or 'the default currency'}); hourly x {HOURS_PER_YEAR}, monthly x {MONTHS_PER_YEAR}.",
        "Percentiles use linear interpolation (the same method as Excel's PERCENTILE.INC).",
        "Skills come from a curated taxonomy matched against each posting's title and description; a skill is counted once per posting.",
        "Seniority is read from title words and work mode from text keywords; both are approximations.",
    ]


def _limitations(*, n: int, plan: SearchPlan, request: Optional[HiringRequest], stats_salary: Optional[SalaryStats],
                 undated: int, desc_missing: int, unnamed: int, skills_median_chars: Optional[int],
                 search_sufficient: bool, fetch_info: Dict[str, Any]) -> List[str]:
    out = [
        "Adzuna lists job adverts, not hires or candidate supply: this brief describes employer demand.",
        "Postings are the results the API returned for the searched titles and date window, not a random sample of the market.",
    ]
    if n == 0:
        out.append("No relevant postings were found, so no market statistics could be computed.")
    elif n < 30:
        out.append(f"Small sample ({n} postings): treat every figure as indicative only.")
    total_avail = fetch_info.get("api_total_available_last_round")
    if total_avail and n:
        out.append(f"Adzuna reported about {total_avail} matching listings in the last search round (counts can "
                   f"overlap across title variants); {n} relevant unique postings were analysed.")
    if not search_sufficient and n:
        out.append("The search target was not reached even after broadening, so conclusions rest on limited evidence.")
    if stats_salary is not None and stats_salary.disclosure_pct is not None and stats_salary.disclosure_pct < 50:
        out.append(f"Only {stats_salary.disclosure_pct}% of postings disclose salary; the statistics describe that subset only.")
    if desc_missing:
        out.append(f"{desc_missing} posting(s) had no description and were skipped in skills analysis.")
    if skills_median_chars is not None and skills_median_chars < 800:
        out.append(f"Descriptions are short (median {skills_median_chars} characters), probably a snippet of the full advert; "
                   "skill frequencies are likely understated and skills outside the tracked list are not counted.")
    if unnamed:
        out.append(f"{unnamed} posting(s) did not name the employer.")
    if undated:
        out.append(f"{undated} posting(s) had no posting date and are excluded from recency figures.")
    if request is not None:
        if request.experience_level:
            out.append(f"Requested experience level '{request.experience_level}' cannot be filtered in the jobs API; "
                       "the seniority mix shows what postings state in their titles instead.")
        if request.work_mode and request.work_mode != "any":
            out.append(f"Requested work mode '{request.work_mode}' cannot be filtered in the jobs API; the work-mode "
                       "mix is based on keywords in the posting text.")
        if request.currency and plan.currency and request.currency != plan.currency:
            out.append(f"Requested currency {request.currency}; postings are priced in {plan.currency} and are reported "
                       "in that currency without conversion.")
    return out


def analyze_postings(
    postings: Sequence[JobPosting], *, plan: SearchPlan, request: Optional[HiringRequest] = None,
    fetch_info: Optional[Dict[str, Any]] = None, search_sufficient: bool = True, retry_count: int = 0,
    min_target: int = 25, now: Optional[datetime] = None,
    llm_skills: Optional[Dict[str, Dict[str, str]]] = None,
) -> MarketStats:
    now = now or datetime.now(timezone.utc)
    fetch_info = fetch_info or {}
    n = len(postings)
    currency = (plan.currency or "").strip().upper()

    overview = build_overview(postings, plan.title_variants, now)
    salary = compute_salary_stats(postings, currency) if currency else None
    skills = analyze_skills(postings, extra=llm_skills)
    employers = analyze_employers(postings)

    raw = int(fetch_info.get("raw_fetched_total") or 0)
    dup_share = (fetch_info.get("duplicates_removed_total", 0) / raw * 100) if raw else None
    outlook = assess_outlook(overview=overview, skills=skills, window_days=plan.max_days_old,
                             duplicate_share_pct=dup_share, raw_fetched=raw)
    confidence = build_confidence(
        n=n, min_target=min_target, search_sufficient=search_sufficient, retries_used=retry_count,
        disclosed=salary.disclosed_count if salary else 0, disclosure_pct=salary.disclosure_pct if salary else None,
        skills_analyzed=skills.postings_analyzed, median_chars=skills.median_description_chars,
        named_employers=employers.named_postings, signals_available=len(outlook.signals))
    limitations = _limitations(
        n=n, plan=plan, request=request, stats_salary=salary, undated=overview.recent.undated_postings,
        desc_missing=skills.postings_without_description, unnamed=employers.unnamed_postings,
        skills_median_chars=skills.median_description_chars, search_sufficient=search_sufficient,
        fetch_info=fetch_info)

    return MarketStats(
        generated_at=now, role=(request.role if request else "") or (plan.title_variants[0] if plan.title_variants else ""),
        location=plan.location, country=plan.country, currency=currency, window_days=plan.max_days_old,
        title_variants=list(plan.title_variants), overview=overview, salary=salary, skills=skills,
        employers=employers, outlook=outlook, confidence=confidence, limitations=limitations,
        assumptions=_assumptions(currency) + ([
            "An LLM also read the postings in batches; a skill it proposed was kept only if that posting's text "
            "supports it, then counted with the curated list."] if llm_skills else []))
