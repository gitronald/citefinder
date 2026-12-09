"""Wikidata organization lookups, with caching.

`WikidataClient.lookup` finds the items whose label or alias matches an
organization name and reads, for each, the claims that identify it: the
official website (P856), the country (P17), and the ROR id (P6782). ROR holds
research organizations; Wikidata holds many organizations ROR does not, and
its ROR id cross-checks a ROR match.

A lookup is three kinds of request, each cached by URL:

- `wbsearchentities`: label and alias search. Returns QIDs with a label, a
  description, and whether the hit was on the label or an alias.
- `wbgetentities` for the hits' labels, descriptions, and claims, cut to the
  three properties above. Each item is cached under its own one-id key, so a
  later lookup that repeats it is a cache hit.
- `wbgetentities` again for the countries' labels.

A label match is not identity: a short name can rank a town far above the
organization meant. Read the description and the country before taking a hit.

Wikimedia asks for a descriptive User-Agent, which the package's default is;
no contact address is sent. Requests are made one at a time.

Docs:
- https://www.wikidata.org/w/api.php?action=help&modules=wbsearchentities
- https://www.wikidata.org/w/api.php?action=help&modules=wbgetentities
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import requests

from citefinder._base import (
    DEFAULT_BACKOFF_BASE,
    DEFAULT_MAX_RETRIES,
    DEFAULT_MAX_WAIT,
    DEFAULT_TIMEOUT,
    CachedJsonClient,
)
from citefinder.cache import JsonlCache, LayeredCache

WIKIDATA_API = "https://www.wikidata.org/w/api.php"
WIKIDATA_MIN_INTERVAL = 0.5

# An organization is rarely the top hit for a short name, so search wider
# than a typeahead would.
SEARCH_LIMIT = 10
# The API takes at most 50 ids per `wbgetentities` call.
MAX_IDS = 50
# `mul` holds the language-independent labels many newer items carry in
# place of an English one.
LANGUAGES = ("en", "mul")

P_WEBSITE = "P856"
P_COUNTRY = "P17"
P_ROR = "P6782"

ITEM_PROPS = "labels|descriptions|claims"
LABEL_PROPS = "labels"

__all__ = [
    "LANGUAGES",
    "SEARCH_LIMIT",
    "WIKIDATA_API",
    "WIKIDATA_MIN_INTERVAL",
    "WikidataCandidate",
    "WikidataClient",
    "WikidataError",
]

# An item cut by `_trim_entity`: label, description, and the claims read.
Entity = dict[str, Any]


class WikidataError(requests.RequestException):
    """The API answered with an `error` body, which is never cached."""


@dataclass
class WikidataCandidate:
    """One search hit, with the claims that identify it."""

    qid: str
    url: str  # `https://www.wikidata.org/wiki/<qid>`
    label: str | None = None
    description: str | None = None
    match_type: str | None = None  # `label` or `alias`
    match_text: str | None = None  # the label or alias that matched
    website: str | None = None  # P856, best rank first
    countries: list[str] = field(default_factory=list)  # P17, as labels
    ror_id: str | None = None  # P6782, as a `https://ror.org/` URL

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _url(params: dict[str, str]) -> str:
    return f"{WIKIDATA_API}?{urlencode({**params, 'format': 'json'})}"


def search_url(name: str, limit: int = SEARCH_LIMIT) -> str:
    """The request URL (and cache key) of a `wbsearchentities` call."""
    params = {
        "action": "wbsearchentities",
        "search": " ".join(name.split()),
        "language": LANGUAGES[0],
        "type": "item",
        "limit": str(limit),
    }
    return _url(params)


def entity_url(ids: str, props: str = ITEM_PROPS) -> str:
    """The request URL of a `wbgetentities` call for `ids` (`|`-joined).

    For a single id it is that item's cache key.
    """
    params = {
        "action": "wbgetentities",
        "ids": ids,
        "props": props,
        "languages": "|".join(LANGUAGES),
    }
    return _url(params)


def _text(by_lang: Any) -> str | None:
    """The first of `LANGUAGES` present in a `{lang: {value}}` map."""
    if not isinstance(by_lang, dict):
        return None
    for lang in LANGUAGES:
        node = by_lang.get(lang)
        if isinstance(node, dict) and isinstance(node.get("value"), str):
            return node["value"]
    return None


def _values(claims: dict[str, Any], prop: str) -> list[Any]:
    """A property's values, preferred rank first; deprecated and no-value
    statements are dropped."""
    statements = [
        s
        for s in claims.get(prop) or []
        if isinstance(s, dict)
        and s.get("rank") != "deprecated"
        and (s.get("mainsnak") or {}).get("snaktype") == "value"
    ]
    statements.sort(key=lambda s: s.get("rank") != "preferred")
    return [s["mainsnak"].get("datavalue", {}).get("value") for s in statements]


def _trim_entity(entity: dict[str, Any]) -> Entity | None:
    """An item cut to what a candidate reads; `None` for a missing one."""
    if "missing" in entity:
        return None
    claims = entity.get("claims") or {}
    countries = [v.get("id") for v in _values(claims, P_COUNTRY) if isinstance(v, dict)]
    return {
        "label": _text(entity.get("labels")),
        "description": _text(entity.get("descriptions")),
        "websites": [v for v in _values(claims, P_WEBSITE) if isinstance(v, str)],
        "countries": [c for c in countries if isinstance(c, str)],
        "ror_ids": [v for v in _values(claims, P_ROR) if isinstance(v, str)],
    }


def _trim_search(page: dict[str, Any]) -> dict[str, Any]:
    """A search response cut to each hit's id, label, description, and match."""
    hits = []
    for hit in page.get("search") or []:
        if not isinstance(hit, dict) or not isinstance(hit.get("id"), str):
            continue
        match = hit.get("match") or {}
        hits.append(
            {
                "id": hit["id"],
                "label": hit.get("label"),
                "description": hit.get("description"),
                "match": {"type": match.get("type"), "text": match.get("text")},
            }
        )
    return {"search": hits}


