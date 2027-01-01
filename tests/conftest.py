"""Shared pytest fixtures."""

from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
import requests
from requests.structures import CaseInsensitiveDict

from citefinder.client import CrossrefClient
from citefinder.openalex import OpenAlexClient


@pytest.fixture(autouse=True)
def _sandbox_home(tmp_path: Path, monkeypatch) -> None:
    """Point `~` at a temporary directory for every test.

    The default cache directory and the shared fallback are under `~/.cache`;
    no test may read or write the real one.
    """
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


@pytest.fixture
def mock_response():
    """Factory for fake `requests.Response` objects."""

    def _make(
        status: int,
        payload: dict | None = None,
        headers: dict[str, str] | None = None,
    ) -> MagicMock:
        response = MagicMock()
        response.status_code = status
        # Real `requests` headers are case-insensitive.
        response.headers = CaseInsensitiveDict(headers or {})
        response.json.return_value = payload
        response.raise_for_status = MagicMock()
        if status >= 400:
            # Mirror `requests`: 4xx/5xx raise, carrying the response.
            response.raise_for_status.side_effect = requests.HTTPError(
                f"{status} error", response=response
            )
        return response

    return _make


@pytest.fixture
def captured(monkeypatch) -> dict[str, Any]:
    """Swap both CLI clients for a stub that records its constructor kwargs.

    The stub subclasses both real clients to pass `Source.search`'s `isinstance` check.
    """
    seen: dict[str, Any] = {}

    class FakeClient(OpenAlexClient, CrossrefClient):
        def __init__(self, **kwargs: Any) -> None:  # no session, no cache
            seen.update(kwargs)
            self.cache = None
            self.retries = 0
            # `verify`'s summary reads this counter.
            self.network_calls = 0

        def lookup_doi(  # pyrefly: ignore[missing-override-decorator]
            self, doi: str
        ) -> Any:
            # A DOI ending in `/missing` plays the 404 so not-found paths run.
            return None if doi.endswith("/missing") else {"id": doi}

        def lookup_author(  # pyrefly: ignore[missing-override-decorator]
            self, author_id: str
        ) -> Any:
            # An ID ending in `404` plays the profile OpenAlex no longer has.
            if author_id.endswith("404"):
                return None
            return {
                "id": "https://openalex.org/A1",
                "orcid": None,
                "display_name": "Jané Smith",
                "display_name_alternatives": ["J. Smith", "Jané Smith"],
                "works_count": 12,
                "cited_by_count": 340,
                "last_known_institutions": [{"display_name": "Example University"}],
            }

        def search_title(  # pyrefly: ignore[missing-override-decorator]
            self, title: str, rows: int = 3
        ) -> list[Any]:
            return []

        def search_bibliographic(  # pyrefly: ignore[missing-override-decorator]
            self, query: str, rows: int = 3
        ) -> list[Any]:
            return []

    monkeypatch.setattr("citefinder.cli.OpenAlexClient", FakeClient)
    monkeypatch.setattr("citefinder.cli.CrossrefClient", FakeClient)
    return seen


@pytest.fixture
def captured_books(monkeypatch) -> dict[str, Any]:
    """Swap the book clients for stubs serving the fixture records offline.

    Records each constructor's kwargs under the client's source name.
    """
    from citefinder.loc import LocClient
    from citefinder.openlibrary import OpenLibraryClient
    from tests import book_fixtures as fx

    seen: dict[str, Any] = {}

    class FakeOpenLibrary(OpenLibraryClient):
        def __init__(self, **kwargs: Any) -> None:
            seen["openlibrary"] = kwargs
            self.cache = None
            self.retries = 0
            self.network_calls = 0
            self.contact = kwargs.get("mailto")

        def lookup_isbn(  # pyrefly: ignore[missing-override-decorator]
            self, isbn: str
        ) -> Any:
            self.network_calls += 1
            return dict(fx.EDITION) if isbn == fx.ISBN else None

        def lookup_author(  # pyrefly: ignore[missing-override-decorator]
            self, key: str
        ) -> Any:
            return dict(fx.AUTHOR)

        def search(  # pyrefly: ignore[missing-override-decorator]
            self, title: str, author: str | None = None, rows: int = 3
        ) -> list[Any]:
            return list(fx.SEARCH_PAGE["docs"])

    class FakeLoc(LocClient):
        def __init__(self, **kwargs: Any) -> None:
            seen["loc"] = kwargs
            self.cache = None
            self.retries = 0
            self.network_calls = 0

        def lookup_lccn(  # pyrefly: ignore[missing-override-decorator]
            self, lccn: str
        ) -> Any:
            from citefinder.loc import parse_marcxml

            self.network_calls += 1
            return parse_marcxml(fx.MARCXML) if lccn == fx.LCCN else None

        def lookup_isbn(  # pyrefly: ignore[missing-override-decorator]
            self, isbn: str
        ) -> Any:
            self.network_calls += 1
            return None

    monkeypatch.setattr("citefinder.cli.OpenLibraryClient", FakeOpenLibrary)
    monkeypatch.setattr("citefinder.cli.LocClient", FakeLoc)
    return seen


CONFIG_ENV = (
    "CITEFINDER_CACHE_DIR",
    "OPENALEX_API_KEY",
    "OPENALEX_MAILTO",
    "OPENALEX_MAX_RETRIES",
    "OPENALEX_MIN_INTERVAL",
    "CROSSREF_MAILTO",
    "CROSSREF_MAX_RETRIES",
    "CROSSREF_MIN_INTERVAL",
    "OPENLIBRARY_MAILTO",
    "OPENLIBRARY_MAX_RETRIES",
    "OPENLIBRARY_MIN_INTERVAL",
    "LOC_MAX_RETRIES",
    "LOC_MIN_INTERVAL",
    "ORCID_MAX_RETRIES",
    "ORCID_MIN_INTERVAL",
    "ROR_CLIENT_ID",
    "ROR_MAX_RETRIES",
    "ROR_MIN_INTERVAL",
    "WIKIDATA_MAX_RETRIES",
    "WIKIDATA_MIN_INTERVAL",
    "PMC_MAX_RETRIES",
    "PMC_MIN_INTERVAL",
)


@pytest.fixture
def config_env(tmp_path: Path, monkeypatch) -> None:
    """Give CLI tests an empty config env, user config dir, and a sandboxed cwd.

    `delenv` records the absent state so monkeypatch removes whatever a test loads.
    """
    for name in CONFIG_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("citefinder.cli._config_sources", {})


@pytest.fixture
def write_bib() -> Callable[..., Path]:
    """Write a one-entry bib with no DOI, so `verify` searches; returns the path."""

    def _write(directory: Path, name: str = "refs.bib") -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        bib = directory / name
        bib.write_text("@article{k1,\n  title = {A Paper},\n  year = {2020},\n}\n")
        return bib

    return _write
