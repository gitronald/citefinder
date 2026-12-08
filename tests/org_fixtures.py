"""Recorded organization-registry responses for the ROR and Wikidata tests.

Recorded from the public APIs on 2026-12-08 and cut to the fields the clients
read, so the tests run offline.
"""

from typing import Any

ROR_QUERY = "Stanford University"
ROR_URL = "https://api.ror.org/v2/organizations?affiliation=Stanford+University"

# `?affiliation=Stanford University`, the first two of ten items, trimmed.
ROR_PAGE: dict[str, Any] = {
    "number_of_results": 10,
    "items": [
        {
            "score": 1.0,
            "chosen": True,
            "matching_type": "SINGLE SEARCH",
            "substring": "Stanford University",
            "organization": {
                "id": "https://ror.org/00f54p054",
                "names": [
                    {
                        "lang": "en",
                        "types": ["alias"],
                        "value": "Leland Stanford Junior University",
                    },
                    {"lang": None, "types": ["acronym"], "value": "SU"},
                    {
                        "lang": "en",
                        "types": ["ror_display", "label"],
                        "value": "Stanford University",
                    },
                    {"lang": "es", "types": ["label"], "value": "Universidad Stanford"},
                ],
                "links": [
                    {"type": "website", "value": "https://www.stanford.edu"},
                    {
                        "type": "wikipedia",
                        "value": "http://en.wikipedia.org/wiki/Stanford_University",
                    },
                ],
                "domains": ["stanford.edu"],
                "status": "active",
                "types": ["education", "funder"],
                "external_ids": [
                    {
                        "all": ["Q41506", "Q1754977"],
                        "preferred": "Q41506",
                        "type": "wikidata",
                    }
                ],
                "locations": [
                    {
                        "geonames_details": {
                            "country_code": "US",
                            "country_name": "United States",
                            "name": "Stanford",
                        }
                    }
                ],
            },
        },
        {
            "score": 0.92,
            "chosen": False,
            "matching_type": "SINGLE SEARCH",
            "substring": "Stanford University",
            "organization": {
                "id": "https://ror.org/057ap5t09",
                "names": [
                    {
                        "lang": "en",
                        "types": ["ror_display", "label"],
                        "value": "RK University",
                    },
                    {"lang": None, "types": ["acronym"], "value": "RKU"},
                ],
                "links": [
                    {"type": "website", "value": "http://rku.ac.in/"},
                    {
                        "type": "wikipedia",
                        "value": "https://en.wikipedia.org/wiki/RK_University",
                    },
                ],
                "domains": [],
                "status": "active",
                "types": ["education"],
                "external_ids": [
                    {"all": ["Q7276931"], "preferred": None, "type": "wikidata"}
                ],
                "locations": [
                    {
                        "geonames_details": {
                            "country_code": "IN",
                            "country_name": "India",
                            "name": "Rajkot",
                        }
                    }
                ],
            },
        },
    ],
}

WIKIDATA_QUERY = "Stanford University"
WIKIDATA_SEARCH_URL = (
    "https://www.wikidata.org/w/api.php?action=wbsearchentities"
    "&search=Stanford+University&language=en&type=item&limit=2&format=json"
)
WIKIDATA_ITEMS_URL = (
    "https://www.wikidata.org/w/api.php?action=wbgetentities&ids=Q41506%7CQ14647"
    "&props=labels%7Cdescriptions%7Cclaims&languages=en%7Cmul&format=json"
)
WIKIDATA_COUNTRY_URL = (
    "https://www.wikidata.org/w/api.php?action=wbgetentities&ids=Q30"
    "&props=labels&languages=en%7Cmul&format=json"
)


def statement(value: Any, rank: str = "normal") -> dict[str, Any]:
    """One claim in the API's shape, qualifiers and references dropped."""
    return {
        "mainsnak": {"snaktype": "value", "datavalue": {"value": value}},
        "type": "statement",
        "rank": rank,
    }


def item(qid: str) -> dict[str, Any]:
    """A country claim's value: an item id."""
    return {"entity-type": "item", "id": qid}


# `wbsearchentities` for the query, the first hit and an alias hit; the alias
# hit is a company, which is why a match is not identity.
WIKIDATA_SEARCH: dict[str, Any] = {
    "searchinfo": {"search": "Stanford University"},
    "search": [
        {
            "id": "Q41506",
            "title": "Q41506",
            "concepturi": "http://www.wikidata.org/entity/Q41506",
            "label": "Stanford University",
            "description": "private research university in Stanford, California, USA",
            "match": {"type": "label", "language": "en", "text": "Stanford University"},
        },
        {
            "id": "Q14647",
            "title": "Q14647",
            "concepturi": "http://www.wikidata.org/entity/Q14647",
            "label": "Sun Microsystems",
            "description": "defunct American computer hardware and software company",
            "match": {
                "type": "alias",
                "language": "en",
                "text": "Stanford University Network",
            },
        },
    ],
    "success": 1,
}

# `wbgetentities` for both hits, claims cut to the three properties read
# plus one the client ignores (P31, instance of).
WIKIDATA_ITEMS: dict[str, Any] = {
    "entities": {
        "Q41506": {
            "type": "item",
            "id": "Q41506",
            "labels": {"en": {"language": "en", "value": "Stanford University"}},
            "descriptions": {
                "en": {
                    "language": "en",
                    "value": "private research university in Stanford, California, USA",
                }
            },
            "claims": {
                "P856": [statement("https://stanford.edu")],
                "P17": [statement(item("Q30"))],
                "P6782": [statement("00f54p054")],
                "P31": [statement(item("Q902104"))],
            },
        },
        "Q14647": {
            "type": "item",
            "id": "Q14647",
            "labels": {"en": {"language": "en", "value": "Sun Microsystems"}},
            "descriptions": {
                "en": {
                    "language": "en",
                    "value": "defunct American computer hardware and software company",
                }
            },
            "claims": {
                "P856": [statement("https://www.sun.com/")],
                "P17": [statement(item("Q30"))],
            },
        },
    },
    "success": 1,
}

WIKIDATA_COUNTRY: dict[str, Any] = {
    "entities": {
        "Q30": {
            "type": "item",
            "id": "Q30",
            "labels": {"en": {"language": "en", "value": "United States"}},
        }
    },
    "success": 1,
}
