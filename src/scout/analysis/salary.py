"""Salary normalisation (pure Python, deterministic).

Problem: postings mix hourly, monthly and annual figures, and the API gives no
period field. We infer the period from the magnitude of the number, convert
everything to an ANNUAL figure, and flag every inferred conversion so it can be
reported in the brief's run notes.

IMPORTANT: the thresholds below are heuristics (assumptions), not market
statistics. They only decide *which period a number is written in*. They are
documented as a known limitation in the write-up.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from scout.models import JobPosting

# Adzuna returns prices in the country's local currency.
COUNTRY_CURRENCY = {
    "in": "INR", "us": "USD", "gb": "GBP", "au": "AUD", "ca": "CAD",
    "nz": "NZD", "sg": "SGD", "za": "ZAR", "br": "BRL", "mx": "MXN",
    "pl": "PLN", "ch": "CHF",
    "at": "EUR", "be": "EUR", "de": "EUR", "es": "EUR", "fr": "EUR",
    "it": "EUR", "nl": "EUR",
}

# (hourly_below, monthly_below): value < hourly_below -> hourly,
# value < monthly_below -> monthly, otherwise annual.
PERIOD_THRESHOLDS = {
    "INR": (2_000.0, 40_000.0),
    "default": (300.0, 1_500.0),
}

HOURS_PER_YEAR = 2080  # 40 h x 52 weeks
MONTHS_PER_YEAR = 12
_FACTOR = {"hourly": HOURS_PER_YEAR, "monthly": MONTHS_PER_YEAR, "annual": 1}


@dataclass(frozen=True)
class NormalizedSalary:
    annual_min: Optional[float]
    annual_max: Optional[float]
    annual_mid: float
    source_period: str  # "hourly" | "monthly" | "annual"
    period_inferred: bool  # True when we converted from hourly/monthly


def infer_period(value: float, currency: str) -> str:
    hourly_below, monthly_below = PERIOD_THRESHOLDS.get(
        currency.upper(), PERIOD_THRESHOLDS["default"]
    )
    if value < hourly_below:
        return "hourly"
    if value < monthly_below:
        return "monthly"
    return "annual"


def normalize_posting_salary(
    posting: JobPosting, currency: str
) -> Optional[NormalizedSalary]:
    """Return an annualised salary, or None if the posting has no real salary.

    ``None`` means *missing* (no figure, or an API-predicted one), which is
    different from a salary of zero.
    """
    if not posting.has_disclosed_salary:
        return None

    low, high = posting.salary_min, posting.salary_max
    reference = low if low is not None else high
    assert reference is not None  # guaranteed by has_disclosed_salary
    period = infer_period(reference, currency)
    factor = _FACTOR[period]

    a_min = low * factor if low is not None else None
    a_max = high * factor if high is not None else None
    if a_min is not None and a_max is not None and a_min > a_max:
        a_min, a_max = a_max, a_min

    if a_min is not None and a_max is not None:
        mid = (a_min + a_max) / 2
    else:
        mid = a_min if a_min is not None else a_max  # type: ignore[assignment]
    return NormalizedSalary(
        annual_min=a_min,
        annual_max=a_max,
        annual_mid=float(mid),
        source_period=period,
        period_inferred=period != "annual",
    )
