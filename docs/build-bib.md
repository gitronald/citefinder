# Building a bib from cached records

`citefinder build-bib` turns cached Crossref and OpenAlex records into a
`.bib` file. It reads the cache and nothing else, so the same DOI list,
caches, and corrections give the same bib. Every field it writes is recorded
with where it came from and whether it was copied or guessed.

## The files

Only the bib belongs in a project's repository. The rest sits under the cache
root, in the directory `verify` already uses for that bib
(`<root>/<bib-dir>[-<bib-stem>]/`, with no stem suffix for `refs.bib`). For a
bib at `reports/background/refs.bib` and `data/citefinder` as the root:

```
data/citefinder/crossref.jsonl                  # records, shared by every bib
data/citefinder/openalex.jsonl
data/citefinder/background/dois.txt             # the build's input
data/citefinder/background/overrides.toml       # checked corrections (optional)
data/citefinder/background/provenance.jsonl     # generated, one line per entry
reports/background/refs.bib                     # generated
```

`dois.txt` holds one DOI per line, bare or as a `https://doi.org/` URL. Blank
lines and lines starting with `#` are skipped, and a repeated DOI is read
once.

```bash
# Cache each DOI's lookup in both sources, into the build's root,
# skipping the blank and comment lines the build skips
grep -v -e '^[[:space:]]*$' -e '^[[:space:]]*#' data/citefinder/background/dois.txt |
while read -r doi; do
  citefinder crossref doi "$doi" --cache-dir data/citefinder > /dev/null
  citefinder doi "$doi" --cache-dir data/citefinder > /dev/null
done

citefinder build-bib reports/background/refs.bib --cache-dir data/citefinder
citefinder build-bib reports/background/refs.bib --cache-dir data/citefinder --strict   # fail on any guess
```

The lookup commands default to `~/.cache/citefinder` and `build-bib` has no
default root, so pass `--cache-dir` to both (or set `cache_dir` in a project
config once) to put the records where the build reads them. A lookup that
finds nothing prints `not found` and exits 1; the
404 is cached all the same, which is what the build needs. `crossref doi`
skips a DataCite DOI with a note and caches nothing, which the build expects.

A DOI needs a cached Crossref lookup before it is built, whether that lookup
found a record or a 404, so the build knows which source to read. A DataCite
DOI (arXiv, Zenodo) is exempt, since Crossref never indexes one. Where
Crossref has no record, the DOI needs a cached OpenAlex lookup. A DOI short
of either is an error that prints the lookup command to run, and nothing is
written.

Records are found by cache key, the URL the DOI was looked up under. A text
search for the DOI would also match records that cite the work.

## Which source a field comes from

Crossref's fields are used where Crossref has the DOI. OpenAlex's are used
where it does not, or where Crossref's record lacks the field.

| Bib field | Crossref | OpenAlex | Rule |
| --- | --- | --- | --- |
| key | | | first author's family name, year (its four digits, when an override set more than a number), first title word that is not a stopword |
| entry type | `type` | `type` | mapped to a BibTeX type |
| `author` | `author[]`: `family`, `given`, `suffix`, or `name` | `authorships[]`: `raw_author_name`, else `author.display_name` | `Family, Given`, joined with ` and ` |
| `title` | `title[0]`, `subtitle[0]` | `title`, else `display_name` | joined with `: `, written in double braces |
| `year` | `published-print`, else `issued`, `published-online`, `published` | `publication_year` | the issue's year |
| `journal`, `booktitle` | `container-title[0]` | `primary_location.source.display_name` | `journal` for an article, `booktitle` for a chapter or a proceedings paper |
| `publisher` | `publisher` | | books, chapters, and proceedings papers only |
| `volume` | `volume` | `biblio.volume` | |
| `number` | `issue` | `biblio.issue` | dropped when the label is a date |
| `pages` | `page` | `biblio.first_page`, `biblio.last_page` | `--` between the ends |
| `doi` | `DOI` | `doi` | bare, and always the DOI looked up |

