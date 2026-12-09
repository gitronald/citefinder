"""Verification orchestration: bib entry vs metadata source.

`Source` wraps a Crossref or OpenAlex client behind one surface so
`verify_entry` is source-agnostic. A `BookLookup` can be passed alongside: a
book entry with an `isbn` is checked against its catalog record, and one
without gets Open Library candidates at most.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, cast

from citefinder.adapters import (
    crossref_full_title,
    crossref_to_work,
    openalex_doi,
    openalex_title,
    openalex_to_work,
)
from citefinder.bib import (
    Entry,
    build_search_query,
    citation_from_entry,
    first_author_surname,
    normalize_doi,
    strip_braces,
)
from citefinder.books import BookLookup, compare_book
from citefinder.cache import JsonlCache, LayeredCache
from citefinder.client import CrossrefClient
from citefinder.models import CrossrefWork, OpenAlexWork
from citefinder.openalex import OpenAlexClient, datacite_note, datacite_registrar
from citefinder.openlibrary import normalize_isbn
from citefinder.signals import (
    MIN_TITLE_TOKENS,
    BibCitation,
    Status,
    Work,
    compute_signals,
    normalize_title,
    status_from_signals,
    title_similarity,
    title_tokens,
)

# Entry types usually not indexed in academic metadata services; a miss is
# expected, but the search is still tried.
SKIP_SOURCE_TYPES = {"online", "misc"}

# Minimum title similarity for a search hit to count as a match.
TITLE_MATCH_THRESHOLD = 0.55

# Entry types a `BookLookup` applies to. For the container types the ISBN names
# the containing book, so the check uses `booktitle` and `editor`.
BOOK_TYPES = {"book", "inbook", "incollection"}
CONTAINER_BOOK_TYPES = {"inbook", "incollection"}


SourceRecord = CrossrefWork | OpenAlexWork
"""A raw record from either source; `Source.name` says which."""


@dataclass
class Result:
    key: str
    etype: str
    title: str
    year: str
    bib_doi: str | None
    method: str  # "doi" | "search" | "isbn"
    status: Status
    matched_doi: str | None = None
    matched_title: str | None = None
    similarity: float | None = None
    note: str = ""
    candidates: list[dict[str, str]] = field(default_factory=list)
    signals: dict[str, dict[str, Any]] = field(default_factory=dict)
    suggestions: list[dict[str, str]] = field(default_factory=list)
    """Bib fields a book's catalog record would change or add (`isbn` path only)."""


@dataclass
class Source:
    """Wraps `CrossrefClient` / `OpenAlexClient`, hiding their differences."""

    name: str  # "crossref" | "openalex"
    client: CrossrefClient | OpenAlexClient

    def lookup_doi(self, doi: str) -> SourceRecord | None:
        return self.client.lookup_doi(doi)

    def search(self, entry: Entry, rows: int = 3) -> Sequence[SourceRecord]:
        if self.name == "crossref":
            assert isinstance(self.client, CrossrefClient)
            return self.client.search_bibliographic(
                build_search_query(entry), rows=rows
            )
        # OpenAlex: the default `?search=` is full-text over title and abstract,
        # too noisy here, so use the title-only search.
        # The client normalizes the title and answers an empty one with no
        # request.
        assert isinstance(self.client, OpenAlexClient)
        title = strip_braces(entry.fields.get("title", ""))
        return self.client.search_title(title, rows=rows)

    def to_work(self, raw: SourceRecord | None) -> Work | None:
        if self.name == "crossref":
            return crossref_to_work(cast(CrossrefWork, raw))
        return openalex_to_work(cast(OpenAlexWork, raw))

    def candidate_doi(self, item: SourceRecord) -> str:
        if self.name == "crossref":
            return cast(CrossrefWork, item).get("DOI", "") or ""
        return openalex_doi(cast(OpenAlexWork, item).get("doi"))

    def candidate_title(self, item: SourceRecord) -> str:
        if self.name == "crossref":
            # Title and subtitle rejoined, as `crossref_to_work` does.
            return crossref_full_title(cast(CrossrefWork, item)) or ""
        return openalex_title(cast(OpenAlexWork, item)) or ""

    def _records(self, cache: JsonlCache | LayeredCache) -> int:
        """Records and cached 404s in `cache`, excluding the quota snapshot."""
        key = self.client.rate_limit_key
        return len(cache) - (1 if key is not None and key in cache else 0)

    def cache_size(self) -> int:
        """Records the client can answer from cache, across every layer."""
        cache = getattr(self.client, "cache", None)
        return self._records(cache) if cache is not None else 0

    def fallback_size(self) -> int | None:
        """Records in the read-only fallback layer, or `None` without one."""
        cache = getattr(self.client, "cache", None)
        if not isinstance(cache, LayeredCache) or not cache.fallbacks:
            return None
        return self._records(cache.fallbacks[0])

    @property
    def retries(self) -> int:
        """Retries the client has made so far, for a run summary."""
        return self.client.retries

    @property
    def network_calls(self) -> int:
        """Fetches the cache did not answer so far, for a run summary."""
        return self.client.network_calls

    @property
    def cache_hits(self) -> int:
        """Lookups the cache answered so far, for a run summary."""
        return self.client.cache_hits


