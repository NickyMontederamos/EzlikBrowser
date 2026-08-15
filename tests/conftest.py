from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


@pytest.fixture
def bestsellers_html() -> str:
    return load("amazon_bestsellers.html")


@pytest.fixture
def unknown_layout_html() -> str:
    return load("amazon_bestsellers_unknown_layout.html")


@pytest.fixture
def product_html() -> str:
    return load("amazon_product.html")


@pytest.fixture
def goodreads_search_html() -> str:
    return load("goodreads_search.html")


@pytest.fixture
def goodreads_author_html() -> str:
    return load("goodreads_author.html")


@pytest.fixture
def author_home_html() -> str:
    return load("author_home.html")


@pytest.fixture
def author_contact_html() -> str:
    return load("author_contact.html")


@pytest.fixture
def ddg_html() -> str:
    return load("ddg_results.html")
