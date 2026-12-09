# Claude Settings

This file provides guidance to [Claude Code](claude.ai/code).

## Package Structure

```
citefinder/
├── __init__.py         # public API re-exports
├── _base.py            # CachedJsonClient base for the HTTP clients + AgentContactClient (contact in the User-Agent: Open Library, LoC)
├── cache.py            # JsonlCache (append-only JSONL key-value store), LayeredCache (read-only fallbacks) + merge/inventory/atomic-write maintenance
├── client.py           # CrossrefClient
├── config.py           # resolve_cache_path + config-file discovery/loading (read by the CLI; never auto-loaded by the library)
├── openalex.py         # OpenAlexClient (works, author profiles by ID or ORCID, author search by name, an author's works list) + abstract reconstruction + DataCite (arXiv/Zenodo) prefix routing
├── openlibrary.py      # OpenLibraryClient (editions by ISBN, search) + retailer-provenance check
├── loc.py              # LocClient (Library of Congress SRU, MARCXML parsed to JSON) + marc_book MARC reader
├── books.py            # BookRecord/BookField, book_record ISBN chain (Open Library -> LCCN -> LoC), compare_book
├── bib.py              # Entry, parse_entries, bib-side query helpers
├── signals.py          # Status, BibCitation, Work, signal checks, status reduction
├── models.py           # TypedDicts for raw Crossref, OpenAlex (works, author profiles), Open Library, and MARC records + undeclared_keys/cache_drift drift check
├── adapters.py         # crossref_to_work, openalex_to_work, AuthorProfile + openalex_to_author, AuthorWork + openalex_to_author_work (pure JSON adapters)
├── verify.py           # Source, Result, verify_entry orchestration
├── fragments.py        # author-fragment check: name_tokens/match_names (name gate), Anchor + assess (verdict and evidence), find_fragments (the run against a client), same_name_pairs
├── build.py            # bib builder: BuiltField/Label (per-field provenance), build_entry (Crossref fields, OpenAlex fallback), overrides, build_bib (the run against cached lookups), render_bib, provenance_row
├── bib_table.py        # bib_to_table / table_to_bib (bib <-> wide polars DataFrame)
├── identifiers.py      # canonical URL forms for person-record links (ORCID, Scholar, LinkedIn, Bluesky, Threads, X, website), valid_orcid, misplaced, unwrap_defended; stdlib only, no package imports
├── orcid.py            # OrcidClient (public /personal-details, anonymous), record_names, compare_names (family-name verdicts), verify_orcid
├── person.py           # find_person: OpenAlex profiles under a name, the leading ones read (topics, recent works, shared works)
├── ror.py              # RorClient (v2 ?affiliation= matcher, optional Client-Id), RorCandidate
├── wikidata.py         # WikidataClient (wbsearchentities + wbgetentities, per-item cache keys), WikidataCandidate
├── host.py             # pkgskills Host declaration: the skill, its reference Docs, render_cli
├── prompts/skills/use-citefinder/
│   ├── SKILL.md        # canonical `use-citefinder` skill body (package data)
│   └── references/     # docs the body loads with `citefinder doc use-citefinder/<name>`
└── cli.py              # Typer CLI: doi, search, author, authors-from-cache (--same-names), author-fragments, orcid, person, ror, wikidata, isbn, ratelimit, verify (--books), build-bib (--strict), bib-to-table, table-to-bib, drift, config, crossref and cache subcommands; skill, doc, install mounted from pkgskills
```

