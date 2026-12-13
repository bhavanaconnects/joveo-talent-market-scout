import time

import pytest

from scout.analysis.salary_stats import compute_salary_stats, percentile
from tests.builders import posting


def sal(i, value, **kw):
    return posting(id=str(i), company=f"C{i}", salary_min=value, salary_max=value, **kw)


# ---- percentile maths, checked by hand (same as Excel PERCENTILE.INC)
def test_percentile_known_values():
    v = [1, 2, 3, 4]
    assert percentile(v, 50) == 2.5 and percentile(v, 25) == 1.75 and percentile(v, 75) == 3.25
    assert percentile([5], 90) == 5 and percentile(v, 0) == 1 and percentile(v, 100) == 4


def test_percentile_rejects_bad_input():
    with pytest.raises(ValueError):
        percentile([], 50)
    with pytest.raises(ValueError):
        percentile([1, 2], 101)


def test_stats_on_four_annual_inr_salaries():
    s = compute_salary_stats([sal(i, v) for i, v in enumerate([600000, 700000, 800000, 900000])], "INR")
    assert s.median == 750000 and s.p25 == 675000 and s.p75 == 825000 and s.iqr == 150000
    assert s.minimum == 600000 and s.maximum == 900000 and s.disclosure_pct == 100.0


def test_missing_salary_is_excluded_not_zero():
    ps = [sal(1, 600000), sal(2, 800000), posting(id="3"), posting(id="4")]
    s = compute_salary_stats(ps, "INR")
    assert s.disclosed_count == 2 and s.no_salary_count == 2 and s.disclosure_pct == 50.0
    assert s.median == 700000 and s.minimum == 600000  # a zero would have pulled these down


def test_predicted_salary_not_disclosed_and_excluded():
    ps = [sal(1, 700000), posting(id="2", salary_min=1, salary_max=2, predicted=True)]
    s = compute_salary_stats(ps, "INR")
    assert s.disclosed_count == 1 and s.predicted_excluded == 1 and s.no_salary_count == 0
    assert s.disclosure_pct == 50.0 and any("API-estimated" in n for n in s.notes)


def test_fewer_than_four_values_gives_median_but_no_quartiles():
    s = compute_salary_stats([sal(1, 600000), sal(2, 800000)], "INR")
    assert s.median == 700000 and s.p25 is None and s.p75 is None and s.iqr is None
    assert any("quartiles need" in n for n in s.notes)


def test_no_disclosed_salaries_gives_none_everywhere():
    s = compute_salary_stats([posting(id="1"), posting(id="2")], "INR")
    assert s.median is None and s.p25 is None and s.minimum is None
    assert s.disclosure_pct == 0.0 and s.disclosed_count == 0  # 0% is a real value; stats are None


def test_empty_input_disclosure_is_none():
    s = compute_salary_stats([], "INR")
    assert s.disclosure_pct is None and s.median is None and s.total_postings == 0


def test_hourly_and_monthly_are_normalised_and_reported():
    ps = [sal(1, 30), sal(2, 30000), sal(3, 700000), sal(4, 800000)]   # INR: 30 -> hourly, 30000 -> monthly
    s = compute_salary_stats(ps, "INR")
    assert s.period_inferred_count == 2 and s.period_counts == {"hourly": 1, "monthly": 1, "annual": 2}
    assert any("hourly or monthly" in n for n in s.notes)
    assert s.minimum == 30 * 2080  # 62,400/yr


def test_outliers_flagged_but_kept():
    vals = [700000 + i * 1000 for i in range(9)] + [90_000_000]
    s = compute_salary_stats([sal(i, v) for i, v in enumerate(vals)], "INR")
    assert s.outliers_flagged == 1 and s.disclosed_count == 10 and s.maximum == 90_000_000
    assert s.median < 800000  # robust to the outlier


def test_single_sided_salary_counted():
    s = compute_salary_stats([posting(id="1", salary_min=900000)], "INR")
    assert s.single_sided_count == 1 and s.median == 900000


def test_currency_is_mandatory():
    with pytest.raises(ValueError):
        compute_salary_stats([sal(1, 100000)], "")


def test_large_dataset_is_fast():
    ps = [sal(i, 500000 + i * 100) for i in range(5000)]
    t = time.time()
    s = compute_salary_stats(ps, "INR")
    assert s.disclosed_count == 5000 and time.time() - t < 2
