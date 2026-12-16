"""Tests for the World Bank client and `citefinder worldbank` (HTTP mocked)."""

import copy
import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
import requests
from typer.testing import CliRunner

from citefinder.cache import JsonlCache, source_for_key, summarize_caches
from citefinder.cli import app
from citefinder.worldbank import (
    WORLDBANK_MIN_INTERVAL,
    NotCachedError,
    WbDocument,
    WorldBankClient,
    guid_from,
    parse_wds,
    wb_document,
)
from tests.wb_fixtures import (
    AUTHORED_PAGE,
    EMPTY_PAGE,
    FACETS_PAGE,
    INSTITUTIONAL_PAGE,
    SEARCH_PAGE,
)

runner = CliRunner()

GUID = "589171637156811373"
LANDING = f"http://documents.worldbank.org/curated/en/{GUID}"
DETAIL = (
    "https://documents.worldbank.org/en/publication/documents-reports/"
    f"documentdetail/{GUID}/becoming-legible-to-the-state"
)
PDF = (
    f"https://documents1.worldbank.org/curated/en/{GUID}/pdf/"
    "Becoming-Legible-to-the-State.pdf"
)


def only_record(page: dict[str, Any]) -> dict[str, Any]:
    return next(v for k, v in page["documents"].items() if k != "facets")


@pytest.fixture
def client(tmp_path: Path) -> tuple[WorldBankClient, MagicMock]:
    wb = WorldBankClient(cache=JsonlCache(tmp_path / "worldbank.jsonl"), min_interval=0)
    session = MagicMock()
    wb.session = session  # type: ignore[assignment]
    return wb, session


# --- parsing ----------------------------------------------------------------


def test_an_authored_working_paper_is_flattened() -> None:
    [doc] = parse_wds(AUTHORED_PAGE)
    assert doc.guid == GUID
    assert doc.id == "33621466"
    assert doc.title is not None and doc.title.startswith("Becoming Legible")
    assert doc.other_titles == []  # `docna` repeats the display title
    assert doc.report_number == "WPS9852"
    assert doc.date == "2021-11-17"
    assert doc.doc_type == "Policy Research Working Paper"
    assert doc.major_type == "Publications & Research"
    assert (doc.series, doc.series_number) == (
        "Policy Research working paper",
        "WPS 9852",
    )
    assert doc.authors == ["Okunogbe, Oyebola Motunrayo"]
    assert doc.dois == ["10.1596/1813-9450-9852"]  # sent as a bare string
    assert doc.owner == "Off of Sr VP Dev Econ/Chief Econ (DECVP)"
    assert doc.url == LANDING
    assert doc.pdfurl is not None and doc.pdfurl.endswith(".pdf")
    assert doc.txturl is not None and doc.txturl.endswith(".txt")
    assert (doc.volume, doc.total_volumes, doc.language) == ("1", "1", "English")
    assert doc.abstract is not None and doc.abstract.startswith("Whereas the tax")
    assert doc.keywords == ["property owner", "development research group", "pay taxes"]
    assert doc.disclosure_date == "2021-11-17"


def test_an_institutional_report_has_no_authors_and_reports_its_owner() -> None:
    [doc] = parse_wds(INSTITUTIONAL_PAGE)
    assert doc.authors == []
    assert doc.owner == "Social PM (SSIGL)"
    assert doc.series is None and doc.series_number is None
    assert doc.dois == []
    assert doc.report_number == "114036"


def test_a_search_keeps_the_rank_order_and_skips_facets() -> None:
    docs = parse_wds(SEARCH_PAGE)
    assert [d.guid for d in docs] == [
        "756681491375207702",
        "099753310062230480",  # the leading zero survives
        "387071576240590486",
    ]
    assert docs[1].authors == ["World Bank"]  # as recorded, not invented
    assert docs[1].series == "Poverty and Shared Prosperity"
    assert docs[1].series_number is None
    assert docs[2].authors == [
        "Sulla, Victor",
        "Zikhali, Precious",
        "Mahler, Daniel Gerszon",
    ]


def test_an_empty_answer_and_populated_facets() -> None:
    assert parse_wds(EMPTY_PAGE) == []
    assert FACETS_PAGE["documents"]["facets"]  # populated in the recording
    assert [d.guid for d in parse_wds(FACETS_PAGE)] == [GUID]