Values are written as the record spells them. `&`, `%`, and `_` are not
escaped for LaTeX.

## The four labels

Each built field carries one label, in `provenance.jsonl` and in the library's
`BuiltField`:

- `copied`: as in the record.
- `normalized`: cleaned, with nothing guessed. HTML entities unescaped,
  whitespace collapsed, inline tags (`<i>`, `<sub>`, `<scp>`) removed from a
  title that closes them, a subtitle joined, `-` made `--` in a page range, the
  `https://doi.org/` prefix removed, a Crossref type mapped to its one BibTeX
  type. The field keeps the record's own value in `raw`, so italics a tag
  marked can be restored by an override.
- `inferred`: from a rule that can be wrong. The field keeps the record's own
  value in `raw`, what the other source gave in `other`, and a `reason`.
- `override`: from `overrides.toml`. The field keeps the value it replaced in
  `raw` and the correction's `reason`.

The command ends with every inferred field, as key, field, and reason.
`--strict` turns any inferred field, and any warning, into an error and writes
nothing.

## Where the builder guesses

The counts are from one build of 171 cached DOI lookups, 135 with a Crossref
record and 36 with an OpenAlex record alone, measured 2026-12-01. They say how
often each rule fires on one reference collection, not how often it is wrong,
except for the name split, which was checked against Crossref.

