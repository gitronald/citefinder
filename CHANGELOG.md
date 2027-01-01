# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- `citefinder pmc` finds an article's full-text files in NCBI's PMC Cloud
  Service, the public store PubMed Central offers programs, by PMCID or by
  the article's link. It prints each version with its license, whether it is
  the published article, an accepted manuscript, or a submitted preprint,
  whether it is retracted, and the addresses of its PDF, XML, and plain text
  (`--json` for the parsed versions and locations). Most articles whose only
  open copy is a PubMed Central page are not in the store. Requests are
  anonymous, paced by `PMC_MIN_INTERVAL` (`[pmc]` in the config), and cached
  under `pmc.jsonl`, which `cache stats`, `merge`, and `compact` route like
  the other sources.
- `PmcClient`, `PmcVersion`, `pmcid_from` (the PMCID on an OpenAlex record),
  and `pmc_locations` (the files as `OALocation` entries, to join to what
  `oa_locations` returns) for the same in Python. No full text is fetched.
- The `use-citefinder` skill covers finding full-text files

### Changed

- `OALocation.kind` can be `xml`. Only `pmc_locations` returns it;
  `oa_locations` is unchanged.

## [0.17.1] - 2026-12-30

### Changed

- Maintenance only: the test and release workflows, the development tooling, and the
  locked dependencies are brought up to date. The package's commands, Python API, and
  requirements are unchanged.

## [0.17.0] - 2026-12-15

### Added

- `citefinder worldbank` searches the World Bank Documents & Reports
  catalog by title words, a report number (`--report`), or a guid or
  `documents.worldbank.org` link (`curated/...` or `documentdetail/...`,
  with `--guid`), and prints each
  document's title, report number, type, date, series, authors, owning
  unit, DOIs, and links (`--json` for the parsed records). A title search
  returns candidates; only a guid or a link identifies a document.
  `--offline` answers from the cache only. Requests are anonymous, paced
  at one a second (`WORLDBANK_MIN_INTERVAL`, `[worldbank]` in the config),
  and cached under `worldbank.jsonl`, which `cache stats`, `merge`, and
  `compact` route like the other sources.
- `WorldBankClient` (`search`, `search_page`, `by_guid`, `by_url`),
  `WbDocument`, and `parse_wds` for the same in Python
- The `use-citefinder` skill covers World Bank documents, including how to
  read a match
- `citefinder uninstall [--local] [--yes]` removes the skill stub citefinder
  generated, and nothing else; without `--yes` it lists what it would remove

### Changed

- Docs: README and the skill-packaging rule lead with the per-repo setup (`uv add citefinder`, `uv run citefinder install --local`); the global install is an aside
- Requires pkgskills 0.8.0 or later. `install --local` now warns, and
  `install --check` notes, when the repo carrying the stub does not depend on
  citefinder
- Dependencies: typer 0.29 (which now requires pydantic) and polars 2.2

## [0.16.0] - 2026-12-14

### Added

- `oa_locations(work)` lists the places an open copy of a looked-up work may
  be, as `OALocation` records (`url`, `kind`, `version`, `license`, `source`),
  from the `best_oa_location`, `locations`, and `open_access.oa_url` fields
  that `OpenAlexClient.lookup_doi` already returns. The best location comes
  first, then PDFs before landing pages and published before accepted before
  submitted, with duplicate URLs dropped. It makes no request.
- `citefinder --version` and `citefinder -V` print `citefinder <version>` on
  one plain line and exit, before any other option or command is read.

## [0.15.0] - 2026-12-09

### Added

- OpenAlex author profiles. `OpenAlexClient.lookup_author` fetches
  `/authors/{id}` by OpenAlex author ID (bare, or the URL a work's authorships
  carry) or by ORCID, cached in the same JSONL file as works with 404s
  remembered. Every form of an ID shares one cache entry; an ORCID lookup also
  files the profile under its ID.
- `citefinder author <id-or-orcid>` prints a profile's `id`, `display_name`,
  `display_name_alternatives`, `orcid`, `works_count`, and
  `last_known_institutions` as JSON (`--raw` for the whole record).
  `AuthorProfile` and `openalex_to_author` give the same projection in the
  library.
- `citefinder authors-from-cache <openalex.jsonl>` fetches the profile of every
  distinct author on the DOI lookups in a cache, such as a `verify` run's, and
  prints one tab-separated row per author. It is cache-first, stores what it
  fetches in that file, and reads the shared cache as a read-only fallback
  (`--no-fallback` to turn that off).
- `OpenAlexAuthorProfile` in `citefinder.models`, with coverage from a survey
  of 531 profiles, and an `openalex-author` kind in `citefinder drift`.
- The `use-citefinder` skill documents the two commands in its
  `given-names` reference: when a profile is worth fetching, and that it
  informs a byline check and never rewrites a name by itself.
- Fragmented author profiles. `citefinder author-fragments <id-or-orcid>`
  searches OpenAlex for other profiles under a compatible name (any order,
  initials, diacritics folded), sets aside those with a different ORCID, and
  compares the works of the rest with the anchor's. Each candidate gets a
  verdict (`likely-fragment`, `possible`, `different`, or `unchecked`) with
  its evidence: duplicate titles and which record carries the DOI, shared
  co-authors, shared fields and institutions. The JSON report also counts
  every profile returned and gives the requests made and the credit balance
  before and after. `--max-searches` and `--max-candidates` cap the cost,
  `--all` lists every candidate, and `--refresh` refetches. `find_fragments`
  and `FragmentReport` are the library form, with `match_names`, `assess`, and
  `same_name_pairs` in `citefinder.fragments`.
- `citefinder authors-from-cache --same-names` prints the pairs of author IDs
  in a cache whose names match in full, in place of the table, and the default
  run's summary counts them.
- `OpenAlexClient.search_authors` and `author_works`, with
  `author_search_page` and `author_works_page` for the whole page. Search
  results keep six summary fields, and each works page is trimmed to the
  fields a comparison reads before it is cached.
- `OpenAlexAuthorSearchPage` in `citefinder.models`, an
  `openalex-author-search` kind in `citefinder drift`, and `AuthorWork`,
  `WorkAuthor`, and `openalex_to_author_work` in `citefinder.adapters`.
