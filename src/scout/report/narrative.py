"""The writing step: the LLM drafts prose, Python verifies every word that matters.

What the LLM may produce (schema ``BriefNarrative``): a 2-3 sentence summary, one
"so what" sentence per insight, a choice of job title and lead skills (from options
Python supplies), a recommendation rationale and a one-line outlook reason.

What the LLM may NOT do, enforced by ``validate_narrative``:
  * introduce a number that is not already in the verified facts (anything else is rejected)
  * pick a title or skill that is not in the supplied options
  * name a different hiring-outlook label than the analysis computed
Each field is validated on its own; a rejected field is replaced by a deterministic
template and the swap is reported in the run notes. If the LLM is unavailable the whole
narrative comes from templates, so a brief is ALWAYS produced.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

from langchain_core.messages import HumanMessage, SystemMessage

from scout.analysis.schemas import MarketStats
from scout.report.facts import money, pct
from scout.report.prompts import NARRATIVE_SYSTEM
from scout.report.schemas import BriefNarrative, Insight, NarrativeSource, TitleOption
from scout.structured import invoke_structured

_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
MAX_IMPLICATION_CHARS = 240
MAX_REASON_CHARS = 220
MAX_RATIONALE_CHARS = 400


# ------------------------------------------------------------ number guard
def _norm_number(token: str) -> str:
    value = float(token.replace(",", "").rstrip("."))
    return f"{value:.6f}".rstrip("0").rstrip(".")


def numeric_tokens(text: str) -> Set[str]:
    out = set()
    for tok in _NUM.findall(text):
        try:
            out.add(_norm_number(tok))
        except ValueError:
            continue
    return out


def unverified_numbers(text: str, allowed: Set[str]) -> List[str]:
    """Numbers in ``text`` that are not in the verified facts. Bare 1-5 are allowed (counting words)."""
    bad = []
    for tok in _NUM.findall(text):
        try:
            norm = _norm_number(tok)
        except ValueError:
            continue
        if norm in allowed or norm in {"1", "2", "3", "4", "5"}:
            continue
        bad.append(tok)
    return bad


def sentences(text: str) -> List[str]:
    return [s for s in _SENTENCE_END.split(text.strip()) if s]


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _wrong_label(text: str, label: str) -> bool:
    """'competitive' is an ordinary word, so only the two unambiguous labels are checked."""
    low = text.lower()
    if label != "Hard to fill" and "hard to fill" in low:
        return True
    if label != "Favourable" and ("favourable" in low or "favorable" in low):
        return True
    return False


# ----------------------------------------------------------------- context
@dataclass
class NarrativeContext:
    stats: MarketStats
    insights: List[Insight]
    title_options: List[TitleOption]
    skill_options: List[Tuple[str, float]]  # (name, pct)
    allowed: Set[str] = field(default_factory=set)

    @property
    def label(self) -> str:
        return self.stats.outlook.label


def build_context(stats: MarketStats, insights: List[Insight], title_options: List[TitleOption]) -> NarrativeContext:
    skills = [(s.name, s.pct) for s in stats.skills.technical[:8]]
    corpus = [stats.role, stats.location, stats.currency, str(stats.window_days),
              str(stats.overview.total_relevant)]
    corpus += [i.finding for i in insights]
    corpus += list(stats.outlook.rationale)
    corpus += [f"{t.title} {t.postings}" for t in title_options]
    corpus += [f"{n} {pct(p)}" for n, p in skills]
    corpus += [stats.confidence.overall.level]
    ctx = NarrativeContext(stats=stats, insights=insights, title_options=title_options, skill_options=skills)
    ctx.allowed = numeric_tokens("\n".join(corpus))
    return ctx


# --------------------------------------------------------------- fallbacks
def fallback_summary(stats: MarketStats) -> str:
    n = stats.overview.total_relevant
    where = f"{stats.role} in {stats.location}"
    if n == 0:
        return (f"No relevant postings were found for {where} in the last {stats.window_days} days. "
                "No salary, skill or employer statistics could be computed. "
                "The hiring outlook cannot be judged from this evidence.")
    first = f"{n} relevant postings for {where} were analysed from the last {stats.window_days} days."
    sal = stats.salary
    if sal is not None and sal.disclosed_count and sal.median is not None:
        second = (f"{pct(sal.disclosure_pct or 0)} of postings disclose pay, with a median annual salary of "
                  f"{money(sal.median, sal.currency)}.")
    else:
        second = "No posting discloses a salary, so no pay figure can be given."
    o = stats.outlook
    third = (f"The hiring outlook is {o.label} with {stats.confidence.outlook.level} confidence"
             + (" (a neutral default: evidence is thin)." if o.insufficient_evidence else "."))
    return " ".join([first, second, third])


def fallback_outlook_reason(stats: MarketStats) -> str:
    o = stats.outlook
    if o.insufficient_evidence:
        return "Not enough evidence to judge hiring difficulty; Competitive is a neutral default, not a finding."
    return (f"Score {o.score} of {o.max_score} across {len(o.signals)} demand signals; "
            "candidate supply is not observed, so this is a proxy.")


def fallback_title(ctx: NarrativeContext) -> str:
    options = [t for t in ctx.title_options if t.title != "Other"]
    return options[0].title if options else ctx.stats.role


def fallback_skills(ctx: NarrativeContext) -> List[str]:
    return [n for n, _ in ctx.skill_options[:5]]


FALLBACK_RATIONALE = ("The title is the one used by the most analysed postings; the lead skills are the most "
                      "frequently requested ones; the salary band is the middle 50% of disclosed pay.")


# -------------------------------------------------------------- validation
@dataclass
class Narrative:
    summary: str
    implications: Dict[str, str]
    suggested_title: str
    lead_skills: List[str]
    rationale: str
    outlook_reason: str
    source: NarrativeSource
    notes: List[str]


def validate_narrative(raw: BriefNarrative, ctx: NarrativeContext) -> Narrative:
    notes: List[str] = []
    llm_fields = 0
    total_fields = 5  # summary, implications, title+skills, rationale, outlook reason

    # summary
    summary = _clean(raw.summary)
    problem = None
    if not summary:
        problem = "was empty"
    elif not 2 <= len(sentences(summary)) <= 3:
        problem = "was not 2-3 sentences"
    elif unverified_numbers(summary, ctx.allowed):
        problem = "contained numbers that are not in the analysis"
    elif _wrong_label(summary, ctx.label):
        problem = "named a different hiring outlook than the analysis"
    if problem:
        notes.append(f"Brief writing: the model's summary {problem}; a template summary was used.")
        summary = fallback_summary(ctx.stats)
    else:
        llm_fields += 1

    # implications (per insight)
    valid_ids = {i.id for i in ctx.insights}
    implications: Dict[str, str] = {}
    rejected = 0
    for item in raw.insights:
        text = _clean(item.implication)
        if item.id not in valid_ids or not text:
            continue
        if (len(text) > MAX_IMPLICATION_CHARS or unverified_numbers(text, ctx.allowed)
                or _wrong_label(text, ctx.label)):
            rejected += 1
            continue
        implications.setdefault(item.id, text)
    if rejected:
        notes.append(f"Brief writing: {rejected} insight implication(s) were dropped (new numbers, wrong outlook "
                     "or too long); the findings themselves are unaffected.")
    if implications:
        llm_fields += 1

    # title + skills
    title_map = {t.title.lower(): t.title for t in ctx.title_options if t.title != "Other"}
    title = title_map.get(_clean(raw.suggested_title).lower())
    skill_map = {n.lower(): n for n, _ in ctx.skill_options}
    chosen: List[str] = []
    for s in raw.lead_skills:
        canon = skill_map.get(_clean(s).lower())
        if canon and canon not in chosen:
            chosen.append(canon)
    chosen = chosen[:5]
    needed = min(3, len(ctx.skill_options))
    if title is None:
        if ctx.title_options:
            notes.append("Brief writing: the suggested job title was not one of the observed titles; "
                         "the most frequent observed title was used.")
        title = fallback_title(ctx)
    else:
        llm_fields += 0.5
    if not ctx.skill_options:
        chosen = []
        llm_fields += 0.5  # nothing to choose from: not a model failure
    elif len(chosen) < needed:
        notes.append("Brief writing: the lead skills were not valid tracked skills; the most requested were used.")
        chosen = fallback_skills(ctx)
    else:
        llm_fields += 0.5

    # rationale
    rationale = _clean(raw.recommendation_rationale)
    if (not rationale or len(rationale) > MAX_RATIONALE_CHARS or unverified_numbers(rationale, ctx.allowed)
            or _wrong_label(rationale, ctx.label)):
        if rationale:
            notes.append("Brief writing: the recommendation rationale failed validation; a template was used.")
        rationale = FALLBACK_RATIONALE
    else:
        llm_fields += 1

    # outlook reason: ONE line
    reason_sentences = sentences(_clean(raw.outlook_reason))
    reason = reason_sentences[0] if reason_sentences else ""
    if (not reason or len(reason) > MAX_REASON_CHARS or unverified_numbers(reason, ctx.allowed)
            or _wrong_label(reason, ctx.label)):
        if reason:
            notes.append("Brief writing: the outlook reason failed validation; a template was used.")
        reason = fallback_outlook_reason(ctx.stats)
    else:
        llm_fields += 1

    source: NarrativeSource = "llm" if llm_fields >= total_fields else "mixed" if llm_fields > 0 else "fallback"
    return Narrative(summary, implications, title, chosen, rationale, reason, source, notes)


def fallback_narrative(ctx: NarrativeContext, notes: Optional[List[str]] = None) -> Narrative:
    return Narrative(fallback_summary(ctx.stats), {}, fallback_title(ctx), fallback_skills(ctx),
                     FALLBACK_RATIONALE, fallback_outlook_reason(ctx.stats), "fallback", list(notes or []))


# --------------------------------------------------------------- LLM call
def llm_payload(ctx: NarrativeContext) -> Dict[str, Any]:
    s = ctx.stats
    return {
        "role": s.role, "location": s.location, "currency": s.currency, "window_days": s.window_days,
        "hiring_outlook_label": s.outlook.label,
        "outlook_evidence": list(s.outlook.rationale)[:6],
        "overall_confidence": s.confidence.overall.level,
        "insights": [{"id": i.id, "finding": i.finding, "confidence": i.confidence} for i in ctx.insights],
        "title_options": [{"title": t.title, "postings": t.postings} for t in ctx.title_options if t.title != "Other"],
        "skill_options": [{"name": n, "share_pct": p} for n, p in ctx.skill_options],
    }


def write_narrative(ctx: NarrativeContext, deps: Any) -> Narrative:
    """Ask the LLM for the prose, validate it, fall back to templates where needed."""
    if ctx.stats.overview.total_relevant == 0:
        return fallback_narrative(ctx)  # nothing to describe: skip the LLM entirely
    res = invoke_structured(
        deps.llm, BriefNarrative,
        [SystemMessage(NARRATIVE_SYSTEM), HumanMessage(json.dumps(llm_payload(ctx)))],
        fallback_llm=deps.fallback_llm, retries=deps.settings.llm_retries,
        retry_delay=deps.settings.llm_retry_delay_seconds, sleep=deps.sleep, health=deps.health,
        label="BriefNarrative")
    if res.value is None:
        return fallback_narrative(ctx, res.notes + ["Brief writing: the language model was unavailable; "
                                                    "the brief text was generated from templates."])
    checked = validate_narrative(res.value, ctx)
    checked.notes = res.notes + checked.notes
    return checked