@pytest.mark.parametrize("page", [None, [], {}, {"documents": "x"}, {"documents": []}])
def test_odd_answers_parse_to_nothing(page: Any) -> None:
    assert parse_wds(page) == []


def test_lists_and_strings_in_place_of_numbered_objects() -> None:
    doc = wb_document(
        {
            "display_title": "  ",
            "docna": [{"docna": "First"}, "Second", "First"],
            "authors": "Doe, Jane",
            "dois": {"0": {"doi": "10.1/a; 10.1/b"}, "1": "10.1/a"},
            "colti": "Series only|",
            "docdt": "June 2019",
            "abstracts": "plain text",
            "id": 7,
            "keywd": {"keywd": " solo "},
        }
    )
    assert doc.title == "First"
    assert doc.other_titles == ["Second"]
    assert doc.authors == ["Doe, Jane"]
    assert doc.dois == ["10.1/a", "10.1/b"]
    assert (doc.series, doc.series_number) == ("Series only", None)
    assert doc.date is None
    assert doc.abstract == "plain text"
    assert doc.id == "7"
    assert doc.keywords == ["solo"]  # one entry, not numbered
    assert WbDocument().as_dict()["authors"] == []


@pytest.mark.parametrize(
    ("value", "guid"),
    [
        (GUID, GUID),
        (f"  {GUID}\n", GUID),
        (LANDING, GUID),
        (PDF, GUID),
        (f"https://documents.worldbank.org/curated/{GUID}?x=1", GUID),
        (DETAIL, GUID),
        ("https://openknowledge.worldbank.org/handle/10986/1", None),
        ("WPS9852", None),
    ],
)
def test_guid_from(value: str, guid: str | None) -> None:
    assert guid_from(value) == guid


# --- client -----------------------------------------------------------------


def test_the_client_is_anonymous_and_paced() -> None:
    wb = WorldBankClient()
    assert wb.mailto is None
    assert wb.min_interval == WORLDBANK_MIN_INTERVAL
    assert WorldBankClient(min_interval=0.25).min_interval == 0.25


def test_search_urls_are_stable_cache_keys() -> None:
    url = WorldBankClient.search_url("  poverty\n assessment ", " WPS 9852 ", 5, 20)
    assert url == (
        "https://search.worldbank.org/api/v3/wds?format=json"
        "&qterm=poverty+assessment&repnb=WPS9852&rows=5&os=20"
    )
    assert "fl=" not in url  # a field list drops `authors`
    assert source_for_key(url) == "worldbank"


def test_search_sends_the_filters_and_caches_a_trimmed_page(
    client: tuple[WorldBankClient, MagicMock], mock_response, tmp_path: Path
) -> None:
    wb, session = client
    raw = copy.deepcopy(AUTHORED_PAGE)
    only_record(raw)["subtopic"] = "bulk the client drops"
    session.get.return_value = mock_response(200, raw)
    docs = wb.search(report="WPS 9852", rows=3)
    assert session.get.call_args.args[0] == (
        "https://search.worldbank.org/api/v3/wds?format=json&repnb=WPS9852&rows=3"
    )
    assert [d.guid for d in docs] == [GUID]
    [row] = [json.loads(line) for line in (tmp_path / "worldbank.jsonl").open()]
    cached = only_record(row["value"])
    assert "subtopic" not in cached
    assert "authors" in cached
    assert row["value"]["total"] == 1
    # The same search, spaced differently, is answered from the cache.
    assert [d.guid for d in wb.search(report=" WPS9852", rows=3)] == [GUID]
    assert session.get.call_count == 1
    assert wb.cache_hits == 1


def test_an_empty_result_is_cached_like_a_404(
    client: tuple[WorldBankClient, MagicMock], mock_response, tmp_path: Path
) -> None:
    wb, session = client
    session.get.return_value = mock_response(200, EMPTY_PAGE)
    assert wb.search("zzqxqv") == []
    assert wb.search_page("zzqxqv") == {}
    assert session.get.call_count == 1
    [row] = [json.loads(line) for line in (tmp_path / "worldbank.jsonl").open()]
    assert row["value"] is None
    stats = summarize_caches([tmp_path / "worldbank.jsonl"])["worldbank"]
    assert (stats.searches, stats.misses) == (1, 1)


