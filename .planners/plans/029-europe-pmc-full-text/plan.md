---
id: 29
slug: europe-pmc-full-text
status: active
branch: feature/029-europe-pmc-full-text
created: 2027-01-01T13:02:56-08:00
concluded:
pr:
---

# Look into a Europe PMC route to full text

## Plan

### Problem

`oa_locations` lists the places an open copy of a work may be, read from its
OpenAlex record. For many biomedical works, the only open location it lists is
a page on PubMed Central or on Europe PMC's site. Those pages are built for a
person in a browser. An automated request for one often gets an HTML page that
is not the article, or a 403, even though the paper is free to read.

Europe PMC is a free archive of life-science papers, run by the European
Bioinformatics Institute, that mirrors PubMed Central. Beside its site it runs
a web service meant for programs. That service may be a way to reach the full
text of these works without asking the site's pages for it.

In one reference list checked through `oa_locations`, most of the works that
had open locations but gave no document listed a PubMed Central or Europe PMC
page. That count is a ceiling on what this route could add, not a measure of
it, which is why this plan investigates before anything is built.

### What this plan is

An investigation. It ends in a short report and a recommendation: build a
Europe PMC client, build something smaller, or build nothing. It adds no
client and changes no public API. A client, if recommended, gets a plan of its
own.

### Questions to answer

Each answer comes from the service's own documentation and from a small number
of live requests, and the report says which.

1. **Lookup.** Given a DOI, what does the service return? What is needed here:
   whether the work is in the archive, its archive id (a PMCID, the `PMC`
   number that names a paper in PubMed Central), and whether it is in the
   open-access subset.
2. **Full text.** In what forms can a program get the full text (structured
   XML, a PDF, or both), and for which works? Record the request for each
   form.
3. **The open-access subset.** "Free to read on the site" and "licensed for
   reuse" are different. A publisher can let the archive display a paper
   without licensing it, and the service may hand out full text only for the
   licensed subset, or for author manuscripts as well. What exactly is
   served, and what share of works that OpenAlex marks as open at PubMed
   Central does it cover?
4. **Terms of use.** Rate limits, whether a contact address or a key is asked
   for, and what the terms say about automated bulk requests and about
   keeping copies.
5. **Overlap with what citefinder already has.** Does OpenAlex already carry
   the PMCID, so the lookup step is not needed? Does the PubMed Central
   service run by the National Center for Biotechnology Information offer the
   same thing, and is one of the two the better source?
6. **Unpaywall.** OpenAlex's open-access data is built on Unpaywall's. Is
   there anything a separate Unpaywall lookup would find that the OpenAlex
   record lacks? A short answer is enough: this plan is about Europe PMC.

### Method

1. Read the service's documentation and terms, and write down the requests
   that answer questions 1 to 4, with links.
2. Build a sample of works to measure coverage (question 3): about 30 DOIs of
   published papers whose OpenAlex record lists a PubMed Central or Europe PMC
   location, drawn from public records. Keep the list in a sidecar file,
   `sample-dois.txt`.
3. Ask the lookup about each DOI in the sample, at a pace well inside the
   documented limit, and record per DOI: found or not, the PMCID, the
   open-access flag, and which full-text forms are offered. Keep the results
   in a sidecar, `coverage.md`. Request full text itself for a handful only,
   enough to see its shape.
4. Answer questions 5 and 6 from the OpenAlex records of the same sample.
5. Write the report in this plan's Log, and the recommendation with it.

### What a client would look like, if the answer is yes

A sketch, so the report has something to measure against. It is not a design.

- A module `citefinder/europepmc.py` with a client built on `CachedJsonClient`,
  like the other sources: paced, cached, and retried the same way.
- `lookup_doi(doi)` returning a record with the PMCID and the open-access
  flag, or `None` when the archive does not hold the work.
- A helper that turns that record into full-text locations in the same shape
  `oa_locations` returns, so a caller treats both lists alike. Whether a
  structured XML location fits the `kind` field, or needs a third value beside
  `pdf` and `landing`, is a question for that plan.
- No fetching of full text in citefinder. It returns where a copy is, as
  `oa_locations` does, and the caller fetches it.

### Constraints

- citefinder is public. The sample, the tests, and the report use public
  records and synthetic examples, and name no private consumer.
- No contact address is sent unless the service requires one, and then it
  comes from citefinder's own configuration, never from a person's account.
- The investigation makes a few dozen lookups and a handful of full-text
  requests. It is not a bulk download.

### Out of scope

- Building the client, which waits for the report.
- Fetching or storing full text in citefinder.
- Reading PubMed Central's or Europe PMC's HTML article pages as full text.
- Sources outside the life sciences.

### Done when

The Log holds the answers to questions 1 to 6, the coverage measured on the
sample, and a recommendation the owner can accept or reject.

## Log

- **2027-01-01T13:08:09-08:00** — Activated.
  - Branch: `feature/029-europe-pmc-full-text`
  - Base: `dev` at `f37abff`
  - Worktree: `.worktrees/029-europe-pmc-full-text`
  - PR: pending
