from scout.analysis.market import MANAGEMENT, SENIOR, UNSPECIFIED
from scout.analysis.outlook import assess_outlook
from scout.analysis.schemas import CountItem, MarketOverview, RecentActivity, SkillsAnalysis

LABELS = {"Favourable", "Competitive", "Hard to fill"}


def overview(n, senior_pct=0.0, share7=None, dated=None):
    senior = round(n * senior_pct / 100)
    mix = [CountItem(name=SENIOR, count=senior, pct=senior_pct),
           CountItem(name=UNSPECIFIED, count=n - senior, pct=100 - senior_pct)]
    dated = n if dated is None else dated
    return MarketOverview(total_relevant=n, seniority_mix=mix, recent=RecentActivity(
        dated_postings=dated, share_last_7_days_pct=share7, last_7_days=0))


def skills(n, median):
    return SkillsAnalysis(postings_analyzed=n, median_skills_per_posting=median)


def test_exactly_one_valid_label_always():
    for n in (0, 5, 30, 300):
        o = assess_outlook(overview=overview(n), skills=skills(n, 3.0), window_days=30)
        assert o.label in LABELS


def test_no_postings_is_flagged_insufficient_not_a_finding():
    o = assess_outlook(overview=overview(0), skills=skills(0, None), window_days=30)
    assert o.label == "Competitive" and o.insufficient_evidence and o.signals == []
    assert "not a finding" in o.rationale[0]


def test_high_volume_alone_cannot_make_it_hard_to_fill():
    # 400 postings (volume 2/2) but every other signal is low -> must NOT be "Hard to fill"
    o = assess_outlook(overview=overview(400, senior_pct=0, share7=20.0), skills=skills(400, 2.0), window_days=30)
    assert o.label != "Hard to fill"


def test_hard_to_fill_when_several_independent_signals_agree():
    o = assess_outlook(overview=overview(200, senior_pct=60.0, share7=60.0), skills=skills(200, 9.0), window_days=30)
    assert o.label == "Hard to fill" and o.score == 8 and o.max_score == 8
    assert sum(1 for s in o.signals if s.name != "demand_volume" and s.points) == 3


def test_cap_blocks_hard_to_fill_resting_on_volume_plus_one_signal():
    # Only two usable signals (volume + seniority), both maxed: ratio 100% would say "Hard to fill",
    # but only ONE signal besides raw volume supports it, so the label is capped.
    o = assess_outlook(overview=overview(200, senior_pct=60.0, dated=0), skills=skills(0, None), window_days=30)
    assert [s.name for s in o.signals] == ["demand_volume", "experience_scarcity"] and o.score == o.max_score == 4
    assert o.label == "Competitive" and any("Capped" in r for r in o.rationale)


def test_favourable_when_pressure_is_low():
    o = assess_outlook(overview=overview(20, senior_pct=5.0, share7=15.0), skills=skills(20, 2.0), window_days=30)
    assert o.label == "Favourable" and o.score == 0


def test_momentum_compares_against_even_spread():
    # 7 of 30 days would be ~23%; 40% is ~1.7x -> 2 points
    o = assess_outlook(overview=overview(60, share7=40.0), skills=skills(60, 1.0), window_days=30)
    m = next(s for s in o.signals if s.name == "demand_momentum")
    assert m.points == 2 and "1.71x" in m.value


def test_small_samples_skip_share_signals():
    o = assess_outlook(overview=overview(5, senior_pct=80.0, share7=90.0), skills=skills(5, 12.0), window_days=30)
    assert [s.name for s in o.signals] == ["demand_volume"] and o.insufficient_evidence


def test_reposting_signal():
    o = assess_outlook(overview=overview(60, share7=20.0), skills=skills(60, 1.0), window_days=30,
                       duplicate_share_pct=40.0, raw_fetched=100)
    assert next(s for s in o.signals if s.name == "reposting").points == 1


def test_outlook_confidence_never_high_and_caveats_present():
    o = assess_outlook(overview=overview(500, share7=30.0), skills=skills(500, 4.0), window_days=30,
                       duplicate_share_pct=10.0, raw_fetched=600)
    assert o.confidence.level in {"Low", "Medium"}
    assert any("proxy" in c for c in o.caveats)


def test_skill_load_signal_skipped_when_descriptions_are_excerpts():
    short = SkillsAnalysis(postings_analyzed=60, median_skills_per_posting=0.0, median_description_chars=500)
    o = assess_outlook(overview=overview(60, share7=20.0), skills=short, window_days=30)
    assert "skill_load" not in [s.name for s in o.signals]
    assert any("skill-load signal was skipped" in c for c in o.caveats)
    full = SkillsAnalysis(postings_analyzed=60, median_skills_per_posting=0.0, median_description_chars=3000)
    assert "skill_load" in [s.name for s in assess_outlook(overview=overview(60, share7=20.0), skills=full, window_days=30).signals]


def test_regression_live_bangalore_run_was_wrongly_favourable():
    """Live run (Dec 2026): 69 postings, 29% senior, 34.8% in last 7 days, 500-char snippets.
    The snippet-driven '0 skills' used to add a spurious zero to the denominator and yield 'Favourable'."""
    snippets = SkillsAnalysis(postings_analyzed=69, median_skills_per_posting=0.0, median_description_chars=500)
    o = assess_outlook(overview=overview(69, senior_pct=29.0, share7=34.8), skills=snippets, window_days=30,
                       duplicate_share_pct=15.4, raw_fetched=156)
    assert (o.score, o.max_score) == (2, 7) and o.label == "Competitive"
