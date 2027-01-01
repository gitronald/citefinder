"""Typed shapes for the raw source records the package handles.

These are `TypedDict`s, not parsers: a record stays a plain dict. The model is
deliberately incomplete:

- Every key is optional (`total=False`). The percentage after a key is the
  share of surveyed records that carried it; a record missing any key must not
  crash a consumer.
- A key whose value was sometimes JSON `null` is typed `X | None`.
- As a guideline, keys on fewer than about 5% of surveyed records are left
  out unless a consumer reads them; a few rarer ones are declared.
- Add a key when a consumer starts reading it, when drift shows it on most
  records, or a nested class when a consumer reaches inside a dict-valued
  field.

`undeclared_keys` and `cache_drift` report what real records carry that the
model does not; `citefinder drift <cache.jsonl>` prints the report for a cache
file.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from functools import cache
from typing import (
    Any,
    Literal,
    Required,
    TypedDict,
    get_args,
    get_type_hints,
    is_typeddict,
)
from urllib.parse import urlsplit

__all__ = [
    "CacheRow",
    "CrossrefAuthor",
    "CrossrefDate",
    "CrossrefEnvelope",
    "CrossrefEvent",
    "CrossrefFunder",
    "CrossrefJournalIssue",
    "CrossrefLicense",
    "CrossrefReference",
    "CrossrefSearchMessage",
    "CrossrefWork",
    "CrossrefWorkType",
    "OpenAlexAffiliation",
    "OpenAlexAuthor",
    "OpenAlexAuthorIds",
    "OpenAlexAuthorProfile",
    "OpenAlexAuthorSearchPage",
    "OpenAlexAuthorship",
    "OpenAlexBiblio",
    "OpenAlexIds",
    "OpenAlexInstitution",
    "OpenAlexLocation",
    "OpenAlexMeta",
    "OpenAlexOpenAccess",
    "OpenAlexSearchPage",
    "OpenAlexSource",
    "OpenAlexTopic",
    "OpenAlexWork",
    "OpenAlexWorkType",
    "OpenLibraryAuthor",
    "OpenLibraryDoc",
    "OpenLibraryEdition",
    "OpenLibrarySearchPage",
    "MarcField",
    "MarcRecord",
    "PmcMetadata",
    "cache_drift",
    "undeclared_keys",
]

# --- Cache ------------------------------------------------------------------


class CacheRow(TypedDict):
    """One line of a `JsonlCache` file.

    `key` is the request URL with the `mailto` stripped. A cached 404 has
    `value: None`. Route by the host in `key`, not the file name.
    """

    key: str
    value: Any
    ts: float


# --- Crossref ---------------------------------------------------------------

CrossrefWorkType = Literal[
    "journal-article",
    "proceedings-article",
    "book-chapter",
    "book",
    "monograph",
    "edited-book",
    "reference-book",
    "posted-content",
    "report",
    "other",
]
"""Values of `CrossrefWork["type"]` seen so far. Crossref defines more."""

CrossrefDate = TypedDict(
    "CrossrefDate",
    {
        # `[[year, month, day]]`, shorter when the source knows less; the
        # inner list can be `[None]` on `issued` for undated works.
        "date-parts": list[list[int | None]],
        "date-time": str,  # ISO 8601; on created/deposited/indexed only
        "timestamp": int,  # ms since epoch; on created/deposited/indexed only
        "version": str,  # on `indexed` only
    },
    total=False,
)

CrossrefAuthor = TypedDict(
    "CrossrefAuthor",
    {
        # A person carries `family` (+ `given`); an organisation carries
        # `name` instead. Neither is guaranteed.
        "family": str,  # 99%
        "given": str,  # 99%
        "name": str,  # 1%, organisational authors
        "suffix": str,
        "sequence": Literal["first", "additional"],  # 99%
        "affiliation": list[dict[str, Any]],  # 99%, usually `[]`
        "ORCID": str,  # 33%, as a URL
        "authenticated-orcid": bool,  # 33%
        "role": list[dict[str, Any]],  # 60%
    },
    total=False,
)

CrossrefReference = TypedDict(
    "CrossrefReference",
    {
        "key": str,  # 68%
        "DOI": str,  # 34%
        "doi-asserted-by": Literal["publisher", "crossref"],  # 34%
        "unstructured": str,  # 27%
        "year": str,  # 26%
        "author": str,  # 25%
        "first-page": str,  # 15%
        "journal-title": str,  # 13%
        "volume": str,  # 13%
        "article-title": str,  # 10%
        "volume-title": str,  # 10%
        "issue": str,  # 7%
        "edition": str,
        "series-title": str,
    },
    total=False,
)

CrossrefLicense = TypedDict(
    "CrossrefLicense",
    {
        "URL": str,
        "content-version": str,  # "vor" | "am" | "tdm" | "unspecified"
        "delay-in-days": int,
        "start": CrossrefDate,
    },
    total=False,
)

CrossrefFunder = TypedDict(
    "CrossrefFunder",
    {
        "name": str,
        "DOI": str,
        "doi-asserted-by": str,
        "id": list[dict[str, Any]],
        "award": list[str],
        "award-info": list[dict[str, Any]],
    },
    total=False,
)


class CrossrefEvent(TypedDict, total=False):
    name: str
    location: str
    acronym: str
    sponsor: list[str]
    number: str
    start: CrossrefDate
    end: CrossrefDate


CrossrefJournalIssue = TypedDict(
    "CrossrefJournalIssue",
    {
        "issue": str,
        "published-print": CrossrefDate,
        "published-online": CrossrefDate,
    },
    total=False,
)

CrossrefWork = TypedDict(
    "CrossrefWork",
    {
        # --- identity (100%)
        "DOI": str,  # bare, lower-case
        "URL": str,  # `https://doi.org/...`
        "prefix": str,
        "member": str,
        "type": CrossrefWorkType,
        "subtype": str,  # 1%, e.g. "preprint" under posted-content
        "source": str,  # "Crossref"
        "score": float,  # relevance on search hits; 1.0 on DOI lookups
        # --- titles and venue (100%; lists, often empty)
        "title": list[str],
        "subtitle": list[str],
        "short-title": list[str],
        "original-title": list[str],
        "container-title": list[str],
        "short-container-title": list[str],
        "group-title": str,  # 1%
        "publisher": str,
        "publisher-location": str,  # 24%
        "ISSN": list[str],  # 70%
        "issn-type": list[dict[str, str]],  # 70%
        "ISBN": list[str],  # 15%
        "isbn-type": list[dict[str, str]],  # 15%
        # --- people
        "author": list[CrossrefAuthor],  # 99%
        "editor": list[CrossrefAuthor],  # 1%
        "institution": list[dict[str, Any]],  # grants and theses on search hits
        # --- dates (`issued`/`created`/`published` 100%)
        "issued": CrossrefDate,
        "created": CrossrefDate,
        "deposited": CrossrefDate,
        "indexed": CrossrefDate,
        "published": CrossrefDate,
        "published-print": CrossrefDate,  # 82%
        "published-online": CrossrefDate,  # 71%
        "published-other": CrossrefDate,  # 2%
        "posted": CrossrefDate,  # 1%
        # --- location in the venue
        "volume": str,  # 65%
        "issue": str,  # 58%
        "page": str,  # 78%, "123-145"
        "article-number": str,  # 11%
        "edition-number": str,  # 9%
        "journal-issue": CrossrefJournalIssue,  # 58%
        "event": CrossrefEvent,  # 14%, proceedings
        # --- content and links
        "abstract": str,  # 45%, JATS XML
        "language": str,  # 67%
        "subject": list[str],
        "link": list[dict[str, str]],  # 80%
        "license": list[CrossrefLicense],  # 66%
        "resource": dict[str, Any],
        "content-domain": dict[str, Any],
        "update-policy": str,  # 53%
        "alternative-id": list[str],  # 63%
        # --- references and citations
        "reference": list[CrossrefReference],  # 68%
        "reference-count": int,
        "references-count": int,
        "is-referenced-by-count": int,
        "relation": dict[str, list[dict[str, Any]]],  # usually `{}`
        "funder": list[CrossrefFunder],  # 20%
        "assertion": list[dict[str, Any]],  # 37%
        "archive": list[str],  # 2%
    },
    total=False,
)

CrossrefSearchMessage = TypedDict(
    "CrossrefSearchMessage",
    {
        "items": list[CrossrefWork],
        "items-per-page": int,
        "total-results": int,
        "query": dict[str, Any],
        "facets": dict[str, Any],
    },
    total=False,
)

CrossrefEnvelope = TypedDict(
    "CrossrefEnvelope",
    {
        # A DOI lookup wraps one `CrossrefWork`; a search wraps a
        # `CrossrefSearchMessage`. `message-type` says which.
        "status": str,  # "ok"
        "message-type": Literal["work", "work-list"],
        "message-version": str,
        "message": CrossrefWork | CrossrefSearchMessage,
    },
    total=False,
)


# --- OpenAlex ---------------------------------------------------------------

OpenAlexWorkType = Literal[
    "article",
    "conference-paper",
    "preprint",
    "book",
    "book-chapter",
    "review",
    "editorial",
    "report",
    "reference-entry",
    "dissertation",
    "other",
]
"""Values of `OpenAlexWork["type"]` seen so far. OpenAlex defines more."""


class OpenAlexAuthor(TypedDict, total=False):
    """The profile stub embedded in an authorship."""

    id: str  # `https://openalex.org/A...`
    display_name: str  # the profile's canonical spelling, not the byline
    orcid: str | None


class OpenAlexInstitution(TypedDict, total=False):
    id: str
    display_name: str
    ror: str | None
    country_code: str | None
    type: str
    lineage: list[str]


class OpenAlexAuthorIds(TypedDict, total=False):
    openalex: str
    orcid: str | None
    observed_orcids: list[str]


class OpenAlexAffiliation(TypedDict, total=False):
    institution: OpenAlexInstitution
    years: list[int]


class OpenAlexAuthorProfile(TypedDict, total=False):
    """An author profile, as `/authors/{id}` returns it.

    Surveyed on 531 profiles of authors on cached works; a key with no
    percentage was on every one.
    """

    # --- identity
    id: str  # `https://openalex.org/A...`
    orcid: str | None  # `https://orcid.org/...`; 78% non-null
    ids: OpenAlexAuthorIds
    observed_orcids: list[str]  # every ORCID seen on the profile's works
    # --- names
    display_name: str  # the profile's preferred spelling
    # Every spelling merged into the profile, `display_name` included.
    display_name_alternatives: list[str]
    raw_author_names: list[str]  # bylines as printed, across the profile's works
    # Can be inverted (`Family, Given`); differs from `display_name` on 67%.
    full_name: str
    block_key: str  # OpenAlex's name-matching key, e.g. `j smith`
    # --- affiliation
    last_known_institutions: list[OpenAlexInstitution] | None  # null on 2%
    affiliations: list[OpenAlexAffiliation]
    # --- output and citations
    works_count: int
    cited_by_count: int
    summary_stats: dict[str, float]  # `h_index`, `i10_index`, `2yr_mean_citedness`
    counts_by_year: list[dict[str, int]]
    awards_count: int
    topics: list[dict[str, Any]]
    topic_share: list[dict[str, Any]]
    x_concepts: list[dict[str, Any]]
    # --- bookkeeping
    works_api_url: str
    awards_api_url: str  # 99%
    created_date: str
    updated_date: str


class OpenAlexAuthorship(TypedDict, total=False):
    author_position: Literal["first", "middle", "last"]
    # Missing on authorships OpenAlex could not link to a profile.
    author: OpenAlexAuthor
    raw_author_name: str  # what the byline printed
    raw_orcid: str | None  # 81%
    institutions: list[OpenAlexInstitution]
    affiliations: list[dict[str, Any]]
    raw_affiliation_strings: list[str]
    countries: list[str]
    is_corresponding: bool


class OpenAlexSource(TypedDict, total=False):
    id: str
    display_name: str
    issn_l: str | None
    issn: list[str] | None
    type: str  # "journal" | "repository" | "conference" | "book series" | ...
    is_oa: bool
    is_in_doaj: bool
    is_core: bool
    host_organization: str | None
    host_organization_name: str | None
    host_organization_lineage: list[str]
    host_organization_lineage_names: list[str]


class OpenAlexLocation(TypedDict, total=False):
    id: str
    source: OpenAlexSource | None  # None on 19% of primary locations
    landing_page_url: str | None
    pdf_url: str | None
    license: str | None
    license_id: str | None
    version: str | None  # "publishedVersion" | "acceptedVersion" | ...
    raw_source_name: str | None
    raw_type: str | None
    is_oa: bool
    is_accepted: bool
    is_published: bool | None


class OpenAlexBiblio(TypedDict, total=False):
    volume: str | None
    issue: str | None
    first_page: str | None
    last_page: str | None


class OpenAlexIds(TypedDict, total=False):
    openalex: str
    doi: str  # `https://doi.org/...`
    mag: str  # 48%
    pmid: str  # 10%
    pmcid: str


class OpenAlexOpenAccess(TypedDict, total=False):
    is_oa: bool
    oa_status: str  # "gold" | "green" | "hybrid" | "bronze" | "diamond" | "closed"
    oa_url: str | None
    any_repository_has_fulltext: bool | None


class OpenAlexTopic(TypedDict, total=False):
    id: str
    display_name: str
    score: float
    subfield: dict[str, str]
    field: dict[str, str]
    domain: dict[str, str]


class OpenAlexWork(TypedDict, total=False):
    """An OpenAlex work."""

    # --- identity
    id: str  # `https://openalex.org/W...`
    doi: str  # `https://doi.org/...`; `openalex_doi` strips it
    ids: OpenAlexIds
    type: OpenAlexWorkType
    type_crossref: str | None  # null on every surveyed record
    # --- title, venue, dates
    display_name: str
    title: str
    primary_location: OpenAlexLocation
    best_oa_location: OpenAlexLocation | None
    locations: list[OpenAlexLocation]
    locations_count: int
    host_venue: dict[str, Any]  # retired field; older cache files only
    publication_year: int
    publication_date: str  # "YYYY-MM-DD"
    biblio: OpenAlexBiblio
    language: str | None
    # --- people
    authorships: list[OpenAlexAuthorship]
    corresponding_author_ids: list[str]
    corresponding_institution_ids: list[str]
    institutions: list[dict[str, Any]]
    countries_distinct_count: int
    institutions_distinct_count: int
    # --- content
    abstract_inverted_index: dict[str, list[int]] | None  # 88% non-null
    has_fulltext: bool
    has_content: dict[str, bool]
    content_urls: dict[str, str] | None
    open_access: OpenAlexOpenAccess
    indexed_in: list[str]
    is_retracted: bool
    is_paratext: bool
    is_xpac: bool
    # --- classification
    primary_topic: OpenAlexTopic
    topics: list[OpenAlexTopic]
    keywords: list[dict[str, Any]]
    concepts: list[dict[str, Any]]
    mesh: list[dict[str, Any]]
    sustainable_development_goals: list[dict[str, Any]]
    # --- citations and funding
    cited_by_count: int
    counts_by_year: list[dict[str, int]]
    fwci: float | None
    citation_normalized_percentile: dict[str, Any] | None
    cited_by_percentile_year: dict[str, int] | None
    referenced_works: list[str]
    referenced_works_count: int
    related_works: list[str]
    funders: list[dict[str, Any]]
    awards: list[dict[str, Any]]
    apc_list: dict[str, Any] | None
    apc_paid: dict[str, Any] | None
    # --- bookkeeping
    created_date: str
    updated_date: str
    relevance_score: float  # search hits only


class OpenAlexMeta(TypedDict, total=False):
    count: int
    page: int
    per_page: int
    db_response_time_ms: int
    groups_count: int | None
    # Newer fields; absent from older cached pages.
    x_query: dict[str, Any]
    cost_usd: float
    notice: str  # on responses to a request without an API key


class OpenAlexSearchPage(TypedDict, total=False):
    meta: OpenAlexMeta
    results: list[OpenAlexWork]
    group_by: list[dict[str, Any]]


class OpenAlexAuthorSearchPage(TypedDict, total=False):
    """An author search page (`/authors?search=`).

    `OpenAlexClient.author_search_page` selects six fields, so each result is
    a profile with only those keys.
    """

    meta: OpenAlexMeta
    results: list[OpenAlexAuthorProfile]
    group_by: list[dict[str, Any]]


# --- Open Library -----------------------------------------------------------


class OpenLibraryEdition(TypedDict, total=False):
    """One edition, as `/isbn/{isbn}.json` returns it."""

    key: str  # `/books/OL…M`
    title: str
    subtitle: str
    authors: list[dict[str, str]]  # `[{"key": "/authors/OL…A"}]`
    by_statement: str  # the title page's statement of responsibility
    publishers: list[str]
    publish_places: list[str]
    publish_date: str  # free text: `2025`, `Oct 21, 2025`, `[2025]`
    edition_name: str
    isbn_10: list[str]
    isbn_13: list[str]
    lccn: list[str]
    oclc_numbers: list[str]
    number_of_pages: int
    works: list[dict[str, str]]
    # Provenance: `amazon:…`, `bwb:…` (retailer feeds), `marc:…`, `ia:…` (library).
    source_records: list[str]
    physical_format: str


class OpenLibraryAuthor(TypedDict, total=False):
    key: str  # `/authors/OL…A`
    name: str
    personal_name: str


class OpenLibraryDoc(TypedDict, total=False):
    """One work in a `/search.json` page. `isbn` spans every edition."""

    key: str  # `/works/OL…W`
    title: str
    subtitle: str
    author_name: list[str]
    first_publish_year: int
    isbn: list[str]
    publisher: list[str]


class OpenLibrarySearchPage(TypedDict, total=False):
    numFound: int
    start: int
    docs: list[OpenLibraryDoc]


# --- Library of Congress ----------------------------------------------------


class MarcField(TypedDict, total=False):
    """One MARC data field, as `citefinder.loc.parse_marcxml` flattens it."""

    tag: str  # `245`
    ind1: str
    ind2: str
    subfields: list[list[str]]  # `[["a", "Enshittification :"], ["b", …]]`


class MarcRecord(TypedDict, total=False):
    """A MARCXML record parsed into plain JSON, the value `LocClient` caches."""

    leader: str
    controlfields: dict[str, str]  # `{"001": …, "008": …}`
    fields: list[MarcField]


# --- PMC Cloud Service ------------------------------------------------------


class PmcMetadata(TypedDict, total=False):
    """One article version's metadata, as `PmcClient` caches it.

    The store's `media_urls` is dropped before caching. Addresses are
    `s3://` links with an `md5` parameter.
    """

    pmcid: Required[str]  # `PMC12710897`
    version: Required[int]
    pmid: int | None
    doi: str | None
    mid: str | None  # the manuscript id, such as `NIHMS...`
    title: str | None
    citation: str | None  # names a preprint as one; no flag does
    is_pmc_openaccess: bool
    is_manuscript: bool
    is_historical_ocr: bool
    is_retracted: bool
    license_code: str | None  # `CC BY-NC`, `CC0`, or `TDM`
    xml_url: str
    pdf_url: str  # absent when the license does not allow it
    text_url: str


# --- Drift check ------------------------------------------------------------


def _nested_models(hint: Any) -> list[type]:
    """The TypedDict classes inside a hint like `X`, `X | None`, `list[X]`,
    or `X | Y`."""
    if is_typeddict(hint):
        return [hint]
    return [model for arg in get_args(hint) for model in _nested_models(arg)]


@cache
def _hints(model: type) -> dict[str, Any]:
    """Resolved annotations of a TypedDict, cached per class."""
    return get_type_hints(model)


def undeclared_keys(record: Any, model: type, prefix: str = "") -> list[str]:
    """Dotted paths in `record` that `model` does not declare.

    Walks dict-valued and list-of-dict-valued keys whose declared type names a
    nested TypedDict; other values are not inspected. Where the type names
    several (a Crossref envelope's `message` is a work or a search page), the
    value is measured against the one it fits best. List elements are
    reported with `[]` (`author[].suffix`). The result is sorted and unique,
    so a batch of records can be folded into one set for a drift report:

        drift: set[str] = set()
        for row in rows:
            drift.update(undeclared_keys(row["value"], OpenAlexWork))
    """
    if not isinstance(record, dict):
        return []
    hints = _hints(model)
    out: set[str] = set()
    for key, value in record.items():
        path = f"{prefix}{key}"
        if key not in hints:
            out.add(path)
            continue
        nested = _nested_models(hints[key])
        if not nested:
            continue
        if isinstance(value, dict):
            out.update(_best_fit(value, nested, f"{path}."))
        elif isinstance(value, list):
            for item in value:
                out.update(_best_fit(item, nested, f"{path}[]."))
    return sorted(out)


def _best_fit(record: Any, models: list[type], prefix: str) -> list[str]:
    """`undeclared_keys` against whichever of `models` leaves the fewest."""
    return min((undeclared_keys(record, model, prefix) for model in models), key=len)


def _model_for(row: CacheRow) -> tuple[str, type, Any] | None:
    """Which model a cache row's value is measured against.

    Routes by the key's host (any case) and its path: `/works/<id>` against
    `/works`, `/authors/<id>` against `/authors`. The parsed host and path,
    not the whole key: another host can hold an API's name, and a DOI or a
    searched title can hold `/authors/`. Returns `(kind, model, record)` with
    the Crossref envelope unwrapped, or None for a cached 404 or an uncovered
    key.
    """
    key, value = row.get("key", ""), row.get("value")
    if not isinstance(key, str) or not isinstance(value, dict):
        return None
    try:
        parts = urlsplit(key)
    except ValueError:
        return None
    host, path = parts.netloc.lower(), parts.path
    if host == "api.crossref.org":
        record = value.get("message")
        if path == "/works":
            return "crossref-search", CrossrefSearchMessage, record
        if path.startswith("/works/"):
            return "crossref-work", CrossrefWork, record
    elif host == "api.openalex.org":
        if path.startswith("/authors/"):
            return "openalex-author", OpenAlexAuthorProfile, value
        if path == "/authors":
            return "openalex-author-search", OpenAlexAuthorSearchPage, value
        if path == "/works":
            return "openalex-search", OpenAlexSearchPage, value
        if path.startswith("/works/"):
            return "openalex-work", OpenAlexWork, value
    elif host == "pmc-oa-opendata.s3.amazonaws.com" and path.startswith("/metadata/"):
        return "pmc-metadata", PmcMetadata, value
    return None


def cache_drift(rows: Iterable[CacheRow]) -> dict[str, tuple[int, Counter[str]]]:
    """Fold `undeclared_keys` over cache rows, grouped by record kind.

    Returns `{kind: (records_checked, Counter(path -> records carrying it))}`
    for the kinds seen (`crossref-work`, `crossref-search`, `openalex-work`,
    `openalex-search`, `openalex-author`, `openalex-author-search`,
    `pmc-metadata`). Cached 404s and unmodelled endpoints are skipped.
    """
    seen: dict[str, tuple[int, Counter[str]]] = {}
    for row in rows:
        routed = _model_for(row)
        if routed is None:
            continue
        kind, model, record = routed
        count, paths = seen.get(kind, (0, Counter()))
        paths.update(undeclared_keys(record, model))
        seen[kind] = (count + 1, paths)
    return seen
