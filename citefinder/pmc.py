"""Full-text file addresses from NCBI's PMC Cloud Service, with caching.

PubMed Central's web pages are for a person in a browser: NCBI forbids
systematic download from its website. The PMC Cloud Service is the public
store it offers programs instead. `PmcClient.versions` asks it which versions
of an article it holds and where each one's XML, PDF, and plain text are;
`pmc_locations` gives the same versions as `OALocation` entries, to join to
what `oa_locations` returns. No full text is fetched.

Most articles whose only open copy is a PubMed Central page are not in the
store. They are free to read there and not offered to programs, and an empty
answer says so.

The two requests, both anonymous: a listing of an article's versions (XML; an
article the store lacks gives an empty list with status 200) and one small
JSON file per version. Version 1 may be missing while version 2 exists, so the
listing cannot be skipped. An empty listing is cached as `None`, like a 404.

NLM asks to be acknowledged as the source of the data.

Documentation: https://pmc.ncbi.nlm.nih.gov/tools/pmcaws/ and the store's
https://pmc-oa-opendata.s3.amazonaws.com/README.txt.
"""

from __future__ import annotations

import logging
import re
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlencode, urlsplit

import requests

from citefinder._base import (
    DEFAULT_BACKOFF_BASE,
    DEFAULT_MAX_RETRIES,
    DEFAULT_MAX_WAIT,
    DEFAULT_MIN_INTERVAL,
    DEFAULT_TIMEOUT,
    CachedJsonClient,
)
from citefinder.cache import JsonlCache, LayeredCache
from citefinder.models import OpenAlexWork, PmcMetadata
from citefinder.openalex import _VERSION_RANK, OALocation

log = logging.getLogger("citefinder")

PMC_STORE = "https://pmc-oa-opendata.s3.amazonaws.com"

# OpenAlex's display name for the archive, so joined lists name it one way.
PMC_SOURCE = "PubMed Central"

__all__ = [
    "PMC_SOURCE",
    "PMC_STORE",
    "PmcClient",
    "PmcVersion",
    "normalize_pmcid",
    "pmc_locations",
    "pmc_version",
    "pmcid_from",
]

_REST = r"(?:\.[0-9]+)?(?:[/?#].*)?"
# `[0-9]`, not `\d`, which also matches digits of other scripts. NCBI's links
# may leave `PMC` out, as OpenAlex's `ids.pmcid` does; Europe PMC's may not,
# since its `/article/MED/<number>` links hold a PubMed id.
_PMCID_RES = (
    re.compile(r"(?:PMCID:?\s*)?PMC([0-9]+)(?:\.[0-9]+)?", re.IGNORECASE),
    re.compile(
        r"(?:https?://)?(?:www\.|pmc\.)?ncbi\.nlm\.nih\.gov/(?:pmc/)?articles/"
        rf"(?:PMC)?([0-9]+){_REST}",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:https?://)?(?:www\.)?europepmc\.org/(?:pmc/)?(?:articles?|abstract)/"
        rf"(?:PMC/)?PMC([0-9]+){_REST}",
        re.IGNORECASE,
    ),
)

# `medRxiv. 2026 Dec 3:2026.12.01.26369402. Preprint. [Version 1] doi: ...`
_PREPRINT_RE = re.compile(r"(?:^|\.\s)Preprint\.(?:\s|$)")

# The preprint servers in the store, by the name that opens the citation and by
# DOI. arXiv's records carry no DOI. Cold Spring Harbor's journals share the
# `10.1101` prefix (`10.1101/gr.281473.125`), so the date is matched too. SSRN
# is left out: the store lacks its preprints, and a journal manuscript can
# carry an SSRN DOI.
_PREPRINT_SERVER_RE = re.compile(
    r"(?:arXiv|bioRxiv|chemRxiv|medRxiv|Res Sq)\.", re.IGNORECASE
)
_PREPRINT_DOI_RE = re.compile(
    r"10\.(?:48550/arxiv\.|21203/rs\.|26434/chemrxiv"
    r"|(?:1101|64898)/[0-9]{4}\.[0-9]{2}\.[0-9]{2}\.[0-9])",
    re.IGNORECASE,
)

_VERSION_PREFIX_RE = re.compile(r"PMC[0-9]+\.([0-9]+)/")


