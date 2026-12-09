---
id: 24
slug: person-and-organization-lookups
status: done
branch: feature/024-person-and-organization-lookups
created: 2026-12-08T10:47:26-08:00
concluded: 2026-12-09T09:27:11-08:00
pr: https://github.com/gitronald/citefinder/pull/103
---

# Add identifier, person, and organization lookups

## Plan

### Problem

The package looks up works and, since plans 013 and 022, author profiles. Two
neighboring kinds of lookup are still left to each caller: checking the
identifiers a person record carries, and resolving an organization name to a
registry record. A caller that needs them writes its own HTTP calls, its own
cache, and its own copy of the same string handling, and the copies drift.

This plan adds them here, on the client base and cache the package already
has (`CachedJsonClient`, `JsonlCache`): identifier normalizing and checking,
an ORCID record check, a person lookup by name, and ROR and Wikidata lookups
for organizations.

### Scope

1. **Identifier functions** in a new `citefinder/identifiers.py`. Pure string
   functions with no network and no imports from the rest of the package, so
   the module can be read and tested alone.
   - Canonical URL forms for an ORCID iD, a Google Scholar profile, a
     LinkedIn profile, a Bluesky handle, a Threads handle, a Twitter/X handle,
     and a plain website. Input may be a bare iD or handle, a URL with a
     tracking query, or a URL wrapped by a mail gateway's link rewriting.
   - `valid_orcid`: the ISO 7064 MOD 11-2 check digit, offline.
   - `misplaced(kind, value)`: the kind a value belongs to when it is not the
     one named (a LinkedIn URL given as a website).
   - `unwrap_defended`: the original URL from a mail gateway's rewritten one.
2. **ORCID record check.** A client for the public ORCID API's
   `/v3.0/{iD}/personal-details`, anonymous, cached, and paced like the other
   sources. `verify_orcid(orcid, name)` returns a verdict and the record's
   names: `bad-checksum`, `not-found`, `name-mismatch`, `name-partial`,
   `name-absent` (the record hides its names), `error`, or `ok`. Command:
   `citefinder orcid <iD> [--name <name>] [--offline]`.
3. **Person lookup by name.** `citefinder person <name> [--institution
   <hint>] [--since <year>]` returns the candidate author profiles for a
   name, each with its ORCID, last known institutions, works count, recent
   works, and topics, so a reader can tell namesakes apart. `--coauthor-of
   <name>` (repeatable) adds, per candidate, the works shared with each named
   person. It is built on `search_authors` and `author_works`, which exist.
4. **ROR lookup.** A client for the ROR API's affiliation matching.
   `citefinder ror <organization name>` returns the candidates with ROR id,
   name, website, country, score, and whether ROR marks one as chosen. An
   optional client id (environment variable or config) raises the rate limit.
5. **Wikidata lookup.** A client for entity search and entity fetch.
   `citefinder wikidata <organization name>` returns candidates with QID,
   label, description, website (P856), country (P17), and ROR id (P6782).
6. **Skill, README, and changelog** for the new commands.

### Decisions

- **A value that cannot be parsed is returned unchanged, never as None.** A
  caller that writes results back over its own data would otherwise blank a
  value a person typed. Only an explicit not-applicable token (`n/a`, `none`,
  `-`) becomes None.
- **The ORCID name check judges the family name.** ORCID records split names
  in ways the fields do not promise: a whole name under given names, a middle
  name under family name. A full-name comparison reports mismatches that are
  not. `name-partial` covers a family-name match where the rest differs.
- **The ORCID client stays in this package, in a module of its own**
  (`citefinder/orcid.py`). One endpoint does not carry a separate package.
  The rest of the package uses its public functions only, so it can move out
  later, if it grows to cover employments or works, as a file move and a
  dependency line.
- **Name comparison reuses `fragments.match_names`.** One implementation of
  folding and initials for the package, not a second one.
- **A label match is not identity.** A Wikidata or ROR candidate whose name
  equals the query can still be a different organization, so both commands
  return ranked candidates with the evidence and never a single answer,
  unless ROR itself marks one as chosen.
- **Nothing is merged or written.** Every command reports. Choosing between
  candidates and storing the choice is the caller's work.