| Field | When it is inferred | How often |
| --- | --- | --- |
| `author` | Always from OpenAlex, which gives one name string per author. The string is split by BibTeX's own rules: the last word is the family name, with any lower-case particles before it. | Wrong for 6 of 529 authors (1.1%), in 6 of 135 works (4.4%) |
| entry type | Always from OpenAlex, whose `article` covers journal articles and conference papers alike. From Crossref, only for a type with no BibTeX counterpart, which becomes `misc`. | 3 of 135 Crossref records, all 36 OpenAlex ones |
| `year` | The record's date fields disagree, most often a print year after the online year, and the print year is chosen. Also when only the deposit date carries a year. | 19 of 135 Crossref records (14%) |
| `title` | The title is in capitals and its case is restored. Also when it carries a span between `<` and `>` that it never closes, as in `p<n ... n>p`: the span may be the title's own words, so it is left in place. One closing tag closes one opening span, so in `<i>a</i> and <i> b` the second `<i>` is left too. | 4 of 135 in capitals. An unclosed span was not counted on that build; a separate check of 224 cached titles found none |
| `journal` | Crossref has no record and the DOI has a DataCite prefix: the journal is the repository's name (`arXiv`, `Zenodo`). | 26 of the 36 OpenAlex-only entries |
| `number` | The issue label reads as a date (a month, a season, the work's year) and is dropped. | 0 of 135 |
| `doi` | The record carries a different DOI from the one looked up, such as a previous version's. The DOI looked up is kept. | 10 of 171 |

On that build, 27 of the 135 entries with a Crossref record carried at least
one inferred field, as did all 36 without one.

### The name split

OpenAlex gives no family and given split. The builder reads the byline as
printed (`raw_author_name`), falling back to the profile's `display_name` with
U+2010 and U+2011 replaced by `-`, and splits it. A compound family name is
where the rule goes wrong: `Ana Ruiz Moreno` becomes `Moreno, Ana Ruiz`.

The measure pairs each author by position on works both sources carry, and
compares the family name the split gives with Crossref's `family`, ignoring
case, diacritics, and a hyphen against a space:

| Name string | Authors | Family name disagrees |
| --- | --- | --- |
| two words | 331 | 0 |
| one, or three or more words | 198 | 6 (3.0%) |
| all | 529 | 6 (1.1%) |

All six are compound family names cut short. Splitting the profile's
`display_name` instead disagrees for 11 of the 529 (2.1%), which is why the
byline is read first. An author field's reason names the authors whose names
are not two words, so those are the ones to check. The script is
[`measure_name_splits.py`](../.planners/plans/023-build-bib-from-records/measure_name_splits.py).

### The year

`issued` is the earlier of the print and online dates. It differs from
`published-print` when a work went online in one year and into an issue in a
later one. The builder cites the issue's year and flags the choice. The
citefinder skill's `year-mismatches` reference covers which year to cite; an
override settles it for one entry.

## Corrections

`overrides.toml` holds fixes a person has checked. It is an array of tables
per DOI, each with a `field`, a `value`, and a `reason`:

```toml
[["10.5555/example.1"]]
field = "year"
value = "2020"
was = "2021"
reason = "the print issue is dated before the period the article covers"

[["10.5555/example.1"]]
field = "author.2"
value = "Ruiz Moreno, Ana"
reason = "compound family name, as on the article's first page"
```

- `field` is `key`, `entry_type`, or one of the ten bib fields above. Any other
  name is refused.
- `author.N` corrects the N-th author (from 1), in `Family, Given` form.
  `author` replaces the whole list. One DOI cannot carry both. Either one
  labels the whole author field `override`.
- A field is corrected once per DOI, however the DOI is spelled: a table
  headed by the bare DOI and one headed by its `https://doi.org/` URL correct
  the same entry.
- Correcting `entry_type` moves the container name with it, from `journal` to
  `booktitle` or back, unless an override sets either field.
- An empty `value` drops the field, or the author.
- `reason` is required. The file is not in the project's repository, so a
  correction's history is not in commits and each reason has to stand alone.
- `was` is optional: the built value the correction was checked against. When
  the record changes and the build no longer gives it, the override still
  applies and the run warns that it is stale.

An override for a DOI that is not in the list is a warning too. The key is
made from the corrected author, year, and title, so it follows a corrected
year; override `key` to pin one.

A DOI that both sources answered 404 for is built from its overrides alone,
with a warning.

## A provenance line

One JSON object per entry, with every field present and `null` where nothing
is known:

```json
{"doi": "10.5555/example.1",
 "citefinder": "0.15.0",
 "lookups": {
   "crossref": {"key": "https://api.crossref.org/works/10.5555/example.1", "ts": 1796083200.0, "found": true},
   "openalex": {"key": "https://api.openalex.org/works/doi:10.5555/example.1", "ts": 1796083260.0, "found": true}},
 "fields": {
   "year": {"value": "2021", "label": "inferred", "source": "crossref",
            "path": "published-print.date-parts[0][0]",
            "raw": {"published-print": 2021, "issued": 2020}, "other": 2020,
            "reason": "published-print 2021 chosen over issued 2020"},
   "booktitle": {"value": null, "label": null, "source": null, "path": null,
                 "raw": null, "other": null, "reason": null}}}
```

`fields` carries `key`, `entry_type`, and the ten bib fields, in that order
(two are shown). `lookups` gives each source's cache key and the `ts` its
record was fetched at; a source never looked up is `null`. The line holds no
build time, so a rebuild from unchanged inputs writes the same bytes.

## In the library

```python
from pathlib import Path

from citefinder import build_bib, render_bib
from citefinder.build import cached_lookups, load_overrides, read_dois
from citefinder.cache import read_records

build = build_bib(
    read_dois(open("dois.txt").read()),
    cached_lookups(read_records(Path("crossref.jsonl")), "crossref"),
    cached_lookups(read_records(Path("openalex.jsonl")), "openalex"),
    load_overrides(Path("overrides.toml")),
)
bib = render_bib(build.entries)
for entry, name, field in build.inferred():
    print(entry.key, name, field.reason)
```

`build_entry(doi, crossref_record, openalex_record)` builds one entry from raw
records, with no cache involved.

## What it does not do

- It makes no network request. Look the DOIs up first.
- It builds from DOIs only. A book with an ISBN and no DOI is `citefinder
  isbn`'s job.
- It writes no `editor`, `month`, `url`, or `abstract`.
- It does not mark guesses inside the `.bib`: bib managers drop comments and
  unknown fields, so the provenance file is the record.
