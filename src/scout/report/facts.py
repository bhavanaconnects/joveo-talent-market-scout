"""Turn MarketStats into evidence-backed insights (pure Python, no LLM).

Each insight sentence is built from the statistics, and the ids of the postings
behind it are recomputed from the postings themselves. If the recomputed count
does not equal the figure in MarketStats the insight is flagged ``traceable=False``
(a self-check that catches drift between the two code paths).
"""
from __future__ import annotations

from datetime import timezone
from typing import Callable, Dict, List, Optional, Sequence

from scout.analysis.employers import normalise_employer
from scout.analysis.market import ENTRY, MANAGEMENT, SENIOR, classify_seniority, classify_work_mode
from scout.analysis.salary import normalize_posting_salary
from scout.analysis.schemas import ConfidenceLevel, MarketStats
from scout.analysis.skills import posting_skills
from scout.models import JobPosting
from scout.report.schemas import Insight

MAX_IDS = 200
_ORDER = {"Low": 0, "Medium": 1, "High": 2}


def cap_level(level: ConfidenceLevel, cap: ConfidenceLevel) -> ConfidenceLevel:
    return level if _ORDER[level] <= _ORDER[cap] else cap


def money(value: float, currency: str) -> str:
    """'INR 1,450,000 (14.5 lakh)' for rupees, 'USD 95,000' otherwise."""
    text = f"{currency} {value:,.0f}"
    if currency == "INR" and value >= 100_000:
        text += f" ({value / 100_000:.1f} lakh)"
    return text


def pct(value: float) -> str:
    return f"{value:g}%"


def _cap_ids(ids: List[str]) -> tuple:
    return ids[:MAX_IDS], len(ids) > MAX_IDS


def _insight(id_: str, topic: str, finding: str, level: ConfidenceLevel, reasons: Sequence[str],
             behind: int, ids: List[str], metrics: Sequence[str], traceable: bool = True,
             by_item: Optional[Dict[str, List[str]]] = None) -> Insight:
    shown, truncated = _cap_ids(ids)
    by_item = {k: v[:MAX_IDS] for k, v in (by_item or {}).items()}
    return Insight(id=id_, topic=topic, finding=finding, confidence=level, confidence_reasons=list(reasons),
                   postings_behind=behind, posting_ids=shown, ids_truncated=truncated,
                   evidence_by_item=by_item, metrics=list(metrics), traceable=traceable)


def _ids(postings: Sequence[JobPosting], pred: Callable[[JobPosting], bool]) -> List[str]:
    return [p.id for p in postings if pred(p)]


def _age_days(p: JobPosting, now) -> Optional[float]:
    if p.created is None:
        return None
    created = p.created if p.created.tzinfo else p.created.replace(tzinfo=timezone.utc)
    return max(0.0, (now - created).total_seconds() / 86400)