- The `use-citefinder` skill covers the fragment check in its
  `given-names` reference: when to run it, how to read each verdict, and what
  it costs.
- `citefinder build-bib <bib>` builds a `.bib` from cached Crossref and
  OpenAlex records, with no network. It reads a DOI list (`dois.txt` in the
  directory `verify` uses for that bib, or `--dois`), takes Crossref's fields
  where Crossref has the DOI and OpenAlex's where it does not or lacks a
  field, and writes the bib plus a `provenance.jsonl` there. A DOI whose
  lookup is not cached is an error that names the lookup command.
- Per-field provenance. Every built field carries its source, its record
  path, and a label: `copied`, `normalized`, `inferred` (a family name split
  from an OpenAlex name string, a print year chosen over an online one, a
  title's case restored, a type mapping, an issue label dropped as a date,
  the DOI looked up kept over the record's), or `override`. An inferred field keeps the record's value and what the other
  source gave. The command lists each inferred field with its reason, and
  `--strict` fails, writing nothing, when there is one.
- Corrections for `build-bib`. `overrides.toml` beside the DOI list holds
  checked fixes keyed by DOI, each with a `field` (`author.N` for one author),
  a `value`, a required `reason`, and optionally the `was` it corrects, which
  makes a correction whose record has changed a warning.
- `citefinder.build`: `build_bib`, `build_entry`, `render_bib`, `Build`,
  `BuiltEntry`, and `BuiltField` (also importable from `citefinder`), with
  `cached_lookups`, `read_dois`, `load_overrides`, and `provenance_row`.
- [docs/build-bib.md](docs/build-bib.md): the field table, the labels, how
  often each rule fires on a build of 171 cached lookups, and the measured
  rate at which a name split from OpenAlex disagrees with Crossref's `family`
  (6 of 529 authors).
- The `use-citefinder` skill covers `build-bib` as a sixth core
  operation, with a `build-bib` reference for the labels and the corrections
  file.
- `citefinder.identifiers`: canonical URL forms for the identifiers and
  profile links a person record carries (ORCID, Google Scholar, LinkedIn,
  Bluesky, Threads, Twitter/X, and a website), from a bare iD or handle, a
  URL with a tracking query, or a link a mail gateway rewrote
  (`unwrap_defended`). A value that cannot be parsed comes back unchanged,
  and only a not-applicable token (`n/a`, `none`, `-`) becomes `None`.
  `valid_orcid` checks an iD's check digit offline, and `misplaced` names
  the kind a URL belongs to when it was given as another (a LinkedIn URL
  given as a website). Standard library only.
- `citefinder orcid <iD> [--name <name>]` checks an ORCID iD: its check
  digit, its public record (`/v3.0/{iD}/personal-details`, anonymous, cached,
  404s remembered), and the record's names against `--name`, judged on the
  family name. Verdicts: `ok`, `name-partial`, `name-absent`,
  `name-mismatch`, `not-found`, `bad-checksum`, and `error`; `--offline`
  stops after the check digit. `OrcidClient` and `verify_orcid` are the
  library form.
- `citefinder person <name>` lists the OpenAlex author profiles under a
  name with what tells namesakes apart: each one's ORCID, last known
  institutions, works count, how well its names match (`name_match`, and
  `display_name_match` for the preferred spelling alone), and, for the
  leading candidates, topics and recent works. `--institution` reads the
  profiles at a matching institution first (whole words of its name, in
  order), `--since` limits the recent works, and `--coauthor-of`
  (repeatable) lists the works shared with a named person, each marked
  `strong` or `weak` by how firmly that name matched. `find_person` is the
  library form.
- `citefinder ror <organization>` matches a name or a whole affiliation
  string with ROR's affiliation matcher and prints the ranked candidates
  with ROR id, name, website, domains, country, score, matching type,
  aliases, the Wikidata QID ROR records, and whether ROR chose one.
  Anonymous requests are paced at one per six seconds; a ROR client id
  (`--client-id`, `ROR_CLIENT_ID`, or `client_id` under `[ror]` in the user
  config) lifts that. `RorClient` is the library form.
- `citefinder wikidata <organization>` searches Wikidata labels and aliases
  and prints each hit's QID, label, description, how it matched, official
  website (P856), countries (P17), and ROR id (P6782). `WikidataClient` is
  the library form.
- `[orcid]`, `[ror]`, and `[wikidata]` config sections (`max_retries`,
  `min_interval`, and the ROR `client_id`), with `ORCID_*`, `ROR_*`, and
  `WIKIDATA_*` env names. A `client_id` is kept out of a project config, as
  an `api_key` is. The cache commands route the new sources' rows by host.
- The `use-citefinder` skill covers the people and organization lookups as a
  seventh core operation. With the changes above and below, the skill is now
  1.6.0.

### Changed

- `citefinder doi` and `citefinder crossref doi` reduce a `https://doi.org/`
  URL or a `doi:` label to the bare DOI before the lookup, as `verify` does,
  so every spelling of a DOI shares one cache entry and `build-bib` finds it.
  A lookup cached earlier under a URL spelling is not reused.
- **Breaking:** `verify` and `build-bib` no longer default to
  `data/citefinder/` under the working directory. With no cache directory set
  they exit 2 and name the ways to set one: `--cache-dir`,
  `CITEFINDER_CACHE_DIR`, or `cache_dir` in a project config (`[tool.citefinder]`
  in `pyproject.toml`, or a `citefinder.toml` where there is none) or the user
  config. `cache_dir = "data/citefinder"` in a project config keeps the old
  folder. `verify --out` still needs no root, and its fallback is then the
  shared cache under `~/.cache/citefinder/`.
- **Breaking:** each signal in `results.json` (and in `Result.signals`) holds
  the record's value under `source`, where it was `crossref` whichever source
  answered. A reader of `signals.<name>.crossref` needs the new key.
- `verify` labels each entry `net`, `hit`, or `n/a` (no lookup was made), and
  its summary counts the requests and cache hits that happened. It names the
  cache file only when the run wrote one.
- `citefinder config` lists every source and the root `verify` and
  `build-bib` would use.
- `cache merge` merges every source in one pass over the cache tree, not
  one pass per source, and `authors-from-cache` reads its cache once.
  `merge_sources` in `citefinder.cache` is the library form of that merge;
  `strays` reads a shared file once more to count the rows a merge rehomes.
- `LocClient` and `OpenLibraryClient` share `AgentContactClient`, and every
  client counts `cache_hits`.

### Fixed

- `citefinder.identifiers` returned a changed value for input it could not
  parse: a URL whose host only contained a known host's name, a Scholar URL
  from another site, and a non-profile page on Bluesky, Threads, or X. Each
  now comes back as typed.
- `citefinder.identifiers` read any host that starts with `scholar.google.`
  as Google Scholar, so a look-alike (`scholar.google.com.example.org`) was
  rewritten to a Scholar profile URL and `misplaced` called it a Scholar
  link. Only Scholar on one of Google's own domains counts now (`.com`, a
  country code, `.co.uk`, `.com.au`, `.cat`), and a malformed port is not
  accepted.
