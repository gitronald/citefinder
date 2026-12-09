"""Tests for the `citefinder build-bib` CLI: where it reads and writes, the
summary of inferred fields, `--strict`, and the errors that write nothing."""

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from citefinder.cache import write_records
from citefinder.cli import app
from citefinder.models import CacheRow
from tests.build_fixtures import DOI, crossref_record, openalex_record

runner = CliRunner()

ARXIV = "10.48550/arXiv.2401.00001"
ROOT = Path("data") / "citefinder"
SIDE = ROOT / "background"
BIB = Path("reports") / "background" / "refs.bib"


@pytest.fixture(autouse=True)
def _env(config_env: None, monkeypatch) -> None:
    """Every test here starts from the sandboxed config environment, in
    `tmp_path`, with `ROOT` as the cache directory."""
    monkeypatch.setenv("CITEFINDER_CACHE_DIR", str(ROOT))


def crossref_row(doi: str, record: Any, ts: float = 100.0) -> CacheRow:
    value = None if record is None else {"status": "ok", "message": record}
    return {"key": f"https://api.crossref.org/works/{doi}", "value": value, "ts": ts}


def openalex_row(doi: str, record: Any, ts: float = 200.0) -> CacheRow:
    return {
        "key": f"https://api.openalex.org/works/doi:{doi}",
        "value": record,
        "ts": ts,
    }


def arxiv_record() -> Any:
    return {
        **openalex_record(),
        "doi": f"https://doi.org/{ARXIV}",
        "type": "preprint",
        "biblio": {},
    }


def write_inputs(
    dois: str = f"{DOI}\n",
    crossref: list[CacheRow] | None = None,
    openalex: list[CacheRow] | None = None,
) -> None:
    """The plan's layout under the working directory: caches and a DOI list."""
    SIDE.mkdir(parents=True)
    (SIDE / "dois.txt").write_text(dois)
    if crossref is None:
        crossref = [crossref_row(DOI, crossref_record())]
    if openalex is None:
        openalex = [openalex_row(DOI, openalex_record())]
    write_records(ROOT / "crossref.jsonl", crossref)
    write_records(ROOT / "openalex.jsonl", openalex)


def provenance() -> list[dict[str, Any]]:
    lines = (SIDE / "provenance.jsonl").read_text().splitlines()
    return [json.loads(line) for line in lines]


# --- the files --------------------------------------------------------------


def test_a_bib_that_does_not_own_the_folder_is_refused() -> None:
    """Another `background/refs.bib` would be built from this one's DOI list."""
    write_inputs()
    assert runner.invoke(app, ["build-bib", str(BIB)]).exit_code == 0
    other = Path("drafts") / "background" / "refs.bib"

    result = runner.invoke(app, ["build-bib", str(other)])

    assert result.exit_code == 1
    assert "holds the files of another bib" in result.output
    assert not other.exists()
    assert runner.invoke(app, ["build-bib", str(BIB)]).exit_code == 0


def test_no_cache_directory_is_an_error_that_says_how_to_set_one(
    monkeypatch,
) -> None:
    write_inputs()
    monkeypatch.delenv("CITEFINDER_CACHE_DIR")

    result = runner.invoke(app, ["build-bib", str(BIB)])

    assert result.exit_code == 2
    assert "no cache directory is set" in result.output
    for way in (
        "--cache-dir",
        "CITEFINDER_CACHE_DIR",
        "pyproject.toml",
        "citefinder.toml",
    ):
        assert way in result.output
    assert not BIB.exists()


def test_builds_the_bib_and_its_provenance_beside_verifys_output() -> None:
    write_inputs()

    result = runner.invoke(app, ["build-bib", str(BIB)])

    assert result.exit_code == 0, result.output
    assert BIB.read_text().startswith("@article{doe2021study,\n")
    # Paths under the cache root print absolute, as `verify`'s do.
    assert f"Built 1 entries from {Path.cwd() / SIDE / 'dois.txt'}" in result.output
    assert "(records: crossref 1, openalex 1)" in result.output
    assert f"Wrote {BIB}, " in result.output
    written = sorted(p.name for p in SIDE.iterdir())
    assert written == [".citefinder-bib", "dois.txt", "provenance.jsonl"]


