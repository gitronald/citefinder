"""Tests for the Wikidata client and `citefinder wikidata` (recorded responses)."""

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from typer.testing import CliRunner

from citefinder.cache import JsonlCache, source_for_key
from citefinder.cli import app
from citefinder.wikidata import (
    LABEL_PROPS,
    WIKIDATA_MIN_INTERVAL,
    WikidataCandidate,
    WikidataClient,
    WikidataError,
    entity_url,
    search_url,
)
from tests.org_fixtures import (
    WIKIDATA_COUNTRY,
    WIKIDATA_COUNTRY_URL,
    WIKIDATA_ITEMS,
    WIKIDATA_ITEMS_URL,
    WIKIDATA_QUERY,
    WIKIDATA_SEARCH,
    WIKIDATA_SEARCH_URL,
    item,
    statement,
)

runner = CliRunner()

RECORDED = {
    WIKIDATA_SEARCH_URL: WIKIDATA_SEARCH,
    WIKIDATA_ITEMS_URL: WIKIDATA_ITEMS,
    WIKIDATA_COUNTRY_URL: WIKIDATA_COUNTRY,
}


@pytest.fixture
def served(tmp_path: Path, mock_response) -> tuple[WikidataClient, list[str]]:
    """A client whose session serves `RECORDED`; returns it and the URLs asked."""
    client = WikidataClient(cache_path=tmp_path / "wikidata.jsonl", min_interval=0)
    asked: list[str] = []

    def get(url: str, timeout: float) -> MagicMock:
        asked.append(url)
        return mock_response(200, RECORDED[url])

    session = MagicMock()
    session.get.side_effect = get
    client.session = session  # type: ignore[assignment]
    return client, asked


def entity(qid: str, **claims: list[dict[str, Any]]) -> dict[str, Any]:
    return {"id": qid, "labels": {}, "descriptions": {}, "claims": claims}


def test_defaults_send_no_contact() -> None:
    client = WikidataClient()
    assert client.min_interval == WIKIDATA_MIN_INTERVAL
    assert client.mailto is None
    assert "citefinder/" in str(client.session.headers["User-Agent"])


def test_urls_match_the_recorded_requests() -> None:
    assert search_url(f" {WIKIDATA_QUERY} ", 2) == WIKIDATA_SEARCH_URL
    assert entity_url("Q41506|Q14647") == WIKIDATA_ITEMS_URL
    assert entity_url("Q30", LABEL_PROPS) == WIKIDATA_COUNTRY_URL


def test_lookup_reads_the_identifying_claims(
    served: tuple[WikidataClient, list[str]],
) -> None:
    client, asked = served
    candidates = client.lookup(WIKIDATA_QUERY, 2)
    assert asked == [WIKIDATA_SEARCH_URL, WIKIDATA_ITEMS_URL, WIKIDATA_COUNTRY_URL]
    assert candidates[0] == WikidataCandidate(
        qid="Q41506",
        url="https://www.wikidata.org/wiki/Q41506",
        label="Stanford University",
        description="private research university in Stanford, California, USA",
        match_type="label",
        match_text="Stanford University",
        website="https://stanford.edu",
        countries=["United States"],
        ror_id="https://ror.org/00f54p054",
    )
    # An alias hit is a candidate, not an answer.
    alias = candidates[1]
    assert (alias.label, alias.match_type) == ("Sun Microsystems", "alias")
    assert alias.match_text == "Stanford University Network"
    assert alias.ror_id is None


def test_a_second_lookup_is_served_from_the_cache(
    served: tuple[WikidataClient, list[str]],
) -> None:
    client, asked = served
    first = client.lookup(WIKIDATA_QUERY, 2)
    assert client.lookup(WIKIDATA_QUERY, 2) == first
    assert len(asked) == 3
    # Each item has its own key, so a batch that repeats one is a hit.
    assert client.entities(["Q14647"])["Q14647"] is not None
    assert len(asked) == 3
    assert source_for_key(entity_url("Q41506")) == "wikidata"


def test_refresh_asks_again(served: tuple[WikidataClient, list[str]]) -> None:
    client, asked = served
    client.lookup(WIKIDATA_QUERY, 2)
    client.lookup(WIKIDATA_QUERY, 2, refresh=True)
    # The country label is not refreshed: it is not part of the hit.
    assert len(asked) == 5


def test_a_blank_name_makes_no_request(
    served: tuple[WikidataClient, list[str]],
) -> None:
    client, asked = served
    assert client.lookup("  ") == []
    assert asked == []


def _client_answering(
    payload: dict[str, Any], mock_response, cache: JsonlCache | None = None
) -> tuple[WikidataClient, MagicMock]:
    client = WikidataClient(cache=cache, min_interval=0)
    session = MagicMock()
    session.get.return_value = mock_response(200, payload)
    client.session = session  # type: ignore[assignment]
    return client, session


def test_an_error_body_raises_and_is_not_cached(tmp_path: Path, mock_response) -> None:
    cache = JsonlCache(tmp_path / "w.jsonl")
    error = {"error": {"code": "badvalue", "info": "Unrecognized value"}}
    client, _ = _client_answering(error, mock_response, cache)
    with pytest.raises(WikidataError, match="Unrecognized value"):
        client.search(WIKIDATA_QUERY)
    with pytest.raises(WikidataError):
        client.entities(["Q1"])
    assert len(cache) == 0