- `verify --books` suggested a chapter's book title under `title`, not
  `booktitle`, and marked a title built from two sources as confirmed by the
  stronger one. An entry with an `isbn` and an unparseable author is checked
  by ISBN instead of failing.
- `verify` raised on an OpenAlex author name that could not be parsed, and
  compared a title OpenAlex stores under `display_name` alone as empty.
- `author-fragments` compared ORCIDs as written, so one iD in two spellings
  read as two people, and counted a record that lists both profiles as a
  duplicate title.
- `build-bib` put a `year` override's whole value in the citation key
  (`Spring 2020`), where the key now takes its four digits, and let one
  closing tag close every earlier opening span in a title, so title words
  after an unclosed `<i>` could be removed as markup.
- Cache maintenance: `cache stats` and `cache merge` no longer read
  `provenance.jsonl` as a cache, `cache compact --write` refuses a file with
  no readable cache rows instead of emptying it, and `cache merge` removes a
  row from a shared file that holds only another source's rows. A row with a
  non-string key is skipped with a warning, `cache stats` uses the winner
  rule `cache merge` uses and counts quota snapshots apart from lookups, and
  an atomic write uses a unique temporary file and cleans it up on failure.
- `ratelimit` ignored `CROSSREF_MAILTO` and the configured retries and
  pacing, and no longer stores a reading from a response with no rate-limit
  headers. `isbn` passed Open Library's pacing settings to the Library of
  Congress client.
- A Library of Congress SRU diagnostic (a query the gateway could not run) is
  an error, not a cached miss, and an ORCID payload that is not a record is
  not cached.
- `citefinder drift` chose a record's model by a substring of its key and
  could miss undeclared keys in a union of record shapes.
- The given-names recipe in the skill used a record a later cached 404 had
  superseded, missed records only the shared cache held, and counted entries
  it had not compared.
- Documentation: OpenAlex's `mailto` is described as measured (no effect on
  quota or cost), the `build-bib` lookup requirements and the `orcid` and
  `person` descriptions match the code, and the merge instructions say which
  appended rows a later merge recovers.

## [0.14.3] - 2026-11-13

### Changed

- Tooling synced with repotemplates 0.15.0: the release stamp in
  `pyproject.toml` moves to 0.15.0. No other tracked files changed.

## [0.14.2] - 2026-11-11

### Changed

- Tooling synced with repotemplates 0.14.1 (the renamed proj-template): the
  release stamp in `pyproject.toml` is now `[tool.repotemplates]`, CI and the
  publish workflow use `astral-sh/setup-uv` v10.3.3, and the `ruff`
  pre-commit hook and lockfile both move to 0.17.3.

### Security

- The lockfile moved `filelock` to 4.2.9 and `virtualenv` to 21.15.5, both
  dev-only through `pre-commit`, which clears the open Dependabot alerts
  against them.

## [0.14.1] - 2026-11-01

### Changed

- The `pkgskills` requirement is now `>=0.6.3`. The stub's stamp moved from an
  HTML comment into its frontmatter, so a stub an earlier release wrote reads
  `drifted` on `install --check`, and a plain `install` refreshes it, without
  `--force`. Going back to an earlier `pkgskills` needs `--force` once.
- `install` writes only the Claude Code stub, in both modes. `pkgskills` now
  defaults to a second stub under `.agents/skills/` for Codex, and this package
  opts out, so a repo that vendors the stub gains no second tracked file. A
  Codex user reaches the skill through `citefinder skill`.

## [0.14.0] - 2026-10-21

### Changed

- Shorter `--help` text for the CLI commands, and comments and docstrings
  across the package trimmed to what the code does now.
- Runtime dependency floors raised: `polars` 2.0.0, `bibtexparser` 2.1.0,
  `python-dotenv` 1.2.4, and `typer` 0.27.3. Dev tools moved to `ruff`
  0.17.1 (pre-commit hook rev aligned), `hatchling` 1.32.4, and
  `types-requests` 2.33.0.20261006.
- Tooling synced with proj-template 0.11.5 (CI, Dependabot, pre-commit, and
  the Stop hook).

### Security

- The publish workflow's `gh-action-pypi-publish` moved to v1.14.3, which
  fixes [GHSA-5xjx-3w67-w9x9](https://github.com/pypa/gh-action-pypi-publish/security/advisories/GHSA-5xjx-3w67-w9x9)
  and hash-checks the action's runtime dependencies.
- The lockfile moved `urllib3` to 2.8.0 and `virtualenv` to 21.14.8, which
  clears the open Dependabot alerts against both (unbounded chunk-size
  buffering and Deflate looping in `urllib3`, and activation-script injection
  and unchecked seed wheels in `virtualenv`).

## [0.13.0] - 2026-09-25

### Added

- Book metadata by ISBN (plan 021). `citefinder isbn <isbn>` runs the chain
  ISBN → Open Library edition → LCCN → Library of Congress catalog record and
  prints the merged record with each field's source (`loc`, `openlibrary`, or
  `openlibrary:retailer` for an edition fed only by retailer feeds), plus the
  URL of each source's record. When Open Library has no edition or no LCCN
  the catalog is asked by ISBN directly. In the library: `OpenLibraryClient`,
  `LocClient` (the catalog's SRU gateway; MARCXML is parsed to JSON before
  caching, so the cache stays JSONL), `parse_marcxml` / `marc_book`,
  `book_record`, `BookRecord` / `BookField`, and `BookLookup`.