def test_a_provenance_line_carries_every_field_and_each_lookup() -> None:
    write_inputs()

    assert runner.invoke(app, ["build-bib", str(BIB)]).exit_code == 0

    (line,) = provenance()
    assert set(line) == {"doi", "citefinder", "lookups", "fields"}
    assert line["doi"] == DOI
    assert line["lookups"] == {
        "crossref": {
            "key": f"https://api.crossref.org/works/{DOI}",
            "ts": 100.0,
            "found": True,
        },
        "openalex": {
            "key": f"https://api.openalex.org/works/doi:{DOI}",
            "ts": 200.0,
            "found": True,
        },
    }
    assert list(line["fields"]) == [
        "key",
        "entry_type",
        "author",
        "title",
        "year",
        "journal",
        "booktitle",
        "publisher",
        "volume",
        "number",
        "pages",
        "doi",
    ]
    assert line["fields"]["year"] == {
        "value": "2021",
        "label": "inferred",
        "source": "crossref",
        "path": "published-print.date-parts[0][0]",
        "raw": {"published-print": 2021, "issued": 2020},
        "other": 2020,
        "reason": "published-print 2021 chosen over issued 2020",
    }
    # A field the records do not give is on the line, with nothing in it.
    assert set(line["fields"]["booktitle"].values()) == {None}
    assert line["fields"]["volume"]["reason"] is None


def test_a_rebuild_writes_the_same_files() -> None:
    write_inputs()
    assert runner.invoke(app, ["build-bib", str(BIB)]).exit_code == 0
    first = (BIB.read_bytes(), (SIDE / "provenance.jsonl").read_bytes())

    assert runner.invoke(app, ["build-bib", str(BIB)]).exit_code == 0

    assert (BIB.read_bytes(), (SIDE / "provenance.jsonl").read_bytes()) == first


def test_a_bib_not_named_refs_gets_its_own_directory(tmp_path: Path) -> None:
    write_inputs()
    side = ROOT / "background-extra"
    side.mkdir()
    (side / "dois.txt").write_text(f"{DOI}\n")

    result = runner.invoke(app, ["build-bib", "reports/background/extra.bib"])

    assert result.exit_code == 0, result.output
    assert (side / "provenance.jsonl").is_file()


def test_cache_dir_and_dois_flags_move_the_inputs(tmp_path: Path) -> None:
    write_inputs()
    (ROOT).rename("caches")
    dois = tmp_path / "list.txt"
    dois.write_text(f"# the one work\n\nhttps://doi.org/{DOI}\n{DOI.upper()}\n")

    result = runner.invoke(
        app, ["build-bib", "refs.bib", "--cache-dir", "caches", "--dois", str(dois)]
    )

    assert result.exit_code == 0, result.output
    assert "Built 1 entries" in result.output
    # `refs.bib` in the working directory is filed under that directory's name.
    assert (Path("caches") / tmp_path.name / "provenance.jsonl").is_file()


def test_the_latest_cached_lookup_is_the_one_read() -> None:
    newer = crossref_record()
    newer["volume"] = "13"
    write_inputs(
        crossref=[
            crossref_row(DOI, crossref_record(), ts=100.0),
            crossref_row(DOI.upper(), newer, ts=300.0),
            # A search page that names the DOI is not the work's record.
            {
                "key": "https://api.crossref.org/works?query.bibliographic=things",
                "value": {"message": {"items": [crossref_record()]}},
                "ts": 400.0,
            },
        ]
    )

    assert runner.invoke(app, ["build-bib", str(BIB)]).exit_code == 0

    (line,) = provenance()
    assert line["fields"]["volume"]["value"] == "13"
    assert line["lookups"]["crossref"]["ts"] == 300.0


# --- the summary and --strict -----------------------------------------------


