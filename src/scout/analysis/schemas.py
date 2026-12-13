"""Pydantic result models for the market analysis.

Rules baked into the types:
  * Anything that may be unknown is ``Optional[...] = None`` -- never 0. A median
    salary of ``None`` means "no data", which is different from a salary of 0.
  * Every model is JSON-serialisable (``model_dump(mode="json")``) so the result
    can live in the LangGraph state and be checkpointed to SQLite.
"""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

ConfidenceLevel = Literal["High", "Medium", "Low"]
OutlookLabel = Literal["Favourable", "Competitive", "Hard to fill"]


class Confidence(BaseModel):
    level: ConfidenceLevel
    reasons: List[str] = Field(default_factory=list)


class CountItem(BaseModel):
    """A labelled count. ``pct`` is the share of the parent model's stated denominator."""

    name: str
    count: int
    pct: float


# ------------------------------------------------------------------- demand
class RecentActivity(BaseModel):
    dated_postings: int = 0
    undated_postings: int = 0
    last_7_days: int = 0
    last_14_days: int = 0
    last_30_days: int = 0
    share_last_7_days_pct: Optional[float] = None  # of dated postings
    median_age_days: Optional[float] = None
    newest_posted: Optional[datetime] = None
    oldest_posted: Optional[datetime] = None


class MarketOverview(BaseModel):
    total_relevant: int
    title_distribution: List[CountItem] = Field(default_factory=list)  # by matched title variant
    seniority_mix: List[CountItem] = Field(default_factory=list)  # from words in the title
    work_mode_mix: List[CountItem] = Field(default_factory=list)  # from keywords in the text
    locations: List[CountItem] = Field(default_factory=list)
    unknown_location_postings: int = 0
    recent: RecentActivity = Field(default_factory=RecentActivity)


# ------------------------------------------------------------------- salary
class SalaryStats(BaseModel):
    currency: str
    total_postings: int
    disclosed_count: int  # real (non-predicted) salaries
    predicted_excluded: int  # postings that only had an API-estimated salary
    no_salary_count: int
    disclosure_pct: Optional[float] = None
    median: Optional[float] = None  # annual
    p25: Optional[float] = None
    p75: Optional[float] = None  # middle 50% of salaries = p25..p75
    iqr: Optional[float] = None
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    period_inferred_count: int = 0  # figures converted from hourly/monthly
    single_sided_count: int = 0  # postings stating only a minimum or only a maximum
    outliers_flagged: int = 0  # outside 1.5 x IQR; flagged, NOT removed
    period_counts: Dict[str, int] = Field(default_factory=dict)
    notes: List[str] = Field(default_factory=list)


# ------------------------------------------------------------------- skills
class SkillStat(BaseModel):
    name: str
    category: Literal["technical", "professional"]
    count: int
    pct: float  # of postings_analyzed


class SkillsAnalysis(BaseModel):
    postings_analyzed: int = 0  # postings with a description to read
    postings_without_description: int = 0
    postings_with_any_skill: int = 0
    median_skills_per_posting: Optional[float] = None
    median_description_chars: Optional[int] = None
    technical: List[SkillStat] = Field(default_factory=list)
    professional: List[SkillStat] = Field(default_factory=list)


# ---------------------------------------------------------------- employers
class EmployerAnalysis(BaseModel):
    total_postings: int = 0
    named_postings: int = 0
    unnamed_postings: int = 0
    unique_employers: int = 0
    top: List[CountItem] = Field(default_factory=list)  # pct = share of ALL relevant postings
    top5_share_pct: Optional[float] = None


# ------------------------------------------------------------------ outlook
class OutlookSignal(BaseModel):
    name: str
    points: int
    max_points: int
    value: str  # the measured value, as text
    evidence: str  # the sentence shown to the user


class HiringOutlook(BaseModel):
    label: OutlookLabel
    score: int
    max_score: int
    insufficient_evidence: bool = False
    signals: List[OutlookSignal] = Field(default_factory=list)
    rationale: List[str] = Field(default_factory=list)
    caveats: List[str] = Field(default_factory=list)
    confidence: Confidence


class MarketConfidence(BaseModel):
    overall: Confidence
    salary: Confidence
    skills: Confidence
    employers: Confidence
    outlook: Confidence


# --------------------------------------------------------------------- root
class MarketStats(BaseModel):
    """Everything the report is built from. Produced only by Python code."""

    generated_at: datetime
    role: str
    location: str
    country: str
    currency: str
    window_days: int
    title_variants: List[str]
    overview: MarketOverview
    salary: Optional[SalaryStats] = None  # None when no currency could be determined
    skills: SkillsAnalysis
    employers: EmployerAnalysis
    outlook: HiringOutlook
    confidence: MarketConfidence
    limitations: List[str] = Field(default_factory=list)
    assumptions: List[str] = Field(default_factory=list)
