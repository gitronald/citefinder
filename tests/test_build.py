"""Tests for citefinder.build: the field mapping from Crossref and OpenAlex
records to a bib entry, and the provenance label on every built field."""

from typing import cast

from bibtexparser.middlewares.names import split_multiple_persons_names

from citefinder.bib import parse_entries
from citefinder.build import (
    BuiltEntry,
    BuiltField,
    Label,
    assign_keys,
    build_entry,
    entry_key,
    render_bib,
    split_name,
)
from citefinder.models import CrossrefWork, OpenAlexWork
from tests.build_fixtures import DOI, crossref_record, openalex_record


def built(
    record: CrossrefWork | None,
    doi: str = DOI,
    openalex: OpenAlexWork | None = None,
) -> BuiltEntry:
    entry = build_entry(doi, record, openalex)
    assign_keys([entry])
    return entry


# --- the worked example -----------------------------------------------------


def test_builds_the_worked_example_from_crossref() -> None:
    assert render_bib([built(crossref_record())]) == (
        "@article{doe2021study,\n"
        "  author = {Doe, Jane Q. and Ruiz Moreno, Ana},\n"
        "  title = {{A Study of Things: What We Found}},\n"
        "  year = {2021},\n"
        "  journal = {Journal of Examples & Cases},\n"
        "  volume = {12},\n"
        "  number = {3},\n"
        "  pages = {101--120},\n"
        "  doi = {10.5555/example.1}\n"
        "}\n"
    )


def test_a_built_bib_parses_back_to_the_same_fields() -> None:
    entries = parse_entries(render_bib([built(crossref_record())]))
    assert len(entries) == 1
    assert entries[0].key == "doe2021study"
    assert entries[0].etype == "article"
    assert entries[0].fields["author"] == "Doe, Jane Q. and Ruiz Moreno, Ana"
    assert entries[0].fields["pages"] == "101--120"


def test_every_field_of_the_example_carries_its_label_and_path() -> None:
    fields = built(crossref_record()).fields
    seen = {name: (f.label, f.source, f.path) for name, f in fields.items()}
    assert seen == {
        "key": (Label.NORMALIZED, None, None),
        "entry_type": (Label.NORMALIZED, "crossref", "type"),
        "author": (Label.COPIED, "crossref", "author"),
        "title": (Label.NORMALIZED, "crossref", "title[0] + subtitle[0]"),
        "year": (Label.INFERRED, "crossref", "published-print.date-parts[0][0]"),
        "journal": (Label.NORMALIZED, "crossref", "container-title[0]"),
        "volume": (Label.COPIED, "crossref", "volume"),
        "number": (Label.COPIED, "crossref", "issue"),
        "pages": (Label.NORMALIZED, "crossref", "page"),
        "doi": (Label.COPIED, "crossref", "DOI"),
    }


# --- title ------------------------------------------------------------------


def test_title_and_subtitle_are_joined() -> None:
    title = built(crossref_record()).fields["title"]
    assert title.value == "A Study of Things: What We Found"
    assert title.label == Label.NORMALIZED
    assert title.raw == ["A Study of Things", "What We Found"]


def test_title_without_a_subtitle_is_copied() -> None:
    record = crossref_record()
    del record["subtitle"]
    title = built(record).fields["title"]
    assert (title.value, title.label, title.raw) == (
        "A Study of Things",
        Label.COPIED,
        None,
    )


def test_subtitle_already_in_the_title_is_not_joined_twice() -> None:
    record = crossref_record()
    record["title"] = ["A Study of Things: What We Found"]
    assert built(record).value("title") == "A Study of Things: What We Found"


def test_title_entities_and_whitespace_are_normalized() -> None:
    record = crossref_record()
    record["title"] = ["Cats &amp;  Dogs\n at Home"]
    del record["subtitle"]
    title = built(record).fields["title"]
    assert title.value == "Cats & Dogs at Home"
    assert title.label == Label.NORMALIZED
    assert title.raw == "Cats &amp;  Dogs\n at Home"


def test_title_in_capitals_is_restored_and_flagged() -> None:
    record = crossref_record()
    record["title"] = ["A STUDY OF THINGS IN THE FIELD: WHAT WE FOUND"]
    del record["subtitle"]
    title = built(record).fields["title"]
    assert title.value == "A Study of Things in the Field: What We Found"
    assert title.label == Label.INFERRED
    assert title.raw == "A STUDY OF THINGS IN THE FIELD: WHAT WE FOUND"
    assert "capitals" in title.reason


