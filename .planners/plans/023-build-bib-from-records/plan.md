---
id: 23
slug: build-bib-from-records
status: done
branch: feature/023-build-bib-from-records
created: 2026-11-23T15:00:53-08:00
concluded: 2026-12-01T15:14:38-08:00
pr: https://github.com/gitronald/citefinder/pull/100
---

# Build bib files from cached lookup records

## Plan

### Problem

citefinder looks references up and verifies a bib file against Crossref and
OpenAlex, but it has no way to go the other way: from the records it has
cached to a bib file. A bib built from lookup records today is built by a
one-off script and then corrected by hand, and nothing records which fields
were copied from a record, which were reshaped, and which were guessed.

This plan adds a builder: one command that turns cached records into a `.bib`
file, reports every value it had to guess, and takes a file of checked
corrections so a rebuild reproduces them.

### What a record gives, and what the builder has to do

A synthetic example, in the shape the two sources return. Crossref:

```json
{"DOI": "10.5555/example.1", "type": "journal-article",
 "title": ["A Study of Things"], "subtitle": ["What We Found"],
 "author": [{"given": "Jane Q.", "family": "Doe"}, {"given": "Ana", "family": "Ruiz Moreno"}],
 "container-title": ["Journal of Examples &amp; Cases"],
 "volume": "12", "issue": "3", "page": "101-120",
 "issued": {"date-parts": [[2020, 11, 2]]}, "published-print": {"date-parts": [[2021, 3]]}}
```

OpenAlex, for the same work:

```json
{"doi": "https://doi.org/10.5555/example.1", "type": "review",
 "title": "A Study of Things: What We Found",
 "authorships": [{"author": {"display_name": "Jane Q. Doe"}, "raw_author_name": "Jane Q. Doe"},
                 {"author": {"display_name": "Ana Ruiz‐Moreno"}, "raw_author_name": "Ana Ruiz Moreno"}],
 "primary_location": {"source": {"display_name": "Journal of Examples & Cases"}},
 "biblio": {"volume": "12", "issue": "3", "first_page": "101", "last_page": "120"},
 "publication_year": 2020}
```

The entry built from them:

```bibtex
@article{doe2021study,
  author = {Doe, Jane Q. and Ruiz Moreno, Ana},
  title = {{A Study of Things: What We Found}},
  year = {2021},
  journal = {Journal of Examples & Cases},
  volume = {12},
  number = {3},
  pages = {101--120},
  doi = {10.5555/example.1}
}
```

| Bib field | Crossref | OpenAlex | Rule |
|---|---|---|---|
| key | | | first author's family name, year, first title word that is not a stopword |
| author | `given` and `family` per author | one name string per author | `family, given`, joined with ` and ` |
| title | `title` and `subtitle` apart | joined with `: ` | join with `: `, in double braces |
| journal | `container-title`, HTML-escaped | `primary_location.source.display_name` | unescape entities |
| year | `published-print`, else `issued` | `publication_year`, the online year | the issue's year |
| volume, number, pages | `volume`, `issue`, `page` | `biblio` | `issue` to `number`, `-` to `--` |
| entry type | `type` | `type` | map to a BibTeX type (`journal-article` and `review` to `@article`) |
| doi | bare | `https://doi.org/` URL | bare |

Crossref's fields are used where Crossref has the DOI, and OpenAlex's where it
does not or where Crossref lacks a field.

Records are found by cache `key`, not by searching a line for the DOI: a
record's reference list names other works' DOIs, so a text search can return
a record that cites the work instead of the work's own.

### Where the builder has to guess

OpenAlex gives no family/given split, so a name split from it is a guess, and
a compound family name ("Ruiz Moreno") is where it goes wrong. Its
`display_name` can carry U+2010 for a hyphen where `raw_author_name` has ASCII
`-`. Its year is the online year, and its `type` needs mapping. Choosing
between two years is a guess with either source.

A guessed value must not look the same as a copied one:

- **Per-field provenance.** Each built field carries its source, its record
  path, and one of four labels: `copied` (as in the record), `normalized`
  (changed without loss: entities, dashes, the DOI prefix), `inferred` (a rule
  that can be wrong: a name split, a choice between years, a type mapping), or
  `override` (from the corrections file). An inferred field keeps the raw value
  and what the other source gave. This follows `verify.Result`, which carries
  `status`, `note`, and `signals`.
- **In the CLI.** The command ends with a count of entries with inferred fields
  and lists each one (key, field, reason). `--strict` makes any inferred field
  an error. A marker inside the `.bib` is opt-in at most, since bib managers can
  drop comments and unknown fields; the provenance file is the record.
