# Docs

Reference notes that outlive a single release. Usage lives in the top-level
[README](../README.md); the plan record lives in [`.planners/`](../.planners/).

- [Crossref rate limits](crossref.md) — what the API advertises, what the
  polite pool changes, how `citefinder`'s default pacing compares, and how to
  stay inside the advertised rate.
- [Building a bib from cached records](build-bib.md) — where `build-bib`
  reads and writes, which source each field comes from, what the four
  provenance labels mean, how often each guess fires, and the corrections
  file.
- [OpenAlex rate limits and costs](openalex.md) — the daily credit budget that
  replaced the old per-second limit, what each kind of lookup costs, and which
  `citefinder` calls are free.