def _chunks(items: list[str], size: int) -> Iterable[list[str]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


class WikidataClient(CachedJsonClient):
    """Wikidata entity search and fetch, one request at a time, cached."""

    def __init__(
        self,
        cache: JsonlCache | LayeredCache | None = None,
        cache_path: str | Path | None = None,
        user_agent: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_base: float = DEFAULT_BACKOFF_BASE,
        max_wait: float = DEFAULT_MAX_WAIT,
        min_interval: float = WIKIDATA_MIN_INTERVAL,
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
            min_interval=min_interval,
            sleep=sleep,
            monotonic=monotonic,
            clock=clock,
            fallback_cache=fallback_cache,
        )

    def _decode(  # pyrefly: ignore[missing-override-decorator]  (3.11 has no `override`)
        self, response: requests.Response
    ) -> Any:
        """JSON, or `WikidataError` for an `error` body, so it is never cached."""
        data = response.json()
        if isinstance(data, dict) and "error" in data:
            error = data["error"]
            info = error.get("info") if isinstance(error, dict) else error
            raise WikidataError(f"Wikidata API error: {info}")
        return data

    def search(
        self, name: str, limit: int = SEARCH_LIMIT, *, refresh: bool = False
    ) -> list[dict[str, Any]]:
        """`wbsearchentities` hits for `name`, in rank order; `[]` when blank.

        Each hit is `{id, label, description, match: {type, text}}`.
        """
        if not name.split():
            return []
        page = self._get(search_url(name, limit), refresh=refresh, trim=_trim_search)
        return (page or {}).get("search") or []

    def entities(
        self, qids: Iterable[str], props: str = ITEM_PROPS, *, refresh: bool = False
    ) -> dict[str, Entity | None]:
        """`{qid: trimmed item}` for `qids`; a missing item is `None`.

        Each item is cached under its own one-id key. The ids not cached go
        in as few requests as the API's 50-id cap allows. A merged item is
        followed to its target and filed under the id asked for.
        """
        out: dict[str, Entity | None] = {}
        wanted: list[str] = []
        for qid in dict.fromkeys(qids):
            key = entity_url(qid, props)
            if not refresh and self.cache is not None and key in self.cache:
                out[qid] = self.cache.get(key)
            else:
                wanted.append(qid)
        for chunk in _chunks(wanted, MAX_IDS):
            self.network_calls += 1
            response = self._fetch(
                self._request_url(entity_url("|".join(chunk), props))
            )
            response.raise_for_status()
            data = self._decode(response)
            for key, entity in (data.get("entities") or {}).items():
                if not isinstance(entity, dict):
                    continue
                qid = (entity.get("redirects") or {}).get("from", key)
                record = _trim_entity(entity)
                out[qid] = record
                if self.cache is not None:
                    self.cache.put(entity_url(qid, props), record)
        return out

    def lookup(
        self, name: str, limit: int = SEARCH_LIMIT, *, refresh: bool = False
    ) -> list[WikidataCandidate]:
        """Candidate items for an organization `name`, in search rank order.

        Each carries the first website and ROR id by rank (preferred before
        normal) and its countries' labels. With nothing cached that is the
        search, then one request per 50 items and one per 50 countries.
        """
        hits = self.search(name, limit, refresh=refresh)
        items = self.entities([hit["id"] for hit in hits], refresh=refresh)
        country_ids = [c for item in items.values() if item for c in item["countries"]]
        places = self.entities(country_ids, LABEL_PROPS)
        candidates: list[WikidataCandidate] = []
        for hit in hits:
            qid = hit["id"]
            item = items.get(qid)
            if item is None:
                continue
            ror = next(iter(item["ror_ids"]), None)
            match = hit.get("match") or {}
            candidates.append(
                WikidataCandidate(
                    qid=qid,
                    url=f"https://www.wikidata.org/wiki/{qid}",
                    label=item["label"] or hit.get("label"),
                    description=item["description"] or hit.get("description"),
                    match_type=match.get("type"),
                    match_text=match.get("text"),
                    website=next(iter(item["websites"]), None),
                    countries=[
                        (places.get(c) or {}).get("label") or c
                        for c in item["countries"]
                    ],
                    ror_id=f"https://ror.org/{ror}" if ror else None,
                )
            )
        return candidates