The `use-citefinder` skill is packaged with
[pkgskills](https://pypi.org/project/pkgskills/), declared in `host.py`
(plan [`019-adopt-pkgskills`](../.planners/plans/019-adopt-pkgskills/plan.md)):
the body lives only in `citefinder/prompts/skills/use-citefinder/SKILL.md` and
is printed by `citefinder skill`; each file in `references/` is a declared
`Doc` printed by `citefinder doc use-citefinder/<name>`. Prompts write
commands as `{cli} ...`, rendered to the mode-correct invocation, and
`tests/test_host.py` checks every such mention resolves.
`.claude/skills/use-citefinder/SKILL.md` is a **generated stub** — frontmatter
triggers plus a pointer to that command — written by `citefinder install
--local`. Edit the prompt body; the stub does not need regenerating unless the
frontmatter or the stub template itself changes. `citefinder install --check`
reports stub drift. Bump the body's `metadata.version` when its instructions
change materially.

Of the four bib-verification modules (`bib`, `signals`, `adapters`, `verify`;
plan
[`001-absorb-bib-verification-scripts`](../.planners/plans/001-absorb-bib-verification-scripts/plan.md)),
`signals.py` is shape-independent, `adapters.py` is the per-source JSON
boundary, `verify.py` orchestrates lookups against a `Source`. The raw record
shapes those adapters read are declared in `models.py` as deliberately
incomplete `TypedDict`s (plan
[`014-source-record-models`](../.planners/plans/014-source-record-models/plan.md)):
every key is optional, coverage comments say how often a surveyed record
carried it, and `citefinder drift <cache.jsonl>` (`cache_drift` in the
library) reports what real records carry that the model does not. Add a key
when a consumer starts reading it, or when drift shows it on most records.

`fragments.py` finds and assesses a split OpenAlex author profile (plan
[`022-author-fragment-detection`](../.planners/plans/022-author-fragment-detection/plan.md)).
Its thresholds (the search and candidate caps, the shared co-author count and
share, the share of works that makes a field the anchor's) are constants at
the top of the module, each measured on real anchors and recorded in the
plan's Log; change one with a measurement, not by feel. An author search
costs ten times a works list, and the works pages are trimmed before they are
cached (`_trim_author_work` in `openalex.py`) because the shared cache is
replayed into memory on every CLI call.

`build.py` goes from cached records to a `.bib` (plan
[`023-build-bib-from-records`](../.planners/plans/023-build-bib-from-records/plan.md)),
the reverse of `verify`. It never touches the network: `build_bib` reads
`CachedLookup`s found by cache key. Every built value is a `BuiltField` with a
`Label`; a rule that can be wrong must return `Label.INFERRED` with a `reason`
and the record's own value in `raw`, never a `copied` or `normalized` field.
[`docs/build-bib.md`](../docs/build-bib.md) holds the field table and the
measured rates; a new rule or a changed one updates both, with a measurement
(the plan's `measure_name_splits.py` is the one for the OpenAlex name split).

The person and organization lookups (plan
[`024-person-and-organization-lookups`](../.planners/plans/024-person-and-organization-lookups/plan.md))
report candidates with evidence and never merge or write a choice back.
`identifiers.py` returns a value it cannot parse unchanged, never `None`
(only `n/a`-style tokens become `None`), because a caller may write results
back over a person's own data; keep it stdlib-only with no package imports.
`orcid.py` is kept movable: the rest of the package uses its public names
only. Its name verdicts judge the family name and reuse
`fragments.match_names`; the rule that an other name on the record can make
`ok` came from a live run recorded in the plan's Log, so change a rule with
real records, not by feel. The ORCID, ROR, and Wikidata clients send no
`mailto`; ROR's `client_id` is a credential like `api_key` (`CREDENTIAL_KEYS`
in `config.py`).

## Configuration

The user-facing reference (the two TOML files, every key, the precedence
table) is the README's [Configuration](../README.md#configuration) section;
keep it there, not here. What a contributor needs beyond it:

- Config files are CLI-only. `_load_configs` in `cli.py` populates the env
  names (`CITEFINDER_CACHE_DIR`, `<SOURCE>_MAILTO`, `<SOURCE>_MAX_RETRIES`,
  ...) at CLI import, so every command reads one source, and `citefinder
  config` prints the resolved values with where each came from. The library
  never loads a config file: callers pass values to the client constructors
- A credential (`CREDENTIAL_KEYS` in `config.py`: OpenAlex's `api_key`, ROR's
  `client_id`) is read from the user config or `.env` only. A project config
  is meant to be committed, so one there is ignored with a warning
- Single lookups default to `~/.cache/citefinder/<source>.jsonl`. `verify` and
  `build-bib` have no default cache root (`_bib_root` in `cli.py` exits 2):
  they write a folder per bib file, and the package does not pick a place in
  the caller's working directory. The folder is
  `<root>/<bib-dir>[-<bib-stem>]/`, named for the bib's parent directory
  alone, so two bibs in same-named directories share one under one root
  (plan [`026-data-storage-layout`](../.planners/plans/026-data-storage-layout/plan.md))

## Development

- Install: `uv sync --all-groups`
- Tests: `uv run pytest` (coverage runs by default; CI fails below the `fail_under` floor in `pyproject.toml`)
- Linting: pre-commit hooks run ruff format + lint on commit
- Type checking: pre-commit hooks run pyrefly on commit (strict preset)
- Stop hook: `.claude/hooks/lint-typecheck.sh` runs `ruff check`, `ruff format --check`, and `pyrefly check` (non-mutating) when a session ends, mirroring CI. It checks the nearest `pyproject.toml` above the working directory, so a `.worktrees/` checkout is gated against its own environment
- CI: GitHub Actions runs lint + type check + test matrix (Python 3.11–3.14) on push/PR to dev/main

## Release Automation

Use [stanza](https://github.com/gitronald/stanza) for release workflows:

```bash
stanza release [patch|minor|major|prerelease]
stanza init
```
