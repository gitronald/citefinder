"""Tests for the ORCID check (HTTP mocked; records recorded or synthetic)."""

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
import requests
from typer.testing import CliRunner

from citefinder.cache import JsonlCache, source_for_key
from citefinder.cli import app
from citefinder.orcid import (
    ORCID_MIN_INTERVAL,
    OrcidCheck,
    OrcidClient,
    OrcidNames,
    OrcidVerdict,
    compare_names,
    record_names,
    verify_orcid,
)

runner = CliRunner()

CARBERRY = "0000-0002-1825-0097"
CARBERRY_URL = f"https://pub.orcid.org/v3.0/{CARBERRY}/personal-details"
# A well-formed iD with a valid check digit that no record holds.
MISSING = "0000-0000-0000-001X"

# ORCID's own example record (a fictional person), recorded from the public
# API and cut to the paths `record_names` reads.
CARBERRY_RECORD: dict[str, Any] = {
    "name": {
        "given-names": {"value": "Josiah"},
        "family-name": {"value": "Carberry"},
        "credit-name": None,
        "visibility": "public",
        "path": CARBERRY,
    },
    "other-names": {
        "other-name": [
            {"content": "Josiah Stinkney Carberry", "visibility": "public"},
            {"content": "J. Carberry", "visibility": "public"},
            {"content": "J. S. Carberry", "visibility": "public"},
        ]
    },
    "path": f"/{CARBERRY}/personal-details",
}


CARBERRY_NAMES = OrcidNames(
    given="Josiah",
    family="Carberry",
    other=["Josiah Stinkney Carberry", "J. Carberry", "J. S. Carberry"],
)


def record(
    given: str | None = None,
    family: str | None = None,
    credit: str | None = None,
    other: tuple[str, ...] = (),
) -> dict[str, Any]:
    """A synthetic personal-details record in the API's shape."""

    def node(value: str | None) -> dict[str, str] | None:
        return {"value": value} if value is not None else None

    return {
        "name": {
            "given-names": node(given),
            "family-name": node(family),
            "credit-name": node(credit),
        },
        "other-names": {"other-name": [{"content": o} for o in other]},
    }


@pytest.fixture
def client(tmp_path: Path) -> tuple[OrcidClient, MagicMock]:
    orcid = OrcidClient(cache=JsonlCache(tmp_path / "orcid.jsonl"), min_interval=0)
    session = MagicMock()
    orcid.session = session  # type: ignore[assignment]
    return orcid, session


# --- client -------------------------------------------------------------------


def test_client_asks_for_json_and_sends_no_contact() -> None:
    orcid = OrcidClient()
    assert orcid.session.headers["Accept"] == "application/json"
    assert orcid.mailto is None
    assert "mailto" not in str(orcid.session.headers["User-Agent"])
    assert orcid.min_interval == ORCID_MIN_INTERVAL


def test_every_form_of_an_id_shares_one_cache_entry(
    client: tuple[OrcidClient, MagicMock], mock_response
) -> None:
    orcid, session = client
    session.get.return_value = mock_response(200, CARBERRY_RECORD)
    for form in (CARBERRY, f"https://orcid.org/{CARBERRY}", CARBERRY.replace("-", "")):
        assert record_names(orcid.personal_details(form) or {}) == CARBERRY_NAMES
    assert session.get.call_count == 1
    assert session.get.call_args.args[0] == CARBERRY_URL
    assert orcid.network_calls == 1


def test_the_cached_record_is_cut_to_its_names(
    client: tuple[OrcidClient, MagicMock], mock_response
) -> None:
    orcid, session = client
    bulky = {
        **CARBERRY_RECORD,
        "biography": {"content": "A long biography.", "visibility": "public"},
        "last-modified-date": {"value": 1},
    }
    session.get.return_value = mock_response(200, bulky)
    orcid.personal_details(CARBERRY)
    assert orcid.cache is not None
    stored = orcid.cache.get(CARBERRY_URL)
    assert stored is not None
    assert stored == {
        "name": {
            "given-names": {"value": "Josiah"},
            "family-name": {"value": "Carberry"},
            "credit-name": None,
        },
        "other-names": {
            "other-name": [
                {"content": "Josiah Stinkney Carberry"},
                {"content": "J. Carberry"},
                {"content": "J. S. Carberry"},
            ]
        },
    }
    assert record_names(stored) == CARBERRY_NAMES


