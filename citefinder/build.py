"""Build `.bib` entries from Crossref and OpenAlex records, with provenance.

`verify` checks a bib against the sources; this goes the other way. Every
built field is a `BuiltField`: its value, the record path it came from, and a
`Label` saying how far to trust it, so a guessed value never looks like a
copied one.

`build_bib` reads cached lookups only, never the network, so the same DOI
list, caches, and corrections give the same bib and provenance.

A rule that can be wrong must return `Label.INFERRED` with a `reason` and the
record's own value in `raw`, never a `COPIED` or `NORMALIZED` field. A new or
changed rule updates `docs/build-bib.md` (the field table and the measured
rates) with a measurement; that file links the script that measures the
OpenAlex name split.
"""

from __future__ import annotations

import html
import re
import tomllib
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from bibtexparser.middlewares.names import (
    parse_single_name_into_parts,
    split_multiple_persons_names,
)

from citefinder._base import _doi_path, package_version
from citefinder.adapters import crossref_years, openalex_doi
from citefinder.bib import braces_balanced, first_author_surname, normalize_doi
from citefinder.cache import row_ts
from citefinder.client import CROSSREF_BASE
from citefinder.fragments import name_tokens
from citefinder.models import CacheRow, CrossrefAuthor, CrossrefWork, OpenAlexWork
from citefinder.openalex import OPENALEX_BASE, datacite_registrar


class Label(StrEnum):
    """How a built value relates to the record it came from."""

    COPIED = "copied"
    """As in the record."""
    NORMALIZED = "normalized"
    """Cleaned, with nothing guessed: entities, dashes, inline tags, a DOI prefix."""
    INFERRED = "inferred"
    """From a rule that can be wrong: a name split, a choice between years."""
    OVERRIDE = "override"
    """From the corrections file."""


@dataclass
class BuiltField:
    """One built value and where it came from.

    `value` is `None` for a field a rule or an override dropped. `raw` is the
    record's own value, kept when the built value differs from it; on an
    override it is the built value the override replaced. `other` is what the
    other source gave for an inferred field.
    """

    value: str | None
    label: Label
    source: str | None = None  # "crossref" | "openalex" | "doi" | "overrides"
    path: str | None = None  # where in the source's record
    raw: Any = None
    other: Any = None
    reason: str = ""


# Bib fields in the order an entry writes them.
BIB_FIELDS = (
    "author",
    "title",
    "year",
    "journal",
    "booktitle",
    "publisher",
    "volume",
    "number",
    "pages",
    "doi",
)
# What a provenance line carries: the bib fields plus the key and the type.
PROVENANCE_FIELDS = ("key", "entry_type", *BIB_FIELDS)


SOURCES = ("crossref", "openalex")


@dataclass
class CachedLookup:
    """One cached DOI lookup: its cache key, the record, and when it was fetched.

    `record` is `None` for a cached 404.
    """

    key: str
    record: Any
    ts: float | None


@dataclass
class BuiltEntry:
    """One bib entry: the DOI it was built for and a `BuiltField` per field.

    `lookups` holds the cached lookup each source's record came from; a source
    never looked up is absent.
    """

    doi: str  # the DOI looked up, which the record's own can differ from
    fields: dict[str, BuiltField] = field(default_factory=dict)
    lookups: dict[str, CachedLookup] = field(default_factory=dict)

    def value(self, name: str) -> str | None:
        built = self.fields.get(name)
        return built.value if built is not None else None

    @property
    def key(self) -> str:
        return self.value("key") or ""

    @property
    def etype(self) -> str:
        return self.value("entry_type") or "misc"

    def inferred(self) -> list[tuple[str, BuiltField]]:
        """The fields a rule guessed, in provenance order."""
        return [
            (name, built)
            for name in PROVENANCE_FIELDS
            if (built := self.fields.get(name)) is not None
            and built.label == Label.INFERRED
        ]


# --- shared rules -----------------------------------------------------------


def _clean(text: str) -> str:
    """`text` with HTML entities unescaped and whitespace collapsed.

    A value is written inside `{...}`, where a stray brace breaks the entry,
    so braces that do not balance are dropped.
    """
    out = re.sub(r"\s+", " ", html.unescape(text)).strip()
    return out if braces_balanced(out) else re.sub(r"[{}]", "", out)


def _text(raw: str | None, source: str, path: str) -> BuiltField | None:
    """A text value: copied when `_clean` leaves it alone, else normalized."""
    if not raw:
        return None
    value = _clean(raw)
    if not value:
        return None
    if value == raw:
        return BuiltField(value, Label.COPIED, source, path)
    return BuiltField(value, Label.NORMALIZED, source, path, raw=raw)


# What an inline tag looks like, as deposits write them: `<i>`, `</sub>`,
# `<scp>`, `<mml:mi>`. The groups are a closing tag's slash and the tag's name.
_TAG_RE = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9:-]*)(?:\s[^<>]*)?/?>")


