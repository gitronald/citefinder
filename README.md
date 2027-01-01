# citefinder

OpenAlex (default) + Crossref reference lookups with local JSONL caching.

A small Python library + CLI for verifying academic references against the
OpenAlex and Crossref APIs. Every lookup is appended to an append-only JSONL
log so repeated queries (across verification passes or sessions) are served
from the cache. Negative results (404s) are cached too, so known-missing DOIs
aren't re-hit.

OpenAlex is the default source: it merges Crossref + Unpaywall + ORCID + ROR
+ repository sources, so it covers what Crossref alone is missing — arXiv
DOIs (`10.48550/arXiv.*`), other preprints, repository deposits — and
frequently has richer metadata (abstracts, full author lists, affiliations)
for records that exist in both. Crossref is still available via the
`crossref` subcommand for its own workflows (book-chapter lookup, the
canonical published-deposit metadata).

Beside works, it looks up people and organizations: an ORCID iD checked
against its public record and a person's name, the OpenAlex author profiles
under a name with what tells namesakes apart, and an organization name
matched to [ROR](https://ror.org) and [Wikidata](https://www.wikidata.org)
records. Each returns candidates with their evidence, never a single answer.
`citefinder.identifiers` gives the canonical URL form of the profile links a
person record carries.

For World Bank reports, working papers, and policy notes, which often carry
no DOI, it searches the bank's own
[Documents & Reports](https://documents.worldbank.org) catalog by title
words, report number, or a `documents.worldbank.org/curated/...` link.

For biomedical papers, it finds the full-text files NCBI, the US center that
runs PubMed Central, offers programs in its
[PMC Cloud Service](https://pmc.ncbi.nlm.nih.gov/tools/pmcaws/): the addresses
of an article's XML, PDF, and plain text, by its PMCID (the `PMC` number that
names a paper there).

## Configuration

OpenAlex works without authentication, but a free API key gives you higher
limits and tier-specific endpoints. A `mailto` puts Crossref requests in its
polite pool, which allows a higher request rate. OpenAlex accepts a `mailto`
too, but it changed neither the budget nor the cost of a call when measured
([docs/openalex.md](docs/openalex.md)).

- OpenAlex docs: https://developers.openalex.org/
- Sign up / generate an OpenAlex key: https://openalex.org/login?redirect=/settings/api-key

The CLI reads its settings from two TOML files plus the environment:

- **Project config** — a `[tool.citefinder]` table in `pyproject.toml`, or a
  `citefinder.toml` for a repo with no `pyproject.toml` (a paper's LaTeX
  repo, say), found by walking up from the working directory. No new file is
  needed where a `pyproject.toml` exists. The nearest one wins; in one
  directory `citefinder.toml` beats `pyproject.toml`. Meant to be committed: where a repo's caches go, which
  contact address it sends.
- **User config** — `~/.config/citefinder/config.toml` (honors
  `$XDG_CONFIG_HOME`). Per machine: credentials and personal defaults.

Both take the same keys; every one is optional. As a `citefinder.toml` or the
user config:

```toml
cache_dir = "data/citefinder"   # relative: to this file's directory

[openalex]
api_key = "your-openalex-key"   # user config or .env only — see below
mailto = "you@example.com"
max_retries = 3                 # optional — see "Rate limits and retries"
min_interval = 0.1

[crossref]
mailto = "you@example.com"
max_retries = 3
min_interval = 0.34             # optional — the polite-pool rate is the default

[openlibrary]                   # books by ISBN — see "Book metadata by ISBN"
mailto = "you@example.com"      # sent in the User-Agent, as Open Library asks
max_retries = 3
min_interval = 1.0

[loc]                           # Library of Congress; no contact parameter
max_retries = 3
min_interval = 1.0

[orcid]                         # ORCID public API; anonymous, no contact sent
max_retries = 3
min_interval = 0.25

[ror]                           # ROR affiliation matching
client_id = "your-ror-client-id"  # user config or .env only, like api_key
max_retries = 3
min_interval = 6.0              # the default anonymously; 0.2 with a client id

[wikidata]                      # Wikidata entity search; no contact sent
max_retries = 3
min_interval = 0.5

[worldbank]                     # World Bank documents catalog; no contact sent
max_retries = 3
min_interval = 1.0

[pmc]                           # NCBI's PMC Cloud Service; no contact sent
max_retries = 3
min_interval = 0.1
```

In `pyproject.toml` the same keys sit under `[tool.citefinder]`,
`[tool.citefinder.openalex]`, `[tool.citefinder.crossref]`, and so on.

Precedence, highest first:

| Source | Names |
|---|---|
| CLI flag | `--cache`, `--out`, `--cache-dir`, `--api-key`, `--mailto`, `--max-retries`, `--min-interval` |
| Shell environment, then a project-local `.env` (cwd or any parent) | `CITEFINDER_CACHE_DIR`, `OPENALEX_API_KEY`, `OPENALEX_MAILTO`, `CROSSREF_MAILTO`, `OPENLIBRARY_MAILTO`, `ROR_CLIENT_ID`, and `<SOURCE>_MAX_RETRIES` / `<SOURCE>_MIN_INTERVAL` for `OPENALEX`, `CROSSREF`, `OPENLIBRARY`, `LOC`, `ORCID`, `ROR`, `WIKIDATA`, `WORLDBANK`, and `PMC` |
| Project config | `[tool.citefinder]` in `pyproject.toml`, or `citefinder.toml` |
| User config | `~/.config/citefinder/config.toml` |
| Built-in default | `~/.cache/citefinder/` for lookups, none for `verify` and `build-bib` (they stop and ask for a cache directory), 3 retries, and each source's own pacing (see [Rate limits and retries](#rate-limits-and-retries)) |

**`cache_dir`** is the one directory every cache path derives from. `doi`,
`search`, and the `crossref` subcommands write `<cache_dir>/<source>.jsonl`;
`verify` writes its output under `<cache_dir>/<bib-dir>[-<bib-stem>]/<source>/`
(`<bib-dir>` is the directory holding the `.bib`; see [CLI usage](#cli-usage)).
When nothing sets it, lookups use `~/.cache/citefinder/`. `verify` and
`build-bib` have no default: they write a folder per bib file, and exit 2
naming the ways to set a root (`--cache-dir`, `CITEFINDER_CACHE_DIR`, or
`cache_dir` in a config file) rather than choose a place in the working
directory. `verify --out DIR` needs no root: its fallback is then the shared
cache under `~/.cache/citefinder/`. A relative `cache_dir` in a
config file resolves against that file's directory, so `data/citefinder` in a
repo's project config means the repo's `data/citefinder` from any working
directory inside it; a relative `--cache-dir` or `CITEFINDER_CACHE_DIR`
resolves against the working directory, as flags do. An explicit `--cache`
(lookups) or `--out` (`verify`) always wins.

**Keep secrets out of the project config.** It is meant to be committed, so
an `api_key` or a ROR `client_id` there is ignored with a warning — put it
in `.env` or the user config. `mailto` is fine to commit. The user config is plain text; if your
environment is shared, `chmod 600 ~/.config/citefinder/config.toml` so it's
only readable by you.

**`citefinder config`** prints each resolved setting with its source
(`flag`, `env`, `project`, `user`, or `default`) and the paths the lookups
and `verify` would write to — the place to look when a cache landed
somewhere unexpected.

Library users: pass `cache_path=...`, `api_key=...`, and `mailto=...` to the
client constructors explicitly; `resolve_cache_path(source, cache_dir)`
returns the same `<cache_dir>/<source>.jsonl` the CLI uses. Config files are
CLI-only (they shouldn't be a surprise side effect of importing the library).

The API key is sent as `Authorization: Bearer ...`, never as a URL parameter,
so it doesn't land in cache keys, logs, or referer headers.


## Install

```bash
uv add citefinder
uv run citefinder install --local     # the Claude Code skill stub, vendored in this repo's .claude/
```

Commands in this README are written `uv run citefinder ...`, for citefinder as a
dependency of the current repo. To install it once for every repo instead, use
`uv tool install citefinder`, then `citefinder install` (stub into `~/.claude/`)
and plain `citefinder ...` commands.

Or for development:

```bash
git clone https://github.com/gitronald/citefinder
cd citefinder
uv sync
```

## Library usage

### OpenAlex (default)

```python
from citefinder import (
    OpenAlexClient,
    PmcClient,
    datacite_registrar,
    is_arxiv_doi,
    oa_locations,
    openalex_to_author,
    pmc_locations,
    pmcid_from,
    reconstruct_abstract,
)

openalex = OpenAlexClient(
    cache_path="~/.cache/citefinder/openalex.jsonl",
    mailto="you@example.com",  # optional contact; no measured effect on OpenAlex
)

# Single DOI (works for arXiv DOIs that Crossref doesn't index)
work = openalex.lookup_doi("10.48550/arXiv.2410.21554")

# Title-only search — tuned for citation verification. Handles OpenAlex's
# curly-apostrophe quirk and strips filter-reserved punctuation that would
# 400 the request, so straight ASCII inputs match curly-quoted indexed titles.
hits = openalex.search_title("Backstabber's Knife Collection", rows=3)

# Free-text search across titles + abstracts (noisier; prefer search_title
# for citation lookup)
hits = openalex.search("fact-checking large language models", rows=3)

# OpenAlex stores abstracts as an inverted index — reconstruct to plain text
abstract = reconstruct_abstract(work) if work else None

# Where an open copy may be, best first: the best location's PDF and landing
# page, then other open PDFs, then landing pages. Reads the record only; no
# request is made and no URL is checked.
for location in oa_locations(work) if work else []:
    print(location.kind, location.version, location.url)

# The files NCBI offers programs for a PubMed Central article, in the same
# shape. `pmcid_from` reads the record; `versions` makes the requests.
pmcid = pmcid_from(work) if work else None
if pmcid is not None:
    pmc = PmcClient(cache_path="~/.cache/citefinder/pmc.jsonl")
    for location in pmc_locations(pmc.versions(pmcid)):  # "pdf" or "xml"
        print(location.kind, location.version, location.license, location.url)

# Helpers for routing logic: DataCite DOIs are never in Crossref
assert is_arxiv_doi("10.48550/arXiv.2410.21554")
assert datacite_registrar("10.5281/zenodo.123") == "Zenodo"

# An author's profile, by OpenAlex author ID (bare, or the URL a work's
# `authorships[i].author.id` carries) or by ORCID. Returns the raw record;
# `openalex_to_author` keeps the fields a name check reads.
record = openalex.lookup_author("https://openalex.org/A5012345678")
profile = openalex_to_author(record)
if profile is not None:
    print(profile.display_name, profile.display_name_alternatives, profile.orcid)
```

`oa_locations` often lists a page on PubMed Central's website. That link is for
a person in a browser: NCBI forbids systematic download from the site.
`PmcClient` asks the PMC Cloud Service, its public store for programs, which
versions of the article it holds: one request for the list and a small one per
version, both cached, with no key and no contact sent. An empty list means that
the store lacks the article, as it does most whose only open copy is a PubMed
Central page. In a sample of 30 of those, 9 had XML and 3 had a PDF; the rest
are free to read there and not offered to programs. An article can be added
later, so `versions(pmcid, refresh=True)` asks again.

Each `PmcVersion` carries the store's version `number` (a higher one is not
better or newer), the `version` in OpenAlex's words (an author manuscript is
`acceptedVersion`, a preprint `submittedVersion`, and anything else
`publishedVersion`), the license, whether NCBI marks it `retracted`, and the
addresses, with plain text on `text_url` only. `pmc_locations` sorts published
before accepted before submitted, and PDF before XML within each. It includes
retracted versions, so check the flag. Licenses are written as OpenAlex writes
them, with one addition: `tdm` marks a manuscript that may be mined and used
within fair use, not redistributed freely. citefinder fetches no full text. If
you use the files, NLM, the library NCBI belongs to, asks to be acknowledged as
their source.

A work record embeds only an author's ID, profile name, and ORCID. The profile
adds what settles a name question the work cannot: the spelling the author's
profile prefers today, every spelling OpenAlex has merged into it
(`display_name_alternatives`), and the last known institutions. `AuthorProfile`
holds `id`, `display_name`, `display_name_alternatives`, `orcid`,
`works_count`, and `last_known_institutions` (names only). Every form of an
author ID shares one cache entry under `/authors/A…`; an ORCID lookup has its
own entry and also files the profile under its ID. A profile is OpenAlex's
automated disambiguation, so read it as evidence for a byline check, not as
the name to write.

That disambiguation can also split one person across several author IDs,
most often through a duplicate record of one paper that mints a new ID for
every author on it. `find_fragments` starts from one profile and looks for
the others:

```python
from citefinder import OpenAlexClient, find_fragments

openalex = OpenAlexClient(cache_path="data/citefinder/openalex.jsonl")
report = find_fragments(openalex, "A5012345678")  # an author ID or an ORCID
if report is not None:
    for candidate in report.candidates:
        result = candidate.assessment
        print(candidate.profile.id, result.verdict, result.reason)
    print(report.counts(), report.credits_before, report.credits_after)

# The two requests under it
profiles = openalex.search_authors("Jane Doe", rows=25)  # summary fields only
works = openalex.author_works("A5012345678")  # the first 200, trimmed
```

It searches for profiles under a compatible name (any order, initials,
diacritics folded), sets aside those with a different ORCID, and compares the
works of the rest with the anchor's. Each candidate gets a verdict:
`likely-fragment` (the same ORCID, a work with the title of one of the
anchor's on another record, or co-authors in common), `possible` (the name
and a field or an institution match, and the works settle nothing),
`different`, or `unchecked` (the name matches and `max_candidates` stopped
before its works were read). A name match alone never makes a fragment, and
nothing is merged or renamed: the report is for an editor to read. For a
duplicate title, `DuplicateTitle.doi_on` says which record carries the DOI,
which is the one to cite. `citefinder.fragments` also holds the parts:
`match_names` (the name comparison), `assess` (one candidate against an
`Anchor`), and `same_name_pairs` (profiles under different IDs whose names
match in full).

An author search costs ten times a works list against OpenAlex's daily
budget, and a profile lookup is free, so `find_fragments` makes at most
`max_searches` (default 3) searches and reads at most `max_candidates`
(default 50) works lists, full-name matches and the smallest profiles first.
Search results keep six summary fields and each works page is trimmed to the
fields compared before it is cached, since a whole work is about 8 KB of
mostly affiliation strings. Pass `refresh=True` to fetch the searches and
works lists again: a cached search does not learn that OpenAlex has since
merged or split a profile.

The `mailto` argument is optional. OpenAlex's documentation no longer
describes a polite pool, and a measured request with a `mailto` had the same
budget and cost as one without ([docs/openalex.md](docs/openalex.md)). The
cache key strips `mailto`, so changing it doesn't invalidate prior entries.

### Crossref

```python
from citefinder import CrossrefClient

client = CrossrefClient(
    cache_path="~/.cache/citefinder/crossref.jsonl",
    mailto="you@example.com",  # Crossref's polite pool: a higher request rate
)

# Single DOI
work = client.lookup_doi("10.1126/science.aap9559")
print(work["title"][0])

# Bibliographic search (author + title + year)
hits = client.search_bibliographic("Wolfowicz hate speech meta-analysis", rows=3)

# Book chapter via {book_doi}.{NNN} pattern
chapter = client.lookup_book_chapter("10.1017/9781108890960", 5)
```

Crossref honors `mailto` for its polite pool; OpenAlex accepts one with no
measured effect. The cache key strips it on either side, so rotating the
email doesn't invalidate prior entries.

OpenAlex's schema differs from Crossref. The record shapes are declared as
`TypedDict`s in `citefinder.models` (`CrossrefWork`, `OpenAlexWork`,
`OpenAlexAuthorProfile`, `OpenAlexAuthorSearchPage`, and their nested parts;
the model is rough and grows as fields get used), and
`citefinder drift <cache.jsonl>` lists what the records in a cache carry that
the model does not. Quick map of the fields verify uses:

| Field | Crossref | OpenAlex |
|---|---|---|
| Title | `work["title"][0]` (+ optional `subtitle[0]`) | `work["display_name"]` |
| First author | `work["author"][0]["family"]` (surname only) | `work["authorships"][0]["author"]["display_name"]` (**full name** — parse for surname) |
| Container | `work["container-title"][0]` (+ `short-container-title`) | `work["primary_location"]["source"]["display_name"]` (+ `host_venue` on older records) |
| Year | `published-print` / `published-online` / `issued` / `created` → `["date-parts"][0][0]` | `work["publication_year"]` (int) |

The two sources regularly disagree on a work's year because they index
different events: Crossref's `published-print` tracks the printed
issue/volume year, while OpenAlex's `publication_year` often collapses to
the online-first date — or, for books, to a precursor work (e.g., the
dissertation a monograph grew out of; a `type` of `dissertation` or
`posted-content` next to a journal/monograph DOI is the giveaway). Treat a
year mismatch as a flag for review, and default to the final printed
record: the journal volume year, or the publisher's first-published edition
year for books.

### Rate limits and retries

Both clients retry a request that comes back `429` (rate limited) or
`502`/`503`/`504` (gateway errors), up to `max_retries` times (default 3),
before raising the original `HTTPError`. The wait honors the response's
`Retry-After` header when present — both the delta-seconds and the HTTP-date
form — and otherwise backs off exponentially from `backoff_base` (default
1 s: 1 s, 2 s, 4 s, each plus up to half a step of jitter). Any single wait
is capped at `max_wait` (default 60 s). Other 4xx responses raise
immediately, and 404 is still cached as `None`.

Requests can also be paced: `min_interval` is the minimum number of seconds
between the start of consecutive requests from one client instance. Each
client defaults to the rate its API advertises. `OpenAlexClient` uses `0.1`
(10/s), well inside OpenAlex's 100/s ceiling. `CrossrefClient` resolves its
own: `1.0` (1/s) anonymously, or `0.34` (3/s) when contact information puts
the request in Crossref's polite pool — a `mailto` argument, or a `mailto:`
in the User-Agent, both count. Supplying a `mailto` therefore speeds the
client up rather than leaving it to find the higher rate by hitting 429s.

Passing `min_interval` explicitly — including `0`, unpaced — overrides the
resolved default. Cache hits are not requests and are never paced. All four
knobs must be finite and non-negative; anything else raises `ValueError` at
construction.

Where those numbers come from, and how to re-measure them:
[docs/crossref.md](docs/crossref.md) for Crossref's advertised rates and the
polite pool, [docs/openalex.md](docs/openalex.md) for OpenAlex's daily credit
budget, what each lookup costs, and why pacing is not its binding constraint.

```python
openalex = OpenAlexClient(
    cache_path="~/.cache/citefinder/openalex.jsonl",
    max_retries=5,  # extra attempts after the first; 0 disables retrying
    backoff_base=1.0,  # first backoff step when there is no Retry-After
    max_wait=60.0,  # ceiling on any single wait
    min_interval=0.2,  # seconds between requests
)
openalex.lookup_doi("10.48550/arXiv.2410.21554")
print(openalex.retries)  # retries so far on this instance
print(openalex.network_calls)  # requests that reached the network
```

Each retry logs one warning on the `citefinder` logger naming the status,
the attempt, and the wait. The `retries` counter on the client tallies them
for the run, and `citefinder verify` prints it in its summary line.

Alongside it, `network_calls` counts the requests that missed the cache and
went out, one per call regardless of how many times it was retried. It is
the counter to read for cache effectiveness: the cache's size only moves
when a *new* key is stored, so a refetch — or a client with no cache at all
— leaves it flat while requests are still going out.

Error responses are never cached: nothing is written until a 2xx or 404
arrives, so a run that hit the rate limit can simply be re-run once the
limit clears. There is no cache line to purge.

On the CLI, `--max-retries` and `--min-interval` are accepted by `doi`,
`search`, `verify`, and the `crossref` subcommands. `OPENALEX_MAX_RETRIES` /
`OPENALEX_MIN_INTERVAL` and `CROSSREF_MAX_RETRIES` / `CROSSREF_MIN_INTERVAL`
are the environment fallbacks, and `max_retries` / `min_interval` under
`[openalex]` / `[crossref]` in `config.toml` the lowest-priority ones.

### Bib verification

A `.bib` file can be parsed and verified against either source end-to-end:

```python
from citefinder import (
    OpenAlexClient,
    Source,
    parse_entries,
    verify_entry,
)

source = Source(name="openalex", client=OpenAlexClient(cache_path="cache.jsonl"))

for entry in parse_entries(open("refs.bib").read()):
    result = verify_entry(entry, source)
    print(result.key, result.status, result.matched_doi)
```

Each `Result` reports a `Status` (matched / probable / mismatch / doi-not-found / not-indexed / unmatched / skip-source / error) plus the four signals — title, year, first-author surname, container — that drove the verdict. `BibCitation` and `Work` are the canonical shapes; `crossref_to_work` and `openalex_to_work` adapt source-specific JSON into `Work`. See `citefinder/signals.py` for the signal-check thresholds.

### Building a bib from cached records

`verify` checks a bib against the sources; `build_bib` goes the other way, from cached lookups to entries. It makes no network request, so the same DOI list, caches, and corrections give the same bib:

```python
from pathlib import Path

from citefinder import build_bib, render_bib
from citefinder.build import cached_lookups, read_dois
from citefinder.cache import read_records

build = build_bib(
    read_dois(open("dois.txt").read()),
    cached_lookups(read_records(Path("crossref.jsonl")), "crossref"),
    cached_lookups(read_records(Path("openalex.jsonl")), "openalex"),
)
print(render_bib(build.entries))
for entry, name, field in build.inferred():
    print(entry.key, name, field.reason)  # every value a rule guessed
```

Crossref's fields are used where Crossref has the DOI, and OpenAlex's where it does not or where Crossref lacks a field. Each field is a `BuiltField` with its `source`, its record `path`, and a label: `copied` (as in the record), `normalized` (cleaned, with nothing guessed: entities, dashes, inline tags, a joined subtitle), `inferred` (a rule that can be wrong: a family name split from an OpenAlex name string, a print year chosen over an online one, a title's case restored), or `override` (from a file of checked corrections). An inferred field keeps the record's own value and what the other source gave. [docs/build-bib.md](docs/build-bib.md) has the field table, how often each rule fires, and the corrections file.

### Book metadata by ISBN

Most trade books have no DOI, so Crossref and OpenAlex return `unmatched` or a same-word article, and the fields a book citation needs — full title with subtitle, publisher or imprint, place of publication, year — go unchecked. `book_record` runs the chain a librarian would: the ISBN to an [Open Library](https://openlibrary.org) edition, its Library of Congress Control Number to the [Library of Congress](https://www.loc.gov) catalog record (the Cataloging in Publication data printed on the copyright page), merged field by field with the catalog winning:

```python
from citefinder import LocClient, OpenLibraryClient, book_record

record = book_record(
    "978-0-374-61932-9",
    OpenLibraryClient(cache_path="openlibrary.jsonl", mailto="you@example.com"),
    LocClient(cache_path="loc.jsonl"),
)
record.full_title  # 'Enshittification: why everything suddenly got worse and ...'
record.place  # BookField(value='New York', source='loc')
record.publisher.value  # 'MCD, Farrar, Straus and Giroux' — the imprint and its parent
```

Every field is a `BookField` carrying its `source`: `loc` for the catalog record, `openlibrary` for an edition a library catalog fed, or `openlibrary:retailer` for one fed only by retailer feeds (Amazon, Better World Books) — usually right, never confirmed, so it is reported as a lead rather than a value to apply. A source that lacks a field leaves it `None`; silence never counts as agreement. When Open Library has no edition or no LCCN, the catalog is asked by ISBN directly. `LocClient` talks to the catalog's SRU gateway (plain HTTP; it speaks no TLS) and caches the MARCXML parsed into JSON, so both caches stay JSONL; `parse_marcxml` and `marc_book` are exposed for reading other MARC records.

`verify_entry(entry, source, books=BookLookup(openlibrary, loc))` uses the chain for `@book`, `@inbook`, and `@incollection` entries that carry an `isbn` and no `doi` (`method="isbn"`), checking title, year, and first contributor as the DOI path does and filling `Result.suggestions` with what the bib should add or change (a missing `location`, a dropped subtitle) and where each value came from. A bib `publisher` that names only the imprint is not flagged. A chapter entry is checked as its container: `booktitle` and `editor` stand in for `title` and `author`. Entries without an `isbn` keep their source verdict and get Open Library search hits as `candidates`, each with an `isbn` to confirm.

### People and organizations

```python
from citefinder import (
    OpenAlexClient,
    OrcidClient,
    RorClient,
    WikidataClient,
    WorldBankClient,
    find_person,
    verify_orcid,
)
from citefinder.identifiers import misplaced, normalize, valid_orcid

# An ORCID iD: check digit, public record, and the record's names
check = verify_orcid(
    "0000-0002-1825-0097", "Josiah Carberry", OrcidClient(cache_path="orcid.jsonl")
)
check.verdict  # OrcidVerdict.OK
check.names  # OrcidNames(given='Josiah', family='Carberry', credit=None, other=[...])
valid_orcid("0000-0002-1825-0098")  # False: the check digit is wrong, no request made

# The OpenAlex profiles under a name, the leading ones read in full
report = find_person(
    OpenAlexClient(cache_path="openalex.jsonl"),
    "Jane Doe",
    institution="Example University",
    since=2022,
    coauthors=["John Roe"],
)
for candidate in report.candidates:
    print(candidate.display_name, candidate.orcid, candidate.last_known_institutions)

# An organization name or a whole affiliation string
RorClient(cache_path="ror.jsonl").match_affiliation(
    "Dept. of Physics, Stanford University"
)
WikidataClient(cache_path="wikidata.jsonl").lookup("Stanford University")

# A World Bank document by its link, or candidates by report number or title
wb = WorldBankClient(cache_path="worldbank.jsonl")
wb.by_url("https://documents.worldbank.org/curated/en/589171637156811373")
wb.search(report="WPS9852")
wb.search("Lesotho poverty assessment", rows=5)

# Profile links in canonical form; what does not parse comes back unchanged
normalize("twitter", "@jane_doe")  # 'https://x.com/jane_doe'
normalize("linkedin", "linkedin.com/in/jane-doe/?utm_source=share")
misplaced("website", "https://www.linkedin.com/in/jane-doe")  # 'linkedin'
```

`verify_orcid` reads `/v3.0/{iD}/personal-details` from ORCID's public API, anonymously, and judges the record's names against the name on the family name, since records split names in ways the fields do not promise (a whole name under given names, a middle name under family name). Its verdicts: `ok` (the name matches, or the family name matches and an other name on the record matches in full), `name-partial` (the family name matches and the rest differs, or an other name on the record matches while the family name does not), `name-absent` (the record hides its names), `name-mismatch`, `not-found`, `bad-checksum`, and `error` (the request failed). Names are compared with the same folding and initials rule as `author-fragments` (`fragments.match_names`).

`find_person` searches author profiles by name, then reads the profile (its topics) and the first works page of each leading candidate: the most recent works, and the works shared with each named co-author, each with a `match` of `strong` or `weak` (an initial or a partial name, which any namesake satisfies). The `institution` hint matches whole words in order, so `Sample` finds `Sample Institute` and `Sam` does not. `name_match` is the best match over every spelling on a profile, and `display_name_match` the preferred spelling's alone; a profile whose preferred name does not match while another spelling does has usually absorbed other people's works.

`RorClient.match_affiliation` uses ROR's affiliation matcher, which also parses a whole affiliation line; each `RorCandidate` carries the score, the matching type, and whether ROR `chosen` it. Anonymous requests are paced at one per six seconds (ROR allows 50 in five minutes); a client id from ROR, passed as `client_id` or set as `ROR_CLIENT_ID`, raises the limit and goes in a header, never a cache key. `WikidataClient.lookup` searches labels and aliases and reads each hit's website (P856), countries (P17), and ROR id (P6782), at most three requests. A label match is not identity for either: read the description, country, and website before taking a candidate.

None of these sends a personal contact: ORCID asks for none, and ROR and Wikidata get the package's User-Agent.

`WorldBankClient` searches the World Bank's Documents & Reports catalog (`search.worldbank.org/api/v3/wds`), anonymously and paced at one request a second. `by_guid` and `by_url` find the one document behind a `documents.worldbank.org/curated/en/<guid>/...` link (landing page, PDF, or text file) or a `.../documentdetail/<guid>/...` landing page; `search` takes title words, a report number (`repnb`, with spaces dropped, since the catalog writes `WPS9852`), or both, and returns candidates, since report titles repeat across series, languages, and volumes. Each `WbDocument` carries the title, report number, ISO date, type, series and series number (from `colti`), authors in the catalog's `Family, Given` form, the owning unit, DOIs, and the landing, PDF, and text links. `authors` is empty when the catalog records none, and the owning unit is reported beside it; the client never invents a corporate author. The record is the bank's metadata, not the title page: use it for what the document is silent on, and trust the document where the two disagree. `parse_wds` flattens a decoded answer without the network. No `fl` field list is sent, because with one the API leaves `authors` out; each page is trimmed to the fields read before it is cached, and an empty result is cached like a 404.

### Bib ↔ table

A `.bib` file can be loaded into a wide polars DataFrame (one row per entry, one column per field) for inspection or bulk editing, then serialized back:

```python
from citefinder import bib_to_table, table_to_bib

df = bib_to_table(open("refs.bib").read())  # key, entry_type, then fields alphabetical
new_bib = table_to_bib(df)  # back to .bib, null cells skipped
```

`bib_to_table` lowercases field keys (`DOI` → `doi`) and stores the entry kind in `entry_type` to avoid collision with the literal `type` field that some entries carry (e.g., SSRN papers set `type = {SSRN Scholarly Paper}`). `table_to_bib` requires `key` and `entry_type` columns and serializes the rest in column order. The round-trip is lossless on field values and entry types; the original within-entry field order and any source-file `@string`/`@comment` blocks are not preserved. Both refuse input they cannot round-trip: `bib_to_table` raises `ValueError` on a bib field literally named `key` or `entry_type` rather than overwriting it, and `table_to_bib` raises on a value with unbalanced braces, since the `.bib` it would write drops every later field on re-parse.

## CLI usage

```bash
uv run citefinder --version                                     # installed version (also -V)

# OpenAlex (default)
uv run citefinder doi 10.48550/arXiv.2410.21554 --mailto you@example.com
uv run citefinder search "Backstabber's Knife Collection" --rows 3

# OpenAlex author profiles
uv run citefinder author A5012345678                            # summary fields, by author ID (bare or URL)
uv run citefinder author 0000-0002-1825-0097                    # ...or by ORCID
uv run citefinder author A5012345678 --raw                      # the whole OpenAlex record
uv run citefinder authors-from-cache data/citefinder/paper/openalex/openalex.jsonl  # every author on a run's works, as TSV
uv run citefinder authors-from-cache data/citefinder/paper/openalex/openalex.jsonl --same-names  # pairs of IDs whose names match in full
uv run citefinder author-fragments A5012345678                  # other profiles that may be this author, each assessed
uv run citefinder author-fragments A5012345678 --all            # ...listing the `different` and `unchecked` ones too
uv run citefinder author-fragments A5012345678 --refresh        # ...refetching what the cache holds

# People and organizations
uv run citefinder orcid 0000-0002-1825-0097 --name "Josiah Carberry"   # iD, record, and name check
uv run citefinder orcid 0000-0002-1825-0097 --offline           # check digit only, no request
uv run citefinder person "Jane Doe"                             # OpenAlex profiles under the name
uv run citefinder person "Jane Doe" --institution "Example University" --since 2022 --coauthor-of "John Roe"
uv run citefinder ror "Stanford University"                     # ROR affiliation matching
uv run citefinder ror "Dept. of Physics, Stanford University, Stanford, CA"   # ...a whole affiliation line
uv run citefinder wikidata "Stanford University"                # Wikidata items with website, country, ROR id
uv run citefinder worldbank --guid "https://documents.worldbank.org/curated/en/589171637156811373"   # a World Bank document by link
uv run citefinder worldbank --report WPS9852                    # ...by report number
uv run citefinder worldbank "Lesotho poverty assessment" --rows 5 --json   # ...candidates by title words

# Full-text files
uv run citefinder pmc PMC12710897                               # XML, PDF, and plain text in NCBI's store
uv run citefinder pmc "https://pmc.ncbi.nlm.nih.gov/articles/PMC12710897/" --json   # ...from a link, as JSON

# Crossref
uv run citefinder crossref doi 10.1126/science.aap9559 --mailto you@example.com
uv run citefinder crossref search "Wolfowicz hate speech meta-analysis" --rows 3
uv run citefinder crossref chapter 10.1017/9781108890960 5

# .bib verification
uv run citefinder verify refs.bib                               # full pipeline (defaults to OpenAlex)
uv run citefinder verify refs.bib --source crossref             # ...or against Crossref
uv run citefinder verify refs.bib --out path/to/output/dir/     # custom output directory
uv run citefinder verify refs.bib --no-fallback                 # skip the shared cache; read only this run's
uv run citefinder verify refs.bib --books                       # + check @book/@inbook/@incollection by ISBN

# .bib from cached records (no network; see docs/build-bib.md)
uv run citefinder build-bib paper/refs.bib                      # DOIs from <cache-dir>/paper/dois.txt
uv run citefinder build-bib paper/refs.bib --strict             # fail, writing nothing, on any guessed field
uv run citefinder build-bib paper/refs.bib --dois dois.txt --overrides fixes.toml

# Books by ISBN: Open Library, then the Library of Congress
uv run citefinder isbn 978-0-374-61932-9                        # merged record, each field with its source
uv run citefinder isbn 9780374619329 --no-loc                   # stop at Open Library

# .bib ↔ table
uv run citefinder bib-to-table refs.bib                            # wide polars table to terminal
uv run citefinder bib-to-table refs.bib --csv > refs.csv           # ...or CSV to stdout
uv run citefinder bib-to-table refs.bib --fields title,year,doi    # subset of columns
uv run citefinder table-to-bib refs.csv                            # CSV back to .bib on stdout
uv run citefinder table-to-bib refs.csv --out refs.regen.bib       # ...or to a file

# Rate limits (see "Rate limits and retries" above)
uv run citefinder ratelimit                                        # quota the last request saw; asks only if none
uv run citefinder ratelimit --refresh                              # take a reading now (zero credits on OpenAlex)
uv run citefinder ratelimit --source crossref                      # ...for Crossref instead

# Configuration (see "Configuration" above)
uv run citefinder config                                           # resolved settings, their sources, and cache paths
uv run citefinder drift data/citefinder/paper/openalex/openalex.jsonl  # keys the cached records carry that citefinder.models lacks

# Cache maintenance (see "Cache maintenance" below)
uv run citefinder cache stats                                      # what every cache under cache_dir holds
uv run citefinder cache merge                                      # dry run: consolidate into <cache-dir>/<source>.jsonl
uv run citefinder cache merge --write                              # ...and apply it
uv run citefinder cache compact data/citefinder/openalex.jsonl     # dedupe one file to a line per key

# Claude Code skill (see "Claude Code skill" below)
uv run citefinder skill                                            # print the skill body
uv run citefinder doc --list                                       # reference docs the body loads
uv run citefinder install                                          # stub into ~/.claude/
uv run citefinder install --local                                  # ...or the current repo
uv run citefinder install --check                                  # status table; exits 1 unless ok
uv run citefinder uninstall --local                                # dry run: list the generated files it would remove
```

`verify` walks each entry: if a `doi` field is present it resolves the DOI; otherwise it searches: Crossref by author + title + year, OpenAlex (the default source) by title alone, with the author and year checked against each hit. Each result is checked against four signals (title, year, first-author surname, container) and bucketed by status. Output goes to `<cache_dir>/<bib-dir>[-<bib-stem>]/<source>/`: a `<source>.jsonl` cache and a structured `results.json`. There is no default cache directory for a bib file, so set one (see [Configuration](#configuration)) or pass `--out`. `<bib-dir>` is the name of the directory holding the `.bib`, and the `-<bib-stem>` suffix is added for any file not named `refs.bib`, so `paper/refs.bib` lands in `paper/` and `paper/extra.bib` in `paper-extra/`. Two bib files can still resolve to one folder under one root (`a/paper/refs.bib` and `b/paper/refs.bib`), and nothing detects it: they would share one `results.json`, DOI list, overrides, and provenance. Give each its own `--cache-dir`, or `--out` for a `verify` report alone. Re-running is cheap — every cache hit is served from disk.

Read `results.json` by `method` × `status`:

- `method=doi` with `mismatch` — a real defect: the bib's own DOI resolves to a different work.
- `method=doi` with `probable` — the DOI resolved but the title disagrees, or too few fields could be checked; usually a deficient bib title or missing fields, occasionally a typoed DOI that lands on a related paper.
- `method=doi` with `matched` and a non-empty `note` — the DOI resolved and the other signals confirm the work, but one field disagrees. With OpenAlex that is usually the source's metadata (a title truncated at the colon, a series name instead of the booktitle, a preprint year), not a reason to rewrite the entry.
- `method=search` with `matched` and a non-empty `matched_doi` — a DOI candidate for an entry that lacked one.
- `method=search` with `mismatch` or `probable` — usually a wrong-work false positive (books, reports, and other sources the index carries poorly), not a reason to rewrite the entry.
- `unmatched` (or `skip-source` for `@online`/`@misc`) with a "title too short" note — a bib title of fewer than three words cannot select a search hit; pick from `candidates` by hand.
- `not-indexed` — a Crossref run skips DataCite DOIs (arXiv, Zenodo) without a request, since Crossref never indexes them; verify those with `--source openalex`.
- `unmatched`, `skip-source`, and `doi-not-found` — noise unless they cluster around one publisher or entry type.

With `--books`, a book entry that has an `isbn` and no `doi` is checked against its catalog record instead of searched for (`method=isbn`), and each such result carries `suggestions` — fields the bib should add or change, each with the `source` it came from and whether it is `confirmed` by a catalog or only offered by a retailer-fed record. The Open Library and Library of Congress caches land beside the source cache in the output directory. `isbn` prints the same merged record for one ISBN, with the URL of each source's record. See [Book metadata by ISBN](#book-metadata-by-isbn).

`author` prints one OpenAlex author profile as JSON: `id`, `display_name`, `display_name_alternatives`, `orcid`, `works_count`, and `last_known_institutions`, or the whole record with `--raw`. It takes an author ID or an ORCID, not a name; anything else exits 2 without a request. `authors-from-cache` takes an OpenAlex cache (typically a `verify` run's `openalex.jsonl`), collects every distinct author ID on its DOI lookups — search pages are skipped, since most of their hits are not the cited work — and prints one tab-separated row per author (`id` as the work carries it, `display_name`, `alternatives`, `orcid`), with progress on stderr. Only works in that file are walked: a work `verify` answered from the shared fallback is not in it, so its authors have no row. It makes one request per author not yet cached and stores the profiles, cached 404s included, in the same file, so a re-run answers from disk and a run stopped by a rate limit resumes where it stopped. Like `verify`, it reads the shared `<cache_dir>/openalex.jsonl` as a read-only fallback for the profiles unless `--no-fallback` is given. Its summary counts the pairs of author IDs whose names match in full (any order, diacritics folded), and `--same-names` prints those pairs (`id_a`, `name_a`, `id_b`, `name_b`) in place of the table, with no further request: each is one person under two profiles or two namesakes.

`author-fragments` gathers the evidence for which, and can end at `possible` or `unchecked`. It takes an author ID or an ORCID, searches OpenAlex for profiles under a compatible name, sets aside those with a different ORCID, and compares the works of the rest with the anchor's. It prints JSON: the `anchor`, the `searches` made, the `candidates` with a `verdict`, a `reason`, and the `evidence` (duplicate titles with `doi_on` naming the record that carries the DOI, shared co-authors out of how many, the works compared out of how many the candidate has, shared fields and institutions), `counts` of every profile returned by how it was settled, and a `budget` with the searches, works lists, and network calls made and the credit balance before and after. `likely-fragment` and `possible` candidates are listed; `different` and `unchecked` ones are counted, and listed with `--all`. `--max-searches` (default 3) and `--max-candidates` (default 50) cap the cost, and the stderr summary says what each left out, when a search returned fewer profiles than matched, and when the anchor's name gave nothing to search. Everything is cached, so a re-run is free; `--refresh` fetches the searches and works lists again.

`orcid` prints the iD's `verdict`, a `detail`, its `url`, and the record's public `names`, and exits 1 on `bad-checksum`, `not-found`, `name-mismatch`, or `error`; `--offline` stops after the check digit and writes nothing. `person` prints the name search's candidates as JSON (ORCID, last known institutions, works count, `name_match`, `display_name_match`, `institution_match`, and for the first `--max-candidates`, default 5, topics, `recent` works, and `shared_works` per `--coauthor-of` name), with a summary on stderr saying what it left out. `ror` prints the `chosen` ROR id (null when ROR chose none) and the ranked `candidates`; `wikidata` prints the hits with how each matched. Both exit 1 when nothing matches. All four cache what they fetch under `<cache_dir>/<source>.jsonl` (`orcid`, `openalex`, `ror`, `wikidata`), and none merges or writes a choice back.

`worldbank` prints each document's title, report number, type, date, series, volume (when there are several), authors (`none recorded` when the catalog has none), owning unit, DOIs, guid, and links; `--json` prints the `query`, the catalog's `total`, and the parsed `documents`. `--guid` takes a guid or a curated link and cannot be combined with TERMS, `--report`, or `--rows`. It exits 1 when nothing matches, and with `--offline` (answer from the cache only) when the request is not cached; `--refresh` asks again. It caches under `<cache_dir>/worldbank.jsonl`.

`pmc` takes a PMCID, or the article's link at PubMed Central or Europe PMC, and prints each version NCBI's PMC Cloud Service holds: published, accepted, or submitted, whether it is retracted, its title, citation, and license, and the addresses of its PDF, XML, and plain text. `--json` prints the `pmcid`, the `versions`, and the PDF and XML `locations`, best first. It exits 1 when the store lacks the article and 2 when the argument holds no PMCID (a bare number could be a PubMed id); `--refresh` asks again. It caches under `<cache_dir>/pmc.jsonl`.

`bib-to-table` and `table-to-bib` are inverses: the first turns a `.bib` into a wide table (terminal view by default, `--csv` for piping), the second reads such a CSV back into a `.bib`. Useful for spreadsheet-style review or bulk edits before regenerating the file. The round-trip is lossless on data; within-entry field order and source-file formatting are not preserved. Input that cannot round-trip — a bib field named `key` or `entry_type`, a cell with unbalanced braces — is refused with an error and exit 1 rather than written out with data silently lost.

`build-bib` writes the `.bib` and, under the cache root in the directory `verify` uses for that bib, a `provenance.jsonl` with one line per entry: every field, where it came from, and whether it was copied, normalized, inferred, or overridden. It ends by listing each inferred field with its reason. A fix goes in `overrides.toml` in that directory, keyed by DOI with a `field`, a `value`, and a `reason`, and the field is labeled `override` on the next build. The build reads only cached lookups: a DOI that was never looked up is an error naming the command to run.

### CLI arguments

- `--cache PATH` — JSONL cache path. Defaults to `<cache_dir>/<source>.jsonl`
  for the source the command asks: `openalex.jsonl` for the top-level
  lookups and `person`, `crossref.jsonl` for the `crossref` subcommands, and
  `orcid.jsonl`, `ror.jsonl`, `wikidata.jsonl`, `worldbank.jsonl`, and
  `pmc.jsonl` for those commands, with
  `cache_dir` falling back to `~/.cache/citefinder/`. Separate files so
  sources don't mix. Overrides `--cache-dir`.
- `--cache-dir DIR` — Directory the cache path derives from; for `verify`,
  the directory its `<bib-dir>[-<bib-stem>]/<source>/` output goes under, and
  for `build-bib` the directory holding both the shared caches it reads and
  the bib's `<bib-dir>[-<bib-stem>]/` files. Also
  `CITEFINDER_CACHE_DIR` in the env or `cache_dir` in a project or user
  config. `verify` and `build-bib` require one of these. For per-project caches, set it once in the project config rather
  than passing a flag on every command — see
  [Configuration](#configuration).
- `--rows N` *(`search`, `crossref search`, `person`, `ror`, `wikidata`,
  `worldbank`)* —
  Number of results to return or candidates to read. The default differs by
  command; see its `--help`.
- `--mailto EMAIL` — Contact address for the source. It puts a Crossref
  request in the polite pool (a higher request rate); OpenAlex accepts it
  with no measured effect. Sent as a `?mailto=…` query param; stripped from the cache key, so
  rotating the email doesn't invalidate prior entries. Also `OPENALEX_MAILTO`
  / `CROSSREF_MAILTO` in the env or `mailto` in `config.toml`; `verify`
  reads the one for whichever `--source` it runs against.
- `--api-key KEY` *(OpenAlex only)* — OpenAlex API key for higher
  rate limits and tier-specific endpoints. Also read from `OPENALEX_API_KEY`
  in the env or a `.env` file (loaded from cwd or any parent). Sent as
  `Authorization: Bearer <key>` so it never lands in cache keys, URL logs,
  or referer headers.
- `--recent N` *(`person`)* — Recent works to list per candidate.
- `--client-id ID` *(`ror`)* — ROR client id, which raises the rate limit.
  Also `ROR_CLIENT_ID` in the env or `client_id` under `[ror]` in the user
  config.
- `--max-retries N` — Retries after a `429`/`502`/`503`/`504` response;
  `0` disables. Default `3`. Also `OPENALEX_MAX_RETRIES` /
  `CROSSREF_MAX_RETRIES` in the env or `max_retries` in `config.toml`.
- `--min-interval SECONDS` — Minimum gap between consecutive requests.
  Default `0.1` for OpenAlex and the PMC Cloud Service; for Crossref `1.0`, or `0.34` with a `mailto`
  set; `1.0` for Open Library and the Library of Congress; `0.25` for ORCID;
  `6.0` for ROR, or `0.2` with a client id; `0.5` for Wikidata; `1.0` for the
  World Bank catalog. Also
  `OPENALEX_MIN_INTERVAL` / `CROSSREF_MIN_INTERVAL` in the env or
  `min_interval` in `config.toml`.
  `verify` reads the variables for whichever `--source` it runs against.
- `--books` *(verify only)* — Check book entries with an `isbn` against
  Open Library and the Library of Congress; see above. The two clients read
  `OPENLIBRARY_*` / `LOC_*` from the env or `[openlibrary]` / `[loc]` in
  `config.toml`; `isbn` takes them as `--mailto` (the contact Open Library
  asks for, sent in the User-Agent), `--max-retries`, and `--min-interval`,
  applied to both, plus `--no-loc` to stop at Open Library.

## Claude Code skill

The `use-citefinder` [Claude Code](https://claude.ai/code) skill lives **inside
the package**, under `citefinder/prompts/skills/use-citefinder/`, laid out per
the [Agent Skills specification](https://agentskills.io/specification): a
`SKILL.md` and a `references/` directory. It is never copied out. The
instructions are printed on demand:

```bash
uv run citefinder skill                              # the full skill body, from the installed package
uv run citefinder skill use-citefinder               # ...the same, by name
uv run citefinder skill --list                       # the skill bodies this package ships
uv run citefinder doc --list                         # reference docs the body loads mid-step
uv run citefinder doc use-citefinder/given-names     # ...printed the same way
```

The packaging, stub rendering, and drift check come from
[pkgskills](https://pypi.org/project/pkgskills/); `citefinder/host.py` declares
what citefinder ships.

`uv run citefinder install --local` materializes only a ~1.7 KB **stub** into a `.claude/`
tree — the skill's frontmatter (the `description` triggers Claude Code matches
on, which have to be readable off disk) plus a pointer to `uv run citefinder skill use-citefinder`:

```bash
uv run citefinder install --local          # <repo>/.claude/ — vendored per repo
uv run citefinder install --check --local  # one status row per stub (exits 1 unless ok)
uv run citefinder install --force --local  # overwrite a file citefinder didn't generate
uv run citefinder uninstall --local        # list the generated files it would remove (exits 1)
uv run citefinder uninstall --local --yes  # ...and remove them
```

The stub runs `uv run citefinder ...`, so the repo carrying it must depend on
citefinder (`uv add citefinder`), or the command fails in a fresh clone.
`install --local` warns when the repo does not require it, and `--check` notes
it without failing.

`uninstall` deletes only files citefinder generated, and names anything else it
finds at a path without touching it.

To serve every repo from one install instead, run `uv tool install citefinder`
and then `citefinder install`, which writes the stub into `~/.claude/`; `--check`,
`--force`, and `uninstall` work the same there, without `--local`.

Because the body is fetched rather than copied, the instructions an agent reads
always come from the version of citefinder that is actually installed: with no
copy, there is nothing to fall out of date.

The stub carries a stamp in its frontmatter, naming the versions and mode it was
rendered for:

```yaml
metadata:
  version: "1.7.0"
  pkgskills-host: "citefinder"
  pkgskills-host-version: "0.17.0"
  pkgskills-version: "0.8.0"
  pkgskills-mode: "local"
  pkgskills-note: "generated; install overwrites edits"
```

The stub changes rarely, but it is still checkable — `--check` compares it
against what the *currently installed* citefinder would render (ignoring both
stamped versions, so a routine upgrade of citefinder or pkgskills alone never
reads as drift), prints one row per stub with a reason on anything not `ok`,
and exits non-zero unless every row is `ok`:

```bash
uv add -U citefinder          # or: uv tool upgrade citefinder
uv run citefinder install --check --local
uv run citefinder install --local    # re-materialize if it reports drift
```

A file at the target path that citefinder did not generate (no stamp) is never
overwritten without `--force`, so a hand-authored skill of the same name is
safe. For a stub an older release wrote, `install --force` replaces one
reported as `foreign` and a plain `install` refreshes one reported as
`drifted`. To change the skill's content, edit
`citefinder/prompts/skills/use-citefinder/` and release — there is no
`.claude/` copy to re-sync.

## Cache maintenance

Two layouts write under `cache_dir`: the shared per-source cache
(`<cache-dir>/<source>.jsonl`, used by `doi`, `search`, and the `crossref`
subcommands) and one cache per `verify` run
(`<cache-dir>/<bib-dir>[-<bib-stem>]/<source>/<source>.jsonl`, so each run's
evidence sits beside its own `results.json`). Each `verify` run reads the
shared cache as a read-only fallback: a miss in its own cache that the shared
file can answer — a record or a cached 404 — is a hit, not a request. The run's
header says which files it read:

```
Cache: data/citefinder/paper/openalex/openalex.jsonl (12 entries pre-loaded)
Fallback: data/citefinder/openalex.jsonl (1268 entries)
```

The pre-load count spans both files. A `Fallback` line showing `0 entries`
against a populated cache directory means the merge below has not run yet, or
that a different `cache_dir` resolved. `--no-fallback` pins a run to its own
file.

A run never writes to the shared cache, so what a fresh run fetches reaches
later runs only after a merge, and a 404 cached before a deposit landed lives on
next to the record that resolved it months later. The `cache` commands
consolidate and inspect them. Nothing else in the package merges anything — no
lookup and no `verify` run consolidates as a side effect — so a misdirected row
is never laundered into the shared cache by routine use.

```bash
uv run citefinder cache stats                                   # inventory every cache under cache_dir
uv run citefinder cache merge                                   # dry run
uv run citefinder cache merge --write                           # rewrite <cache-dir>/<source>.jsonl
uv run citefinder cache merge --write --keep-records            # ...never letting a 404 replace a record
uv run citefinder cache merge --extra ~/backup/openalex.jsonl   # fold in a file from elsewhere
uv run citefinder cache compact data/citefinder/openalex.jsonl  # dedupe one file, in place
```

How a merge decides:

- **Newest `ts` wins across files.** Two caches are independent logs, so the
  order they are read in says nothing; within one file the later line wins, as
  the cache itself replays it. The winner keeps its own `ts` — the fetch time
  is the only freshness signal a row carries — and a row with no `ts` at all
  loses every contest rather than being dropped.
- **Rows are routed by the host in their key**, never by the file name, so a
  record that landed in the wrong file is filed under the source that actually
  answered it (reported as `misrouted rows`).
- **A newer 404 replaces a record**, and the count is reported every run.
  `--keep-records` makes that never happen, for when a transient upstream
  failure is the likelier explanation than a real retraction.
- **Per-run caches are never modified.** `merge` only rewrites the shared
  `<cache-dir>/<source>.jsonl` files, which are inputs too, so every per-run
  cache stays intact and the merge is repeatable. A shared file that holds
  only another source's rows is rewritten without them once they are filed
  where they belong. `compact` rewrites the one file it is given, and keeps
  rows from neither API rather than dropping them.
- **Writes are atomic**: a temporary file moved over the target, never an
  in-place rewrite that could race an appender. Both commands are a dry run
  until `--write`.

Do not merge while a lookup or `verify` run is writing into the same
directory: the merge reads a moving target, and rows appended after it started
are not in the output. A row appended to a per-run cache is still in that
file, and the next merge picks it up. A row appended to a shared file between
the read and the replacement is lost with the file the merge replaced.

## Why JSONL?

The cache is an append-only log: every lookup is one JSON object per line.
Benefits:

- **Auditable**: `cat`/`grep` to see every query that ever ran.
- **Diffable**: plays nicely with git if you want to commit a project's cache.
- **Crash-safe**: an interrupted write loses at most the last line.
- **Recoverable**: rebuild the in-memory dict by replaying the log.

Latest value wins on replay, so over-writes are a no-op semantic.

**SQLite alternative.** A SQLite-backed cache is another reasonable
implementation — it would trade the audit log and `grep`-ability for faster
random access on very large caches (millions of entries) and concurrent
writers. The current scale of citefinder use (per-project bibs, tens of
thousands of entries at most) doesn't need it, and replaying a JSONL on
startup is fast enough that the simplicity wins. If a future workload pushes
past those limits, swapping the storage layer is a single class — `JsonlCache`
in `citefinder/cache.py` — behind the same `get` / `put` / `__contains__`
interface.

## Tests

```bash
uv run pytest
```

## Changelog

See [`CHANGELOG.md`](CHANGELOG.md) for the release history.