def test_a_private_or_malformed_record_survives_the_trim(
    client: tuple[OrcidClient, MagicMock], mock_response
) -> None:
    orcid, session = client
    session.get.return_value = mock_response(
        200, {"name": None, "other-names": {"other-name": ["not an entry"]}}
    )
    stored = orcid.personal_details(CARBERRY)
    assert stored == {"name": None, "other-names": {"other-name": []}}


def test_a_payload_that_is_not_a_record_is_an_error_and_is_not_cached(
    client: tuple[OrcidClient, MagicMock], mock_response
) -> None:
    orcid, session = client
    session.get.return_value = mock_response(200, ["not a record"])
    with pytest.raises(ValueError, match="not a record"):
        orcid.personal_details(CARBERRY)
    check = verify_orcid(CARBERRY, "Josiah Carberry", orcid)
    assert check.verdict is OrcidVerdict.ERROR
    assert session.get.call_count == 2  # asked again: nothing was cached


def test_a_cached_payload_that_is_not_a_record_is_an_error(
    client: tuple[OrcidClient, MagicMock],
) -> None:
    """A cache written before payloads were checked can hold one."""
    orcid, session = client
    assert orcid.cache is not None
    orcid.cache.put(OrcidClient.personal_details_url(CARBERRY), ["not a record"])
    check = verify_orcid(CARBERRY, "Josiah Carberry", orcid)
    assert check.verdict is OrcidVerdict.ERROR
    assert "not a record" in check.detail
    assert session.get.call_count == 0


def test_a_404_is_cached_as_none(
    client: tuple[OrcidClient, MagicMock], mock_response
) -> None:
    orcid, session = client
    session.get.return_value = mock_response(404)
    assert orcid.personal_details(MISSING) is None
    assert orcid.personal_details(MISSING) is None
    assert session.get.call_count == 1


def test_refresh_fetches_again(
    client: tuple[OrcidClient, MagicMock], mock_response
) -> None:
    orcid, session = client
    session.get.return_value = mock_response(200, CARBERRY_RECORD)
    orcid.personal_details(CARBERRY)
    orcid.personal_details(CARBERRY, refresh=True)
    assert session.get.call_count == 2


def test_a_malformed_id_makes_no_request(
    client: tuple[OrcidClient, MagicMock],
) -> None:
    orcid, session = client
    with pytest.raises(ValueError, match="not an ORCID iD"):
        orcid.personal_details("Jane Doe")
    session.get.assert_not_called()


def test_orcid_keys_route_to_their_own_source() -> None:
    assert source_for_key(CARBERRY_URL) == "orcid"


# --- names --------------------------------------------------------------------


def test_record_names_reads_the_recorded_example() -> None:
    names = record_names(CARBERRY_RECORD)
    assert names == OrcidNames(
        given="Josiah",
        family="Carberry",
        credit=None,
        other=["Josiah Stinkney Carberry", "J. Carberry", "J. S. Carberry"],
    )
    assert names.full == "Josiah Carberry"
    assert names.alternates == names.other


def test_record_names_of_a_private_record_are_blank() -> None:
    names = record_names({"name": None, "other-names": None})
    assert names == OrcidNames()
    assert names.alternates == []


def test_record_names_skips_blank_and_malformed_other_names() -> None:
    raw = record(given="Jane", family="Doe", credit="J. Doe")
    raw["other-names"]["other-name"] = [{"content": "  "}, "Jane", {"content": None}]
    raw["name"]["family-name"] = {"value": None}
    names = record_names(raw)
    assert names.family is None
    assert names.other == []
    assert names.alternates == ["J. Doe"]


