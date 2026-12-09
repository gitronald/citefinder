"""Tests for the `citefinder verify` CLI: output layout, source and
mailto selection, and the shared-cache fallback."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from citefinder.cli import app
from citefinder.config import default_cache_dir

runner = CliRunner()


@pytest.fixture(autouse=True)
def _env(config_env: None) -> None:
    """Every test here starts from the sandboxed config environment."""


# --- verify ------------------------------------------------------------------


def test_verify_without_a_cache_directory_is_an_error(
    tmp_path: Path, captured, write_bib
) -> None:
    """Nothing is written under the working directory on a guess."""
    bib = write_bib(tmp_path / "paper")

    result = runner.invoke(app, ["verify", str(bib)])

    assert result.exit_code == 2
    assert "no cache directory is set" in result.output
    assert "--out" in result.output
    assert [p.name for p in tmp_path.iterdir() if p.name != "home"] == ["paper"]


def test_verify_out_alone_needs_no_cache_directory(
    tmp_path: Path, captured, write_bib
) -> None:
    bib = write_bib(tmp_path / "paper")
    out = tmp_path / "run"

    result = runner.invoke(app, ["verify", str(bib), "--out", str(out)])

    assert result.exit_code == 0, result.output
    assert (out / "results.json").is_file()
    # The shared fallback is then the default lookup cache.
    assert captured["fallback_cache"] == default_cache_dir() / "openalex.jsonl"


def test_verify_files_refs_bib_under_its_directory_name(
    tmp_path: Path, monkeypatch, captured, write_bib
) -> None:
    bib = write_bib(tmp_path / "paper")
    monkeypatch.setenv("CITEFINDER_CACHE_DIR", "caches")

    result = runner.invoke(app, ["verify", str(bib)])

    assert result.exit_code == 0, result.output
    out = tmp_path / "caches" / "paper" / "openalex"
    assert (out / "results.json").is_file()
    assert captured["cache_path"] == out / "openalex.jsonl"


def test_verify_files_a_non_primary_bib_under_its_directory(
    tmp_path: Path, captured, write_bib
) -> None:
    """A bib not named `refs.bib` is keyed on its directory plus the stem."""
    caches = tmp_path / "caches"
    write_bib(tmp_path / "paper")
    extra = write_bib(tmp_path / "paper", "extra.bib")

    result = runner.invoke(app, ["verify", str(extra), "--cache-dir", str(caches)])

    assert result.exit_code == 0, result.output
    out = caches / "paper-extra" / "openalex"
    assert (out / "results.json").is_file()
    assert captured["cache_path"] == out / "openalex.jsonl"


def test_verify_keeps_same_named_bibs_in_sibling_directories_apart(
    tmp_path: Path, captured, write_bib
) -> None:
    """Same-named bibs in different directories get separate output directories."""
    caches = tmp_path / "caches"
    a = write_bib(tmp_path / "paper-a", "extra.bib")
    b = write_bib(tmp_path / "paper-b", "extra.bib")

    for bib in (a, b):
        result = runner.invoke(app, ["verify", str(bib), "--cache-dir", str(caches)])
        assert result.exit_code == 0, result.output

    written = {p.parent.parent.name for p in caches.glob("*/openalex/results.json")}
    assert written == {"paper-a-extra", "paper-b-extra"}
    assert not (caches / "extra").exists()


def test_a_second_bib_resolving_to_the_same_folder_is_refused(
    tmp_path: Path, captured, write_bib
) -> None:
    """Two `paper/refs.bib` under one root would share every file."""
    caches = tmp_path / "caches"
    first = write_bib(tmp_path / "a" / "paper")
    second = write_bib(tmp_path / "b" / "paper")
    args = ["--cache-dir", str(caches)]
    assert runner.invoke(app, ["verify", str(first), *args]).exit_code == 0
    results = caches / "paper" / "openalex" / "results.json"
    before = results.read_text()

    result = runner.invoke(app, ["verify", str(second), *args])

    assert result.exit_code == 1
    assert str(first) in result.output and str(second) in result.output
    assert results.read_text() == before
    # The owner runs again, and `--out` serves the other.
    assert runner.invoke(app, ["verify", str(first), *args]).exit_code == 0
    out = ["--out", str(tmp_path / "run")]
    assert runner.invoke(app, ["verify", str(second), *args, *out]).exit_code == 0


def test_a_folder_whose_bib_is_gone_is_taken_over(
    tmp_path: Path, captured, write_bib
) -> None:
    """A moved project keeps its folder."""
    caches = tmp_path / "caches"
    first = write_bib(tmp_path / "a" / "paper")
    args = ["--cache-dir", str(caches)]
    assert runner.invoke(app, ["verify", str(first), *args]).exit_code == 0
    moved = tmp_path / "b" / "paper"
    moved.parent.mkdir()
    first.parent.rename(moved)

    result = runner.invoke(app, ["verify", str(moved / "refs.bib"), *args])

    assert result.exit_code == 0, result.output
    owner = (caches / "paper" / ".citefinder-bib").read_text().strip()
    assert owner == str(moved / "refs.bib")


def test_a_folder_with_no_owner_recorded_is_adopted(
    tmp_path: Path, captured, write_bib
) -> None:
    """A folder an earlier version made keeps resolving."""
    caches = tmp_path / "caches"
    (caches / "paper" / "openalex").mkdir(parents=True)
    bib = write_bib(tmp_path / "paper")

    result = runner.invoke(app, ["verify", str(bib), "--cache-dir", str(caches)])

    assert result.exit_code == 0, result.output
    assert (caches / "paper" / ".citefinder-bib").read_text().strip() == str(bib)


def test_verify_anchors_a_relative_bib_path_before_naming_its_directory(
    tmp_path: Path, monkeypatch, captured, write_bib
) -> None:
    """A bare `verify refs.bib` is keyed on the working directory's name."""
    write_bib(tmp_path / "paper")
    monkeypatch.chdir(tmp_path / "paper")

    result = runner.invoke(app, ["verify", "refs.bib", "--cache-dir", "caches"])

    assert result.exit_code == 0, result.output
    out = tmp_path / "paper" / "caches" / "paper" / "openalex"
    assert (out / "results.json").is_file()
    assert captured["cache_path"] == out / "openalex.jsonl"