def test_claims_are_read_by_rank(mock_response) -> None:
    claims = {
        "P856": [
            statement("https://old.example.org", "deprecated"),
            statement("https://example.org"),
            statement("https://www.example.org", "preferred"),
            {"mainsnak": {"snaktype": "novalue"}, "rank": "normal"},
        ],
        "P17": [statement(item("Q30")), statement("not an item")],
        "P6782": [statement({"not": "a string"})],
    }
    client, _ = _client_answering(
        {"entities": {"Q1": entity("Q1", **claims), "x": "not an entity"}},
        mock_response,
    )
    record = client.entities(["Q1"])["Q1"]
    assert record == {
        "label": None,
        "description": None,
        "websites": ["https://www.example.org", "https://example.org"],
        "countries": ["Q30"],
        "ror_ids": [],
    }


def test_labels_fall_back_to_mul_and_missing_items_are_none(mock_response) -> None:
    payload = {
        "entities": {
            "Q1": {
                "id": "Q1",
                "labels": {"mul": {"value": "Example Institute"}},
                "descriptions": {"de": {"value": "nur deutsch"}},
            },
            "Q2": {"id": "Q2", "missing": ""},
        }
    }
    client, _ = _client_answering(payload, mock_response)
    found = client.entities(["Q1", "Q2", "Q1"])
    assert found["Q1"] is not None and found["Q1"]["label"] == "Example Institute"
    assert found["Q1"]["description"] is None
    assert found["Q2"] is None


def test_a_merged_item_is_filed_under_the_id_asked_for(
    tmp_path: Path, mock_response
) -> None:
    cache = JsonlCache(tmp_path / "w.jsonl")
    payload = {"entities": {"Q9": {**entity("Q9"), "redirects": {"from": "Q8"}}}}
    client, _ = _client_answering(payload, mock_response, cache)
    assert set(client.entities(["Q8"])) == {"Q8"}
    assert entity_url("Q8") in cache


def test_more_than_fifty_ids_take_two_requests(mock_response) -> None:
    client, session = _client_answering({"entities": {}}, mock_response)
    client.entities([f"Q{n}" for n in range(1, 61)])
    assert session.get.call_count == 2
    assert client.network_calls == 2


def test_a_hit_whose_item_is_missing_is_dropped(mock_response, tmp_path: Path) -> None:
    cache = JsonlCache(tmp_path / "w.jsonl")
    cache.put(search_url("Example", 1), {"search": [{"id": "Q2", "match": {}}]})
    cache.put(entity_url("Q2"), None)
    client = WikidataClient(cache=cache)
    assert client.lookup("Example", 1) == []


def test_search_skips_malformed_hits(mock_response) -> None:
    payload = {"search": [{"id": "Q1"}, {"label": "no id"}, "junk"]}
    client, _ = _client_answering(payload, mock_response)
    assert client.search("Example") == [
        {
            "id": "Q1",
            "label": None,
            "description": None,
            "match": {"type": None, "text": None},
        }
    ]


def test_an_uncached_client_still_answers(mock_response) -> None:
    client, _ = _client_answering(WIKIDATA_COUNTRY, mock_response)
    assert client.entities(["Q30"], LABEL_PROPS)["Q30"] == {
        "label": "United States",
        "description": None,
        "websites": [],
        "countries": [],
        "ror_ids": [],
    }


# --- CLI ------------------------------------------------------------------------


@pytest.fixture
def cached(tmp_path: Path) -> Path:
    """A Wikidata cache holding the recorded lookup, trimmed as the client keeps it."""
    path = tmp_path / "c" / "wikidata.jsonl"
    client = WikidataClient(cache_path=path, min_interval=0)
    session = MagicMock()

    def get(url: str, timeout: float) -> MagicMock:
        response = MagicMock(status_code=200)
        response.json.return_value = RECORDED[url]
        return response

    session.get.side_effect = get
    client.session = session  # type: ignore[assignment]
    client.lookup(WIKIDATA_QUERY, 2)
    return path


@pytest.mark.usefixtures("config_env")
def test_cli_wikidata_prints_the_candidates(cached: Path) -> None:
    result = runner.invoke(
        app, ["wikidata", WIKIDATA_QUERY, "--rows", "2", "--cache", str(cached)]
    )
    assert result.exit_code == 0, result.output
    report = json.loads(result.output)
    assert report["query"] == WIKIDATA_QUERY
    assert [c["qid"] for c in report["candidates"]] == ["Q41506", "Q14647"]


@pytest.mark.usefixtures("config_env")
def test_cli_wikidata_with_no_hits_exits_one(tmp_path: Path) -> None:
    cache = tmp_path / "w.jsonl"
    JsonlCache(cache).put(search_url("Nowhere Institute", 5), {"search": []})
    result = runner.invoke(
        app, ["wikidata", "Nowhere Institute", "--cache", str(cache)]
    )
    assert result.exit_code == 1
    assert "no Wikidata match: Nowhere Institute" in result.output
