"""Tests for the PMC Cloud Service client and `citefinder pmc` (HTTP mocked).

Records are synthetic, in the shape the store returned on 2027-01-01.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock

import pytest
import requests
from typer.testing import CliRunner

from citefinder.cache import JsonlCache, source_for_key, summarize_caches
from citefinder.cli import app
from citefinder.models import CacheRow, OpenAlexWork, PmcMetadata, cache_drift
from citefinder.openalex import OALocation
from citefinder.pmc import (
    PMC_STORE,
    PmcClient,
    normalize_pmcid,
    pmc_locations,
    pmc_version,
    pmcid_from,
)

runner = CliRunner()

PMCID = "PMC1234567"
LISTING_URL = f"{PMC_STORE}/?list-type=2&prefix={PMCID}.&delimiter=%2F"


def record(number: int = 1, *, files: str = "pdf xml", **changes: Any) -> PmcMetadata:
    stem = f"s3://pmc-oa-opendata/{PMCID}.{number}/{PMCID}.{number}"
    out: dict[str, Any] = {
        "pmcid": PMCID,
        "version": number,
        "pmid": 7654321,
        "doi": "10.1000/xyz123",
        "mid": None,
        "title": "A Paper",
        "citation": "J Things. 2025 Dec 4;121(4):982-93. doi: 10.1000/xyz123",
        "is_pmc_openaccess": True,
        "is_manuscript": False,
        "is_historical_ocr": False,
        "is_retracted": False,
        "license_code": "CC BY-NC",
        "text_url": f"{stem}.txt?md5=0a",
    }
    out |= {f"{kind}_url": f"{stem}.{kind}?md5=0b" for kind in files.split()}
    return cast(PmcMetadata, out | changes)


def manuscript(number: int = 1, **changes: Any) -> PmcMetadata:
    fields: dict[str, Any] = {
        "files": "xml",
        "is_manuscript": True,
        "is_pmc_openaccess": False,
        "license_code": "TDM",
        "citation": "J Things. Author manuscript; Available in PMC 2026 Jan 1.",
    }
    return record(number, **(fields | changes))


def link(number: int, kind: str) -> str:
    return f"{PMC_STORE}/{PMCID}.{number}/{PMCID}.{number}.{kind}"


def listing(*numbers: int) -> bytes:
    prefixes = "".join(
        f"<CommonPrefixes><Prefix>{PMCID}.{n}/</Prefix></CommonPrefixes>"
        for n in numbers
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
        f"<Name>pmc-oa-opendata</Name><Prefix>{PMCID}.</Prefix>"
        f"<KeyCount>{len(numbers)}</KeyCount>{prefixes}</ListBucketResult>"
    ).encode()


def response(body: Any, status: int = 200) -> requests.Response:
    """A real response, so decoding and `raise_for_status` are the library's."""
    out = requests.Response()
    out.status_code = status
    out._content = body if isinstance(body, bytes) else json.dumps(body).encode()
    return out


@pytest.fixture
def client(tmp_path: Path) -> tuple[PmcClient, MagicMock]:
    pmc = PmcClient(
        cache=JsonlCache(tmp_path / "pmc.jsonl"), min_interval=0, max_retries=0
    )
    session = MagicMock()
    pmc.session = session  # type: ignore[assignment]
    return pmc, session


def asked(session: MagicMock) -> list[str]:
    return [call.args[0] for call in session.get.call_args_list]


# --- ids --------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "PMC1234567",
        " pmc1234567 ",
        "PMCID: PMC1234567",
        "PMC1234567.2",
        "https://www.ncbi.nlm.nih.gov/pmc/articles/1234567",
        "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC1234567/",
        "https://pmc.ncbi.nlm.nih.gov/articles/PMC1234567/pdf/main.pdf",
        "pmc.ncbi.nlm.nih.gov/articles/PMC1234567#sec1",
        "https://europepmc.org/articles/pmc1234567?pdf=render",
        "https://europepmc.org/article/PMC/PMC1234567",
    ],
)
def test_a_pmcid_is_read_from_an_id_or_a_link(value: str) -> None:
    assert normalize_pmcid(value) == PMCID


@pytest.mark.parametrize(
    "value",
    [
        "",
        "1234567",  # could be a PubMed id
        "PMC",
        "PMC12x",
        "10.1000/PMC1234567",
        "https://pubmed.ncbi.nlm.nih.gov/1234567",
        "https://europepmc.org/article/MED/1234567",
        "https://example.org/articles/PMC1234567",
    ],
)
def test_anything_else_holds_no_pmcid(value: str) -> None:
    assert normalize_pmcid(value) is None


