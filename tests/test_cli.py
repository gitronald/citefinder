"""Tests for CLI commands not covered by the config, host, or retry suites."""

import json
from pathlib import Path
from typing import Any

from typer.testing import CliRunner

from citefinder.cli import app

runner = CliRunner()

BIB = """@article{smith2020,
  author = {Smith, Jane},
  title = {A Study of Things},
  year = {2020},
  doi = {10.1234/abc},
}
"""


def test_bib_to_table_fields_may_repeat_the_id_columns(tmp_path: Path) -> None:
    # The id columns are always shown, so repeats in --fields collapse.
    bib = tmp_path / "refs.bib"
    bib.write_text(BIB, encoding="utf-8")
    args = ["bib-to-table", str(bib), "--csv", "--fields", "key,title"]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert result.output.splitlines()[0] == "key,entry_type,title"


def test_table_to_bib_writes_the_file_named_by_out(tmp_path: Path) -> None:
    csv = tmp_path / "refs.csv"
    csv.write_text("key,entry_type,title\nx,article,T\n", encoding="utf-8")
    out = tmp_path / "out.bib"
    result = runner.invoke(app, ["table-to-bib", str(csv), "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert out.read_text(encoding="utf-8") == "@article{x,\n  title = {T},\n}\n"


def test_search_commands_emit_the_hits_as_json(
    tmp_path: Path, captured: dict[str, Any]
) -> None:
    cache = str(tmp_path / "c.jsonl")
    for args in (["search", "A Study of Things"], ["crossref", "search", "Smith 2020"]):
        result = runner.invoke(app, [*args, "--rows", "2", "--cache", cache])
        assert result.exit_code == 0, result.output
        assert json.loads(result.output) == []
        assert captured["cache_path"] == Path(cache)


def test_doi_commands_report_a_miss_and_exit_one(
    tmp_path: Path, captured: dict[str, Any]
) -> None:
    cache = str(tmp_path / "c.jsonl")
    for args in (["doi", "10.1/missing"], ["crossref", "doi", "10.1/missing"]):
        result = runner.invoke(app, [*args, "--cache", cache])
        assert result.exit_code == 1
        assert "not found: 10.1/missing" in result.output


def test_doi_commands_look_up_the_bare_doi_whatever_its_spelling(
    tmp_path: Path, captured: dict[str, Any]
) -> None:
    """A URL or `doi:` form shares the bare DOI's cache entry, as `build-bib` needs."""
    cache = str(tmp_path / "c.jsonl")
    for command in (["doi"], ["crossref", "doi"]):
        for form in ("https://doi.org/10.1/x", "doi:10.1/x", "10.1/x"):
            result = runner.invoke(app, [*command, form, "--cache", cache])
            assert result.exit_code == 0, result.output
            # The stub client echoes the DOI it was asked for.
            assert json.loads(result.output) == {"id": "10.1/x"}


def test_crossref_doi_points_a_datacite_doi_at_openalex(
    tmp_path: Path, captured: dict[str, Any]
) -> None:
    doi = "10.48550/arXiv.2410.21554"
    cache = str(tmp_path / "c.jsonl")
    result = runner.invoke(app, ["crossref", "doi", doi, "--cache", cache])
    assert result.exit_code == 1
    assert "registered with DataCite" in result.output
    assert f"citefinder doi {doi}" in result.output
    assert captured == {}  # no client was built, so no request was possible
    # URL and `doi:` forms are recognized too.
    for form in (f"https://doi.org/{doi}", f"doi:{doi}"):
        result = runner.invoke(app, ["crossref", "doi", form, "--cache", cache])
        assert "registered with DataCite" in result.output
    assert captured == {}


def test_crossref_chapter_pads_digits_and_passes_strings_through(
    tmp_path: Path, captured: dict[str, Any]
) -> None:
    cache = str(tmp_path / "c.jsonl")
    result = runner.invoke(
        app, ["crossref", "chapter", "10.1017/book", "5", "--cache", cache]
    )
    assert json.loads(result.output) == {"id": "10.1017/book.005"}
    result = runner.invoke(
        app, ["crossref", "chapter", "10.1017/book", "ch1a", "--cache", cache]
    )
    assert json.loads(result.output) == {"id": "10.1017/book.ch1a"}


def test_verify_rejects_a_missing_bib_file(
    tmp_path: Path, captured: dict[str, Any]
) -> None:
    missing = tmp_path / "nope.bib"
    result = runner.invoke(
        app, ["verify", str(missing), "--out", str(tmp_path / "out")]
    )
    assert result.exit_code == 1
    assert "is not a file" in result.output


def test_drift_reports_undeclared_paths_per_kind(tmp_path: Path) -> None:
    cache = tmp_path / "openalex.jsonl"
    rows = [
        {
            "key": "https://api.openalex.org/works/doi:10.1/a",
            "value": {"id": "W1", "brand_new": 1},
            "ts": 0,
        },
        {
            "key": "https://api.openalex.org/works/doi:10.1/b",
            "value": {"id": "W2"},
            "ts": 0,
        },
        {"key": "https://api.openalex.org/works/doi:10.1/c", "value": None, "ts": 0},
    ]
    cache.write_text(
        "".join(json.dumps(r) + "\n" for r in rows) + '{"key": "torn', encoding="utf-8"
    )
    result = runner.invoke(app, ["drift", str(cache)])
    assert result.exit_code == 0, result.output
    assert result.output.splitlines() == [
        "openalex-work (2 records): 1 undeclared paths",
        "   50%  brand_new",
    ]


def test_drift_skips_a_line_torn_inside_a_multibyte_character(tmp_path: Path) -> None:
    # The report must survive a cache with undecodable bytes.
    cache = tmp_path / "openalex.jsonl"
    good = {
        "key": "https://api.openalex.org/works/doi:10.1/a",
        "value": {"x": 1},
        "ts": 0,
    }
    torn = '{"key": "https://api.openalex.org/works/doi:10.1/\u00e9'.encode("utf-8")[
        :-1
    ]
    cache.write_bytes(json.dumps(good).encode("utf-8") + b"\n" + torn)
    result = runner.invoke(app, ["drift", str(cache)])
    assert result.exit_code == 0, result.output
    assert (
        result.output.splitlines()[0] == "openalex-work (1 records): 1 undeclared paths"
    )


def test_drift_covers_author_profiles(tmp_path: Path) -> None:
    cache = tmp_path / "openalex.jsonl"
    row = {
        "key": "https://api.openalex.org/authors/A1",
        "value": {"id": "https://openalex.org/A1", "h_index": 7},
        "ts": 0,
    }
    cache.write_text(json.dumps(row) + "\n", encoding="utf-8")
    result = runner.invoke(app, ["drift", str(cache)])
    assert result.exit_code == 0, result.output
    assert result.output.splitlines() == [
        "openalex-author (1 records): 1 undeclared paths",
        "  100%  h_index",
    ]


def test_drift_with_no_modelled_records_says_so(tmp_path: Path) -> None:
    cache = tmp_path / "empty.jsonl"
    cache.write_text("", encoding="utf-8")
    result = runner.invoke(app, ["drift", str(cache)])
    assert result.exit_code == 0, result.output
    assert result.output.strip() == "no crossref, openalex, or pmc records found"


def test_drift_rejects_a_missing_file(tmp_path: Path) -> None:
    result = runner.invoke(app, ["drift", str(tmp_path / "nope.jsonl")])
    assert result.exit_code == 1
