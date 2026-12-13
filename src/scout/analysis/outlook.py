"""Hiring outlook: exactly one of Favourable / Competitive / Hard to fill.

HONEST FRAMING: job postings show DEMAND. Candidate SUPPLY is not observable from
this data, so the outlook is a transparent heuristic, not a measurement. To avoid
the lazy "many postings = hard to hire" shortcut it combines independent signals
(each with its own threshold and evidence sentence) and enforces one hard rule:

    "Hard to fill" requires at least TWO signals other than raw posting volume.

Signals (higher points = harder to hire), 9 points maximum:
  1. demand_volume        0-2  how many relevant postings exist
  2. demand_momentum      0-2  are postings skewed to the last 7 days vs an even spread?
  3. experience_scarcity  0-2  share of senior / lead / management titles
  4. skill_load           0-2  median number of distinct skills a posting asks for
                               (SKIPPED when descriptions are short excerpts: a low count would
                               then measure truncation, not what employers require)
  5. reposting            0-1  share of fetched postings that were duplicates (re-listed ads)

Label = score / max_available_score:  <=0.25 Favourable, <=0.55 Competitive, else Hard to fill.
With fewer than 2 usable signals there is not enough evidence: the label defaults to
"Competitive" and ``insufficient_evidence`` is set so no one mistakes it for a finding.
"""
from __future__ import annotations

from typing import List, Optional

from scout.analysis.confidence import SHORT_DESCRIPTION_CHARS, outlook_confidence
from scout.analysis.market import MANAGEMENT, SENIOR
from scout.analysis.schemas import HiringOutlook, MarketOverview, OutlookSignal, SkillsAnalysis

VOLUME_STRONG, VOLUME_MODERATE = 150, 50
MOMENTUM_STRONG, MOMENTUM_MODERATE = 1.5, 1.15
SENIOR_STRONG, SENIOR_MODERATE = 50.0, 30.0
SKILLS_STRONG, SKILLS_MODERATE = 8, 5
REPOST_THRESHOLD = 25.0
MIN_POSTINGS_FOR_SHARES = 10
FAVOURABLE_MAX, COMPETITIVE_MAX = 0.25, 0.55


def descriptions_are_excerpts(skills: SkillsAnalysis) -> bool:
    """True when posting text is so short (e.g. Adzuna's ~500-character snippet) that skill counts are unreliable."""
    return skills.median_description_chars is not None and skills.median_description_chars < SHORT_DESCRIPTION_CHARS


def _pts(value: float, strong: float, moderate: float) -> int:
    return 2 if value >= strong else 1 if value >= moderate else 0


