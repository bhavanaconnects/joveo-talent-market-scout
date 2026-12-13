from datetime import datetime, timezone

import pytest

from scout.models import JobPosting


@pytest.fixture
def make_posting():
    def _make(id="1", title="Data Analyst", company="Acme", location="Bangalore",
              description="SQL and Excel", salary_min=None, salary_max=None,
              predicted=False):
        return JobPosting(
            id=id, title=title, company=company, location=location,
            description=description, salary_min=salary_min, salary_max=salary_max,
            salary_is_predicted=predicted,
            created=datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
    return _make
