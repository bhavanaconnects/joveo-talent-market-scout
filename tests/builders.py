"""Small helpers for building postings with controllable dates (conftest's fixture has a fixed date)."""
from datetime import datetime, timezone
from typing import Optional

from scout.models import JobPosting

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)


def posting(id: str = "1", title: str = "Data Analyst", company: Optional[str] = "Acme",
            location: Optional[str] = "Bangalore", description: str = "SQL and Excel",
            salary_min: Optional[float] = None, salary_max: Optional[float] = None,
            predicted: bool = False, created: Optional[datetime] = NOW) -> JobPosting:
    return JobPosting(id=id, title=title, company=company, location=location, description=description,
                      salary_min=salary_min, salary_max=salary_max, salary_is_predicted=predicted,
                      created=created)