def test_pmcid_from_reads_an_openalex_record() -> None:
    work: OpenAlexWork = {
        "ids": {"pmcid": "https://www.ncbi.nlm.nih.gov/pmc/articles/1234567"}
    }
    assert pmcid_from(work) == PMCID
    assert pmcid_from({"ids": {"openalex": "https://openalex.org/W1"}}) is None
    assert pmcid_from({}) is None


# --- one version ------------------------------------------------------------


def test_a_published_version_is_flattened() -> None:
    version = pmc_version(record(2))
    assert (version.pmcid, version.number) == (PMCID, 2)
    assert version.version == "publishedVersion"
    assert version.license == "cc-by-nc"
    assert (version.manuscript, version.retracted, version.open_access) == (
        False,
        False,
        True,
    )
    assert (version.doi, version.pmid) == ("10.1000/xyz123", "7654321")
    # `s3://` addresses become links, without the checksum.
    assert version.pdf_url == link(2, "pdf")
    assert version.xml_url == link(2, "xml")
    assert version.text_url == link(2, "txt")


def test_a_manuscript_is_the_accepted_version() -> None:
    version = pmc_version(manuscript())
    assert version.version == "acceptedVersion"
    assert version.manuscript
    assert version.license == "tdm"
    assert version.pdf_url is None


@pytest.mark.parametrize(
    ("citation", "expected"),
    [
        (
            "medRxiv. 2026 Dec 3:2026.12.01.1. Preprint. [Version 1] doi: 10.1101/1",
            "submittedVersion",
        ),
        ("ArXiv. 2020 Dec 8:arXiv:2012.1v2. Preprint. [Version 2]", "submittedVersion"),
        (
            "bioRxiv. 2026 Aug 28:2026.08.03.1. Originally published 2026 Aug 6. "
            "Preprint. [Version 2] doi: 10.1101/2",
            "submittedVersion",
        ),
        ("J Preprint Stud. 2026 May 15;56(6):371. doi: 10.1000/1", "publishedVersion"),
        (None, "publishedVersion"),
    ],
)
def test_a_preprint_is_told_from_its_citation(
    citation: str | None, expected: str
) -> None:
    # The store gives a preprint `is_manuscript: false` and no flag of its own.
    assert pmc_version(record(citation=citation)).version == expected


@pytest.mark.parametrize(
    ("citation", "doi"),
    [
        # By the server's name alone: the store gives arXiv records no DOI.
        ("ArXiv. 2026 Dec 17:arXiv:2612.1v1. [Version 1]", None),
        ("bioRxiv. 2026 Sep 29:2026.09.28.1. [Version 1]", None),
        ("ChemRxiv. 2020 Dec 16:10.26434/chemrxiv.1.v1. [Version 1]", None),
        ("medRxiv. 2026 Dec 3:2026.12.01.1. [Version 1]", None),
        ("Res Sq. 2026 Dec 17:rs.3.rs-1. [Version 1]", None),
        # By the DOI alone.
        (None, "10.48550/arXiv.2612.00001"),
        (None, "10.1101/2020.11.27.20239616"),
        (None, "10.64898/2026.09.28.754664"),
        (None, "10.26434/chemrxiv.14442785"),
        (None, "10.21203/rs.3.rs-132821/v1"),
    ],
)
def test_a_preprint_whose_citation_lost_the_word_is_told_by_its_server(
    caplog: pytest.LogCaptureFixture, citation: str | None, doi: str | None
) -> None:
    version = pmc_version(record(citation=citation, doi=doi))
    assert version.version == "submittedVersion"
    assert f"{PMCID}.1" in caplog.text and "Preprint." in caplog.text


@pytest.mark.parametrize(
    ("make", "citation", "doi", "expected"),
    [
        # Cold Spring Harbor's journals share bioRxiv's older DOI prefix.
        (
            record,
            "Genome Res. 2026 Dec;36(12):2431-47. doi: 10.1101/gr.281473.125",
            "10.1101/gr.281473.125",
            "publishedVersion",
        ),
        (record, "Learn Mem. 2026 Oct;33(10):1.", "10.1101/lm.1", "publishedVersion"),
        # A manuscript of a journal article can carry the DOI of its preprint.
        (
            manuscript,
            "Harv J Things. Author manuscript; Available in PMC 2026 Sep 27.",
            "10.1101/2020.11.27.20239616",
            "acceptedVersion",
        ),
        # The word is there, so nothing is amiss.
        (
            record,
            "medRxiv. 2026 Dec 3:2026.12.01.1. Preprint. [Version 1]",
            "10.64898/2026.12.01.1",
            "submittedVersion",
        ),
    ],
)
def test_the_server_check_leaves_other_records_alone(
    caplog: pytest.LogCaptureFixture,
    make: Callable[..., PmcMetadata],
    citation: str,
    doi: str,
    expected: str,
) -> None:
    assert pmc_version(make(citation=citation, doi=doi)).version == expected
    assert not caplog.records


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("CC BY", "cc-by"),
        ("CC BY-NC-ND", "cc-by-nc-nd"),
        ("CC0", "public-domain"),
        ("TDM", "tdm"),
        (None, None),
        ("", None),
    ],
)
def test_licenses_are_written_as_openalex_writes_them(
    code: str | None, expected: str | None
) -> None:
    assert pmc_version(record(license_code=code)).license == expected


