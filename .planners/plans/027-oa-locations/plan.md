---
id: 27
slug: oa-locations
status: done
branch: feature/027-oa-locations
created: 2026-12-11T16:02:03-08:00
concluded: 2026-12-14T13:34:59-08:00
pr: https://github.com/gitronald/citefinder/pull/107
---

# List a work's open-access locations from its OpenAlex record

## Plan

### Problem

`OpenAlexClient.lookup_doi` returns a work's `best_oa_location`, its `locations`,
and `open_access.oa_url`, and nothing in citefinder reads them. A caller that
wants an open copy of a work has to pick through the record itself: which
location is best, whether a location has a PDF or only a landing page, which
version it is, and which URLs repeat.

This plan adds one helper that turns a looked-up work into an ordered list of
places an open copy may be.

### The helper

In `citefinder/openalex.py`, exported from the package:

```python
@dataclass(frozen=True)
class OALocation:
    url: str
    kind: Literal["pdf", "landing"]
    version: str | None   # "publishedVersion" | "acceptedVersion" | "submittedVersion"
    license: str | None
    source: str | None    # the host or repository's display name

def oa_locations(work: OpenAlexWork) -> list[OALocation]: ...
```

A synthetic work:

```json
{"doi": "https://doi.org/10.5555/example.1",
 "best_oa_location": {"is_oa": true, "version": "acceptedVersion", "license": "cc-by",
   "pdf_url": "https://repo.example.org/1.pdf",
   "landing_page_url": "https://repo.example.org/1",
   "source": {"display_name": "Example Repository"}},
 "locations": [
   {"is_oa": false, "version": "publishedVersion",
    "landing_page_url": "https://doi.org/10.5555/example.1",
    "source": {"display_name": "Journal of Examples"}},
   {"is_oa": true, "version": "acceptedVersion", "license": "cc-by",
    "pdf_url": "https://repo.example.org/1.pdf",
    "landing_page_url": "https://repo.example.org/1",
    "source": {"display_name": "Example Repository"}},
   {"is_oa": true, "version": "submittedVersion",
    "pdf_url": "https://preprints.example.org/1.pdf",
    "source": null}],
 "open_access": {"is_oa": true, "oa_url": "https://repo.example.org/1.pdf"}}
```

gives, in order: the repository's PDF, the preprint's PDF, then the
repository's landing page. The journal's location is closed and is left out.

### Decisions

1. **Only open locations.** A location whose `is_oa` is not true is skipped. The
   best location is taken as open whatever its flag, since OpenAlex names it as
   the best open one.
2. **Order.** The best location's URLs come first. After them, every PDF before
   every landing page, and within each kind published before accepted before
   submitted before a version that is missing or unknown. Locations that tie
   keep the record's order.
3. **`open_access.oa_url` is a fallback entry.** When no location carries it, it
   is added last, as a `pdf` when its path ends in `.pdf` and a `landing`
   otherwise, with no version, license, or source.
4. **Duplicates are removed by URL**, keeping the first.
5. **No network.** The helper reads a record already fetched. It does not check
   that a URL answers, and it does not fetch anything.
6. **A record with none of the three fields returns an empty list**, as does one
   whose fields are null. Nothing raises on a missing key.
7. **Other open-access indexes are out of scope.** Whether to add a second
   source of locations is a later question, for when there is a measure of how
   many works OpenAlex misses.

### Order

1. Tests in `tests/test_openalex.py`, on synthetic works: the example above, the
   order rules, the fallback entry, duplicates, a closed work, and a record with
   the fields missing or null.
2. The dataclass and the helper, with their exports and a README line.
3. A changelog entry under `[Unreleased]`.

### Out of scope

- Fetching a location. That is the caller's, with whatever client it uses.
- A command for it. The helper is a library function until something needs one.

## Log

- **2026-12-11T16:02:30-08:00** — Activated.
  - Branch: `feature/027-oa-locations`
  - Base: `dev` at `2dc146c`
  - Worktree: `.worktrees/027-oa-locations`
  - PR: pending
- **2026-12-11T16:04:10-08:00** — Built as planned: OALocation and oa_locations in citefinder/openalex.py, exported from the package, with tests on synthetic works written first and seen to fail on the missing import. One reading settled while building: a location with both URLs gives its PDF entry before its landing entry, and for locations other than the best one each entry is ranked on its own, so every PDF still comes before every landing page. Checks on the branch: ruff, pyrefly, and pytest (1,129 passed, 98.7 percent coverage).
- **2026-12-11T16:04:15-08:00** — PR opened: https://github.com/gitronald/citefinder/pull/107
- **2026-12-11T16:04:25-08:00** — Implemented: 2 commits ahead of `dev`.
- **2026-12-14T13:35:27-08:00** — Close review gate run at medium (correctness, plus reuse and simplification); dev merged into the branch once, and the checks passed at 64626eb: ruff, ruff format --check, pyrefly, and pytest (1,130 passed, 98.72 percent coverage).
  - Review follow-up: raised three. A malformed oa_url made urlsplit raise ValueError out of oa_locations; fixed in 273d2e8, where a URL that does not parse is classified landing, with a regression test. OALocation and oa_locations sat out of order in the two __all__ lists; sorted in 1142892. Conscious no-ops: a None entry inside locations and a non-dict source (both outside the typed record shape), extensionless PDF URLs classed landing (the plan's own rule for oa_url), and a style-only rewrite of the dedup loop.

## Retrospective

- Built as specified in one commit; the seven decisions held without change. The one
  reading settled while building (a location's PDF entry before its landing entry,
  each ranked on its own) fit the spec's "every PDF before every landing page".
- "Nothing raises" was written about missing keys, and the tests covered only those.
  The review found a present but malformed value (an `oa_url` that `urlsplit` rejects)
  that still raised. A pure reader over outside data should be tested with bad
  values as well as absent ones.
- The `oa_url` rule classes a PDF by its path suffix, so an extensionless PDF URL
  (arXiv's `/pdf/<id>`) comes out `landing`. That is the plan's rule, kept; a caller
  that fetches the URL learns the real type.
- A sorted-`__all__` lint (ruff's RUF022) would have caught both ordering nits before
  review.
