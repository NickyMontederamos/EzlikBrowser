import pytest

from bookscout import matching


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Dr. J.K. Rowling, PhD", "j k rowling"),
        ("J. K. Rowling", "j k rowling"),
        ("Gabriel García Márquez", "gabriel garcia marquez"),
        ("  STEPHEN   KING  ", "stephen king"),
    ],
)
def test_normalize_name(raw, expected):
    assert matching.normalize_name(raw) == expected


@pytest.mark.parametrize(
    "a,b",
    [
        ("J.K. Rowling", "J. K. Rowling"),
        ("Joanne Kathleen Rowling", "J. K. Rowling"),
        ("Stephen Edwin King", "Stephen King"),
        ("Rowling, J. K.", "J. K. Rowling"),
        ("Gabriel Garcia Marquez", "Gabriel García Márquez"),
    ],
)
def test_same_person_scores_high(a, b):
    assert matching.name_similarity(a, b) >= 0.85


@pytest.mark.parametrize(
    "a,b",
    [
        ("James Patterson", "James Peterson Jr"),
        ("Jane Doe", "John Doe"),
        ("Michael Connelly", "Michelle Donnelly"),
        ("J. K. Rowling", "M. L. Rowling"),
    ],
)
def test_different_people_score_below_threshold(a, b):
    assert matching.name_similarity(a, b) < 0.82


def test_similarity_is_symmetric_and_bounded():
    for a, b in [("Jane Doe", "J. Doe"), ("Ann Lee", "Anne Leigh")]:
        assert matching.name_similarity(a, b) == matching.name_similarity(b, a)
        assert 0.0 <= matching.name_similarity(a, b) <= 1.0


def test_empty_names_score_zero():
    assert matching.name_similarity("", "Jane Doe") == 0.0
    assert matching.name_similarity("Jane Doe", "") == 0.0


def test_split_byline():
    assert matching.split_byline("Jane Doe and John Roe") == ["Jane Doe", "John Roe"]
    assert matching.split_byline("Jane Doe, John Roe & Amy Poe") == [
        "Jane Doe",
        "John Roe",
        "Amy Poe",
    ]
    assert matching.split_byline("Jane Doe") == ["Jane Doe"]
    assert matching.split_byline("") == []


def test_is_person_name_rejects_placeholders():
    assert matching.is_person_name("Jane Doe")
    assert not matching.is_person_name("Various")
    assert not matching.is_person_name("Various Authors")
    assert not matching.is_person_name("Anonymous")
    assert not matching.is_person_name("")


def test_short_given_names_are_not_exploded_into_initials():
    # 'Amy' must not be read as initials A-M-Y and matched against 'A. M. Y. Doe'.
    assert matching.name_similarity("Amy Doe", "Ann Doe") < 0.93


def test_normalize_title_strips_series_and_subtitle():
    assert matching.normalize_title("Midnight in Marrakesh (The Tangier Letters Book 2)") == (
        "midnight in marrakesh"
    )
    assert matching.normalize_title("The Silent Orchard: A Novel") == "silent orchard"


def test_title_similarity_and_best_match():
    assert matching.title_similarity("The Silent Orchard: A Novel", "The Silent Orchard") == 1.0
    best, score = matching.best_title_match(
        "The Silent Orchard: A Novel", ["Winter Harbor", "The Silent Orchard", "The Glass Hour"]
    )
    assert best == "The Silent Orchard"
    assert score >= 0.75
    assert matching.best_title_match("The Silent Orchard", []) == ("", 0.0)