- **Corrections.** A file of fixes a person has checked, keyed by DOI, each with
  its field, value, and reason. An overridden field is labeled `override`, so
  the count of inferred fields falls as entries are checked.
- **In the docs.** A table of each bib field, its path in each source, and
  whether it is copied or inferred, with a measured error rate where a rule
  guesses, in the style of the field notes in `models.py`. The first measure:
  how often a name split from OpenAlex disagrees with Crossref's `family`, on
  cached works both sources have.

One way to guess less, not verified: an OpenAlex author profile's `full_name`
is sometimes inverted (`Family, Given`), which settles the split when it is,
at one more lookup per author.

### Files

Only the bib goes in the project's repository. Everything else goes under the
cache root, beside `verify`'s output for the same bib, in the directory
`_verify_out_dir` already names (`<root>/<bib-dir>[-<bib-stem>]/`, with no stem
suffix for `refs.bib`). For a bib at `reports/background/refs.bib`, with the
default root:

```
data/citefinder/crossref.jsonl                  # records, shared by every bib
data/citefinder/openalex.jsonl
data/citefinder/background/dois.txt             # the build's input
data/citefinder/background/overrides.toml       # checked corrections
data/citefinder/background/provenance.jsonl     # generated, one line per entry
reports/background/refs.bib                     # the only file in the repository
```

The build reads only the cache, with no network, so the same inputs give the
same files. A provenance line carries every field on every line, `None` when
unknown, plus the citefinder version and each record's `ts`.

### Test cases

Written synthetically, one per kind of correction a hand-built bib needs:
title and subtitle joined; HTML entities in a journal name; print year over
online year; the online year kept where the print year falls before the period
the work covers (an override); journal taken from the DOI prefix when Crossref
has no record; the DOI looked up kept when Crossref's record carries a previous
version's; an issue label that is a date dropped; pages from OpenAlex when
Crossref has none; a family name spelled differently from the record (an
override); a title in capitals restored; a compound family name from OpenAlex
flagged as inferred.

### Implementation order

1. The field mapping for Crossref records, with provenance, and the test cases
   that need only Crossref.
2. OpenAlex as a fallback per field, with the inferred labels.
3. The overrides file and the `override` label.
4. The CLI command: DOI list in, `refs.bib` and `provenance.jsonl` out, the
   summary, and `--strict`.
5. The docs table, with the measured rate for name splits.

### Open questions

1. **The cache's default root.** Lookups default to `~/.cache/citefinder`, and
   `verify` and `authors` to `data/citefinder` under the working directory. The
   builder writes beside `verify`, so it takes `verify`'s root; should lookups
   move to it too?
2. **Overrides outside git.** A fix's history is not in commits, so each
   override's `reason` has to stand alone. Is that enough, or should the
   command keep an append-only log of override edits?
3. **The overrides file's shape.** How an author is addressed (by position, by
   name), and what happens to an override when the record it corrects changes.

## Log

- **2026-12-01T14:33:25-08:00** — Activated.
  - Branch: `feature/023-build-bib-from-records`
  - Base: `dev` at `168150a`
  - Worktree: `.worktrees/023-build-bib-from-records`
  - PR: pending
