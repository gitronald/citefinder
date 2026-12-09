"""Look up a person on OpenAlex by name, with the evidence to tell namesakes apart.

`find_person` searches author profiles by name (`OpenAlexClient.
search_authors`'s page) and, for the leading candidates, reads the profile
(its topics) and the first page of its works (`author_works_page`): the
recent works, and, per named co-author, the works the two share, each marked
with how firmly the co-author's name matched. A name
search returns one page of the profiles under the name (`rows` of them, ten
by default), namesakes among them, so the report lists each candidate's
ORCID, last known institutions, and works count beside how well its name
matches, and the search's own count of profiles.

`institution` is a hint, not a filter on the search: a candidate whose last
known institutions contain its words (whole words, in order) is read first,
and one whose institutions do not is listed without its works. Choosing a
candidate, and deciding that two profiles are one person, is the caller's
work.

Requests: one search, then per candidate read one profile lookup (no
credits on OpenAlex) and one works list. All are cached.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from citefinder.adapters import (
    AuthorProfile,
    AuthorWork,
    openalex_to_author,
    openalex_to_author_work,
)
from citefinder.fragments import (
    NameMatch,
    best_match,
    best_token_match,
    name_tokens,
    profile_names,
)
from citefinder.openalex import OpenAlexClient

__all__ = [
    "DEFAULT_PERSON_CANDIDATES",
    "DEFAULT_RECENT",
    "DEFAULT_ROWS",
    "DEFAULT_TOPICS",
    "PersonCandidate",
    "PersonReport",
    "find_person",
]

# Profiles one search asks for; an author search costs ten times a works list.
DEFAULT_ROWS = 10
# Candidates whose profile and works are read, one works list each.
DEFAULT_PERSON_CANDIDATES = 5
DEFAULT_RECENT = 5
DEFAULT_TOPICS = 5


def _brief(work: AuthorWork) -> dict[str, Any]:
    return {
        "title": work.title,
        "year": work.year,
        "venue": work.venue,
        "doi": work.doi,
        "id": work.id,
    }


@dataclass
class PersonCandidate:
    """One profile under the name, with what tells it from its namesakes.

    `works_read` is `None` when the works were not read (past
    `max_candidates`, or the institution hint did not match); `recent`,
    `topics`, and `shared_works` are empty then.
    """

    id: str | None
    display_name: str | None
    orcid: str | None
    last_known_institutions: list[str]
    works_count: int | None
    # `fragments.match_names` against the query: the best over every spelling
    # on the profile, and the preferred spelling alone. A profile whose
    # preferred name does not match while another spelling does is often one
    # that has absorbed other people's works.
    name_match: NameMatch | None
    display_name_match: NameMatch | None
    institution_match: bool | None  # None without an institution hint
    topics: list[str] = field(default_factory=list)
    works_read: int | None = None  # works on the first page read
    works_total: int | None = None  # works OpenAlex counts for the profile
    recent_count: int | None = None  # works read from `since` on
    recent: list[dict[str, Any]] = field(default_factory=list)
    # Per co-author name, the works read with an author of that name. Each row
    # carries `match`: `weak` is an initial or a partial name (`J. Roe` for
    # `John Roe`), which any namesake satisfies.
    shared_works: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    @property
    def works_cut_short(self) -> bool:
        """Whether the profile has more works than the page read."""
        read, total = self.works_read, self.works_total
        return read is not None and total is not None and total > read


@dataclass
class PersonReport:
    """A name search and its candidates, OpenAlex's rank order kept within
    each group (institution matches first when a hint is given)."""

    query: str
    institution: str | None
    since: int | None
    coauthors: list[str]
    count: int | None  # profiles OpenAlex matched; can exceed those returned
    candidates: list[PersonCandidate] = field(default_factory=list)
    network_calls: int = 0

    def as_dict(self) -> dict[str, Any]:
        out = asdict(self)
        for row, candidate in zip(out["candidates"], self.candidates, strict=True):
            row["works_cut_short"] = candidate.works_cut_short
        return out


def _has_run(tokens: Sequence[str], run: Sequence[str]) -> bool:
    """Whether `run` appears in `tokens` as consecutive whole tokens."""
    size = len(run)
    return any(
        tuple(tokens[start : start + size]) == tuple(run)
        for start in range(len(tokens) - size + 1)
    )


def _institution_match(profile: AuthorProfile, hint: str | None) -> bool | None:
    """Whether a last known institution holds the hint's words, in order.

    Whole words, with case, diacritics, and punctuation folded: `MIT` is not
    found inside `Smith College`. `None` without a hint.
    """
    wanted = name_tokens(hint or "")
    if not wanted:
        return None
    return any(
        _has_run(name_tokens(inst), wanted) for inst in profile.last_known_institutions
    )


def _recent(
    works: Sequence[AuthorWork], since: int | None, limit: int
) -> tuple[list[AuthorWork], int | None]:
    """The newest works (from `since` on, when given), and how many qualify."""
    dated = [w for w in works if w.year is not None]
    if since is not None:
        dated = [w for w in dated if w.year is not None and w.year >= since]
    dated.sort(key=lambda w: w.year or 0, reverse=True)
    return dated[:limit], (len(dated) if since is not None else None)


def _shared(
    works: Iterable[AuthorWork], own_id: str | None, coauthors: Sequence[str]
) -> dict[str, list[tuple[AuthorWork, NameMatch]]]:
    """Per name in `coauthors`, the works with an author other than the
    candidate whose names match it, each with the firmest match among those
    authors.

    Every name is cut to tokens once: a works page holds up to 200 works, and
    each byline is set against every name asked for.
    """
    queries = {name: [name_tokens(name)] for name in coauthors}
    shared: dict[str, list[tuple[AuthorWork, NameMatch]]] = {
        name: [] for name in coauthors
    }
    for work in works:
        bylines = [
            {name_tokens(spelling) for spelling in author.names}
            for author in work.authors
            if author.id != own_id
        ]
        for name, query in queries.items():
            best: NameMatch | None = None
            for spellings in bylines:
                match = best_token_match(spellings, query)
                if match == "strong":
                    best = match
                    break
                best = best or match
            if best is not None:
                shared[name].append((work, best))
    return shared


def _read_candidate(
    client: OpenAlexClient,
    candidate: PersonCandidate,
    *,
    since: int | None,
    coauthors: Sequence[str],
    recent: int,
    topics: int,
) -> None:
    """Fill in a candidate's topics and works from its profile and works page."""
    if candidate.id is None:
        return
    full = client.lookup_author(candidate.id) or {}
    candidate.topics = [
        name
        for topic in (full.get("topics") or [])[:topics]
        if isinstance(name := topic.get("display_name"), str)
    ]
    page = client.author_works_page(candidate.id)
    works = [openalex_to_author_work(w) for w in page.get("results") or []]
    count = (page.get("meta") or {}).get("count")
    candidate.works_read = len(works)
    candidate.works_total = count if isinstance(count, int) else None
    newest, candidate.recent_count = _recent(works, since, recent)
    candidate.recent = [_brief(w) for w in newest]
    candidate.shared_works = {
        name: [{**_brief(work), "match": match} for work, match in found]
        for name, found in _shared(works, candidate.id, coauthors).items()
    }


