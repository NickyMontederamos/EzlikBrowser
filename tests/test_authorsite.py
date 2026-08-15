from bookscout import authorsite, websearch


def test_domain_classification():
    assert authorsite.is_aggregator("https://www.amazon.com/stores/Jane-Doe")
    assert authorsite.is_aggregator("https://www.goodreads.com/author/show/1.X")
    assert authorsite.is_social("https://x.com/janedoewrites")
    assert not authorsite.is_aggregator("https://www.janedoebooks.com/")
    assert not authorsite.is_social("https://www.janedoebooks.com/")


def test_score_site_candidate_prefers_the_authors_own_domain():
    own = authorsite.score_site_candidate(
        "https://www.janedoebooks.com/", "Jane Doe | Official Author Website", "Jane Doe"
    )
    unrelated = authorsite.score_site_candidate(
        "https://www.someblog.com/posts/review", "A review of The Silent Orchard", "Jane Doe"
    )
    assert own > 0.7
    assert unrelated == 0.0


def test_score_site_candidate_rejects_retailers_and_socials():
    assert authorsite.score_site_candidate(
        "https://www.amazon.com/stores/Jane-Doe", "Jane Doe", "Jane Doe"
    ) == 0.0
    assert authorsite.score_site_candidate(
        "https://x.com/janedoewrites", "Jane Doe", "Jane Doe"
    ) == 0.0


def test_pick_author_site_from_search_results(ddg_html):
    results = websearch.parse_results(ddg_html)
    site, score = authorsite.pick_author_site(results, "Jane Doe")
    assert site == "https://www.janedoebooks.com"
    assert score >= 0.45


def test_pick_author_site_returns_nothing_when_unconvinced(ddg_html):
    results = websearch.parse_results(ddg_html)
    site, _ = authorsite.pick_author_site(results, "Michael Connelly")
    assert site == ""


def test_extract_emails_including_obfuscated(author_contact_html):
    emails = authorsite.extract_emails(author_contact_html)
    assert "rights@harrowlane.example" in emails
    assert "jane@janedoebooks.com" in emails


def test_extract_emails_skips_asset_and_placeholder_noise():
    noisy = "<img src='logo@2x.png'> contact us at you@example.com or real@site.org"
    emails = authorsite.extract_emails(noisy)
    assert emails == ["real@site.org"]


def test_find_contact_links_ranks_contact_above_about(author_home_html):
    links = authorsite.find_contact_links(author_home_html, "https://www.janedoebooks.com")
    kinds = [kind for _, kind in links]
    urls = [url for url, _ in links]
    assert "https://www.janedoebooks.com/contact" in urls
    assert kinds.index("contact_page") < kinds.index("about_page")


def test_find_contact_links_stays_on_the_authors_domain(author_home_html):
    links = authorsite.find_contact_links(author_home_html, "https://www.janedoebooks.com")
    assert all("amazon.com" not in url for url, _ in links)


def test_mailto_wins_outright():
    html = '<a href="/about">About</a> <a href="mailto:hi@janedoebooks.com">Email me</a>'
    links = authorsite.find_contact_links(html, "https://www.janedoebooks.com")
    assert links[0] == ("mailto:hi@janedoebooks.com", "email")


def test_extract_socials(author_home_html):
    socials = authorsite.extract_socials(author_home_html, "https://www.janedoebooks.com")
    assert "https://www.instagram.com/janedoewrites" in socials
    assert "https://x.com/janedoewrites" in socials
    assert all("amazon" not in s for s in socials)


def test_has_contact_form(author_contact_html, author_home_html):
    assert authorsite.has_contact_form(author_contact_html)
    assert not authorsite.has_contact_form(author_home_html)
