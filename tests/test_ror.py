"""Tests for the ROR client and `citefinder ror` (HTTP mocked)."""

import copy
import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
import requests
from typer.testing import CliRunner

from citefinder.cache import JsonlCache, source_for_key
from citefinder.cli import app
from citefinder.ror import (
    ROR_CLIENT_MIN_INTERVAL,
    ROR_MIN_INTERVAL,
    RorCandidate,
    RorClient,
    ror_candidate,
)
from tests.org_fixtures import ROR_PAGE, ROR_QUERY, ROR_URL

runner = CliRunner()


def raw_page() -> dict[str, Any]:
    """The fixture page with the bulk a live response carries besides."""
    page = copy.deepcopy(ROR_PAGE)
    for item in page["items"]:
        org = item["organization"]
        org["admin"] = {"created": {"date": "2018-11-14"}}
        org["relationships"] = [{"type": "child", "id": "https://ror.org/x"}]
        org["external_ids"].append({"all": ["grid.1"], "type": "grid"})
        # Only the first location's country is read; the place and any
        # further location are bulk.
        org["locations"][0]["geonames_details"].update(
            {"name": "Sampletown", "lat": 1.5, "lng": 2.5}
        )
        org["locations"].append(
            {"geonames_details": {"country_code": "ZZ", "country_name": "Elsewhere"}}
        )
        org["locations"].append("not a location")
    return page


@pytest.fixture
def client(tmp_path: Path, monkeypatch) -> tuple[RorClient, MagicMock]:
    monkeypatch.delenv("ROR_CLIENT_ID", raising=False)
    ror = RorClient(cache=JsonlCache(tmp_path / "ror.jsonl"), min_interval=0)
    session = MagicMock()
    ror.session = session  # type: ignore[assignment]
    return ror, session


def test_anonymous_client_is_paced_for_the_anonymous_limit(monkeypatch) -> None:
    monkeypatch.delenv("ROR_CLIENT_ID", raising=False)
    ror = RorClient()
    assert ror.client_id is None
    assert ror.min_interval == ROR_MIN_INTERVAL
    assert "Client-Id" not in ror.session.headers
    assert ror.mailto is None


def test_a_client_id_goes_in_a_header_and_lifts_the_pacing(monkeypatch) -> None:
    monkeypatch.setenv("ROR_CLIENT_ID", "from-env")
    ror = RorClient()
    assert ror.session.headers["Client-Id"] == "from-env"
    assert ror.min_interval == ROR_CLIENT_MIN_INTERVAL
    assert RorClient(client_id="given", min_interval=1.5).min_interval == 1.5
    assert RorClient(client_id="given").session.headers["Client-Id"] == "given"


def test_match_affiliation_reads_the_candidates(
    client: tuple[RorClient, MagicMock], mock_response
) -> None:
    ror, session = client
    session.get.return_value = mock_response(200, raw_page())
    candidates = ror.match_affiliation(f"  {ROR_QUERY}\n")
    assert session.get.call_args.args[0] == ROR_URL
    top = candidates[0]
    assert top == RorCandidate(
        ror_id="https://ror.org/00f54p054",
        name="Stanford University",
        website="https://www.stanford.edu",
        domains=["stanford.edu"],
        country="United States",
        country_code="US",
        score=1.0,
        chosen=True,
        matching_type="SINGLE SEARCH",
        substring="Stanford University",
        status="active",
        types=["education", "funder"],
        aliases=["Leland Stanford Junior University", "SU", "Universidad Stanford"],
        wikidata="Q41506",
    )
    assert [c.chosen for c in candidates] == [True, False]
    assert candidates[1].wikidata == "Q7276931"


def test_the_cached_page_is_trimmed_and_reused(
    client: tuple[RorClient, MagicMock], mock_response, tmp_path: Path
) -> None:
    ror, session = client
    session.get.return_value = mock_response(200, raw_page())
    ror.match_affiliation(ROR_QUERY)
    ror.match_affiliation(ROR_QUERY)
    assert session.get.call_count == 1
    stored = JsonlCache(tmp_path / "ror.jsonl").get(ROR_URL)
    assert stored is not None
    org = stored["items"][0]["organization"]
    assert "admin" not in org and "relationships" not in org
    assert [e["type"] for e in org["external_ids"]] == ["wikidata"]
    assert stored == ROR_PAGE


def test_a_blank_name_makes_no_request(
    client: tuple[RorClient, MagicMock],
) -> None:
    ror, session = client
    assert ror.match_affiliation("   ") == []
    session.get.assert_not_called()


def test_ror_keys_route_to_their_own_source() -> None:
    assert source_for_key(ROR_URL) == "ror"


def test_ror_candidate_tolerates_a_sparse_item() -> None:
    assert ror_candidate({"organization": {"names": ["odd"], "links": ["odd"]}}) == (
        RorCandidate()
    )
    sparse = {"score": "high", "organization": {"external_ids": [{"type": "wikidata"}]}}
    assert ror_candidate(sparse).score is None
    assert ror_candidate(sparse).wikidata is None
    ids = [{"type": "grid", "all": ["grid.1"]}, {"type": "wikidata", "all": ["Q1"]}]
    every = {"organization": {"external_ids": ids}}
    assert ror_candidate(every).wikidata == "Q1"


# --- CLI ------------------------------------------------------------------------


@pytest.mark.usefixtures("config_env")
def test_cli_ror_prints_the_candidates_from_the_cache(tmp_path: Path) -> None:
    JsonlCache(tmp_path / "c" / "ror.jsonl").put(ROR_URL, ROR_PAGE)
    result = runner.invoke(app, ["ror", ROR_QUERY, "--cache-dir", "c", "--rows", "1"])
    assert result.exit_code == 0, result.output
    report = json.loads(result.output)
    assert report["query"] == ROR_QUERY
    assert report["chosen"] == "https://ror.org/00f54p054"
    assert [c["name"] for c in report["candidates"]] == ["Stanford University"]


@pytest.mark.usefixtures("config_env")
def test_cli_ror_with_no_candidates_exits_one(tmp_path: Path) -> None:
    cache = tmp_path / "ror.jsonl"
    url = "https://api.ror.org/v2/organizations?affiliation=Nowhere+Institute"
    JsonlCache(cache).put(url, {"number_of_results": 0, "items": []})
    result = runner.invoke(app, ["ror", "Nowhere Institute", "--cache", str(cache)])
    assert result.exit_code == 1
    assert "no ROR match: Nowhere Institute" in result.output


@pytest.mark.usefixtures("config_env")
def test_cli_ror_passes_the_client_id_and_reports_errors(
    tmp_path: Path, monkeypatch
) -> None:
    seen: dict[str, Any] = {}

    class FakeRor(RorClient):
        def __init__(self, **kwargs: Any) -> None:
            seen.update(kwargs)
            super().__init__(**kwargs)

        def match_affiliation(  # pyrefly: ignore[missing-override-decorator]
            self, name: str, *, refresh: bool = False
        ) -> list[RorCandidate]:
            raise requests.ConnectionError("offline in tests")

    monkeypatch.setattr("citefinder.cli.RorClient", FakeRor)
    monkeypatch.setenv("ROR_CLIENT_ID", "abc")
    result = runner.invoke(app, ["ror", ROR_QUERY, "--cache-dir", "c"])
    assert result.exit_code == 1
    assert "Error: offline in tests" in result.output
    assert seen["client_id"] == "abc"
    assert seen["cache_path"] == tmp_path / "c" / "ror.jsonl"