def _strip_markup(built: BuiltField) -> BuiltField:
    """`built` without inline tags, normalized.

    Removing a tag is cleaning, not a guess: the words are the record's. The
    reason names the tags, since a species name or a subscript they marked may
    be worth restoring by hand (`\\textit{...}`).

    A span counts as a tag when the title closes it (`<i>...</i>`) or it closes
    itself (`<br/>`). Any other span between `<` and `>` can be the title's own
    words, as in `p<n ... n>p`, so it is left in place and the field is
    inferred. One closing tag closes one opening span, the nearest before it:
    a second `<i>` that nothing closes is left like any other.
    """
    value = built.value or ""
    spans = list(_TAG_RE.finditer(value))
    if not spans:
        return built
    # Start offsets of the spans that are tags.
    tagged: set[int] = set()
    unclosed: dict[str, list[int]] = {}
    for span in spans:
        name = span[2].lower()
        if span[1]:
            # A closing tag is markup with or without its opening span.
            tagged.add(span.start())
            if unclosed.get(name):
                tagged.add(unclosed[name].pop())
        elif span[0].endswith("/>"):
            tagged.add(span.start())
        else:
            unclosed.setdefault(name, []).append(span.start())

    def is_tag(span: re.Match[str]) -> bool:
        return span.start() in tagged

    tags = list(dict.fromkeys(span[0] for span in spans if is_tag(span)))
    left = list(dict.fromkeys(span[0] for span in spans if not is_tag(span)))
    reasons: list[str] = []
    if tags:
        opening = [tag for tag in tags if not tag.startswith("</")]
        reasons.append(f"markup removed from the title: {', '.join(opening or tags)}")
        value = _clean(_TAG_RE.sub(lambda s: "" if is_tag(s) else s[0], value))
    if left:
        spans_left = ", ".join(left)
        reasons.append(
            f"{spans_left} left in the title: never closed, so it may not be markup"
        )
    return BuiltField(
        value,
        Label.INFERRED if left else Label.NORMALIZED,
        built.source,
        built.path,
        raw=built.raw if built.raw is not None else built.value,
        reason="; ".join(reasons),
    )


_CAPS_WORD_RE = re.compile(r"[^\W\d_]{2,}")
_FIRST_LETTER_RE = re.compile(r"[^\W\d_]")
# Words a restored title keeps in lower case unless they open it.
_SMALL_WORDS = frozenset(
    "a an and as at but by for from in into nor of on or the to via vs with".split()
)


def _is_all_caps(title: str) -> bool:
    """Whether `title` is set in capitals: two or more words, none in lower case.

    A script without case (CJK, Arabic) has no upper-case words and is left alone.
    """
    words = [w for w in _CAPS_WORD_RE.findall(title) if w.isupper()]
    return len(words) >= 2 and title == title.upper()


def _restore_case(title: str) -> str:
    """`title` in title case, small words lowered except at the start of a clause.

    An acronym is lowered with the rest (`DNA` becomes `Dna`), which is why a
    restored title is labeled inferred.
    """
    out: list[str] = []
    opens_clause = True
    for word in title.split(" "):
        lower = word.lower()
        if not opens_clause and lower in _SMALL_WORDS:
            out.append(lower)
        else:
            out.append(_FIRST_LETTER_RE.sub(lambda m: m.group().upper(), lower, 1))
        opens_clause = word.endswith((":", "?", "!", "."))
    return " ".join(out)


def _restore_title(built: BuiltField, cased: str | None = None) -> BuiltField:
    """`built`, or its case-restored form when the title is set in capitals.

    `cased` is the other source's title: when it is the same words in mixed
    case, its case is used in place of the rule's.
    """
    value = built.value or ""
    if not _is_all_caps(value):
        return built
    if cased and cased.casefold() == value.casefold() and not _is_all_caps(cased):
        restored, reason = cased, "title in capitals, case taken from OpenAlex"
    else:
        restored, reason = _restore_case(value), "title in capitals, case restored"
    if built.reason:
        reason = f"{built.reason}; {reason}"
    return BuiltField(
        restored,
        Label.INFERRED,
        built.source,
        built.path,
        raw=built.raw if built.raw is not None else value,
        reason=reason,
    )


_DATE_WORD_RE = re.compile(
    r"\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?"
    r"|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
    r"|spring|summer|autumn|fall|winter)\b",
    re.IGNORECASE,
)
# `2020-06`, `2020/06/15`, `06/2020`.
_DATE_NUMERIC_RE = re.compile(
    r"(?:1[89]|20)\d\d[-/.]\d{1,2}(?:[-/.]\d{1,2})?|\d{1,2}[-/.](?:1[89]|20)\d\d"
)


def _is_date_label(issue: str, years: set[int]) -> bool:
    """Whether an issue label is a date: a month, a season, or the work's year."""
    if _DATE_WORD_RE.search(issue) or _DATE_NUMERIC_RE.fullmatch(issue):
        return True
    return issue.isascii() and issue.isdigit() and int(issue) in years


def _number(
    raw: str | None, source: str, path: str, years: set[int]
) -> BuiltField | None:
    """The issue as `number`, dropped when the label is a date."""
    built = _text(raw, source, path)
    if built is None or not _is_date_label(built.value or "", years):
        return built
    return BuiltField(
        None,
        Label.INFERRED,
        source,
        path,
        raw=raw,
        reason=f"issue label {built.value!r} reads as a date, dropped",
    )


# A page range's separator: hyphens, U+2010, U+2011, and the en and em dash.
_PAGE_RANGE_RE = re.compile(r"\s*[-‐‑–—]+\s*")


def _pages(raw: str | None, source: str, path: str) -> BuiltField | None:
    """A page range with `--` between its ends."""
    if not raw:
        return None
    value = _PAGE_RANGE_RE.sub("--", _clean(raw))
    if not value:
        return None
    if value == raw:
        return BuiltField(value, Label.COPIED, source, path)
    return BuiltField(value, Label.NORMALIZED, source, path, raw=raw)


