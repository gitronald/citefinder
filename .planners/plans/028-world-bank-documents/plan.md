---
id: 28
slug: world-bank-documents
status: done
branch: feature/028-world-bank-documents
created: 2026-12-15T09:06:58-08:00
concluded: 2026-12-15T16:07:59-08:00
pr: https://github.com/gitronald/citefinder/pull/110
---

# World Bank documents catalog client

## Plan

### Problem

Reports, working papers, and policy notes from the World Bank are cited
often and are poorly served by the sources the package already queries. Many
carry no DOI, Crossref and OpenAlex hold only some of them, and the ones they
hold often lack the report number, the series, or the document type. The
World Bank publishes its own catalog for these, the Documents & Reports
search API, and no Python package wraps it: `wbgapi` and `world-bank-data`
cover the Indicators API only. A caller checking a report reference today
writes its own requests, its own parsing of the API's unusual answer shape,
and its own cache.

This plan adds a client for that catalog here, on the client base and cache
the package already has (`CachedJsonClient`, `JsonlCache`), with a command
that searches it by title words or report number.

### The API

Checked by hand on 2026-12-15:

- Endpoint `https://search.worldbank.org/api/v3/wds?format=json`. Anonymous,
  no key. Parameters used here: `qterm` (free text), `repnb` (report number
  filter), `rows` (default 10), `os` (offset), and `docty_exact`,
  `strdate`/`enddate`, `sort`/`order` where a filter is wanted.
- Answer: `{"rows", "os", "page", "total", "documents": {"D<id>": {...},
  "facets": {}}}`. The documents are keyed by id inside an object, beside a
  non-document `facets` key, not given as a list.
- Fields read: `id`, `guid`, `display_title`, `docna`, `repnb`, `docdt`
  (`2019-06-01T04:00:00Z`), `docty`, `majdocty`, `colti`
  (`Policy Research working paper|no. WPS 9852`), `authors`, `dois`, `owner`,
  `url`, `pdfurl`, `txturl`, `volnb`, `totvolnb`, `lang`, `abstracts`
  (`{"cdata!": ...}`), `keywd`, `disclosure_date`.
- Lists come as numbered objects: `authors` is `{"0": {"author": "Family,
  Given"}, ...}`, `docna` is `{"0": {"docna": ...}}`.
- **With an `fl` field list, `authors` is left out even for a document that
  has authors.** Seen on a Policy Research working paper with one author.
  The client sends no `fl` and trims the record itself before caching.

### Scope

1. **`citefinder/worldbank.py`**: a `WorldBankClient(CachedJsonClient)` and
   a `WbDocument` dataclass.
   - `search(terms, report=None, rows=10)` returns the matching documents.
     `report` filters on `repnb`; `terms` goes to `qterm`. At least one of
     the two is required.
   - `by_guid(guid)` and `by_url(url)` find the one document whose `guid`,
     `url`, or `pdfurl` matches. The guid is the number in a
     `documents.worldbank.org/curated/en/<guid>/...` link, which is the form a
     reference list usually carries.
   - Parsing as pure functions over the decoded answer (`parse_wds`), so it is
     tested without the network: the numbered-object lists flattened, `colti`
     split on `|` into series name and series number, `docdt` reduced to an
     ISO date, `authors` as a list of strings in the catalog's
     `Family, Given` form, `dois` as a list, the abstract unwrapped from
     `cdata!`.
2. **Command**: `citefinder worldbank [TERMS] [--report <number>] [--guid
   <guid-or-url>] [--rows <n>] [--json] [--offline] [--refresh]`. Text output
   lists each document with title, report number, type, date, series,
   authors, owning unit, and its links; `--json` prints the parsed records.
3. **Cache and pacing** as the other sources: request URLs as keys, the host
   `search.worldbank.org` added to `SOURCE_HOSTS` so `cache stats`, `merge`,
   and `compact` route the rows without further change, an empty result
   cached like a 404, and a `WORLDBANK_MIN_INTERVAL` default with the usual
   config and environment overrides.
4. **Skill, README, and changelog** for the new command, including how to
   read a match (below).

### Decisions

- **Match by link, never by title alone.** Report titles repeat across
  series, languages, and volumes, and a title search returns near neighbours
  ranked first. `by_guid` and `by_url` are the identity lookups; a title
  search returns candidates, never an answer, as the ROR and Wikidata
  commands do.
