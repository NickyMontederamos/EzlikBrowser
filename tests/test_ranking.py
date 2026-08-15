from bookscout import ranking


def test_units_estimate_requires_a_real_bsr():
    assert ranking.estimate_units_per_day(None) is None
    assert ranking.estimate_units_per_day(0) is None
    assert ranking.estimate_units_per_day(-5) is None


def test_units_estimate_decays_with_rank():
    top = ranking.estimate_units_per_day(1)
    mid = ranking.estimate_units_per_day(1_000)
    tail = ranking.estimate_units_per_day(100_000)
    assert top > mid > tail > 0


def test_units_estimate_matches_the_documented_reference_points():
    # Curve is fitted through BSR 100 ~ 400/day and BSR 100k ~ 1/day.
    assert 300 <= ranking.estimate_units_per_day(100) <= 500
    assert 0.5 <= ranking.estimate_units_per_day(100_000) <= 2.0


def test_units_estimate_honours_custom_params():
    params = ranking.ProxyParams(k=1000, alpha=1.0)
    assert ranking.estimate_units_per_day(10, params) == 100.0


def test_demand_score_ranges_and_ordering():
    best = ranking.demand_score(1, review_count=50_000, rating=5.0)
    worst = ranking.demand_score(100, review_count=0, rating=None)
    assert 0 <= worst < best <= 100
    assert best > 95


def test_demand_score_is_monotonic_in_rank():
    scores = [ranking.demand_score(r, review_count=1000, rating=4.5) for r in (1, 10, 50, 100)]
    assert scores == sorted(scores, reverse=True)


def test_demand_score_handles_missing_signals():
    assert ranking.demand_score(1) > 0
    assert ranking.demand_score(1, review_count=None, rating=None) >= 0


def test_demand_score_clamps_out_of_range_rank():
    assert ranking.demand_score(0) == ranking.demand_score(1)
    assert ranking.demand_score(500, list_size=100) == ranking.demand_score(100, list_size=100)
