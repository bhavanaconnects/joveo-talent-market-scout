import pytest

from scout.analysis.salary import infer_period, normalize_posting_salary


def test_annual_range_midpoint(make_posting):
    n = normalize_posting_salary(make_posting(salary_min=600000, salary_max=800000), "INR")
    assert n.source_period == "annual" and not n.period_inferred
    assert n.annual_mid == 700000


def test_hourly_converted_to_annual(make_posting):
    n = normalize_posting_salary(make_posting(salary_min=25, salary_max=35), "USD")
    assert n.source_period == "hourly" and n.period_inferred
    assert n.annual_min == 25 * 2080 and n.annual_max == 35 * 2080


def test_monthly_converted_to_annual(make_posting):
    n = normalize_posting_salary(make_posting(salary_min=30000, salary_max=40000), "INR")
    assert n.source_period == "monthly"
    assert n.annual_mid == 35000 * 12


def test_no_salary_is_none_not_zero(make_posting):
    assert normalize_posting_salary(make_posting(), "USD") is None


def test_predicted_salary_ignored(make_posting):
    p = make_posting(salary_min=500000, salary_max=600000, predicted=True)
    assert normalize_posting_salary(p, "INR") is None


def test_single_sided_salary(make_posting):
    n = normalize_posting_salary(make_posting(salary_min=900000), "INR")
    assert n.annual_min == 900000 and n.annual_max is None and n.annual_mid == 900000


def test_reversed_range_is_swapped(make_posting):
    n = normalize_posting_salary(make_posting(salary_min=800000, salary_max=600000), "INR")
    assert n.annual_min == 600000 and n.annual_max == 800000


@pytest.mark.parametrize("value,currency,expected", [
    (15, "USD", "hourly"), (1000, "USD", "monthly"), (90000, "USD", "annual"),
    (500, "INR", "hourly"), (25000, "INR", "monthly"), (700000, "INR", "annual"),
])
def test_infer_period(value, currency, expected):
    assert infer_period(value, currency) == expected
