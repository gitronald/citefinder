"""Measure how often a family name split from an OpenAlex name string
disagrees with Crossref's `family`, on works both caches hold.

    uv run python .planners/plans/023-build-bib-from-records/measure_name_splits.py \
        <openalex.jsonl> <crossref.jsonl> [<crossref.jsonl> ...]

Authors are paired by position, on works where the two sources list the same
number of people. Names are compared with `name_tokens`, so case, diacritics,
and a hyphen against a space do not count as disagreement. Prints counts
only, never a name.
"""

import sys
from collections import Counter
from pathlib import Path
from typing import Any

from citefinder.build import split_name
from citefinder.cache import read_records
from citefinder.fragments import name_tokens

OPENALEX = "https://api.openalex.org/works/doi:"
CROSSREF = "https://api.crossref.org/works/"
HYPHENS = str.maketrans({"‐": "-", "‑": "-"})
VARIANTS = ("byline", "profile name")


def lookups(paths: list[Path], prefix: str) -> dict[str, Any]:
    """Records by lower-cased DOI, for the DOI lookups that found one."""
    found: dict[str, Any] = {}
    for path in paths:
        for row in read_records(path):
            key, value = row["key"], row["value"]
            if key.startswith(prefix) and value:
                found[key[len(prefix) :].lower()] = value
    return found


def split_family(name: str) -> tuple[str, ...]:
    """The family name `split_name` gives, as comparable tokens."""
    split = split_name(" ".join(name.translate(HYPHENS).split()))
    return name_tokens(split.split(",")[0].strip("{}"))


def shape(name: str) -> str:
    if "," in name:
        return "inverted at a comma"
    return "two words" if len(name.split()) == 2 else "one, or three or more words"


def main() -> None:
    openalex = lookups([Path(sys.argv[1])], OPENALEX)
    envelopes = lookups([Path(p) for p in sys.argv[2:]], CROSSREF)
    counts: Counter[str] = Counter()
    for doi, work in openalex.items():
        record = (envelopes.get(doi) or {}).get("message")
        if record is None:
            continue
        counts["works in both"] += 1
        listed = record.get("author") or []
        people = [a for a in listed if a.get("family")]
        ships = work.get("authorships") or []
        if not people or len(people) != len(listed) or len(people) != len(ships):
            counts["works skipped: author lists differ"] += 1
            continue
        counts["works compared"] += 1
        wrong_in_work = dict.fromkeys(VARIANTS, False)
        for person, ship in zip(people, ships, strict=True):
            want = name_tokens(person["family"])
            names = {
                "byline": ship.get("raw_author_name") or "",
                "profile name": (ship.get("author") or {}).get("display_name") or "",
            }
            counts["authors"] += 1
            for variant, name in names.items():
                if not name:
                    counts[f"{variant}: missing"] += 1
                    continue
                got = split_family(name)
                counts[f"{variant}: {shape(name)}"] += 1
                if got == want:
                    continue
                wrong_in_work[variant] = True
                counts[f"{variant}: disagrees"] += 1
                counts[f"{variant}: {shape(name)}: disagrees"] += 1
                if got and len(want) > len(got) and want[-len(got) :] == got:
                    counts[f"{variant}: disagrees: compound family name cut short"] += 1
        for variant, wrong in wrong_in_work.items():
            counts[f"{variant}: works with a disagreement"] += wrong
    for key in sorted(counts):
        print(f"{counts[key]:6}  {key}")
    for variant in VARIANTS:
        n = counts["authors"] - counts[f"{variant}: missing"]
        if n:
            wrong = counts[f"{variant}: disagrees"]
            print(f"{variant}: {wrong}/{n} authors = {wrong / n:.1%}")


if __name__ == "__main__":
    main()