def test_a_title_with_one_acronym_is_not_taken_for_capitals() -> None:
    record = crossref_record()
    record["title"] = ["DNA"]
    del record["subtitle"]
    assert built(record).fields["title"].label == Label.COPIED


def test_a_caseless_script_is_not_taken_for_capitals() -> None:
    record = crossref_record()
    record["title"] = ["事物的研究 我们的发现"]
    del record["subtitle"]
    assert built(record).fields["title"].label == Label.COPIED


def test_unbalanced_braces_are_dropped_from_a_value() -> None:
    record = crossref_record()
    record["title"] = ["A Study of {Things"]
    del record["subtitle"]
    title = built(record).fields["title"]
    assert title.value == "A Study of Things"
    assert title.label == Label.NORMALIZED


def test_inline_markup_is_removed_from_a_title_as_a_normalization() -> None:
    record = crossref_record()
    record["title"] = [
        "Control of an Annual (<i>Examplea  rugosa</i>) with F<sub>1</sub>"
    ]
    del record["subtitle"]
    title = built(record).fields["title"]
    assert title.value == "Control of an Annual (Examplea rugosa) with F1"
    # Cleaning, not a guess: the title is not listed among the inferred fields.
    assert title.label == Label.NORMALIZED
    assert title.raw == record["title"][0]
    assert title.reason == "markup removed from the title: <i>, <sub>"


def test_a_comparison_in_a_title_is_not_taken_for_markup() -> None:
    record = crossref_record()
    record["title"] = ["When p &lt; 0.05 and n > 30"]
    del record["subtitle"]
    title = built(record).fields["title"]
    assert (title.value, title.label) == ("When p < 0.05 and n > 30", Label.NORMALIZED)


def test_a_span_the_title_never_closes_is_left_in_and_flagged() -> None:
    record = crossref_record()
    record["title"] = ["When p<n: estimation for n>p"]
    del record["subtitle"]
    title = built(record).fields["title"]
    assert title.value == "When p<n: estimation for n>p"
    # Whether the span is markup is the guess, so the field is listed for a check.
    assert title.label == Label.INFERRED
    assert title.reason == (
        "<n: estimation for n> left in the title: never closed, so it may not be markup"
    )


def test_a_closed_tag_is_removed_beside_a_span_that_is_not_one() -> None:
    record = crossref_record()
    record["title"] = ["<i>Examplea</i> counts when a<b and c>d"]
    del record["subtitle"]
    title = built(record).fields["title"]
    assert title.value == "Examplea counts when a<b and c>d"
    assert title.label == Label.INFERRED
    assert title.raw == record["title"][0]
    assert title.reason == (
        "markup removed from the title: <i>; "
        "<b and c> left in the title: never closed, so it may not be markup"
    )


def test_a_tag_that_closes_itself_is_removed() -> None:
    record = crossref_record()
    record["title"] = ["A Study<br/> of Things"]
    del record["subtitle"]
    title = built(record).fields["title"]
    assert (title.value, title.label) == ("A Study of Things", Label.NORMALIZED)
    assert title.reason == "markup removed from the title: <br/>"


def test_markup_and_capitals_give_both_reasons() -> None:
    record = openalex_record()
    record["title"] = "A STUDY OF <i>THINGS</i>"
    title = built(None, openalex=record).fields["title"]
    assert title.value == "A Study of Things"
    # The restored case is the guess; the reason keeps both changes.
    assert title.label == Label.INFERRED
    assert title.reason == (
        "markup removed from the title: <i>; title in capitals, case restored"
    )


def test_a_record_without_a_title_builds_no_title() -> None:
    record = crossref_record()
    record["title"] = []
    assert "title" not in built(record).fields


# --- authors ----------------------------------------------------------------


def test_authors_are_family_then_given() -> None:
    author = built(crossref_record()).fields["author"]
    assert author.value == "Doe, Jane Q. and Ruiz Moreno, Ana"
    assert author.label == Label.COPIED


def test_an_organisation_author_is_braced_whole() -> None:
    record = crossref_record()
    record["author"] = [{"name": "Example Working Group"}, {"family": "Doe"}]
    assert built(record).value("author") == "{Example Working Group} and Doe"


