import csv
import json

from bookscout import writer
from bookscout.models import AuthorProfile, Book, Contact, Lead


def make_lead(rank=1, author="Jane Doe", contact_link="mailto:jane@janedoebooks.com") -> Lead:
    return Lead(
        book=Book(
            list_rank=rank,
            title="The Silent Orchard: A Novel",
            author=author,
            genre="romance",
            genre_node="23",
            marketplace="com",
            asin="0593441281",
            rating=4.6,
            review_count=12483,
            amazon_bsr=142,
        ),
        author=AuthorProfile(
            query_name=author,
            goodreads_url="https://www.goodreads.com/author/show/987654.Jane_Doe",
            goodreads_name=author,
            confidence=0.94,
            match_method="name+title",
        ),
        contact=Contact(
            link=contact_link,
            kind="email" if contact_link.startswith("mailto:") else "goodreads",
            email="jane@janedoebooks.com" if contact_link.startswith("mailto:") else "",
            author_site="https://www.janedoebooks.com",
            socials=["https://x.com/janedoewrites"],
        ),
        demand_score=97.3,
        est_units_per_day=274.5,
    )


def test_core_columns_come_first_and_are_named_exactly():
    assert writer.CORE_FIELDS == [
        "author_name",
        "book_title",
        "genre",
        "sales_rank_proxy",
        "contact_link",
    ]


def test_write_csv_full(tmp_path):
    out = writer.write_csv(tmp_path / "leads.csv", [make_lead()])
    with out.open(encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        header = reader.fieldnames
        rows = list(reader)

    assert header[:5] == writer.CORE_FIELDS
    assert len(rows) == 1
    row = rows[0]
    assert row["author_name"] == "Jane Doe"
    assert row["sales_rank_proxy"] == "1"
    assert row["contact_link"] == "mailto:jane@janedoebooks.com"
    assert row["amazon_bsr"] == "142"
    assert row["est_units_per_day"] == "274.5"
    assert row["socials"] == "https://x.com/janedoewrites"


def test_write_csv_minimal(tmp_path):
    out = writer.write_csv(tmp_path / "min.csv", [make_lead()], minimal=True)
    with out.open(encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames == writer.CORE_FIELDS


def test_missing_numbers_render_as_empty_not_none(tmp_path):
    lead = make_lead()
    lead.book.amazon_bsr = None
    lead.book.rating = None
    lead.book.review_count = None
    lead.est_units_per_day = None

    out = writer.write_csv(tmp_path / "sparse.csv", [lead])
    row = next(csv.DictReader(out.open(encoding="utf-8-sig")))
    assert row["amazon_bsr"] == ""
    assert row["rating"] == ""
    assert row["est_units_per_day"] == ""


def test_csv_is_excel_friendly_utf8(tmp_path):
    lead = make_lead(author="Gabriel García Márquez")
    out = writer.write_csv(tmp_path / "accents.csv", [lead])
    assert out.read_bytes().startswith(b"\xef\xbb\xbf")  # BOM
    row = next(csv.DictReader(out.open(encoding="utf-8-sig")))
    assert row["author_name"] == "Gabriel García Márquez"


def test_write_json(tmp_path):
    out = writer.write_json(tmp_path / "leads.json", [make_lead()])
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload[0]["book_title"] == "The Silent Orchard: A Novel"
    assert payload[0]["author_confidence"] == 0.94
    assert payload[0]["contact_kind"] == "email"


def test_summarize_counts_matches_and_direct_routes():
    leads = [
        make_lead(rank=1),
        make_lead(rank=2, contact_link="https://www.goodreads.com/author/show/1.X"),
    ]
    summary = writer.summarize(leads)
    assert "2 books" in summary
    assert "2 authors matched" in summary
    assert "1 with a direct contact route" in summary


def test_summarize_empty():
    assert writer.summarize([]) == "no rows"
