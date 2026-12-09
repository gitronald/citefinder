"""Tests for the bib builder's corrections file: parsing, applying, and the
`override` label."""

import tomllib
from pathlib import Path

import pytest

from citefinder.build import (
    BuiltEntry,
    Label,
    Override,
    apply_overrides,
    assign_keys,
    build_entry,
    load_overrides,
    parse_overrides,
    render_bib,
)
from tests.build_fixtures import DOI, crossref_record, openalex_record


def parsed(text: str) -> list[Override]:
    return parse_overrides(tomllib.loads(text))


def corrected(*overrides: Override, openalex_only: bool = False) -> BuiltEntry:
    if openalex_only:
        entry = build_entry(DOI, None, openalex_record())
    else:
        entry = build_entry(DOI, crossref_record(), openalex_record())
    assert apply_overrides(entry, overrides) == []
    assign_keys([entry])
    return entry


# --- parsing ----------------------------------------------------------------


def test_parses_an_array_of_tables_per_doi() -> None:
    overrides = parsed(
        """
        [["10.5555/example.1"]]
        field = "year"
        value = 2020
        reason = "the print issue is dated before the period the article covers"
        was = "2021"

        [["https://doi.org/10.5555/example.1"]]
        field = "author.2"
        value = "Ruiz-Moreno, Ana"
        reason = "hyphenated on the article's first page"
        """
    )
    assert overrides == [
        Override(
            DOI,
            "year",
            "2020",
            "the print issue is dated before the period the article covers",
            "2021",
        ),
        Override(
            DOI,
            "author.2",
            "Ruiz-Moreno, Ana",
            "hyphenated on the article's first page",
        ),
    ]


def test_load_overrides_reads_a_toml_file(tmp_path: Path) -> None:
    path = tmp_path / "overrides.toml"
    path.write_text(f'[["{DOI}"]]\nfield = "volume"\nvalue = "13"\nreason = "typo"\n')
    assert load_overrides(path) == [Override(DOI, "volume", "13", "typo")]


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ('field = "year"\nvalue = "2020"', "no `reason`"),
        ('field = "year"\nvalue = "2020"\nreason = " "', "no `reason`"),
        ('field = "year"\nreason = "r"', "no `value`"),
        ('field = "editor"\nvalue = "x"\nreason = "r"', "unknown field 'editor'"),
        ('field = "author.0"\nvalue = "x"\nreason = "r"', "unknown field 'author.0'"),
        ('value = "x"\nreason = "r"', "unknown field None"),
        (
            'field = "year"\nvalue = "x"\nreason = "r"\nnote = "n"',
            "unknown key(s) note",
        ),
        ('field = "year"\nvalue = true\nreason = "r"', "`value` must be a string"),
        ('field = "year"\nvalue = "x"\nreason = "r"\nwas = 1.5', "`was` must be a"),
        (
            'field = "entry_type"\nvalue = "an article"\nreason = "r"',
            "not an entry type",
        ),
        ('field = "key"\nvalue = "doe 2020"\nreason = "r"', "not a citation key"),
        ('field = "title"\nvalue = "A {Study"\nreason = "r"', "unbalanced braces"),
    ],
)
def test_a_malformed_override_is_refused(body: str, message: str) -> None:
    with pytest.raises(ValueError, match="10.5555/example.1") as excinfo:
        parsed(f'[["{DOI}"]]\n{body}\n')
    assert message in str(excinfo.value)


def test_an_override_must_be_an_array_of_tables() -> None:
    with pytest.raises(ValueError, match=r"write each override as \[\["):
        parsed(f'["{DOI}"]\nfield = "year"\nvalue = "2020"\nreason = "r"\n')
    with pytest.raises(ValueError, match=r"write each override as \[\["):
        parsed(f'"{DOI}" = ["year"]\n')


def test_a_field_overridden_twice_is_refused() -> None:
    one = f'[["{DOI}"]]\nfield = "year"\nvalue = "2020"\nreason = "r"\n'
    with pytest.raises(ValueError, match="year: overridden twice"):
        parsed(one + one)


@pytest.mark.parametrize("spelling", [DOI.upper(), f"https://doi.org/{DOI}"])
def test_a_field_overridden_twice_under_two_spellings_of_a_doi_is_refused(
    spelling: str,
) -> None:
    """Every spelling of a DOI corrects one entry, so the second is a repeat."""
    body = 'field = "year"\nvalue = "2020"\nreason = "r"\n'
    with pytest.raises(ValueError, match="year: overridden twice"):
        parsed(f'[["{DOI}"]]\n{body}[["{spelling}"]]\n{body}')


def test_author_and_author_n_under_two_spellings_of_a_doi_are_refused() -> None:
    text = (
        f'[["{DOI}"]]\nfield = "author"\nvalue = "Doe, J."\nreason = "r"\n'
        f'[["{DOI.upper()}"]]\nfield = "author.1"\nvalue = "Doe, J."\nreason = "r"\n'
    )
    with pytest.raises(ValueError, match="override the same field"):
        parsed(text)


def test_author_and_author_n_together_are_refused() -> None:
    text = (
        f'[["{DOI}"]]\nfield = "author"\nvalue = "Doe, J."\nreason = "r"\n'
        f'[["{DOI}"]]\nfield = "author.1"\nvalue = "Doe, J."\nreason = "r"\n'
    )
    with pytest.raises(ValueError, match="override the same field"):
        parsed(text)


# --- applying ---------------------------------------------------------------


