import pytest

from bookscout import amazon


def test_marketplace_host():
    assert amazon.marketplace_host("com") == "www.amazon.com"
    assert amazon.marketplace_host("co.uk") == "www.amazon.co.uk"
    assert amazon.marketplace_host("amazon.de") == "www.amazon.de"
    with pytest.raises(ValueError):
        amazon.marketplace_host("mars")


def test_bestseller_url_paging():
    assert amazon.bestseller_url("23") == "https://www.amazon.com/gp/bestsellers/books/23/?ie=UTF8&pg=1"
    assert "pg=2" in amazon.bestseller_url("23", "com", 2)
    assert "amazon.co.uk" in amazon.bestseller_url("23", "co.uk")


def test_pages_needed():
    assert amazon.pages_needed(1) == 1
    assert amazon.pages_needed(50) == 1
    assert amazon.pages_needed(51) == 2
    assert amazon.pages_needed(100) == 2


def test_parse_bestsellers_basic(bestsellers_html):
    books = amazon.parse_bestsellers(bestsellers_html, "romance", "23", "com")
    assert len(books) == 4
    assert [b.list_rank for b in books] == [1, 2, 3, 4]


def test_parse_bestsellers_fields(bestsellers_html):
    first = amazon.parse_bestsellers(bestsellers_html, "romance", "23", "com")[0]
    assert first.title == "The Silent Orchard: A Novel"
    assert first.author == "Jane Doe"
    assert first.asin == "0593441281"
    assert first.product_url.startswith("https://www.amazon.com/Silent-Orchard-Novel/dp/0593441281")
    assert first.amazon_author_url.endswith("/Jane-Doe/e/B001ABCDEF")
    assert first.rating == pytest.approx(4.6)
    assert first.review_count == 12483
    assert first.price == "$14.99"
    assert first.binding == "Hardcover"
    assert first.genre == "romance"
    assert first.genre_node == "23"


def test_parse_handles_unlinked_author_and_missing_rating(bestsellers_html):
    books = amazon.parse_bestsellers(bestsellers_html, "romance", "23", "com")
    third = books[2]
    assert third.author == "John Q. Public"
    assert third.amazon_author_url == ""
    assert third.rating is None
    assert third.review_count is None
    assert third.binding == "Paperback"


def test_parse_keeps_series_titles_intact(bestsellers_html):
    second = amazon.parse_bestsellers(bestsellers_html, "romance", "23", "com")[1]
    assert second.title == "Midnight in Marrakesh (The Tangier Letters Book 2)"
    assert second.author == "J. K. Alvarez"
    assert second.binding == "Kindle Edition"


def test_page_two_ranks_are_offset(bestsellers_html):
    # Strip the badges so the enumeration fallback is what gets exercised.
    stripped = bestsellers_html.replace("zg-bdg-text", "zg-bdg-removed")
    books = amazon.parse_bestsellers(stripped, "romance", "23", "com", page=2)
    assert [b.list_rank for b in books] == [51, 52, 53, 54]


def test_recs_json_fallback_when_layout_unknown(unknown_layout_html):
    books = amazon.parse_bestsellers(unknown_layout_html, "romance", "23", "com")
    assert [b.asin for b in books] == ["0593441281", "B0CX12ABCD", "1250889876"]
    assert [b.list_rank for b in books] == [1, 2, 3]
    assert books[0].product_url == "https://www.amazon.com/dp/0593441281"
    assert books[0].title == ""


def test_parse_product_bsr(product_html):
    rank, category = amazon.parse_product_bsr(product_html)
    assert rank == 142
    assert category.lower().startswith("books")


def test_parse_product_bsr_absent():
    assert amazon.parse_product_bsr("<html><body>no rank here</body></html>") == (None, "")


def test_parse_product_author(product_html):
    name, url = amazon.parse_product_author(product_html)
    assert name == "Jane Doe"
    assert "/e/B001ABCDEF" in url


def test_discover_genres(bestsellers_html):
    found = amazon.discover_genres(bestsellers_html)
    assert found["romance"] == "23"
    assert found["science-fiction-fantasy"] == "25"
    assert found["mystery-thriller-suspense"] == "18"