@pytest.mark.parametrize(
    ("name", "rec", "verdict"),
    [
        # The same words, however the record splits them.
        ("Jane Doe", record("Jane", "Doe"), OrcidVerdict.OK),
        ("Doe, Jane", record("Jane", "Doe"), OrcidVerdict.OK),
        ("Jane Doe", record("Jane Doe", None), OrcidVerdict.OK),
        ("Wang Wei", record("Wei", "Wang"), OrcidVerdict.OK),
        ("Doe, Jane Q.", record("Jane", "Doe"), OrcidVerdict.OK),
        # A middle name or an initial on one side only.
        ("Jane Doe", record("Jane", "Quinn Doe"), OrcidVerdict.OK),
        ("Jane Q. Doe", record("Jane", "Doe"), OrcidVerdict.OK),
        ("J. Doe", record("Jane", "Doe"), OrcidVerdict.OK),
        ("Jane Doe Jr.", record("Jane", "Doe"), OrcidVerdict.OK),
        ("Jané Doe", record("Jane", "Doe"), OrcidVerdict.OK),
        # A record other name that is the name, with the family name matching.
        ("Janie Doe", record("Jane", "Doe", other=("Janie Doe",)), OrcidVerdict.OK),
        # The family name matches and the rest differs.
        ("John Doe", record("Jane", "Doe"), OrcidVerdict.NAME_PARTIAL),
        ("Jane Doe-Roe", record("Jane", "Doe"), OrcidVerdict.NAME_PARTIAL),
        # The family name sits in the record's given names.
        ("Jane Doe", record("Doe", "Smith"), OrcidVerdict.NAME_PARTIAL),
        # An alternate carries the family name: a changed name.
        (
            "Jane Doe",
            record("Jane", "Roe", other=("Jane Doe",)),
            OrcidVerdict.NAME_PARTIAL,
        ),
        # A shared word alone is not a variant of the name.
        ("Jane Doe", record("Jane", "Roe", other=("Doe",)), OrcidVerdict.NAME_PARTIAL),
        ("Maria Doe Roe", record("Ana", "Doe"), OrcidVerdict.NAME_MISMATCH),
        ("Jane Roe", record("Alex", "Jane"), OrcidVerdict.NAME_MISMATCH),
        ("Jane Doe", record("Jane", "Roe"), OrcidVerdict.NAME_MISMATCH),
        # No family name on the record.
        ("Jane Doe", record(None, None), OrcidVerdict.NAME_ABSENT),
        ("Jane Doe", record("Jane", None), OrcidVerdict.NAME_ABSENT),
        ("Jane Doe", record(None, None, credit="J. Doe"), OrcidVerdict.NAME_ABSENT),
        ("Jane Doe", record("Alex", None), OrcidVerdict.NAME_MISMATCH),
    ],
)
def test_compare_names(name: str, rec: dict[str, Any], verdict: OrcidVerdict) -> None:
    assert compare_names(name, record_names(rec))[0] is verdict


def test_compare_names_details() -> None:
    names = record_names(record("Jane", "Roe", other=("Jane Doe",)))
    assert compare_names("Jane Doe", names) == (
        OrcidVerdict.NAME_PARTIAL,
        "record: Jane Roe; also known as Jane Doe",
    )
    # The exact other name is preferred over an earlier one that matches by
    # an initial.
    names = record_names(record("Jane", "Doe", other=("J. Doe", "Janie Doe")))
    assert compare_names("Janie Doe", names) == (
        OrcidVerdict.OK,
        "record: Jane Doe; matches other name Janie Doe",
    )
    assert compare_names("Jane Doe", record_names(record())) == (
        OrcidVerdict.NAME_ABSENT,
        "the record shows no public name",
    )
    assert compare_names("Jane Doe", record_names(record("Jane"))) == (
        OrcidVerdict.NAME_ABSENT,
        "record: Jane (no family name)",
    )


# --- verify_orcid ---------------------------------------------------------------


def test_verify_a_malformed_id() -> None:
    check = verify_orcid("Jane Doe")
    assert check == OrcidCheck(
        "Jane Doe", OrcidVerdict.BAD_CHECKSUM, detail="not a well-formed ORCID iD"
    )


def test_verify_a_bad_check_digit_names_the_expected_one() -> None:
    check = verify_orcid("0000-0002-1825-0098")
    assert check.verdict is OrcidVerdict.BAD_CHECKSUM
    assert check.url == "https://orcid.org/0000-0002-1825-0098"
    assert check.detail == "check digit 8, expected 7"


def test_verify_offline_makes_no_request() -> None:
    check = verify_orcid(CARBERRY, "Josiah Carberry", offline=True)
    assert check.verdict is OrcidVerdict.OK
    assert check.names is None
    assert check.detail == "check digit only (offline)"


def test_verify_against_the_recorded_example(
    client: tuple[OrcidClient, MagicMock], mock_response
) -> None:
    orcid, session = client
    session.get.return_value = mock_response(200, CARBERRY_RECORD)
    check = verify_orcid(f"https://orcid.org/{CARBERRY}", "J. S. Carberry", orcid)
    assert check.verdict is OrcidVerdict.OK
    assert check.url == f"https://orcid.org/{CARBERRY}"
    assert check.names is not None and check.names.family == "Carberry"
    wrong = verify_orcid(CARBERRY, "Jane Doe", orcid)
    assert wrong.verdict is OrcidVerdict.NAME_MISMATCH
    assert wrong.detail == "record: Josiah Carberry"


