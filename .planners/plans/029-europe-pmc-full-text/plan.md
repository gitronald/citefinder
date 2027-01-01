---
id: 29
slug: europe-pmc-full-text
status: done
branch: feature/029-europe-pmc-full-text
created: 2027-01-01T13:02:56-08:00
concluded: 2027-01-01T13:28:15-08:00
pr: https://github.com/gitronald/citefinder/pull/117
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
- **2027-01-01T13:13:45-08:00** — Report: answers to the six questions. Each says whether it comes from documentation or from a live request made on 2027-01-01. Counts are in `coverage.md`; the DOIs are in `sample-dois.txt`.
  - 1, lookup (live): `https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=DOI:"<doi>"&format=json&resultType=core` returns the PMCID (`pmcid`), the open-access flag (`isOpenAccess`), the license, and author-manuscript flags. Several DOIs can be joined with `OR` in one request. It found 56 of the 57 distinct works. The miss is a 1954 article the archive does hold, but without its DOI. Three DOIs came back as the same record twice.
  - 2, full text (live): `https://www.ebi.ac.uk/europepmc/webservices/rest/<PMCID>/fullTextXML` gives structured XML. The only PDF link in the record points at Europe PMC's website (`https://europepmc.org/articles/<PMCID>?pdf=render`), which answered 403 with a browser challenge, so there is no PDF for a program.
  - 2, its failure status (live): the XML address answers 500, not 404, for a work it does not serve, and the same for a PMCID that does not exist. One open-access work answered 500 and then 200 minutes later. A client could not tell "not available" from "try again", and could not cache the answer.
  - 3, what is served (live, 10 works tried): XML came back for all 5 works flagged open access, and for none of the 5 that were not: 2 author manuscripts under the US funder policy, 1 under a European funder policy, and 2 works free to read only. One more work that is free to read only, a 1993 page scan, also failed.
  - 3, coverage (live): of 30 open works with a PubMed Central or Europe PMC location, 24 (80%) are in the open-access subset. Of 30 works whose best open location is one of those two, which are the works this plan is about, only 3 (10%, 95% interval 3-26%) are.
  - 4, Europe PMC terms: no key and no contact address were needed (live). Staff posts on its developer forum give 10 requests a second and 500 a minute (2020, https://groups.google.com/a/ebi.ac.uk/g/epmc-webservices/c/MfxQ8nvIT5Q), counted per IP address (2024, https://groups.google.com/a/ebi.ac.uk/g/epmc-webservices/c/cZLnV1JhCj8). EMBL-EBI's terms say that use heavy enough to hinder others gets a user blocked (https://www.ebi.ac.uk/about/terms-of-use/).
  - 4, not verified: Europe PMC's own pages for the service, copyright, and downloads (https://europepmc.org/RestfulWebService, https://europepmc.org/Copyright, https://europepmc.org/downloads) refused an automated request and were not read. Search extracts of them say that automated bulk download is allowed only for the open-access subset and through the services. A person should read them in a browser before any client is built on this service.
  - 5, the PMCID (live): OpenAlex carries it in `ids.pmcid` for all 57 works, as a link ending in the bare number. It agreed with Europe PMC on all 56 works found there, and had the one Europe PMC missed by DOI. The lookup step is not needed.
  - 5, NCBI's service (documentation and live): the older `oa.fcgi` lookup is retired, and its files were removed in the week of 2026-08-24. Its replacement is a public store of article files (https://pmc.ncbi.nlm.nih.gov/tools/pmcaws/), with no key or login. `https://pmc-oa-opendata.s3.amazonaws.com/?list-type=2&prefix=<PMCID>.` lists a work's versions and files, and a JSON file per version gives the license, whether it is an author manuscript, and the addresses of the XML, plain text, and PDF.
  - 5, which is better: NCBI's. It holds everything Europe PMC served on the sample, adds PDFs for the open-access subset, and adds XML and text for author manuscripts outside it. For the works this plan is about that is 9 of 30 (30%, 95% interval 17-48%) against 3 of 30. Absence is an empty list with status 200, so it can be told from a failure. Manuscripts marked `TDM` may be mined and used within fair use, not redistributed freely.
  - 5, its terms: NCBI names the cloud service, OAI-PMH, E-utilities, and BioC as the only permitted ways to retrieve articles automatically (https://pmc.ncbi.nlm.nih.gov/tools/textmining/), and forbids systematic download from its website. Of the 30 works above, 25 have an `oa_locations` PDF entry that is such a website address.
  - 6, Unpaywall: not worth a separate lookup. OpenAlex says that Unpaywall runs on OpenAlex's data and code (https://blog.openalex.org/category/unpaywall). Europe PMC's records carry Unpaywall links, and for 4 of the 57 works these include a publisher PDF that the OpenAlex record lacks. Those links may be old, and were not requested. Unpaywall itself was not queried, since it asks for an email address.
  - Requests made: 5 to OpenAlex, 10 searches and 18 XML requests to Europe PMC (repeats and controls included), 1 to NCBI's ID converter, 2 to E-utilities, and about 100 small listing and metadata requests to the cloud store. No contact address was sent.
  - Change from the Method: the sample is 60 draws in two groups of 30, not about 30, because works with a publisher copy hide the answer for works without one.
- **2027-01-01T13:13:46-08:00** — Recommendation: build something smaller, on NCBI's cloud service, and do not build a Europe PMC client.
  - What: a function that takes an OpenAlex record, reads its PMCID, lists that work's files in NCBI's cloud store, and returns XML and PDF locations with their license and version, in the shape `oa_locations` returns. It makes a listing request and one small metadata request per version, both cached. It fetches no full text.
  - What it would add: a copy a program may fetch for about 3 in 10 of the works that now list only an archive page. The interval is 17-48%, and 6 of the 9 found are author manuscripts with XML and text but no PDF. A caller that needs a PDF gains 1 in 10.
  - What it cannot add: the other 7 in 10 are free to read in a browser and not offered to programs by either archive. No client changes that.
  - For its plan to settle: a third `kind` for XML; how to mark the `TDM` license; which version to prefer when a work has both a manuscript and a published one; and whether `oa_locations` should say that archive website links are for a person, not a program.
  - Why not Europe PMC: it covered less of the sample, offers programs no PDF, reports a missing work and an outage the same way, and its terms could not be read by a program.
- **2027-01-01T13:14:05-08:00** — PR opened: https://github.com/gitronald/citefinder/pull/117
- **2027-01-01T13:14:11-08:00** — Implemented: 2 commits ahead of `dev`.
- **2027-01-01T13:28:15-08:00** — Closing review: the report's counts were recomputed from the saved responses, and the checks passed (ruff, pyrefly, 1170 tests). Two statements in the report are corrected here. Neither changes a count or the recommendation.
  - Correction to "2, full text": the PDF link on Europe PMC's website is the only PDF link to Europe PMC's own copy, not the only one in a record. Some records also link to a publisher's PDF, as the answer to question 6 says.
  - Correction to "2, its failure status": the work that answered 500 and then 200 did so within a minute, not minutes later.
  - Conscious no-op: a count of 5 open-access works with XML was questioned because only 4 saved responses were found. The fifth is the first probe, PMC1790863, saved under another name.
  - Follow-up: plan 030, `pmc-cloud-locations`, builds the recommended lookup.

## Retrospective

- The answer was not the one the plan's sketch assumed. The comparison with NCBI
  in question 5, written as a side check, decided the recommendation.
- Sampling works whose best open copy is an archive page was the useful choice.
  The general sample alone gives 80% coverage and would have argued for a client
  that helps 10% of the works in question.
- Repeating a failed request beside one known to work showed that Europe PMC's
  500 means two things. One pass would have recorded an open-access work as not
  served.
- Europe PMC's own documentation could not be read by a program, so its terms
  rest on forum posts and search extracts. A person should open those pages
  first if that service is considered again.
