from scout.analysis.skills import analyze_skills, extract_skills, posting_text
from tests.builders import posting


def skills(text):
    return extract_skills(text)


def test_basic_extraction_and_variant_merging():
    assert {"Python", "SQL", "Power BI"} <= skills("We need Python, SQL and PowerBI")
    assert "Power BI" in skills("experience with power bi") and "Power BI" in skills("Power-BI dashboards")


def test_sql_not_found_inside_mysql_or_nosql():
    found = skills("MySQL and NoSQL experience")
    assert "SQL" not in found and {"MySQL", "NoSQL"} <= found


def test_java_does_not_match_javascript():
    assert skills("javascript developer") == {"JavaScript"}


def test_symbol_skills():
    assert {"C++", "C#", ".NET"} <= skills("c++, c# and .net required")
    assert "CI/CD" in skills("own our ci/cd pipeline") and "Node.js" in skills("node.js backend")


def test_excel_the_tool_vs_excel_the_verb():
    assert "Excel" in skills("advanced Excel and SQL")
    assert "Excel" not in skills("you will excel in a fast-paced team")
    assert "Excel" not in skills("an excellent communicator")


def test_each_skill_counted_once_per_posting():
    p = posting(description="SQL SQL SQL and more sql, python python")
    r = analyze_skills([p])
    by_name = {s.name: s for s in r.technical}
    assert by_name["SQL"].count == 1 and by_name["Python"].count == 1


def test_percentage_uses_postings_with_descriptions_only():
    ps = [posting(id="1", description="SQL"), posting(id="2", description="SQL, Python"),
          posting(id="3", description=""), posting(id="4", description="  ")]
    r = analyze_skills(ps)
    assert r.postings_analyzed == 2 and r.postings_without_description == 2
    assert {s.name: s.pct for s in r.technical}["SQL"] == 100.0
    assert {s.name: s.pct for s in r.technical}["Python"] == 50.0


def test_ranking_is_deterministic_with_ties():
    r = analyze_skills([posting(description="Python and SQL and Tableau")])
    assert [s.name for s in r.technical] == ["Python", "SQL", "Tableau"]  # tie -> alphabetical


def test_professional_skills_separated():
    r = analyze_skills([posting(description="Strong communication and stakeholder management, SQL")])
    assert [s.name for s in r.professional] == ["Communication", "Stakeholder management"]
    assert [s.name for s in r.technical] == ["SQL"]


def test_html_tags_are_ignored():
    assert "Python" in skills(posting_text(posting(description="<b>Python</b> required")))


def test_median_skills_and_no_skill_count():
    ps = [posting(id="1", description="SQL Python Excel"), posting(id="2", description="nothing here"),
          posting(id="3", description="SQL")]
    r = analyze_skills(ps)
    assert r.median_skills_per_posting == 1.0 and r.postings_with_any_skill == 2


def test_empty_input():
    r = analyze_skills([])
    assert r.postings_analyzed == 0 and r.technical == [] and r.median_skills_per_posting is None
