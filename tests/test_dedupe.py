from scout.analysis.dedupe import dedupe_postings


def test_same_id_removed(make_posting):
    r = dedupe_postings([make_posting(id="1"), make_posting(id="1", title="Other")])
    assert len(r.unique) == 1 and r.removed_same_id == 1


def test_same_content_different_id_removed(make_posting):
    a = make_posting(id="1", title="Data Analyst", company="Acme Ltd.")
    b = make_posting(id="2", title="data analyst", company="ACME Ltd")
    r = dedupe_postings([a, b])
    assert len(r.unique) == 1 and r.removed_same_content == 1


def test_different_locations_kept(make_posting):
    r = dedupe_postings([make_posting(id="1", location="Bangalore"),
                         make_posting(id="2", location="Pune")])
    assert len(r.unique) == 2 and r.total_removed == 0


def test_duplicate_prefers_copy_with_real_salary(make_posting):
    no_pay = make_posting(id="1")
    with_pay = make_posting(id="2", salary_min=500000, salary_max=700000)
    r = dedupe_postings([no_pay, with_pay])
    assert len(r.unique) == 1 and r.unique[0].id == "2"


def test_unknown_company_not_merged_when_descriptions_differ(make_posting):
    a = make_posting(id="1", company=None, description="Python and ML role")
    b = make_posting(id="2", company=None, description="Excel reporting role")
    assert len(dedupe_postings([a, b]).unique) == 2


def test_empty_input(make_posting):
    r = dedupe_postings([])
    assert r.unique == [] and r.total_removed == 0
