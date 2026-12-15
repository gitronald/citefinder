"""World Bank Documents & Reports catalog search, with caching.

`WorldBankClient.search` sends title words (`qterm`) and a report number
(`repnb`) to the catalog's search API; `by_guid` and `by_url` find the one
document behind a `documents.worldbank.org/curated/en/<guid>/...` link, the
form a reference list usually carries. Each result is a `WbDocument`: title,
report number, type, date, series, authors, owning unit, DOIs, and links.

A title search returns candidates, not an answer: report titles repeat across
series, languages, and volumes, and near neighbours rank first. Only a guid
or a link identifies a document. The record is the bank's metadata, not the
title page, so it fills what a document is silent on (report number, series,
owning unit) and does not overrule the document where the two disagree.

The answer is unusual: documents come keyed by id inside an object, beside a
non-document `facets` key, and their lists come as numbered objects
(`{"0": {"author": ...}}`). `parse_wds` flattens it without the network.

No `fl` field list is sent: with one, the API leaves `authors` out even for a
document that has authors. The client trims each page to the fields it reads
before caching it, and an empty result is cached as `None`, like a 404.

Endpoint: https://search.worldbank.org/api/v3/wds (anonymous, no key).
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from citefinder._base import (
    DEFAULT_BACKOFF_BASE,
    DEFAULT_MAX_RETRIES,
    DEFAULT_MAX_WAIT,
    DEFAULT_TIMEOUT,
    CachedJsonClient,
    _strip_mailto,
)
from citefinder.cache import JsonlCache, LayeredCache

WDS_BASE = "https://search.worldbank.org/api/v3/wds"

# The API publishes no rate limit; one request a second is a conservative
# pace for an anonymous caller.
WORLDBANK_MIN_INTERVAL = 1.0

__all__ = [
    "WDS_BASE",
    "WORLDBANK_MIN_INTERVAL",
    "NotCachedError",
    "WbDocument",
    "WorldBankClient",
    "guid_from",
    "parse_wds",
    "wb_document",
]

# A search answer as the API's JSON decodes, cut by `_trim_page`.
WdsPage = dict[str, Any]

# The fields `wb_document` reads; the rest of a record is dropped before caching.
_FIELDS = (
    "id",
    "guid",
    "display_title",
    "docna",
    "repnb",
    "docdt",
    "docty",
    "majdocty",
    "colti",
    "authors",
    "dois",
    "owner",
    "url",
    "pdfurl",
    "txturl",
    "volnb",
    "totvolnb",
    "lang",
    "abstracts",
    "keywd",
    "disclosure_date",
)

# The guid in a curated link: `documents.worldbank.org/curated/en/<guid>/...`,
# also under `documents1.` and without the language segment.
_CURATED_GUID = re.compile(r"/curated/(?:[a-z]{2}/)?(\d{6,})(?:[/?#]|$)", re.IGNORECASE)
_BARE_GUID = re.compile(r"\d{6,}")


class NotCachedError(LookupError):
    """An offline lookup whose request is not in the cache."""


@dataclass
class WbDocument:
    """One catalog record, flattened to what a reference needs."""

    id: str | None = None
    guid: str | None = None  # the number in the curated link
    title: str | None = None  # `display_title`
    other_titles: list[str] = field(default_factory=list)  # `docna`, when it differs
    report_number: str | None = None  # `repnb`
    date: str | None = None  # `docdt` as an ISO date
    doc_type: str | None = None  # `docty`: Policy Research Working Paper, ...
    major_type: str | None = None  # `majdocty`: Publications & Research, ...
    series: str | None = None  # `colti` before the `|`
    series_number: str | None = None  # `colti` after it, `no.` dropped
    authors: list[str] = field(default_factory=list)  # `Family, Given`, as given
    owner: str | None = None  # the owning unit; a corporate author is the caller's call
    dois: list[str] = field(default_factory=list)
    url: str | None = None
    pdfurl: str | None = None
    txturl: str | None = None
    volume: str | None = None
    total_volumes: str | None = None
    language: str | None = None
    abstract: str | None = None
    keywords: list[str] = field(default_factory=list)
    disclosure_date: str | None = None  # ISO date

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _text(value: Any) -> str | None:
    """`value` stripped, or `None` for a non-string or a blank one."""
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return None


def _numbered(value: Any, key: str) -> list[str]:
    """A numbered-object list (`{"0": {key: ...}, ...}`) as its strings, in order.

    A plain list, a bare string, or entries that are strings themselves are
    taken as they come; blanks and duplicates are dropped.
    """
    if isinstance(value, dict):
        numbered = [k for k in value if isinstance(k, str) and k.isdigit()]
        if numbered:
            entries: list[Any] = [value[k] for k in sorted(numbered, key=int)]
        else:
            entries = [value]
    elif isinstance(value, list):
        entries = value
    else:
        entries = [value]
    out: list[str] = []
    for entry in entries:
        text = _text(entry.get(key) if isinstance(entry, dict) else entry)
        if text is not None and text not in out:
            out.append(text)
    return out


def _iso_date(value: Any) -> str | None:
    """`2019-06-01T04:00:00Z` as `2019-06-01`; anything else `None`."""
    text = _text(value)
    if text is None or not re.match(r"\d{4}-\d{2}-\d{2}", text):
        return None
    return text[:10]


def _series(value: Any) -> tuple[str | None, str | None]:
    """`colti` split on its first `|`: `Policy Research working paper|no. WPS
    9852` is (`Policy Research working paper`, `WPS 9852`)."""
    text = _text(value)
    if text is None:
        return None, None
    name, _, number = text.partition("|")
    number = re.sub(r"^no\.?\s*", "", number.strip(), flags=re.IGNORECASE)
    return name.strip() or None, number or None


def _dois(value: Any) -> list[str]:
    """`dois` as a list; the API sends one as a string, several split on `;`/`,`."""
    out: list[str] = []
    for item in _numbered(value, "doi"):
        for doi in re.split(r"[;,\s]+", item):
            if doi and doi not in out:
                out.append(doi)
    return out


def _abstract(value: Any) -> str | None:
    """The abstract, unwrapped from `{"cdata!": ...}`."""
    if isinstance(value, dict):
        value = value.get("cdata!")
    return _text(value)


def wb_document(record: dict[str, Any]) -> WbDocument:
    """Project one catalog record."""
    title = _text(record.get("display_title"))
    names = _numbered(record.get("docna"), "docna")
    if title is None and names:
        title = names[0]
    series, series_number = _series(record.get("colti"))
    return WbDocument(
        id=_text(record.get("id")),
        guid=_text(record.get("guid")),
        title=title,
        other_titles=[name for name in names if name != title],
        report_number=_text(record.get("repnb")),
        date=_iso_date(record.get("docdt")),
        doc_type=_text(record.get("docty")),
        major_type=_text(record.get("majdocty")),
        series=series,
        series_number=series_number,
        authors=_numbered(record.get("authors"), "author"),
        owner=_text(record.get("owner")),
        dois=_dois(record.get("dois")),
        url=_text(record.get("url")),
        pdfurl=_text(record.get("pdfurl")),
        txturl=_text(record.get("txturl")),
        volume=_text(record.get("volnb")),
        total_volumes=_text(record.get("totvolnb")),
        language=_text(record.get("lang")),
        abstract=_abstract(record.get("abstracts")),
        keywords=_numbered(record.get("keywd"), "keywd"),
        disclosure_date=_iso_date(record.get("disclosure_date")),
    )


def _records(page: Any) -> list[dict[str, Any]]:
    """The document records in a decoded answer, in the API's rank order.

    `documents` is an object keyed by id with a `facets` key beside them; a
    list is accepted too.
    """
    if not isinstance(page, dict):
        return []
    documents = page.get("documents")
    if isinstance(documents, dict):
        values = [v for k, v in documents.items() if k != "facets"]
    elif isinstance(documents, list):
        values = documents
    else:
        return []
    return [v for v in values if isinstance(v, dict)]


def parse_wds(page: Any) -> list[WbDocument]:
    """The documents in a decoded search answer, in rank order."""
    return [wb_document(record) for record in _records(page)]


def _trim_page(page: Any) -> WdsPage | None:
    """An answer cut to the fields `wb_document` reads; `None` when it holds none.

    A record carries topics, regions, and a long keyword list besides; the
    `None` caches an empty result the way a 404 is cached.
    """
    records = _records(page)
    if not records:
        return None
    documents = {
        f"D{record.get('id', i)}": {k: record[k] for k in _FIELDS if k in record}
        for i, record in enumerate(records)
    }
    return {
        "rows": page.get("rows"),
        "os": page.get("os"),
        "total": page.get("total"),
        "documents": documents,
    }


def guid_from(value: str) -> str | None:
    """The guid in a curated link, or `value` itself when it is a bare guid."""
    text = value.strip()
    if _BARE_GUID.fullmatch(text):
        return text
    match = _CURATED_GUID.search(text)
    return match.group(1) if match else None


def _report_key(report: str) -> str:
    """A report number as the `repnb` filter matches it.

    Whitespace is dropped: `WPS 9852`, as references often write it, finds
    nothing, while `WPS9852` (the catalog's form) and `wps9852` find it.
    """
    return "".join(report.split())


class WorldBankClient(CachedJsonClient):
    """The Documents & Reports search API, anonymous and paced.

    No contact is sent; the API asks for none. `min_interval` defaults to
    `WORLDBANK_MIN_INTERVAL`.
    """

    def __init__(
        self,
        cache: JsonlCache | LayeredCache | None = None,
        cache_path: str | Path | None = None,
        user_agent: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_base: float = DEFAULT_BACKOFF_BASE,
        max_wait: float = DEFAULT_MAX_WAIT,
        min_interval: float | None = None,
        *,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        clock: Callable[[], float] = time.time,
        fallback_cache: str | Path | None = None,
    ) -> None:
        super().__init__(
            cache=cache,
            cache_path=cache_path,
            mailto=None,
            user_agent=user_agent,
            timeout=timeout,
            max_retries=max_retries,
            backoff_base=backoff_base,
            max_wait=max_wait,
            min_interval=WORLDBANK_MIN_INTERVAL
            if min_interval is None
            else min_interval,
            sleep=sleep,
            monotonic=monotonic,
            clock=clock,
            fallback_cache=fallback_cache,
        )

    @staticmethod
    def search_url(
        terms: str | None = None,
        report: str | None = None,
        rows: int = 10,
        offset: int = 0,
        *,
        guid: str | None = None,
    ) -> str:
        """The request URL (and cache key) for a search, in a fixed order."""
        params: dict[str, str | int] = {"format": "json"}
        if terms and terms.split():
            params["qterm"] = " ".join(terms.split())
        if report and report.split():
            params["repnb"] = _report_key(report)
        if guid:
            params["guid"] = guid
        params["rows"] = rows
        if offset:
            params["os"] = offset
        return f"{WDS_BASE}?{urlencode(params)}"

    def _page(self, url: str, *, refresh: bool, offline: bool) -> WdsPage | None:
        if offline:
            key = _strip_mailto(url)  # the key `_get` stores under
            if self.cache is None or key not in self.cache:
                raise NotCachedError(url)
            self.cache_hits += 1
            return self.cache.get(key)
        return self._get(url, refresh=refresh, trim=_trim_page)

    def search_page(
        self,
        terms: str | None = None,
        report: str | None = None,
        rows: int = 10,
        offset: int = 0,
        *,
        refresh: bool = False,
        offline: bool = False,
    ) -> WdsPage:
        """The trimmed answer for a search; `{}` when nothing matched.

        `terms` goes to `qterm` and `report` to the `repnb` filter; at least
        one is required (`ValueError`). `offline` answers from the cache only
        and raises `NotCachedError` on a miss.
        """
        if not (terms and terms.split()) and not (report and report.split()):
            raise ValueError("give search terms, a report number, or both")
        if rows < 1:
            raise ValueError(f"rows must be at least 1, got {rows}")
        url = self.search_url(terms, report, rows, offset)
        return self._page(url, refresh=refresh, offline=offline) or {}

    def search(
        self,
        terms: str | None = None,
        report: str | None = None,
        rows: int = 10,
        offset: int = 0,
        *,
        refresh: bool = False,
        offline: bool = False,
    ) -> list[WbDocument]:
        """The documents matching `terms` and `report`, in the API's rank order.

        Candidates, not an answer: see the module docstring.
        """
        page = self.search_page(
            terms, report, rows, offset, refresh=refresh, offline=offline
        )
        return parse_wds(page)

    def by_guid(
        self, guid: str, *, refresh: bool = False, offline: bool = False
    ) -> WbDocument | None:
        """The document whose guid is `guid`, or `None` when the catalog has none.

        A curated link is accepted in place of a bare guid. `ValueError` when
        `guid` is neither.
        """
        found = guid_from(guid)
        if found is None:
            raise ValueError(f"not a World Bank document guid or link: {guid!r}")
        url = self.search_url(guid=found, rows=1)
        page = self._page(url, refresh=refresh, offline=offline)
        return next((doc for doc in parse_wds(page) if doc.guid == found), None)

    def by_url(
        self, url: str, *, refresh: bool = False, offline: bool = False
    ) -> WbDocument | None:
        """The document a `documents.worldbank.org/curated/...` link points to.

        Read by the guid in the link, so the landing page, the PDF, and the
        text file all find the same record. `ValueError` for a link with no
        guid in it.
        """
        found = _CURATED_GUID.search(url)
        if found is None:
            raise ValueError(f"no World Bank document guid in {url!r}")
        return self.by_guid(found.group(1), refresh=refresh, offline=offline)