- **The catalog fills gaps; it does not overrule the document.** The record
  is the bank's metadata, not the title page. The skill says to take from it
  what the document is silent on (report number, series, owning unit, type)
  and to trust the document's own title page where the two disagree.
- **No author means none recorded.** Many institutional reports have no
  personal authors in the catalog. `authors` is then an empty list, and the
  owning unit (`owner`) is reported beside it so a caller can decide on a
  corporate author. The client does not invent one.
- **No `fl` parameter**, for the reason under The API. The cached record is
  cut to the fields above so a page of results stays small.
- **Plain `CachedJsonClient`, no contact field.** The API asks for none, and
  no personal address is sent.
- **No new dependencies.** `requests` is already one.
- **Nothing is merged or written** outside the cache. The command reports;
  choosing a candidate and changing a `.bib` is the caller's work.

### Order

1. Parsing functions and their tests over recorded answers (one with
   authors, one institutional report without, one empty result, one with
   `facets` populated).
2. Client: search, report filter, guid and URL lookups, cache, and pacing,
   with unit tests that make no request. Then one short live run over a
   handful of public report numbers, paced and cached in a scratch file
   outside the repo, to confirm the answer shape before the parser is fixed.
   Record the number of requests in the Log.
3. CLI command and its tests.
4. Skill, README, changelog, and the repo's Claude guide.

### Out of scope

- Downloading PDFs or text files. The links are reported, not fetched.
- The Indicators, Projects, and Microdata APIs.
- Using the catalog inside `verify` or `build-bib`. That can follow once the
  command has been used on real reference lists.
- Deciding a corporate author or rewriting a title from the catalog.

## Log

- **2026-12-15T14:52:33-08:00** — Activated.
  - Branch: `feature/028-world-bank-documents`
  - Base: `dev` at `0b43273`
  - Worktree: `.worktrees/028-world-bank-documents`
  - PR: pending
- **2026-12-15T14:58:42-08:00** — Live run, 10 requests in all, cached in a scratch file outside the repo: 8 by hand to fix the answer shape (a report number, a title search, the guid filter, an empty result, a populated facet, and a report number with a space and in lowercase) and 2 through the new command (--report and --guid with a PDF link). Found: dois comes as a plain string, not a list; a guid= filter returns the one document, so by_guid uses it; repnb=WPS 9852 finds nothing while WPS9852 and wps9852 find it, so the client drops whitespace from a report number. Recorded answers are in tests/wb_fixtures.py.
- **2026-12-15T14:58:54-08:00** — PR opened: https://github.com/gitronald/citefinder/pull/110
- **2026-12-15T14:59:25-08:00** — Checks at ed3df81 (dev unchanged since activation, so no merge): ruff check, ruff format --check, pyrefly, and pytest all pass; 1168 tests, coverage 98.76%, worldbank.py 100%.
- **2026-12-15T14:59:28-08:00** — Implemented: 5 commits ahead of `dev`.
- **2026-12-15T16:08:13-08:00** — Review gate run (medium) on PR #110; one fix commit, cdc38a5.
  - Review follow-up: raised 6. Actioned: document links of the documentdetail landing-page form were refused by guid_from, by_url, and --guid; the link pattern now takes both forms, with test_guid_from and the by_url test covering it and the help, README, skill, and changelog updated. Also simplified WorldBankClient's min_interval to a plain default, as WikidataClient has. Conscious no-ops: the offline branch repeating _get's cache-hit logic (one client has an offline mode), the CLI's early guid check (exits 2 before a cache file is made), _dois splitting on semicolons and commas (the catalog's DOIs are 10.1596), and --offline winning over --refresh. Checks after the fix: ruff check, ruff format --check, pyrefly, and pytest pass; 1169 tests, coverage 98.76%.

## Retrospective

- The hand-run of the API before fixing the parser paid off: it caught three shapes the spec had wrong or missed (`dois` as a plain string, the `guid=` filter returning one document, `repnb` failing on a space), all now pinned by recorded fixtures.
- Shipped as specified: search, report filter, guid and link lookups, the command, cache routing, and docs. The one addition was `--offline`, which needed a small cache-only path in the client.
- The review found a gap in link parsing: only the `curated/` form was read, while the site's `documentdetail/` landing pages carry the same guid. A test listing every link shape a reference list carries would have caught it sooner.
- Using the catalog inside `verify` and `build-bib` stays out of scope until the command has been run on real reference lists.
