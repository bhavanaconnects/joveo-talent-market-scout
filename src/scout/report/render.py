"""Render a MarketBrief as readable Markdown (pure formatting: no numbers are computed here)."""
from __future__ import annotations

from typing import List

from scout.report.facts import money
from scout.report.schemas import MarketBrief

SAMPLE_IDS_SHOWN = 5
SOURCES_SHOWN = 10


def _bullets(items: List[str], indent: str = "") -> List[str]:
    return [f"{indent}- {x}" for x in items]


def render_markdown(b: MarketBrief) -> str:
    L: List[str] = []
    L.append(f"# Talent market brief: {b.role} in {b.location}")
    L.append("")
    L.append(f"_Generated {b.generated_at:%Y-%m-%d %H:%M} UTC | {b.run_notes.postings_analysed} postings analysed "
             f"(last {b.window_days} days) | overall confidence: **{b.overall_confidence}**_")
    L += ["", "## Summary", "", b.summary, ""]

    o = b.hiring_outlook
    L += [f"## Hiring outlook: {o.label}", "",
          f"{o.reason}", "",
          f"_Confidence in this outlook: **{o.confidence}**. Score {o.score} of {o.max_score}"
          + (" (insufficient evidence: neutral default)" if o.insufficient_evidence else "") + "._", ""]

    L += ["## Key insights", ""]
    for n, i in enumerate(b.insights, 1):
        L.append(f"{n}. **[{i.confidence}]** {i.finding}")
        if i.implication:
            L.append(f"   - *Why it matters:* {i.implication}")
        ids = ", ".join(i.posting_ids[:SAMPLE_IDS_SHOWN]) or "none"
        more = f" (+{len(i.posting_ids) - SAMPLE_IDS_SHOWN} more)" if len(i.posting_ids) > SAMPLE_IDS_SHOWN else ""
        L.append(f"   - *Evidence:* {i.postings_behind} postings; sample ids: {ids}{more}")
        if i.confidence_reasons:
            L.append(f"   - *Confidence basis:* {' '.join(i.confidence_reasons[:2])}")
        if not i.traceable:
            L.append("   - *Warning:* the posting ids did not reproduce the reported count.")
    L.append("")

    r = b.recommendations
    L += ["## Recommendations", "", f"- **Suggested job title:** {r.suggested_title}"]
    if r.title_options:
        L.append("  - Titles seen: " + ", ".join(f"{t.title} ({t.postings})" for t in r.title_options))
    band = r.salary_band
    if band is None:
        L.append("- **Salary band:** not available (no posting disclosed a salary).")
    elif band.low is not None and band.high is not None:
        L.append(f"- **Salary band (annual):** {money(band.low, band.currency)} to {money(band.high, band.currency)}; "
                 f"median {money(band.median or 0, band.currency)} ({band.confidence} confidence). {band.note}")
    else:
        L.append(f"- **Salary (annual):** median {money(band.median or 0, band.currency)} ({band.confidence} confidence). {band.note}")
    L.append("- **Lead the job description with:** " + (", ".join(r.lead_skills) or "no tracked skills found"))
    if r.rationale:
        L.append(f"- **Why:** {r.rationale}")
    L += _bullets(r.notes)
    L.append("")

    rn = b.run_notes
    L += ["## Run notes", ""]
    if rn.questions_and_answers:
        L.append("**Questions asked and answers given**")
        for qa in rn.questions_and_answers:
            L.append(f"- Q: {qa.question}")
            L.append(f"  - A: {qa.answer or '(no answer)'}")
    else:
        L.append("**Questions asked:** none (the request was clear).")
    L += ["", f"**Postings:** {rn.postings_fetched} fetched, {rn.duplicates_removed} duplicates removed, "
              f"{rn.postings_analysed} relevant postings analysed."]
    if rn.search_attempts:
        L += ["", "**Searches**"]
        for a in rn.search_attempts:
            L.append(f"- Round {a.get('attempt', 0)}: {a.get('relevant', 0)} relevant of {a.get('pool_size', 0)} "
                     f"candidates; location {a.get('location')}, last {a.get('max_days_old')} days; "
                     f"titles: {', '.join(a.get('titles', []))}")
    if rn.assumptions:
        L += ["", "**Assumptions**"] + _bullets(rn.assumptions)
    if rn.notes:
        L += ["", "**Other notes**"] + _bullets(rn.notes)
    L.append("")

    if b.limitations:
        L += ["## Limitations", ""] + _bullets(b.limitations) + [""]

    L += ["## Sources", "",
          f"All {len(b.sources)} analysed postings are listed in the JSON report. First {min(SOURCES_SHOWN, len(b.sources))}:", ""]
    for s in b.sources[:SOURCES_SHOWN]:
        L.append(f"- `{s.id}` {s.title} | {s.company or 'employer not named'} | {s.location or 'location not stated'}"
                 + (f" | {s.url}" if s.url else ""))
    L.append("")
    return "\n".join(L)