def _catalog_surname(name: str) -> str:
    """The surname in `Doctorow, Cory` (inverted) or `Cory Doctorow` (direct) form."""
    if "," in name:
        return name.split(",", 1)[0].strip()
    return name.split()[-1] if name.split() else ""


def _book_fields(entry: Entry) -> dict[str, str]:
    """The bib fields a book record is compared against, brace-stripped.

    For a chapter entry the ISBN identifies the containing book, so its
    `booktitle` stands in for `title` and its `editor` for `author`.
    """
    fields = {k: strip_braces(v) for k, v in entry.fields.items()}
    if entry.etype in CONTAINER_BOOK_TYPES:
        fields["title"] = fields.get("booktitle", "")
        fields["author"] = fields.get("editor", "")
    return fields


def verify_book(entry: Entry, books: BookLookup, base: Result) -> Result:
    """Check a book entry against its ISBN's catalog record, into `base`.

    Title, year, and first contributor go through the same signal checks as a
    DOI lookup. A record confirmed only by a retailer feed tops out at
    `probable`. `base.suggestions` lists what the bib should change or add.
    """
    isbn = normalize_isbn(entry.fields.get("isbn", ""))
    base.method = "isbn"
    try:
        record = books.record(isbn)
    except Exception as e:
        base.status = Status.ERROR
        base.note = f"ISBN lookup failed: {e}"
        return base
    if record is None:
        base.status = Status.UNMATCHED
        base.note = f"ISBN {isbn} not in Open Library"
        return base

    fields = _book_fields(entry)
    # A chapter's surname comes from `editor`, which `verify_entry` never parsed.
    try:
        surname = (
            first_author_surname(fields["author"]) if fields.get("author") else None
        )
    except Exception as e:
        base.status = Status.ERROR
        base.note = f"could not parse bib fields: {e}"
        return base
    citation = BibCitation(
        title=fields.get("title") or None,
        year=fields.get("year") or None,
        first_author_surname=surname,
    )
    lead = record.contributors[0].value if record.contributors else None
    # A bib title lacking the subtitle is the same book; the subtitle becomes a
    # suggestion instead of failing the title signal.
    work_title = record.full_title
    bib_title = citation.title or ""
    if record.title is not None and normalize_title(bib_title) == normalize_title(
        record.title.value
    ):
        work_title = record.title.value
    work = Work(
        title=work_title,
        year=int(record.year.value) if record.year else None,
        first_author_surname=_catalog_surname(lead) if lead else None,
    )
    base.matched_title = record.full_title
    base.signals = compute_signals(citation, work)
    base.similarity = base.signals["title"].get("sim")
    base.status, base.note = status_from_signals(base.signals, doi_resolved=True)
    base.suggestions = compare_book(record, fields)
    if entry.etype in CONTAINER_BOOK_TYPES:
        # The comparison ran on the containing book; name its bib field.
        for suggestion in base.suggestions:
            if suggestion["field"] == "title":
                suggestion["field"] = "booktitle"
    where = "Library of Congress" if record.loc_url else "Open Library"
    if not record.confirmed:
        if base.status == Status.MATCHED:
            base.status = Status.PROBABLE
        base.note = (
            "Open Library record is retailer-fed, not confirmed by a catalog"
            + (f"; {base.note}" if base.note else "")
        )
    elif base.note:
        base.note = f"{base.note} ({where} record)"
    else:
        base.note = f"{where} record"
    return base


def _book_candidates(
    entry: Entry, books: BookLookup, title: str
) -> list[dict[str, str]]:
    """Open Library search hits for a book entry with no ISBN, as candidates."""
    fields = _book_fields(entry)
    query = fields.get("title") or title
    if not query:
        return []
    author = first_author_surname(fields["author"]) if fields.get("author") else None
    docs = books.search(query, author or None, rows=3)
    out: list[dict[str, str]] = []
    for doc in docs:
        hit_title = doc.get("title") or ""
        if doc.get("subtitle"):
            hit_title = f"{hit_title}: {doc['subtitle']}"
        isbns = doc.get("isbn") or []
        out.append(
            {
                "doi": "",
                "title": hit_title,
                "similarity": f"{title_similarity(query, hit_title):.2f}",
                "isbn": isbns[0] if isbns else "",
                "source": "openlibrary",
            }
        )
    return out