- **No personal address as `mailto`.** The existing contact handling applies
  to the new clients unchanged, and the ORCID client sends none.
- **No new dependencies.** `requests` is already one; `identifiers.py` uses
  the standard library only.
- **Cache keys carry the source** (`orcid:`, `ror:`, `wikidata:`), as the
  existing sources do, so the cache maintenance commands cover them without
  change. Missing records are cached as the other sources cache a 404.

### Order

1. Identifier functions and their tests. Nothing else depends on the network.
2. ORCID client and command, with recorded responses as fixtures, then one
   live run over a handful of public iDs before the verdict rules are fixed:
   name heuristics need real records.
3. ROR client and command.
4. Wikidata client and command.
5. Person lookup command.
6. Skill, README, and changelog.

Steps 2 to 5 are independent of each other once step 1 is in.

### Out of scope

- Querying Google Scholar. Only the profile URL's form is handled.
- Scraping profile or staff pages, and fetching photos or biographies.
- A canonical table of organization names or aliases. That is the caller's
  data; this plan supplies the lookups that fill it.
- Deciding that two person records are one person.
- Works-level changes: `doi`, `search`, `verify`, and the bib commands are
  untouched.

## Log

- **2026-12-08T10:50:58-08:00** — Activated.
  - Branch: `feature/024-person-and-organization-lookups`
  - Base: `dev` at `a76df58`
  - Worktree: `.worktrees/024-person-and-organization-lookups`
  - PR: pending