def test_the_summary_lists_each_inferred_field_with_its_reason() -> None:
    write_inputs(
        dois=f"{DOI}\n{ARXIV}\n",
        openalex=[
            openalex_row(DOI, openalex_record()),
            openalex_row(ARXIV, arxiv_record()),
        ],
    )

    result = runner.invoke(app, ["build-bib", str(BIB)])

    assert result.exit_code == 0, result.output
    assert "(records: crossref 1, openalex 2)" in result.output
    assert "Inferred: 4 field(s) on 2 of 2 entries" in result.output
    lines = [line.split(maxsplit=2) for line in result.output.splitlines()]
    listed = [(line[0], line[1]) for line in lines if line[:1] == ["doe2021study"]]
    assert listed == [("doe2021study", "year")]
    listed = [line[1] for line in lines if line[:1] == ["doe2020study"]]
    assert listed == ["entry_type", "author", "journal"]
    assert "arXiv DOI: journal taken from the DOI prefix" in result.output
    # The arXiv DOI was never looked up in Crossref, which does not index it.
    assert provenance()[1]["lookups"]["crossref"] is None


def test_strict_fails_on_an_inferred_field_and_writes_nothing() -> None:
    write_inputs()

    result = runner.invoke(app, ["build-bib", str(BIB), "--strict"])

    assert result.exit_code == 1
    assert "--strict: 1 inferred field(s), 0 warning(s); nothing written" in (
        result.output
    )
    assert not BIB.exists()
    assert not (SIDE / "provenance.jsonl").exists()


def test_an_override_clears_the_inferred_field_and_strict_passes() -> None:
    write_inputs()
    (SIDE / "overrides.toml").write_text(
        f'[["{DOI}"]]\nfield = "year"\nvalue = "2020"\nwas = "2021"\n'
        'reason = "the article covers 2021, so the online year is cited"\n'
    )

    result = runner.invoke(app, ["build-bib", str(BIB), "--strict"])

    assert result.exit_code == 0, result.output
    assert f"Overrides: 1 from {Path.cwd() / SIDE / 'overrides.toml'}" in (
        result.output
    )
    assert "Inferred: 0 field(s) on 0 of 1 entries" in result.output
    assert "@article{doe2020study," in BIB.read_text()
    year = provenance()[0]["fields"]["year"]
    assert (year["label"], year["source"], year["raw"]) == (
        "override",
        "overrides",
        "2021",
    )


def test_a_stale_and_an_unused_override_warn_and_fail_strict() -> None:
    write_inputs()
    overrides = Path("fixes.toml")
    overrides.write_text(
        f'[["{DOI}"]]\nfield = "year"\nvalue = "2020"\nwas = "2019"\nreason = "r"\n'
        '[["10.5555/gone"]]\nfield = "year"\nvalue = "2020"\nreason = "r"\n'
    )
    args = ["build-bib", str(BIB), "--overrides", str(overrides)]

    result = runner.invoke(app, args)

    assert result.exit_code == 0, result.output
    assert "warning: 10.5555/gone: the override of year names a DOI not in" in (
        result.output
    )
    assert f"warning: {DOI}: the override of year was checked against '2019'" in (
        result.output
    )
    assert BIB.is_file()

    strict = runner.invoke(app, [*args, "--strict"])
    assert strict.exit_code == 1
    assert "0 inferred field(s), 2 warning(s)" in strict.output


# --- errors -----------------------------------------------------------------


def test_a_missing_doi_list_is_an_error() -> None:
    result = runner.invoke(app, ["build-bib", str(BIB)])
    assert result.exit_code == 1
    assert f"no DOI list at {Path.cwd() / SIDE / 'dois.txt'}" in result.output


def test_an_empty_doi_list_is_an_error() -> None:
    write_inputs(dois="# nothing yet\n")
    result = runner.invoke(app, ["build-bib", str(BIB)])
    assert result.exit_code == 1
    assert "no DOIs in" in result.output