def _doi_field(doi: str, raw: str | None, source: str, path: str) -> BuiltField:
    """The DOI looked up, in the record's spelling when the two are the same.

    A record can carry another DOI (a previous version's, an alias); the one
    looked up is kept, and flagged.
    """
    record = openalex_doi(raw)
    if record.casefold() == doi.casefold():
        if record == raw:
            return BuiltField(record, Label.COPIED, source, path)
        return BuiltField(record, Label.NORMALIZED, source, path, raw=raw)
    return BuiltField(
        doi,
        Label.INFERRED,
        "doi",
        raw=raw,
        reason=f"the DOI looked up, kept over the {source} record's ({record or None})",
    )


# Which field a container name goes in, by entry type; other types carry none.
_CONTAINER_FIELD = {
    "article": "journal",
    "incollection": "booktitle",
    "inproceedings": "booktitle",
}
# Entry types that name their publisher.
_PUBLISHER_TYPES = frozenset({"book", "incollection", "inproceedings"})


# --- Crossref ---------------------------------------------------------------

# Crossref types with one BibTeX counterpart. Any other type is a guess.
CROSSREF_TYPES = {
    "journal-article": "article",
    "proceedings-article": "inproceedings",
    "book-chapter": "incollection",
    "book": "book",
    "monograph": "book",
    "edited-book": "book",
    "reference-book": "book",
    "report": "techreport",
}


def _crossref_type(work: CrossrefWork) -> BuiltField:
    raw = work.get("type")
    mapped = CROSSREF_TYPES.get(raw or "")
    if mapped is not None:
        return BuiltField(mapped, Label.NORMALIZED, "crossref", "type", raw=raw)
    return BuiltField(
        "misc",
        Label.INFERRED,
        "crossref",
        "type",
        raw=raw,
        reason=f"no BibTeX type for Crossref type {raw!r}",
    )


def _crossref_title(work: CrossrefWork, cased: str | None = None) -> BuiltField | None:
    """`title` joined with `subtitle` as `title: subtitle`."""
    titles = work.get("title") or []
    raw = titles[0] if titles else ""
    main = _clean(raw or "")
    if not main:
        return None
    subs = work.get("subtitle") or []
    raw_sub = subs[0] if subs else ""
    sub = _clean(raw_sub or "")
    # Some deposits repeat the subtitle at the end of the title.
    if sub and not main.casefold().endswith(sub.casefold()):
        built = BuiltField(
            f"{main.rstrip(': ')}: {sub}",
            Label.NORMALIZED,
            "crossref",
            "title[0] + subtitle[0]",
            raw=[raw, raw_sub],
        )
    elif main == raw:
        built = BuiltField(main, Label.COPIED, "crossref", "title[0]")
    else:
        built = BuiltField(main, Label.NORMALIZED, "crossref", "title[0]", raw=raw)
    return _restore_title(_strip_markup(built), cased)


_NAME_KEYS = ("family", "given", "suffix", "name")
# The word that ends one name and starts the next in an author field.
_AND_RE = re.compile(r"\sand\s", re.IGNORECASE)


def _protect(part: str) -> str:
    """`part` in braces when it holds the word `and`, which would end the name."""
    return f"{{{part}}}" if _AND_RE.search(part) else part


def _crossref_person(author: CrossrefAuthor) -> str | None:
    """One author in BibTeX form: `Family, Given`, or a braced organisation."""
    family = _clean(author.get("family") or "")
    given = _clean(author.get("given") or "")
    if family:
        suffix = _clean(author.get("suffix") or "")
        return ", ".join(_protect(part) for part in (family, suffix, given) if part)
    # Braces keep an organisation's name from being split into given and family.
    name = _clean(author.get("name") or "") or given
    return f"{{{name}}}" if name else None


def _crossref_authors(work: CrossrefWork) -> BuiltField | None:
    """`family, given` per author, joined with ` and `."""
    authors = [a for a in work.get("author") or [] if isinstance(a, dict)]
    names = [name for a in authors if (name := _crossref_person(a))]
    if not names:
        return None
    value = " and ".join(names)
    kept: list[dict[str, str]] = []
    for author in authors:
        parts: dict[str, Any] = dict(author)
        kept.append({k: parts[k] for k in _NAME_KEYS if parts.get(k)})
    if any(_clean(part) != part for author in kept for part in author.values()):
        return BuiltField(value, Label.NORMALIZED, "crossref", "author", raw=kept)
    return BuiltField(value, Label.COPIED, "crossref", "author")


# Date fields a year is read from, best first. `issued` is the earliest of the
# print and online dates, so it differs from `published-print` exactly when
# the work went online in an earlier year than its issue.
_YEAR_KEYS = ("published-print", "issued", "published-online", "published")


def _crossref_year(years: dict[str, int]) -> BuiltField | None:
    """The issue's year, from `crossref_years`: `published-print`, else `issued`.

    Inferred when the date fields disagree, and when only the deposit date
    (`created`) carries a year.
    """
    chosen = next((key for key in _YEAR_KEYS if key in years), None)
    if chosen is None:
        if "created" not in years:
            return None
        return BuiltField(
            str(years["created"]),
            Label.INFERRED,
            "crossref",
            "created.date-parts[0][0]",
            raw={"created": years["created"]},
            reason="no publication date, year taken from the deposit date",
        )
    year = years[chosen]
    path = f"{chosen}.date-parts[0][0]"
    dated = {key: years[key] for key in _YEAR_KEYS if key in years}
    rivals = [f"{key} {y}" for key, y in dated.items() if y != year]
    if not rivals:
        return BuiltField(str(year), Label.COPIED, "crossref", path)
    return BuiltField(
        str(year),
        Label.INFERRED,
        "crossref",
        path,
        raw=dated,
        reason=f"{chosen} {year} chosen over {', '.join(rivals)}",
    )