def build_insights(stats: MarketStats, postings: Sequence[JobPosting],
                   llm_skills: Optional[Dict[str, Dict[str, str]]] = None) -> List[Insight]:
    """Up to nine insights, each with a confidence tag and the postings behind it."""
    n = stats.overview.total_relevant
    conf = stats.confidence
    all_ids = [p.id for p in postings]
    out: List[Insight] = []

    out.append(_insight(
        "demand", "demand",
        (f"{n} relevant postings for {stats.role} in {stats.location} were analysed "
         f"(posted within the last {stats.window_days} days)." if n else
         f"No relevant postings for {stats.role} in {stats.location} were found "
         f"(search window: last {stats.window_days} days)."),
        conf.overall.level, conf.overall.reasons, n, all_ids, ["overview.total_relevant"],
        traceable=(len(all_ids) == n)))
    if n == 0:
        out.append(_outlook_insight(stats, all_ids))
        return out

    # ---- recency
    rec = stats.overview.recent
    if rec.dated_postings:
        ids7 = _ids(postings, lambda p: (_age_days(p, stats.generated_at) is not None
                                        and _age_days(p, stats.generated_at) <= 7))
        text = (f"{rec.last_7_days} of {rec.dated_postings} dated postings ({pct(rec.share_last_7_days_pct or 0)}) "
                f"were posted in the last 7 days")
        if rec.median_age_days is not None:
            text += f"; the median posting is {rec.median_age_days:g} days old"
        out.append(_insight("recency", "recency", text + ".", conf.overall.level, conf.overall.reasons[:1],
                            rec.dated_postings, ids7, ["overview.recent.last_7_days", "overview.recent.median_age_days"],
                            traceable=(len(ids7) == rec.last_7_days)))

    # ---- compensation and transparency
    sal = stats.salary
    if sal is not None:
        disclosed_ids = _ids(postings, lambda p: normalize_posting_salary(p, sal.currency) is not None)
        ok = len(disclosed_ids) == sal.disclosed_count
        if sal.disclosed_count and sal.median is not None:
            if sal.p25 is not None and sal.p75 is not None:
                text = (f"Among the {sal.disclosed_count} postings that disclose pay, the median annual salary is "
                        f"{money(sal.median, sal.currency)} and the middle 50% earn {money(sal.p25, sal.currency)} "
                        f"to {money(sal.p75, sal.currency)}.")
            else:
                text = (f"Only {sal.disclosed_count} posting(s) disclose pay; the median annual salary is "
                        f"{money(sal.median, sal.currency)}, too few for a middle-50% range.")
            out.append(_insight("compensation", "compensation", text, conf.salary.level,
                                list(conf.salary.reasons) + list(sal.notes), sal.disclosed_count, disclosed_ids,
                                ["salary.median", "salary.p25", "salary.p75", "salary.disclosed_count"], traceable=ok))
        trans = (f"{sal.disclosed_count} of {sal.total_postings} postings ({pct(sal.disclosure_pct or 0)}) state a real salary"
                 if sal.disclosed_count else f"None of the {sal.total_postings} postings state a real salary")
        if sal.predicted_excluded:
            trans += f"; {sal.predicted_excluded} more carried only an API-estimated figure and were not counted"
        out.append(_insight("salary_transparency", "salary_transparency", trans + ".", conf.overall.level,
                            conf.salary.reasons[-1:] if sal.disclosed_count else conf.salary.reasons,
                            sal.total_postings, disclosed_ids,
                            ["salary.disclosure_pct", "salary.disclosed_count"], traceable=ok))

    # ---- skills
    sk = stats.skills
    if sk.postings_analyzed:
        readable = [p for p in postings if p.description and p.description.strip()]
        top = sk.technical[:5]
        by_item: Dict[str, List[str]] = {}
        for s in top:
            by_item[s.name] = [p.id for p in readable if s.name in posting_skills(p, llm_skills)]
        ok = all(len(by_item[s.name]) == s.count for s in top)
        if top:
            text = ("The most requested technical skills are "
                    + ", ".join(f"{s.name} ({pct(s.pct)})" for s in top)
                    + f", as a share of the {sk.postings_analyzed} postings with a description.")
            if sk.professional:
                text += (" The most requested professional skills are "
                         + ", ".join(f"{s.name} ({pct(s.pct)})" for s in sk.professional[:3]) + ".")
        else:
            text = f"None of the tracked technical skills appear in the {sk.postings_analyzed} posting descriptions."
        union = sorted({i for ids in by_item.values() for i in ids}, key=all_ids.index)
        out.append(_insight("skills", "skills", text, conf.skills.level, conf.skills.reasons, sk.postings_analyzed,
                            union, ["skills.technical", "skills.professional", "skills.postings_analyzed"],
                            traceable=ok, by_item=by_item))

    # ---- employers
    em = stats.employers
    if em.named_postings and em.top:
        top = em.top[:5]
        by_item = {t.name: [p.id for p in postings if normalise_employer(p.company) == normalise_employer(t.name)]
                   for t in top}
        ok = all(len(by_item[t.name]) == t.count for t in top)
        text = (f"{em.unique_employers} employers posted the {em.named_postings} postings that name one; "
                f"the most active are " + ", ".join(f"{t.name} ({t.count})" for t in top[:3]))
        if em.top5_share_pct is not None:
            text += f", and the top 5 account for {pct(em.top5_share_pct)} of all postings"
        union = sorted({i for ids in by_item.values() for i in ids}, key=all_ids.index)
        out.append(_insight("employers", "employers", text + ".", conf.employers.level, conf.employers.reasons,
                            em.named_postings, union, ["employers.top", "employers.unique_employers"],
                            traceable=ok, by_item=by_item))

    # ---- seniority (inferred from title words: an approximation, so capped at Medium)
    mix = {i.name: i for i in stats.overview.seniority_mix}
    if mix:
        senior_ids = _ids(postings, lambda p: classify_seniority(p.title) in (SENIOR, MANAGEMENT))
        expected = sum(mix[k].count for k in (SENIOR, MANAGEMENT) if k in mix)
        parts = ", ".join(f"{i.name} {pct(i.pct)}" for i in stats.overview.seniority_mix if i.count)
        out.append(_insight("seniority", "seniority", f"Seniority as written in job titles: {parts}.",
                            cap_level(conf.overall.level, "Medium"),
                            ["Seniority is inferred from words in the title, so it is approximate."] + conf.overall.reasons[:1],
                            n, senior_ids, ["overview.seniority_mix"], traceable=(len(senior_ids) == expected),
                            by_item={ENTRY: _ids(postings, lambda p: classify_seniority(p.title) == ENTRY)}))

    # ---- work mode (keyword based: capped at Medium)
    stated = [i for i in stats.overview.work_mode_mix if i.name != "Not stated" and i.count]
    if stated:
        stated_ids = _ids(postings, lambda p: classify_work_mode(p) != "Not stated")
        share = round(len(stated_ids) / n * 100, 1)
        parts = ", ".join(f"{i.name} {pct(i.pct)}" for i in stated)
        out.append(_insight("work_mode", "work_mode",
                            f"{pct(share)} of postings state a work mode in their text ({parts}); the rest do not say.",
                            cap_level(conf.overall.level, "Medium"),
                            ["Work mode is read from keywords in the posting text, so it is approximate."],
                            n, stated_ids, ["overview.work_mode_mix"],
                            traceable=(len(stated_ids) == sum(i.count for i in stated))))

    out.append(_outlook_insight(stats, all_ids))
    return out


def _outlook_insight(stats: MarketStats, all_ids: List[str]) -> Insight:
    o = stats.outlook
    lead = o.rationale[0] if o.rationale else ""
    return _insight("outlook", "outlook", f"The hiring outlook is {o.label}. {lead}".strip(),
                    stats.confidence.outlook.level, stats.confidence.outlook.reasons,
                    stats.overview.total_relevant, all_ids, ["outlook.label", "outlook.score"],
                    traceable=(len(all_ids) == stats.overview.total_relevant))
