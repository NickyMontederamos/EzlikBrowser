import pytest

from bookscout import cli


def parse(*argv):
    return cli.build_parser().parse_args(list(argv))


def test_defaults_are_polite():
    args = parse("--genre", "romance")
    assert args.delay == 2.0
    assert args.concurrency == 2
    assert args.robots == "warn"
    assert args.limit == 50
    assert not args.no_cache


def test_config_from_args_maps_flags():
    args = parse(
        "--genre", "romance",
        "--limit", "100",
        "--marketplace", "co.uk",
        "--delay", "3",
        "--concurrency", "4",
        "--timeout", "45",
        "--headful",
        "--no-cache",
        "--fetch-bsr",
        "--robots", "respect",
        "--min-confidence", "0.8",
    )
    config = cli.config_from_args(args, "romance", "23")

    assert config.genre == "romance"
    assert config.node == "23"
    assert config.marketplace == "co.uk"
    assert config.limit == 100
    assert config.delay == 3
    assert config.concurrency == 4
    assert config.timeout_ms == 45_000
    assert config.headless is False
    assert config.cache_dir is None
    assert config.use_cache is False
    assert config.fetch_bsr is True
    assert config.robots == "respect"
    assert config.min_confidence == 0.8


def test_enrichment_toggles():
    config = cli.config_from_args(parse("--genre", "romance", "--no-enrich"), "romance", "23")
    assert config.enrich is False

    config = cli.config_from_args(parse("--genre", "romance", "--no-goodreads"), "romance", "23")
    assert config.enrich is True
    assert config.use_goodreads is False

    config = cli.config_from_args(parse("--genre", "romance", "--no-site"), "romance", "23")
    assert config.find_site is False


def test_limit_is_floored_at_one():
    config = cli.config_from_args(parse("--genre", "romance", "--limit", "0"), "romance", "23")
    assert config.limit == 1


def test_proxy_params_override():
    args = parse("--genre", "romance", "--proxy-k", "1000", "--proxy-alpha", "1.0")
    config = cli.config_from_args(args, "romance", "23")
    assert config.proxy_params.k == 1000
    assert config.proxy_params.alpha == 1.0


def test_default_output_name():
    name = cli.default_output("romance")
    assert name.startswith("leads_romance_")
    assert name.endswith(".csv")


def test_resolve_target_from_genre():
    assert cli._resolve_target(parse("--genre", "romance")) == ("romance", "23")


def test_resolve_target_from_url_only():
    args = parse("--url", "https://www.amazon.com/gp/bestsellers/books/23/")
    assert cli._resolve_target(args) == ("custom", "")


def test_missing_genre_is_an_error():
    with pytest.raises(SystemExit):
        cli._resolve_target(parse())


def test_list_genres_exits_cleanly(capsys):
    assert cli.main(["--list-genres"]) == 0
    out = capsys.readouterr().out
    assert "romance" in out
    assert "23" in out


def test_unknown_genre_exits_with_code_two(capsys):
    assert cli.main(["--genre", "nonsense-genre"]) == 2
    assert "unknown genre" in capsys.readouterr().err


def test_offline_parse_file_writes_csv(tmp_path, capsys):
    out = tmp_path / "offline.csv"
    code = cli.main([
        "--parse-file", "tests/fixtures/amazon_bestsellers.html",
        "--genre", "romance",
        "--no-enrich",
        "--out", str(out),
    ])
    assert code == 0
    assert out.exists()

    body = out.read_text(encoding="utf-8-sig")
    assert "The Silent Orchard: A Novel" in body
    assert "Jane Doe" in body
    assert "4 books" in capsys.readouterr().out