def _crossref_fields(
    doi: str, work: CrossrefWork, cased_title: str | None = None
) -> dict[str, BuiltField]:
    """Every field a Crossref record gives, keyed by provenance field name."""
    etype = _crossref_type(work)
    containers = [c for c in work.get("container-title") or [] if c]
    years = crossref_years(work, (*_YEAR_KEYS, "created"))
    candidates: dict[str, BuiltField | None] = {
        "entry_type": etype,
        "author": _crossref_authors(work),
        "title": _crossref_title(work, cased_title),
        "year": _crossref_year(years),
        "volume": _text(work.get("volume"), "crossref", "volume"),
        "number": _number(work.get("issue"), "crossref", "issue", set(years.values())),
        "pages": _pages(work.get("page"), "crossref", "page"),
        "doi": _doi_field(doi, work.get("DOI"), "crossref", "DOI"),
    }
    container_field = _CONTAINER_FIELD.get(etype.value or "")
    if container_field and containers:
        candidates[container_field] = _text(
            containers[0], "crossref", "container-title[0]"
        )
    if etype.value in _PUBLISHER_TYPES:
        candidates["publisher"] = _text(work.get("publisher"), "crossref", "publisher")
    return {name: built for name, built in candidates.items() if built is not None}


# --- OpenAlex ---------------------------------------------------------------

# OpenAlex types and the BibTeX type each most often is. Every one is a guess:
# `article` covers journal articles and conference papers alike.
OPENALEX_TYPES = {
    "article": "article",
    "review": "article",
    "preprint": "article",
    "editorial": "article",
    "letter": "article",
    "conference-paper": "inproceedings",
    "conference-abstract": "inproceedings",
    "book": "book",
    "book-chapter": "incollection",
    "reference-entry": "incollection",
    "dissertation": "phdthesis",
    "report": "techreport",
}


def _openalex_type(work: OpenAlexWork) -> BuiltField:
    raw = work.get("type")
    mapped = OPENALEX_TYPES.get(raw or "")
    if mapped is not None:
        reason = f"BibTeX type guessed from OpenAlex type {raw!r}"
    else:
        reason = f"no BibTeX type for OpenAlex type {raw!r}"
    return BuiltField(
        mapped or "misc", Label.INFERRED, "openalex", "type", raw=raw, reason=reason
    )


def _openalex_title(work: OpenAlexWork) -> BuiltField | None:
    built = _text(work.get("title"), "openalex", "title")
    if built is None:
        built = _text(work.get("display_name"), "openalex", "display_name")
    return _restore_title(_strip_markup(built)) if built is not None else None


# U+2010 and U+2011, which a profile name can carry where the byline has `-`.
_UNICODE_HYPHENS = str.maketrans({"‐": "-", "‑": "-"})
# How many names an author field's reason lists before it counts the rest.
_MAX_NAMES_IN_REASON = 5


def _openalex_names(work: OpenAlexWork) -> list[dict[str, str | None]]:
    """Each author's byline and profile name, for those that carry either."""
    names: list[dict[str, str | None]] = []
    for authorship in work.get("authorships") or []:
        if not isinstance(authorship, dict):
            continue
        byline = authorship.get("raw_author_name") or None
        profile = (authorship.get("author") or {}).get("display_name") or None
        if byline or profile:
            names.append({"raw_author_name": byline, "display_name": profile})
    return names


def split_name(name: str) -> str:
    """A name string in `Family, Given` form, split by BibTeX's own rules.

    The last word is the family name, with any lower-case particles before it
    (`van de Rijt, Arnout`); a string already inverted at a comma keeps its
    split. A compound family name is cut in the wrong place (`Ana Ruiz Moreno`
    gives `Moreno, Ana Ruiz`), which is why a split name is labeled inferred.
    A name the rules cannot split is braced whole, and so is one that holds
    the word `and`, which an author field reads as the start of another name.
    """
    if _AND_RE.search(name):
        return f"{{{name}}}"
    try:
        parts = parse_single_name_into_parts(name)
    except Exception:  # bibtexparser raises on a name with too many commas
        return f"{{{name}}}"
    family = " ".join(parts.von + parts.last)
    return ", ".join(
        p for p in (family, " ".join(parts.jr), " ".join(parts.first)) if p
    )


def _openalex_authors(work: OpenAlexWork) -> BuiltField | None:
    """Each author's byline (else profile name), split into family and given."""
    raw = _openalex_names(work)
    names: list[str] = []
    doubtful: list[str] = []
    for author in raw:
        name = author["raw_author_name"] or author["display_name"] or ""
        name = _clean(name.translate(_UNICODE_HYPHENS))
        if not name:
            continue
        names.append(split_name(name))
        # Two words split one way; anything else is where the rule goes wrong.
        if "," not in name and len(name.split()) != 2:
            doubtful.append(name)
    if not names:
        return None
    reason = "family and given names split from OpenAlex name strings"
    if doubtful:
        listed = ", ".join(doubtful[:_MAX_NAMES_IN_REASON])
        more = len(doubtful) - _MAX_NAMES_IN_REASON
        reason += f"; check {listed}" + (f" and {more} more" if more > 0 else "")
    return BuiltField(
        " and ".join(names),
        Label.INFERRED,
        "openalex",
        "authorships",
        raw=raw,
        reason=reason,
    )


def _openalex_year(work: OpenAlexWork) -> BuiltField | None:
    """`publication_year`: the year the work first appeared, online or in print."""
    year = work.get("publication_year")
    if not isinstance(year, int) or isinstance(year, bool):
        return None
    return BuiltField(str(year), Label.COPIED, "openalex", "publication_year")