def test_verify_collapses_dot_dot_before_naming_the_directory(
    tmp_path: Path, monkeypatch, captured, write_bib
) -> None:
    """`verify ../refs.bib` is keyed on the bib's real directory, not `..`."""
    write_bib(tmp_path / "paper")
    (tmp_path / "paper" / "sub").mkdir()
    monkeypatch.chdir(tmp_path / "paper" / "sub")
    caches = tmp_path / "caches"

    result = runner.invoke(app, ["verify", "../refs.bib", "--cache-dir", str(caches)])

    assert result.exit_code == 0, result.output
    assert (caches / "paper" / "openalex" / "results.json").is_file()
    assert [p.name for p in caches.iterdir()] == ["paper"]


def test_verify_keeps_a_symlinked_directory_under_its_own_name(
    tmp_path: Path, captured, write_bib
) -> None:
    """A bib in a symlinked directory is keyed on the link's name."""
    write_bib(tmp_path / "2026-foo-final")
    link = tmp_path / "paper"
    link.symlink_to(tmp_path / "2026-foo-final", target_is_directory=True)
    caches = tmp_path / "caches"

    result = runner.invoke(
        app, ["verify", str(link / "refs.bib"), "--cache-dir", str(caches)]
    )

    assert result.exit_code == 0, result.output
    out = caches / "paper" / "openalex"
    assert (out / "results.json").is_file()
    assert captured["cache_path"] == out / "openalex.jsonl"
    assert not (caches / "2026-foo-final").exists()


def test_verify_output_derives_from_cache_dir(
    tmp_path: Path, captured, write_bib
) -> None:
    bib = write_bib(tmp_path / "paper")
    caches = tmp_path / "caches"

    result = runner.invoke(app, ["verify", str(bib), "--cache-dir", str(caches)])

    assert result.exit_code == 0, result.output
    assert (caches / "paper" / "openalex" / "results.json").is_file()
    assert captured["cache_path"] == caches / "paper" / "openalex" / "openalex.jsonl"


def test_verify_honors_env_cache_dir_and_source(
    tmp_path: Path, monkeypatch, captured, write_bib
) -> None:
    bib = write_bib(tmp_path / "paper", "thesis.bib")
    monkeypatch.setenv("CITEFINDER_CACHE_DIR", str(tmp_path / "caches"))

    result = runner.invoke(app, ["verify", str(bib), "--source", "crossref"])

    assert result.exit_code == 0, result.output
    out = tmp_path / "caches" / "paper-thesis" / "crossref"
    assert (out / "results.json").is_file()


