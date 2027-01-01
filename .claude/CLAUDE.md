# citefinder

## Package Structure

```
citefinder/
├── __init__.py         # public API re-exports
├── _base.py            # cached JSON client bases (CachedJsonClient, AgentContactClient)
├── cache.py            # JSONL cache, layered read-only fallbacks, maintenance
├── client.py           # CrossrefClient
├── config.py           # cache-path resolution and config-file loading (CLI only)
├── openalex.py         # OpenAlexClient, abstract reconstruction, OA locations, DataCite routing
├── openlibrary.py      # OpenLibraryClient (books by ISBN, search)
├── loc.py              # LocClient (Library of Congress SRU) and MARC reader
├── books.py            # book records by ISBN, compare_book
├── bib.py              # bib parsing and query helpers
├── signals.py          # Status, BibCitation, Work, signal checks
├── models.py           # TypedDicts for raw source records, drift check
├── adapters.py         # pure JSON adapters to Work, AuthorProfile, AuthorWork
├── verify.py           # Source, Result, verify_entry orchestration
├── fragments.py        # split author-profile check
├── build.py            # bib builder with per-field provenance
├── bib_table.py        # bib <-> wide polars DataFrame
├── identifiers.py      # canonical person-record link forms, stdlib only
├── orcid.py            # OrcidClient, ORCID name verdicts
├── person.py           # find_person: OpenAlex profiles under a name
├── ror.py              # RorClient (affiliation matcher)
├── wikidata.py         # WikidataClient
├── worldbank.py        # WorldBankClient (Documents & Reports catalog), parse_wds
├── pmc.py              # PmcClient (NCBI's PMC Cloud Service), pmcid_from, pmc_locations
├── host.py             # pkgskills Host declaration
├── prompts/
│   ├── __init__.py     # package-data marker
│   └── skills/use-citefinder/
│       ├── SKILL.md    # canonical `use-citefinder` skill body
│       └── references/ # docs loaded with `citefinder doc use-citefinder/<name>`
└── cli.py              # Typer CLI: doi, isbn, search, author, authors-from-cache (--same-names), author-fragments, orcid, person, ror, wikidata, worldbank, pmc, ratelimit, bib-to-table, table-to-bib, verify (--books), build-bib (--strict), drift, config, crossref (doi, search, chapter) and cache (stats, merge, compact) subcommands; skill, doc, install, uninstall mounted from pkgskills
```

`.claude/skills/use-citefinder/SKILL.md` is a generated stub: edit the skill
body in `citefinder/prompts/skills/use-citefinder/`, never the stub
(`.claude/rules/skill-packaging.md` loads when you touch either).

`signals.py` is shape-independent, `adapters.py` is the per-source JSON
boundary, and `verify.py` orchestrates lookups against a `Source`. `models.py`
declares the raw record shapes as deliberately incomplete `TypedDict`s; its
docstring says when to add a key.

`fragments.py` thresholds are measured constants at the top of the module;
change one with a measurement, not by feel (see its docstring).

`build.py` never touches the network; a rule that can be wrong must return
`Label.INFERRED` with a `reason` and the record's own value in `raw`, never a
`copied` or `normalized` field. A new or changed rule updates
[`docs/build-bib.md`](../docs/build-bib.md) with a measurement.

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
real records, not by feel. The ORCID, ROR, Wikidata, and World Bank clients
send no `mailto`; ROR's `client_id` is a credential like `api_key` (`CREDENTIAL_KEYS`
in `config.py`).

`worldbank.py` (plan
[`028-world-bank-documents`](../.planners/plans/028-world-bank-documents/plan.md))
follows the same rule: a title search returns candidates, and only a guid or
a curated link identifies a document. It sends no `fl` field list, since the
API then drops `authors`; it trims each page itself before caching.

`pmc.py` (plan
[`030-pmc-cloud-locations`](../.planners/plans/030-pmc-cloud-locations/plan.md))
says where a file is and never fetches full text. `oa_locations` makes no
request and does not call it; a caller joins the two lists. The store has no
flag for a preprint, so `_article_version` reads `Preprint.` from the
`citation`, and falls back to the preprint server's name or DOI with a warning:
change that rule with real records, not by feel.

## Configuration

The CLI reads a project config (`citefinder.toml` or `[tool.citefinder]`) and a
user config; precedence and keys are in the README's
[Configuration](../README.md#configuration) section, kept there, not here.
`uv run citefinder config` prints resolved values with their sources.

- Config files are CLI-only: `_load_configs` in `cli.py` populates the env
  names at CLI import. The library never loads a config file; callers pass
  values to the client constructors
- A credential (`CREDENTIAL_KEYS` in `config.py`: OpenAlex's `api_key`, ROR's
  `client_id`) is read from the user config or `.env` only. A project config is
  meant to be committed, so one there is ignored with a warning
- Single lookups default to `~/.cache/citefinder/<source>.jsonl`. `verify` and
  `build-bib` have no default cache root (`_bib_root` in `cli.py` exits 2): the
  package does not pick a place in the caller's working directory

## Development

- Install: `uv sync --all-groups`
- Tests: `uv run pytest` (coverage runs by default; CI fails below the `fail_under` floor in `pyproject.toml`)
- Linting: pre-commit hooks run ruff format + lint on commit
- Type checking: pre-commit hooks run pyrefly on commit (strict preset)
- Stop hook: `.claude/hooks/lint-typecheck.sh` runs `ruff check`, `ruff format --check`, and `pyrefly check` (non-mutating) when a session ends, mirroring CI. It checks the nearest `pyproject.toml` above the working directory, so a `.worktrees/` checkout is gated against its own environment
- CI: GitHub Actions runs lint + type check + test matrix (Python 3.11–3.14) on push/PR to dev/main
