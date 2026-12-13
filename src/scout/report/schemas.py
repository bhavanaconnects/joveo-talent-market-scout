"""Pydantic models for the final market brief (the JSON report).

Design rules:
  * Every number in the brief comes from the Phase 4 ``MarketStats`` (computed by Python).
  * Every insight lists the posting ids behind it, so a reader can trace a figure to real adverts.
  * Exactly one hiring-outlook label; it is copied from the deterministic analysis, never chosen by the LLM.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from scout.analysis.schemas import ConfidenceLevel, OutlookLabel

InsightTopic = Literal[
    "demand", "recency", "compensation", "salary_transparency", "skills",
    "employers", "seniority", "work_mode", "outlook",
]
NarrativeSource = Literal["llm", "mixed", "fallback"]


class Insight(BaseModel):
    id: str
    topic: InsightTopic
    finding: str  # written by Python from the statistics, so every number is checkable
    implication: Optional[str] = None  # "so what" sentence; written by the LLM, no new numbers allowed
    confidence: ConfidenceLevel
    confidence_reasons: List[str] = Field(default_factory=list)
    postings_behind: int = Field(ge=0)  # number of postings the finding is based on
    posting_ids: List[str] = Field(default_factory=list)  # evidence (capped; see ids_truncated)
    ids_truncated: bool = False
    evidence_by_item: Dict[str, List[str]] = Field(default_factory=dict)  # e.g. skill -> posting ids
    metrics: List[str] = Field(default_factory=list)  # MarketStats fields used, e.g. "salary.median"
    traceable: bool = True  # True when the recomputed ids reproduce the reported counts exactly


class SalaryBand(BaseModel):
    currency: str
    low: Optional[float] = None  # 25th percentile of disclosed annual salaries
    high: Optional[float] = None  # 75th percentile
    median: Optional[float] = None
    based_on_postings: int = Field(ge=0)
    confidence: ConfidenceLevel
    note: str


class TitleOption(BaseModel):
    title: str
    postings: int


class Recommendations(BaseModel):
    suggested_title: str
    title_options: List[TitleOption] = Field(default_factory=list)
    salary_band: Optional[SalaryBand] = None
    lead_skills: List[str] = Field(default_factory=list)
    rationale: str = ""
    notes: List[str] = Field(default_factory=list)


class OutlookSummary(BaseModel):
    label: OutlookLabel
    reason: str  # one line
    score: int
    max_score: int
    insufficient_evidence: bool = False
    confidence: ConfidenceLevel

    @field_validator("reason")
    @classmethod
    def _one_line(cls, v: str) -> str:
        if "\n" in v.strip():
            raise ValueError("the outlook reason must be a single line")
        return v.strip()


class QuestionAnswer(BaseModel):
    question: str
    answer: str


class RunNotes(BaseModel):
    questions_and_answers: List[QuestionAnswer] = Field(default_factory=list)
    clarification_rounds: int = 0
    search_attempts: List[Dict[str, Any]] = Field(default_factory=list)
    postings_fetched: int = 0
    duplicates_removed: int = 0
    postings_analysed: int = 0
    assumptions: List[str] = Field(default_factory=list)
    notes: List[str] = Field(default_factory=list)


class SourcePosting(BaseModel):
    id: str
    title: str
    company: Optional[str] = None
    location: Optional[str] = None
    posted: Optional[datetime] = None
    url: Optional[str] = None
    salary_disclosed: bool = False


class MarketBrief(BaseModel):
    schema_version: str = "1.0"
    generated_at: datetime
    role: str
    location: str
    country: str = ""
    currency: str = ""
    window_days: int = 0
    request: Dict[str, Any] = Field(default_factory=dict)
    data_available: bool = True  # False when no statistics could be produced

    summary: str
    insights: List[Insight] = Field(default_factory=list)
    recommendations: Recommendations
    hiring_outlook: OutlookSummary
    overall_confidence: ConfidenceLevel
    overall_confidence_reasons: List[str] = Field(default_factory=list)
    limitations: List[str] = Field(default_factory=list)
    run_notes: RunNotes
    sources: List[SourcePosting] = Field(default_factory=list)
    narrative_source: NarrativeSource = "fallback"

    @model_validator(mode="after")
    def _unique_insight_ids(self) -> "MarketBrief":
        ids = [i.id for i in self.insights]
        if len(ids) != len(set(ids)):
            raise ValueError("insight ids must be unique")
        return self


class InsightNarrative(BaseModel):
    """What the LLM may write for one insight: a 'so what' sentence, nothing else."""

    id: str = ""
    implication: str = ""


class BriefNarrative(BaseModel):
    """The ONLY thing the LLM produces for the brief (all of it validated before use)."""

    summary: str = ""
    insights: List[InsightNarrative] = Field(default_factory=list)
    suggested_title: str = ""
    lead_skills: List[str] = Field(default_factory=list)
    recommendation_rationale: str = ""
    outlook_reason: str = ""