def test_verify_out_beats_cache_dir(tmp_path: Path, captured, write_bib) -> None:
    bib = write_bib(tmp_path / "paper")
    out, caches = tmp_path / "out", tmp_path / "caches"

    result = runner.invoke(
        app, ["verify", str(bib), "--out", str(out), "--cache-dir", str(caches)]
    )

    assert result.exit_code == 0, result.output
    assert (out / "results.json").is_file()
    assert not caches.exists()


def test_verify_out_expands_home_and_keeps_the_cache_beside_results(
    tmp_path: Path, monkeypatch, captured, write_bib
) -> None:
    """A quoted `~` in `--out` expands like `--cache-dir`."""
    bib = write_bib(tmp_path / "paper")
    monkeypatch.setenv("HOME", str(tmp_path))

    result = runner.invoke(app, ["verify", str(bib), "--out", "~/vout"])

    assert result.exit_code == 0, result.output
    assert (tmp_path / "vout" / "results.json").is_file()
    assert captured["cache_path"] == tmp_path / "vout" / "openalex.jsonl"


def test_verify_source_accepts_any_case_and_rejects_unknowns(
    tmp_path: Path, captured, write_bib
) -> None:
    # `--source` is case-insensitive.
    bib = write_bib(tmp_path / "paper")
    out = str(tmp_path / "out")
    result = runner.invoke(
        app, ["verify", str(bib), "--source", "OpenAlex", "--out", out]
    )
    assert result.exit_code == 0, result.output
    assert "Source: openalex" in result.output

    result = runner.invoke(app, ["verify", str(bib), "--source", "bogus", "--out", out])
    assert result.exit_code == 2
    assert "bogus" in result.output


def test_verify_mailto_follows_the_chosen_source(
    tmp_path: Path, monkeypatch, captured, write_bib
) -> None:
    # `--mailto` and its env/config fallbacks reach Crossref as well as OpenAlex.
    bib = write_bib(tmp_path / "paper")
    out = str(tmp_path / "out")
    monkeypatch.setenv("OPENALEX_MAILTO", "oa@example.com")
    monkeypatch.setenv("CROSSREF_MAILTO", "cr@example.com")

    runner.invoke(app, ["verify", str(bib), "--source", "crossref", "--out", out])
    assert captured["mailto"] == "cr@example.com"

    runner.invoke(app, ["verify", str(bib), "--source", "openalex", "--out", out])
    assert captured["mailto"] == "oa@example.com"

    args = ["verify", str(bib), "--source", "crossref", "--out", out]
    runner.invoke(app, [*args, "--mailto", "flag@example.com"])
    assert captured["mailto"] == "flag@example.com"


# --- verify's shared-cache fallback -------------------------------------------


def test_verify_falls_back_to_the_shared_cache(
    tmp_path: Path, captured, write_bib
) -> None:
    bib = write_bib(tmp_path / "paper")
    caches = tmp_path / "caches"

    result = runner.invoke(app, ["verify", str(bib), "--cache-dir", str(caches)])

    assert result.exit_code == 0, result.output
    assert captured["fallback_cache"] == caches / "openalex.jsonl"
    assert f"Fallback: {caches / 'openalex.jsonl'} (0 entries)" in result.output


def test_verify_no_fallback_flag_pins_one_file(
    tmp_path: Path, captured, write_bib
) -> None:
    bib = write_bib(tmp_path / "paper")
    args = ["verify", str(bib), "--cache-dir", str(tmp_path), "--no-fallback"]

    result = runner.invoke(app, args)

    assert result.exit_code == 0, result.output
    assert captured["fallback_cache"] is None
    assert "Fallback:" not in result.output


def test_verify_out_at_the_cache_root_does_not_layer_a_file_over_itself(
    tmp_path: Path, captured, write_bib
) -> None:
    bib = write_bib(tmp_path / "paper")
    caches = tmp_path / "caches"

    result = runner.invoke(
        app, ["verify", str(bib), "--out", str(caches), "--cache-dir", str(caches)]
    )

    assert result.exit_code == 0, result.output
    assert captured["cache_path"] == caches / "openalex.jsonl"
    assert captured["fallback_cache"] is None