def normalize_pmcid(value: str) -> str | None:
    """The PMCID in `value` as `PMC12710897`, or `None` when it holds none.

    Takes a PMCID or a link to the article at PubMed Central or Europe PMC. A
    version suffix (`PMC12710897.2`) is dropped. A bare number is not taken:
    it could as well be a PubMed id.
    """
    text = value.strip()
    for pattern in _PMCID_RES:
        if match := pattern.fullmatch(text):
            return f"PMC{match[1]}"
    return None


def pmcid_from(work: OpenAlexWork) -> str | None:
    """The PMCID an OpenAlex record carries in `ids.pmcid`, or `None`.

    Reads a record already fetched; no request is made.
    """
    value = (work.get("ids") or {}).get("pmcid")
    return normalize_pmcid(value) if value else None


@dataclass(frozen=True)
class PmcVersion:
    """One version of an article in the store, its addresses as `https` links."""

    pmcid: str
    number: int  # the store's version number; higher is not better or newer
    # What `OALocation.version` says of it. See `_article_version`.
    version: Literal["publishedVersion", "acceptedVersion", "submittedVersion"]
    license: str | None  # as OpenAlex writes it, or `tdm`; `None` when not given
    manuscript: bool  # an author manuscript
    retracted: bool
    open_access: bool  # in PMC's Open Access Subset
    title: str | None = None
    citation: str | None = None
    doi: str | None = None
    pmid: str | None = None
    pdf_url: str | None = None
    xml_url: str | None = None
    text_url: str | None = None  # plain text extracted from the XML

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _article_version(
    record: PmcMetadata,
) -> Literal["publishedVersion", "acceptedVersion", "submittedVersion"]:
    """Which version of the article a store record holds.

    `is_manuscript` marks an accepted author manuscript. The store has no flag
    for a preprint: its `citation` says `Preprint.`, so that is read. Should
    NCBI drop the word, a preprint server's name or DOI still tells one, and a
    warning says that the wording changed. Anything else is the published
    article.
    """
    citation = record.get("citation") or ""
    if _PREPRINT_RE.search(citation):
        return "submittedVersion"
    if record.get("is_manuscript") is True:
        return "acceptedVersion"
    if _PREPRINT_SERVER_RE.match(citation) or _PREPRINT_DOI_RE.match(
        record.get("doi") or ""
    ):
        log.warning(
            "%s.%s is from a preprint server, but its citation does not say "
            "`Preprint.`: NCBI's wording may have changed",
            record["pmcid"],
            record["version"],
        )
        return "submittedVersion"
    return "publishedVersion"


def _license(code: str | None) -> str | None:
    """`CC BY-NC` as `cc-by-nc`, the way OpenAlex writes it.

    OpenAlex files CC0 under `public-domain`. `TDM`, NCBI's code for a
    manuscript that may be mined and used within fair use, has no OpenAlex
    form and becomes `tdm`.
    """
    text = "-".join((code or "").lower().split())
    return "public-domain" if text == "cc0" else text or None


def _https(url: str | None) -> str | None:
    """An `s3://bucket/key?md5=...` address as an `https` link, checksum dropped."""
    if not url:
        return None
    parts = urlsplit(url)
    if parts.scheme != "s3":
        return url
    return f"https://{parts.netloc}.s3.amazonaws.com{quote(parts.path)}"


def pmc_version(record: PmcMetadata) -> PmcVersion:
    """Project one version's metadata record. Pure, no request."""
    pmid = record.get("pmid")
    return PmcVersion(
        pmcid=record["pmcid"],
        number=record["version"],
        version=_article_version(record),
        license=_license(record.get("license_code")),
        manuscript=record.get("is_manuscript") is True,
        retracted=record.get("is_retracted") is True,
        open_access=record.get("is_pmc_openaccess") is True,
        title=record.get("title") or None,
        citation=record.get("citation") or None,
        doi=record.get("doi") or None,
        pmid=str(pmid) if pmid else None,
        pdf_url=_https(record.get("pdf_url")),
        xml_url=_https(record.get("xml_url")),
        text_url=_https(record.get("text_url")),
    )


def pmc_locations(versions: Iterable[PmcVersion]) -> list[OALocation]:
    """The PDF and XML of `versions` as `OALocation` entries, best first.

    Published before accepted before submitted, and within each, PDFs before
    XML. Versions that tie keep the order given, since NCBI says a higher
    version number does not mean a better or newer one. A retracted version is
    included: check `PmcVersion.retracted`. No request is made.
    """
    found = [
        OALocation(
            url=url,
            kind=kind,
            version=version.version,
            license=version.license,
            source=PMC_SOURCE,
        )
        for version in versions
        for kind, url in _files(version)
        if url
    ]
    found.sort(
        key=lambda entry: (_VERSION_RANK[entry.version or ""], entry.kind != "pdf")
    )
    return found