def test_a_doi_never_looked_up_names_the_command_and_writes_nothing() -> None:
    unknown = "10.5555/unknown"
    crossref_only_404 = "10.5555/nowhere"
    write_inputs(
        dois=f"{DOI}\n{unknown}\n{crossref_only_404}\n",
        crossref=[
            crossref_row(DOI, crossref_record()),
            crossref_row(crossref_only_404, None),
        ],
    )

    result = runner.invoke(app, ["build-bib", str(BIB)])

    assert result.exit_code == 1
    assert "2 of 3 DOIs have no cached lookup; nothing written" in result.output
    root = Path.cwd() / ROOT
    assert f"citefinder crossref doi {unknown} --cache-dir {root}" in result.output
    assert f"citefinder doi {crossref_only_404} --cache-dir {root}" in result.output
    assert not BIB.exists()


def test_the_lookup_command_quotes_a_doi_the_shell_would_split() -> None:
    doi = "10.5555/(example)41:6<391::aid>3.0.co;2-9"
    write_inputs(dois=f"{doi}\n", crossref=[])
    result = runner.invoke(app, ["build-bib", str(BIB)])
    assert result.exit_code == 1
    assert f"citefinder crossref doi '{doi}' --cache-dir " in result.output


def test_a_doi_list_that_is_not_utf8_is_reported_with_its_path() -> None:
    write_inputs()
    path = SIDE / "dois.txt"
    path.write_bytes(f"{DOI}\n".encode("utf-16"))

    result = runner.invoke(app, ["build-bib", str(BIB)])

    assert result.exit_code == 1
    assert f"Error: {path.absolute()}: 'utf-8' codec can't decode" in result.output
    assert not BIB.exists()


def test_a_byte_order_mark_is_not_part_of_the_first_doi() -> None:
    write_inputs(dois=f"\ufeff{DOI}\n")
    result = runner.invoke(app, ["build-bib", str(BIB)])
    assert result.exit_code == 0, result.output
    assert provenance()[0]["doi"] == DOI


def test_a_doi_neither_source_has_is_built_from_its_overrides() -> None:
    write_inputs(crossref=[crossref_row(DOI, None)], openalex=[openalex_row(DOI, None)])
    (SIDE / "overrides.toml").write_text(
        f'[["{DOI}"]]\nfield = "title"\nvalue = "A Study"\nreason = "from the PDF"\n'
        f'[["{DOI}"]]\nfield = "entry_type"\nvalue = "techreport"\nreason = "r"\n'
    )

    result = runner.invoke(app, ["build-bib", str(BIB)])

    assert result.exit_code == 0, result.output
    assert "no record in Crossref or OpenAlex, built from overrides alone" in (
        result.output
    )
    assert BIB.read_text() == (
        "@techreport{study,\n  title = {{A Study}},\n  doi = {10.5555/example.1}\n}\n"
    )
    assert provenance()[0]["lookups"]["crossref"]["found"] is False


def test_caches_that_do_not_exist_read_as_empty() -> None:
    SIDE.mkdir(parents=True)
    (SIDE / "dois.txt").write_text(f"{DOI}\n")
    result = runner.invoke(app, ["build-bib", str(BIB)])
    assert result.exit_code == 1
    assert "1 of 1 DOIs have no cached lookup" in result.output


def test_a_malformed_overrides_file_is_reported_with_its_path() -> None:
    write_inputs()
    path = SIDE / "overrides.toml"
    path.write_text(f'[["{DOI}"]]\nfield = "year"\nvalue = "2020"\n')

    result = runner.invoke(app, ["build-bib", str(BIB)])

    assert result.exit_code == 1
    assert f"Error: {path.absolute()}: {DOI}: year: no `reason`" in result.output
    assert not BIB.exists()


def test_an_override_the_entry_cannot_take_is_reported() -> None:
    write_inputs()
    (SIDE / "overrides.toml").write_text(
        f'[["{DOI}"]]\nfield = "author.9"\nvalue = "Poe, E."\nreason = "r"\n'
    )
    result = runner.invoke(app, ["build-bib", str(BIB)])
    assert result.exit_code == 1
    assert "author.9 names author 9, the entry has 2" in result.output


def test_an_overrides_flag_naming_no_file_is_a_usage_error() -> None:
    write_inputs()
    result = runner.invoke(app, ["build-bib", str(BIB), "--overrides", "nope.toml"])
    assert result.exit_code == 2
    assert "--overrides nope.toml is not a file" in result.output
