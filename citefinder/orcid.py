"""Check an ORCID iD against its public record.

Two questions:

1. **Is the iD well formed?** An iD ends in an ISO 7064 MOD 11-2 check digit,
   so a typo shows without a network call (`identifiers.valid_orcid`).
2. **Does it belong to the person named?** Only the record can say.
   `OrcidClient.personal_details` reads its public names and `compare_names`
   holds them against the name given.

The API is `GET https://pub.orcid.org/v3.0/{iD}/personal-details`:
anonymous, no token, and no contact identifier is sent. A 404 (no such
record) is cached as `None`, as the other sources cache theirs.

Verdicts (`OrcidVerdict`):

- `bad-checksum`: not a well-formed iD, or its check digit disagrees.
- `not-found`: well formed, but ORCID has no such record.
- `name-mismatch`: the record's family name is not the name's.
- `name-partial`: the family name matches and the rest differs, the names
  share a family word, the family name sits in the record's given names, or
  one of the record's other names matches.
- `name-absent`: the record hides its names, or shows no family name.
- `error`: the request failed; retry it, it says nothing about the iD.
- `ok`: the family name matches and the record's name, or one of its other
  names, matches the name (offline: the check digit passes; with no name:
  the record exists).

The rest of the package uses this module's public names only.
"""

from __future__ import annotations

import time
import unicodedata
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

import requests

from citefinder._base import (
    DEFAULT_BACKOFF_BASE,
    DEFAULT_MAX_RETRIES,
    DEFAULT_MAX_WAIT,
    DEFAULT_TIMEOUT,
    CachedJsonClient,
)
from citefinder.cache import JsonlCache, LayeredCache
from citefinder.fragments import match_names, name_tokens
from citefinder.identifiers import orcid_check_digit, orcid_id, valid_orcid

ORCID_BASE = "https://pub.orcid.org/v3.0"

# ORCID allows the public API 24 requests a second; a lookup is one at a time.
ORCID_MIN_INTERVAL = 0.25

__all__ = [
    "ORCID_BASE",
    "ORCID_MIN_INTERVAL",
    "OrcidCheck",
    "OrcidClient",
    "OrcidNames",
    "OrcidVerdict",
    "compare_names",
    "record_names",
    "verify_orcid",
]

# A personal-details payload as the API's JSON decodes. Not declared field by
# field: `record_names` reads four paths and tolerates any of them missing.
OrcidRecord = dict[str, Any]

_NAME_KEYS = ("given-names", "family-name", "credit-name")


def _trim_record(record: Any) -> Any:
    """A personal-details payload cut to the four paths `record_names` reads.

    The rest (the biography, visibility and source blocks, dates) is never
    read, and the shared cache is replayed into memory on every CLI call.
    Raises `ValueError` for a payload that is not a JSON object, so it is
    never cached: every later check of the iD would read it back.
    """
    if not isinstance(record, dict):
        raise ValueError("ORCID answered with something that is not a record")
    name = record.get("name")
    others = (record.get("other-names") or {}).get("other-name") or []
    return {
        "name": (
            {key: name.get(key) for key in _NAME_KEYS}
            if isinstance(name, dict)
            else None
        ),
        "other-names": {
            "other-name": [
                {"content": entry.get("content")}
                for entry in others
                if isinstance(entry, dict)
            ]
        },
    }


class OrcidVerdict(StrEnum):
    """What a check found, most actionable first."""

    BAD_CHECKSUM = "bad-checksum"
    NOT_FOUND = "not-found"
    NAME_MISMATCH = "name-mismatch"
    NAME_PARTIAL = "name-partial"
    NAME_ABSENT = "name-absent"
    ERROR = "error"
    OK = "ok"


FINDINGS = frozenset(
    {OrcidVerdict.BAD_CHECKSUM, OrcidVerdict.NOT_FOUND, OrcidVerdict.NAME_MISMATCH}
)
"""Verdicts that say the iD is wrong for the name, not merely unconfirmed."""


@dataclass
class OrcidNames:
    """The public names on a record. All blank when the record hides them."""

    given: str | None = None
    family: str | None = None
    credit: str | None = None
    other: list[str] = field(default_factory=list)

    @property
    def alternates(self) -> list[str]:
        """The credit name, then every other name."""
        return [n for n in (self.credit, *self.other) if n]

    @property
    def full(self) -> str:
        """Given and family names, in that order."""
        return " ".join(n for n in (self.given, self.family) if n)