def test_an_override_replaces_the_value_and_keeps_what_it_replaced() -> None:
    """The online year kept where the print year falls before the period covered."""
    entry = corrected(Override(DOI, "year", "2020", "the article covers 2021"))
    year = entry.fields["year"]
    assert (year.value, year.label, year.source) == (
        "2020",
        Label.OVERRIDE,
        "overrides",
    )
    assert year.raw == "2021"
    assert year.reason == "the article covers 2021"
    assert entry.inferred() == []
    # The key follows the corrected year.
    assert entry.key == "doe2020study"


def test_an_overridden_field_no_longer_counts_as_inferred() -> None:
    plain = corrected(openalex_only=True)
    assert [name for name, _ in plain.inferred()] == ["entry_type", "author"]
    fixed = corrected(
        Override(DOI, "author.2", "Ruiz Moreno, Ana", "compound family name"),
        openalex_only=True,
    )
    assert [name for name, _ in fixed.inferred()] == ["entry_type"]


def test_one_author_is_corrected_by_position() -> None:
    """A family name spelled differently from the record."""
    entry = corrected(
        Override(DOI, "author.1", "Doé, Jane Q.", "accented on the title page"),
        Override(DOI, "author.2", "Ruiz-Moreno, Ana", "hyphenated in print"),
    )
    author = entry.fields["author"]
    assert author.value == "Doé, Jane Q. and Ruiz-Moreno, Ana"
    assert author.label == Label.OVERRIDE
    assert author.raw == "Doe, Jane Q. and Ruiz Moreno, Ana"
    assert author.reason == (
        "author 1: accented on the title page; author 2: hyphenated in print"
    )


def test_an_empty_value_drops_a_field_or_an_author() -> None:
    entry = corrected(
        Override(DOI, "number", "", "the journal has no issues"),
        Override(DOI, "author.1", "", "listed in error"),
    )
    assert entry.fields["number"].value is None
    assert entry.fields["number"].raw == "3"
    assert entry.value("author") == "Ruiz Moreno, Ana"
    assert "number" not in render_bib([entry])


def test_an_override_can_add_a_field_the_records_lack() -> None:
    entry = corrected(Override(DOI, "publisher", "Example Press", "from the cover"))
    publisher = entry.fields["publisher"]
    assert (publisher.value, publisher.raw) == ("Example Press", None)


def test_key_and_entry_type_can_be_overridden() -> None:
    entry = corrected(
        Override(DOI, "key", "doe2021things", "cited under this key"),
        Override(DOI, "entry_type", "inproceedings", "a proceedings paper"),
    )
    assert render_bib([entry]).startswith("@inproceedings{doe2021things,\n")


def test_an_entry_type_override_takes_the_container_with_it() -> None:
    entry = corrected(
        Override(DOI, "entry_type", "inproceedings", "a proceedings paper")
    )
    assert "journal" not in entry.fields
    booktitle = entry.fields["booktitle"]
    # The value is still the record's, so it keeps its own label and path.
    assert (booktitle.value, booktitle.label, booktitle.path) == (
        "Journal of Examples & Cases",
        Label.NORMALIZED,
        "container-title[0]",
    )
    rendered = render_bib([entry])
    assert "  booktitle = {Journal of Examples & Cases}" in rendered
    assert "journal" not in rendered


def test_a_container_an_override_set_is_left_where_it_is() -> None:
    entry = corrected(
        Override(DOI, "entry_type", "inproceedings", "a proceedings paper"),
        Override(DOI, "journal", "Examples Letters", "as printed"),
    )
    assert entry.value("journal") == "Examples Letters"
    assert "booktitle" not in entry.fields


def test_a_corrected_type_with_no_container_keeps_the_field_as_built() -> None:
    entry = corrected(Override(DOI, "entry_type", "misc", "a data set"))
    assert entry.value("journal") == "Journal of Examples & Cases"
    assert "booktitle" not in entry.fields


def test_an_author_position_past_the_list_is_refused() -> None:
    entry = build_entry(DOI, crossref_record())
    with pytest.raises(ValueError, match="names author 3, the entry has 2"):
        apply_overrides(entry, [Override(DOI, "author.3", "Poe, E.", "r")])
    entry.fields.pop("author")
    with pytest.raises(ValueError, match="names author 1, the entry has 0"):
        apply_overrides(entry, [Override(DOI, "author.1", "Poe, E.", "r")])


def test_an_override_whose_record_changed_still_applies_and_is_reported() -> None:
    entry = build_entry(DOI, crossref_record())
    warnings = apply_overrides(
        entry,
        [
            Override(DOI, "year", "2020", "r", was="2019"),
            Override(DOI, "volume", "13", "r", was="12"),
            Override(DOI, "author.2", "Ruiz-Moreno, Ana", "r", was="Ruiz, Ana"),
        ],
    )
    assert warnings == [
        f"{DOI}: the override of year was checked against '2019'; "
        "the build now gives '2021'",
        f"{DOI}: the override of author.2 was checked against 'Ruiz, Ana'; "
        "the build now gives 'Ruiz Moreno, Ana'",
    ]
    assert entry.value("year") == "2020"
    assert entry.value("author") == "Doe, Jane Q. and Ruiz-Moreno, Ana"


def test_two_entries_overridden_to_one_key_are_refused() -> None:
    entries = [build_entry(f"10.5555/example.{n}", crossref_record()) for n in "12"]
    for entry in entries:
        apply_overrides(entry, [Override(entry.doi, "key", "doe2021", "r")])
    with pytest.raises(ValueError, match="'doe2021' is set for more than one entry"):
        assign_keys(entries)


def test_a_year_override_with_a_space_still_gives_a_valid_key() -> None:
    entry = corrected(
        Override(DOI, "year", "Spring 2020", "the issue is dated by season")
    )
    assert entry.value("year") == "Spring 2020"
    assert entry.key == "doe2020study"
