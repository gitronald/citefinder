---
name: use-citefinder
description: Look up DOIs, search Crossref or OpenAlex, resolve book chapters, look up books by ISBN, verify whole `.bib` files, build a `.bib` from DOIs, check ORCID iDs, find author profiles by name, match organizations to ROR or Wikidata, look up World Bank reports, and find PubMed Central full-text files with `citefinder` — a small client with a JSONL cache that remembers 404s. Use it whenever the user wants to verify a DOI, find a paper by author + title, check whether a citation is real, look up an arXiv DOI Crossref doesn't index, find a book's publisher or place from its ISBN, audit a `.bib` end-to-end, check that an ORCID iD is a person's, tell namesakes apart, tidy profile links, find an organization's ROR id, check a World Bank report, or get the PDF or XML for a PMCID — even without the words "Crossref" or "DOI". Phrases like "is this paper real?", "verify these papers", "what's the DOI for X?", "where was this book published?", "is this ORCID hers?", or "what's the ROR id for X?" should trigger it.
metadata:
  version: "1.8.0"
---

# Use citefinder

`citefinder` (https://github.com/gitronald/citefinder) is a small Python library + CLI for Crossref **and OpenAlex** lookups, with a JSONL-backed cache. Use it instead of raw `curl https://api.crossref.org/...` because:

- The cache survives sessions, so re-running verification is cheap.
- 404s are cached, so known-missing DOIs don't get re-queried.
- The cache is JSONL (one record per line) — `grep`-able, diffable, and crash-safe.
- It exposes both a Python API (for batch work, scripts, notebooks) and a CLI (for ad-hoc lookups).

## When to use this skill

- Verifying that a DOI resolves to the paper the user expects (the most common need).
- Finding the canonical / published DOI from an arxiv ID, SSRN URL, preprint title, or an `(Author Year)` inline citation.
- Resolving a book chapter DOI when you only have the book's DOI and a chapter number.
- Auditing a whole `.bib` file: which entries match, which have wrong DOIs, which can't be found.
- Sanity-checking a list of references produced by a research subagent or extracted from a PDF.
- Building or enriching a bibliography (`.bib`, CSV) from an outline.
- Building a `.bib` from a list of DOIs, with a record of which fields were copied from a source and which were guessed.
- Settling an author-name question a work record cannot: the spelling an author's OpenAlex profile prefers today, whether two differently spelled bylines are one person, or whether one author's works are split across two OpenAlex profiles.
- Checking a person record: whether an ORCID iD is well formed and belongs to the person named, which OpenAlex profile under a name is the one meant, and the canonical form of each profile link.
- Resolving an organization name or an affiliation string to a ROR record or a Wikidata item, with its website and country.
- Checking a World Bank report, working paper, or policy note against the bank's own catalog: its report number, series, type, date, authors, owning unit, and links, for documents Crossref and OpenAlex hold poorly or not at all.
- Finding a copy of a biomedical paper a program may download: the XML, PDF, and plain text NCBI, which runs PubMed Central, offers for a PMCID (the `PMC` number that names a paper there).

## Install / availability check

If citefinder isn't already a dependency:

```bash
uv add citefinder  # or: uv add git+https://github.com/gitronald/citefinder
```

Confirm it's wired:

```bash
uv run citefinder --help
```

## Where these instructions come from

You are reading the output of `{cli} skill use-citefinder`, printed from inside the
installed package — so it always matches the CLI you are about to run, and
there is no copy of it anywhere to go stale. The file in
`.claude/skills/use-citefinder/` is only a stub carrying the trigger metadata
and pointing here. The reference material below is printed the same way, by
`doc` commands, so it has no copy on disk either.

To change this content, edit `citefinder/prompts/skills/use-citefinder/` in
the citefinder repo and release; there is nothing to re-copy. `{cli} install --check`
verifies the *stub*, which changes rarely.

## Nine core operations

### 1. Verify a single DOI

```python
from citefinder import CrossrefClient

client = CrossrefClient(cache_path="~/.cache/citefinder/crossref.jsonl")
work = client.lookup_doi("10.1126/science.aap9559")
if work is None:
    # 404 — the DOI doesn't resolve. May be fabricated, mistyped, or too new for Crossref's index.
    ...
else:
    print(work["title"][0])
```

CLI (top-level commands default to OpenAlex; use the `crossref` subcommand for Crossref-specific shapes):

```bash
{cli} doi 10.1126/science.aap9559                  # OpenAlex
{cli} crossref doi 10.1126/science.aap9559         # Crossref
```

**Always compare the returned title to the title you expected.** This is the single most important habit. Subagents and PDF extractors regularly produce DOIs that are *off by a few characters* in the suffix (e.g., `psrm.2025.14` vs `psrm.2025.10063`) — those wrong suffixes often resolve to a real-but-different paper in the same journal. The DOI lookup itself returns 200; only a title comparison catches it.

### 2. Search bibliographically

When you don't have a DOI (or the DOI you have is suspect), search by free-form text:

```python
hits = client.search_bibliographic(
    f"{first_author_last_name} {distinctive_title_words}",
    rows=3,
)
for hit in hits:
    print(hit["DOI"], "-", hit["title"][0])
```

CLI:

```bash
{cli} search "Backstabber's Knife Collection"               # OpenAlex (title-only filter)
{cli} crossref search "Wolfowicz hate speech meta-analysis" # Crossref (author + title + year)
```

Note: `{cli} search` (OpenAlex) runs a title-only filter — pass just title words. `{cli} crossref search` accepts free-form bibliographic queries (author + title + year) and is closer in behavior to a generic "find this paper" query.

Tips for good queries:

- First author's last name plus 2–4 distinctive title words is usually enough.
- Avoid generic words ("study", "analysis", "the") — they dilute the relevance score.
- For preprints, both an SSRN/arxiv DOI and a published DOI may come back. Prefer the published one unless the user wants the preprint.

### 3. Look up a book chapter

Many edited volumes follow the convention `{book_doi}.{NNN}` for chapter DOIs (e.g., `10.1017/9781108890960.005` for chapter 5).

```python
chapter = client.lookup_book_chapter("10.1017/9781108890960", 5)
```

CLI:

```bash
{cli} crossref chapter 10.1017/9781108890960 5
```

`lookup_book_chapter` zero-pads numeric chapters to 3 digits. Pass a string instead (`client.lookup_book_chapter(book_doi, "ch1a")`) for publishers using a different format.

### 4. Verify a whole .bib file

When the user has a `.bib` and asks "audit these references" / "check what's wrong" / "which entries don't resolve" — use the bib-verification pipeline rather than calling `lookup_doi` per entry by hand. It parses, resolves DOIs, falls back to bibliographic search, checks four signals (title, year, first-author surname, container), and buckets each entry by status. Given names are never compared — load `{cli} doc use-citefinder/given-names` for the offline check, and for the author-profile lookups (`{cli} author`, `{cli} authors-from-cache`) that follow it when a name question is still open.

CLI:

```bash
{cli} verify refs.bib                       # OpenAlex (default)
{cli} verify refs.bib --source crossref     # ...or Crossref
{cli} verify refs.bib --out path/to/dir/    # custom output directory
{cli} verify refs.bib --min-interval 0.5 --max-retries 5   # slow down for a strict rate limit
```

Output lands in `<cache_dir>/<bib-dir>[-<bib-stem>]/<source>/`. `verify` and `build-bib` have no default cache directory: with none set they exit 2 and name the ways to set one (`--cache-dir`, `CITEFINDER_CACHE_DIR`, or `cache_dir` under `[tool.citefinder]` in `pyproject.toml`, or in a `citefinder.toml` where the repo has no `pyproject.toml`). `{cli} config` shows the root on its `bib files:` line. Use the project's configured root; when there is none, ask the user where the caches should go before choosing a folder in their repo. `<bib-dir>` is the directory holding the `.bib`; the `-<bib-stem>` suffix is added for a file not named `refs.bib` (`paper/refs.bib` → `paper/`, `paper/extra.bib` → `paper-extra/`). Two bibs in same-named directories (`a/paper/refs.bib` and `b/paper/refs.bib`) resolve to one folder under one root and nothing detects it: give each its own `--cache-dir`.

The output directory holds:

- `<source>.jsonl` — append-only response cache; re-running is cheap.
- `results.json` — structured per-entry result (status, matched DOI, signals).

Per-entry statuses: `matched` (signals confirm the work; for a DOI hit, `note` may record one disagreeing field), `probable` (one signal disagreed, or too few could be checked — review), `mismatch` (≥2 signals disagreed — DOI to wrong work), `doi-not-found` (404 — the source has no record of the DOI), `not-indexed` (Crossref run only: a DataCite DOI such as arXiv `10.48550` or Zenodo `10.5281`, which Crossref never indexes; skipped without a request — verify with `--source openalex`), `unmatched` (no plausible hit), `skip-source` (`@online`/`@misc` — verify via URL), `error`.

**Reading the report.** Read `results.json` by `method` × `status`:

- `method=doi` with `mismatch` — a real defect: the bib's own DOI resolves to a different work. Fix the entry.
- `method=doi` with `probable` — the DOI resolved but the title disagrees, or too few fields could be checked. A title-only disagreement is usually a deficient bib title (one or two words, or copied from the wrong paper), but can be a typoed DOI that lands on a related paper by the same author — compare the two titles in `signals`. When the note says too few signals confirm, fill in the missing author, year, or journal/booktitle and re-run.
- `method=doi` with `matched` and a non-empty `note` — the DOI resolved and the other signals confirm the work, but one field disagrees. With OpenAlex this is usually the source's metadata, not the bib's: it truncates titles at the colon, stores the series name ("Lecture notes in computer science") instead of the booktitle, and reports the online-first or preprint year. Do not rewrite the entry to match the source; for a year disagreement follow `{cli} doc use-citefinder/year-mismatches`.
- `method=search` with `matched` and a non-empty `matched_doi` — a DOI candidate for an entry that lacked one. Confirm the title, then add it.
- `method=search` with `mismatch` / `probable` — usually a wrong-work false positive: books, reports, and other sources the index carries poorly get matched to a similarly titled record. Not a reason to rewrite the entry.
- `unmatched` (or `skip-source` for `@online`/`@misc`) with a "title too short" note — the bib title has fewer than three words, so search cannot tell hits apart. Pick from `candidates` by hand, or complete the title and re-run.
- `not-indexed` — expected in a Crossref run, not a defect; re-run those entries with `--source openalex`.
- `unmatched`, `skip-source`, and `doi-not-found` — noise unless they cluster around one publisher or entry type; then look for a systematic cause (a preprint server the source doesn't index, a publisher whose DOI convention the search misses).

Crossref and OpenAlex are complementary — Crossref has richer metadata for indexed records (full title + subtitle, multiple container aliases) but doesn't index arXiv/preprints; OpenAlex covers preprints but sometimes truncates titles or returns preprint years instead of publication years. For a thorough audit, run both and compare.

For programmatic use:

```python
from citefinder import OpenAlexClient, Source, parse_entries, verify_entry

source = Source(name="openalex", client=OpenAlexClient(cache_path="cache.jsonl"))
for entry in parse_entries(open("refs.bib").read()):
    r = verify_entry(entry, source)
    print(r.key, r.status, r.matched_doi)
```

For a quick non-network preview of what's in a `.bib` (useful for sanity-checking parsing or dumping to CSV):

```bash
{cli} bib-to-table refs.bib                          # wide polars table to terminal
{cli} bib-to-table refs.bib --csv > refs.csv         # ...or CSV to stdout
{cli} bib-to-table refs.bib --fields title,year,doi  # subset of columns
```

`bib-to-table` ↔ `table-to-bib` round-trips, so the CSV is also an editing surface — fix entries in a spreadsheet, then regenerate the `.bib`:

```bash
{cli} bib-to-table refs.bib --csv > refs.csv         # edit refs.csv in a spreadsheet
{cli} table-to-bib refs.csv --out refs.bib           # regenerate
```

Field order within each entry is not preserved (it follows the CSV's column order), but keys, entry types, and field values round-trip verbatim. To eyeball two or three columns side by side without mid-token wrapping, load `{cli} doc use-citefinder/inspect-table`.

### 5. Look up a book by ISBN

Most trade books have no DOI: `verify` returns `unmatched` (or a same-word article) and the fields a book citation needs — full title with subtitle, publisher or imprint, place of publication, year — go unchecked. Given an ISBN, run the chain a librarian would instead of hand-fetching a publisher page:

```bash
{cli} isbn 978-0-374-61932-9            # Open Library, then the Library of Congress
{cli} verify refs.bib --books           # the same check for each @book/@inbook/@incollection with an `isbn` and no `doi`
```

`isbn` prints one merged record; every field carries its `source`:

- `loc` — the Library of Congress catalog record (the Cataloging in Publication data printed on the copyright page). Trust it for the place of publication, the imprint and its parent (`MCD, Farrar, Straus and Giroux` — a bib naming only `MCD` is right), the edition statement, and the subtitle. Titles come back in the catalog's sentence case; title-casing is your job.
- `openlibrary` — an Open Library edition a library catalog or scan fed.
- `openlibrary:retailer` — an edition fed only by retailer feeds (`amazon:`, `bwb:`). Usually right, never confirmed: report it as a lead to check, not a value to apply.

Rules: a source that lacks a field leaves it `null` — never read silence as agreement. With `verify --books`, each ISBN-checked result (`method=isbn`) carries `suggestions`: fields to add or change (`location`, a dropped subtitle, a wrong year), each with its `source` and `confirmed: yes|no`. Apply the `confirmed: yes` ones; show the user the rest with the record's `loc_url` / `openlibrary_url`. Entries without an `isbn` keep their source verdict and get Open Library search hits under `candidates`, each with an `isbn` — confirm one with `{cli} isbn` before adding it to the bib.

### 6. Build a .bib from cached records

When the user has DOIs and wants the `.bib` (the reverse of `verify`), build it from the cache instead of assembling entries by hand from lookup JSON:

```bash
{cli} build-bib paper/refs.bib            # DOIs from <cache_dir>/paper/dois.txt
{cli} build-bib paper/refs.bib --strict   # fail, writing nothing, if any field is a guess
```

The build makes no network request. Each DOI in `dois.txt` needs its lookup cached first, under the build's root. The Crossref lookup is required (`{cli} crossref doi <doi> --cache-dir <root>`), whether it found a record or a 404, except for a DataCite DOI (arXiv, Zenodo), which Crossref never indexes. The OpenAlex lookup (`{cli} doi <doi> --cache-dir <root>`) is required only where Crossref has no record; elsewhere it is optional and fills what Crossref lacks. A DOI short of a required lookup is an error that prints the command to run.

Every field is labeled `copied`, `normalized`, `inferred`, or `override` in `provenance.jsonl`, written under the cache root beside the DOI list, and the command ends by listing each inferred field with its reason. **An inferred field is a guess to check, not a finding**: a family name split from an OpenAlex name string, a print year chosen over an online one, a title whose capitals or markup were changed. Check it against the article, and record the fix in `overrides.toml`; never hand-edit the generated `.bib`, which the next build overwrites. Load `{cli} doc use-citefinder/build-bib` before writing an override or reading a provenance line.

### 7. Look up people and organizations

Four commands, each a report of candidates with evidence, never an answer. Nothing is merged or written back; choosing a candidate is your call, and a name match alone is never identity.

```bash
{cli} orcid 0000-0002-1825-0097 --name "Josiah Carberry"     # iD, record, and name check
{cli} orcid 0000-0002-1825-0097 --offline                    # check digit only, no request
{cli} person "Jane Doe" --institution "Example University" --since 2022 --coauthor-of "John Roe"
{cli} ror "Department of Physics, Stanford University"       # ROR affiliation matcher
{cli} wikidata "Stanford University"                         # label and alias search
```

- **`orcid`** prints a `verdict` with the record's public names. `bad-checksum` (a typo, found offline), `not-found`, and `name-mismatch` (the family name differs) mean the iD is wrong for the person, and exit 1, as does `error` (re-run it). `name-partial` (the family name matches and the rest differs, or an other name on the record matches while the family name does not) and `name-absent` (the record hides its names) are unconfirmed, not wrong: show the user the `detail` rather than drop the iD. The check judges the family name because records split names unpredictably (a whole name under given names, a middle name under family name).
- **`person`** lists the OpenAlex profiles a name search returns (`--rows`, default 10, at most 200; the summary says when more matched) with its ORCID, last known institutions, and works count; the leading ones (`--max-candidates`, default 5) also get topics, recent works, and the works shared with each `--coauthor-of` name. Tell namesakes apart by institution, topics, and co-authors. A profile whose `name_match` is set but whose `display_name_match` is null prefers another person's name and has usually absorbed other people's works; a dozen or more institutions is the same sign. Works come from the first page of 200; `works_cut_short` marks a profile with more, where a recent or shared work may be missed. A shared work's `match` is `strong` or `weak`; `weak` is an initial or a partial name (`J. Roe` for `John Roe`), which any namesake satisfies, so do not count it as evidence alone. `--institution` is a hint that reads matching profiles first, not proof; it matches whole words in order, so give the institution's name as OpenAlex writes it, not an acronym.
- **`ror`** prints the `chosen` ROR id when ROR's matcher picked one, and the ranked `candidates` with score, website, country, and the Wikidata QID ROR records. Without a `chosen`, read the candidates: a high score on a similar name is not the organization. It also parses whole affiliation strings, so pass the department line as written. Anonymous requests are paced at one per six seconds; a ROR client id (`ROR_CLIENT_ID`, or `client_id` under `[ror]` in the user config) lifts that.
- **`wikidata`** finds organizations ROR lacks (companies, nonprofits). Each hit carries `match_type`: an `alias` hit can be an unrelated item, so read the `description` and `countries`. A `ror_id` that equals ROR's chosen id cross-checks the two.

To normalize the links on a person record in Python, use `citefinder.identifiers`: `normalize("linkedin", value)` and its siblings return the canonical URL, or the value unchanged when it does not parse (never `None` unless it is `n/a`); `valid_orcid` checks a check digit; `misplaced("website", url)` names the kind a URL belongs to when it sits in the wrong field.

### 8. Look up a World Bank document

The World Bank's Documents & Reports catalog holds its reports, working papers, and policy notes, many with no DOI. `worldbank` searches it and prints each document's title, report number, type, date, series, authors, owning unit, DOIs, and links (`--json` for the parsed records).

```bash
{cli} worldbank --guid "https://documents.worldbank.org/curated/en/589171637156811373"   # the document behind a link
{cli} worldbank --report WPS9852                     # by report number
{cli} worldbank "Lesotho poverty assessment" --rows 5   # title words: candidates only
```

- **Match by link, never by title alone.** `--guid` takes the number in a `documents.worldbank.org/curated/en/<guid>/...` link, or the whole link (landing page, PDF, or text file, or a `.../documentdetail/<guid>/...` landing page), and finds the one document behind it. A title search returns candidates: titles repeat across series, languages, and volumes, and near neighbours rank first. Confirm a candidate by its report number, date, and authors before taking it.
- **`--report`** filters on the report number. Spaces are dropped before sending, since the catalog writes `WPS9852` where a reference writes `WPS 9852`. It combines with title words.
- **The catalog fills gaps; it does not overrule the document.** The record is the bank's metadata, not the title page. Take from it what the document is silent on (report number, series and number, owning unit, type) and trust the document's own title page where the two disagree.
- **No author means none recorded.** `authors` is empty for many institutional reports; the owning unit (`owner`) is printed beside it. Deciding on a corporate author is your call, not the catalog's.
- Exits 1 when nothing matches, and with `--offline` when the request is not cached. Requests are anonymous, paced at one a second, and cached under `<cache_dir>/worldbank.jsonl`, an empty result included.

### 9. Find a PubMed Central article's full-text files

PubMed Central's web pages are for a person in a browser, and NCBI forbids systematic download from them: **never fetch a `pmc.ncbi.nlm.nih.gov` or `europepmc.org` page or PDF link from a program.** NCBI offers programs a separate public store, the PMC Cloud Service. `pmc` asks it which versions of an article it holds and prints the addresses of each one's PDF, XML, and plain text, which a program may fetch. citefinder itself fetches no full text.

```bash
{cli} pmc PMC12710897                                                  # by PMCID
{cli} pmc "https://pmc.ncbi.nlm.nih.gov/articles/PMC12710897/" --json   # by link, as JSON
```

- **Most articles whose only open copy is a PubMed Central page are not in the store** (21 of 30 in a sample). Exit 1 with `not in the PMC Cloud Service` is a final answer for a program: give the user the article's page to open in a browser.
- **Read the version.** `publishedVersion` is the article, `acceptedVersion` an author manuscript, and `submittedVersion` a preprint. The number after the dot (`PMC12710897.2`) does not mean better or newer. `RETRACTED` marks a version NCBI records as retracted; no mark does not prove that it stands.
- **Read the license.** `tdm` marks a manuscript that may be mined and used within fair use, not redistributed freely. `none recorded` means that the store gives no license.
- Exits 2 for a value with no PMCID in it; a bare number could be a PubMed id. To get from a DOI to its PMCID, see the recipe in `{cli} doc use-citefinder/openalex`. Answers are cached under `<cache_dir>/pmc.jsonl`, an absent article included; `--refresh` asks again.
- NLM, the library NCBI belongs to, asks to be acknowledged as the source of the files.

## Key behaviors to know

- **Cache path:** check for a project config before passing `--cache`. A repo that sets `cache_dir` under `[tool.citefinder]` in `pyproject.toml` (or in a `citefinder.toml`, for a repo with no `pyproject.toml`) already routes every command's cache there — lookups to `<cache_dir>/<source>.jsonl`, `verify` to `<cache_dir>/<bib-dir>[-<bib-stem>]/<source>/` — from any working directory inside it. `{cli} config` prints where a lookup will write and why (`flag`, `env`, `project`, `user`, or `default`). Without a config a lookup defaults to `~/.cache/citefinder/<source>.jsonl`, and `verify` and `build-bib` have no default; pass `--cache-dir` (or `--cache` for one file) only when there is no project config and you want results committed alongside an outline so collaborators don't re-query.
- **Latest value wins on replay.** A later row for a key replaces an earlier one, so nothing needs deleting after a refetch. A cached answer is returned as it is, though: `doi` and `search` never refetch a key they hold, so use `--refresh` where a command has it, or a fresh cache path.
- **`None` is a real cache value.** A cached `None` means "Crossref returned 404 for this DOI" — citefinder uses it to avoid re-hitting known-missing DOIs. If you suspect Crossref has now indexed a paper it didn't before, delete that line from the JSONL or use a fresh cache path. If another cache in the project already has the record, `{cli} cache merge` supersedes the 404 with it (see *Cache maintenance* below).
- **`lookup_doi` returns the `message` payload directly,** not the full Crossref envelope. So you access `work["title"][0]`, not `work["message"]["title"][0]`.
- **`title` is a list, not a string.** Crossref returns titles as arrays. Use `work["title"][0]`.
- **`search_bibliographic` returns the items list,** which may be empty. Always handle the empty case.
- **Rate limits retry themselves.** A `429` (and `502`/`503`/`504`) is retried up to 3 times, honoring `Retry-After` or backing off 1 s / 2 s / 4 s, and requests are paced by default to the rate each API advertises (OpenAlex 10/s; Crossref 1/s, or 3/s when a `mailto` puts you in its polite pool; a `mailto` changes nothing measurable on OpenAlex). Only the final failure surfaces — in `verify` as a per-entry `error` whose note names the status, plus the retry count in the summary line. An error response is **never cached**, so there is nothing to purge after a rate limit: wait for it to clear and re-run, or slow the run down with `--min-interval 0.5` / `--max-retries 5` (also `max_retries` / `min_interval` in `config.toml`).

## Cache maintenance: `{cli} cache`

A project accumulates caches in two shapes: the shared `<cache_dir>/<source>.jsonl` that `doi`/`search` write, and one cache per `verify` run under `<cache_dir>/<bib-dir>[-<bib-stem>]/<source>/`. A `verify` run reads the shared file as a read-only fallback (its header prints a `Fallback:` line with the entry count; `--no-fallback` turns it off), so anything already merged is a cache hit. What a run fetches stays in its own cache, though, so it reaches later runs only after a merge — and a 404 cached before a deposit landed sits next to the record that later resolved it. A `Fallback: ... (0 entries)` line in a project with earlier runs means nothing has been merged yet.

```bash
{cli} cache stats                                # what every cache under cache_dir holds
{cli} cache merge                                # dry run: what consolidating would do
{cli} cache merge --write                        # rewrite <cache_dir>/<source>.jsonl
{cli} cache merge --write --keep-records         # ...never letting a 404 replace a record
{cli} cache compact path/to/openalex.jsonl       # dedupe one file to a line per key
```

- **Merging is always explicit.** No lookup and no `verify` run consolidates as a side effect, and both commands are a dry run until `--write`, so read the report before applying it.
- **Newest `ts` wins across files** (later line within one file), and the winner keeps its own `ts`. Rows are routed by the host in their key, not by the file name, so a record that landed in the wrong file is refiled under the source that answered it.
- **A stale cached 404 is what merging fixes:** a run that got a record for a DOI another file 404'd supersedes it, reported as `404s superseded by a record`. The reverse also happens — check `records superseded by a 404` on every run, and re-run with `--keep-records` if a transient upstream failure is the likelier explanation than a real removal.
- **Per-run caches are never modified.** `merge` only rewrites the shared files, so each `verify` run's evidence stays beside its `results.json`. Do not merge while a lookup or `verify` run is writing into the same directory: a row appended to a per-run cache is picked up by the next merge, but one appended to a shared file while it is being replaced is lost.
- `merge_caches`, `summarize_caches`, `read_records`, and `write_records` are importable from `citefinder` if you need this in a script, as are the `MergeStats` and `SourceStats` dataclasses they report through.

## Reference material

Detail a step consults rather than something every lookup needs. Load each one
at the step that calls for it:

- `{cli} doc use-citefinder/openalex` — the OpenAlex fallback for arXiv /
  preprint / thin-metadata DOIs, the Crossref ↔ OpenAlex field map, which
  fields carry the family/given name split, abstracts, open copies of a work
  (from the record, and from the PMC Cloud Service), the OpenAlex API key and
  config files, and picking `mailto`.
- `{cli} doc use-citefinder/given-names` — the offline given-name and
  diacritics check over a `verify` run's cache, with a runnable recipe, and
  the OpenAlex author-profile lookups (`{cli} author`,
  `{cli} authors-from-cache`) for the name questions that check leaves open,
  and `{cli} author-fragments` for an author split across two profiles, with
  how to read each verdict.
- `{cli} doc use-citefinder/year-mismatches` — when Crossref and OpenAlex
  disagree on a work's year, and which year to cite.
- `{cli} doc use-citefinder/inspect-table` — a side-by-side plain-text view of
  `bib_to_table` columns for ad-hoc audits.
- `{cli} doc use-citefinder/build-bib` — for `{cli} build-bib`: where its
  files go, what each label means and which rules are guesses, how to write
  an override, and how to read a provenance line.

## When citefinder isn't enough

For a **quick paste-ready BibTeX string** from one DOI or a query, use [`fetchbib`](https://github.com/mr-devs/fetchbib) (`fbib`) instead — it handles doi.org content negotiation, arXiv routing, and BibTeX-flavored config (protect titles, exclude ISSN, etc.). `{cli} build-bib` is for a whole reference list that has to be rebuilt the same way each time, with a record of every guessed field.

Drop down to raw HTTP (`requests.get("https://api.crossref.org/...")`) only if you need:

- Crossref or OpenAlex endpoints citefinder doesn't wrap (Crossref `/funders`, `/journals`, `/types`; OpenAlex `/institutions`, `/sources`). `{cli} author` and `{cli} author-fragments` take an author ID or ORCID; `{cli} person` takes a name.
- A one-off query you specifically don't want cached.
- Streaming through large result sets via `cursor` pagination.

For everything else, prefer citefinder so the cache stays the single source of truth across sessions.
