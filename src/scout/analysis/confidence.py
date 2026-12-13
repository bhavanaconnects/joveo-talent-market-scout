"""Confidence levels with the reasons behind them (pure Python).

Confidence is about HOW MUCH DATA supports a section, not about whether the
conclusion is "good". Thresholds are documented rules of thumb, not statistics.
"""
from __future__ import annotations

from typing import Dict, Optional

from scout.analysis.schemas import Confidence, ConfidenceLevel, MarketConfidence

_ORDER = {"Low": 0, "Medium": 1, "High": 2}
SAMPLE_HIGH, SAMPLE_MEDIUM = 100, 30
SALARY_HIGH, SALARY_MEDIUM = 30, 10
SKILLS_HIGH, SKILLS_MEDIUM = 50, 20
SHORT_DESCRIPTION_CHARS = 800


def _level(n: int, high: int, medium: int) -> ConfidenceLevel:
    return "High" if n >= high else "Medium" if n >= medium else "Low"


def _lowest(a: ConfidenceLevel, b: ConfidenceLevel) -> ConfidenceLevel:
    return a if _ORDER[a] <= _ORDER[b] else b


def sample_confidence(n: int, min_target: int, search_sufficient: bool, retries_used: int) -> Confidence:
    if n == 0:
        return Confidence(level="Low", reasons=["No relevant postings were found."])
    reasons = [f"{n} relevant postings (High needs {SAMPLE_HIGH}+, Medium {SAMPLE_MEDIUM}+)."]
    if n < 10:
        reasons.append("Very small sample: individual postings can swing every figure.")
    if not search_sufficient:
        reasons.append(f"The search stayed below its target of {min_target} postings after {retries_used} "
                       "broadening attempt(s).")
    return Confidence(level=_level(n, SAMPLE_HIGH, SAMPLE_MEDIUM), reasons=reasons)


def salary_confidence(disclosed: int, disclosure_pct: Optional[float]) -> Confidence:
    if disclosed == 0:
        return Confidence(level="Low", reasons=["No posting disclosed a salary."])
    reasons = [f"{disclosed} disclosed salaries (High needs {SALARY_HIGH}+, Medium {SALARY_MEDIUM}+)."]
    level = _level(disclosed, SALARY_HIGH, SALARY_MEDIUM)
    if disclosure_pct is not None and disclosure_pct < 30:
        reasons.append(f"Only {disclosure_pct}% of postings disclose pay; employers that publish salaries may "
                       "not represent the whole market.")
    return Confidence(level=level, reasons=reasons)


def skills_confidence(analyzed: int, median_chars: Optional[int]) -> Confidence:
    if analyzed == 0:
        return Confidence(level="Low", reasons=["No posting had a description to read."])
    reasons = [f"{analyzed} postings with descriptions (High needs {SKILLS_HIGH}+, Medium {SKILLS_MEDIUM}+)."]
    level = _level(analyzed, SKILLS_HIGH, SKILLS_MEDIUM)
    if median_chars is not None and median_chars < SHORT_DESCRIPTION_CHARS:
        reasons.append(f"Descriptions are short (median {median_chars} characters), likely a snippet of the full "
                       "advert, so skill percentages are probably understated.")
        level = _lowest(level, "Medium")
    return Confidence(level=level, reasons=reasons)


def employers_confidence(named: int, total: int) -> Confidence:
    if named == 0:
        return Confidence(level="Low", reasons=["No posting named its employer."])
    reasons = [f"{named} of {total} postings name an employer."]
    level = _level(named, SAMPLE_HIGH, SAMPLE_MEDIUM)
    if total and named / total < 0.7:
        reasons.append("Many postings hide the employer, so the ranking may miss large hirers.")
        level = _lowest(level, "Medium")
    return Confidence(level=level, reasons=reasons)


def outlook_confidence(n: int, signals_available: int) -> Confidence:
    """Never 'High': the outlook is a proxy built from demand data; candidate supply is not observed."""
    if n >= 50 and signals_available >= 4:
        level: ConfidenceLevel = "Medium"
    else:
        level = "Low" if (n < 20 or signals_available < 3) else "Medium"
    return Confidence(level=level, reasons=[
        f"{n} postings and {signals_available} usable signals.",
        "Capped below High because the outlook infers hiring difficulty from demand-side data only.",
    ])


def overall_confidence(sample: Confidence, parts: Dict[str, Confidence]) -> Confidence:
    weak = [name for name, c in parts.items() if c.level == "Low"]
    reasons = list(sample.reasons)
    if weak and sample.level != "Low":
        reasons.append("Weaker sections: " + ", ".join(weak) + ".")
    return Confidence(level=sample.level, reasons=reasons)


def build_confidence(*, n: int, min_target: int, search_sufficient: bool, retries_used: int,
                     disclosed: int, disclosure_pct: Optional[float], skills_analyzed: int,
                     median_chars: Optional[int], named_employers: int, signals_available: int) -> MarketConfidence:
    sample = sample_confidence(n, min_target, search_sufficient, retries_used)
    salary = salary_confidence(disclosed, disclosure_pct)
    skills = skills_confidence(skills_analyzed, median_chars)
    employers = employers_confidence(named_employers, n)
    outlook = outlook_confidence(n, signals_available)
    overall = overall_confidence(sample, {"salary": salary, "skills": skills, "employers": employers})
    return MarketConfidence(overall=overall, salary=salary, skills=skills, employers=employers, outlook=outlook)