def _openalex_container(work: OpenAlexWork) -> str | None:
    source = (work.get("primary_location") or {}).get("source") or {}
    return source.get("display_name")


def _openalex_pages(work: OpenAlexWork) -> BuiltField | None:
    """`first_page--last_page`, or the first page alone."""
    biblio = work.get("biblio") or {}
    raw_first, raw_last = biblio.get("first_page"), biblio.get("last_page")
    first = _text(raw_first, "openalex", "biblio.first_page")
    if first is None:
        return None
    last = _clean(raw_last or "")
    if not last or last == first.value:
        return first
    return BuiltField(
        f"{first.value}--{last}",
        Label.NORMALIZED,
        "openalex",
        "biblio.first_page + biblio.last_page",
        raw=[raw_first, raw_last],
    )


def _openalex_fields(
    doi: str,
    work: OpenAlexWork,
    etype: str | None = None,
    have: Collection[str] = (),
) -> dict[str, BuiltField]:
    """Every field an OpenAlex record gives, keyed by provenance field name.

    `etype` is the entry type Crossref already settled, which decides where
    the container name goes; without it the type is guessed from OpenAlex's.
    `have` names the fields already built: those are not built again, which
    spares splitting an author list Crossref has given.
    """
    own_type = _openalex_type(work)
    biblio = work.get("biblio") or {}

    def number() -> BuiltField | None:
        year = _openalex_year(work)
        years = {int(year.value)} if year is not None and year.value else set()
        return _number(biblio.get("issue"), "openalex", "biblio.issue", years)

    makers: dict[str, Callable[[], BuiltField | None]] = {
        "entry_type": lambda: own_type,
        "author": lambda: _openalex_authors(work),
        "title": lambda: _openalex_title(work),
        "year": lambda: _openalex_year(work),
        "volume": lambda: _text(biblio.get("volume"), "openalex", "biblio.volume"),
        "number": number,
        "pages": lambda: _openalex_pages(work),
        "doi": lambda: _doi_field(doi, work.get("doi"), "openalex", "doi"),
    }
    container_field = _CONTAINER_FIELD.get(etype or own_type.value or "")
    if container_field:
        makers[container_field] = lambda: _text(
            _openalex_container(work),
            "openalex",
            "primary_location.source.display_name",
        )
    made = {name: make() for name, make in makers.items() if name not in have}
    return {name: built for name, built in made.items() if built is not None}


def _openalex_counterparts(work: OpenAlexWork, names: Iterable[str]) -> dict[str, Any]:
    """What OpenAlex gave for each field of `names`, to set beside a Crossref
    guess."""
    biblio = work.get("biblio") or {}

    def pages() -> list[Any] | None:
        both = [biblio.get("first_page"), biblio.get("last_page")]
        return both if any(both) else None

    readers: dict[str, Callable[[], Any]] = {
        "entry_type": lambda: work.get("type"),
        "author": lambda: _openalex_names(work) or None,
        "title": lambda: work.get("title") or work.get("display_name"),
        "year": lambda: work.get("publication_year"),
        "journal": lambda: _openalex_container(work),
        "booktitle": lambda: _openalex_container(work),
        "volume": lambda: biblio.get("volume"),
        "number": lambda: biblio.get("issue"),
        "pages": pages,
        "doi": lambda: work.get("doi"),
    }
    return {name: readers[name]() for name in names if name in readers}


# --- keys -------------------------------------------------------------------

# Title words a key skips.
_KEY_STOPWORDS = frozenset(
    "a an and are as at by for from in is of on or the to with".split()
)


_KEY_YEAR_RE = re.compile(r"(?<![0-9])[0-9]{4}(?![0-9])")


def _ascii(tokens: tuple[str, ...]) -> list[str]:
    """`tokens` cut to their ASCII letters and digits, empty ones dropped."""
    cut = ("".join(c for c in token if c.isascii() and c.isalnum()) for token in tokens)
    return [token for token in cut if token]


def entry_key(author: str | None, year: str | None, title: str | None) -> str:
    """A citation key: first family name, year, first title word, as `doe2021study`.

    Lower-case ASCII with diacritics folded; a title's stopwords are skipped.
    Empty when no part gives anything.
    """
    family = ""
    if author:
        try:
            family = "".join(_ascii(name_tokens(first_author_surname(author))))
        except Exception:  # bibtexparser raises on a name it cannot split
            family = ""
    words = _ascii(name_tokens(title or ""))
    word = next((w for w in words if w not in _KEY_STOPWORDS), "")
    return f"{family}{_key_year(year or '')}{word}"


def _key_year(year: str) -> str:
    """The part of a `year` value a key can hold: its four-digit year, else
    its ASCII letters and digits. An override may set `Spring 2020`."""
    match = _KEY_YEAR_RE.search(year)
    if match:
        return match.group()
    return "".join(c for c in year.lower() if c.isascii() and c.isalnum())


def _key_field(entry: BuiltEntry) -> BuiltField:
    """The rule-made key for `entry`, from its fields as built."""
    key = entry_key(entry.value("author"), entry.value("year"), entry.value("title"))
    if not key:
        # No author, year, or title: fall back to the DOI's own characters.
        key = "".join(c for c in entry.doi.lower() if c.isascii() and c.isalnum())
    return BuiltField(
        key, Label.NORMALIZED, reason="first family name, year, first title word"
    )