def test_a_family_name_holding_the_word_and_is_braced() -> None:
    record = crossref_record()
    record["author"] = [{"family": "Smith and Jones", "given": "A."}, {"family": "Doe"}]
    entry = built(record)
    assert entry.value("author") == "{Smith and Jones}, A. and Doe"
    # The field parses back as the two authors it was built from.
    (parsed,) = parse_entries(render_bib([entry]))
    assert split_multiple_persons_names(parsed.fields["author"]) == [
        "{Smith and Jones}, A.",
        "Doe",
    ]


def test_a_suffix_goes_between_family_and_given() -> None:
    record = crossref_record()
    record["author"] = [{"family": "Doe", "given": "John", "suffix": "Jr."}]
    assert built(record).value("author") == "Doe, Jr., John"


def test_an_author_with_only_a_given_name_is_braced() -> None:
    record = crossref_record()
    record["author"] = [{"given": "Aristotle"}]
    assert built(record).value("author") == "{Aristotle}"


def test_author_whitespace_is_normalized_and_the_raw_parts_kept() -> None:
    record = crossref_record()
    record["author"] = [{"family": "Doe ", "given": "Jane  Q."}]
    author = built(record).fields["author"]
    assert author.value == "Doe, Jane Q."
    assert author.label == Label.NORMALIZED
    assert author.raw == [{"family": "Doe ", "given": "Jane  Q."}]


def test_a_record_without_authors_builds_no_author() -> None:
    record = crossref_record()
    record["author"] = [{}]
    assert "author" not in built(record).fields


# --- year -------------------------------------------------------------------


def test_print_year_is_chosen_over_the_online_year_and_flagged() -> None:
    year = built(crossref_record()).fields["year"]
    assert year.value == "2021"
    assert year.label == Label.INFERRED
    assert year.raw == {"published-print": 2021, "issued": 2020}
    assert year.reason == "published-print 2021 chosen over issued 2020"


def test_a_year_every_date_agrees_on_is_copied() -> None:
    record = crossref_record()
    record["issued"] = {"date-parts": [[2021, 1]]}
    year = built(record).fields["year"]
    assert (year.value, year.label) == ("2021", Label.COPIED)
    assert year.path == "published-print.date-parts[0][0]"


def test_issued_gives_the_year_when_there_is_no_print_date() -> None:
    record = crossref_record()
    del record["published-print"]
    year = built(record).fields["year"]
    assert (year.value, year.label) == ("2020", Label.COPIED)
    assert year.path == "issued.date-parts[0][0]"


def test_an_undated_issued_block_is_skipped() -> None:
    record = crossref_record()
    del record["published-print"]
    record["issued"] = {"date-parts": [[None]]}
    record["published-online"] = {"date-parts": [[2019, 5]]}
    year = built(record).fields["year"]
    assert (year.value, year.path) == ("2019", "published-online.date-parts[0][0]")


def test_a_year_from_the_deposit_date_alone_is_flagged() -> None:
    record = crossref_record()
    del record["published-print"]
    del record["issued"]
    record["created"] = {"date-parts": [[2018, 2, 1]]}
    year = built(record).fields["year"]
    assert (year.value, year.label) == ("2018", Label.INFERRED)
    assert "deposit date" in year.reason


def test_a_record_without_any_date_builds_no_year() -> None:
    record = crossref_record()
    del record["published-print"]
    del record["issued"]
    assert "year" not in built(record).fields


# --- journal, volume, number, pages -----------------------------------------


def test_journal_entities_are_unescaped() -> None:
    journal = built(crossref_record()).fields["journal"]
    assert journal.value == "Journal of Examples & Cases"
    assert journal.label == Label.NORMALIZED
    assert journal.raw == "Journal of Examples &amp; Cases"


def test_an_issue_label_that_is_a_date_is_dropped() -> None:
    for label in ("March 2021", "Summer", "2021-03", "03/2021", "2021"):
        record = crossref_record()
        record["issue"] = label
        number = built(record).fields["number"]
        assert number.value is None, label
        assert number.label == Label.INFERRED
        assert number.raw == label
        assert "reads as a date" in number.reason
        assert "number" not in render_bib([built(record)])


def test_an_issue_label_that_is_not_a_date_is_kept() -> None:
    for label in ("3", "1-2", "CSCW3", "S1", "2019"):
        record = crossref_record()
        record["issue"] = label
        number = built(record).fields["number"]
        assert (number.value, number.label) == (label, Label.COPIED), label


