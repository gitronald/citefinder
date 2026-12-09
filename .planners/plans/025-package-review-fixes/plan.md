---
id: 25
slug: package-review-fixes
status: done
branch: feature/025-package-review-fixes
created: 2026-12-09T12:21:35-08:00
concluded: 2026-12-09T14:22:11-08:00
pr: https://github.com/gitronald/citefinder/pull/104
---

# Fix the findings from the package review

## Plan

### Problem

A static review of `dev` at `6eca937` read the whole package in three passes
(clients and infrastructure, domain logic, and the CLI with docs and repo
hygiene) and returned 62 findings: 27 bugs, a handful of optimizations, a
little dead code, and doc drift. The review ran no tests, so each finding is a
claim to check, not a fact. This plan fixes the ones that hold.

Finding numbers below are `pass.finding` (2.1 is pass 2, finding 1).

### Decisions

1. **Everything goes in one branch and one PR**, in atomic commits, one
   finding or one tight group per commit.
2. **Each finding is checked against the code before it is fixed.** A bug gets
   a failing test first. A finding that does not hold is skipped and listed in
   the Log and the PR body with the reason.
3. **No default cache root under the working directory.** `verify` and
   `build-bib` used `data/citefinder/` under the working directory when no
   root was set. A tool cannot know that a `data/` folder there is wanted, and
   the default made a bib's files depend on where the command was run. With no
   root set (`--cache-dir`, `CITEFINDER_CACHE_DIR`, `cache_dir` in the project
   or user config) these commands stop with an error that names the ways to
   set one and the line that keeps an existing `data/citefinder/` working
   (`cache_dir = "data/citefinder"`). `verify --out` alone still serves a
   verify run. Single lookups keep `~/.cache/citefinder/`. This is a breaking
   change and is recorded as one in the changelog.
4. **A bib's folder has one owner (3.2).** The folder name stays
   `<bib-dir>[-<bib-stem>]`. On first use the folder records the bib's
   absolute path in a marker file; a different bib that resolves to the same
   folder stops with an error naming both bibs and the `--cache-dir` and
   `--out` ways out. A folder with no marker is adopted by the first bib that
   uses it, so existing folders keep resolving.
5. **Measured rules are fixed as bugs, with unit tests only.** 2.5 and 2.6
   (fragment checks), 2.11 (`_strip_markup`), and 2.15 (name tokenizing in the
   person lookup) touch code whose thresholds were set by measurement. None of
   the fixes changes a threshold or a matching rule, and none is checked
   against live records here. 2.11 also updates `docs/build-bib.md`.
6. **Public names with no internal consumer stay** (1.17, 2.19). Removing one
   is an API change and is out of scope.

### Scope, in implementation order

**A. Bugs that can write wrong data back**

- 2.1, 2.8 `identifiers.py`: an unrecognized value is returned changed
  (query, fragment, or trailing slash stripped) or as `None`; service text in
  a URL's path is taken for its host; an overlong Scholar `user` is truncated
  and accepted.
- 2.2 `verify.py`: a chapter's ISBN suggestion names `title` for the
  `booktitle` value.
- 2.3 `books.py`: a full title built from a catalog title and a retailer-only
  subtitle is offered with the title's source and confidence.
- 2.6 `fragments.py`: two different ORCID URLs ending in `/` compare equal.
- 2.5 `fragments.py`: a work listing both profiles counts as identity
  evidence when it lies past the anchor's fetched pages.
- 3.2 and decision 3 `cli.py`: the cache root and the bib folder.
- 3.8 `cli.py`: cache discovery reads `provenance.jsonl` as a cache;
  `cache compact --write` on a file with no readable cache rows empties it.

**B. Cache integrity**

- 1.1 a unique temporary file per `write_records` call.
- 1.2 inventory and merge choose the same winner for a key.
- 1.3 a failed or headerless quota refresh must not persist an old snapshot.
- 1.5 a non-string key is skipped in replay; `source_for_key` survives an
  invalid host.
- 1.9 an SRU diagnostic from the LoC gateway is an error, not a cached miss.
- 3.4 a merge rewrites an existing shared file whose rows all route elsewhere.

**C. Robustness and reporting**

