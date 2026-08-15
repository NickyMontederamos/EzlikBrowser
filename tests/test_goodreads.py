from bookscout import goodreads


def test_search_url_targets_the_author_field():
    url = goodreads.search_url("Jane Doe")
    assert "q=Jane+Doe" in url
    assert "search%5Bfield%5D=author" in url


def test_parse_search_results_dedupes_authors(goodreads_search_html):
    results = goodreads.parse_search_results(goodreads_search_html)
    urls = [url for _, url in results]
    assert "https://www.goodreads.com/author/show/987654.Jane_Doe" in urls
    assert "https://www.goodreads.com/author/show/111111.Jane_Doe" in urls
    assert len(urls) == len(set(urls))


def test_parse_search_books_by_author(goodreads_search_html):
    mapping = goodreads.parse_search_books_by_author(goodreads_search_html)
    right = mapping["https://www.goodreads.com/author/show/987654.Jane_Doe"]
    assert "The Silent Orchard" in right
    wrong = mapping["https://www.goodreads.com/author/show/111111.Jane_Doe"]
    assert wrong == ["Tax Law Explained"]


def test_title_evidence_picks_the_right_same_named_author(goodreads_search_html):
    """Two Jane Does; only the book title separates the novelist from the tax writer."""
    name, url, confidence, method = goodreads.pick_author_candidate(
        goodreads_search_html, "Jane Doe", "The Silent Orchard: A Novel"
    )
    assert name == "Jane Doe"
    assert url.endswith("987654.Jane_Doe")
    assert method == "name+title"
    assert confidence > 0.8


def test_name_only_match_is_capped(goodreads_search_html):
    _, url, confidence, method = goodreads.pick_author_candidate(
        goodreads_search_html, "Jane Doe", ""
    )
    assert url  # still resolves
    assert method == "name"
    assert confidence <= 0.8


def test_no_match_for_a_different_author(goodreads_search_html):
    name, url, confidence, method = goodreads.pick_author_candidate(
        goodreads_search_html, "Michael Connelly", "The Poet"
    )
    assert url == ""
    assert confidence == 0.0
    assert method == "no-match"


def test_empty_search_page():
    assert goodreads.pick_author_candidate("<html></html>", "Jane Doe") == (
        "",
        "",
        0.0,
        "no-results",
    )


def test_parse_author_page(goodreads_author_html):
    url = "https://www.goodreads.com/author/show/987654.Jane_Doe"
    profile = goodreads.parse_author_page(goodreads_author_html, url)
    assert profile.goodreads_name == "Jane Doe"
    assert profile.goodreads_id == "987654"
    assert profile.website == "https://www.janedoebooks.com/"
    assert profile.average_rating == 4.21
    assert profile.ratings_count == 1_234_567
    assert "The Silent Orchard" in profile.known_titles
    assert profile.found


def test_score_author_page_rewards_title_evidence(goodreads_author_html):
    profile = goodreads.parse_author_page(
        goodreads_author_html, "https://www.goodreads.com/author/show/987654.Jane_Doe"
    )
    strong, method = goodreads.score_author_page(profile, "Jane Doe", "The Silent Orchard: A Novel")
    assert method == "name+title"
    assert strong > 0.9

    weak, method = goodreads.score_author_page(profile, "Jane Doe", "A Book She Never Wrote")
    assert method == "name-only-title-mismatch"
    assert weak < strong


def test_score_author_page_rejects_wrong_name(goodreads_author_html):
    profile = goodreads.parse_author_page(goodreads_author_html, "")
    score, method = goodreads.score_author_page(profile, "Michael Connelly", "The Poet")
    assert method == "weak-name"
    assert score < 0.82


def test_author_url_from_web_search_results(ddg_html):
    from bookscout import websearch

    results = websearch.parse_results(ddg_html)
    url = goodreads.author_url_from_search_results(results, "Jane Doe")
    assert url == "https://www.goodreads.com/author/show/987654.Jane_Doe"


def test_author_url_from_search_ignores_other_authors(ddg_html):
    from bookscout import websearch

    results = websearch.parse_results(ddg_html)
    assert goodreads.author_url_from_search_results(results, "Michael Connelly") == ""