def test_a_single_page_is_copied() -> None:
    record = crossref_record()
    record["page"] = "e0123456"
    pages = built(record).fields["pages"]
    assert (pages.value, pages.label) == ("e0123456", Label.COPIED)


def test_an_en_dash_page_range_is_normalized() -> None:
    record = crossref_record()
    record["page"] = "101 – 120"
    assert built(record).value("pages") == "101--120"


def test_absent_volume_number_and_pages_build_nothing() -> None:
    record = crossref_record()
    del record["volume"]
    del record["issue"]
    record["page"] = " "
    fields = built(record).fields
    assert not {"volume", "number", "pages"} & set(fields)


# --- entry type, container, publisher ---------------------------------------


def test_a_chapter_puts_its_container_in_booktitle_with_a_publisher() -> None:
    record = crossref_record()
    record["type"] = "book-chapter"
    record["container-title"] = ["A Handbook of Things"]
    record["publisher"] = "Example Press"
    entry = built(record)
    assert entry.etype == "incollection"
    assert entry.value("booktitle") == "A Handbook of Things"
    assert entry.value("publisher") == "Example Press"
    assert "journal" not in entry.fields


def test_a_book_keeps_its_publisher_and_no_container() -> None:
    record = crossref_record()
    record["type"] = "monograph"
    record["container-title"] = ["A Series of Things"]
    record["publisher"] = "Example Press"
    entry = built(record)
    assert entry.etype == "book"
    assert entry.value("publisher") == "Example Press"
    assert not {"journal", "booktitle"} & set(entry.fields)


def test_an_article_names_no_publisher() -> None:
    record = crossref_record()
    record["publisher"] = "Example Press"
    assert "publisher" not in built(record).fields


def test_a_type_with_no_bibtex_counterpart_is_flagged() -> None:
    record = crossref_record()
    record["type"] = "posted-content"
    etype = built(record).fields["entry_type"]
    assert (etype.value, etype.label, etype.raw) == (
        "misc",
        Label.INFERRED,
        "posted-content",
    )


# --- doi --------------------------------------------------------------------


def test_the_doi_takes_the_records_spelling() -> None:
    doi = built(crossref_record(), doi="10.5555/EXAMPLE.1").fields["doi"]
    assert (doi.value, doi.label) == ("10.5555/example.1", Label.COPIED)


def test_the_doi_looked_up_is_kept_over_another_versions() -> None:
    """A lookup of version 2 can return a record carrying version 1's DOI."""
    doi = built(crossref_record(), doi="10.5555/example.1.v2").fields["doi"]
    assert doi.value == "10.5555/example.1.v2"
    assert doi.label == Label.INFERRED
    assert doi.source == "doi"
    assert doi.raw == "10.5555/example.1"


# --- OpenAlex as the fallback -----------------------------------------------


def test_both_records_build_the_crossref_entry() -> None:
    both = built(crossref_record(), openalex=openalex_record())
    assert render_bib([both]) == render_bib([built(crossref_record())])


def test_an_inferred_crossref_field_keeps_what_openalex_gave() -> None:
    fields = built(crossref_record(), openalex=openalex_record()).fields
    assert fields["year"].other == 2020
    # A copied field needs no second opinion.
    assert fields["author"].other is None


def test_openalex_alone_builds_the_entry_with_its_guesses_flagged() -> None:
    entry = built(None, openalex=openalex_record())
    assert render_bib([entry]) == (
        "@article{doe2020study,\n"
        "  author = {Doe, Jane Q. and Moreno, Ana Ruiz},\n"
        "  title = {{A Study of Things: What We Found}},\n"
        "  year = {2020},\n"
        "  journal = {Journal of Examples & Cases},\n"
        "  volume = {12},\n"
        "  number = {3},\n"
        "  pages = {101--120},\n"
        "  doi = {10.5555/example.1}\n"
        "}\n"
    )
    seen = {name: (f.label, f.path) for name, f in entry.fields.items()}
    assert seen == {
        "key": (Label.NORMALIZED, None),
        "entry_type": (Label.INFERRED, "type"),
        "author": (Label.INFERRED, "authorships"),
        "title": (Label.COPIED, "title"),
        "year": (Label.COPIED, "publication_year"),
        "journal": (Label.COPIED, "primary_location.source.display_name"),
        "volume": (Label.COPIED, "biblio.volume"),
        "number": (Label.COPIED, "biblio.issue"),
        "pages": (Label.NORMALIZED, "biblio.first_page + biblio.last_page"),
        "doi": (Label.NORMALIZED, "doi"),
    }
    assert {f.source for name, f in entry.fields.items() if name != "key"} == {
        "openalex"
    }