def test_a_retracted_version_is_kept_and_marked() -> None:
    version = pmc_version(record(is_retracted=True))
    assert version.retracted
    assert len(pmc_locations([version])) == 2


def test_a_sparse_record_and_a_plain_link() -> None:
    version = pmc_version(
        {"pmcid": PMCID, "version": 1, "pdf_url": "https://example.org/a.pdf"}
    )
    assert version.pdf_url == "https://example.org/a.pdf"
    assert version.xml_url is None and version.pmid is None and version.title is None


# --- locations --------------------------------------------------------------


def test_locations_put_published_first_and_pdf_before_xml() -> None:
    preprint = record(1, citation="medRxiv. 2026:1. Preprint. [Version 1]")
    versions = [pmc_version(r) for r in (preprint, manuscript(2), record(3))]
    found = pmc_locations(versions)
    assert [(loc.version, loc.kind) for loc in found] == [
        ("publishedVersion", "pdf"),
        ("publishedVersion", "xml"),
        ("acceptedVersion", "xml"),
        ("submittedVersion", "pdf"),
        ("submittedVersion", "xml"),
    ]
    assert found[0] == OALocation(
        url=link(3, "pdf"),
        kind="pdf",
        version="publishedVersion",
        license="cc-by-nc",
        source="PubMed Central",
    )


def test_versions_that_tie_keep_the_order_given() -> None:
    versions = [pmc_version(record(n, files="pdf")) for n in (2, 1)]
    assert [loc.url for loc in pmc_locations(versions)] == [
        link(2, "pdf"),
        link(1, "pdf"),
    ]
    assert pmc_locations([]) == []


# --- client -----------------------------------------------------------------


def test_versions_lists_then_reads_each(client: tuple[PmcClient, MagicMock]) -> None:
    pmc, session = client
    # Version 1 is missing, and the store lists 10 before 2.
    session.get.side_effect = [
        response(listing(10, 2)),
        response(record(2)),
        response(record(10)),
    ]
    assert [v.number for v in pmc.versions(f"{PMCID}.2")] == [2, 10]
    assert asked(session) == [
        LISTING_URL,
        f"{PMC_STORE}/metadata/{PMCID}.2.json",
        f"{PMC_STORE}/metadata/{PMCID}.10.json",
    ]


def test_a_second_call_is_answered_from_the_cache(
    client: tuple[PmcClient, MagicMock],
) -> None:
    pmc, session = client
    media = ["s3://pmc-oa-opendata/PMC1234567.1/fig1.jpg?md5=0c"]
    body = dict(record()) | {"media_urls": media}
    session.get.side_effect = [response(listing(1)), response(body)]
    first = pmc.versions(PMCID)
    assert pmc.versions(PMCID) == first
    assert session.get.call_count == 2
    assert pmc.cache_hits == 2
    assert pmc.cache is not None
    assert "media_urls" not in (pmc.cache.get(pmc.metadata_url(PMCID, 1)) or {})


def test_an_absent_article_is_cached_as_none(
    client: tuple[PmcClient, MagicMock],
) -> None:
    pmc, session = client
    session.get.return_value = response(listing())
    assert pmc.versions(PMCID) == []
    assert pmc.versions(PMCID) == []
    assert session.get.call_count == 1
    assert pmc.cache is not None
    assert LISTING_URL in pmc.cache and pmc.cache.get(LISTING_URL) is None


def test_refresh_finds_an_article_added_later(
    client: tuple[PmcClient, MagicMock],
) -> None:
    pmc, session = client
    session.get.side_effect = [
        response(listing()),
        response(listing(1)),
        response(record()),
    ]
    assert pmc.versions(PMCID) == []
    assert len(pmc.versions(PMCID, refresh=True)) == 1