def test_search_needs_terms_or_a_report(client: tuple[WorldBankClient, Any]) -> None:
    wb, session = client
    with pytest.raises(ValueError, match="search terms, a report number"):
        wb.search("  ", report=" ")
    with pytest.raises(ValueError, match="rows"):
        wb.search("x", rows=0)
    session.get.assert_not_called()


def test_by_guid_and_by_url_find_the_one_document(
    client: tuple[WorldBankClient, MagicMock], mock_response, tmp_path: Path
) -> None:
    wb, session = client
    session.get.return_value = mock_response(200, AUTHORED_PAGE)
    doc = wb.by_guid(GUID)
    assert doc is not None and doc.report_number == "WPS9852"
    url = session.get.call_args.args[0]
    assert url.endswith(f"&guid={GUID}&rows=1")
    stats = summarize_caches([tmp_path / "worldbank.jsonl"])["worldbank"]
    assert stats.lookups == 1
    # The landing page and the PDF read the same guid, from the cache.
    assert wb.by_url(LANDING) == doc
    assert wb.by_url(PDF) == doc
    assert wb.by_url(DETAIL) == doc
    assert session.get.call_count == 1


def test_by_guid_returns_none_when_the_answer_is_another_document(
    client: tuple[WorldBankClient, MagicMock], mock_response
) -> None:
    wb, session = client
    session.get.return_value = mock_response(200, INSTITUTIONAL_PAGE)
    assert wb.by_guid(GUID) is None


def test_by_guid_and_by_url_refuse_what_names_no_document(
    client: tuple[WorldBankClient, MagicMock],
) -> None:
    wb, session = client
    with pytest.raises(ValueError, match="not a World Bank document guid"):
        wb.by_guid("WPS9852")
    with pytest.raises(ValueError, match="no World Bank document guid"):
        wb.by_url(GUID)  # a bare guid is not a link
    session.get.assert_not_called()


def test_offline_answers_from_the_cache_only(
    client: tuple[WorldBankClient, MagicMock], mock_response
) -> None:
    wb, session = client
    with pytest.raises(NotCachedError):
        wb.search(report="WPS9852", offline=True)
    session.get.return_value = mock_response(200, AUTHORED_PAGE)
    wb.search(report="WPS9852")
    assert [d.guid for d in wb.search(report="WPS9852", offline=True)] == [GUID]
    assert session.get.call_count == 1
    with pytest.raises(NotCachedError):
        WorldBankClient().by_guid(GUID, offline=True)  # no cache at all


def test_refresh_asks_again(
    client: tuple[WorldBankClient, MagicMock], mock_response
) -> None:
    wb, session = client
    session.get.return_value = mock_response(200, EMPTY_PAGE)
    assert wb.search(report="WPS9852") == []
    session.get.return_value = mock_response(200, AUTHORED_PAGE)
    assert [d.guid for d in wb.search(report="WPS9852", refresh=True)] == [GUID]
    assert [d.guid for d in wb.search(report="WPS9852")] == [GUID]
    assert session.get.call_count == 2


# --- CLI --------------------------------------------------------------------


@pytest.fixture
def answer(monkeypatch) -> MagicMock:
    """Every request the CLI's client sends gets `answer.return_value`."""
    get = MagicMock()

    def fake_get(self: requests.Session, url: str, **kwargs: Any) -> Any:
        return get(url, **kwargs)

    monkeypatch.setattr(requests.Session, "get", fake_get)
    return get


def cli(tmp_path: Path, *args: str) -> Any:
    cache = str(tmp_path / "wb.jsonl")
    return runner.invoke(
        app, ["worldbank", *args, "--cache", cache, "--min-interval", "0"]
    )


