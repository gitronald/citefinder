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
