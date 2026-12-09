"""ROR (Research Organization Registry) affiliation matching, with caching.

`RorClient.match_affiliation` sends an organization name, or a whole
affiliation string ("Dept. of X, University of Y, City, Country"), to the v2
API's `?affiliation=` matcher. It returns the ranked candidates with the
evidence: ROR id, name, website, country, `score`, the `matching_type`,
whether ROR marked one `chosen`, and the Wikidata QID ROR records.

A name match is not identity: a candidate whose name equals the query can
still be another organization. Only ROR's own `chosen` flag picks one; the
rest are candidates to read.

Rate limit: anonymous requests are paced at one per `ROR_MIN_INTERVAL`
seconds (ROR allows 50 in five minutes). A client id, free from ROR, raises
the limit; pass `client_id` or set `ROR_CLIENT_ID`. It travels in a header,
so it never reaches a cache key.

Docs: https://ror.readme.io/docs/api-affiliation
"""

from __future__ import annotations

import os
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
)
from citefinder.cache import JsonlCache, LayeredCache

ROR_BASE = "https://api.ror.org/v2/organizations"
CLIENT_ID_ENV_VAR = "ROR_CLIENT_ID"

# 50 requests in five minutes anonymously; 2,000 with a client id.
ROR_MIN_INTERVAL = 6.0
ROR_CLIENT_MIN_INTERVAL = 0.2

__all__ = [
    "CLIENT_ID_ENV_VAR",
    "ROR_BASE",
    "ROR_CLIENT_MIN_INTERVAL",
    "ROR_MIN_INTERVAL",
    "RorCandidate",
    "RorClient",
    "ror_candidate",
]

# A v2 response as the API's JSON decodes, cut by `_trim_page`.
RorPage = dict[str, Any]


@dataclass
class RorCandidate:
    """One affiliation match, with the evidence for reading it."""

    ror_id: str | None = None  # `https://ror.org/...`
    name: str | None = None  # the `ror_display` name
    website: str | None = None
    domains: list[str] = field(default_factory=list)
    country: str | None = None
    country_code: str | None = None
    score: float | None = None
    chosen: bool = False
    matching_type: str | None = None  # PHRASE, COMMON TERMS, FUZZY, ...
    substring: str | None = None  # the part of the query that matched
    status: str | None = None  # active, inactive, withdrawn
    types: list[str] = field(default_factory=list)
    aliases: list[str] = field(default_factory=list)  # other names and acronyms
    wikidata: str | None = None  # the QID ROR records for it

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _display_name(names: list[Any]) -> str | None:
    """The `ror_display` name; v2 lists names as `{value, types, lang}`."""
    for name in names:
        if isinstance(name, dict) and "ror_display" in (name.get("types") or []):
            return name.get("value")
    return None


def _website(links: list[Any]) -> str | None:
    for link in links:
        if isinstance(link, dict) and link.get("type") == "website":
            return link.get("value")
    return None


def _wikidata(external_ids: list[Any]) -> str | None:
    """The preferred (else first) Wikidata QID among ROR's external ids."""
    for ext in external_ids:
        if isinstance(ext, dict) and ext.get("type") == "wikidata":
            every = ext.get("all") or []
            return ext.get("preferred") or (every[0] if every else None)
    return None


def ror_candidate(item: dict[str, Any]) -> RorCandidate:
    """Project one `items[]` entry of an affiliation response."""
    org = item.get("organization") or {}
    names = org.get("names") or []
    display = _display_name(names)
    aliases = [
        value
        for name in names
        if isinstance(name, dict)
        and isinstance(value := name.get("value"), str)
        and value != display
    ]
    locations = org.get("locations") or []
    geo = (locations[0].get("geonames_details") or {}) if locations else {}
    score = item.get("score")
    return RorCandidate(
        ror_id=org.get("id"),
        name=display,
        website=_website(org.get("links") or []),
        domains=list(org.get("domains") or []),
        country=geo.get("country_name"),
        country_code=geo.get("country_code"),
        score=float(score) if isinstance(score, (int, float)) else None,
        chosen=item.get("chosen") is True,
        matching_type=item.get("matching_type"),
        substring=item.get("substring"),
        status=org.get("status"),
        types=list(org.get("types") or []),
        aliases=list(dict.fromkeys(aliases)),
        wikidata=_wikidata(org.get("external_ids") or []),
    )


