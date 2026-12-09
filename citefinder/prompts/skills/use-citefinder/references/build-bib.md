# Building a `.bib` from cached records: labels, overrides, provenance

`{cli} build-bib <bib>` turns cached Crossref and OpenAlex lookups into a
`.bib`. This covers what to do around it: getting the records cached, reading
what it flags, and recording a correction.

## Files

Only the `.bib` belongs in the project's repository. The rest sits under the
cache root (`{cli} config` shows it on its `bib files:` line; there is no
default, so `build-bib` exits 2 until one is set), in the directory `verify` uses for the same bib:

```
<root>/crossref.jsonl, <root>/openalex.jsonl   # records, shared by every bib
<root>/<bib-dir>[-<bib-stem>]/dois.txt         # input: one DOI per line, `#` comments
<root>/<bib-dir>[-<bib-stem>]/overrides.toml   # checked corrections (optional)
<root>/<bib-dir>[-<bib-stem>]/provenance.jsonl # generated, one line per entry
```

`<bib-dir>` is the directory holding the `.bib`; the `-<bib-stem>` suffix is
added for a file not named `refs.bib`. `--dois` and `--overrides` name other
files.

## Caching the lookups

The build never fetches. Cache each DOI under the build's root (the lookup
commands default to `~/.cache/citefinder`). The Crossref lookup is required
unless the DOI is DataCite's (arXiv, Zenodo); the OpenAlex one is required
only where Crossref has no record, and otherwise fills what Crossref lacks:

```bash
grep -v -e '^[[:space:]]*$' -e '^[[:space:]]*#' <root>/<bib-dir>/dois.txt |
while read -r doi; do
  {cli} crossref doi "$doi" --cache-dir <root> > /dev/null
  {cli} doi "$doi" --cache-dir <root> > /dev/null
done
```

A `not found` is fine: the 404 is cached, and that is what the build needs to
know. `crossref doi` skips an arXiv or Zenodo DOI with a note; the build does
not ask for a Crossref lookup of one. If the build still reports a DOI with no
cached lookup, run the command it prints.

## Labels

| Label | Meaning | What to do |
| --- | --- | --- |
| `copied` | as in the record | nothing |
| `normalized` | cleaned, with nothing guessed: entities, whitespace, inline tags removed from a title, a joined subtitle, `--` in pages, the DOI prefix, a Crossref type with one BibTeX type | nothing, unless a removed `<i>` marked a species name the bib should italicize |
| `inferred` | a rule that can be wrong | check against the article |
| `override` | from `overrides.toml` | nothing; a person checked it |

What gets inferred, and what to look at:

- **`author` from OpenAlex** (always). The name string is split at its last
  word, so a compound family name is cut: `Ana Ruiz Moreno` becomes `Moreno,
  Ana Ruiz`. The reason names the authors whose names are not two words; those
  are the ones to check. Measured against Crossref's `family`: wrong for 1.1%
  of authors, all of them compound family names, none among two-word names.
- **entry type from OpenAlex** (always), and from Crossref for a type with no
  BibTeX counterpart (it becomes `misc`). OpenAlex's `article` covers
  conference papers too.
- **`year`** when the record's dates disagree: the print year is chosen over
  the online year. See `{cli} doc use-citefinder/year-mismatches` for which
  to cite.
- **`title`** when it was in capitals (case restored by rule, so an acronym
  may now read `Dna`), and when it carries a span between `<` and `>` that it
  never closes (`p<n ... n>p`): the span is left in, since it may be the
  title's own words and not a tag.
- **`journal`** for an arXiv or Zenodo DOI Crossref does not index: the
  repository's name stands in.
- **`number`** when the issue label read as a date and was dropped.
- **`doi`** when the record carries a different DOI from the one looked up
  (a preprint DOI whose record is the published version's). The DOI looked up
  is kept; decide which one the bib should cite.

Do not treat an inferred field as an error, and do not "fix" one from memory.
Each is a question for the article itself or its landing page.

## Writing an override

```toml
[["10.5555/example.1"]]
field = "author.2"
value = "Ruiz Moreno, Ana"
was = "Moreno, Ana Ruiz"
reason = "compound family name, as on the article's first page"

[["10.5555/example.1"]]
field = "year"
value = "2020"
reason = "the print issue is dated before the period the article covers"
```

- One `[["<doi>"]]` table per corrected field. `field` is `key`,
  `entry_type`, or a bib field: `author`, `title`, `year`, `journal`,
  `booktitle`, `publisher`, `volume`, `number`, `pages`, `doi`.
- `author.N` corrects the N-th author (from 1), as `Family, Given`; `author`
  replaces the whole list. Not both for one DOI.
- Correcting `entry_type` moves the container name between `journal` and
  `booktitle` with it, unless an override sets either one.
- `value = ""` drops the field, or that author.
- `reason` is required and has to stand alone: say what was checked and
  where. The file is outside git, so there is no commit message behind it.
- `was` is the value the build gave when the fix was checked. Include it: if
  the record later changes, the build warns that the override is stale
  instead of silently applying it to a different value.
- To confirm an inferred value that is already right, override it with the
  same value and a reason. That is what clears it from the inferred list.

Then build again. The field is labeled `override`, and `--strict` passes once
no inferred field and no warning is left.

## Reading a provenance line

Each line is one entry: `doi`, the `citefinder` version, `lookups` (each
source's cache key, fetch `ts`, and whether it `found` a record), and
`fields`, an object per field with `value`, `label`, `source`, `path`, `raw`,
`other`, and `reason`. For an inferred field, `raw` is the record's own value
and `other` is what the other source gave. For an override, `raw` is the value
it replaced.

```bash
# every inferred field, as doi, field, value, reason
jq -r '.doi as $d | .fields | to_entries[] | select(.value.label == "inferred")
       | [$d, .key, .value.value, .value.reason] | @tsv' <root>/<bib-dir>/provenance.jsonl
```
