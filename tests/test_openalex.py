"""Tests for the OpenAlex client and helpers (HTTP mocked)."""

from dataclasses import asdict
from pathlib import Path
from typing import Literal, cast
from unittest.mock import MagicMock

import pytest

from citefinder._base import _strip_mailto
from citefinder.adapters import openalex_to_author_work
from citefinder.cache import JsonlCache
from citefinder.models import CacheRow, OpenAlexLocation, OpenAlexWork
from citefinder.openalex import (
    OALocation,
    OpenAlexClient,
    _trim_author_work,
    author_path,
    cached_author_ids,
    datacite_note,
    datacite_registrar,
    is_arxiv_doi,
    normalize_title_query,
    oa_locations,
    reconstruct_abstract,
)


@pytest.fixture
def setup(tmp_path: Path) -> tuple[OpenAlexClient, MagicMock]:
    cache = JsonlCache(tmp_path / "cache.jsonl")
    client = OpenAlexClient(cache=cache, mailto="test@example.com")
    session = MagicMock()
    client.session = session  # type: ignore[assignment]
    return client, session


def test_lookup_doi_returns_work(
    setup: tuple[OpenAlexClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    session.get.return_value = mock_response(
        200,
        {"id": "W123", "display_name": "A Paper", "doi": "https://doi.org/10.1/test"},
    )
    result = client.lookup_doi("10.1/test")
    assert result == {
        "id": "W123",
        "display_name": "A Paper",
        "doi": "https://doi.org/10.1/test",
    }


def test_lookup_doi_encodes_url_structural_characters(
    setup: tuple[OpenAlexClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    session.get.return_value = mock_response(200, {"display_name": "X"})
    client.lookup_doi("10.1/a#b?c")
    called_url = session.get.call_args[0][0]
    assert called_url.startswith("https://api.openalex.org/works/doi:10.1/a%23b%3Fc?")
    client.lookup_doi("10.1/a#b?c")
    assert session.get.call_count == 1


def test_lookup_doi_uses_cache_on_repeat(
    setup: tuple[OpenAlexClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    session.get.return_value = mock_response(200, {"display_name": "A Paper"})
    client.lookup_doi("10.1/test")
    client.lookup_doi("10.1/test")
    assert session.get.call_count == 1


def test_search_returns_results(
    setup: tuple[OpenAlexClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    session.get.return_value = mock_response(
        200,
        {"results": [{"id": "W1"}, {"id": "W2"}]},
    )
    items = client.search("hate speech", rows=2)
    assert [i["id"] for i in items] == ["W1", "W2"]
    called_url = session.get.call_args[0][0]
    assert "search=hate+speech" in called_url
    assert "per-page=2" in called_url


def test_search_title_uses_title_search_filter(
    setup: tuple[OpenAlexClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    session.get.return_value = mock_response(200, {"results": [{"id": "W1"}]})
    client.search_title("Backstabber's Knife Collection", rows=2)
    called_url = session.get.call_args[0][0]
    assert "filter=title.search:" in called_url
    assert "per-page=2" in called_url


def test_search_title_remaps_apostrophe_to_curly(
    setup: tuple[OpenAlexClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    session.get.return_value = mock_response(200, {"results": []})
    client.search_title("Backstabber's Knife Collection")
    called_url = session.get.call_args[0][0]
    # U+2019 is %E2%80%99 in URL-encoded form
    assert "%E2%80%99" in called_url
    assert "Backstabber%27s" not in called_url  # straight apostrophe gone


def test_search_title_strips_reserved_filter_chars(
    setup: tuple[OpenAlexClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    session.get.return_value = mock_response(200, {"results": []})
    client.search_title("Title: with, all|reserved!chars?")
    called_url = session.get.call_args[0][0]
    # Title value should be free of the reserved chars (encoded or raw).
    _, _, value = called_url.partition("filter=title.search:")
    value = value.split("&", 1)[0]
    for ch in (":", ",", "|", "!", "?", "%2C", "%3A", "%7C", "%21", "%3F"):
        assert ch not in value


def test_search_title_empty_returns_empty(
    setup: tuple[OpenAlexClient, MagicMock],
) -> None:
    client, session = setup
    assert client.search_title("") == []
    assert client.search_title(",,,!!?") == []
    assert session.get.call_count == 0


def test_search_title_404_returns_empty(
    setup: tuple[OpenAlexClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    session.get.return_value = mock_response(404)
    assert client.search_title("Some Title") == []


def test_normalize_title_query() -> None:
    assert normalize_title_query("Backstabber's") == "Backstabber’s"
    assert normalize_title_query("a, b: c|d!e?") == "a b c d e"
    assert normalize_title_query("  spaced   out  ") == "spaced out"
    assert normalize_title_query("") == ""


def test_polite_pool_mailto_added_to_url(
    setup: tuple[OpenAlexClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    session.get.return_value = mock_response(200, {"display_name": "X"})
    client.lookup_doi("10.1/test")
    called_url = session.get.call_args[0][0]
    assert "mailto=test%40example.com" in called_url


def test_reconstruct_abstract_orders_by_position() -> None:
    work = {
        "abstract_inverted_index": {
            "Hello": [0],
            "world": [1, 3],
            "cruel": [2],
        }
    }
    assert reconstruct_abstract(work) == "Hello world cruel world"


def test_reconstruct_abstract_missing_returns_none() -> None:
    assert reconstruct_abstract({}) is None
    assert reconstruct_abstract({"abstract_inverted_index": None}) is None
    assert reconstruct_abstract({"abstract_inverted_index": {}}) is None


def test_strip_mailto_preserves_other_params() -> None:
    url = "https://api.openalex.org/works?search=foo&per-page=3&mailto=x@y.com"
    assert _strip_mailto(url) == "https://api.openalex.org/works?search=foo&per-page=3"


def test_strip_mailto_alone_leaves_no_dangling_query() -> None:
    # The shape of every `lookup_doi` request: mailto is the only param.
    url = "https://api.crossref.org/works/10.1/test?mailto=x@example.com"
    assert _strip_mailto(url) == "https://api.crossref.org/works/10.1/test"


def test_strip_mailto_no_query_passthrough() -> None:
    url = "https://api.openalex.org/works/doi:10.1/test"
    assert _strip_mailto(url) == url


def test_datacite_registrar_maps_known_prefixes() -> None:
    assert datacite_registrar("10.48550/arXiv.2410.21554") == "arXiv"
    assert datacite_registrar("10.48550/ARXIV.2410.21554") == "arXiv"
    assert datacite_registrar("10.5281/zenodo.123") == "Zenodo"
    assert datacite_registrar("10.5281/Zenodo.123") == "Zenodo"
    assert datacite_registrar("10.1126/science.aap9559") is None
    assert datacite_registrar("10.48550") is None  # a prefix alone is no DOI
    assert datacite_registrar("") is None


def test_datacite_note_names_the_registrar() -> None:
    assert (
        datacite_note("Zenodo") == "Zenodo DOI registered with DataCite, not Crossref"
    )


def test_is_arxiv_doi() -> None:
    assert is_arxiv_doi("10.48550/arXiv.2410.21554")
    assert is_arxiv_doi("10.48550/arxiv.2410.21554")  # case-insensitive
    assert not is_arxiv_doi("10.1126/science.aap9559")
    assert not is_arxiv_doi("10.1145/3442188.3445922")


def test_api_key_sets_authorization_header() -> None:
    client = OpenAlexClient(api_key="test-key-123")
    assert client.session.headers.get("Authorization") == "Bearer test-key-123"


def test_api_key_falls_back_to_env_var(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENALEX_API_KEY", "env-key-456")
    client = OpenAlexClient()
    assert client.api_key == "env-key-456"
    assert client.session.headers.get("Authorization") == "Bearer env-key-456"


def test_api_key_explicit_overrides_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENALEX_API_KEY", "env-key")
    client = OpenAlexClient(api_key="explicit-key")
    assert client.api_key == "explicit-key"
    assert client.session.headers.get("Authorization") == "Bearer explicit-key"


def test_no_api_key_no_authorization_header(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENALEX_API_KEY", raising=False)
    client = OpenAlexClient()
    assert client.api_key is None
    assert "Authorization" not in client.session.headers


def test_api_key_not_in_url(tmp_path: Path, mock_response) -> None:
    """API key should never end up in the URL (only in headers)."""
    cache = JsonlCache(tmp_path / "cache.jsonl")
    client = OpenAlexClient(cache=cache, api_key="secret-key", mailto="x@y.com")
    client.session = MagicMock()  # type: ignore[assignment]
    client.session.headers = {"Authorization": "Bearer secret-key"}
    client.session.get.return_value = mock_response(200, {"display_name": "X"})
    client.lookup_doi("10.1/test")
    called_url = client.session.get.call_args[0][0]
    assert "secret-key" not in called_url
    assert "api_key" not in called_url


# --- author profiles ---------------------------------------------------------

AUTHOR_ID = "A5000000001"
AUTHOR_URL = f"https://openalex.org/{AUTHOR_ID}"
ORCID = "0000-0002-1825-0097"
PROFILE = {"id": AUTHOR_URL, "display_name": "Jané Doe"}


@pytest.mark.parametrize(
    ("identifier", "path"),
    [
        (AUTHOR_ID, AUTHOR_ID),
        ("a5000000001", AUTHOR_ID),
        (f" {AUTHOR_URL} ", AUTHOR_ID),
        (f"https://api.openalex.org/authors/{AUTHOR_ID}", AUTHOR_ID),
        (ORCID, f"orcid:{ORCID}"),
        (f"https://orcid.org/{ORCID}", f"orcid:{ORCID}"),
        (f"orcid:{ORCID}", f"orcid:{ORCID}"),
        ("0000-0002-1694-233x", "orcid:0000-0002-1694-233X"),
    ],
)
def test_author_path_normalizes_every_accepted_form(identifier: str, path: str) -> None:
    assert author_path(identifier) == path


@pytest.mark.parametrize(
    "identifier",
    [
        "",
        "Jane Doe",
        "W2741809807",
        "0000-0002-1825",
        f"{AUTHOR_ID}/x",
        # Digits of another script (Arabic-Indic) are not an ID's digits.
        "A١٢",
        "0000-٠٠٠٠-0000-0000",
    ],
)
def test_author_path_rejects_anything_else(identifier: str) -> None:
    with pytest.raises(ValueError, match="not an OpenAlex author ID or ORCID"):
        author_path(identifier)


def test_lookup_author_shares_one_entry_across_id_forms(
    setup: tuple[OpenAlexClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    session.get.return_value = mock_response(200, PROFILE)
    assert client.lookup_author(AUTHOR_ID) == PROFILE
    assert client.lookup_author(AUTHOR_URL) == PROFILE
    assert client.lookup_author(AUTHOR_ID.lower()) == PROFILE
    assert session.get.call_count == 1
    called_url = session.get.call_args[0][0]
    assert called_url.startswith(f"https://api.openalex.org/authors/{AUTHOR_ID}?")
    assert client.cache is not None
    assert f"https://api.openalex.org/authors/{AUTHOR_ID}" in client.cache


def test_lookup_author_by_orcid_also_caches_the_profile_under_its_id(
    setup: tuple[OpenAlexClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    session.get.return_value = mock_response(200, PROFILE)
    assert client.lookup_author(f"https://orcid.org/{ORCID}") == PROFILE
    called_url = session.get.call_args[0][0]
    assert called_url.startswith(f"https://api.openalex.org/authors/orcid:{ORCID}?")
    # The bare ORCID and the profile's own ID are both cache hits now.
    assert client.lookup_author(ORCID) == PROFILE
    assert client.lookup_author(AUTHOR_ID) == PROFILE
    assert session.get.call_count == 1


def test_lookup_author_by_orcid_replaces_a_404_cached_for_the_id(
    setup: tuple[OpenAlexClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    session.get.return_value = mock_response(404)
    assert client.lookup_author(AUTHOR_ID) is None
    session.get.return_value = mock_response(200, PROFILE)
    assert client.lookup_author(ORCID) == PROFILE
    assert client.lookup_author(AUTHOR_ID) == PROFILE
    assert session.get.call_count == 2


def test_lookup_author_by_orcid_tolerates_a_record_without_an_id(
    setup: tuple[OpenAlexClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    session.get.return_value = mock_response(200, {"display_name": "Jané Doe"})
    assert client.lookup_author(ORCID) == {"display_name": "Jané Doe"}
    assert client.cache is not None
    assert len(client.cache) == 1


def test_lookup_author_by_orcid_works_without_a_cache(mock_response) -> None:
    client = OpenAlexClient()
    client.session = MagicMock()  # type: ignore[assignment]
    client.session.get.return_value = mock_response(200, PROFILE)
    assert client.lookup_author(ORCID) == PROFILE


def test_lookup_author_caches_a_404(
    setup: tuple[OpenAlexClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    session.get.return_value = mock_response(404)
    assert client.lookup_author(AUTHOR_ID) is None
    assert client.lookup_author(ORCID) is None
    assert client.lookup_author(AUTHOR_URL) is None
    assert client.lookup_author(ORCID) is None
    assert session.get.call_count == 2


def test_lookup_author_rejects_a_bad_identifier_without_a_request(
    setup: tuple[OpenAlexClient, MagicMock],
) -> None:
    client, session = setup
    with pytest.raises(ValueError):
        client.lookup_author("Jane Doe")
    session.get.assert_not_called()


def test_cached_author_ids_reads_doi_lookups_in_first_seen_order() -> None:
    def authorship(author: object) -> dict:
        return {"author": author, "raw_author_name": "X"}

    one, two = "https://openalex.org/A1", "https://openalex.org/A2"
    rows: list[CacheRow] = [
        {
            "key": "https://api.openalex.org/works/doi:10.1/a",
            "value": {
                "authorships": [authorship({"id": two}), authorship({"id": one})]
            },
            "ts": 0.0,
        },
        {
            "key": "https://api.openalex.org/works/doi:10.1/b",
            # A repeat, an unlinked authorship, and stubs with no author ID.
            "value": {
                "authorships": [
                    authorship({"id": one}),
                    {"raw_author_name": "Unlinked Author"},
                    authorship({"display_name": "No Id"}),
                    authorship({"id": "https://openalex.org/W1"}),
                ]
            },
            "ts": 0.0,
        },
        # Skipped: a search page, a cached 404, a profile, another source.
        {
            "key": "https://api.openalex.org/works?filter=title.search:x",
            "value": {"results": [{"authorships": [authorship({"id": "A9"})]}]},
            "ts": 0.0,
        },
        {"key": "https://api.openalex.org/works/doi:10.1/c", "value": None, "ts": 0.0},
        {
            "key": "https://api.openalex.org/authors/A7",
            "value": {"id": "A7"},
            "ts": 0.0,
        },
        {
            "key": "https://api.crossref.org/works/10.1/a",
            "value": {"message": {"authorships": [authorship({"id": "A8"})]}},
            "ts": 0.0,
        },
    ]
    assert cached_author_ids(rows) == [two, one]


# --- author search and works lists ---------------------------------------------


def test_author_search_page_selects_the_summary_fields(
    setup: tuple[OpenAlexClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    page = {"meta": {"count": 7}, "results": [PROFILE]}
    session.get.return_value = mock_response(200, page)

    assert client.author_search_page("  Jane   Doe ", rows=50) == page
    called_url = session.get.call_args[0][0]
    assert called_url.startswith(
        "https://api.openalex.org/authors?search=Jane+Doe&per-page=50&select=id%2Corcid"
    )
    assert "last_known_institutions" in called_url
    # The same name, however it is spaced, is one cache entry.
    assert client.search_authors("Jane Doe", rows=50) == [PROFILE]
    assert session.get.call_count == 1


def test_author_search_page_refresh_replaces_the_cached_page(
    setup: tuple[OpenAlexClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    old, new = {"results": []}, {"results": [PROFILE]}
    session.get.side_effect = [mock_response(200, old), mock_response(200, new)]

    assert client.search_authors("Jane Doe") == []
    assert client.author_search_page("Jane Doe", refresh=True) == new
    assert client.search_authors("Jane Doe") == [PROFILE]
    assert session.get.call_count == 2
    # A fresh client replays the log and sees the newer row.
    assert isinstance(client.cache, JsonlCache)
    reopened = OpenAlexClient(cache=JsonlCache(client.cache.path))
    reopened.session = session  # type: ignore[assignment]
    assert reopened.search_authors("Jane Doe") == [PROFILE]
    assert session.get.call_count == 2


def test_author_search_skips_a_blank_name_and_survives_a_404(
    setup: tuple[OpenAlexClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    assert client.search_authors("   ") == []
    session.get.assert_not_called()
    session.get.return_value = mock_response(404)
    assert client.author_search_page("Jane Doe") == {}
    assert client.search_authors("Jane Doe") == []


FULL_WORK = {
    "id": "https://openalex.org/W1",
    "doi": "https://doi.org/10.1/a",
    "display_name": "A Paper",
    "publication_year": 2020,
    "type": "article",
    "authorships": [
        {
            "author_position": "first",
            "author": {"id": AUTHOR_URL, "display_name": "Jané Doe", "orcid": None},
            "raw_author_name": "Doe, J.",
            "institutions": [{"id": "https://openalex.org/I1", "display_name": "U"}],
            "raw_affiliation_strings": ["Dept. of Things, U, Somewhere"],
            "countries": ["US"],
        },
        # An authorship OpenAlex could not link to a profile.
        {"raw_author_name": "Unlinked Author"},
    ],
    "primary_location": {
        "landing_page_url": "https://example.org/a",
        "source": {"id": "https://openalex.org/S1", "display_name": "Journal"},
    },
    "primary_topic": {
        "id": "https://openalex.org/T1",
        "display_name": "Topic",
        "field": {"id": "https://openalex.org/fields/17", "display_name": "Field"},
    },
}
TRIMMED_WORK = {
    "id": "https://openalex.org/W1",
    "doi": "https://doi.org/10.1/a",
    "display_name": "A Paper",
    "publication_year": 2020,
    "type": "article",
    "authorships": [
        {
            "author": {"id": AUTHOR_URL, "display_name": "Jané Doe"},
            "institutions": [{"display_name": "U"}],
            "raw_author_name": "Doe, J.",
        },
        {"author": {}, "institutions": [], "raw_author_name": "Unlinked Author"},
    ],
    "primary_location": {"source": {"display_name": "Journal"}},
    "primary_topic": {"field": {"display_name": "Field"}},
}


def test_a_trimmed_work_reads_the_same_as_the_whole_one() -> None:
    # The trimmer and the adapter each list a work's fields by hand. A field
    # the adapter reads and the trimmer drops would be missing from the cache.
    work = cast(OpenAlexWork, FULL_WORK)
    whole = openalex_to_author_work(work)
    assert openalex_to_author_work(_trim_author_work(work)) == whole
    # The fixture fills every field, so one added to `AuthorWork` fails here
    # until the fixture carries it, and then above until the trimmer keeps it.
    assert all(value not in (None, []) for value in asdict(whole).values())
    assert all(asdict(whole.authors[0]).values())


def test_author_works_page_caches_the_trimmed_page(
    setup: tuple[OpenAlexClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    # A work with no DOI, venue, or topic keeps only what it has.
    bare = {"id": "https://openalex.org/W2", "doi": None, "primary_location": None}
    session.get.return_value = mock_response(
        200, {"meta": {"count": 2}, "results": [FULL_WORK, bare]}
    )
    trimmed = {
        "meta": {"count": 2},
        "results": [TRIMMED_WORK, {"id": "https://openalex.org/W2", "authorships": []}],
    }

    assert client.author_works_page(AUTHOR_URL) == trimmed
    called_url = session.get.call_args[0][0]
    assert called_url.startswith(
        f"https://api.openalex.org/works?filter=author.id:{AUTHOR_ID}"
        "&select=id,doi,display_name,publication_year,type,authorships,"
        "primary_location,primary_topic&per-page=200&page=1"
    )
    # Every form of the ID shares the entry, and the cache holds the trimmed page.
    assert client.author_works(AUTHOR_ID.lower()) == trimmed["results"]
    assert session.get.call_count == 1
    assert client.cache is not None
    key = _strip_mailto(called_url)
    assert client.cache.get(key) == trimmed


def test_author_works_page_pages_and_refreshes(
    setup: tuple[OpenAlexClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    session.get.return_value = mock_response(200, {"results": []})
    client.author_works_page(AUTHOR_ID, rows=50, page=3)
    assert "&per-page=50&page=3" in session.get.call_args[0][0]
    client.author_works_page(AUTHOR_ID, rows=50, page=3)
    assert session.get.call_count == 1
    client.author_works_page(AUTHOR_ID, rows=50, page=3, refresh=True)
    assert session.get.call_count == 2


def test_author_works_rejects_an_orcid_and_survives_a_404(
    setup: tuple[OpenAlexClient, MagicMock],
    mock_response,
) -> None:
    client, session = setup
    with pytest.raises(ValueError, match="not an OpenAlex author ID"):
        client.author_works(ORCID)
    with pytest.raises(ValueError, match="not an OpenAlex author ID or ORCID"):
        client.author_works_page("Jane Doe")
    session.get.assert_not_called()
    session.get.return_value = mock_response(404)
    assert client.author_works_page(AUTHOR_ID) == {}
    assert client.author_works(AUTHOR_ID) == []


# --- oa_locations -----------------------------------------------------------

_REPO: OpenAlexLocation = {
    "is_oa": True,
    "version": "acceptedVersion",
    "license": "cc-by",
    "pdf_url": "https://repo.example.org/1.pdf",
    "landing_page_url": "https://repo.example.org/1",
    "source": {"display_name": "Example Repository"},
}
_CLOSED: OpenAlexLocation = {
    "is_oa": False,
    "version": "publishedVersion",
    "landing_page_url": "https://doi.org/10.5555/example.1",
}
_PREPRINT: OpenAlexLocation = {
    "is_oa": True,
    "version": "submittedVersion",
    "pdf_url": "https://preprints.example.org/1.pdf",
    "source": None,
}


def _urls(locations: list[OALocation]) -> list[str]:
    return [loc.url for loc in locations]


def test_oa_locations_orders_best_then_pdfs_then_landing_pages() -> None:
    work: OpenAlexWork = {
        "best_oa_location": _REPO,
        "locations": [_CLOSED, _REPO, _PREPRINT],
        "open_access": {"is_oa": True, "oa_url": "https://repo.example.org/1.pdf"},
    }
    found = oa_locations(work)
    assert found == [
        OALocation(
            url="https://repo.example.org/1.pdf",
            kind="pdf",
            version="acceptedVersion",
            license="cc-by",
            source="Example Repository",
        ),
        OALocation(
            url="https://repo.example.org/1",
            kind="landing",
            version="acceptedVersion",
            license="cc-by",
            source="Example Repository",
        ),
        OALocation(
            url="https://preprints.example.org/1.pdf",
            kind="pdf",
            version="submittedVersion",
            license=None,
            source=None,
        ),
    ]


def test_oa_locations_ranks_pdfs_first_then_by_version() -> None:
    def loc(n: int, version: str | None, *, pdf: bool) -> OpenAlexLocation:
        url = f"https://host{n}.example.org/{n}"
        made: OpenAlexLocation = {"is_oa": True, "version": version}
        if pdf:
            made["pdf_url"] = url + ".pdf"
        else:
            made["landing_page_url"] = url
        return made

    work: OpenAlexWork = {
        "locations": [
            loc(1, "submittedVersion", pdf=False),
            loc(2, None, pdf=True),
            loc(3, "acceptedVersion", pdf=True),
            loc(4, "publishedVersion", pdf=False),
            loc(5, "publishedVersion", pdf=True),
            loc(6, "somethingNew", pdf=True),
        ]
    }
    assert _urls(oa_locations(work)) == [
        "https://host5.example.org/5.pdf",
        "https://host3.example.org/3.pdf",
        "https://host2.example.org/2.pdf",
        "https://host6.example.org/6.pdf",
        "https://host4.example.org/4",
        "https://host1.example.org/1",
    ]


def test_oa_locations_takes_the_best_location_whatever_its_flag() -> None:
    best: OpenAlexLocation = {"pdf_url": "https://best.example.org/a.pdf"}
    assert _urls(oa_locations({"best_oa_location": best})) == [
        "https://best.example.org/a.pdf"
    ]


def test_oa_locations_skips_closed_locations() -> None:
    assert oa_locations({"locations": [_CLOSED]}) == []


@pytest.mark.parametrize(
    ("oa_url", "kind"),
    [
        ("https://other.example.org/files/2.PDF", "pdf"),
        ("https://other.example.org/view/2?format=pdf", "landing"),
    ],
)
def test_oa_locations_adds_oa_url_last_when_no_location_has_it(
    oa_url: str, kind: Literal["pdf", "landing"]
) -> None:
    work: OpenAlexWork = {
        "locations": [_PREPRINT],
        "open_access": {"is_oa": True, "oa_url": oa_url},
    }
    found = oa_locations(work)
    assert _urls(found) == ["https://preprints.example.org/1.pdf", oa_url]
    assert found[-1] == OALocation(
        url=oa_url, kind=kind, version=None, license=None, source=None
    )


def test_oa_locations_removes_duplicate_urls() -> None:
    same: OpenAlexLocation = {
        "is_oa": True,
        "pdf_url": "https://dup.example.org/x.pdf",
        "landing_page_url": "https://dup.example.org/x.pdf",
    }
    work: OpenAlexWork = {"locations": [same, same]}
    found = oa_locations(work)
    assert _urls(found) == ["https://dup.example.org/x.pdf"]
    assert found[0].kind == "pdf"


@pytest.mark.parametrize(
    "work",
    [
        {},
        {"best_oa_location": None, "locations": [], "open_access": {}},
        {"locations": None, "open_access": None},
        {"open_access": {"is_oa": False, "oa_url": None}},
        {"locations": [{"is_oa": True, "pdf_url": None, "landing_page_url": ""}]},
    ],
)
def test_oa_locations_is_empty_without_usable_fields(work: OpenAlexWork) -> None:
    assert oa_locations(work) == []


def test_oa_locations_reads_a_malformed_oa_url_without_raising() -> None:
    work: OpenAlexWork = {"open_access": {"is_oa": True, "oa_url": "http://[bad/x.pdf"}}
    assert oa_locations(work) == [
        OALocation(
            url="http://[bad/x.pdf",
            kind="landing",
            version=None,
            license=None,
            source=None,
        )
    ]
