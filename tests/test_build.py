"""Tests for citefinder.build: the field mapping from Crossref and OpenAlex
records to a bib entry, and the provenance label on every built field."""

from citefinder.bib import parse_entries
from citefinder.build import (
    BuiltEntry,
    BuiltField,
    Label,
    assign_keys,
    build_entry,
    entry_key,
    render_bib,
)
from citefinder.models import CrossrefWork

DOI = "10.5555/example.1"


def crossref_record() -> CrossrefWork:
    """The plan's worked example: a journal article as Crossref returns it."""
    return {
        "DOI": DOI,
        "type": "journal-article",
        "title": ["A Study of Things"],
        "subtitle": ["What We Found"],
        "author": [
            {"given": "Jane Q.", "family": "Doe"},
            {"given": "Ana", "family": "Ruiz Moreno"},
        ],
        "container-title": ["Journal of Examples &amp; Cases"],
        "volume": "12",
        "issue": "3",
        "page": "101-120",
        "issued": {"date-parts": [[2020, 11, 2]]},
        "published-print": {"date-parts": [[2021, 3]]},
    }


def built(record: CrossrefWork, doi: str = DOI) -> BuiltEntry:
    entry = build_entry(doi, record)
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
