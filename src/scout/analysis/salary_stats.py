"""Salary statistics (pure Python, deterministic).

Pipeline per posting:  JobPosting -> normalize_posting_salary (annual figure, or
None if missing/predicted) -> one annual midpoint per posting -> statistics.

Rules enforced here:
  * Missing and API-predicted salaries are EXCLUDED from every statistic.
  * Predicted salaries are never counted as "disclosed".
  * One currency per call: postings come from a single Adzuna country, and the
    function refuses to run without a currency instead of guessing.
  * Outliers are flagged and reported, never silently dropped.
"""
from __future__ import annotations

import math
from collections import Counter
from typing import List, Sequence

from scout.analysis.salary import HOURS_PER_YEAR, MONTHS_PER_YEAR, normalize_posting_salary
from scout.analysis.schemas import SalaryStats
from scout.models import JobPosting

MIN_FOR_QUARTILES = 4  # fewer values than this cannot give meaningful quartiles
MIN_FOR_OUTLIERS = 8
OUTLIER_FENCE = 1.5  # Tukey: beyond 1.5 x IQR from the quartiles


def percentile(sorted_values: Sequence[float], p: float) -> float:
    """p-th percentile (0-100) by linear interpolation between closest ranks.

    This is "type 7": the default of numpy and of Excel's PERCENTILE.INC, so the
    numbers can be cross-checked in a spreadsheet. Input must be sorted.
    """
    if not sorted_values:
        raise ValueError("percentile of an empty sequence")
    if not 0 <= p <= 100:
        raise ValueError("p must be between 0 and 100")
    n = len(sorted_values)
    if n == 1:
        return float(sorted_values[0])
    rank = (p / 100) * (n - 1)
    lo = int(math.floor(rank))
    hi = min(lo + 1, n - 1)
    return float(sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (rank - lo))


def _r(x: float) -> float:
    return round(x, 2)


def compute_salary_stats(postings: Sequence[JobPosting], currency: str) -> SalaryStats:
    if not currency or not currency.strip():
        raise ValueError("A currency is required; salaries of unknown currency are never analysed.")
    currency = currency.strip().upper()

    total = len(postings)
    predicted = sum(
        1 for p in postings
        if p.salary_is_predicted and (p.salary_min is not None or p.salary_max is not None)
    )
    normalized = [n for n in (normalize_posting_salary(p, currency) for p in postings) if n is not None]
    disclosed = len(normalized)

    stats = SalaryStats(
        currency=currency, total_postings=total, disclosed_count=disclosed,
        predicted_excluded=predicted, no_salary_count=total - disclosed - predicted,
        disclosure_pct=round(disclosed / total * 100, 1) if total else None,
    )
    notes: List[str] = []
    if predicted:
        notes.append(f"{predicted} posting(s) carried only an API-estimated salary; these were excluded and "
                     "are not counted as disclosed.")
    if not disclosed:
        notes.append("No posting disclosed a salary, so no salary statistics could be computed.")
        stats.notes = notes
        return stats

    values = sorted(n.annual_mid for n in normalized)
    stats.median = _r(percentile(values, 50))
    stats.minimum, stats.maximum = _r(values[0]), _r(values[-1])
    stats.period_counts = dict(Counter(n.source_period for n in normalized))
    stats.period_inferred_count = sum(1 for n in normalized if n.period_inferred)
    stats.single_sided_count = sum(1 for n in normalized if n.annual_min is None or n.annual_max is None)

    if disclosed >= MIN_FOR_QUARTILES:
        q1, q3 = percentile(values, 25), percentile(values, 75)
        stats.p25, stats.p75, stats.iqr = _r(q1), _r(q3), _r(q3 - q1)
        if disclosed >= MIN_FOR_OUTLIERS:
            lo, hi = q1 - OUTLIER_FENCE * (q3 - q1), q3 + OUTLIER_FENCE * (q3 - q1)
            stats.outliers_flagged = sum(1 for v in values if v < lo or v > hi)
    else:
        notes.append(f"Only {disclosed} disclosed salar{'y' if disclosed == 1 else 'ies'}; quartiles need at "
                     f"least {MIN_FOR_QUARTILES}, so only the median and range are shown.")

    if stats.period_inferred_count:
        notes.append(
            f"{stats.period_inferred_count} of {disclosed} figures looked hourly or monthly and were converted to "
            f"annual ({HOURS_PER_YEAR} hours/year, {MONTHS_PER_YEAR} months/year). The pay period is inferred from "
            "the size of the number because the API gives no period field."
        )
    if stats.single_sided_count:
        notes.append(f"{stats.single_sided_count} posting(s) stated only one bound; that single figure was used "
                     "as-is, which can understate the true midpoint.")
    if stats.outliers_flagged:
        notes.append(f"{stats.outliers_flagged} salary value(s) lie far outside the middle range; they are kept in "
                     "the statistics (the median and quartiles are robust to them) but may be data errors.")
    stats.notes = notes
    return stats