def verify_entry(
    entry: Entry, source: Source, books: BookLookup | None = None
) -> Result:
    title = strip_braces(entry.fields.get("title", ""))
    year = strip_braces(entry.fields.get("year", ""))
    # `or None` folds an empty `doi = {}` into "no DOI", like a missing field.
    bib_doi = normalize_doi(entry.fields.get("doi", "")) or None

    base = Result(
        key=entry.key,
        etype=entry.etype,
        title=title,
        year=year,
        bib_doi=bib_doi,
        method="doi" if bib_doi else "search",
        status=Status.ERROR,
    )

    is_book = books is not None and entry.etype in BOOK_TYPES
    # A book with an ISBN and no DOI is checked against its catalog record.
    # This comes before the entry's own names are parsed: the ISBN names the
    # containing book, so a chapter's `author` has no part in the check.
    if is_book and not bib_doi and strip_braces(entry.fields.get("isbn", "")):
        assert books is not None
        return verify_book(entry, books, base)

    # bibtexparser's name parser raises on malformed names (`Smith, Jane,`);
    # report that on the entry instead of aborting the run.
    try:
        citation = citation_from_entry(entry)
    except Exception as e:
        base.note = f"could not parse bib fields: {e}"
        return base

    result = _verify_against_source(entry, source, citation, title, bib_doi, base)
    # A book with no ISBN keeps its source verdict; Open Library hits are
    # appended as candidates.
    if is_book and not bib_doi and result.status != Status.MATCHED:
        assert books is not None
        try:
            result.candidates.extend(_book_candidates(entry, books, title))
        except Exception as e:
            result.note = f"{result.note}; Open Library search failed: {e}"
    return result


def _verify_against_source(
    entry: Entry,
    source: Source,
    citation: BibCitation,
    title: str,
    bib_doi: str | None,
    base: Result,
) -> Result:
    # With a DOI, resolve it and check the four signals: a wrong DOI can
    # resolve to a different work.
    if bib_doi:
        # Crossref never indexes DataCite DOIs (arXiv, Zenodo); skip the request.
        registrar = datacite_registrar(bib_doi) if source.name == "crossref" else None
        if registrar is not None:
            base.status = Status.NOT_INDEXED
            base.note = f"{datacite_note(registrar)}; verify with --source openalex"
            return base
        try:
            raw = source.lookup_doi(bib_doi)
        except Exception as e:
            base.status = Status.ERROR
            base.note = f"DOI lookup failed: {e}"
            return base
        work = source.to_work(raw)
        if work is None:
            base.status = Status.DOI_NOT_FOUND
            base.note = "DOI not in source (404)"
            return base
        base.matched_doi = bib_doi
        base.matched_title = work.title
        base.signals = compute_signals(citation, work)
        base.similarity = base.signals["title"].get("sim")
        base.status, base.note = status_from_signals(base.signals, doi_resolved=True)
        return base

    # No DOI: bibliographic search.
    if not entry.fields.get("title") and not entry.fields.get("author"):
        base.status = Status.ERROR
        base.note = "no author/title/year to query"
        return base

    try:
        items = source.search(entry, rows=3)
    except Exception as e:
        base.status = Status.ERROR
        base.note = f"search failed: {e}"
        return base

    # Select on raw title similarity so the adapter runs only for the chosen hit.
    candidates: list[dict[str, str]] = []
    best_sim = 0.0
    best_item: SourceRecord | None = None
    for item in items:
        item_title = source.candidate_title(item)
        sim = title_similarity(title, item_title)
        candidates.append(
            {
                "doi": source.candidate_doi(item),
                "title": item_title,
                "similarity": f"{sim:.2f}",
            }
        )
        if sim > best_sim:
            best_sim = sim
            best_item = item
    base.candidates = candidates

    skip_type = entry.etype in SKIP_SOURCE_TYPES
    if skip_type and best_sim < TITLE_MATCH_THRESHOLD:
        base.status = Status.SKIP_SOURCE
        base.note = f"@{entry.etype}: not expected in source; verify via URL"
        return base

    # A short bib title cannot pick a candidate on its own; leave the
    # candidates for a human.
    n_words = len(title_tokens(title))
    short_title = n_words < MIN_TITLE_TOKENS
    hit = best_item if best_sim >= TITLE_MATCH_THRESHOLD else None
    if hit is not None and not short_title:
        work = source.to_work(hit)
        assert work is not None  # hit is a real record
        base.matched_doi = source.candidate_doi(hit) or None
        base.matched_title = work.title
        base.signals = compute_signals(citation, work)
        base.similarity = best_sim
        base.status, base.note = status_from_signals(base.signals)
        # For @online / @misc the canonical source is the URL; anything short
        # of a clean match is likely a derived work, so don't suggest its DOI.
        if skip_type and base.status != Status.MATCHED:
            signal_note = base.note
            failed = any(s["verdict"] == "fail" for s in base.signals.values())
            why = "signals disagree" if failed else "signals do not confirm"
            base.status = Status.SKIP_SOURCE
            base.note = f"@{entry.etype}: {why} ({signal_note}); verify via URL"
            base.matched_doi = None
            base.matched_title = None
        return base

    if hit is None:
        # Skip types already returned above.
        base.status = Status.UNMATCHED
        base.note = "no plausible source hit"
        return base

    # The short title blocked the hit.
    why = (
        f"title too short to match by search ({n_words} word(s), "
        f"need {MIN_TITLE_TOKENS})"
    )
    if skip_type:
        base.status = Status.SKIP_SOURCE
        base.note = f"@{entry.etype}: {why}; verify via URL"
    else:
        base.status = Status.UNMATCHED
        base.note = f"{why}; review candidates"
    return base
