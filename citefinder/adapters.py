"""Adapters from source-specific JSON to the canonical `Work` shape.

The projections a check reads live here: a Crossref or OpenAlex work as a
`Work`, an OpenAlex author record as an `AuthorProfile`, and a work in an
author's works list as an `AuthorWork`. The bib builder (`build.py`) reads
the same records field by field, since it has to say where each value came
from.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from bibtexparser.middlewares.names import InvalidNameError

from citefinder.bib import normalize_doi, person_surname
from citefinder.models import CrossrefWork, OpenAlexAuthorProfile, OpenAlexWork
from citefinder.signals import Work

# --- Crossref ---------------------------------------------------------------


def crossref_years(work: CrossrefWork, keys: Iterable[str]) -> dict[str, int]:
    """The year each of the date fields `keys` carries, for those that carry one.

    In the order of `keys`, so the first entry is the caller's first choice.
    """
    record: dict[str, Any] = dict(work)
    years: dict[str, int] = {}
    for key in keys:
        block = record.get(key)
        parts: Any = block.get("date-parts") if isinstance(block, dict) else None
        try:
            # `[[None]]` on an undated work, `[]` or nothing on a sparse one.
            years[key] = int(parts[0][0])
        except (TypeError, ValueError, IndexError, KeyError):
            continue
    return years


# A check against a bib prefers the print year, then the online one.
_VERIFY_YEAR_KEYS = ("published-print", "published-online", "issued", "created")


def _crossref_extract_year(work: CrossrefWork) -> int | None:
    return next(iter(crossref_years(work, _VERIFY_YEAR_KEYS).values()), None)


def crossref_full_title(work: CrossrefWork) -> str | None:
    """Title joined with its `subtitle` as `title: subtitle`."""
    titles = work.get("title") or []
    if not titles:
        return None
    main = titles[0]
    subs = work.get("subtitle") or []
    if subs and subs[0]:
        return f"{main}: {subs[0]}"
    return main


def crossref_to_work(message: CrossrefWork | None) -> Work | None:
    """Adapt a Crossref `work` record into the canonical `Work` shape.

    Returns None for a missing record (Crossref 404).
    """
    if message is None:
        return None
    cr_authors = message.get("author") or []
    first_author = ""
    if cr_authors and isinstance(cr_authors[0], dict):
        # A person carries `family`/`given`; an organisation carries `name`.
        first = cr_authors[0]
        first_author = (first.get("family") or first.get("name") or "").strip()
    # Keep every container name (full, abbreviated, series, booktitle).
    ct_full = list(message.get("container-title") or [])
    ct_short = list(message.get("short-container-title") or [])
    return Work(
        title=crossref_full_title(message),
        year=_crossref_extract_year(message),
        first_author_surname=first_author or None,
        container_names=[c for c in (ct_full + ct_short) if c],
    )


# --- OpenAlex ---------------------------------------------------------------


def _openalex_surname(display_name: str) -> str:
    """Extract a surname from OpenAlex's `display_name` ("Arnout van de Rijt").

    Uses the same von+last parsing as `first_author_surname`. A name the
    parser refuses (a trailing comma) gives `""`: the surname is then unknown
    and the other signals still decide, where raising would end the run.
    """
    name = (display_name or "").strip()
    if not name:
        return ""
    try:
        return person_surname(name)
    except InvalidNameError:
        return ""


def openalex_doi(doi_url: str | None) -> str:
    """Bare DOI from OpenAlex's `https://doi.org/...` form."""
    return normalize_doi(doi_url) if doi_url else ""


def openalex_title(work: OpenAlexWork) -> str | None:
    """A work's title: `display_name`, or `title` on a record without one."""
    return work.get("display_name") or work.get("title")