_ORG_KEYS = ("id", "names", "links", "domains", "status", "types")


def _trim_page(page: RorPage) -> RorPage:
    """An affiliation response cut to what `ror_candidate` reads.

    A whole organization record carries relationships, every external id,
    and admin dates; a page of them runs to tens of kilobytes. Of the
    external ids only Wikidata's is kept, and of the locations only the
    first one's country.
    """
    items = []
    for item in page.get("items") or []:
        org = item.get("organization") or {}
        slim = {k: org[k] for k in _ORG_KEYS if k in org}
        slim["external_ids"] = [
            ext
            for ext in org.get("external_ids") or []
            if isinstance(ext, dict) and ext.get("type") == "wikidata"
        ]
        slim["locations"] = [
            {
                "geonames_details": {
                    key: geo[key]
                    for key in ("country_name", "country_code")
                    if key in (geo := loc.get("geonames_details") or {})
                }
            }
            for loc in (org.get("locations") or [])[:1]
            if isinstance(loc, dict)
        ]
        kept = ("score", "chosen", "matching_type", "substring")
        items.append({**{k: item[k] for k in kept if k in item}, "organization": slim})
    return {"number_of_results": page.get("number_of_results"), "items": items}


class RorClient(CachedJsonClient):
    """ROR affiliation matching, paced for the anonymous limit by default.

    `client_id` (or `ROR_CLIENT_ID`) is sent as the `Client-Id` header and,
    unless `min_interval` is given, shortens the pacing to
    `ROR_CLIENT_MIN_INTERVAL`. No `mailto` is sent.
    """

    def __init__(
        self,
        cache: JsonlCache | LayeredCache | None = None,
        cache_path: str | Path | None = None,
        client_id: str | None = None,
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
        self.client_id = client_id or os.environ.get(CLIENT_ID_ENV_VAR) or None
        if min_interval is None:
            min_interval = (
                ROR_CLIENT_MIN_INTERVAL if self.client_id else ROR_MIN_INTERVAL
            )
        super().__init__(
            cache=cache,
            cache_path=cache_path,
            mailto=None,
            user_agent=user_agent,
            timeout=timeout,
            max_retries=max_retries,
            backoff_base=backoff_base,
            max_wait=max_wait,
            min_interval=min_interval,
            sleep=sleep,
            monotonic=monotonic,
            clock=clock,
            fallback_cache=fallback_cache,
        )
        if self.client_id:
            self.session.headers["Client-Id"] = self.client_id

    @staticmethod
    def affiliation_url(name: str) -> str:
        """The request URL (and cache key) for an affiliation match."""
        query = " ".join(name.split())
        return f"{ROR_BASE}?{urlencode({'affiliation': query})}"

    def affiliation_page(self, name: str, *, refresh: bool = False) -> RorPage:
        """ROR's affiliation response for `name`, trimmed; `{}` for a blank name.

        Whitespace is collapsed first, so spacing variants share one entry.
        """
        if not name.split():
            return {}
        url = self.affiliation_url(name)
        return self._get(url, refresh=refresh, trim=_trim_page) or {}

    def match_affiliation(
        self, name: str, *, refresh: bool = False
    ) -> list[RorCandidate]:
        """The candidates ROR matches to `name`, in its rank order."""
        items = self.affiliation_page(name, refresh=refresh).get("items") or []
        return [ror_candidate(item) for item in items if isinstance(item, dict)]