def find_person(
    client: OpenAlexClient,
    name: str,
    *,
    institution: str | None = None,
    since: int | None = None,
    coauthors: Sequence[str] = (),
    rows: int = DEFAULT_ROWS,
    max_candidates: int = DEFAULT_PERSON_CANDIDATES,
    recent: int = DEFAULT_RECENT,
    topics: int = DEFAULT_TOPICS,
) -> PersonReport:
    """The author profiles under `name`, the leading ones read in full.

    Searches `rows` profiles; reads the profile and first works page of the
    first `max_candidates` (institution matches first, and none whose
    institutions miss the hint). `since` limits `recent` to works from that
    year on; `coauthors` lists, per name, the works read that the candidate
    shares with someone of that name, each with a `match` of `strong` or
    `weak`. A blank name makes no request.
    """
    before = client.network_calls
    page = client.author_search_page(name, rows)
    count = (page.get("meta") or {}).get("count")
    report = PersonReport(
        query=name,
        institution=institution,
        since=since,
        coauthors=list(coauthors),
        count=count if isinstance(count, int) else None,
    )
    for record in page.get("results") or []:
        profile = openalex_to_author(record)
        if profile is None:  # a null in the results
            continue
        report.candidates.append(
            PersonCandidate(
                id=profile.id,
                display_name=profile.display_name,
                orcid=profile.orcid,
                last_known_institutions=profile.last_known_institutions,
                works_count=profile.works_count,
                name_match=best_match(profile_names(profile), [name]),
                display_name_match=best_match([profile.display_name or ""], [name]),
                institution_match=_institution_match(profile, institution),
            )
        )
    # Institution matches first; `sort` is stable, so OpenAlex's rank holds within.
    report.candidates.sort(key=lambda c: c.institution_match is False)
    readable = [c for c in report.candidates if c.institution_match is not False]
    for candidate in readable[:max_candidates]:
        _read_candidate(
            client,
            candidate,
            since=since,
            coauthors=coauthors,
            recent=recent,
            topics=topics,
        )
    report.network_calls = client.network_calls - before
    return report