def openalex_to_work(message: OpenAlexWork | None) -> Work | None:
    """Adapt an OpenAlex `work` record into the canonical `Work` shape."""
    if message is None:
        return None
    authorships = message.get("authorships") or []
    first_author = ""
    if authorships and isinstance(authorships[0], dict):
        author = authorships[0].get("author") or {}
        first_author = _openalex_surname(author.get("display_name") or "")
    container_names: list[str] = []
    primary = message.get("primary_location") or {}
    src = primary.get("source") or {}
    if src.get("display_name"):
        container_names.append(src["display_name"])
    # Older records use `host_venue`.
    host = message.get("host_venue") or {}
    if host.get("display_name") and host["display_name"] not in container_names:
        container_names.append(host["display_name"])
    year = message.get("publication_year")
    return Work(
        title=openalex_title(message),
        year=int(year) if isinstance(year, int) else None,
        first_author_surname=first_author or None,
        container_names=container_names,
    )


@dataclass
class AuthorProfile:
    """The fields of an OpenAlex author profile a name check reads.

    `display_name` is the spelling the profile prefers today, which can differ
    from the byline on any one work. `display_name_alternatives` lists every
    spelling OpenAlex merged into the profile, the preferred one included.
    """

    id: str | None = None  # `https://openalex.org/A...`
    display_name: str | None = None
    display_name_alternatives: list[str] = field(default_factory=list)
    orcid: str | None = None  # `https://orcid.org/...`
    works_count: int | None = None
    last_known_institutions: list[str] = field(default_factory=list)  # names only


def openalex_to_author(message: OpenAlexAuthorProfile | None) -> AuthorProfile | None:
    """Project an OpenAlex author record onto `AuthorProfile`.

    Returns None for a missing record (a cached 404).
    """
    if message is None:
        return None
    institutions = message.get("last_known_institutions") or []
    works_count = message.get("works_count")
    return AuthorProfile(
        id=message.get("id"),
        display_name=message.get("display_name"),
        display_name_alternatives=list(message.get("display_name_alternatives") or []),
        orcid=message.get("orcid"),
        works_count=works_count if isinstance(works_count, int) else None,
        last_known_institutions=[
            name for inst in institutions if (name := inst.get("display_name"))
        ],
    )


@dataclass
class WorkAuthor:
    """One author of a work: the profile it links to and the names it carries.

    `names` holds the linked profile's name and the byline as printed, which
    differ when the deposit abbreviated or inverted the name.
    """

    id: str | None = None  # `https://openalex.org/A...`; None when unlinked
    names: list[str] = field(default_factory=list)
    institutions: list[str] = field(default_factory=list)  # names only


@dataclass
class AuthorWork:
    """A work as a comparison of two authors' works reads it."""

    id: str | None = None  # `https://openalex.org/W...`
    doi: str | None = None  # bare, without the `https://doi.org/` prefix
    title: str | None = None
    year: int | None = None
    type: str | None = None
    venue: str | None = None
    field_name: str | None = None  # the primary topic's field
    authors: list[WorkAuthor] = field(default_factory=list)


def openalex_to_author_work(message: OpenAlexWork) -> AuthorWork:
    """Project an OpenAlex work onto `AuthorWork`.

    Reads a whole work or one `OpenAlexClient.author_works_page` trimmed.
    """
    authors: list[WorkAuthor] = []
    for authorship in message.get("authorships") or []:
        author = authorship.get("author") or {}
        names = [author.get("display_name"), authorship.get("raw_author_name")]
        authors.append(
            WorkAuthor(
                id=author.get("id"),
                names=list(dict.fromkeys(name for name in names if name)),
                institutions=[
                    name
                    for inst in authorship.get("institutions") or []
                    if (name := inst.get("display_name"))
                ],
            )
        )
    source = (message.get("primary_location") or {}).get("source") or {}
    topic_field = (message.get("primary_topic") or {}).get("field") or {}
    year = message.get("publication_year")
    return AuthorWork(
        id=message.get("id"),
        doi=openalex_doi(message.get("doi")) or None,
        title=message.get("display_name") or message.get("title"),
        year=year if isinstance(year, int) else None,
        type=message.get("type"),
        venue=source.get("display_name"),
        field_name=topic_field.get("display_name"),
        authors=authors,
    )