def test_a_compound_family_name_from_openalex_is_flagged_as_inferred() -> None:
    author = built(None, openalex=openalex_record()).fields["author"]
    assert author.label == Label.INFERRED
    # The rule takes the last word; the family name is `Ruiz Moreno`.
    assert author.value == "Doe, Jane Q. and Moreno, Ana Ruiz"
    assert author.reason == (
        "family and given names split from OpenAlex name strings; "
        "check Jane Q. Doe, Ana Ruiz Moreno"
    )
    assert author.raw == [
        {"raw_author_name": "Jane Q. Doe", "display_name": "Jane Q. Doe"},
        {"raw_author_name": "Ana Ruiz Moreno", "display_name": "Ana Ruiz‐Moreno"},
    ]


def test_a_two_word_name_is_inferred_but_not_singled_out() -> None:
    record = openalex_record()
    record["authorships"] = [{"raw_author_name": "Jane Doe"}]
    author = built(None, openalex=record).fields["author"]
    assert (author.value, author.label) == ("Doe, Jane", Label.INFERRED)
    assert "check" not in author.reason


def test_a_byline_holding_the_word_and_is_braced_whole_and_named() -> None:
    record = openalex_record()
    record["authorships"] = [
        {"raw_author_name": "Jane Doe and John Roe"},
        {"raw_author_name": "Ann Poe"},
    ]
    author = built(None, openalex=record).fields["author"]
    # Unbraced, the first name would read as two authors and move the second.
    assert author.value == "{Jane Doe and John Roe} and Poe, Ann"
    assert split_multiple_persons_names(author.value or "") == [
        "{Jane Doe and John Roe}",
        "Poe, Ann",
    ]
    assert author.reason.endswith("check Jane Doe and John Roe")


def test_a_long_author_list_names_five_to_check_and_counts_the_rest() -> None:
    record = openalex_record()
    record["authorships"] = [{"raw_author_name": f"Jane Q{n} Doe"} for n in range(8)]
    reason = built(None, openalex=record).fields["author"].reason
    assert reason.endswith("Jane Q4 Doe and 3 more")


def test_a_profile_name_stands_in_for_a_missing_byline_with_ascii_hyphens() -> None:
    record = openalex_record()
    record["authorships"] = [
        {"author": {"display_name": "Ana Ruiz‐Moreno"}},
        {"author": {}},
    ]
    assert built(None, openalex=record).value("author") == "Ruiz-Moreno, Ana"


def test_split_name_follows_bibtex_rules() -> None:
    assert split_name("Arnout van de Rijt") == "van de Rijt, Arnout"
    assert split_name("Doe, Jane") == "Doe, Jane"
    assert split_name("Doe, Jr., Jane") == "Doe, Jr., Jane"
    assert split_name("Aristotle") == "Aristotle"
    # Too many commas to split: kept whole, in braces.
    assert split_name("A, B, C, D") == "{A, B, C, D}"


def test_authors_come_from_openalex_when_crossref_has_none() -> None:
    record = crossref_record()
    del record["author"]
    author = built(record, openalex=openalex_record()).fields["author"]
    assert (author.source, author.label) == ("openalex", Label.INFERRED)


def test_pages_come_from_openalex_when_crossref_has_none() -> None:
    record = crossref_record()
    del record["page"]
    pages = built(record, openalex=openalex_record()).fields["pages"]
    assert (pages.value, pages.source) == ("101--120", "openalex")


def test_a_first_page_alone_is_the_pages() -> None:
    for last in (None, "101", ""):
        record = openalex_record()
        record["biblio"] = {"first_page": "101", "last_page": last}
        pages = built(None, openalex=record).fields["pages"]
        assert (pages.value, pages.label) == ("101", Label.COPIED)
    record = openalex_record()
    record["biblio"] = {"first_page": None, "last_page": "120"}
    assert "pages" not in built(None, openalex=record).fields


