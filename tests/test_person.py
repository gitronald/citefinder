"""Tests for `find_person` and `citefinder person` (synthetic OpenAlex records)."""

import json
from typing import Any, ClassVar

import pytest
import requests
from typer.testing import CliRunner

from citefinder.cli import app
from citefinder.openalex import OpenAlexClient
from citefinder.person import PersonCandidate, PersonReport, find_person

runner = CliRunner()

OA = "https://openalex.org"


def profile(
    author_id: str,
    name: str,
    institutions: list[str],
    works_count: int,
    alternatives: list[str] | None = None,
    orcid: str | None = None,
) -> dict[str, Any]:
    return {
        "id": f"{OA}/{author_id}",
        "orcid": orcid,
        "display_name": name,
        "display_name_alternatives": alternatives or [name],
        "works_count": works_count,
        "last_known_institutions": [{"display_name": i} for i in institutions],
    }


def work(
    work_id: str, title: str, year: int | None, *authors: tuple[str, str]
) -> dict[str, Any]:
    return {
        "id": f"{OA}/{work_id}",
        "doi": f"https://doi.org/10.1234/{work_id.lower()}",
        "display_name": title,
        "publication_year": year,
        "authorships": [
            {"author": {"id": f"{OA}/{aid}", "display_name": name}}
            for aid, name in authors
        ],
        "primary_location": {"source": {"display_name": "Example Letters"}},
    }


SEARCH = {
    "meta": {"count": 12},
    "results": [
        profile(
            "A1",
            "Jane Doe",
            ["Example University"],
            3,
            ["Jane Doe", "J. Doe"],
            orcid="https://orcid.org/0000-0002-1825-0097",
        ),
        None,  # a null result is skipped
        profile("A2", "J. Doe", ["Example College"], 2),
        # A profile whose preferred name is someone else's.
        profile("A3", "John Roe", ["Sample Institute"], 900, ["John Roe", "Jane Doe"]),
    ],
}
JANE, RICHARD = ("A1", "Jane Doe"), ("A9", "Richard Roe")
WORKS = {
    "A1": {
        "meta": {"count": 250},
        "results": [
            work("W1", "A paper with a co-author", 2024, JANE, RICHARD),
            work("W2", "A paper alone", 2019, JANE),
            work("W3", "An undated note", None, JANE, RICHARD),
            work("W4", "An older paper", 2021, JANE, ("A8", "Ann Other")),
        ],
    },
    "A2": {
        "meta": {"count": 1},
        "results": [work("W5", "Hers", 2023, ("A2", "J Doe"))],
    },
    "A3": {
        "meta": {"count": 1},
        "results": [work("W6", "His", 2022, ("A3", "John Roe"))],
    },
}
TOPICS = {
    "A1": [{"display_name": f"Topic {n}"} for n in range(1, 8)] + [{"id": "T"}],
}


class FakeOpenAlex(OpenAlexClient):
    """Serves the synthetic records, counting each as a network call."""

    built: ClassVar[list[dict[str, Any]]] = []
    fail = False

    def __init__(self, **kwargs: Any) -> None:  # no session, no cache
        FakeOpenAlex.built.append(kwargs)
        self.cache = None
        self.network_calls = 0
        self.asked: list[str] = []

    def author_search_page(  # pyrefly: ignore[missing-override-decorator]
        self, name: str, rows: int = 25, *, refresh: bool = False
    ) -> Any:
        if FakeOpenAlex.fail:
            raise requests.ConnectionError("offline in tests")
        if not name.strip():
            return {}
        self.network_calls += 1
        self.asked.append(f"search {name} {rows}")
        return SEARCH

    def lookup_author(  # pyrefly: ignore[missing-override-decorator]
        self, author_id: str
    ) -> Any:
        self.network_calls += 1
        key = author_id.rsplit("/", 1)[-1]
        self.asked.append(f"profile {key}")
        return {"id": author_id, "topics": TOPICS.get(key, [])}

    def author_works_page(  # pyrefly: ignore[missing-override-decorator]
        self, author_id: str, rows: int = 200, page: int = 1, *, refresh: bool = False
    ) -> Any:
        self.network_calls += 1
        key = author_id.rsplit("/", 1)[-1]
        self.asked.append(f"works {key}")
        return WORKS[key]