def build_signals(overview: MarketOverview, skills: SkillsAnalysis, window_days: int,
                  duplicate_share_pct: Optional[float], raw_fetched: int) -> List[OutlookSignal]:
    n = overview.total_relevant
    signals: List[OutlookSignal] = []
    if n == 0:
        return signals

    signals.append(OutlookSignal(
        name="demand_volume", points=_pts(n, VOLUME_STRONG, VOLUME_MODERATE), max_points=2, value=str(n),
        evidence=f"{n} relevant postings (2 pts at {VOLUME_STRONG}+, 1 pt at {VOLUME_MODERATE}+)."))

    rec = overview.recent
    if rec.dated_postings >= MIN_POSTINGS_FOR_SHARES and window_days > 0 and rec.share_last_7_days_pct is not None:
        expected = min(1.0, 7 / window_days) * 100  # share expected if postings were spread evenly
        ratio = rec.share_last_7_days_pct / expected
        signals.append(OutlookSignal(
            name="demand_momentum", points=_pts(ratio, MOMENTUM_STRONG, MOMENTUM_MODERATE), max_points=2,
            value=f"{ratio:.2f}x",
            evidence=f"{rec.share_last_7_days_pct}% of dated postings are from the last 7 days versus about "
                     f"{expected:.0f}% if spread evenly over {window_days} days ({ratio:.2f}x)."))

    if n >= MIN_POSTINGS_FOR_SHARES:
        counts = {i.name: i.count for i in overview.seniority_mix}
        share = (counts.get(SENIOR, 0) + counts.get(MANAGEMENT, 0)) / n * 100
        signals.append(OutlookSignal(
            name="experience_scarcity", points=_pts(share, SENIOR_STRONG, SENIOR_MODERATE), max_points=2,
            value=f"{share:.1f}%",
            evidence=f"{share:.1f}% of postings have senior, lead or management titles "
                     f"(2 pts at {SENIOR_STRONG:.0f}%+, 1 pt at {SENIOR_MODERATE:.0f}%+)."))

    if (skills.postings_analyzed >= MIN_POSTINGS_FOR_SHARES and skills.median_skills_per_posting is not None
            and not descriptions_are_excerpts(skills)):
        m = skills.median_skills_per_posting
        signals.append(OutlookSignal(
            name="skill_load", points=_pts(m, SKILLS_STRONG, SKILLS_MODERATE), max_points=2, value=f"{m:g}",
            evidence=f"A typical posting names {m:g} distinct skills from the tracked list "
                     f"(2 pts at {SKILLS_STRONG}+, 1 pt at {SKILLS_MODERATE}+)."))

    if duplicate_share_pct is not None and raw_fetched >= 20:
        signals.append(OutlookSignal(
            name="reposting", points=1 if duplicate_share_pct >= REPOST_THRESHOLD else 0, max_points=1,
            value=f"{duplicate_share_pct:.1f}%",
            evidence=f"{duplicate_share_pct:.1f}% of fetched postings were duplicates of another listing "
                     f"(1 pt at {REPOST_THRESHOLD:.0f}%+); repeated listings can mean a role is hard to fill, "
                     "but also that one advert is syndicated across boards."))
    return signals


def assess_outlook(*, overview: MarketOverview, skills: SkillsAnalysis, window_days: int,
                   duplicate_share_pct: Optional[float] = None, raw_fetched: int = 0) -> HiringOutlook:
    n = overview.total_relevant
    signals = build_signals(overview, skills, window_days, duplicate_share_pct, raw_fetched)
    score = sum(s.points for s in signals)
    max_score = sum(s.max_points for s in signals)
    caveats = [
        "Job postings measure employer demand; the supply of candidates is not observed, so this outlook is a "
        "heuristic proxy rather than a measurement.",
        "Signal thresholds are documented rules of thumb, not statistically calibrated values.",
    ]
    conf = outlook_confidence(n, len(signals))
    if skills.postings_analyzed >= MIN_POSTINGS_FOR_SHARES and descriptions_are_excerpts(skills):
        caveats.append(f"The skill-load signal was skipped: descriptions are short excerpts "
                       f"(median {skills.median_description_chars} characters), so a low skill count would reflect "
                       "truncation rather than what employers require.")

    if len(signals) < 2:
        return HiringOutlook(
            label="Competitive", score=score, max_score=max_score, insufficient_evidence=True, signals=signals,
            rationale=["Not enough evidence to assess hiring difficulty; 'Competitive' is a neutral default, "
                       "not a finding."] + [s.evidence for s in signals],
            caveats=caveats, confidence=conf)

    ratio = score / max_score if max_score else 0.0
    label = "Favourable" if ratio <= FAVOURABLE_MAX else "Competitive" if ratio <= COMPETITIVE_MAX else "Hard to fill"
    rationale = [f"Score {score} of {max_score} possible points ({ratio:.0%}) across {len(signals)} signals."]
    non_volume = [s for s in signals if s.name != "demand_volume" and s.points >= 1]
    if label == "Hard to fill" and len(non_volume) < 2:
        label = "Competitive"  # never conclude "hard" from volume (plus at most one other signal)
        rationale.append("Capped at 'Competitive': fewer than two signals other than posting volume point to scarcity.")
    rationale += [s.evidence for s in signals]
    return HiringOutlook(label=label, score=score, max_score=max_score, signals=signals,
                         rationale=rationale, caveats=caveats, confidence=conf)
