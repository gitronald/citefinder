---
id: 30
slug: pmc-cloud-locations
status: done
branch: feature/030-pmc-cloud-locations
created: 2027-01-01T13:26:33-08:00
concluded: 2027-01-01T13:48:10-08:00
pr: https://github.com/gitronald/citefinder/pull/118
---

# Find full-text files in the PMC Cloud Service

## Plan

### Problem

For many biomedical works, the only open copy `oa_locations` lists is a page on
PubMed Central (PMC) or Europe PMC. Those pages are for a person in a browser:
NCBI, the US center that runs PMC, forbids systematic download from its website.

NCBI also publishes article files for programs, in a public store it calls the
PMC Cloud Service. Plan
[`029-europe-pmc-full-text`](../029-europe-pmc-full-text/plan.md) compared it
with Europe PMC's web service and recommended it. This plan builds the lookup.

Plan 029 measured what to expect, on 30 works whose best open copy is an
archive page (its `coverage.md` has the rows):

- 9 have XML in the store (30%, 95% interval 17-48%), 6 of them author
  manuscripts with no PDF
- 3 have a PDF (10%)
- 21 have nothing. They are free to read in a browser and not offered to
  programs, and no lookup changes that

### The service

Documented at https://pmc.ncbi.nlm.nih.gov/tools/pmcaws/ and in the store's
[README](https://pmc-oa-opendata.s3.amazonaws.com/README.txt). It is anonymous:
no key, login, or contact address. Two requests, both tried live on 2027-01-01:

1. `https://pmc-oa-opendata.s3.amazonaws.com/?list-type=2&prefix=PMC12710897.&delimiter=/`
   lists an article's versions, as XML. An article the store lacks gives an
   empty list with status 200. The dot after the number matters: without it the
   prefix also matches longer ids.
2. `https://pmc-oa-opendata.s3.amazonaws.com/metadata/PMC12710897.2.json`
   describes one version: license, whether it is an author manuscript, whether
   it is retracted, and the addresses of its XML, plain text, and PDF.

Version 1 may be missing while version 2 exists, so the list cannot be skipped.

### What to build

A module `citefinder/pmc.py`:

- `pmcid_from(work)`: the PMCID (the `PMC` number that names a paper) from an
  OpenAlex record, or `None`. OpenAlex gives `ids.pmcid` as a link ending in the
  bare number. Pure, no request.
- `PmcVersion`: one version's metadata, flattened, with `https` addresses. The
  store gives `s3://` addresses with a checksum parameter.
- `PmcClient`, built on `CachedJsonClient`: `versions(pmcid)` returns a list of
  `PmcVersion`, empty when the store lacks the article. It overrides `_decode`
  for the XML list, as `LocClient` does, and caches an empty list as `None`, as
  `WorldBankClient` does.
- `pmc_locations(versions)`: the same versions as `OALocation` entries, so a
  caller can join them to what `oa_locations` returns. Pure.

### Decisions

1. `OALocation.kind` gains a third value, `"xml"`. `oa_locations` never returns
   it, so its callers see no change.
2. `oa_locations` stays free of requests. It does not call the store, and the
   caller joins the two lists.
3. An author manuscript is `acceptedVersion` and anything else is
   `publishedVersion`, read from `is_manuscript`. NCBI says a higher version
   number does not mean a better or newer one, so the number is not used.
4. Order: published before accepted, and within each, PDF before XML.
5. Licenses are written as OpenAlex writes them (`CC BY-NC` becomes `cc-by-nc`).
   NCBI's `TDM` code, for manuscripts that may be mined and used within fair
   use, becomes `tdm`. A missing license stays `None`: 3 works in the sample are
   in the open-access subset with no license code.
6. A retracted version is returned with `retracted` set on `PmcVersion`, not
   hidden.
7. No full text is fetched. citefinder says where a copy is, and the caller
   fetches it.
8. Plain text is an address on `PmcVersion` only, since the XML holds the same
   text with its structure.

### Order of work

1. `PmcVersion`, `pmcid_from`, and `pmc_locations`, with tests on synthetic
   records: two versions, manuscript only, no license, no PDF, retracted.
2. `PmcClient`, with tests for the list, an empty list, a missing version 1, a
   failed request that must not be cached, and a cache hit.
3. The record shape in `models.py`, the cache file name and merge routing in
   `cache.py` and `config.py`, and the exports in `__init__.py`.
4. A command, `citefinder pmc PMC12710897`, that prints the versions and their
   locations. It takes a PMCID or a PMC link, as each source has a command.
5. The README, the `use-citefinder` skill and its `openalex.md` reference, the
   package list in `.claude/CLAUDE.md`, and the changelog. The docs say that
   links to PMC's website are for a person, that most archive-only works are not
   in the store, and that NLM asks to be acknowledged as the source.
6. A live run over plan 029's `sample-dois.txt`, with the counts in the Log.

### To check while building

- How the store marks a preprint held in PMC, since decision 3 would call it
  published. Try a real one before settling the rule.
- NCBI publishes no rate limit for the store that plan 029 found. Keep the
  package's default pace.

### Out of scope

- A Europe PMC client, which plan 029 recommended against.
- NCBI's OAI-PMH service, which returns the XML itself, not an address, and
  allows 3 requests a second.
- Downloading, storing, or parsing full text.
- Finding a PMCID for a work OpenAlex has none for.

### Done when

- From an OpenAlex record, a caller gets the store's PDF and XML addresses as
  `OALocation` entries, in two small cached requests for a one-version article.
- The live run agrees with plan 029: XML for 25 and 9 works in its two groups,
  and a PDF for 24 and 3, or the Log explains a difference.
- Lint, type check, and tests pass.

## Log

- **2027-01-01T13:32:38-08:00** — Activated.
  - Branch: `feature/030-pmc-cloud-locations`
  - Base: `dev` at `5676b72`
  - Worktree: `.worktrees/030-pmc-cloud-locations`
  - PR: pending
- **2027-01-01T13:37:30-08:00** — Built the lookup: `citefinder/pmc.py`, the `xml` kind on `OALocation`, the `pmc` cache source and config section, and the `citefinder pmc` command.
  - Preprints, the first item to check (live, 31 preprint records from arXiv, bioRxiv, medRxiv, Research Square, and ChemRxiv, 2020 to 2026): the store has no flag for one. `is_manuscript` is false, so decision 3 would have called each of them published. The `citation` field always says `Preprint.`, and did not for 5 published articles with that word in the title.
  - Change to decision 3: a record whose citation says `Preprint.` is `submittedVersion`. Decision 4's order then ends with submitted versions.
  - Pace, the second item: the store's README names no rate limit either. The client keeps the package's default of 0.1 seconds.
  - Decision 5: OpenAlex files `CC0` under `public-domain`, so the client writes it that way.
  - Decision 6: `is_retracted` was true for 10 of 11 articles that OpenAlex marks as retracted, so it is useful but not complete.
- **2027-01-01T13:37:36-08:00** — PR opened: https://github.com/gitronald/citefinder/pull/118
- **2027-01-01T13:38:25-08:00** — Documented it: the README, the `use-citefinder` skill and its OpenAlex reference, the project notes, and the changelog.
  - Correction to the entry above: 45 preprint records were checked, not 31. All 45 say `Preprint.` in the citation.
  - Live run over `sample-dois.txt` with the built client: XML for 25 of 30 works in group A and 9 of 30 in group B, and a PDF for 24 and 3. Every count agrees with plan 029. Author manuscripts: 2 and 6.
  - Requests to the store: 95 for the 60 lookups, 1 for an absent article and 2 for an article with one version.
  - Where the store gives a license or a version, OpenAlex's PubMed Central entry agrees, apart from `tdm`, which OpenAlex leaves empty, and one manuscript that OpenAlex does not list beside the published version.
  - The skill's description lost two example phrases, because it has a limit of 1024 characters.
- **2027-01-01T13:38:50-08:00** — Checks at `acb7ffe`, level with `dev`: ruff check and format, pyrefly (0 errors), and 1228 tests pass. Coverage is 99% overall and 100% for `pmc.py`.
- **2027-01-01T13:38:52-08:00** — Implemented: 4 commits ahead of `dev`.
- **2027-01-01T13:48:11-08:00** — Review gate on PR #118 at medium level: one correctness reviewer and one simplification reviewer. No bugs found.
  - Review follow-up: `citefinder drift` checks `pmc-metadata` rows, but its help and its message for an empty result named only Crossref and OpenAlex. Fixed, with the test of that message updated first and seen to fail.
  - Conscious no-ops: the one-line XML namespace strip that `loc.py` also has as a private helper, since sharing it would tie two unrelated clients together; the `or ""` in the sort of `pmc_locations`, which the type checker needs because `OALocation.version` can be `None`; and the three version names written out twice in `pmc.py`.
  - Checks after the fix: ruff check and format, pyrefly (0 errors), and 1228 tests pass at 99% coverage.

## Retrospective

- The lookup was built as planned, and the live run matched every count in plan 029. Measuring coverage in the plan before gave this one an exact target to check against.
- Decision 3 changed. Listing preprints as something to check before settling the rule paid off: the store has no flag for one, and the rule as first written would have called all 45 checked preprints published.
- The preprint rule depends on the word `Preprint.` in the store's `citation` text. If NCBI changes that wording, preprints will be called published again with no error.
- NCBI's retraction flag missed 1 of the 11 retracted articles checked, so the docs say that no mark does not prove an article stands.
- Adding a source touches text that lists the sources by name. The review's one fix was such a place, so search for the names of existing sources when adding the next one.
