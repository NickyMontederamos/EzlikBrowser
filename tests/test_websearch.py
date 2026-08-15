from bookscout import websearch


def test_search_url_encodes_the_query():
    url = websearch.search_url('"Jane Doe" author official website')
    assert url.startswith("https://html.duckduckgo.com/html/?q=")
    assert "Jane+Doe" in url


def test_parse_results_unwraps_redirects(ddg_html):
    results = websearch.parse_results(ddg_html)
    assert len(results) == 4
    assert results[0].url == "https://www.janedoebooks.com/"
    assert results[0].domain == "janedoebooks.com"
    assert "official" in results[0].title.lower()
    assert results[0].snippet.startswith("The official home")
    assert all(not r.url.startswith("//") for r in results)


def test_parse_results_respects_limit(ddg_html):
    assert len(websearch.parse_results(ddg_html, limit=2)) == 2


def test_parse_results_on_empty_page():
    assert websearch.parse_results("<html><body></body></html>") == []


def test_rate_limit_detection():
    assert websearch.looks_rate_limited("<html>If this error persists: unusual traffic</html>")
    assert not websearch.looks_rate_limited("<html>normal results</html>")
