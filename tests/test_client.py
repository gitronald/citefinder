"""Tests for the Crossref client (HTTP mocked)."""

from pathlib import Path
from unittest.mock import MagicMock

import pytest
import requests

from citefinder.cache import JsonlCache
from citefinder.client import CrossrefClient
from citefinder.openalex import OpenAlexClient


@pytest.fixture
def setup(tmp_path: Path) -> tuple[CrossrefClient, MagicMock]:
    cache = JsonlCache(tmp_path / "cache.jsonl")
    # Unpaced: the default interval would sleep between uncached requests.
    client = CrossrefClient(cache=cache, min_interval=0)
    session = MagicMock()
    client.session = session  # type: ignore[assignment]
    return client, session


def test_lookup_doi_returns_message(
    setup: tuple[CrossrefClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    session.get.return_value = mock_response(
        200, {"message": {"title": ["A Paper"], "DOI": "10.1/test"}}
    )
    result = client.lookup_doi("10.1/test")
    assert result == {"title": ["A Paper"], "DOI": "10.1/test"}


def test_lookup_doi_encodes_url_structural_characters(
    setup: tuple[CrossrefClient, MagicMock],
    mock_response,
) -> None:
    # A raw `#` or `?` in the path would truncate the request; it must be encoded.
    client, session = setup
    session.get.return_value = mock_response(200, {"message": {"DOI": "10.1/a#b"}})
    client.lookup_doi("10.1/a#b?c%d")
    called_url = session.get.call_args[0][0]
    assert called_url == "https://api.crossref.org/works/10.1/a%23b%3Fc%25d"
    prepared = requests.Request("GET", called_url).prepare()
    assert prepared.path_url == "/works/10.1/a%23b%3Fc%25d"
    # The encoded URL is also the cache key, so a repeat is a hit.
    client.lookup_doi("10.1/a#b?c%d")
    assert session.get.call_count == 1


def test_lookup_doi_uses_cache_on_repeat(
    setup: tuple[CrossrefClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    session.get.return_value = mock_response(200, {"message": {"title": ["A Paper"]}})
    client.lookup_doi("10.1/test")
    client.lookup_doi("10.1/test")
    assert session.get.call_count == 1


def test_network_calls_counts_only_requests_that_miss_the_cache(
    setup: tuple[CrossrefClient, MagicMock],
    mock_response,
) -> None:
    """The request counter tracks actual requests, not cache growth."""
    client, session = setup
    session.get.return_value = mock_response(200, {"message": {"title": ["A"]}})
    assert client.network_calls == 0
    client.lookup_doi("10.1/one")
    assert client.network_calls == 1
    client.lookup_doi("10.1/one")  # cache hit: no request, no increment
    assert client.network_calls == 1
    client.lookup_doi("10.1/two")
    assert client.network_calls == 2
    assert session.get.call_count == client.network_calls


# The two below run on the base client's path, which every client shares.
BOTH_CLIENTS = pytest.mark.parametrize("make", [CrossrefClient, OpenAlexClient])


@BOTH_CLIENTS
def test_404_is_cached(
    make: type[CrossrefClient] | type[OpenAlexClient], tmp_path: Path, mock_response
) -> None:
    client = make(cache=JsonlCache(tmp_path / "cache.jsonl"), min_interval=0)
    session = MagicMock()
    client.session = session  # type: ignore[assignment]
    session.get.return_value = mock_response(404)
    assert client.lookup_doi("10.1/missing") is None
    assert client.lookup_doi("10.1/missing") is None
    assert session.get.call_count == 1


def test_search_bibliographic_returns_items(
    setup: tuple[CrossrefClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    session.get.return_value = mock_response(
        200,
        {"message": {"items": [{"DOI": "10.1/a"}, {"DOI": "10.1/b"}]}},
    )
    items = client.search_bibliographic("hate speech meta-analysis", rows=2)
    assert [i["DOI"] for i in items] == ["10.1/a", "10.1/b"]
    called_url = session.get.call_args[0][0]
    assert "query.bibliographic=hate+speech+meta-analysis" in called_url
    assert "rows=2" in called_url


def test_lookup_book_chapter_pads_numeric_chapter(
    setup: tuple[CrossrefClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    session.get.return_value = mock_response(200, {"message": {"title": ["Chapter 5"]}})
    client.lookup_book_chapter("10.1017/9781108890960", 5)
    called_url = session.get.call_args[0][0]
    assert called_url.endswith("10.1017/9781108890960.005")


def test_lookup_book_chapter_string_chapter_passthrough(
    setup: tuple[CrossrefClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    session.get.return_value = mock_response(
        200, {"message": {"title": ["Chapter Foo"]}}
    )
    client.lookup_book_chapter("10.1234/book", "ch1a")
    called_url = session.get.call_args[0][0]
    assert called_url.endswith("10.1234/book.ch1a")


def test_polite_pool_mailto_added_to_url(
    tmp_path: Path,
    mock_response,
) -> None:
    """Crossref polite pool: mailto appended as a query param on every request."""
    cache = JsonlCache(tmp_path / "cache.jsonl")
    client = CrossrefClient(cache=cache, mailto="x@example.com", min_interval=0)
    client.session = MagicMock()  # type: ignore[assignment]
    client.session.get.return_value = mock_response(200, {"message": {"title": ["X"]}})

    client.lookup_doi("10.1/test")
    doi_url = client.session.get.call_args[0][0]
    assert "mailto=x%40example.com" in doi_url
    assert doi_url.startswith("https://api.crossref.org/works/10.1/test?mailto=")

    client.search_bibliographic("hate speech", rows=2)
    search_url = client.session.get.call_args[0][0]
    assert "mailto=x%40example.com" in search_url
    # Existing query string already had ?, so mailto must be joined with &
    assert search_url.count("?") == 1


@BOTH_CLIENTS
def test_cache_key_strips_mailto(
    make: type[CrossrefClient] | type[OpenAlexClient], tmp_path: Path, mock_response
) -> None:
    """Cache should be unaffected by the mailto used on the request."""
    cache = JsonlCache(tmp_path / "cache.jsonl")

    client_a = make(cache=cache, mailto="a@example.com")
    client_a.session = MagicMock()  # type: ignore[assignment]
    client_a.session.get.return_value = mock_response(
        200, {"message": {"title": ["A"]}}
    )
    client_a.lookup_doi("10.1/test")

    client_b = make(cache=cache, mailto="b@example.com")
    client_b.session = MagicMock()  # type: ignore[assignment]
    client_b.lookup_doi("10.1/test")
    assert client_b.session.get.call_count == 0


def test_no_mailto_no_query_param(tmp_path: Path, mock_response) -> None:
    """No mailto → no `?mailto=` appended; URL unchanged."""
    cache = JsonlCache(tmp_path / "cache.jsonl")
    client = CrossrefClient(cache=cache)
    client.session = MagicMock()  # type: ignore[assignment]
    client.session.get.return_value = mock_response(200, {"message": {"title": ["X"]}})

    client.lookup_doi("10.1/test")
    called_url = client.session.get.call_args[0][0]
    assert "mailto" not in called_url
    assert called_url == "https://api.crossref.org/works/10.1/test"


def test_fallback_cache_hit_makes_no_request(tmp_path: Path, mock_response) -> None:
    shared = JsonlCache(tmp_path / "shared.jsonl")
    shared.put("https://api.crossref.org/works/10.1/old", {"message": {"DOI": "old"}})
    shared.put("https://api.crossref.org/works/10.1/dead", None)
    run = tmp_path / "run" / "crossref.jsonl"
    client = CrossrefClient(cache_path=run, fallback_cache=shared.path, min_interval=0)
    session = MagicMock()
    client.session = session  # type: ignore[assignment]

    assert client.lookup_doi("10.1/old") == {"DOI": "old"}
    assert client.lookup_doi("10.1/dead") is None
    assert session.get.call_count == 0
    assert client.network_calls == 0

    # A miss in both layers fetches, and lands in the per-run file only.
    session.get.return_value = mock_response(200, {"message": {"DOI": "new"}})
    client.lookup_doi("10.1/new")
    assert session.get.call_count == 1
    assert "https://api.crossref.org/works/10.1/new" in JsonlCache(run)
    assert "https://api.crossref.org/works/10.1/new" not in JsonlCache(shared.path)
