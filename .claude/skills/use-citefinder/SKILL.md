---
name: use-citefinder
description: Look up DOIs, search Crossref or OpenAlex, resolve book chapters, look up books by ISBN, verify whole `.bib` files, build a `.bib` from DOIs, check ORCID iDs, find author profiles by name, match organizations to ROR or Wikidata, look up World Bank reports, and find PubMed Central full-text files with `citefinder` — a small client with a JSONL cache that remembers 404s. Use it whenever the user wants to verify a DOI, find a paper by author + title, check whether a citation is real, look up an arXiv DOI Crossref doesn't index, find a book's publisher or place from its ISBN, audit a `.bib` end-to-end, check that an ORCID iD is a person's, tell namesakes apart, tidy profile links, find an organization's ROR id, check a World Bank report, or get the PDF or XML for a PMCID — even without the words "Crossref" or "DOI". Phrases like "is this paper real?", "verify these papers", "what's the DOI for X?", "where was this book published?", "is this ORCID hers?", or "what's the ROR id for X?" should trigger it.
metadata:
  version: "1.8.0"
  pkgskills-host: "citefinder"
  pkgskills-host-version: "0.17.2a0"
  pkgskills-version: "0.9.1"
  pkgskills-mode: "local"
  pkgskills-note: "generated; install overwrites edits"
---

# use-citefinder

This file is a generated stub, not the source of truth. The instructions live
in the `citefinder` package and are printed on demand, so they always match
the installed version.

**Before following them, confirm this stub is current:**

```bash
uv run citefinder install --local --check
```

Anything other than `ok` means the installed files are out of step with the
package: run `uv run citefinder install --local`, then start a fresh context before continuing. A
`remove:` line in the check's output names a file to delete instead. An
`overwrite:` line, or a refusal from that install, concerns content this package
did not write, so ask before using `--force`.

**Load the instructions and follow them exactly:**

```bash
uv run citefinder skill use-citefinder
```

If that command is not found, `citefinder` is not installed in this
environment; install it first.