- 2.4 a malformed source author name leaves the surname unknown.
- 2.10 the ISBN path is chosen before the chapter's author is parsed.
- 1.4 a non-dict ORCID payload is not cached, and a cached one is `error`.
- 2.7 one OpenAlex title accessor for search and adapter.
- 2.9 a generated key takes only key-safe characters from the year.
- 2.11 one closing tag accounts for one opening tag.
- 3.5 `ratelimit` resolves contact, retries, and pacing like other commands.
- 3.6 `isbn` resolves unset pacing per source.
- 3.7, 3.10 `verify` counts and reports what it actually did.
- 3.3 the packaged given-names recipe honors a superseding miss and the
  shared fallback, and counts compared entries separately.
- 1.6, 1.7, 1.8 inventory and drift route by parsed host and path; drift
  picks the envelope arm by `message-type`.

**D. Optimization**

- 1.10 / 3.1 one pass over the inputs for `cache merge`.
- 1.11 replay streams records; 1.12 `_rank` serializes only on a tie.
- 2.12 OpenAlex authors are parsed only when they are needed.
- 2.13 the package version is resolved once per build.
- 3.14 `authors-from-cache` decodes the primary cache once.
- 2.15 names are tokenized once per query in the person lookup.

**E. Simplification and dead code**

- 1.14 `loc._subs`; 1.15 `_cache_key`; 3.19 `_verify_out_dir` and two
  coverage exclusions nothing matches; 2.17 an unused tuple member and an
  unreachable branch; 1.13 a shared constructor for the two book clients;
  2.14 one Crossref date reader; 2.16 title-query normalizing done once;
  3.15 three small CLI duplications; 2.18 `bib_table` passing its schema;
  1.16, 2.21 duplicated tests.

**F. Docs**

- 3.17 the contributor guide points at the README's configuration reference
  instead of repeating it, and its relative links resolve.
- 3.11 OpenAlex contact and pacing text agrees with `docs/openalex.md`.
- 3.12, 3.13, 3.16 skill, help, and README text match what `build-bib`,
  `verify`, `orcid`, `person`, and the flags do.
- 3.9 the merge text says which inputs are replaced.
- 3.18 history narration is trimmed from current instructions.
- 1.18 to 1.22, 2.20 docstrings that disagree with the code.
- The README, skill, and changelog for decisions 3 and 4. The skill body's
  `metadata.version` is bumped.

### Checks

`uv run pytest`, `uv run ruff check`, `uv run ruff format --check`, and
`uv run pyrefly check` pass on the branch after the base is merged in.
`citefinder install --check` reports no stub drift.

### Out of scope

- Removing or renaming public names (decision 6).
- Re-measuring any threshold or source behavior against live APIs.

## Log

- **2026-12-09T12:22:24-08:00** — Activated.
  - Branch: `feature/025-package-review-fixes`
  - Base: `dev` at `6d058f5`
  - Worktree: `.worktrees/025-package-review-fixes`
  - PR: pending
- **2026-12-09T12:28:25-08:00** — PR opened: https://github.com/gitronald/citefinder/pull/104
- **2026-12-09T12:44:15-08:00** — Work finished. Every finding in scope was checked against the code first, and all held, so none was skipped; 1.17 and 2.19 stay as decided. Checks at `32340ae` (the base had not moved, so no merge was needed): 1045 tests pass with 98.74% coverage, ruff check and format clean, pyrefly 0 errors, `citefinder install --check` ok after regenerating the stub for skill 1.6.0.
    - Not checked against live records: 2.5 (ORCID comparison in fragments), 2.6 (a record that lists both profiles), 2.11 (key year), and 2.15 (person tokenizing) have unit tests only, as decided. No network call was made in this plan.
    - Beyond the findings: with no cache root, the shared fallback of `verify --out` is the lookup default under the user cache directory; `authors-from-cache` takes author IDs from each key's current value, not from every row; `config` lists sources from `_SOURCES` and prints a `bib files:` line; `verify` labels an entry that made no lookup `n/a`; `AgentContactClient` and `cache_hits` are new on the clients; tests run with `HOME` pointed at a temporary directory.
    - The owner marker adopts a folder with no marker, or one whose recorded bib no longer exists, and refuses only a different bib that is still there.
    - 3.3: the recipe reads the shared file under the run's own and keys by the requested DOI; it does not import `build.cached_lookups`, to stay on public names. A DOI holding `%`, `#`, or `?` is not re-encoded there.
    - 3.18: the four skill-version notes under Unreleased became one (1.6.0); released entries are untouched.
