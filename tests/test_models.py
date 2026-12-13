from scout.models import HiringRequest, JobPosting


def test_missing_fields_detected():
    assert HiringRequest(role="Engineer").missing_fields() == ["location"]
    assert HiringRequest().missing_fields() == ["role", "location"]


def test_currency_normalised():
    assert HiringRequest(role="a", location="b", currency=" inr ").currency == "INR"
    assert HiringRequest(role="a", location="b", currency="  ").currency is None


def test_zero_not_confused_with_missing():
    p = JobPosting(id="1", title="x")
    assert p.salary_min is None and not p.has_disclosed_salary
    q = JobPosting(id="2", title="x", salary_min=1.0, salary_is_predicted=True)
    assert not q.has_disclosed_salary