def _files(version: PmcVersion) -> list[tuple[Literal["pdf", "xml"], str | None]]:
    return [("pdf", version.pdf_url), ("xml", version.xml_url)]


def _version_numbers(content: bytes) -> list[int] | None:
    """The version numbers in a listing, in order; `None` when it has none.

    Raises `ValueError` for anything but a listing that reads in full, so a
    page that is not one is never cached as an article the store lacks.
    """
    try:
        root = ET.fromstring(content)
    except ET.ParseError as e:
        raise ValueError(f"not a PMC store listing: {e}") from None
    if root.tag.rsplit("}", 1)[-1] != "ListBucketResult":
        raise ValueError(f"not a PMC store listing: <{root.tag}>")
    numbers: list[int] = []
    for prefix in root.iterfind("{*}CommonPrefixes/{*}Prefix"):
        match = _VERSION_PREFIX_RE.fullmatch(prefix.text or "")
        if match is None:
            raise ValueError(f"unexpected PMC store prefix: {prefix.text!r}")
        numbers.append(int(match[1]))
    return sorted(numbers) or None


def _trim_metadata(record: dict[str, Any]) -> dict[str, Any]:
    """A metadata record without `media_urls`, a link per figure and supplement."""
    return {k: v for k, v in record.items() if k != "media_urls"}


class PmcClient(CachedJsonClient):
    """The PMC Cloud Service, anonymous and paced.

    No contact is sent; the store asks for none.
    """

    def __init__(
        self,
        cache: JsonlCache | LayeredCache | None = None,
        cache_path: str | Path | None = None,
        user_agent: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_base: float = DEFAULT_BACKOFF_BASE,
        max_wait: float = DEFAULT_MAX_WAIT,
        min_interval: float = DEFAULT_MIN_INTERVAL,
        *,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        clock: Callable[[], float] = time.time,
        fallback_cache: str | Path | None = None,
    ) -> None:
        super().__init__(
            cache=cache,
            cache_path=cache_path,
            mailto=None,
            user_agent=user_agent,
            timeout=timeout,
            max_retries=max_retries,
            backoff_base=backoff_base,
            max_wait=max_wait,
            min_interval=min_interval,
            sleep=sleep,
            monotonic=monotonic,
            clock=clock,
            fallback_cache=fallback_cache,
        )

    @staticmethod
    def listing_url(pmcid: str) -> str:
        """The request that lists an article's versions.

        The dot after the number matters: without it the prefix also matches
        longer ids.
        """
        params = {"list-type": "2", "prefix": f"{pmcid}.", "delimiter": "/"}
        return f"{PMC_STORE}/?{urlencode(params)}"

    @staticmethod
    def metadata_url(pmcid: str, number: int) -> str:
        """The request for one version's metadata."""
        return f"{PMC_STORE}/metadata/{pmcid}.{number}.json"

    def _decode(  # pyrefly: ignore[missing-override-decorator]  (3.11 has no `override`)
        self, response: requests.Response
    ) -> Any:
        # The listing is XML and the metadata JSON; neither's content type is
        # dependable (metadata comes as `binary/octet-stream`).
        if response.content.lstrip().startswith(b"<"):
            return _version_numbers(response.content)
        record = response.json()
        if not isinstance(record, dict) or not {"pmcid", "version"} <= record.keys():
            raise ValueError("not a PMC store metadata record")
        return record

    def versions(self, pmcid: str, *, refresh: bool = False) -> list[PmcVersion]:
        """The versions of an article the store holds, by version number.

        Empty when the store lacks the article. Takes a PMCID or a link to the
        article (see `normalize_pmcid`), and raises `ValueError` for anything
        else. One request for the listing and one per version, each cached; a
        version that is listed but whose metadata is gone is left out.
        `refresh` asks again, since an article can be added, or gain a
        version, later.
        """
        found = normalize_pmcid(pmcid)
        if found is None:
            raise ValueError(f"not a PMCID or a PubMed Central link: {pmcid!r}")
        numbers: list[int] = self._get(self.listing_url(found), refresh=refresh) or []
        records = [
            self._get(
                self.metadata_url(found, number), refresh=refresh, trim=_trim_metadata
            )
            for number in numbers
        ]
        return [pmc_version(record) for record in records if record is not None]