@pytest.fixture
def client() -> FakeOpenAlex:
    FakeOpenAlex.fail = False
    return FakeOpenAlex()


def by_id(report: PersonReport) -> dict[str, PersonCandidate]:
    return {(c.id or "").rsplit("/", 1)[-1]: c for c in report.candidates}


def test_candidates_carry_what_tells_namesakes_apart(client: FakeOpenAlex) -> None:
    report = find_person(client, "Jane Doe")
    assert report.count == 12
    assert [c.display_name for c in report.candidates] == [
        "Jane Doe",
        "J. Doe",
        "John Roe",
    ]
    jane, middle, absorbed = report.candidates
    assert jane.orcid == "https://orcid.org/0000-0002-1825-0097"
    assert jane.last_known_institutions == ["Example University"]
    assert (jane.name_match, jane.display_name_match) == ("strong", "strong")
    assert (middle.name_match, middle.display_name_match) == ("weak", "weak")
    # Another spelling matches, the preferred one does not.
    assert (absorbed.name_match, absorbed.display_name_match) == ("strong", None)
    assert jane.institution_match is None
    assert report.network_calls == 7  # one search, a profile and works list each


def test_a_read_candidate_has_topics_and_recent_works(client: FakeOpenAlex) -> None:
    jane = find_person(client, "Jane Doe", recent=2).candidates[0]
    assert jane.topics == [f"Topic {n}" for n in range(1, 6)]
    assert [w["title"] for w in jane.recent] == [
        "A paper with a co-author",
        "An older paper",
    ]
    assert jane.recent[0] == {
        "title": "A paper with a co-author",
        "year": 2024,
        "venue": "Example Letters",
        "doi": "10.1234/w1",
        "id": f"{OA}/W1",
    }
    assert jane.recent_count is None  # no --since
    assert (jane.works_read, jane.works_total) == (4, 250)
    assert jane.works_cut_short


def test_since_limits_the_recent_works(client: FakeOpenAlex) -> None:
    jane = find_person(client, "Jane Doe", since=2020).candidates[0]
    assert [w["year"] for w in jane.recent] == [2024, 2021]
    assert jane.recent_count == 2


def test_shared_works_per_coauthor(client: FakeOpenAlex) -> None:
    report = find_person(client, "Jane Doe", coauthors=["R. Roe", "Nobody Else"])
    jane = report.candidates[0]
    assert [w["title"] for w in jane.shared_works["R. Roe"]] == [
        "A paper with a co-author",
        "An undated note",
    ]
    # An initial is a weak match: any R. Roe satisfies it.
    assert {w["match"] for w in jane.shared_works["R. Roe"]} == {"weak"}
    full = find_person(client, "Jane Doe", coauthors=["Richard Roe"]).candidates[0]
    assert [(w["title"], w["match"]) for w in full.shared_works["Richard Roe"]] == [
        ("A paper with a co-author", "strong"),
        ("An undated note", "strong"),
    ]
    assert jane.shared_works["Nobody Else"] == []
    # The candidate's own authorship never counts as a co-author.
    own = find_person(client, "Jane Doe", coauthors=["Jane Doe"]).candidates[0]
    assert own.shared_works["Jane Doe"] == []


def test_an_institution_hint_reads_its_matches_first(client: FakeOpenAlex) -> None:
    report = find_person(client, "Jane Doe", institution="sample  institute")
    assert [c.display_name for c in report.candidates] == [
        "John Roe",
        "Jane Doe",
        "J. Doe",
    ]
    absorbed, jane, middle = report.candidates
    assert absorbed.institution_match is True
    assert absorbed.works_read == 1
    assert jane.institution_match is False and jane.works_read is None
    assert middle.recent == [] and middle.topics == []
    assert client.asked == ["search Jane Doe 10", "profile A3", "works A3"]


