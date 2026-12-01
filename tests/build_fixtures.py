"""Synthetic records for the bib builder's tests: one work, as Crossref and as
OpenAlex return it."""

from citefinder.models import CrossrefWork, OpenAlexWork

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


def openalex_record() -> OpenAlexWork:
    """The same work as OpenAlex returns it."""
    return {
        "doi": f"https://doi.org/{DOI}",
        "type": "review",
        "title": "A Study of Things: What We Found",
        "authorships": [
            {
                "author": {"display_name": "Jane Q. Doe"},
                "raw_author_name": "Jane Q. Doe",
            },
            {
                "author": {"display_name": "Ana Ruiz‐Moreno"},
                "raw_author_name": "Ana Ruiz Moreno",
            },
        ],
        "primary_location": {"source": {"display_name": "Journal of Examples & Cases"}},
        "biblio": {
            "volume": "12",
            "issue": "3",
            "first_page": "101",
            "last_page": "120",
        },
        "publication_year": 2020,
    }