def test_verify_fallback_hit_makes_no_request_and_writes_only_the_run(
    tmp_path: Path, monkeypatch
) -> None:
    from citefinder.cache import JsonlCache

    caches = tmp_path / "caches"
    shared = JsonlCache(caches / "openalex.jsonl")
    shared.put("https://api.openalex.org/works/doi:10.1/dead", None)
    before = shared.path.read_bytes()
    bib = tmp_path / "paper" / "refs.bib"
    bib.parent.mkdir()
    bib.write_text("@article{k1,\n  title = {A Paper},\n  doi = {10.1/dead},\n}\n")

    def no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("verify reached the network")

    monkeypatch.setattr("requests.Session.get", no_network)
    result = runner.invoke(app, ["verify", str(bib), "--cache-dir", str(caches)])

    assert result.exit_code == 0, result.output
    assert "(1 entries pre-loaded)" in result.output
    assert "(1 entries)" in result.output
    assert "[hit]" in result.output
    assert "0 network call(s), 1 cache hit(s)" in result.output
    assert shared.path.read_bytes() == before
    assert not (caches / "paper" / "openalex" / "openalex.jsonl").exists()
    # No run cache was written, so none is announced.
    assert "results.json\n" in result.output
    assert "Lookups cached in" not in result.output


def test_verify_counts_lookups_not_entries(tmp_path: Path, monkeypatch) -> None:
    """A DataCite DOI Crossref never has makes no lookup: neither a call nor a hit."""
    from citefinder.cache import JsonlCache

    caches = tmp_path / "caches"
    shared = JsonlCache(caches / "crossref.jsonl")
    shared.put("https://api.crossref.org/works/10.1/dead", None)
    bib = tmp_path / "paper" / "refs.bib"
    bib.parent.mkdir()
    bib.write_text(
        "@article{k1,\n  title = {A Paper},\n  doi = {10.1/dead},\n}\n"
        "@article{k2,\n  title = {B Paper},\n  doi = {10.48550/arXiv.2401.1},\n}\n"
    )

    def no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("verify reached the network")

    monkeypatch.setattr("requests.Session.get", no_network)
    args = ["verify", str(bib), "--cache-dir", str(caches), "--source", "crossref"]
    result = runner.invoke(app, args)

    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert "[hit]" in next(line for line in lines if " k1 " in line)
    assert "[n/a]" in next(line for line in lines if " k2 " in line)
    assert "0 network call(s), 1 cache hit(s)" in result.output


def test_verify_counts_exclude_the_rate_limit_snapshot(
    tmp_path: Path, monkeypatch, write_bib
) -> None:
    """A shared cache holding only quota bookkeeping reports `0 entries`."""
    from citefinder.cache import JsonlCache
    from citefinder.openalex import OpenAlexClient

    caches = tmp_path / "caches"
    key = OpenAlexClient.rate_limit_key
    assert key is not None
    JsonlCache(caches / "openalex.jsonl").put(key, {"headers": {}, "ts": 1.0})
    bib = write_bib(tmp_path / "paper")
    monkeypatch.setattr(
        "requests.Session.get", lambda *a, **k: (_ for _ in ()).throw(OSError("off"))
    )

    result = runner.invoke(app, ["verify", str(bib), "--cache-dir", str(caches)])

    assert "(0 entries pre-loaded)" in result.output
    assert f"Fallback: {caches / 'openalex.jsonl'} (0 entries)" in result.output


def test_verify_counts_not_indexed_in_its_own_bucket(tmp_path: Path, captured) -> None:
    bib = tmp_path / "refs.bib"
    bib.write_text(
        "@article{a, title = {A}, year = {2024}, doi = {10.48550/arXiv.1}}\n"
        "@article{b, title = {B}, year = {2024}, doi = {10.1/missing}}\n"
    )
    out = tmp_path / "out"
    args = ["verify", str(bib), "--source", "crossref", "--out", str(out)]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    # Every entry lands in exactly one bucket, so the totals add up.
    assert "Final counts" in result.output
    final = result.output.split("Final counts — ")[1].splitlines()[0]
    assert sorted(final.split(", ")) == ["doi-not-found: 1", "not-indexed: 1"]
    results = json.loads((out / "results.json").read_text())["results"]
    assert [r["status"] for r in results] == ["not-indexed", "doi-not-found"]