@pytest.mark.parametrize(
    ("hint", "matches"),
    [
        ("Sample Institute", True),
        ("sample", True),
        ("Institute", True),
        # Whole words only: a hint is not found inside a longer word.
        ("Sam", False),
        ("ample", False),
        ("tit", False),
        # In order, and next to each other.
        ("Institute Sample", False),
    ],
)
def test_an_institution_hint_matches_whole_words(
    client: FakeOpenAlex, hint: str, matches: bool
) -> None:
    report = find_person(client, "Jane Doe", institution=hint)
    absorbed = next(c for c in report.candidates if c.display_name == "John Roe")
    assert absorbed.institution_match is matches


def test_a_blank_hint_is_no_hint(client: FakeOpenAlex) -> None:
    report = find_person(client, "Jane Doe", institution=" ")
    assert all(c.institution_match is None for c in report.candidates)


def test_max_candidates_caps_the_reads(client: FakeOpenAlex) -> None:
    report = find_person(client, "Jane Doe", max_candidates=1, rows=3)
    assert [c.works_read for c in report.candidates] == [4, None, None]
    assert client.asked[0] == "search Jane Doe 3"


def test_a_profile_without_an_id_is_listed_unread(client: FakeOpenAlex) -> None:
    candidate = PersonCandidate(None, "Jane Doe", None, [], None, None, None, None)
    from citefinder.person import _read_candidate

    _read_candidate(client, candidate, since=None, coauthors=(), recent=5, topics=5)
    assert candidate.works_read is None
    assert client.asked == []


def test_report_as_dict_marks_cut_short_works(client: FakeOpenAlex) -> None:
    data = find_person(client, "Jane Doe").as_dict()
    assert [c["works_cut_short"] for c in data["candidates"]] == [True, False, False]
    assert data["query"] == "Jane Doe"


def test_a_blank_name_finds_nothing(client: FakeOpenAlex) -> None:
    report = find_person(client, "  ")
    assert report.candidates == [] and report.count is None
    assert report.network_calls == 0


# --- CLI ------------------------------------------------------------------------


@pytest.fixture
def fake_cli(monkeypatch, config_env: None) -> type[FakeOpenAlex]:
    FakeOpenAlex.built = []
    FakeOpenAlex.fail = False
    monkeypatch.setattr("citefinder.cli.OpenAlexClient", FakeOpenAlex)
    return FakeOpenAlex


def test_cli_person_prints_the_report_and_a_summary(
    fake_cli: type[FakeOpenAlex],
) -> None:
    args = [
        "person",
        "Jane Doe",
        "--institution",
        "Example University",
        "--since",
        "2020",
        "--coauthor-of",
        "R. Roe",
        "--max-candidates",
        "0",
        "--cache-dir",
        "c",
    ]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    stdout = result.stdout
    report = json.loads(stdout)
    assert report["institution"] == "Example University"
    assert report["coauthors"] == ["R. Roe"]
    assert report["candidates"][0]["display_name"] == "Jane Doe"
    err = result.stderr
    assert "OpenAlex matched 12 profiles; 3 returned" in err
    assert "2 profile(s) outside 'Example University'" in err
    assert "1 profile(s) past --max-candidates" in err
    assert "Done: 3 profile(s), 0 read in full, 1 network call(s)." in err
    assert fake_cli.built[0]["cache_path"].name == "openalex.jsonl"


def test_cli_person_notes_works_cut_short(fake_cli: type[FakeOpenAlex]) -> None:
    result = runner.invoke(app, ["person", "Jane Doe", "--cache-dir", "c"])
    assert result.exit_code == 0, result.output
    assert "1 candidate(s) have more works than the first page read" in result.stderr


def test_cli_person_with_no_profile_exits_one(fake_cli: type[FakeOpenAlex]) -> None:
    result = runner.invoke(app, ["person", " ", "--cache-dir", "c"])
    assert result.exit_code == 1
    assert "no OpenAlex profile" in result.stderr


def test_cli_person_reports_a_failed_request(fake_cli: type[FakeOpenAlex]) -> None:
    fake_cli.fail = True
    result = runner.invoke(app, ["person", "Jane Doe", "--cache-dir", "c"])
    assert result.exit_code == 1
    assert "Error: offline in tests" in result.stderr