def assign_keys(entries: list[BuiltEntry]) -> None:
    """Give every entry without a key its rule-made one, unique across `entries`.

    A key already set (an override) is kept as written. The first entry to
    take a rule-made key keeps it plain; later ones get `b`, `c`, and so on,
    so a DOI added at the end of a list renames nothing above it. Raises
    `ValueError` when two entries arrive with the same key set.
    """
    taken: set[str] = set()
    for entry in entries:
        if entry.key in taken:
            raise ValueError(f"key {entry.key!r} is set for more than one entry")
        if entry.key:
            taken.add(entry.key)
    for entry in entries:
        if entry.key:
            continue
        built = _key_field(entry)
        base = built.value or ""
        key, n = base, 1
        while key in taken:
            n += 1
            key = f"{base}{_suffix(n)}"
        if key != base:
            built.value = key
            built.reason = f"{built.reason}; {_suffix(n)!r} added, {base} is taken"
        taken.add(key)
        entry.fields["key"] = built


def _suffix(n: int) -> str:
    """The key suffix for the `n`-th entry sharing a key: `b`, `c`, ... `z`, `ba`."""
    letters = ""
    n -= 1
    while n:
        n, digit = divmod(n, 26)
        letters = chr(ord("a") + digit) + letters
    return letters


# --- overrides --------------------------------------------------------------

_AUTHOR_AT_RE = re.compile(r"author\.([1-9][0-9]*)")
_OVERRIDE_KEYS = frozenset({"field", "value", "reason", "was"})
_ENTRY_TYPE_RE = re.compile(r"[A-Za-z]+")
_KEY_RE = re.compile(r"[^\s,{}]+")


@dataclass
class Override:
    """One checked correction to one field of one entry.

    `field` is a provenance field, or `author.N` for the entry's N-th author
    (from 1). An empty `value` drops the field, or the author. `was` is the
    built value the correction was checked against; when the build no longer
    gives it, the override still applies and is reported as stale.
    """

    doi: str
    field: str
    value: str
    reason: str
    was: str | None = None


def _scalar(item: dict[str, Any], name: str, where: str) -> str | None:
    """A string or integer entry of an override table, as a string."""
    value = item.get(name)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError(f"{where}: `{name}` must be a string")
    return str(value).strip()


def _check_override(override: Override, where: str) -> None:
    """Raise `ValueError` for a value its field cannot hold."""
    name, value = override.field, override.value
    if name == "entry_type" and not _ENTRY_TYPE_RE.fullmatch(value):
        raise ValueError(f"{where}: {value!r} is not an entry type")
    if name == "key" and not _KEY_RE.fullmatch(value):
        raise ValueError(f"{where}: {value!r} is not a citation key")
    if not braces_balanced(value):
        raise ValueError(f"{where}: unbalanced braces in {value!r}")


def parse_overrides(data: dict[str, Any]) -> list[Override]:
    """The overrides in a parsed corrections file.

    The file is TOML, an array of tables per DOI, each with a `field`, a
    `value`, and a `reason`, and optionally the `was` it corrects:

        [["10.5555/example.1"]]
        field = "year"
        value = "2020"
        reason = "the print issue is dated before the period the article covers"

    Raises `ValueError` for a missing or empty `reason`, an unknown field or
    table key, a field corrected twice for one DOI, and `author` alongside
    `author.N`. A correction's history is not in commits, so each `reason`
    has to stand on its own.
    """
    overrides: list[Override] = []
    # The fields corrected so far, per DOI: one DOI can head more than one
    # table when it is spelled two ways (another case, a `https://doi.org/` URL).
    corrected: dict[str, set[str]] = {}
    for raw_doi, items in data.items():
        doi = normalize_doi(raw_doi)
        if not isinstance(items, list):
            raise ValueError(f'{raw_doi}: write each override as [["{raw_doi}"]]')
        seen = corrected.setdefault(doi.casefold(), set())
        for item in items:
            if not isinstance(item, dict):
                raise ValueError(f'{raw_doi}: write each override as [["{raw_doi}"]]')
            name = item.get("field")
            where = f"{doi}: {name}"
            if not isinstance(name, str) or not (
                name in PROVENANCE_FIELDS or _AUTHOR_AT_RE.fullmatch(name)
            ):
                raise ValueError(f"{doi}: unknown field {name!r}")
            unknown = sorted(set(item) - _OVERRIDE_KEYS)
            if unknown:
                raise ValueError(f"{where}: unknown key(s) {', '.join(unknown)}")
            if name in seen:
                raise ValueError(f"{where}: overridden twice")
            seen.add(name)
            value = _scalar(item, "value", where)
            if value is None:
                raise ValueError(f'{where}: no `value` (use "" to drop the field)')
            reason = _scalar(item, "reason", where)
            if not reason:
                raise ValueError(f"{where}: no `reason`")
            override = Override(doi, name, value, reason, _scalar(item, "was", where))
            _check_override(override, where)
            overrides.append(override)
        if "author" in seen and any(_AUTHOR_AT_RE.fullmatch(name) for name in seen):
            raise ValueError(f"{doi}: `author` and `author.N` override the same field")
    return overrides


def load_overrides(path: Path) -> list[Override]:
    """`parse_overrides` on a TOML file.

    Raises `OSError`, `tomllib.TOMLDecodeError`, or `ValueError`.
    """
    with open(path, "rb") as f:
        return parse_overrides(tomllib.load(f))


def _stale(override: Override, current: str) -> str | None:
    """A warning when the build no longer gives the value `override` corrects."""
    if override.was is None or override.was == current:
        return None
    return (
        f"{override.doi}: the override of {override.field} was checked against "
        f"{override.was!r}; the build now gives {current!r}"
    )