@dataclass
class OrcidCheck:
    """One iD's verdict, with the record's names when it was read."""

    orcid: str  # as given
    verdict: OrcidVerdict
    url: str | None = None  # `https://orcid.org/<iD>` when well formed
    detail: str = ""
    names: OrcidNames | None = None

    def as_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["verdict"] = self.verdict.value
        return out


class OrcidClient(CachedJsonClient):
    """Reads ORCID's public API, anonymously, paced and cached.

    Sends no `mailto` and no contact: the public API asks for none.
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
        min_interval: float = ORCID_MIN_INTERVAL,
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
        # Without it the API answers in XML.
        self.session.headers["Accept"] = "application/json"

    @staticmethod
    def personal_details_url(orcid: str) -> str:
        """The request URL (and cache key) for an iD; `ValueError` if malformed."""
        bare = orcid_id(orcid)
        if bare is None:
            raise ValueError(f"not an ORCID iD: {orcid!r}")
        return f"{ORCID_BASE}/{bare}/personal-details"

    def personal_details(
        self, orcid: str, *, refresh: bool = False
    ) -> OrcidRecord | None:
        """The public personal-details record for `orcid`, or `None` on a 404.

        The record is cut to its names (`_trim_record`) before it is cached
        and returned. `orcid` is a bare iD or an `orcid.org` URL; every form
        shares one cache entry. The check digit is not checked here. `refresh`
        fetches the record again in place of the cached one. `ValueError`
        when the API's answer is not a record; nothing is cached then.
        """
        url = self.personal_details_url(orcid)
        return self._get(url, refresh=refresh, trim=_trim_record)


# --- names --------------------------------------------------------------------

# Words a name can end in that are not part of it.
_SUFFIXES = frozenset({"jr", "sr", "ii", "iii", "iv", "phd", "md"})


def _value(node: Any) -> str:
    """The text of an API `{"value": ...}` node; blank when it is null."""
    if not isinstance(node, dict):
        return ""
    value = node.get("value")
    return value.strip() if isinstance(value, str) else ""


def record_names(record: OrcidRecord) -> OrcidNames:
    """The given, family, credit, and other names on a personal-details record.

    A record whose owner keeps the name private comes back with `"name":
    null`, so every part is blank.
    """
    name = record.get("name") or {}
    others = (record.get("other-names") or {}).get("other-name") or []
    other = [
        content.strip()
        for entry in others
        if isinstance(entry, dict) and isinstance(content := entry.get("content"), str)
        if content.strip()
    ]
    return OrcidNames(
        given=_value(name.get("given-names")) or None,
        family=_value(name.get("family-name")) or None,
        credit=_value(name.get("credit-name")) or None,
        other=other,
    )


def _tokens(name: str | None) -> list[str]:
    """`name_tokens` without the suffixes (`Jr`, `PhD`)."""
    return [t for t in name_tokens(name or "") if t not in _SUFFIXES]


def _is_initial(token: str) -> bool:
    return len(token) == 1 and unicodedata.category(token) == "Ll"


def _surname(name: str) -> frozenset[str]:
    """The name's family name as tokens.

    `Family, Given` gives the words before the comma; any other order gives
    its last word.
    """
    head, comma, tail = name.partition(",")
    if comma and _tokens(tail):
        return frozenset(t for t in _tokens(head) if not _is_initial(t))
    words = [t for t in _tokens(name) if not _is_initial(t)]
    return frozenset(words[-1:])


def _given_agrees(given: list[str], ours: list[str]) -> bool:
    """Whether the record's given names fit ours: a shared word, an initial
    that one of ours begins with, or no given name at all."""
    if not given or set(given) & set(ours):
        return True
    return any(_is_initial(g) and any(o.startswith(g) for o in ours) for g in given)


def _alias(
    name: str, surname: frozenset[str], alternates: list[str]
) -> tuple[str | None, bool]:
    """The alternate that bears on `name`, and whether it matches it in full.

    The first alternate `match_names` matches strongly wins, then the first it
    matches at all, then the first that carries the family name.
    """
    matches = [(a, match_names(name, a)) for a in alternates]
    for wanted in ("strong", "weak"):
        for alternate, match in matches:
            if match == wanted:
                return alternate, True
    for alternate in alternates:
        if surname & set(_tokens(alternate)):
            return alternate, False
    return None, False


def compare_names(name: str, names: OrcidNames) -> tuple[OrcidVerdict, str]:
    """The name verdict for `name` against a record's names, with a detail.

    Judges the family name, since records split names in ways the fields do
    not promise: a whole name under given names, a middle name under family
    name. In order:

    - The name and the record's given and family names hold the same words,
      however the record splits them (a whole name under given names
      included): `ok`.
    - The record has no family name: `name-absent` when it shows no name at
      all, or when a given name or an other name matches; else a mismatch.
    - The name's family name is in the record's, and the names match
      (`fragments.match_names`: any order, initials, a middle name on one
      side) or one of the record's other names does: `ok`.
    - The family name matches and the rest differs, the family names share a
      word and the given names agree, the family name is among the record's
      given names, or an other name matches without the family name:
      `name-partial`.
    - Otherwise a mismatch.
    """
    ours = _tokens(name)
    family, given = _tokens(names.family), _tokens(names.given)
    theirs = set(family) | set(given)
    if ours and theirs == set(ours):
        return OrcidVerdict.OK, ""
    surname = _surname(name)
    alias, alias_matches = _alias(name, surname, names.alternates)
    aka = f"; also known as {alias}" if alias else ""
    if not family:
        if not given and not alias:
            return OrcidVerdict.NAME_ABSENT, "the record shows no public name"
        detail = f"record: {names.given or '(none)'} (no family name){aka}"
        if set(given) & set(ours) or alias:
            return OrcidVerdict.NAME_ABSENT, detail
        return OrcidVerdict.NAME_MISMATCH, detail
    detail = f"record: {names.full}"
    family_match = bool(surname & set(family))
    if family_match and match_names(" ".join(ours), " ".join(given + family)):
        return OrcidVerdict.OK, ""
    if family_match and alias_matches:
        # The record's owner lists the name as one of theirs.
        return OrcidVerdict.OK, f"{detail}; matches other name {alias}"
    shared = bool(set(family) & set(ours)) and _given_agrees(given, ours)
    if family_match or shared or surname & set(given) or alias:
        return OrcidVerdict.NAME_PARTIAL, detail + aka
    return OrcidVerdict.NAME_MISMATCH, detail + aka


# --- the check ------------------------------------------------------------------


def verify_orcid(
    orcid: str,
    name: str | None = None,
    client: OrcidClient | None = None,
    *,
    offline: bool = False,
    refresh: bool = False,
) -> OrcidCheck:
    """Check `orcid`'s form, then its record, then the record's names.

    `name` is the person the iD is given for; without it, a record that
    exists is `ok`. `offline` stops after the check digit. `client` defaults
    to an uncached `OrcidClient`. A failed request is an `error` verdict, not
    an exception.
    """
    bare = orcid_id(orcid)
    if bare is None:
        return OrcidCheck(
            orcid, OrcidVerdict.BAD_CHECKSUM, detail="not a well-formed ORCID iD"
        )
    url = f"https://orcid.org/{bare}"
    if not valid_orcid(bare):
        expected = orcid_check_digit(bare.replace("-", "")[:15])
        detail = f"check digit {bare[-1]}, expected {expected}"
        return OrcidCheck(orcid, OrcidVerdict.BAD_CHECKSUM, url, detail)
    if offline:
        return OrcidCheck(orcid, OrcidVerdict.OK, url, "check digit only (offline)")
    client = client if client is not None else OrcidClient()
    try:
        record = client.personal_details(bare, refresh=refresh)
    except (requests.RequestException, ValueError) as exc:
        return OrcidCheck(orcid, OrcidVerdict.ERROR, url, f"request failed: {exc}")
    # A cache written before payloads were checked can hold one.
    if record is not None and not isinstance(record, dict):
        detail = "the cached record is not a record; fetch it again (refresh)"
        return OrcidCheck(orcid, OrcidVerdict.ERROR, url, detail)
    if record is None:
        detail = "ORCID has no record for this iD"
        return OrcidCheck(orcid, OrcidVerdict.NOT_FOUND, url, detail)
    names = record_names(record)
    if not name or not _tokens(name):
        return OrcidCheck(orcid, OrcidVerdict.OK, url, "no name to compare", names)
    verdict, detail = compare_names(name, names)
    return OrcidCheck(orcid, verdict, url, detail, names)