- **2026-12-08T10:54:39-08:00** — PR opened: https://github.com/gitronald/citefinder/pull/103
- **2026-12-08T10:58:52-08:00** — Step 2 (ORCID): one live run of verify_orcid over four iDs, paced at 1s, cached in a scratch file outside the repo: three iDs ORCID publishes as format examples and one well-formed iD with a valid check digit that has no record. Results: the example record checked against its own name was ok; one record whose given name differs by a letter from the name tried (the name tried is listed among its other names) first came back name-partial, so the rule was changed to give ok when the family name matches and an other name on the record matches the name, preferring a strong match over one made through an initial; a record checked against another person's name was name-mismatch; the unknown iD was a 404 and not-found. Response shape confirmed: name.given-names/family-name/credit-name as {value} nodes (credit-name null when unset) and other-names.other-name[].content.
- **2026-12-08T11:01:49-08:00** — Step 3 (ROR): two live anonymous requests to the v2 affiliation matcher, paced at 6s, cached in a scratch file outside the repo: a bare university name and a department-level affiliation string. Both returned ten items with the right organization first, score 1.0 and chosen true, then unrelated low-scoring candidates. Shape confirmed: items[] of {substring, score, matching_type, chosen, organization}, names as {value, types, lang} with ror_display, links as {type, value}, country under locations[].geonames_details. Beyond the plan's fields each candidate also carries domains, status, types, aliases, and the Wikidata QID ROR records in external_ids, a cross-check for the Wikidata lookup. The cached page is trimmed (a whole page is about 15 KB). The client id is treated like the OpenAlex API key: read from env, .env, or the user config, ignored with a warning in a project config, and printed as (set).
- **2026-12-08T11:04:33-08:00** — Step 4 (Wikidata): one live lookup for a university name with the search limit at 5, paced at 1s, cached in a scratch file outside the repo: three requests (the search, one wbgetentities for the five hits, one for the country label). The university was the first hit with its website, country, and a ROR id equal to the one ROR chose in step 3; two of its schools followed, and the fifth hit was a company matched by an alias, the case that keeps every hit a candidate. Shape confirmed: search[] of {id, label, description, match: {type, text}}; claims[P][].mainsnak.datavalue.value with rank. An API error body raises and is never cached. ror_id is given as a https://ror.org/ URL so it compares directly with the ror command.
- **2026-12-08T11:07:15-08:00** — Step 5 (person): one live run of find_person with no mailto and no API key, paced at 1s, cached in a scratch file outside the repo: the name on ORCID's example record, five search rows, one candidate read; three requests (one author search, one profile lookup, one works list), 11 of the anonymous daily 1000 credits used. Two profiles came back, both carrying the example iD. The first, ranked higher, lists another person's name as its preferred spelling with the example name among its alternatives, about 80 last known institutions, and 263 works (the first page of 200 read); the second is the example person at one institution. That added display_name_match beside name_match: a profile whose preferred name does not match while another spelling does is often one that has absorbed other people's works. Topics come from the profile lookup (free on OpenAlex), since the name search and the trimmed works pages carry none. Works are the first works-list page, so works_total and works_cut_short say when a recent or shared work may lie past it.
- **2026-12-08T11:10:01-08:00** — Step 6: the use-citefinder skill (1.5.0) covers the four commands as a seventh core operation, with how to read each report; its description was shortened to stay under the 1024-character limit pkgskills enforces, and the local stub was regenerated with install --local. README gains a People and organizations section, the CLI lines, the new config sections and env names, and the pacing defaults; the changelog's Unreleased section lists each addition; the repo's Claude guide lists the new modules and their conventions.
- **2026-12-08T11:10:28-08:00** — Final checks at dc0f5f0 (dev already merged in, nothing to merge): ruff check and ruff format --check clean, pyrefly 0 errors, pytest 958 passed with 98.69% coverage (floor 97%); the five new modules are at 100%. Unit tests use recorded or synthetic responses and make no request. Cache keys stay request URLs, as the other sources' are, and carry the source by host (pub.orcid.org, api.ror.org, www.wikidata.org added to SOURCE_HOSTS), so cache stats, merge, and compact route the new rows without further change.
- **2026-12-08T11:10:34-08:00** — Implemented: 9 commits ahead of `dev`.
- **2026-12-09T09:27:54-08:00** — Review fixes at fc72d19 (eb50d29, 56bed83, fc72d19): ruff check and ruff format --check clean, pyrefly 0 errors, pytest 983 passed with 98.69% coverage.
  - Review follow-up (medium review of the PR, posted to it; 11 candidates, 8 verified, 7 fixed, each with a regression test).
  - Fixed: the twitter, threads, bluesky, and linkedin normalizers read a host that only ends in the service's name as the service (a dropbox.com URL given as twitter became an x.com profile); each service now has one host pattern that must start the value or follow a slash, dot, or at sign, and a look-alike host is returned as typed.
  - Fixed: a URL fragment was percent-encoded into a handle; it is now dropped with the query for handle kinds, and scholar and website keep theirs.
  - Fixed: the person lookup's institution hint was a character substring test (MIT matched Smith College); it now matches whole words in order. A partial word no longer matches, which the CLI help, README, and skill now say.
  - Fixed: a shared work found through a weak co-author match (an initial or a partial name) was listed unmarked; each shared work now carries match, strong or weak.
  - Fixed: person._fold duplicated fragments._fold and is gone with the substring test.
  - Fixed: the ORCID record is cut to the four name paths before caching, and the cached ROR page keeps only the first location's country name and code. Records cached before the change still read.
  - Conscious no-op: the wikidata --refresh flag does not refetch country labels. A test states it is deliberate, and the help names only the search and the items.
  - Rejected in verification: the identifiers normalizers have no in-package consumer (they are this plan's documented library surface); the per-candidate profile lookup for topics (the choice is in the step 5 entry); three ORCID parsers in the package (the two in openalex.py and fragments.py predate this plan, and the author command still rejects an undashed iD that the orcid command accepts).

## Retrospective

- The five steps landed in the planned order with one live run each, and each
  live run changed a rule or a field: the ORCID other-name rule, the Wikidata
  QID on a ROR candidate, `display_name_match` on a person candidate. One
  small paced run per source before writing its tests was worth its few
  requests.
- The module with no network, `identifiers.py`, held the two real bugs the
  review found (look-alike hosts and fragments). Its tests were written from
  the forms people type, not from hostile or near-miss input; a normalizer
  whose output is written back over someone's data needs the near misses
  first.
- Substring tests were the common fault (host markers, the institution
  hint). Matching on whole tokens or anchored hosts from the start would
  have cost nothing.
- Evidence fields need their strength beside them. `shared_works` listed
  weak name matches unmarked until the review; `name_match` already carried
  `strong` or `weak`, and the same should hold for any new evidence list.
- Left as it is: `citefinder author` and `fragments.py` keep their own ORCID
  parsing, stricter than `identifiers.orcid_id`. Moving them onto it is a
  separate change with its own cache-key check.
