"""citefinder — reference, person, and organization lookups with local JSONL caching."""

from typing import TYPE_CHECKING, Any

from citefinder.adapters import (
    AuthorProfile,
    crossref_to_work,
    openalex_to_author,
    openalex_to_work,
)
from citefinder.bib import Entry, parse_entries
from citefinder.books import BookField, BookLookup, BookRecord, book_record
from citefinder.build import (
    Build,
    BuiltEntry,
    BuiltField,
    build_bib,
    build_entry,
    render_bib,
)
from citefinder.cache import (
    JsonlCache,
    LayeredCache,
    MergeStats,
    SourceStats,
    merge_caches,
    read_records,
    summarize_caches,
    write_records,
)
from citefinder.client import CrossrefClient
from citefinder.config import resolve_cache_path
from citefinder.fragments import FragmentReport, find_fragments
from citefinder.loc import LocClient, marc_book, parse_marcxml
from citefinder.openalex import (
    OALocation,
    OpenAlexClient,
    datacite_note,
    datacite_registrar,
    is_arxiv_doi,
    oa_locations,
    reconstruct_abstract,
)
from citefinder.openlibrary import OpenLibraryClient, normalize_isbn
from citefinder.orcid import OrcidCheck, OrcidClient, OrcidVerdict, verify_orcid
from citefinder.person import PersonReport, find_person
from citefinder.pmc import PmcClient, PmcVersion, pmc_locations, pmcid_from
from citefinder.ror import RorCandidate, RorClient
from citefinder.signals import (
    BibCitation,
    Status,
    Work,
    compute_signals,
    status_from_signals,
)
from citefinder.verify import Result, Source, verify_entry
from citefinder.wikidata import WikidataCandidate, WikidataClient
from citefinder.worldbank import WbDocument, WorldBankClient, parse_wds

if TYPE_CHECKING:
    # For type checkers only; at runtime these resolve through `__getattr__`.
    from citefinder.bib_table import bib_to_table, table_to_bib

# `bib_table` imports polars, which is slow; load it on first access.
_LAZY = {"bib_to_table", "table_to_bib"}


def __getattr__(name: str) -> Any:
    if name in _LAZY:
        from citefinder import bib_table

        return getattr(bib_table, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    # List the lazy names too, which the default `dir()` omits.
    return sorted(__all__)


__all__ = [
    "AuthorProfile",
    "BibCitation",
    "BookField",
    "BookLookup",
    "BookRecord",
    "Build",
    "BuiltEntry",
    "BuiltField",
    "CrossrefClient",
    "Entry",
    "FragmentReport",
    "JsonlCache",
    "LayeredCache",
    "LocClient",
    "MergeStats",
    "OALocation",
    "OpenAlexClient",
    "OpenLibraryClient",
    "OrcidCheck",
    "OrcidClient",
    "OrcidVerdict",
    "PersonReport",
    "PmcClient",
    "PmcVersion",
    "Result",
    "RorCandidate",
    "RorClient",
    "Source",
    "SourceStats",
    "Status",
    "WbDocument",
    "WikidataCandidate",
    "WikidataClient",
    "Work",
    "WorldBankClient",
    "bib_to_table",
    "book_record",
    "build_bib",
    "build_entry",
    "compute_signals",
    "crossref_to_work",
    "datacite_note",
    "datacite_registrar",
    "find_fragments",
    "find_person",
    "is_arxiv_doi",
    "marc_book",
    "merge_caches",
    "normalize_isbn",
    "oa_locations",
    "openalex_to_author",
    "openalex_to_work",
    "parse_marcxml",
    "parse_entries",
    "parse_wds",
    "pmc_locations",
    "pmcid_from",
    "read_records",
    "reconstruct_abstract",
    "render_bib",
    "resolve_cache_path",
    "status_from_signals",
    "summarize_caches",
    "table_to_bib",
    "verify_entry",
    "verify_orcid",
    "write_records",
]