def _move_container(entry: BuiltEntry, replaced: set[str]) -> None:
    """Put the container name in the field the entry's corrected type uses.

    The build files a container as `journal` or `booktitle` by the type it
    gave the entry, so an article corrected to a proceedings paper would keep
    a `journal`. Neither field is touched when an override set either one, or
    when the corrected type names no container.
    """
    wanted = _CONTAINER_FIELD.get(entry.etype)
    held = {"journal": "booktitle", "booktitle": "journal"}.get(wanted or "")
    if wanted is None or held is None or {wanted, held} & replaced:
        return
    if held in entry.fields and wanted not in entry.fields:
        entry.fields[wanted] = entry.fields.pop(held)


def apply_overrides(entry: BuiltEntry, overrides: Iterable[Override]) -> list[str]:
    """Apply `overrides` to `entry`, labeling each field they touch `override`.

    The caller passes the entry's own overrides. Returns a warning per stale
    one. An `author.N` override marks the whole author field as checked, and
    positions count the authors as built, before any is dropped. An
    `entry_type` override takes the container name with it, from `journal` to
    `booktitle` or back. Raises `ValueError` for an `author.N` past the end of
    the list.
    """
    warnings: list[str] = []
    positions: list[tuple[int, Override]] = []
    replaced: set[str] = set()
    for override in overrides:
        at = _AUTHOR_AT_RE.fullmatch(override.field)
        if at:
            positions.append((int(at[1]), override))
            continue
        replaced.add(override.field)
        current = entry.value(override.field) or ""
        warnings.append(_stale(override, current) or "")
        entry.fields[override.field] = BuiltField(
            override.value or None,
            Label.OVERRIDE,
            "overrides",
            raw=current or None,
            reason=override.reason,
        )
    if "entry_type" in replaced:
        _move_container(entry, replaced)
    if positions:
        current = entry.value("author") or ""
        names = split_multiple_persons_names(current) if current else []
        fixed = dict(enumerate(names, 1))
        positions.sort(key=lambda pair: pair[0])
        for n, override in positions:
            if n not in fixed:
                raise ValueError(
                    f"{override.doi}: {override.field} names author {n}, "
                    f"the entry has {len(names)}"
                )
            warnings.append(_stale(override, names[n - 1]) or "")
            fixed[n] = override.value
        entry.fields["author"] = BuiltField(
            " and ".join(name for name in fixed.values() if name) or None,
            Label.OVERRIDE,
            "overrides",
            raw=current,
            reason="; ".join(f"author {n}: {o.reason}" for n, o in positions),
        )
    return [warning for warning in warnings if warning]


# --- building and rendering -------------------------------------------------


def build_entry(
    doi: str, crossref: CrossrefWork | None, openalex: OpenAlexWork | None = None
) -> BuiltEntry:
    """Build the entry for `doi` from its records, Crossref's fields first.

    OpenAlex fills a field Crossref lacks, and every field when Crossref has
    no record. An inferred field from Crossref keeps what OpenAlex gave in
    `other`. The key is left unset; `assign_keys` gives one, since a key has
    to be unique across the whole bib.
    """
    entry = BuiltEntry(doi=doi)
    fields = entry.fields
    if crossref is not None:
        cased = _clean((openalex or {}).get("title") or "") or None
        fields.update(_crossref_fields(doi, crossref, cased))
    if openalex is not None:
        etype = entry.value("entry_type")
        fields.update(_openalex_fields(doi, openalex, etype, have=set(fields)))
        if crossref is None:
            _journal_from_prefix(entry)
        guessed = [
            name
            for name, built in fields.items()
            if built.label == Label.INFERRED and built.source != "openalex"
        ]
        for name, other in _openalex_counterparts(openalex, guessed).items():
            fields[name].other = other
    fields.setdefault("doi", BuiltField(doi, Label.COPIED, "doi"))
    return entry


def _journal_from_prefix(entry: BuiltEntry) -> None:
    """Name the repository as the journal of an article Crossref never indexes.

    A DataCite prefix (arXiv, Zenodo) says where the work is deposited, and
    OpenAlex's own name for that source is longer and varies.
    """
    registrar = datacite_registrar(entry.doi)
    if registrar is None or _CONTAINER_FIELD.get(entry.etype) != "journal":
        return
    given = entry.fields.get("journal")
    entry.fields["journal"] = BuiltField(
        registrar,
        Label.INFERRED,
        "doi",
        "prefix",
        raw=entry.doi.partition("/")[0],
        other=given.value if given is not None else None,
        reason=f"{registrar} DOI: journal taken from the DOI prefix",
    )


def render_entry(entry: BuiltEntry) -> str:
    """One entry as BibTeX. The title is double-braced so its case survives."""
    lines = [f"@{entry.etype}{{{entry.key}"]
    for name in BIB_FIELDS:
        value = entry.value(name)
        if not value:
            continue
        if name == "title":
            value = f"{{{value}}}"
        lines.append(f"  {name} = {{{value}}}")
    return ",\n".join(lines) + "\n}"


def render_bib(entries: list[BuiltEntry]) -> str:
    """Every entry as one `.bib` string, a blank line apart."""
    if not entries:
        return ""
    return "\n\n".join(render_entry(entry) for entry in entries) + "\n"


# --- the build against a cache ----------------------------------------------

# What a DOI lookup's cache key starts with, per source.
_LOOKUP_PREFIX = {
    "crossref": f"{CROSSREF_BASE}/works/",
    "openalex": f"{OPENALEX_BASE}/works/doi:",
}