- **2026-12-01T14:41:32-08:00** — Step 1, the Crossref mapping, in citefinder/build.py with tests/test_build.py. Decisions the spec left open: a Crossref type with one BibTeX counterpart (journal-article, book-chapter, and six more) is labeled normalized, and only a type with none is inferred, since labeling every type mapping inferred would put an inferred field on every entry and make --strict fail always. A year is inferred only when the record's own date fields disagree (published-print against issued), or when only the deposit date has one. A dropped issue label is an inferred field with no value. The key is built from the entry's final author, year, and title, so it follows a corrected year; the first entry keeps a shared key plain and later ones get b, c. braces_balanced moved from bib_table to bib so the builder can use it without importing polars.
- **2026-12-01T14:41:44-08:00** — PR opened: https://github.com/gitronald/citefinder/pull/100
- **2026-12-01T14:44:49-08:00** — Step 2, OpenAlex as the per-field fallback. Every field from OpenAlex's type and names is inferred; its year, title, journal, volume, and issue are copied, since nothing is chosen between. An author's name is the byline (raw_author_name), else the profile's display_name with U+2010 and U+2011 made ASCII, split by BibTeX's own name rules; the field's reason names the authors whose names are not two words. Measured on 135 works with a record in both sources (529 authors paired by position): a family name split from the byline disagrees with Crossref's family for 6 authors (1.1%), all compound family names cut short and all among the 198 names of three or more words (3.0%); none of the 331 two-word names disagrees. Splitting the profile name disagrees for 11 (2.1%), so the byline is read first. An inferred Crossref field keeps OpenAlex's value in other. A Crossref title in capitals takes its case from OpenAlex when the two are the same words. The journal of an article with a DataCite prefix and no Crossref record is the repository's name (arXiv, Zenodo), inferred, with OpenAlex's source name in other.
- **2026-12-01T14:46:28-08:00** — Step 3, the corrections file. The spec's third open question is answered this way, for the review to confirm or change: overrides.toml is an array of tables per DOI, each with field, value, and reason, and reason is required and must be non-empty. An author is addressed by position, as field author.N (from 1, counting the authors as built); author replaces the whole list, and the two together are refused. Any override on the author field labels the whole field override. An empty value drops the field or the author. For a record that changes under an override, the table may carry was, the built value the correction was checked against: when the build no longer gives it, the override still applies and the run reports it as stale. A field may be key or entry_type; a field outside the ten bib fields and those two is refused, so a typo cannot pass silently. The second open question is answered no for now: no log of override edits, since reason is mandatory.
- **2026-12-01T14:50:37-08:00** — Step 4, the command: citefinder build-bib <bib>, with --dois, --overrides, --cache-dir, and --strict. It takes verify's root, so the DOI list, overrides.toml, and provenance.jsonl sit in the directory verify already names for the bib. The first open question is left as it stands: lookups keep their own default root, and the error for a DOI with no cached lookup prints the lookup command with --cache-dir set to the build's root. Choices the spec left open: a DOI needs a cached Crossref lookup, record or 404, before it is built, so that a DOI Crossref was never asked about is not built from OpenAlex's guesses; a DataCite DOI is exempt. A DOI both sources answered 404 for is built from its overrides alone, with a warning. A stale or unused override is a warning, and --strict fails on warnings as well as inferred fields; a failed --strict run writes nothing. A provenance line carries each lookup's cache key, ts, and whether it found a record, and no build time. Found by building from 171 real cached lookups: 6 titles carried inline tags (i, sub, scp), so a title's tags are now removed and the field is inferred, naming the tags; and 8 lookups of a preprint DOI returned an OpenAlex record carrying the published version's DOI, which the builder's keep-the-DOI-looked-up rule already flags. All 171 built entries parse back with parse_entries.
- **2026-12-01T14:55:10-08:00** — Step 5, the docs: docs/build-bib.md (the files, the field table with each source's path, the four labels, how often each rule fires, the corrections file, a provenance line), a README section and CLI lines, the changelog, and a build-bib reference plus a sixth core operation in the use-citefinder skill (1.4.0, stub regenerated). The name-split measure is measure_name_splits.py beside this plan; it prints counts only. Counts in the docs are from one build of 171 cached DOI lookups, 135 with a Crossref record: year inferred on 19 (14%), title on 10 (4 in capitals, 6 with tags), entry type on 3; all 36 OpenAlex-only entries carry an inferred author and type, and 26 of them a journal from the DOI prefix; the kept-DOI rule fired on 10 of 171. Running the documented flow on two DOIs found that citefinder doi cached a URL-form DOI under a URL-form key the build does not read, so doi and crossref doi now reduce any spelling to the bare DOI before the lookup, as verify already did (the commit before this one).
- **2026-12-01T14:56:03-08:00** — Final checks at 9d03a2d, with origin/dev unmoved since the branch started (0 behind): ruff check and format, pyrefly, and 701 tests pass, coverage 98.45% (build.py 99%). The documented flow was run for real on two DOIs in a scratch directory: lookups cached with --cache-dir, then build-bib wrote the bib and provenance.jsonl. Not done, from the spec: the opt-in marker inside the .bib (the spec calls it opt-in at most), and the author-profile full_name idea for settling a name split (the spec marks it not verified). Left open for the review: the three open questions, answered in the entries for steps 3 and 4.
- **2026-12-01T14:56:05-08:00** — Implemented: 8 commits ahead of `dev`.
- **2026-12-01T15:00:53-08:00** — Reactivated: back to active after review.
- **2026-12-01T15:01:39-08:00** — Review round, first item: removing inline tags from a title is labeled normalized, not inferred. It is cleaning with nothing guessed, so it does not belong in the inferred list or fail --strict. The field still keeps the record's title in raw and a reason naming the tags, so italics a tag marked can be restored by an override. A title both tagged and in capitals stays inferred, for the restored case. On the build of 171 cached lookups this takes the inferred count from 140 fields on 67 entries to 134 on 63, and from 31 to 27 of the 135 entries with a Crossref record; the docs' counts are updated.
- **2026-12-01T15:15:09-08:00** — Close review of PR #100 at 2e416b9, with the code-review skill at medium: two finders and three verifiers, then a sweep by the closing session. 14 findings (3 confirmed, 11 plausible) and 2 candidates rejected in verification. The review is posted on the PR. The check gate was clean before the fixes (701 tests) and after them (716 tests, coverage 98.44%).
  - Review follow-up, actioned, each with tests:
    - c70c268: an inline tag is removed from a title only when the title closes it or it closes itself. The rule before took any span between `<` and `>` for a tag, so "When p<n: estimation for n>p" was built as "When pp" and labeled normalized. A span the title never closes is now left in place and the field is inferred, since whether it is markup is the guess.
    - c0c6696: a field overridden twice is refused across every spelling of a DOI. The check was per table name, so a bare DOI and its doi.org URL could both correct one field and the later won silently.
    - 059201f: an `entry_type` override takes the container with it, from `journal` to `booktitle` or back, unless an override sets either field. An article corrected to `inproceedings` was written with a `journal` and no `booktitle`. Found by the sweep, not the finders.
    - 07faa32: a name holding the word `and` is braced, the family name from Crossref and the whole byline from OpenAlex. Unbraced it parsed back as an extra author and moved every later `author.N`.
    - 245d5e7: the OpenAlex issue check reads the year as built, so the two copies of the year rule cannot drift.
    - ed5d27e: a DOI list that is not UTF-8 is an `Error:` line with its path, not a traceback; a byte order mark is not part of the first DOI; and the lookup command printed for a missing DOI quotes the DOI and the cache root for the shell.
  - Conscious no-ops:
    - A hyphen inside a single page identifier still becomes `--` (`e1234-5` to `e1234--5`). The spec's rule is `-` to `--` in a range, and the string does not say which it is.
    - The bib and `provenance.jsonl` are each written whole, the bib first, as `verify` writes `results.json`. The atomic writer in `cache.py` is typed for cache rows.
    - Four small repeats are left: `_crossref_years` runs twice per entry, `_pages` repeats the tail of `_text`, `_openalex_counterparts` is built for every entry, and `build.inferred()` is computed three times in a run.
  - Rejected in verification: an empty `key` override (`parse_overrides` refuses it), and `cached_lookups` holding the whole cache (every command already replays the file).
  - Not verified: the counts in docs/build-bib.md were not re-measured after the tag rule changed, because the collection of 171 lookups they come from was not at hand. If one of its 6 tagged titles has an unclosed tag, the inferred counts there are one too low. On another cache of 224 looked-up titles, no title is treated differently by the old rule and the new, and none carries an unclosed span.

## Retrospective

- **A label is a claim about a rule, and the claim needs its counter-example
  first.** Tag removal was inferred, then normalized in review, then split at
  close by whether the title closes the tag. Each move came from one more input
  the rule got wrong. Writing "what input makes this rule wrong" beside each
  rule at step 1 would have found `p<n ... n>p` before the label was chosen.
- **The run on real lookups earned its place, and should leave a trail.** The
  build from 171 cached lookups in step 4 found what the synthetic cases could
  not: tagged titles, a preprint DOI answered with the published version's
  record, a URL-form cache key. But the Log records the counts and not which
  collection gave them, so the close review changed a rule and could not
  re-measure it. A measurement should name its input well enough to be run
  again, without naming a machine's path.
- **The three open questions were answered by building, in the Log, and stand
  as answered.** The overrides file is tables per DOI with a required
  `reason`, an optional `was`, and authors by position; there is no log of
  override edits; lookups keep their own default root. None is handed to
  another plan.
- **Test the correction a person would make most, end to end.** Each override
  was tested alone, and none rendered the corrected entry and read it as a bib
  user would. The most common correction for an OpenAlex-only entry, `article`
  to `inproceedings`, left a `journal` on a proceedings paper until the close
  review's own sweep; the finders did not see it either.
- **"Parses back" is an invariant worth a test of its own.** It was checked
  once, on real data. A name holding the word `and` broke it quietly: the bib
  parsed, with one more author than the record had. Comparing the count of
  authors built with the count parsed back would have caught it.
- **Not built, by decision:** the opt-in marker inside the `.bib`, and the
  author-profile `full_name` lookup for settling a name split.