def test_cli_prints_a_document_as_text(
    tmp_path: Path, answer: MagicMock, mock_response
) -> None:
    answer.return_value = mock_response(200, SEARCH_PAGE)
    result = cli(tmp_path, "poverty and shared prosperity 2022", "--rows", "3")
    assert result.exit_code == 0, result.output
    assert "qterm=poverty+and+shared+prosperity+2022" in answer.call_args.args[0]
    out = result.stdout
    assert out.startswith("3 of 265 documents\n")
    assert "1. Inclusion matters : the foundation for shared prosperity" in out
    assert "   authors  none recorded" in out
    assert "   owner    Social PM (SSIGL)" in out
    assert "   type     Publication (Publications & Research; Publications)" in out
    assert "   series   Poverty and Shared Prosperity\n" in out
    assert "   doi      10.1596/978-1-4648-1893-6" in out
    assert "   authors  Sulla, Victor; Zikhali, Precious; Mahler, Daniel Gerszon" in out


def test_cli_prints_json_and_series_numbers(
    tmp_path: Path, answer: MagicMock, mock_response
) -> None:
    answer.return_value = mock_response(200, AUTHORED_PAGE)
    result = cli(tmp_path, "--report", "WPS 9852", "--json")
    assert result.exit_code == 0, result.output
    body = json.loads(result.stdout)
    assert body["query"] == {"terms": None, "report": "WPS 9852"}
    assert body["total"] == 1
    [doc] = body["documents"]
    assert doc["series_number"] == "WPS 9852"
    assert doc["authors"] == ["Okunogbe, Oyebola Motunrayo"]
    text = cli(tmp_path, "--report", "WPS9852")
    assert "   series   Policy Research working paper, no. WPS 9852" in text.stdout
    assert answer.call_count == 1  # the second run read the cache


def test_cli_guid_takes_a_link(
    tmp_path: Path, answer: MagicMock, mock_response
) -> None:
    answer.return_value = mock_response(200, AUTHORED_PAGE)
    result = cli(tmp_path, "--guid", PDF, "--json")
    assert result.exit_code == 0, result.output
    assert f"guid={GUID}" in answer.call_args.args[0]
    body = json.loads(result.stdout)
    assert body["query"] == {"guid": PDF}
    assert [d["guid"] for d in body["documents"]] == [GUID]


def test_cli_shows_volumes_of_a_multivolume_report(
    tmp_path: Path, answer: MagicMock, mock_response
) -> None:
    page = copy.deepcopy(AUTHORED_PAGE)
    only_record(page)["volnb"] = "2"
    only_record(page)["totvolnb"] = "3"
    answer.return_value = mock_response(200, page)
    result = cli(tmp_path, "--report", "WPS9852")
    assert "   volume   2 of 3" in result.stdout


def test_cli_exits_1_when_nothing_matches(
    tmp_path: Path, answer: MagicMock, mock_response
) -> None:
    answer.return_value = mock_response(200, EMPTY_PAGE)
    result = cli(tmp_path, "zzqxqv")
    assert result.exit_code == 1
    assert "no World Bank document: zzqxqv" in result.stderr
    answer.return_value = mock_response(200, INSTITUTIONAL_PAGE)
    result = cli(tmp_path, "--guid", GUID)
    assert result.exit_code == 1
    assert f"no World Bank document: {GUID}" in result.stderr


def test_cli_offline_miss_makes_no_request(tmp_path: Path, answer: MagicMock) -> None:
    result = cli(tmp_path, "--report", "WPS9852", "--offline")
    assert result.exit_code == 1
    assert "not in the cache" in result.stderr
    answer.assert_not_called()


def test_cli_reports_a_request_error(
    tmp_path: Path, answer: MagicMock, mock_response
) -> None:
    answer.return_value = mock_response(500)
    result = cli(tmp_path, "--guid", GUID)
    assert result.exit_code == 1
    assert "Error: 500 error" in result.stderr


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ((), "give TERMS, --report, or --guid"),
        (("x", "--guid", GUID), "--guid cannot be combined"),
        (("--report", "WPS1", "--guid", GUID), "--guid cannot be combined"),
        (("--guid", GUID, "--rows", "3"), "--guid cannot be combined"),
        (("--guid", "WPS9852"), "not a World Bank document guid or link"),
    ],
)
def test_cli_usage_errors(
    tmp_path: Path, answer: MagicMock, args: tuple[str, ...], message: str
) -> None:
    result = cli(tmp_path, *args)
    assert result.exit_code == 2
    assert message in result.stderr
    answer.assert_not_called()