def test_journal_is_taken_from_the_doi_prefix_when_crossref_has_no_record() -> None:
    doi = "10.48550/arXiv.2401.00001"
    record = openalex_record()
    record["doi"] = f"https://doi.org/{doi}"
    record["type"] = "preprint"
    record["primary_location"] = {
        "source": {"display_name": "arXiv (Example University)"}
    }
    entry = built(None, doi=doi, openalex=record)
    journal = entry.fields["journal"]
    assert entry.etype == "article"
    assert (journal.value, journal.label) == ("arXiv", Label.INFERRED)
    assert (journal.source, journal.path, journal.raw) == ("doi", "prefix", "10.48550")
    assert journal.other == "arXiv (Example University)"


def test_a_deposit_that_is_not_an_article_gets_no_journal_from_its_prefix() -> None:
    doi = "10.5281/zenodo.1234567"
    record = openalex_record()
    record["doi"] = f"https://doi.org/{doi}"
    record["type"] = "report"
    entry = built(None, doi=doi, openalex=record)
    assert entry.etype == "techreport"
    assert "journal" not in entry.fields


def test_a_crossref_title_in_capitals_takes_its_case_from_openalex() -> None:
    record = crossref_record()
    record["title"] = ["A STUDY OF DNA"]
    del record["subtitle"]
    openalex = openalex_record()
    openalex["title"] = "A Study of DNA"
    title = built(record, openalex=openalex).fields["title"]
    assert title.value == "A Study of DNA"
    assert title.label == Label.INFERRED
    assert title.reason == "title in capitals, case taken from OpenAlex"
    assert title.other == "A Study of DNA"
    # A different OpenAlex title is no guide to the case.
    openalex["title"] = "Another Study"
    assert built(record, openalex=openalex).value("title") == "A Study of Dna"


def test_an_openalex_title_in_capitals_is_restored_too() -> None:
    record = openalex_record()
    record["title"] = "A STUDY OF THINGS"
    title = built(None, openalex=record).fields["title"]
    assert (title.value, title.label) == ("A Study of Things", Label.INFERRED)


def test_display_name_stands_in_for_a_missing_openalex_title() -> None:
    record = openalex_record()
    del record["title"]
    record["display_name"] = "A Study"
    title = built(None, openalex=record).fields["title"]
    assert (title.value, title.path) == ("A Study", "display_name")
    del record["display_name"]
    assert "title" not in built(None, openalex=record).fields


def test_the_crossref_type_places_the_openalex_container() -> None:
    record = crossref_record()
    record["type"] = "book-chapter"
    del record["container-title"]
    openalex = openalex_record()
    openalex["primary_location"] = {"source": {"display_name": "A Handbook"}}
    entry = built(record, openalex=openalex)
    assert entry.value("booktitle") == "A Handbook"
    assert "journal" not in entry.fields


def test_openalex_types_map_to_bibtex_types_as_guesses() -> None:
    for raw, mapped in (
        ("book-chapter", "incollection"),
        ("conference-paper", "inproceedings"),
        ("dataset", "misc"),
    ):
        # `dataset` is outside the model's `Literal`, as a new OpenAlex type is.
        record = cast(OpenAlexWork, {**openalex_record(), "type": raw})
        etype = built(None, openalex=record).fields["entry_type"]
        assert (etype.value, etype.label, etype.raw) == (mapped, Label.INFERRED, raw)
    assert "no BibTeX type" in etype.reason


def test_an_openalex_record_without_optional_fields_builds_what_it_can() -> None:
    record: OpenAlexWork = {"title": "A Study", "publication_year": True}
    entry = built(None, openalex=record)
    assert set(entry.fields) == {"key", "entry_type", "title", "doi"}
    # The record carries no DOI, so the one looked up is kept and flagged.
    assert entry.fields["doi"].label == Label.INFERRED


def test_an_openalex_issue_that_is_the_works_year_is_dropped() -> None:
    record = openalex_record()
    record["biblio"] = {"issue": "2020"}
    assert built(None, openalex=record).fields["number"].value is None


def test_an_openalex_year_that_is_not_a_number_dates_no_issue_label() -> None:
    record = openalex_record()
    record["publication_year"] = True
    record["biblio"] = {"issue": "1"}
    entry = built(None, openalex=record)
    assert entry.value("year") is None
    # `True` counts as 1, which must not make the issue `1` a date.
    assert entry.value("number") == "1"


