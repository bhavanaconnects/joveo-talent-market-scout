"""Market-demand statistics: titles, seniority, work mode, locations, recency.

Everything here is keyword/date counting. Seniority (from title words) and work mode
(from text keywords) are APPROXIMATIONS and are labelled as such in the report;
Adzuna has no experience-level or remote filter, so these mixes are how the
requested experience level / work mode are made visible instead.
"""
from __future__ import annotations

import re
import statistics
from collections import Counter
from datetime import datetime, timezone
from typing import Callable, List, Optional, Sequence

from scout.analysis.dedupe import normalise_text
from scout.analysis.relevance import is_relevant
from scout.analysis.schemas import CountItem, MarketOverview, RecentActivity
from scout.models import JobPosting

_ENTRY = {"intern", "internship", "trainee", "junior", "jr", "graduate", "fresher", "entry"}
_SENIOR = {"senior", "sr", "lead", "principal", "staff"}
_MANAGEMENT = {"manager", "head", "director", "vp", "chief"}
ENTRY, SENIOR, MANAGEMENT, UNSPECIFIED = "Entry-level", "Senior / lead", "Management", "Mid / not stated in title"

_REMOTE = re.compile(r"\bremote\b|work from home|\bwfh\b")
_HYBRID = re.compile(r"\bhybrid\b")
_ONSITE = re.compile(r"on-?site|work from office|in-office")

# Only spellings that are certainly the same city.
_CITY_ALIASES = {"bengaluru": "bangalore", "bombay": "mumbai", "gurugram": "gurgaon",
                 "madras": "chennai", "calcutta": "kolkata"}


def _items(counter: Counter, total: int, top_n: Optional[int] = None) -> List[CountItem]:
    rows = sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))
    if top_n:
        rows = rows[:top_n]
    return [CountItem(name=n, count=c, pct=round(c / total * 100, 1)) for n, c in rows] if total else []


def title_distribution(postings: Sequence[JobPosting], variants: Sequence[str]) -> List[CountItem]:
    """Group postings by the most specific (longest) title variant their title matches."""
    ordered = sorted(variants, key=lambda v: -len(normalise_text(v).split()))
    counter: Counter = Counter()
    for p in postings:
        match = next((v for v in ordered if is_relevant(p.title, [v])), None)
        counter[match.strip() if match else "Other"] += 1
    return _items(counter, len(postings))


def classify_seniority(title: str) -> str:
    words = set(normalise_text(title).split())
    if words & _MANAGEMENT:
        return MANAGEMENT
    if words & _SENIOR:
        return SENIOR
    if words & _ENTRY:
        return ENTRY
    return UNSPECIFIED


def seniority_mix(postings: Sequence[JobPosting]) -> List[CountItem]:
    return _items(Counter(classify_seniority(p.title) for p in postings), len(postings))


def classify_work_mode(p: JobPosting) -> str:
    text = f"{p.title} {p.description}".lower()
    if _HYBRID.search(text):
        return "Hybrid"
    if _REMOTE.search(text):
        return "Remote"
    if _ONSITE.search(text):
        return "On-site"
    return "Not stated"


def work_mode_mix(postings: Sequence[JobPosting]) -> List[CountItem]:
    return _items(Counter(classify_work_mode(p) for p in postings), len(postings))


def location_key(location: Optional[str]) -> str:
    """First comma-separated part of the location, with certain city aliases merged."""
    first = (location or "").split(",")[0].strip().lower()
    return _CITY_ALIASES.get(first, first)


def location_distribution(postings: Sequence[JobPosting], top_n: int = 10) -> tuple:
    counter: Counter = Counter()
    unknown = 0
    for p in postings:
        key = location_key(p.location)
        if key:
            counter[key.title()] += 1
        else:
            unknown += 1
    return _items(counter, len(postings), top_n), unknown


def recent_activity(postings: Sequence[JobPosting], now: datetime) -> RecentActivity:
    ages: List[float] = []
    dates: List[datetime] = []
    for p in postings:
        if p.created is None:
            continue
        created = p.created if p.created.tzinfo else p.created.replace(tzinfo=timezone.utc)
        dates.append(created)
        ages.append(max(0.0, (now - created).total_seconds() / 86400))  # future dates -> age 0
    act = RecentActivity(dated_postings=len(dates), undated_postings=len(postings) - len(dates))
    if not dates:
        return act
    act.last_7_days = sum(1 for a in ages if a <= 7)
    act.last_14_days = sum(1 for a in ages if a <= 14)
    act.last_30_days = sum(1 for a in ages if a <= 30)
    act.share_last_7_days_pct = round(act.last_7_days / len(dates) * 100, 1)
    act.median_age_days = round(statistics.median(ages), 1)
    act.newest_posted, act.oldest_posted = max(dates), min(dates)
    return act


def build_overview(postings: Sequence[JobPosting], variants: Sequence[str], now: datetime) -> MarketOverview:
    locations, unknown = location_distribution(postings)
    return MarketOverview(
        total_relevant=len(postings),
        title_distribution=title_distribution(postings, variants),
        seniority_mix=seniority_mix(postings),
        work_mode_mix=work_mode_mix(postings),
        locations=locations, unknown_location_postings=unknown,
        recent=recent_activity(postings, now),
    )
