"""The given-name recipe printed by `citefinder doc` must run as written.

The test extracts the python block from `use-citefinder/given-names`, points its
literal paths at synthetic fixtures, and executes it. The fixtures cover the
edge shapes the recipe must survive (dropped diacritics, corporate authors, torn
cache lines, DOI-less entries, a record a later 404 superseded, a record only
the shared cache holds).
"""

from __future__ import annotations

import io
import json
import re
from contextlib import redirect_stdout
from pathlib import Path

from citefinder.host import HOST

CR_PATH = "data/citefinder/paper/crossref/crossref.jsonl"
OA_PATH = "data/citefinder/paper/openalex/openalex.jsonl"
SHARED_OA_PATH = "data/citefinder/openalex.jsonl"
BIB_PATH = "paper/refs.bib"

BIB = r"""
@article{diacritic,
  author = {Crenshaw, Kimberle},
  title = {Mapping the Margins},
  year = {1991},
  doi = {10.2307/1229039}
}
@article{corporate,
  author = {{National Academies of Sciences, Engineering, and Medicine} and Doe, Jane},
  title = {A report},
  year = {2020},
  doi = {10.1000/corp}
}
@article{orgsource,
  author = {Roe, Jane and Doe, John},
  title = {Guidelines},
  year = {2021},
  doi = {10.1000/org}
}
@article{unlinked,
  author = {Poe, Edgar},
  title = {Raven},
  year = {2022},
  doi = {10.1000/unlinked}
}
@article{anon,
  author = {{Anonymous}},
  title = {Untitled},
  year = {2023},
  doi = {10.1000/anon}
}
@article{superseded,
  author = {Low, Ann},
  title = {Withdrawn},
  year = {2023},
  doi = {10.1000/Gone}
}
@article{shared,
  author = {Hale, Tomas},
  title = {From the shared cache},
  year = {2023},
  doi = {10.1000/shared}
}
@book{nodoi,
  author = {Smith, Ann},
  title = {A book},
  year = {2024}
}
"""


def _cr(doi: str, authors: list[dict]) -> str:
    rec = {
        "key": f"https://api.crossref.org/works/{doi}",
        "value": {"message": {"DOI": doi, "author": authors}},
        "ts": 0,
    }
    return json.dumps(rec)


def _oa(doi: str, authorships: list[dict]) -> str:
    rec = {
        "key": f"https://api.openalex.org/works/doi:{doi}",
        "value": {"doi": f"https://doi.org/{doi}", "authorships": authorships},
        "ts": 0,
    }
    return json.dumps(rec)


def _recipe() -> str:
    doc = HOST.doc("use-citefinder/given-names")
    match = re.search(r"```python\n(.*?)```", HOST.read(doc.source), re.S)
    assert match, "recipe code block missing from the given-names reference"
    return match.group(1)


def test_given_name_recipe_runs_as_printed(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "paper").mkdir()
    (tmp_path / BIB_PATH).write_text(BIB, encoding="utf-8")
    cr = tmp_path / CR_PATH
    oa = tmp_path / OA_PATH
    cr.parent.mkdir(parents=True)
    oa.parent.mkdir(parents=True)
    cr.write_text(
        "\n".join(
            [
                _cr("10.2307/1229039", [{"given": "Kimberle", "family": "Crenshaw"}]),
                _cr(
                    "10.1000/corp",
                    [
                        {"name": "National Academies"},
                        {"given": "Jane", "family": "Doe"},
                    ],
                ),
                _cr(
                    "10.1000/org",
                    [
                        {"name": "World Health Organization"},
                        {"given": "John", "family": "Doe"},
                    ],
                ),
                _cr("10.1000/unlinked", [{"given": "Edgar", "family": "Poe"}]),
                # a damaged row: `JsonlCache` skips a key that is not a string
                json.dumps({"key": [1], "value": 1, "ts": 0}),
                _cr("10.1000/anon", [{"given": "Jane", "family": "Roe"}]),
                # a record, then the 404 a later refresh cached under its key
                _cr("10.1000/gone", [{"given": "Anne", "family": "Low"}]),
                json.dumps(
                    {
                        "key": "https://api.crossref.org/works/10.1000/gone",
                        "value": None,
                        "ts": 1,
                    }
                ),
                '{"key": "https://api.crossref.org/works/10.1000/torn", "val',
            ]
        ),
        encoding="utf-8",
    )
    oa.write_text(
        "\n".join(
            [
                _oa(
                    "10.2307/1229039",
                    [{"author": {"display_name": "Kimberlé W. Crenshaw"}}],
                ),
                _oa("10.1000/unlinked", [{"raw_author_name": "Edgar Poe"}]),
                # a cached 404 and a search page must both be ignored
                json.dumps(
                    {
                        "key": "https://api.openalex.org/works/doi:10.1000/missing",
                        "value": None,
                        "ts": 0,
                    }
                ),
                json.dumps(
                    {
                        "key": "https://api.openalex.org/works?filter=x",
                        "value": {"results": []},
                        "ts": 0,
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    # A record `verify` answered from the shared cache is in no per-run file.
    (tmp_path / SHARED_OA_PATH).write_text(
        _oa("10.1000/shared", [{"author": {"display_name": "Tomás Hale"}}]) + "\n",
        encoding="utf-8",
    )

    out = io.StringIO()
    with redirect_stdout(out):
        exec(compile(_recipe(), "skill-recipe", "exec"), {"__name__": "recipe"})
    lines = out.getvalue().splitlines()

    assert lines[0] == "key\tpos\tbib\tcrossref\topenalex"
    assert lines[1:-1] == [
        "diacritic\t1\tKimberle\tKimberle\tKimberlé W.",
        "shared\t1\tTomas\tNone\tTomás",
    ]
    # `anon` has no given name, `orgsource` is compared at its second author,
    # and `superseded` has no record left to compare with.
    assert lines[-1].startswith("compared 5 of 7 eligible entries")
    assert lines[-1].endswith("of 8 in the bib")
