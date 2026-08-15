import pytest

from bookscout import genres


def test_resolve_known_slug():
    assert genres.resolve("romance") == ("romance", "23")


def test_resolve_is_case_and_punctuation_insensitive():
    assert genres.resolve("Science Fiction & Fantasy") == ("science-fiction-fantasy", "25")
    assert genres.resolve("ROMANCE") == ("romance", "23")


def test_resolve_partial_name():
    label, node = genres.resolve("mystery")
    assert label == "mystery-thriller-suspense"
    assert node == "18"


def test_resolve_raw_node_id_known_and_unknown():
    assert genres.resolve("23") == ("romance", "23")
    assert genres.resolve("9999999") == ("node-9999999", "9999999")


def test_resolve_rejects_unknown_genre():
    with pytest.raises(ValueError, match="unknown genre"):
        genres.resolve("underwater-basket-weaving")


def test_resolve_rejects_empty():
    with pytest.raises(ValueError):
        genres.resolve("")


def test_ambiguous_prefix_is_reported_not_guessed():
    with pytest.raises(ValueError, match="ambiguous"):
        genres.resolve("books")  # matches childrens-books and christian-books


def test_catalog_nodes_are_numeric_strings():
    catalog = genres.load_catalog()
    assert catalog
    assert all(node.isdigit() for node in catalog.values())
    assert all(slug == genres.slugify(slug) for slug in catalog)


def test_format_catalog_mentions_verification():
    text = genres.format_catalog()
    assert "romance" in text
    assert "--discover-genres" in text
