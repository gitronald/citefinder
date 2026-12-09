---
id: 26
slug: data-storage-layout
status: draft
branch:
created: 2026-12-09T13:56:27-08:00
concluded:
pr:
---

# Rethink where citefinder stores caches, reports, and build files

## Plan

This plan is for thinking the storage design through before changing it. It
records what the layout is, what is wrong with it, the constraints a real
shared setup puts on it, and the directions raised so far. Nothing here is
decided unless a section says so. It ends in decisions, and the work those
call for is planned after them.

### Where things are stored today

After plan [`025-package-review-fixes`](../025-package-review-fixes/plan.md):

```
<cache_dir>/
├── openalex.jsonl              # shared caches: single lookups write here,
├── crossref.jsonl              #   `cache merge` consolidates into them,
├── openlibrary.jsonl           #   and `verify` reads them as a fallback
├── loc.jsonl
├── orcid.jsonl
├── ror.jsonl
├── wikidata.jsonl
└── <bib-dir>[-<bib-stem>]/     # one folder per bib file
    ├── .citefinder-bib         # the bib that owns the folder (plan 025)
    ├── dois.txt                # build-bib input, written by hand
    ├── overrides.toml          # build-bib corrections, written by hand
    ├── provenance.jsonl        # build-bib output
    └── <source>/
        ├── <source>.jsonl      # this verify run's own cache
        ├── results.json        # the verify report
        ├── openlibrary.jsonl   # with --books
        └── loc.jsonl           # with --books
```

Single lookups default to `~/.cache/citefinder/`. `verify` and `build-bib`
have no default root (plan 025), since their files need a place the user
chose.

The per-bib folder has held the `verify` cache and report since `verify` was
added in 0.4.0, named for the bib's stem. 0.9.1 renamed it for the bib's
parent directory, because every `refs.bib` shared one folder. The `build-bib`
files joined it later and have not been released.

### What a shared setup showed

One project was looked at: 23 bibs, each in its own directory of a git
repository, with `cache_dir` pointing through a symlink at a folder on a
synced drive that several people use.

- Each bib folder holds a cache and a `results.json` per source, and files
  the project writes there itself beside the report. The folder is used as
  the bib's report directory, not only as a cache.
- The per-bib caches together hold more rows than the shared file (1,635
  against 1,319 for OpenAlex, 1,767 against 1,461 for Crossref): most rows
  are stored twice.
- No `build-bib` file exists there, or in any other project that could be
  searched. Those files can move at no migration cost.
- Every bib directory has its own name, so the folder names do not collide.

### Constraints

1. **Per-bib files stay under the cache root** (decided). The reports and
   build files are not committed with each bib. A cache root reached through
   a symlink is how several people share them. A design that puts them beside
   the bib by default is out.
2. **A synced drive does not merge file contents.** Two machines that append
   to one file leave the drive two versions; one wins, or a conflicted copy
   appears. Any file two people can write in the same window is exposed.
3. **A per-run cache is what keeps `verify` off the shared files** (decided:
   keep it). If every run appended to `<cache_dir>/<source>.jsonl`, every
   run by anyone would touch the same large file, and each small run would
   upload all of it again. The duplication above is the price.
4. **Reports are the part with value.** A cached response can be fetched
   again. A report, an override, and a DOI list cannot.
5. **Existing folders are in use.** A change to where `results.json` lives,
   or to how a folder is named, needs a way to move what is there.

### Issues

**A. Two bibs can resolve to one folder.** The folder is named for the bib's
parent directory alone, so `a/paper/refs.bib` and `b/paper/refs.bib` share
`<root>/paper/`. Plan 025 added `.citefinder-bib` to refuse the second bib.
The marker records an absolute path, which is wrong on a shared folder: each
person's path differs, so the check does nothing for a collaborator, and a
home-directory path lands on the shared drive.

**B. Two people on one bib write the same files.** The per-bib split makes it
rare and does not prevent it: both append to `<bib>/<source>/<source>.jsonl`
and both rewrite `results.json`. For the cache nothing is lost when the
conflicted copy keeps a `.jsonl` name, since `cache merge` reads every
`.jsonl` under the root and files rows by the host in the key. Until then one
person's fetches are invisible to the other. For the report, the last sync
wins.

**C. The shared files have the same exposure.** Single lookups by two people
append to the same `<cache_dir>/<source>.jsonl`, and `cache merge` replaces
those files whole.

**D. The folder mixes three kinds of file.** A response cache, generated
reports, and hand-written inputs sit together under a directory called a
cache. `cache stats` and `cache merge` had to learn to skip
`provenance.jsonl` (plan 025).

**E. Rows are stored twice** until a merge, and a run's fetches reach other
bibs only after one.

**F. The source name `loc` is opaque** in a file listing. It is the Library
of Congress's own abbreviation, and it is also the config section, the env
prefix, the `--no-loc` flag, and the `source` value on book fields, released
in 0.13.0. Parked: no rename unless this plan takes it up.

### Directions

Each is an idea to weigh, not a commitment.

1. **One cache file per machine.** Each machine appends only to its own file
   and every reader replays all of them:

   ```
   <bib>/<source>/<source>.a1b2.jsonl    # written only by machine a1b2
   <bib>/<source>/<source>.c3d4.jsonl    # written only by machine c3d4
   ```

   No two machines write the same cache file, so the drive has nothing to
   reconcile, and each person sees the other's fetches once they sync, with
   no merge. The same split works for the shared files (issue C). The tag
   would be a short random id made once per machine and kept in the user's
   own state, never a user name or host name. Open: where the id lives, what
   replaying several files costs at CLI start (the cache is read into memory
   on every call), whether `cache merge` folds the files back into one, and
   what an existing un-tagged file is treated as.

2. **Name the folder so it cannot collide** (issue A). Options: record the
   owner as a path relative to the project config that set `cache_dir`, the
   same for every collaborator (no marker when the root came from a flag or
   the environment); name the folder by the bib's path relative to that
   project root (`a/paper/` in place of `paper/`), which needs every
   existing folder moved; or let the user name the folder (a flag or a config
   key). Removing the marker and documenting the limit is the fourth.

3. **Make a report say when it was made** (issue B). `results.json` records
   the bib and the source and no time. A generated time, and perhaps a hash
   of the bib it read, lets a reader tell a stale report from a current one.
   Two simultaneous runs still leave one report.

4. **Separate the kinds of file inside the bib folder** (issue D), for
   example the caches under one subdirectory, so the maintenance commands can
   tell a cache by where it is and not by its name.

5. **A report directory apart from the cache root.** A config key that sends
   reports and build files somewhere other than the caches, for a project
   that wants the reports shared and the caches local, or the reverse. This
   is the earlier beside-the-bib idea made optional. Constraint 1 rules it
   out as the default.

6. **Rename `loc`** (issue F) to `library-of-congress`, with the old file,
   section, env names, and flag still read. Parked.

### What this plan produces

- A decision on each issue A to E: the direction taken, or that it is left
  as it is, with the reason.
- For each direction taken: what moves, how existing folders get there, and
  what is breaking for a user of a released version.
- Measurements where a direction rests on one: the cost of replaying several
  cache files at start, on a cache root of real size.
- The plans, or the subplans of this one, that carry the work.

### Out of scope

- Changing the cache's row format or its append-only log.
- A cache backend other than JSONL files.
- Locking across machines. A synced drive gives no lock to build on.