- **2026-12-09T12:44:20-08:00** — Implemented: 28 commits ahead of `dev`.
- **2026-12-09T12:52:58-08:00** — Reactivated: back to active after review.
- **2026-12-09T12:53:28-08:00** — At the owner's request, the no-cache-directory error, the README, the skill, and the changelog now lead with `[tool.citefinder]` in `pyproject.toml` and name `citefinder.toml` as the form for a repo with no `pyproject.toml`. Support for both is unchanged.
- **2026-12-09T13:35:22-08:00** — At the owner's request, each signal's record value moved from the key `crossref` to `source` in `results.json` and `Result.signals`: the old name was wrong for an OpenAlex run. A breaking change for a reader of that key; noted in the changelog.
- **2026-12-09T13:59:50-08:00** — At the owner's request, the owner marker of decision 4 is removed: it recorded an absolute path, which does nothing for a collaborator on a shared cache root and puts a home-directory path there. Finding 3.2 is now fixed in the docs only: the README, the skill, and the contributor guide say that two bibs in same-named directories share a folder and that nothing detects it. Plan 026 takes up the naming. The requirement of decision 3 (no default cache root) stays. 1041 tests pass with 98.74% coverage; ruff and pyrefly clean.
- **2026-12-09T14:23:06-08:00** — Review gate before the merge, at medium (a correctness pass and a reuse and efficiency pass, each candidate then checked against the code). `dev` was merged in first. 1098 tests pass with 98.74% coverage; ruff check, ruff format, and pyrefly are clean; `citefinder install --check` is ok.
  - Review follow-up: twelve candidates were raised. Four were fixed. (1) `_guard` in `identifiers.py` tested for a not-applicable token only on the value as typed, a regression from the 2.1 fix: `normalize_linkedin("none/")` returned a profile URL for `none` where `dev` returned `None`. A token now counts as typed or once cleaned, and a value that cleans to nothing (`/`, `#`) is returned as typed; three parametrized tests. (2) The given-names recipe called `.startswith` on a key that is not a string; it skips one now, and the recipe test's cache holds such a row. (3) One README sentence still gave OpenAlex a polite pool. (4) The changelog said `cache merge` reads the tree once, and `strays` reads each shared file a second time; the entry says so now.
  - Conscious no-ops: `normalize_scholar` parses its host inline with no port check, and `_host_kind` accepts any host that starts with `scholar.google.` (older than this branch; moving it onto `_after_host` needs a host pattern for the regional hosts). The first branch of `compare_book` labels a title-plus-subtitle suggestion by the subtitle's source alone (not touched here, and the pairing it needs does not come out of the merge order). `build.py` reads an OpenAlex title as `title` then `display_name`, the adapters the other way (both older than this branch; 2.7 covered search and the adapter).
  - Rejected: an SRU diagnostic ending `isbn` in a traceback (every failed request there does), the umask read in `write_records` (no threads in the package), `build_title_query` without a caller (decision 6), and two repeated reads that cost under a microsecond.
  - The review was posted on the PR.

## Retrospective

- All 62 findings held when checked against the code, so the "skip what does
  not hold" path of decision 2 was never used. A review that reads the code
  without running it was reliable here; the cost was in the fixes, not in
  sorting true findings from false ones.
- Decision 4 (the owner marker) was built, reviewed, and then removed the same
  day: recording a bib's absolute path does nothing for a collaborator on a
  shared root and puts a home-directory path there. The question it answered
  (what names a bib's folder) was a design question and went to plan 026. A
  fix that needs a new file on disk is a sign the finding wants its own plan.
- Two changes came from the owner after the work was marked implemented and
  were not in the review at all: the `crossref` key renamed to `source`, and
  the cache-root guidance leading with `pyproject.toml`. One branch for 62
  findings made room for them, and also made a diff of about 2,000 lines that
  no single reading covers.
- The gate before the merge found a regression in a fix: 2.1 stopped
  `identifiers.py` from changing values it cannot parse, and in doing so let
  `none/` through as a handle. The fix's own tests covered the tokens as
  typed only. A fix that moves a check earlier or later needs a test for the
  inputs the old position caught.
- Left open, with no plan that owns them: the Scholar host match by prefix,
  the source label on a title-plus-subtitle suggestion, and the two orders in
  which an OpenAlex title is read. Each is older than this branch and is
  described in the final Log entry.