def read_dois(text: str) -> list[str]:
    """The DOIs in a list file: one per line, in order, each once.

    A blank line and a line starting with `#` are skipped. A DOI may be bare,
    a `https://doi.org/` URL, or `doi:`-prefixed; a repeat, in any case, is
    dropped. A byte order mark at the head of the text is not part of the
    first DOI.
    """
    seen: dict[str, str] = {}
    for line in text.removeprefix("\ufeff").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        doi = normalize_doi(line)
        if doi:
            seen.setdefault(doi.casefold(), doi)
    return list(seen.values())


def cached_lookups(rows: Iterable[CacheRow], source: str) -> dict[str, CachedLookup]:
    """The DOI lookups among a cache's rows, by case-folded cache key.

    The latest row for a key wins, as when a `JsonlCache` replays its file.
    Search pages and other keys are left out: a record is found by the key it
    was looked up under, never by searching for its DOI, since a record's
    reference list names other works' DOIs.
    """
    prefix = _LOOKUP_PREFIX[source]
    found: dict[str, CachedLookup] = {}
    for row in rows:
        key = row.get("key")
        if not isinstance(key, str) or not key.startswith(prefix):
            continue
        value = row.get("value")
        # Crossref wraps the work in an envelope; OpenAlex returns it bare.
        if source == "crossref" and isinstance(value, dict):
            value = value.get("message")
        ts = row_ts(row)
        found[key.casefold()] = CachedLookup(
            key, value if isinstance(value, dict) else None, ts if ts > 0 else None
        )
    return found


def _find(
    lookups: Mapping[str, CachedLookup], source: str, doi: str
) -> CachedLookup | None:
    return lookups.get(f"{_LOOKUP_PREFIX[source]}{_doi_path(doi)}".casefold())


@dataclass
class Build:
    """What `build_bib` made, and what stood in its way."""

    entries: list[BuiltEntry] = field(default_factory=list)
    missing: list[tuple[str, str]] = field(default_factory=list)
    """A DOI and the source it was never looked up in. Nothing is built for it."""
    warnings: list[str] = field(default_factory=list)
    """Stale and unused overrides, and entries no source has a record for."""

    def inferred(self) -> list[tuple[BuiltEntry, str, BuiltField]]:
        """Every inferred field across the entries, with its entry and name."""
        return [
            (entry, name, built)
            for entry in self.entries
            for name, built in entry.inferred()
        ]


def build_bib(
    dois: Iterable[str],
    crossref: Mapping[str, CachedLookup],
    openalex: Mapping[str, CachedLookup],
    overrides: Iterable[Override] = (),
) -> Build:
    """Build an entry per DOI from the cached lookups, then apply `overrides`.

    A DOI needs a cached Crossref lookup, record or 404, so the build knows
    which source to read; a DataCite DOI (arXiv, Zenodo) is exempt, since
    Crossref never indexes one. Where Crossref has no record it needs a cached
    OpenAlex lookup. A DOI short of either lands in `missing`. A DOI both
    sources answered 404 for is built from its overrides alone, with a
    warning. Raises `ValueError` as `apply_overrides` and `assign_keys` do.
    """
    build = Build()
    listed = list(dois)
    corrections: dict[str, list[Override]] = {}
    for override in overrides:
        corrections.setdefault(override.doi.casefold(), []).append(override)
    wanted = {doi.casefold() for doi in listed}
    for folded, unused in corrections.items():
        if folded not in wanted:
            build.warnings.extend(
                f"{o.doi}: the override of {o.field} names a DOI not in the list"
                for o in unused
            )
    for doi in listed:
        from_crossref = _find(crossref, "crossref", doi)
        from_openalex = _find(openalex, "openalex", doi)
        if from_crossref is None and datacite_registrar(doi) is None:
            build.missing.append((doi, "crossref"))
            continue
        record = from_crossref.record if from_crossref is not None else None
        if record is None and from_openalex is None:
            build.missing.append((doi, "openalex"))
            continue
        fallback = from_openalex.record if from_openalex is not None else None
        entry = build_entry(doi, record, fallback)
        if from_crossref is not None:
            entry.lookups["crossref"] = from_crossref
        if from_openalex is not None:
            entry.lookups["openalex"] = from_openalex
        if record is None and fallback is None:
            build.warnings.append(
                f"{doi}: no record in Crossref or OpenAlex, built from overrides alone"
            )
        build.warnings.extend(
            apply_overrides(entry, corrections.get(doi.casefold(), []))
        )
        build.entries.append(entry)
    assign_keys(build.entries)
    return build


_FIELD_ROW_KEYS = ("value", "label", "source", "path", "raw", "other", "reason")


def _field_row(built: BuiltField | None) -> dict[str, Any]:
    """A field's provenance, every key present; all `None` for a field not built."""
    if built is None:
        return dict.fromkeys(_FIELD_ROW_KEYS)
    return {
        "value": built.value,
        "label": built.label.value,
        "source": built.source,
        "path": built.path,
        "raw": built.raw,
        "other": built.other,
        "reason": built.reason or None,
    }


def provenance_row(entry: BuiltEntry, version: str | None = None) -> dict[str, Any]:
    """One provenance line: every field, with `None` for what is unknown.

    Carries no build time, so a rebuild from the same inputs writes the same
    line: the `citefinder` version, and each lookup's cache key, fetch time,
    and whether it found a record.
    """
    fields = {name: _field_row(entry.fields.get(name)) for name in PROVENANCE_FIELDS}
    lookups: dict[str, dict[str, Any] | None] = {}
    for source in SOURCES:
        hit = entry.lookups.get(source)
        lookups[source] = (
            {"key": hit.key, "ts": hit.ts, "found": hit.record is not None}
            if hit is not None
            else None
        )
    return {
        "doi": entry.doi,
        "citefinder": version or package_version(),
        "lookups": lookups,
        "fields": fields,
    }