- `citefinder verify --books` checks `@book`, `@inbook`, and `@incollection`
  entries that carry an `isbn` and no `doi` against that record
  (`method=isbn`) and adds per-entry `suggestions` to `results.json` — a
  missing `location`, a dropped subtitle, a wrong year — each with its source
  and whether a catalog confirms it. A `publisher` naming only the imprint is
  not flagged; a chapter entry is checked as its container (`booktitle`,
  `editor`). Entries without an `isbn` get Open Library search hits as
  `candidates` carrying an `isbn` to confirm. `verify_entry` takes the
  lookup as an optional `books` argument.
- `[openlibrary]` and `[loc]` config sections (`OPENLIBRARY_MAILTO`,
  `<SOURCE>_MAX_RETRIES`, `<SOURCE>_MIN_INTERVAL`), reported by
  `citefinder config` alongside the two new cache paths; `cache merge` and
  `cache stats` route the new hosts.
- The `use-citefinder` skill gains a fifth operation, the ISBN lookup, and
  its description now triggers on book questions (`metadata.version`
  1.1.0).
- `datacite_registrar(doi)` names the DataCite repository behind a DOI
  prefix (`10.48550` arXiv, `10.5281` Zenodo), or returns `None`.
  `is_arxiv_doi` is now built on it.
- `datacite_note(registrar)` phrases why Crossref has no record of such a
  DOI, shared by `verify` and `crossref doi`.
- `Status.NOT_INDEXED` (`not-indexed`): a DOI registered outside the source.

### Changed

- `citefinder verify --source crossref` no longer looks up DataCite DOIs,
  which Crossref never indexes. Those entries move from `doi-not-found` to
  the new `not-indexed` status in `results.json` and the run summary, and
  cost no request. A consumer that reads every status needs to recognize the
  new value. OpenAlex runs are unchanged.
- `citefinder crossref doi` prints a hint to use `citefinder doi` (OpenAlex)
  for a DataCite DOI instead of a not-found, still exiting 1.
- The `doi-not-found` note and header no longer suggest arXiv as the likely
  cause, since a Crossref run now reports arXiv DOIs as `not-indexed`.

## [0.12.0] - 2026-09-13

### Added

- `citefinder doc <name>` prints the skill's reference documents, and
  `citefinder doc --list` lists them. The OpenAlex fallback and API-key setup,
  the given-names and diacritics check, the year-mismatch guidance, and the
  `bib_to_table` inspection helper moved out of the skill body into
  `use-citefinder/openalex`, `use-citefinder/given-names`,
  `use-citefinder/year-mismatches`, and `use-citefinder/inspect-table`, which
  the body loads at the step that needs them.
- `citefinder skill use-citefinder` prints the body by name, and
  `citefinder skill --list` lists the bodies. Bare `citefinder skill` still
  prints it.
- The skill's frontmatter carries `metadata.version`, which reaches the
  installed stub.

### Changed