@pytest.mark.parametrize("status", [403, 500, 503])
def test_a_failed_request_is_not_cached(
    client: tuple[PmcClient, MagicMock], status: int
) -> None:
    pmc, session = client
    session.get.return_value = response(b"<Error/>", status)
    with pytest.raises(requests.HTTPError):
        pmc.versions(PMCID)
    assert pmc.cache is not None and len(pmc.cache) == 0


@pytest.mark.parametrize(
    "body",
    [
        b"<html><body>Sign in to this network</body></html>",
        b"<ListBucketResult><CommonPrefixes>",
        b"<ListBucketResult><CommonPrefixes><Prefix>other/</Prefix>"
        b"</CommonPrefixes></ListBucketResult>",
        b"{}",
        b"[1]",
        b"not json",
    ],
)
def test_an_answer_that_is_not_the_stores_is_not_cached(
    client: tuple[PmcClient, MagicMock], body: bytes
) -> None:
    pmc, session = client
    session.get.return_value = response(body)
    with pytest.raises(ValueError):
        pmc.versions(PMCID)
    assert pmc.cache is not None and len(pmc.cache) == 0


def test_a_listed_version_with_no_metadata_is_left_out(
    client: tuple[PmcClient, MagicMock],
) -> None:
    pmc, session = client
    session.get.side_effect = [
        response(listing(1, 2)),
        response(b"<Error/>", 404),
        response(record(2)),
    ]
    assert [v.number for v in pmc.versions(PMCID)] == [2]


def test_a_value_with_no_pmcid_makes_no_request(
    client: tuple[PmcClient, MagicMock],
) -> None:
    pmc, session = client
    with pytest.raises(ValueError, match="not a PMCID"):
        pmc.versions("7654321")
    session.get.assert_not_called()


def test_cache_rows_route_to_pmc_and_drift_reads_the_metadata(
    client: tuple[PmcClient, MagicMock],
) -> None:
    pmc, session = client
    extra = dict(record()) | {"new_key": 1}
    session.get.side_effect = [response(listing(1)), response(extra)]
    pmc.versions(PMCID)
    assert source_for_key(LISTING_URL) == "pmc"
    assert isinstance(pmc.cache, JsonlCache)
    stats = summarize_caches([pmc.cache.path])["pmc"]
    assert (stats.lookups, stats.misses) == (2, 0)
    rows = [json.loads(line) for line in pmc.cache.path.read_text().splitlines()]
    checked, paths = cache_drift(cast(list[CacheRow], rows))["pmc-metadata"]
    assert checked == 1
    assert list(paths) == ["new_key"]


# --- CLI --------------------------------------------------------------------


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch, config_env: None) -> MagicMock:
    get = MagicMock()
    monkeypatch.setattr("requests.Session.get", lambda self, *a, **k: get(*a, **k))
    return get


def test_cli_prints_each_version(served: MagicMock, tmp_path: Path) -> None:
    served.side_effect = [
        response(listing(1, 2)),
        response(manuscript()),
        response(record(2, is_retracted=True, license_code=None)),
    ]
    result = runner.invoke(app, ["pmc", PMCID, "--cache-dir", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert f"{PMCID}.1: acceptedVersion\n" in result.output
    assert f"{PMCID}.2: publishedVersion, RETRACTED\n" in result.output
    assert "license  none recorded" in result.output
    assert f"pdf      {link(2, 'pdf')}" in result.output
    assert (tmp_path / "pmc.jsonl").is_file()


def test_cli_json_takes_a_link(served: MagicMock, tmp_path: Path) -> None:
    served.side_effect = [response(listing(1)), response(record())]
    result = runner.invoke(
        app,
        [
            "pmc",
            f"https://pmc.ncbi.nlm.nih.gov/articles/{PMCID}/",
            "--json",
            "--cache-dir",
            str(tmp_path),
        ],
    )
    out = json.loads(result.output)
    assert out["pmcid"] == PMCID
    assert out["versions"][0]["text_url"] == link(1, "txt")
    assert [loc["kind"] for loc in out["locations"]] == ["pdf", "xml"]


@pytest.mark.parametrize(
    ("args", "answer", "code", "message"),
    [
        (["7654321"], None, 2, "not a PMCID"),
        ([PMCID], response(listing()), 1, "not in the PMC Cloud Service"),
        ([PMCID], response(b"", 403), 1, "Error: 403"),
        ([PMCID], response(b"<html/>"), 1, "not a PMC store listing"),
    ],
)
def test_cli_failures(
    served: MagicMock,
    tmp_path: Path,
    args: list[str],
    answer: requests.Response | None,
    code: int,
    message: str,
) -> None:
    served.return_value = answer
    result = runner.invoke(app, ["pmc", *args, "--cache-dir", str(tmp_path)])
    assert result.exit_code == code
    assert message in result.output