def test_an_entry_with_no_record_still_carries_its_doi() -> None:
    doi = built(None).fields["doi"]
    assert (doi.value, doi.label, doi.source) == (DOI, Label.COPIED, "doi")


def test_one_closing_tag_closes_one_opening_span() -> None:
    record = crossref_record()
    record["title"] = ["A <i>term</i> and <i> remainder"]
    del record["subtitle"]
    title = built(record).fields["title"]
    # The second `<i>` has nothing closing it, so it may be the title's own.
    assert title.value == "A term and <i> remainder"
    assert title.label == Label.INFERRED
    assert title.reason == (
        "markup removed from the title: <i>; "
        "<i> left in the title: never closed, so it may not be markup"
    )


def test_nested_and_stray_closing_tags_are_markup() -> None:
    record = crossref_record()
    record["title"] = ["On <b><i>x</i></b> and y</sup>"]
    del record["subtitle"]
    title = built(record).fields["title"]
    assert (title.value, title.label) == ("On x and y", Label.NORMALIZED)


def test_openalex_authors_are_not_split_when_crossref_gave_them(monkeypatch) -> None:
    def fail(work: object) -> None:
        raise AssertionError("OpenAlex author names were split for nothing")

    monkeypatch.setattr("citefinder.build._openalex_authors", fail)
    entry = build_entry(DOI, crossref_record(), openalex_record())
    assert entry.fields["author"].source == "crossref"


# --- keys -------------------------------------------------------------------


def test_key_is_family_year_and_first_title_word() -> None:
    assert entry_key("Doe, Jane Q.", "2021", "A Study of Things") == "doe2021study"


def test_key_folds_diacritics_and_joins_a_compound_family_name() -> None:
    assert entry_key("Ruiz Moreno, Ána", "2020", "The Thing") == "ruizmoreno2020thing"
    assert entry_key("Sørensen, Ole", "2019", "On Łódź") == "sorensen2019lodz"
    assert entry_key("van de Rijt, Arnout", "2014", "Fields") == "vanderijt2014fields"


def test_key_skips_what_it_cannot_spell_in_ascii() -> None:
    # A braced organisation is one family name; a caseless script gives no word.
    assert entry_key("{Example Group}", None, "事物 Things") == "examplegroupthings"
    assert entry_key(None, "2020", None) == "2020"
    assert entry_key("Doe, Jane,", "2020", "Things") == "2020things"


def test_key_takes_only_key_characters_from_the_year() -> None:
    # An override may set a year that is more than a number.
    assert entry_key("Doe, Jane", "Spring 2020", "Things") == "doe2020things"
    assert entry_key("Doe, Jane", " 2020 ", "Things") == "doe2020things"
    assert entry_key("Doe, Jane", "in press", "Things") == "doeinpressthings"


def test_a_shared_key_gets_a_letter_from_the_second_entry_on() -> None:
    entries = [build_entry(f"10.5555/example.{n}", crossref_record()) for n in "123"]
    assign_keys(entries)
    assert [e.key for e in entries] == [
        "doe2021study",
        "doe2021studyb",
        "doe2021studyc",
    ]
    assert "'b' added" in entries[1].fields["key"].reason


def test_a_key_already_set_is_kept_and_never_reused() -> None:
    entries = [build_entry(f"10.5555/example.{n}", crossref_record()) for n in "12"]
    entries[1].fields["key"] = BuiltField("doe2021study", Label.OVERRIDE)
    assign_keys(entries)
    assert [e.key for e in entries] == ["doe2021studyb", "doe2021study"]


def test_an_entry_with_nothing_to_key_on_uses_the_doi() -> None:
    entry = build_entry(DOI, None)
    assign_keys([entry])
    assert entry.key == "105555example1"
    assert entry.etype == "misc"


# --- rendering and the inferred list ----------------------------------------


def test_render_bib_separates_entries_and_handles_none() -> None:
    assert render_bib([]) == ""
    entries = [build_entry(f"10.5555/example.{n}", crossref_record()) for n in "12"]
    assign_keys(entries)
    assert render_bib(entries).count("\n}\n\n@article{") == 1


def test_inferred_lists_the_guessed_fields_in_order() -> None:
    record = crossref_record()
    record["issue"] = "March 2021"
    names = [name for name, _ in built(record).inferred()]
    assert names == ["year", "number"]