- The `skill`, `doc`, and `install` commands come from the
  [pkgskills](https://pypi.org/project/pkgskills/) library, a new dependency
  (`pkgskills>=0.5.1`, which also pulls in PyYAML). `citefinder.install` is
  removed.
- The skill source moved from `citefinder/prompts/skill.md` to
  `citefinder/prompts/skills/use-citefinder/SKILL.md`, following the Agent
  Skills specification layout.
- Command examples in the skill render for the install mode: a local install
  prints `uv run citefinder ...`, a global one `citefinder ...`.
- `install --check` prints a status table, one row per stub with a reason on
  anything not `ok`, instead of the `skill: <status> (<path>)` line. A bare
  `--check` judges every installed copy, so a stale per-repo stub fails it
  even when a global copy shadows it. The exit status is still non-zero
  unless everything is `ok`.
- **A stub installed by an earlier release reports `foreign`**, not `drifted`:
  its stamp predates pkgskills, so the library cannot verify it wrote the
  file. A bare `install` refuses to overwrite it; run
  `citefinder install --force` (add `--local` for a per-repo stub) once to
  replace it.

## [0.11.1] - 2026-09-12

### Added

- `verify` reads the shared `<cache-dir>/<source>.jsonl` as a read-only
  fallback behind its per-run cache, so a record or 404 an earlier run fetched
  (and `cache merge` consolidated) is a cache hit rather than a refetch. The
  per-run cache stays the only file a run writes. The header gains a
  `Fallback:` line with the shared file's entry count, and `--no-fallback` pins
  a run to its own cache.
- `LayeredCache` (exported from `citefinder`) stacks read-only fallback caches
  behind a writable primary, and both clients take a `fallback_cache` path to
  build one.

### Fixed

- The `verify` header's cache and fallback entry counts no longer include
  the rate-limit snapshot row, so a cache holding only that bookkeeping
  reports 0 entries instead of 1.

## [0.11.0] - 2026-09-10

### Added

- `docs/crossref.md` and `docs/openalex.md` record what each API advertises,
  measured with reproducible `curl` commands: Crossref's per-second rate and
  what the polite pool changes, and OpenAlex's daily credit budget with the
  cost of each lookup shape (DOI lookups are free, title searches are not).
  Both ship in the sdist, so the README's links resolve on PyPI.
- Clients record the quota headers every response carries (OpenAlex's
  `x-ratelimit-*` credit budget, Crossref's `x-rate-limit-*` rate) in
  `client.rate_limit`, and keep the newest in the cache under a URL-shaped
  key that `cache merge` routes normally and `drift` ignores. Writes are
  throttled so an append-only cache does not gain a line per request.
- `citefinder ratelimit` reports that snapshot with its age, for either
  source. It makes no request once a snapshot is stored; `--refresh` (implied
  on a first run with nothing stored) takes a current reading using the
  cheapest endpoint that carries the headers — zero credits on OpenAlex.

### Changed

- `CrossrefClient` now defaults `min_interval` to the rate Crossref actually
  advertises rather than a shared floor: `1.0` s (1 req/s) for an anonymous
  caller, `0.34` s (3 req/s) when contact information puts the request in the
  polite pool. A `mailto` argument or a `mailto:` in the User-Agent both
  count, matching what Crossref honors. Passing `min_interval` explicitly
  (including `0`) overrides the resolved default, and `OpenAlexClient` is
  unchanged at `0.1`. `citefinder config` reports whichever Crossref default
  is in force.

## [0.10.2] - 2026-09-09

### Changed

- `CrossrefClient` now paces requests at `min_interval=0.1` s by default,
  matching `OpenAlexClient` (was `0`, unpaced). The default lives in
  `citefinder._base.DEFAULT_MIN_INTERVAL` and is shared by both clients.
  Pass `min_interval=0` to restore the previous unpaced behavior.

## [0.10.1] - 2026-09-09

### Added

- Clients count the requests that reached the network in `network_calls`,
  alongside the existing `retries` tally, and `Source` exposes both as
  properties for a run summary.

### Changed

- Require `bibtexparser>=2.0.0` (was `>=2.0.0b0`). The v2 line reached a stable
  release; the pin no longer resolves to a pre-release.
- `import citefinder` no longer imports polars. `bib_to_table` and
  `table_to_bib` resolve on first attribute access, so every command that
  never tabulates a `.bib` skips that import cost; both names still import
  from the package as before.
- Path lists passed to `merge_caches` and `summarize_caches` are deduplicated
  by resolved path inside the library, so a file named twice is read once no
  matter which caller assembled the list.

### Fixed

- `citefinder verify` counts a network call where the hit/miss decision is
  made rather than inferring it from cache growth. A refetch of a key already
  cached, or a run with no cache, previously reported as a cache hit.

## [0.10.0] - 2026-09-09

### Added

- `citefinder cache stats` inventories every JSONL cache under the cache
  directory — files, rows, distinct keys split into lookups and searches,
  cached 404s, rows with no timestamp, and the newest fetch, per source. It
  fails on a missing directory rather than reporting zeros, so a dropped mount
  and an empty cache do not look alike.
- `citefinder cache merge` consolidates the shared caches and every per-run
  `verify` cache into `<cache-dir>/<source>.jsonl`, one line per key: newest
  `ts` wins across files (later line within one), winners keep their own `ts`,
  and rows are routed by the host in their key so a record in the wrong file
  reaches the right one. Dry run until `--write`; `--extra PATH` folds in a
  file from elsewhere, and `--keep-records` stops a newer cached 404 from
  replacing a real record. The inputs are never modified.
- `citefinder cache compact <path>` runs the same merge over a single file,
  deduping it to one line per key in place. Idempotent, and it keeps rows it
  cannot route rather than dropping them.
- `merge_caches`, `summarize_caches`, `write_records`, and `read_records` are
  exported from the package, along with the `MergeStats` and `SourceStats`
  dataclasses they report through, so a caller can consolidate caches without
  shelling out. Writes go through a temporary file and `os.replace`, never an
  in-place rewrite.

### Changed

- The tracked `.claude/settings.json` keeps only the Stop hook; the permission
  `allow`/`deny`/`ask` profile it carried since 0.9.4 is gone from the repo.
  Permissions are a per-clone choice, so they belong in the untracked
  `.claude/settings.local.json` rather than being shared. Nothing in the
  package, CI, or the pre-commit hooks reads either file.
- The Stop hook gate (`.claude/hooks/lint-typecheck.sh`) now mirrors CI
  exactly: it adds `ruff format --check .` alongside `ruff check .` and
  `pyrefly check`, so layout the linter does not police — quote style,
  wrapping, trailing-comma expansion — can no longer pass the gate and fail
  CI. It also resolves the tree it checks by walking up from the working
  directory to the nearest `pyproject.toml`, falling back to
  `CLAUDE_PROJECT_DIR` only outside a project, so a run inside a
  `.worktrees/` checkout is checked against that worktree's own environment
  rather than the main one. `settings.json` invokes it through
  `CLAUDE_PROJECT_DIR` so the path resolves from any working directory.

## [0.9.4] - 2026-09-06

### Changed

- Tooling synced with the project template: `pytest` now runs with coverage by
  default (`--cov` via `addopts`, branch coverage on the `citefinder` package)
  and fails below a `fail_under` floor pinned at the current total, the CI
  test step drops its inline coverage flags, the publish workflow is gated on
  the `PUBLISH_ENABLED` repository variable, and the shared Claude Code
  settings (Stop hook + permission profile) are now tracked in
  `.claude/settings.json`.

## [0.9.3] - 2026-09-05

### Added

- `citefinder.models` declares the raw Crossref and OpenAlex record shapes as
  `TypedDict`s (`CrossrefWork`, `OpenAlexWork`, the envelope and search-page
  wrappers, the nested author, location, source, and date parts, and the
  `CacheRow` line format), pieced together from a survey of real verify
  caches. The model is deliberately incomplete: every key is optional, each
  carries a coverage comment, and `undeclared_keys(record, model)` reports the
  paths a real record has that the model does not, so drift can be measured
  against any cache file.
- `citefinder drift <cache.jsonl>` runs that check over a whole cache, routing
  each row by the host in its key, and prints the undeclared paths per record
  kind with the share of records that carried them.

### Changed

- The clients, adapters, and `verify.Source` are typed with those models
  instead of `dict[str, Any]`. Runtime behaviour is unchanged; a test fixture
  passed to `crossref_to_work` or `openalex_to_work` may now need a
  `CrossrefWork` / `OpenAlexWork` annotation to satisfy a strict type checker.

## [0.9.2] - 2026-09-05

### Added

- The `use-citefinder` skill documents the given-name blind spot: `author:
  pass` compares the first author's surname only, so a misspelled,
  abbreviated, or diacritic-less given name still lands in `matched`. A new
  "Given names and diacritics" section names the cached fields that settle it
  (Crossref `given`, OpenAlex `raw_author_name` and the profile
  `display_name`), and gives an offline recipe that joins the bib to the
  verify caches by DOI and prints every disagreeing author position.

## [0.9.1] - 2026-09-05

### Fixed

- `verify` no longer aborts the whole run on an entry whose `author` field
  bibtexparser cannot parse (a trailing comma, say); the entry lands in
  `error` with the reason and the run continues.
- `parse_entries` warns about every block bibtexparser drops — a duplicated
  field key, a repeated citation key, an unterminated brace — instead of
  letting the entry vanish from the count silently.
- A corrupt or truncated trailing line in a JSONL cache no longer makes the
  cache unreadable: the line is skipped with a warning, the rest loads, and
  the next write starts on a fresh line. `JsonlCache.put` also serialises
  before it stores, so a value JSON cannot encode leaves no half-written
  state behind.
- DOIs containing `#`, `?`, or `%` are percent-encoded in the request path;
  they used to be sent truncated at the `#` or `?` while the wrong result was
  cached under the full DOI. Cache keys for every other DOI are unchanged.
- Titles in scripts that NFKD cannot fold to ASCII (CJK, Cyrillic, Arabic)
  keep their words in the title check; identical titles used to score 0 and
  fail.
- Titles in scripts written without word spaces (Chinese, Japanese) are
  compared by character bigrams, so an identical title confirms a match
  instead of being held back as a one-word title.
- The author check no longer passes on a shared name particle alone
  (`van de Rijt` vs `van der Berg`).
- The container check pairs each venue word at most once, so a short word no
  longer prefix-matches every longer word on the other side and inflates the
  score.
- Crossref search candidates include the subtitle, as the DOI path already
  did, so a record whose title Crossref splits in two scores like the work
  it is instead of going `unmatched`.
- Crossref records with an organisational first author (`name` rather than
  `family`) now feed the author signal.
- A bib `doi` written as `https://doi.org/...`, `dx.doi.org/...`, or `doi:...`
  is normalised to the bare DOI before lookup; an empty `doi = {}` is treated
  as absent.
- A search match whose record has no DOI reports `matched_doi` as `null`, as
  the DOI path does, rather than `""`.
- The skip-source note for `@online`/`@misc` says "signals do not confirm"
  when nothing disagreed and too few fields could be checked, instead of
  claiming a disagreement.
- `verify --source crossref` now passes `--mailto` (or `CROSSREF_MAILTO`, or
  the `[crossref]` config section) to the Crossref client; it was silently
  dropped. The flag is source-neutral and falls back to `<SOURCE>_MAILTO`.
- `verify --source` accepts any letter case, as its help implied.
- `bib-to-table --fields key,...` no longer crashes on a duplicate column.
- An exported-but-empty environment variable (`OPENALEX_MAILTO=""`) counts as
  unset for config loading, so the config file's value is used rather than
  nothing.
- A `~user` path naming an unknown account in `--cache-dir`, `--out`, or a
  config file's `cache_dir` is a clean error or warning, not a traceback; from
  a config file it used to crash every command at import.
- `bib_to_table` refuses a bib field literally named `key` or `entry_type`
  instead of silently overwriting it, and `table_to_bib` refuses a value with
  unbalanced braces instead of emitting BibTeX that drops later fields.
- Exponential backoff caps its exponent, so an extreme `--max-retries` can no
  longer overflow before the `max_wait` cap applies.
- `citefinder install` and `install --check` report a bundled skill body with
  no frontmatter as an error rather than a traceback.

### Changed

- The bundled skill body no longer refers to any skill outside this package.

## [0.9.0] - 2026-09-04

### Changed

- `verify` names its default output directory after the directory holding
  the `.bib`, not the file's stem: `<cache_dir>/<bib-dir>[-<bib-stem>]/<source>/`,
  where the `-<bib-stem>` suffix is added for any file not named `refs.bib`.
  A `refs.bib` lands exactly where it did (`paper/refs.bib` → `paper/`); any
  other file moves from `<bib-stem>/` to `<bib-dir>-<bib-stem>/`
  (`paper/extra.bib` → `paper-extra/`, previously `extra/`). Same-named
  bibliographies in different directories used to share one output
  directory, the later run silently overwriting the earlier one. To keep an
  existing cache, rename the old `<bib-stem>/` directory to the new name.

### Fixed

- `verify` given a bare relative `refs.bib` (`citefinder verify refs.bib`)
  filed its output under `<cache_dir>/<source>/`, since the parent of a
  relative path has no name. The path is made absolute before the directory
  is named; symlinks are left alone, so a linked directory keeps its own name.

## [0.8.0] - 2026-09-03

### Changed

- `verify` keeps a DOI-resolved entry `matched` when exactly one non-title
  signal disagrees and at least two confirm, and records the disagreement in
  `note` (`DOI resolved; source disagrees on: year (...)`). OpenAlex truncates titles at the colon,
  stores the LNCS series name instead of the booktitle, and reports preprint
  years; those no longer land such entries in `probable`. A title
  disagreement, or two disagreeing signals, still does.
- The title check no longer passes on a bib title of fewer than three words,
  and search no longer selects a candidate on such a title: the entry is
  `unmatched` (`skip-source` for `@online`/`@misc`) with a "title too short"
  note and the hits stay in `candidates`. A one-word title such as "Influence" previously matched any
  record containing the word.
- The title check reports `unknown` rather than `fail` when one title is a
  truncation of the other (subtitle dropped on either side) and the shorter
  side still has at least three words.
- Title signals carry a `note` when the verdict was downgraded for either
  reason above.
- The report-reading guide in the skill body and README distinguishes
  `method=doi` `probable` (title disagrees, or too few signals) from
  `matched` with a note (one non-title field disagrees, usually source-side
  metadata loss).

### Added

- `MIN_TITLE_TOKENS` and `title_tokens` in `citefinder.signals`, and a
  `doi_resolved` keyword on `status_from_signals` that applies the DOI rule
  above.

## [0.7.0] - 2026-09-02

### Added

- Project-level config: the CLI reads the nearest `citefinder.toml`, or a
  `[tool.citefinder]` table in `pyproject.toml`, found by walking up from the
  working directory. Same keys as the user config; precedence is flag > env
  and `.env` > project config > user config > default. An `api_key` in a
  project config is ignored with a warning, since the file is meant to be
  committed.
- `cache_dir` setting — a top-level key in either config file, the
  `CITEFINDER_CACHE_DIR` env var, or `--cache-dir` on `doi`, `search`,
  `verify`, and the `crossref` subcommands — as the one directory every
  cache path derives from: lookups use `<cache_dir>/<source>.jsonl` and
  `verify` writes under `<cache_dir>/<bib-stem>/<source>/`. A relative value
  in a config file resolves against that file's directory; a relative flag
  or env value against the working directory. `--cache` and `--out` still
  win.
- `citefinder config` prints each resolved setting with its source (`flag`,
  `env`, `project`, `user`, or `default`) and the cache paths the lookups
  and `verify` would use.
- `resolve_cache_path(source, cache_dir=None)`, exported from the package,
  for wrappers that build clients themselves.

### Changed

- `verify`'s default output directory derives from `cache_dir` when one is
  set; without one it is `data/citefinder/<bib-stem>/<source>/` under the
  working directory, as before.
- `--cache` on the lookup commands defaults to `<cache_dir>/<source>.jsonl`
  rather than a fixed home-directory path — the same
  `~/.cache/citefinder/<source>.jsonl` when nothing sets `cache_dir`.
- `verify --out` is anchored to the working directory and expands a leading
  `~`, the same as `--cache-dir`, so `results.json` and the `<source>.jsonl`
  cache always land in one directory.

## [0.6.0] - 2026-09-02

### Added

- Both clients retry a `429`, `502`, `503`, or `504` response, up to
  `max_retries` times (default 3), honoring `Retry-After` (delta-seconds or
  HTTP-date, capped at `max_wait`, default 60 s) and otherwise backing off
  exponentially from `backoff_base` (default 1 s) with jitter. Other 4xx
  responses still raise immediately, 404 is still cached as `None`, and an
  error response is never written to the cache.
- `min_interval` paces consecutive requests from one client instance; cache
  hits are not paced.
- Constructor knobs `max_retries`, `backoff_base`, `max_wait`, and
  `min_interval` on `CrossrefClient` and `OpenAlexClient`; `--max-retries`
  and `--min-interval` on `doi`, `search`, `verify`, and the `crossref`
  subcommands; `max_retries` / `min_interval` keys under `[openalex]` and
  `[crossref]` in `config.toml` (env: `OPENALEX_MAX_RETRIES`,
  `OPENALEX_MIN_INTERVAL`, `CROSSREF_MAX_RETRIES`, `CROSSREF_MIN_INTERVAL`).
  Each knob must be finite and non-negative: the constructors raise
  `ValueError` otherwise, and the CLI exits 2.
- Each retry logs a warning on the `citefinder` logger, and the client's
  `retries` counter is reported in the `verify` summary line.
- The skill and README carry a guide to reading `verify` output by
  `method` × `status`, and the skill notes which source fields carry the
  family/given name split (Crossref's `author[i].family` / `given`).

### Changed

- `OpenAlexClient` paces requests at `min_interval=0.1` s by default,
  matching OpenAlex's documented 10 requests per second. Pass
  `min_interval=0` to restore the previous unpaced behavior.

## [0.5.0] - 2026-09-01

### Added

- The `use-citefinder` Claude Code skill now ships inside the package, at
  `citefinder/prompts/skill.md`, and `citefinder skill` prints it on demand.
  The instructions an agent reads therefore always come from the installed
  version — there is no copy of them on disk to fall out of date.
- `citefinder install` materializes a small dispatcher stub into
  `~/.claude/skills/use-citefinder/` (or `--local`, into the current repo's
  `.claude/`): the skill's frontmatter triggers plus a pointer to `citefinder
  skill`, stamped with the version and mode it was rendered for.
- `citefinder install --check` reports `ok` / `drifted` / `missing` for the
  stub and exits non-zero unless `ok`. `--force` re-materializes, and is also
  required to overwrite a file at the target path that citefinder did not
  generate.

### Changed

- Dependency bumps: `polars` 1.40.1 → 1.44.1 and `python-dotenv` 1.2.2 →
  1.2.3 (runtime), plus dev tools `pytest` 9.1.1, `ruff` 0.16.4, and
  `pre-commit` 4.6.2. The `setup-uv` CI action moved to v10.0.1.

## [0.4.3] - 2026-08-24

### Fixed

- Cache paths given with a leading `~` (e.g.
  `cache_path="~/.cache/citefinder/openalex.jsonl"`) now expand to the
  user's home directory instead of creating a literal `~/` directory under
  the current working directory.

### Security

- `urllib3` bumped 2.6.3 → 2.7.0: fixes two high-severity advisories
  (decompression-bomb safeguards bypassed in parts of the streaming API;
  sensitive headers forwarded across origins in proxied low-level redirects).
- `idna` bumped 3.13 → 3.19: fixes a bypass of the CVE-2024-3651 fix in
  `idna.encode()`.

### Changed

- Consolidated Dependabot bumps: `requests` lower bound raised to 2.34.2,
  `typer` 0.27.1 (upstream drops its `click` dependency), and dev tools
  `ruff` 0.16.3, `pyrefly` 1.2.0, and `types-requests` 2.33.0.20260712.
  Pre-commit ruff hook rev aligned to v0.16.3, and ruff 0.16's new markdown
  code-block formatting applied to the README and skill docs.
- GitHub Actions: every workflow action is now pinned to a commit SHA —
  `checkout` v7.0.1, `setup-uv` v9.0.0, `upload-artifact` v7.0.1,
  `download-artifact` v8.0.1, and `gh-action-pypi-publish` v1.14.2
  (previously tracking the mutable `release/v1` branch).
- Dependabot config: updates are grouped per ecosystem with cooldown
  windows, PRs now target `dev`, and the `semver-major-days` cooldown key
  (unsupported for the `github-actions` ecosystem, and grounds for GitHub
  rejecting the whole config) was removed.
- Test workflow: `UV_PYTHON` pinned per matrix cell so each cell tests its
  own interpreter instead of silently re-resolving to `.python-version`.
- The published sdist is now allowlisted to the package source, README,
  changelog, and license — internal plan files, agent tooling, and tests no
  longer ship to PyPI.

## [0.4.2] - 2026-05-07

### Removed

- CLI `citefinder parse <bib>`: superseded by `citefinder bib-to-table` (wider,
  faithful tabulation that round-trips through `table-to-bib`).

## [0.4.1] - 2026-05-07

### Added

- New `citefinder.bib_table` module: `bib_to_table` tabulates a `.bib` file
  into a wide polars DataFrame (one row per entry, one column per field);
  `table_to_bib` is the inverse, regenerating BibTeX from the table.
- CLI `citefinder bib-to-table <bib>`: emits a polars table to the terminal,
  or CSV to stdout via `--csv`. `--fields` filters to a subset of columns.
- CLI `citefinder table-to-bib <csv>`: converts a CSV (from
  `bib-to-table --csv`) back into a `.bib` file. Round-trip-safe except for
  field ordering within entries.

### Changed

- `polars` promoted to a runtime dependency (used by `bib_table`).

## [0.4.0] - 2026-05-01

### Added

- New `citefinder.bib` module: BibTeX parsing via bibtexparser v2 (`Entry`,
  `parse_entries`, `first_author_surname`, query builders).
- New `citefinder.signals` module: source-agnostic signal layer with
  canonical `Work` and `BibCitation` shapes, four per-signal checks (title,
  year, first-author surname, container), and `status_from_signals` reduction
  to a `Status` verdict (`matched`, `probable`, `mismatch`, `doi-not-found`,
  `unmatched`, `skip-source`, `error`).
- New `citefinder.adapters` module: pure JSON-shape transforms
  (`crossref_to_work`, `openalex_to_work`) for adapting source-specific
  records into the canonical `Work` shape.
- New `citefinder.verify` module: orchestration layer with `Source` (a thin
  wrapper around `CrossrefClient` / `OpenAlexClient`), `Result`, and
  `verify_entry` for per-entry verification against either source.
- CLI `citefinder parse <bib>`: parse a `.bib` file and emit CSV with columns
  `key, etype, title, author, year, doi, container` (first-author surname).
  Defaults to stdout; `--out PATH` writes to a file. No network calls.
- CLI `citefinder verify <bib>`: verify a `.bib` against Crossref or OpenAlex.
  Defaults to OpenAlex; `--source crossref` switches. Writes a JSONL response
  cache and a structured `results.json` to `data/citefinder/<stem>/<source>/`.
- Configuration via `~/.config/citefinder/config.toml` (honors
  `$XDG_CONFIG_HOME`): a lowest-priority fallback for `OPENALEX_API_KEY`,
  `OPENALEX_MAILTO`, and `CROSSREF_MAILTO`. Project-local `.env` and shell
  env still override.
- New env vars `OPENALEX_MAILTO` and `CROSSREF_MAILTO`. The `--mailto` flag
  now reads from the source-appropriate variable.
- Tests for the new modules: `test_bib.py`, `test_signals.py`,
  `test_adapters.py`, `test_verify.py` (54 new cases).

### Changed

- `bibtexparser>=2.0.0b0` promoted from `dev` to runtime `dependencies` —
  required at module load by `citefinder.bib` and `citefinder.adapters`.
- Public API expanded in `citefinder/__init__.py` to re-export the new
  parsing, verification, and signal-layer surface.

### Removed

- `.claude/settings.local.json` is no longer tracked (now in `.gitignore`).

## [0.3.0] - 2026-04-29

### Added

- `OpenAlexClient.search_title`: title-only search via OpenAlex
  `filter=title.search:`. Normalizes apostrophes (curly U+2019, since
  OpenAlex's title index stores them that way) and strips filter-reserved
  characters (`,`, `:`, `|`, `!`) that would 400 the request.
- `--mailto` flag on the `crossref` subcommand for the Crossref polite pool.
- New `citefinder._base.CachedJsonClient` base: shared HTTP + cache + mailto
  plumbing for both clients.

### Changed

- **Top-level CLI commands now default to OpenAlex.** `citefinder doi` and
  `citefinder search` hit OpenAlex; Crossref is reachable via the `crossref`
  subcommand (`citefinder crossref doi`, `... search`, `... chapter`). The
  rationale: OpenAlex covers Crossref + arXiv + preprints + repositories,
  so a single command works for the broadest range of citations.
- `mailto` handling lifted into `CachedJsonClient` so cache keys strip the
  `mailto` query param uniformly across both clients (rotating the email
  doesn't invalidate prior cache entries).
- `is_arxiv_doi` moved from the top level into `citefinder.openalex` for
  cohesion with the routing logic.
- README expanded: schema-difference table between Crossref and OpenAlex,
  CLI args section, note on the SQLite alternative to JSONL caching.

## [0.2.1] - 2026-04-28

### Changed

- `use-citefinder` skill expanded with API-key setup, mailto guidance, and a
  pointer to `fetchbib` for BibTeX-string generation.
- GitHub Actions: bumped `actions/upload-artifact` to 7,
  `actions/download-artifact` to 8, and `astral-sh/setup-uv` to 8.1.0.

## [0.2.0] - 2026-04-28

### Added

- `OpenAlexClient`: lookups against `https://api.openalex.org` with the same
  JSONL caching contract as `CrossrefClient`. Supports `lookup_doi`,
  `search`, optional `mailto` for the polite pool, and an `api_key`
  (read from constructor arg, `OPENALEX_API_KEY` env var, or `.env` loaded
  by the CLI; sent as `Authorization: Bearer ...` so it never lands in cache
  keys or logs).
- `is_arxiv_doi(doi)` helper for routing arXiv DOIs (`10.48550/arXiv.*`)
  to OpenAlex, since Crossref doesn't index them.
- `reconstruct_abstract(work)` helper: reassembles OpenAlex's
  `abstract_inverted_index` (`{word: [positions]}`) into plain text.
- CLI `openalex` subcommand: `doi`, `search` for ad-hoc OpenAlex lookups.
- `use-citefinder` skill (`.claude/skills/use-citefinder/SKILL.md`) with
  guidance for DOI verification, bibliographic search, book-chapter
  resolution, and OpenAlex fallback.

## [0.1.0] - 2026-04-27

### Added

- `CrossrefClient`: DOI lookups, bibliographic search, and book-chapter
  resolution against `https://api.crossref.org`. Supports a `mailto` for
  Crossref's polite pool (faster, higher quota).
- `JsonlCache`: append-only JSONL key-value store. Cache key strips
  request-specific noise so equivalent requests share entries; negative
  results (404s) are cached as `None` so known-missing DOIs aren't re-hit.
- Typer CLI entry point (`citefinder`) with `doi`, `search`, and `chapter`
  commands.
- GitHub Actions: lint + type check + test matrix (Python 3.11–3.14) on
  push/PR to `dev`/`main`.
