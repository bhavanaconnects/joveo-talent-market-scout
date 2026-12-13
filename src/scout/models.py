"""Pydantic data models shared across the agent.

Design rule: *missing* data is ``None``, never ``0``. A posting with no salary has
``salary_min is None``; a posting that pays 0 is treated as missing too.
"""
from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

WorkMode = Literal["remote", "hybrid", "on-site", "any"]


class HiringRequest(BaseModel):
    """What the user wants analysed. Empty strings mean 'not provided yet'."""

    role: str = ""
    location: str = ""
    experience_level: Optional[str] = None
    work_mode: Optional[WorkMode] = None
    currency: Optional[str] = None  # ISO code such as INR, USD

    @field_validator("role", "location", mode="before")
    @classmethod
    def _strip(cls, v: object) -> object:
        return v.strip() if isinstance(v, str) else v

    @field_validator("currency", mode="before")
    @classmethod
    def _currency_upper(cls, v: object) -> object:
        if isinstance(v, str):
            v = v.strip().upper()
            return v or None
        return v

    def missing_fields(self) -> List[str]:
        """Required fields that are still empty (used by the clarify router)."""
        return [n for n in ("role", "location") if not getattr(self, n)]


class SearchPlan(BaseModel):
    """How the agent intends to search. Shown to the user for approval."""

    title_variants: List[str] = Field(min_length=1)
    location: str
    country: str = Field(description="Adzuna country code, e.g. 'in' or 'us'")
    max_days_old: int = Field(default=30, ge=1, le=365)
    target_postings: int = Field(default=100, ge=10, le=1000)
    max_pages_per_title: int = Field(default=2, ge=1, le=20)
    broader_location: Optional[str] = None  # used by the 2nd broadening retry
    currency: str = ""  # currency the brief will report in (set by the planner)


class JobPosting(BaseModel):
    """One validated job posting from the jobs API."""

    id: str
    title: str
    company: Optional[str] = None
    location: Optional[str] = None
    description: str = ""
    created: Optional[datetime] = None
    url: Optional[str] = None
    contract_type: Optional[str] = None
    salary_min: Optional[float] = None
    salary_max: Optional[float] = None
    salary_is_predicted: bool = False
    source: str = "adzuna"

    @property
    def has_disclosed_salary(self) -> bool:
        """True only for a real (non-predicted) salary figure.

        Adzuna can *estimate* salaries; counting those as 'disclosed' would
        overstate how many employers publish pay.
        """
        has_number = self.salary_min is not None or self.salary_max is not None
        return has_number and not self.salary_is_predicted


class FetchResult(BaseModel):
    """Outcome of one multi-page search, including anything that went wrong."""

    postings: List[JobPosting] = Field(default_factory=list)
    total_available: Optional[int] = None
    pages_fetched: int = 0
    invalid_skipped: int = 0
    warnings: List[str] = Field(default_factory=list)


class ClarityAssessment(BaseModel):
    """LLM verdict on whether a request is specific enough to search."""

    is_clear: bool
    questions: List[str] = Field(default_factory=list)
    reason: str = ""


class SearchPlanDraft(BaseModel):
    """What the planner LLM proposes; the code validates it into a SearchPlan."""

    title_variants: List[str] = Field(default_factory=list)
    location: str = ""
    country: str = ""
    broader_location: Optional[str] = None


class TitleVariants(BaseModel):
    """Extra job-title synonyms proposed when broadening a search."""

    variants: List[str] = Field(default_factory=list)