def test_verify_without_a_name_confirms_the_record_exists(
    client: tuple[OrcidClient, MagicMock], mock_response
) -> None:
    orcid, session = client
    session.get.return_value = mock_response(200, CARBERRY_RECORD)
    for name in (None, "", " - "):
        check = verify_orcid(CARBERRY, name, orcid)
        assert check.verdict is OrcidVerdict.OK
        assert check.detail == "no name to compare"


def test_verify_a_missing_record(
    client: tuple[OrcidClient, MagicMock], mock_response
) -> None:
    orcid, session = client
    session.get.return_value = mock_response(404)
    check = verify_orcid(MISSING, "Jane Doe", orcid)
    assert check.verdict is OrcidVerdict.NOT_FOUND


def test_a_failed_request_is_an_error_verdict(
    client: tuple[OrcidClient, MagicMock],
) -> None:
    orcid, session = client
    session.get.side_effect = requests.ConnectionError("network down")
    check = verify_orcid(CARBERRY, "Josiah Carberry", orcid)
    assert check.verdict is OrcidVerdict.ERROR
    assert check.detail == "request failed: network down"


def test_verify_builds_a_client_when_none_is_given(monkeypatch) -> None:
    built: list[OrcidClient] = []

    def fake(self: OrcidClient, orcid: str, *, refresh: bool = False) -> Any:
        built.append(self)
        return CARBERRY_RECORD

    monkeypatch.setattr(OrcidClient, "personal_details", fake)
    assert verify_orcid(CARBERRY, "Josiah Carberry").verdict is OrcidVerdict.OK
    assert len(built) == 1 and built[0].cache is None


def test_check_as_dict() -> None:
    check = OrcidCheck(CARBERRY, OrcidVerdict.OK, names=OrcidNames(given="Josiah"))
    assert check.as_dict() == {
        "orcid": CARBERRY,
        "verdict": "ok",
        "url": None,
        "detail": "",
        "names": {"given": "Josiah", "family": None, "credit": None, "other": []},
    }


# --- CLI ------------------------------------------------------------------------


@pytest.fixture
def cached(tmp_path: Path) -> Path:
    """An ORCID cache holding the example record and one 404."""
    path = tmp_path / "orcid.jsonl"
    cache = JsonlCache(path)
    cache.put(CARBERRY_URL, CARBERRY_RECORD)
    cache.put(f"https://pub.orcid.org/v3.0/{MISSING}/personal-details", None)
    return path


@pytest.mark.usefixtures("config_env")
def test_cli_orcid_reads_the_cache(cached: Path) -> None:
    args = ["orcid", CARBERRY, "--name", "Josiah Carberry", "--cache", str(cached)]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    report = json.loads(result.output)
    assert report["verdict"] == "ok"
    assert report["names"]["other"][0] == "Josiah Stinkney Carberry"


@pytest.mark.usefixtures("config_env")
def test_cli_orcid_finds_land_in_the_exit_code(cached: Path) -> None:
    for args in (
        ["orcid", CARBERRY, "--name", "Jane Doe"],
        ["orcid", MISSING],
        ["orcid", "0000-0002-1825-0098"],
    ):
        result = runner.invoke(app, [*args, "--cache", str(cached)])
        assert result.exit_code == 1, result.output


@pytest.mark.usefixtures("config_env")
def test_cli_orcid_offline_writes_nothing(tmp_path: Path) -> None:
    result = runner.invoke(app, ["orcid", CARBERRY, "--offline", "--cache-dir", "c"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["detail"] == "check digit only (offline)"
    assert not (tmp_path / "c").exists()


@pytest.mark.usefixtures("config_env")
def test_cli_orcid_uses_the_cache_dir_and_pacing(tmp_path: Path, monkeypatch) -> None:
    seen: dict[str, Any] = {}

    class FakeOrcid(OrcidClient):
        def __init__(self, **kwargs: Any) -> None:
            seen.update(kwargs)
            super().__init__(**kwargs)

        def personal_details(  # pyrefly: ignore[missing-override-decorator]
            self, orcid: str, *, refresh: bool = False
        ) -> Any:
            seen["refresh"] = refresh
            raise requests.ConnectionError("offline in tests")

    monkeypatch.setattr("citefinder.cli.OrcidClient", FakeOrcid)
    args = ["orcid", CARBERRY, "--cache-dir", "c", "--min-interval", "2", "--refresh"]
    result = runner.invoke(app, args)
    assert result.exit_code == 1
    assert json.loads(result.output)["verdict"] == "error"
    assert seen["cache_path"] == tmp_path / "c" / "orcid.jsonl"
    assert seen["min_interval"] == 2.0
    assert seen["refresh"] is True
