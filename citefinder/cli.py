"""citefinder CLI.

Top-level commands default to OpenAlex, which covers Crossref plus arXiv and
other repository deposits. The `crossref` subcommand queries Crossref directly.
"""

from __future__ import annotations

import json
import os
import shlex
import sys
import time
import tomllib
from collections import Counter
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from importlib import metadata
from pathlib import Path
from typing import Any, Literal, NoReturn

import requests
import typer
from dotenv import find_dotenv, load_dotenv
from pkgskills import register

from citefinder._base import (
    DEFAULT_MAX_RETRIES,
    DEFAULT_MIN_INTERVAL,
    package_version,
    validate_knob,
)
from citefinder.adapters import AuthorProfile, openalex_to_author
from citefinder.bib import normalize_doi, parse_entries
from citefinder.books import BookLookup
from citefinder.build import (
    SOURCES,
    Build,
    Override,
    build_bib,
    cached_lookups,
    load_overrides,
    provenance_row,
    read_dois,
    render_bib,
)
from citefinder.cache import (
    SOURCE_HOSTS,
    JsonlCache,
    LayeredCache,
    MergeStats,
    SourceStats,
    merge_caches,
    merge_sources,
    read_records,
    strays,
    summarize_caches,
    write_records,
)
from citefinder.client import (
    CROSSREF_MIN_INTERVAL,
    CROSSREF_POLITE_MIN_INTERVAL,
    CrossrefClient,
    is_polite,
)
from citefinder.config import (
    CREDENTIAL_KEYS,
    ENV_KEYS,
    default_cache_dir,
    find_project_config,
    load_config,
    resolve_cache_path,
    user_config_path,
)
from citefinder.fragments import (
    DEFAULT_MAX_CANDIDATES,
    DEFAULT_MAX_SEARCHES,
    FragmentReport,
    find_fragments,
    same_name_pairs,
)
from citefinder.host import HOST
from citefinder.loc import LOC_MIN_INTERVAL, LocClient
from citefinder.models import cache_drift
from citefinder.openalex import (
    OpenAlexClient,
    author_ids_on,
    author_path,
    datacite_note,
    datacite_registrar,
)
from citefinder.openlibrary import OPENLIBRARY_MIN_INTERVAL, OpenLibraryClient
from citefinder.orcid import (
    FINDINGS,
    ORCID_MIN_INTERVAL,
    OrcidClient,
    OrcidVerdict,
    verify_orcid,
)
from citefinder.person import (
    DEFAULT_PERSON_CANDIDATES,
    DEFAULT_RECENT,
    DEFAULT_ROWS,
    PersonReport,
    find_person,
)
from citefinder.pmc import PmcClient, PmcVersion, normalize_pmcid, pmc_locations
from citefinder.ror import ROR_CLIENT_MIN_INTERVAL, ROR_MIN_INTERVAL, RorClient
from citefinder.verify import Result, Source, verify_entry
from citefinder.wikidata import WIKIDATA_MIN_INTERVAL, WikidataClient
from citefinder.worldbank import (
    WORLDBANK_MIN_INTERVAL,
    NotCachedError,
    WbDocument,
    WorldBankClient,
    guid_from,
    parse_wds,
)

# Load `.env` from the working directory or a parent; CLI only, never the library.
load_dotenv(find_dotenv(usecwd=True))


def _anchor(path: str | Path, base: Path) -> Path:
    """`path` made absolute against `base`; a leading `~` expands first.

    Raises `ValueError` for a `~user` naming an unknown account.
    """
    try:
        expanded = Path(path).expanduser()
    except RuntimeError as exc:
        raise ValueError(f"cannot expand {str(path)!r}: {exc}") from exc
    return base / expanded


@contextmanager
def _report_errors(
    *kinds: type[Exception], prefix: str = "", code: int = 1
) -> Generator[None, None, None]:
    """Turn a library exception into an `Error:` line and exit, no traceback.

    Exit 1 for a failure in the work itself; `code=2` for a usage error.
    """
    try:
        yield
    except kinds as exc:
        typer.echo(f"Error: {prefix}{exc}", err=True)
        raise typer.Exit(code=code) from exc


def _anchor_or_exit(path: str | Path, base: Path) -> Path:
    """`_anchor` for a flag or env value, where a bad `~user` is a usage error."""
    with _report_errors(ValueError, code=2):
        return _anchor(path, base)


# Env name -> "project" or "user", for values `_load_configs` set from a config file.
_config_sources: dict[str, str] = {}


def _load_configs() -> None:
    """Populate unset env vars from the project config, then the user config.

    Each file fills only names still unset, so shell env and `.env` win over
    both, and the project file wins over the user file.
    """
    _config_sources.clear()
    project = find_project_config()
    if project is not None:
        _apply_config(project, "project")
    user = user_config_path()
    if user.is_file():
        _apply_config(user, "user")


def _apply_config(path: Path, kind: Literal["project", "user"]) -> None:
    try:
        config = load_config(path)
    except (OSError, tomllib.TOMLDecodeError, ValueError) as exc:
        # A broken config must not take the CLI down.
        typer.echo(f"warning: ignoring {path}: {exc}", err=True)
        return
    for env_name, (section, key) in ENV_KEYS.items():
        table = config if section is None else config.get(section) or {}
        value = table.get(key)
        # `max_retries = 0` is a real setting, so don't test truthiness.
        if value is None or value == "":
            continue
        if kind == "project" and key in CREDENTIAL_KEYS:
            # A project config is committed, so a key in it would leak.
            typer.echo(
                f"warning: ignoring {section}.{key} in {path}: keep API keys "
                f"out of project config; use .env or {user_config_path()}",
                err=True,
            )
            continue
        # An empty env value counts as unset, as it does everywhere else it is read.
        if os.environ.get(env_name):
            continue
        if key == "cache_dir":
            # Relative to the config file, not the working directory.
            try:
                value = _anchor(str(value), path.parent)
            except ValueError as exc:
                typer.echo(f"warning: ignoring {key} in {path}: {exc}", err=True)
                continue
        os.environ[env_name] = str(value)
        _config_sources[env_name] = kind


_load_configs()

app = typer.Typer(
    help="OpenAlex (default) + Crossref reference lookups with local JSONL caching."
)
crossref_app = typer.Typer(
    help="Crossref lookups (canonical published-deposit metadata)."
)
app.add_typer(crossref_app, name="crossref")
cache_app = typer.Typer(help="Inspect and consolidate the JSONL caches.")
app.add_typer(cache_app, name="cache")
# Mounts `skill`, `doc`, and `install`.
register(app, HOST)

_SOURCES: tuple[str, ...] = tuple(sorted(set(SOURCE_HOSTS.values())))

_CACHE_HELP = (
    "JSONL cache path (default: <cache-dir>/{source}.jsonl). Overrides --cache-dir."
)
_CACHE_DIR_HELP = (
    "Directory the {what} derives from: <cache-dir>/{layout} ({default}). "
    "Also CITEFINDER_CACHE_DIR in the env or `cache_dir` in a config file."
)
_LOOKUP_DEFAULT = "default ~/.cache/citefinder"
_NO_DEFAULT = "required: there is no default"
OpenAlexCacheOption = typer.Option(
    None, "--cache", help=_CACHE_HELP.format(source="openalex")
)
CrossrefCacheOption = typer.Option(
    None, "--cache", help=_CACHE_HELP.format(source="crossref")
)
CacheDirOption = typer.Option(
    None,
    "--cache-dir",
    help=_CACHE_DIR_HELP.format(
        what="cache path", layout="<source>.jsonl", default=_LOOKUP_DEFAULT
    ),
)
VerifyCacheDirOption = typer.Option(
    None,
    "--cache-dir",
    help=_CACHE_DIR_HELP.format(
        what="output dir",
        layout="<bib-dir>[-<bib-stem>]/<source>/",
        default=f"{_NO_DEFAULT}, unless --out is given",
    ),
)
BuildCacheDirOption = typer.Option(
    None,
    "--cache-dir",
    help=_CACHE_DIR_HELP.format(
        what="build",
        layout="<source>.jsonl for the records, "
        "<cache-dir>/<bib-dir>[-<bib-stem>]/ for the bib's own files",
        default=_NO_DEFAULT,
    ),
)
AuthorsCacheDirOption = typer.Option(
    None,
    "--cache-dir",
    help=_CACHE_DIR_HELP.format(
        what="shared fallback cache",
        layout="openalex.jsonl",
        default=_LOOKUP_DEFAULT,
    ),
)
NoFallbackOption = typer.Option(
    False,
    "--no-fallback",
    help="Read only this run's cache, not the shared <cache-dir>/<source>.jsonl.",
)
RowsOption = typer.Option(3, help="Number of results to return.")
OpenAlexMailtoOption = typer.Option(
    None,
    "--mailto",
    envvar="OPENALEX_MAILTO",
    help="Contact email sent to OpenAlex; it had no measured effect on quota or "
    "cost (also OPENALEX_MAILTO env or config.toml).",
)
CrossrefMailtoOption = typer.Option(
    None,
    "--mailto",
    envvar="CROSSREF_MAILTO",
    help="Email for Crossref's polite pool (also CROSSREF_MAILTO env or config.toml).",
)
ApiKeyOption = typer.Option(
    None,
    "--api-key",
    envvar="OPENALEX_API_KEY",
    help="OpenAlex API key (also OPENALEX_API_KEY env, .env, or config.toml).",
)

_MAX_RETRIES_HELP = (
    "Retries after a 429/502/503/504 response; 0 disables (default 3). "
    "Also {env} env or config.toml."
)
_MIN_INTERVAL_HELP = (
    "Minimum seconds between requests (default {default}). "
    "Also {env} env or config.toml."
)


def _pacing_options(source: str, min_interval_default: str) -> tuple[Any, Any]:
    """The `--max-retries` / `--min-interval` pair bound to one source's env.

    `verify` builds its own: it picks the source at runtime, so it reads the
    env via `_source_client_kwargs`.
    """
    prefix = source.upper()
    return (
        typer.Option(
            None,
            "--max-retries",
            min=0,
            envvar=f"{prefix}_MAX_RETRIES",
            help=_MAX_RETRIES_HELP.format(env=f"{prefix}_MAX_RETRIES"),
        ),
        typer.Option(
            None,
            "--min-interval",
            min=0.0,
            envvar=f"{prefix}_MIN_INTERVAL",
            help=_MIN_INTERVAL_HELP.format(
                default=min_interval_default, env=f"{prefix}_MIN_INTERVAL"
            ),
        ),
    )


# Crossref's default depends on whether the caller is polite, so the help names both.
_MIN_INTERVAL_DEFAULT = str(DEFAULT_MIN_INTERVAL)
_CROSSREF_MIN_INTERVAL_DEFAULT = (
    f"{CROSSREF_MIN_INTERVAL} anonymous, {CROSSREF_POLITE_MIN_INTERVAL} with a mailto"
)
_VERIFY_MIN_INTERVAL_DEFAULT = (
    f"{DEFAULT_MIN_INTERVAL} for OpenAlex, "
    f"{CROSSREF_MIN_INTERVAL} for Crossref "
    f"({CROSSREF_POLITE_MIN_INTERVAL} with a mailto)"
)

OpenAlexMaxRetriesOption, OpenAlexMinIntervalOption = _pacing_options(
    "openalex", _MIN_INTERVAL_DEFAULT
)
CrossrefMaxRetriesOption, CrossrefMinIntervalOption = _pacing_options(
    "crossref", _CROSSREF_MIN_INTERVAL_DEFAULT
)
# `isbn` drives two clients. A flag sets both; unset, each reads its own env
# (`_source_client_kwargs`), so these carry no `envvar`: bound to Open
# Library's, its setting would reach the Library of Congress client as a flag.
_BOOK_ENV = "OPENLIBRARY_{knob} and LOC_{knob}"
BookMaxRetriesOption = typer.Option(
    None,
    "--max-retries",
    min=0,
    help=_MAX_RETRIES_HELP.format(env=_BOOK_ENV.format(knob="MAX_RETRIES")),
)
BookMinIntervalOption = typer.Option(
    None,
    "--min-interval",
    min=0.0,
    help=_MIN_INTERVAL_HELP.format(
        default=str(OPENLIBRARY_MIN_INTERVAL),
        env=_BOOK_ENV.format(knob="MIN_INTERVAL"),
    ),
)
OpenLibraryMailtoOption = typer.Option(
    None,
    "--mailto",
    envvar="OPENLIBRARY_MAILTO",
    help="Contact email Open Library asks for, sent in the User-Agent "
    "(also OPENLIBRARY_MAILTO env or config.toml).",
)
OrcidMaxRetriesOption, OrcidMinIntervalOption = _pacing_options(
    "orcid", str(ORCID_MIN_INTERVAL)
)
_ROR_MIN_INTERVAL_DEFAULT = (
    f"{ROR_MIN_INTERVAL} anonymous, {ROR_CLIENT_MIN_INTERVAL} with a client id"
)
RorMaxRetriesOption, RorMinIntervalOption = _pacing_options(
    "ror", _ROR_MIN_INTERVAL_DEFAULT
)
WikidataMaxRetriesOption, WikidataMinIntervalOption = _pacing_options(
    "wikidata", str(WIKIDATA_MIN_INTERVAL)
)
WorldBankMaxRetriesOption, WorldBankMinIntervalOption = _pacing_options(
    "worldbank", str(WORLDBANK_MIN_INTERVAL)
)
PmcMaxRetriesOption, PmcMinIntervalOption = _pacing_options(
    "pmc", _MIN_INTERVAL_DEFAULT
)
NoLocOption = typer.Option(
    False,
    "--no-loc",
    help="Stop after Open Library; do not follow its LCCN to the Library of Congress.",
)


def _client_kwargs(
    max_retries: int | None, min_interval: float | None
) -> dict[str, Any]:
    """Constructor kwargs for the knobs a user set; unset ones keep client defaults."""
    kwargs: dict[str, Any] = {}
    if max_retries is not None:
        kwargs["max_retries"] = _checked_knob("max_retries", max_retries)
    if min_interval is not None:
        kwargs["min_interval"] = _checked_knob("min_interval", min_interval)
    return kwargs


def _checked_knob(name: str, value: float) -> float:
    """Reject a knob value the client would refuse, with exit 2.

    Click's `min=0` lets `inf`/`nan` through and `verify`'s env fallback skips
    it, so the client's own bound is applied here.
    """
    with _report_errors(ValueError, code=2):
        return validate_knob(name, value)


def _source_client_kwargs(
    source: str,
    max_retries: int | None,
    min_interval: float | None,
    mailto: str | None,
) -> dict[str, Any]:
    """Like `_client_kwargs`, with unset flags falling back to `<SOURCE>_*` env vars."""
    prefix = source.upper()
    if max_retries is None:
        max_retries = _env_number(f"{prefix}_MAX_RETRIES", int)
    if min_interval is None:
        min_interval = _env_number(f"{prefix}_MIN_INTERVAL", float)
    kwargs = _client_kwargs(max_retries, min_interval)
    kwargs["mailto"] = mailto or os.environ.get(f"{prefix}_MAILTO") or None
    return kwargs


def _env_number(name: str, cast: type[int] | type[float]) -> Any:
    raw = os.environ.get(name)
    if not raw:
        return None
    try:
        return cast(raw)
    except ValueError:
        kind = "an integer" if cast is int else "a number"
        typer.echo(
            f"Error: {name}={raw!r} is not {kind} (set in the env or config.toml)",
            err=True,
        )
        raise typer.Exit(code=2) from None


def _cache_dir(flag: Path | None) -> Path | None:
    """The directory cache paths derive from, or `None` for the command's default.

    `--cache-dir` first, then `CITEFINDER_CACHE_DIR`; relative values anchor
    to the working directory.
    """
    if flag is not None:
        return _anchor_or_exit(flag, Path.cwd())
    env = os.environ.get("CITEFINDER_CACHE_DIR")
    if not env:
        return None
    return _anchor_or_exit(env, Path.cwd())


def _cache_path(source: str, cache: Path | None, cache_dir: Path | None) -> Path:
    """`--cache` verbatim when given, else `<cache_dir>/<source>.jsonl`."""
    if cache is not None:
        return cache
    return resolve_cache_path(source, _cache_dir(cache_dir))


def _openalex_client(
    cache: Path | None,
    cache_dir: Path | None,
    mailto: str | None,
    api_key: str | None,
    max_retries: int | None,
    min_interval: float | None,
) -> OpenAlexClient:
    """An `OpenAlexClient` from the options every top-level command shares."""
    return OpenAlexClient(
        cache_path=_cache_path("openalex", cache, cache_dir),
        mailto=mailto,
        api_key=api_key,
        **_client_kwargs(max_retries, min_interval),
    )


def _crossref_client(
    cache: Path | None,
    cache_dir: Path | None,
    mailto: str | None,
    max_retries: int | None,
    min_interval: float | None,
) -> CrossrefClient:
    """A `CrossrefClient` from the options every `crossref` subcommand shares."""
    return CrossrefClient(
        cache_path=_cache_path("crossref", cache, cache_dir),
        mailto=mailto,
        **_client_kwargs(max_retries, min_interval),
    )


def _book_lookup(
    cache_dir: Path | None,
    mailto: str | None,
    max_retries: int | None,
    min_interval: float | None,
    *,
    with_loc: bool = True,
    out_dir: Path | None = None,
    fallback: bool = False,
) -> BookLookup:
    """The Open Library + Library of Congress pair behind `isbn` and `verify --books`.

    Caches live under `out_dir` when given, else the cache dir; `fallback`
    adds the shared files as read-only fallbacks.
    """
    root = out_dir if out_dir is not None else _cache_dir(cache_dir)

    def paths(source: str) -> dict[str, Any]:
        path = resolve_cache_path(source, root)
        shared = _shared_fallback(source, path, cache_dir, not fallback)
        return {"cache_path": path, "fallback_cache": shared}

    openlibrary = OpenLibraryClient(
        **paths("openlibrary"),
        **_source_client_kwargs("openlibrary", max_retries, min_interval, mailto),
    )
    if not with_loc:
        return BookLookup(openlibrary)
    knobs = _source_client_kwargs("loc", max_retries, min_interval, None)
    knobs["mailto"] = openlibrary.contact
    loc = LocClient(**paths("loc"), **knobs)
    return BookLookup(openlibrary, loc)


def _bib_root(cache_dir: Path | None, also: str = "") -> Path:
    """The cache root a bib's own files are kept under, or exit 2 when unset.

    There is no default: a folder under the working directory would be a
    guess about a project this tool knows nothing of, and would put one bib's
    files in a different place for each directory the command is run from.
    `also` names a command's own way round the requirement.
    """
    root = _cache_dir(cache_dir)
    if root is None:
        typer.echo(
            "Error: no cache directory is set, so there is nowhere to keep this "
            "bib's files.\n"
            "Set one with --cache-dir, CITEFINDER_CACHE_DIR, or `cache_dir` "
            "under [tool.citefinder] in pyproject.toml (in a citefinder.toml "
            f"where there is no pyproject.toml) or in the user config{also}.\n"
            '`cache_dir = "data/citefinder"` there keeps the folder earlier '
            "versions used by default.",
            err=True,
        )
        raise typer.Exit(code=2)
    return root


def _shared_fallback(
    source: str, cache_path: Path, cache_dir: Path | None, no_fallback: bool
) -> Path | None:
    """The shared file `cache merge` writes, to read behind a run's `cache_path`.

    `<cache-dir>/<source>.jsonl`, under `~/.cache/citefinder` when no cache
    directory is set: where single lookups are cached. `None` when turned
    off, or when the shared file is `cache_path` itself.
    """
    if no_fallback:
        return None
    shared = resolve_cache_path(source, _cache_dir(cache_dir))
    return None if shared.resolve() == cache_path.resolve() else shared


_PRIMARY_BIB_STEM = "refs"


def _bib_path(bib_file: Path) -> Path:
    """`bib_file` made absolute without resolving symlinks, so a linked
    directory keeps its name."""
    return Path(os.path.normpath(bib_file.absolute()))


def _bib_dir(bib_file: Path, cache_dir: Path | None, also: str = "") -> Path:
    """Where a bib's files live under the cache root: `<root>/<bib-dir>[-<bib-stem>]/`.

    The stem suffix is omitted for `refs.bib`. Exits when no root is set
    (`_bib_root`).
    """
    bib = _bib_path(bib_file)
    name = bib.parent.name
    if bib.stem != _PRIMARY_BIB_STEM:
        name = f"{name}-{bib.stem}"
    return _bib_root(cache_dir, also) / name


# What `build-bib` writes there: JSONL, but not a cache.
_PROVENANCE_NAME = "provenance.jsonl"


def _require_file(path: Path, label: str = "", code: int = 1) -> None:
    """Exit unless `path` is a file; `label` names the flag it came from."""
    if not path.is_file():
        typer.echo(f"Error: {label}{path} is not a file", err=True)
        raise typer.Exit(code=code)


def _to_json(payload: object) -> str:
    """The one JSON rendering both stdout and `results.json` use."""
    return json.dumps(payload, indent=2, ensure_ascii=False)


def _emit(result: object) -> None:
    typer.echo(_to_json(result))


def _emit_or_exit(result: object | None, label: str) -> None:
    """Print a lookup result as JSON, or report `not found: <label>` and exit 1."""
    if result is None:
        typer.echo(f"not found: {label}", err=True)
        raise typer.Exit(code=1)
    _emit(result)


# --- top-level (OpenAlex) ---------------------------------------------------


def _version() -> str:
    try:
        return metadata.version("citefinder")
    except metadata.PackageNotFoundError:
        return "0+unknown"


def _version_callback(value: bool) -> None:
    """Print `citefinder X.Y.Z` on one plain line and exit."""
    if value:
        typer.echo(f"citefinder {_version()}")
        raise typer.Exit()


@app.callback()
def _root(
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        callback=_version_callback,
        is_eager=True,
        help="Show the installed citefinder version and exit.",
    ),
) -> None:
    pass


@app.command()
def doi(
    doi: str,
    cache: Path | None = OpenAlexCacheOption,
    cache_dir: Path | None = CacheDirOption,
    mailto: str | None = OpenAlexMailtoOption,
    api_key: str | None = ApiKeyOption,
    max_retries: int | None = OpenAlexMaxRetriesOption,
    min_interval: float | None = OpenAlexMinIntervalOption,
) -> None:
    """Look up a single DOI via OpenAlex.

    A `https://doi.org/` URL or a `doi:` label is reduced to the bare DOI
    first, so every spelling of a DOI shares one cache entry.
    """
    client = _openalex_client(
        cache, cache_dir, mailto, api_key, max_retries, min_interval
    )
    _emit_or_exit(client.lookup_doi(normalize_doi(doi)), doi)


@app.command()
def isbn(
    isbn: str,
    cache_dir: Path | None = CacheDirOption,
    mailto: str | None = OpenLibraryMailtoOption,
    max_retries: int | None = BookMaxRetriesOption,
    min_interval: float | None = BookMinIntervalOption,
    no_loc: bool = NoLocOption,
) -> None:
    """Look up a book by ISBN: Open Library, then the Library of Congress.

    Prints the merged record with each field's source (`loc`, `openlibrary`,
    or `openlibrary:retailer`, a lead rather than a confirmation) and each
    source's record URL.
    """
    books = _book_lookup(
        cache_dir, mailto, max_retries, min_interval, with_loc=not no_loc
    )
    record = books.record(isbn)
    _emit_or_exit(record.as_dict() if record is not None else None, isbn)


@app.command()
def search(
    title: str,
    rows: int = RowsOption,
    cache: Path | None = OpenAlexCacheOption,
    cache_dir: Path | None = CacheDirOption,
    mailto: str | None = OpenAlexMailtoOption,
    api_key: str | None = ApiKeyOption,
    max_retries: int | None = OpenAlexMaxRetriesOption,
    min_interval: float | None = OpenAlexMinIntervalOption,
) -> None:
    """Search OpenAlex by title."""
    client = _openalex_client(
        cache, cache_dir, mailto, api_key, max_retries, min_interval
    )
    items = client.search_title(title, rows=rows)
    _emit(items)


@app.command()
def author(
    author_id: str = typer.Argument(
        ...,
        metavar="ID",
        help="OpenAlex author ID (A5012345678) or ORCID, bare or as a URL.",
    ),
    raw: bool = typer.Option(
        False, "--raw", help="Print the whole OpenAlex record, not the summary."
    ),
    cache: Path | None = OpenAlexCacheOption,
    cache_dir: Path | None = CacheDirOption,
    mailto: str | None = OpenAlexMailtoOption,
    api_key: str | None = ApiKeyOption,
    max_retries: int | None = OpenAlexMaxRetriesOption,
    min_interval: float | None = OpenAlexMinIntervalOption,
) -> None:
    """Look up one author's OpenAlex profile by author ID or ORCID.

    Prints the fields a name check reads: the profile's preferred
    `display_name`, every spelling merged into it
    (`display_name_alternatives`), `orcid`, `works_count`, and the names of the
    last known institutions. The whole record is cached either way.
    """
    with _report_errors(ValueError, code=2):
        author_path(author_id)
    client = _openalex_client(
        cache, cache_dir, mailto, api_key, max_retries, min_interval
    )
    record = client.lookup_author(author_id)
    profile = openalex_to_author(record)
    summary = asdict(profile) if profile is not None else None
    _emit_or_exit(record if raw else summary, author_id)


def _stopped(exc: Exception, where: str = "") -> NoReturn:
    """Report a request that failed mid-run and exit 1; the cache keeps what
    was fetched, so a re-run resumes."""
    typer.echo(f"Error: {exc}", err=True)
    typer.echo(f"Stopped{where}; re-run to resume from the cache.", err=True)
    raise typer.Exit(code=1) from exc


def _one_line(text: str) -> str:
    """`text` with every run of whitespace, tabs and newlines included, as one space."""
    return " ".join(text.split())


@app.command("authors-from-cache")
def authors_from_cache(
    cache: Path = typer.Argument(
        ...,
        help="OpenAlex JSONL cache holding the works, "
        "such as a verify run's openalex.jsonl.",
    ),
    same_names: bool = typer.Option(
        False,
        "--same-names",
        help="Print the pairs of author IDs whose names match in full, "
        "in place of the table.",
    ),
    cache_dir: Path | None = AuthorsCacheDirOption,
    no_fallback: bool = NoFallbackOption,
    mailto: str | None = OpenAlexMailtoOption,
    api_key: str | None = ApiKeyOption,
    max_retries: int | None = OpenAlexMaxRetriesOption,
    min_interval: float | None = OpenAlexMinIntervalOption,
) -> None:
    """Fetch the OpenAlex profile of every author on the works in a cache.

    Collects each distinct author ID on the DOI lookups in CACHE (search pages
    are skipped) and prints one tab-separated row per author: `id`,
    `display_name`, `alternatives` (the other spellings merged into the
    profile), and `orcid`. `id` is the one the work carries, so a row joins back
    to its works. An author whose profile is gone has only its `id`.

    Profiles are stored in CACHE beside the works, one request per author not
    yet cached, so a re-run answers from disk and an interrupted run resumes
    where it stopped. A miss falls back, read-only, to the shared cache, as in
    `verify`.

    Two IDs whose names match in full are one person split across two profiles
    or two namesakes. The summary counts such pairs, and `--same-names` prints
    them (`id_a`, `name_a`, `id_b`, `name_b`) in place of the table, at no
    further request; `author-fragments` on either ID gathers the evidence for a
    pair.
    """
    _require_file(cache)
    # The file is decoded once: the client answers from the same replay the
    # author IDs are read from, so a superseded lookup contributes no author.
    primary = JsonlCache(cache)
    ids = author_ids_on(primary.items())
    if not ids:
        typer.echo(f"no OpenAlex DOI lookups with linked authors in {cache}", err=True)
        return
    fallback = _shared_fallback("openalex", cache, cache_dir, no_fallback)
    client = OpenAlexClient(
        cache=primary
        if fallback is None
        else LayeredCache(primary, JsonlCache(fallback)),
        mailto=mailto,
        api_key=api_key,
        **_client_kwargs(max_retries, min_interval),
    )
    typer.echo(f"{len(ids)} distinct author(s) on the works in {cache}", err=True)
    if not same_names:
        typer.echo("id\tdisplay_name\talternatives\torcid")
    missing = 0
    profiles: dict[str, AuthorProfile] = {}
    for done, author_id in enumerate(ids):
        try:
            profile = openalex_to_author(client.lookup_author(author_id))
        except requests.RequestException as exc:
            _stopped(exc, f" after {done} of {len(ids)}")
        if profile is None:
            missing += 1
            if not same_names:
                typer.echo(f"{author_id}\t\t\t")
            continue
        profiles[author_id] = profile
        if same_names:
            continue
        # Some recorded spellings hold a line break; a row stays one line.
        name = _one_line(profile.display_name or "")
        others = [_one_line(alt) for alt in profile.display_name_alternatives]
        cells = (
            author_id,  # as the work carries it, not `profile.id`
            name,
            "; ".join(alt for alt in others if alt != name),
            profile.orcid or "",
        )
        typer.echo("\t".join(cells))
    pairs = same_name_pairs(profiles.items())
    if same_names:
        typer.echo("id_a\tname_a\tid_b\tname_b")
        for a, b in pairs:
            names = (_one_line(profiles[label].display_name or "") for label in (a, b))
            name_a, name_b = names
            typer.echo("\t".join((a, name_a, b, name_b)))
    calls = client.network_calls
    typer.echo(
        f"Done: {calls} network call(s), {len(ids) - calls} cache hit(s), "
        f"{missing} not found.",
        err=True,
    )
    if pairs and not same_names:
        typer.echo(
            f"{len(pairs)} pair(s) of author IDs have names that match in full; "
            "list them with --same-names.",
            err=True,
        )


def _credits(value: float) -> str:
    """A credit balance for the summary line: whole when it is whole."""
    return str(int(value)) if value == int(value) else str(value)


def _fragment_summary(report: FragmentReport) -> list[str]:
    """The stderr lines that sum up an `author-fragments` run."""
    counts = report.counts()
    lines = []
    if not report.searches and not report.queries_skipped:
        lines.append(
            "No name search made: no spelling of the anchor's name has two full "
            "words, so no other profile was looked for."
        )
    for search in report.searches:
        count, returned = search["count"], search["returned"]
        if isinstance(count, int) and count > returned:
            lines.append(
                f"Search {search['query']!r} returned {returned} of {count} "
                "profiles: the candidates are incomplete."
            )
    read, total = report.anchor_works, report.anchor_works_total
    if read is not None and total is not None and total > read:
        lines.append(
            f"Compared the first {read} of the anchor's {total} works: "
            "a duplicate title among the rest is not found."
        )
    if report.queries_skipped:
        lines.append(
            f"{report.queries_skipped} more name search(es) not made; "
            "raise --max-searches."
        )
    verdicts = ", ".join(
        f"{counts[key]} {key}"
        for key in ("likely-fragment", "possible", "different", "unchecked")
    )
    lines.append(
        f"{counts['profiles_searched']} profile(s) searched: {verdicts}, "
        f"{counts['different_orcid']} with a different ORCID, "
        f"{counts['name_mismatch']} with another name."
    )
    if counts["unchecked"]:
        lines.append("Raise --max-candidates to compare the unchecked profiles' works.")
    cut_short = sum(c.assessment.works_cut_short for c in report.candidates)
    if cut_short:
        lines.append(
            f"{cut_short} candidate(s) have more works than the first page "
            "compared; `works_total` in the evidence gives the count."
        )
    spent = ""
    before, after = report.credits_before, report.credits_after
    if before is not None and after is not None:
        spent = f"; credits {_credits(before)} -> {_credits(after)}"
    lines.append(
        f"Done: {len(report.searches)} search(es), {report.works_lists} works "
        f"list(s), {report.network_calls} network call(s){spent}."
    )
    return lines


@app.command("author-fragments")
def author_fragments(
    author_id: str = typer.Argument(
        ...,
        metavar="ID",
        help="OpenAlex author ID (A5012345678) or ORCID, bare or as a URL.",
    ),
    max_searches: int = typer.Option(
        DEFAULT_MAX_SEARCHES,
        "--max-searches",
        min=0,
        help="Most name searches to make. Each costs ten times a works list.",
    ),
    max_candidates: int = typer.Option(
        DEFAULT_MAX_CANDIDATES,
        "--max-candidates",
        min=0,
        help="Most candidates whose works are compared, one works list each: "
        "full-name matches first, then the smallest profiles. "
        "The rest are reported `unchecked`.",
    ),
    everything: bool = typer.Option(
        False,
        "--all",
        help="List the `unchecked` and `different` candidates too, "
        "not only their counts.",
    ),
    refresh: bool = typer.Option(
        False,
        "--refresh",
        help="Fetch the searches and works lists again in place of the cached "
        "ones, which predate any profile OpenAlex has split or merged since.",
    ),
    cache: Path | None = OpenAlexCacheOption,
    cache_dir: Path | None = CacheDirOption,
    mailto: str | None = OpenAlexMailtoOption,
    api_key: str | None = ApiKeyOption,
    max_retries: int | None = OpenAlexMaxRetriesOption,
    min_interval: float | None = OpenAlexMinIntervalOption,
) -> None:
    """Find other OpenAlex profiles that may be the same author as ID.

    OpenAlex can split one person across several author IDs. This searches for
    profiles under a compatible name (any order, initials, diacritics folded),
    rules out those with a different ORCID, and compares the works of the
    rest with the anchor's. Each candidate gets a verdict and its evidence:

    - `likely-fragment`: the same ORCID (whatever the name), a work with the
      title of one of the anchor's on another record, or co-authors in common.
    - `possible`: the name and a field or an institution match; the works
      neither confirm nor rule it out.
    - `different`: a different ORCID, works outside the anchor's years, or
      nothing in common.
    - `unchecked`: the name matches and --max-candidates stopped short of it.

    Prints JSON: the anchor, the searches made, the `likely-fragment` and
    `possible` candidates (every candidate with --all), counts, and the
    requests and credits spent. For a duplicate title, `doi_on` says which
    record carries the DOI. A summary goes to stderr.

    A report to read, never a merge: a name match alone is at most `possible`.
    Everything is cached, so a re-run is free and an interrupted run resumes.
    """
    with _report_errors(ValueError, code=2):
        author_path(author_id)
    client = _openalex_client(
        cache, cache_dir, mailto, api_key, max_retries, min_interval
    )
    try:
        report = find_fragments(
            client,
            author_id,
            max_searches=max_searches,
            max_candidates=max_candidates,
            refresh=refresh,
        )
    except requests.RequestException as exc:
        _stopped(exc)
    if report is None:
        typer.echo(f"not found: {author_id}", err=True)
        raise typer.Exit(code=1)
    _emit(report.as_dict(everything=everything))
    for line in _fragment_summary(report):
        typer.echo(line, err=True)


# --- people and organizations ------------------------------------------------


@app.command("orcid")
def orcid_cmd(
    orcid_id: str = typer.Argument(
        ..., metavar="ID", help="ORCID iD, bare or as an orcid.org URL."
    ),
    name: str | None = typer.Option(
        None,
        "--name",
        help="The person the iD is given for; the record's names are compared with it.",
    ),
    offline: bool = typer.Option(
        False, "--offline", help="Check the check digit only; make no request."
    ),
    refresh: bool = typer.Option(
        False, "--refresh", help="Fetch the record again in place of the cached one."
    ),
    cache: Path | None = typer.Option(
        None, "--cache", help=_CACHE_HELP.format(source="orcid")
    ),
    cache_dir: Path | None = CacheDirOption,
    max_retries: int | None = OrcidMaxRetriesOption,
    min_interval: float | None = OrcidMinIntervalOption,
) -> None:
    """Check an ORCID iD: its check digit, its record, and the record's names.

    Prints JSON: the iD as given, its `url`, a `verdict`, a `detail`, and the
    record's public `names` (given, family, credit, and other names). The
    verdicts:

    - `bad-checksum`: not a well-formed iD, or its check digit disagrees.
    - `not-found`: ORCID has no record for it.
    - `name-mismatch`: the record's family name is not the name's.
    - `name-partial`: the family name matches and the rest differs, or the
      names only share a word, or an other name on the record matches while
      the family name does not.
    - `name-absent`: the record hides its names or shows no family name.
    - `error`: the request failed; re-run it.
    - `ok`: the names match (offline: the check digit passes; with no
      --name: the record exists).

    Exits 1 on `bad-checksum`, `not-found`, `name-mismatch`, and `error`.
    The request is anonymous and the record is cached; `--offline` makes no
    request and writes nothing.
    """
    client = None
    if not offline:
        client = OrcidClient(
            cache_path=_cache_path("orcid", cache, cache_dir),
            **_client_kwargs(max_retries, min_interval),
        )
    check = verify_orcid(orcid_id, name, client, offline=offline, refresh=refresh)
    _emit(check.as_dict())
    if check.verdict in FINDINGS or check.verdict is OrcidVerdict.ERROR:
        raise typer.Exit(code=1)


def _person_summary(report: PersonReport) -> list[str]:
    """The stderr lines that sum up a `person` run."""
    returned = len(report.candidates)
    read = [c for c in report.candidates if c.works_read is not None]
    lines = []
    if report.count is not None and report.count > returned:
        lines.append(
            f"OpenAlex matched {report.count} profiles; {returned} returned "
            "(raise --rows for more)."
        )
    skipped = sum(c.institution_match is False for c in report.candidates)
    if skipped:
        lines.append(
            f"{skipped} profile(s) outside {report.institution!r} listed "
            "without their works."
        )
    unread = returned - len(read) - skipped
    if unread > 0:
        lines.append(
            f"{unread} profile(s) past --max-candidates listed without their works."
        )
    cut = sum(c.works_cut_short for c in read)
    if cut:
        lines.append(
            f"{cut} candidate(s) have more works than the first page read; "
            "`works_total` gives the count, and a recent or shared work past "
            "the page is not found."
        )
    lines.append(
        f"Done: {returned} profile(s), {len(read)} read in full, "
        f"{report.network_calls} network call(s)."
    )
    return lines


@app.command("person")
def person_cmd(
    name: str = typer.Argument(..., metavar="NAME", help="The person's name."),
    institution: str | None = typer.Option(
        None,
        "--institution",
        help="One or more whole words of an institution name. Profiles whose "
        "last known institutions contain them, in order, are read first; the "
        "rest are listed without their works.",
    ),
    since: int | None = typer.Option(
        None, "--since", help="List recent works from this year on."
    ),
    coauthor_of: list[str] | None = typer.Option(
        None,
        "--coauthor-of",
        help="A person whose works shared with each candidate are listed (repeatable).",
    ),
    rows: int = typer.Option(
        DEFAULT_ROWS,
        "--rows",
        min=1,
        max=200,
        help="Profiles to ask the name search for. A search costs ten times a "
        "works list.",
    ),
    max_candidates: int = typer.Option(
        DEFAULT_PERSON_CANDIDATES,
        "--max-candidates",
        min=0,
        help="Most candidates whose profile and works are read, one works list each.",
    ),
    recent: int = typer.Option(
        DEFAULT_RECENT, "--recent", min=0, help="Recent works to list per candidate."
    ),
    cache: Path | None = OpenAlexCacheOption,
    cache_dir: Path | None = CacheDirOption,
    mailto: str | None = OpenAlexMailtoOption,
    api_key: str | None = ApiKeyOption,
    max_retries: int | None = OpenAlexMaxRetriesOption,
    min_interval: float | None = OpenAlexMinIntervalOption,
) -> None:
    """List the OpenAlex author profiles under a name, with what tells them apart.

    Prints JSON: the query, the number of profiles OpenAlex matched, and each
    candidate with its ORCID, last known institutions, works count, how well
    its names match NAME (`name_match` over every spelling,
    `display_name_match` for the preferred one), and whether it matches
    --institution. For the leading candidates it also gives the profile's
    topics, the most recent works read (from --since on), and, per
    --coauthor-of name, the works the two share.

    Works come from the first page of a candidate's works list (200 works);
    `works_cut_short` marks a profile with more. A summary goes to stderr.

    A report, never an answer: a name search returns namesakes, and choosing
    one is the reader's call. Everything is cached, so a re-run is free.
    """
    client = _openalex_client(
        cache, cache_dir, mailto, api_key, max_retries, min_interval
    )
    try:
        report = find_person(
            client,
            name,
            institution=institution,
            since=since,
            coauthors=coauthor_of or [],
            rows=rows,
            max_candidates=max_candidates,
            recent=recent,
        )
    except requests.RequestException as exc:
        _stopped(exc)
    if not report.candidates:
        typer.echo(f"no OpenAlex profile: {name}", err=True)
        raise typer.Exit(code=1)
    _emit(report.as_dict())
    for line in _person_summary(report):
        typer.echo(line, err=True)


@app.command("ror")
def ror_cmd(
    name: str = typer.Argument(
        ...,
        metavar="ORGANIZATION",
        help="An organization name, or a whole affiliation string.",
    ),
    rows: int = typer.Option(
        5, "--rows", min=1, help="Candidates to print (ROR returns up to 10)."
    ),
    refresh: bool = typer.Option(
        False, "--refresh", help="Ask ROR again in place of the cached answer."
    ),
    cache: Path | None = typer.Option(
        None, "--cache", help=_CACHE_HELP.format(source="ror")
    ),
    cache_dir: Path | None = CacheDirOption,
    client_id: str | None = typer.Option(
        None,
        "--client-id",
        envvar="ROR_CLIENT_ID",
        help="ROR client id, which raises the rate limit (also ROR_CLIENT_ID "
        "env, .env, or the user config).",
    ),
    max_retries: int | None = RorMaxRetriesOption,
    min_interval: float | None = RorMinIntervalOption,
) -> None:
    """Match an organization name to ROR records.

    Sends ORGANIZATION to ROR's affiliation matcher, which also parses a
    whole affiliation ("Dept. of Physics, Example University, City"). Prints
    JSON: the `query`, the ROR id ROR marked `chosen` (null when it chose
    none), and the ranked `candidates`, each with its ROR id, name, website,
    domains, country, `score`, `matching_type`, `chosen`, status, types,
    aliases, and the Wikidata QID ROR records.

    A name match is not identity: read the evidence before taking a
    candidate ROR did not choose. Exits 1 when ROR returns no candidate.
    Anonymous requests are paced at one per six seconds; a client id lifts
    that.
    """
    client = RorClient(
        cache_path=_cache_path("ror", cache, cache_dir),
        client_id=client_id,
        **_client_kwargs(max_retries, min_interval),
    )
    with _report_errors(requests.RequestException):
        candidates = client.match_affiliation(name, refresh=refresh)
    if not candidates:
        typer.echo(f"no ROR match: {name}", err=True)
        raise typer.Exit(code=1)
    chosen = next((c.ror_id for c in candidates if c.chosen), None)
    _emit(
        {
            "query": name,
            "chosen": chosen,
            "candidates": [c.as_dict() for c in candidates[:rows]],
        }
    )


@app.command("wikidata")
def wikidata_cmd(
    name: str = typer.Argument(
        ..., metavar="ORGANIZATION", help="An organization name."
    ),
    rows: int = typer.Option(
        5, "--rows", min=1, max=50, help="Search hits to read (at most 50)."
    ),
    refresh: bool = typer.Option(
        False,
        "--refresh",
        help="Search and fetch the items again in place of the cached ones.",
    ),
    cache: Path | None = typer.Option(
        None, "--cache", help=_CACHE_HELP.format(source="wikidata")
    ),
    cache_dir: Path | None = CacheDirOption,
    max_retries: int | None = WikidataMaxRetriesOption,
    min_interval: float | None = WikidataMinIntervalOption,
) -> None:
    """Find Wikidata items for an organization name.

    Searches item labels and aliases, then reads each hit's official website
    (P856), country (P17), and ROR id (P6782). Prints JSON: the `query` and
    the `candidates` in search rank order, each with its QID, `url`, label,
    description, `match_type` (`label` or `alias`) and `match_text`,
    `website`, `countries`, and `ror_id`.

    A label match is not identity: a short name can rank a town above the
    organization meant, so read the description and country before taking a
    hit. Exits 1 when nothing matches. At most three requests, each cached.
    """
    client = WikidataClient(
        cache_path=_cache_path("wikidata", cache, cache_dir),
        **_client_kwargs(max_retries, min_interval),
    )
    with _report_errors(requests.RequestException):
        candidates = client.lookup(name, rows, refresh=refresh)
    if not candidates:
        typer.echo(f"no Wikidata match: {name}", err=True)
        raise typer.Exit(code=1)
    _emit({"query": name, "candidates": [c.as_dict() for c in candidates]})


def _wb_lines(number: int, doc: WbDocument) -> list[str]:
    """One document as indented `label  value` lines under its title."""
    doc_type = doc.doc_type
    if doc.major_type and doc.major_type != doc_type:
        doc_type = f"{doc_type} ({doc.major_type})" if doc_type else doc.major_type
    series = doc.series
    if series and doc.series_number:
        series = f"{series}, no. {doc.series_number}"
    volume = None
    if doc.total_volumes and doc.total_volumes != "1":
        volume = f"{doc.volume or '?'} of {doc.total_volumes}"
    rows: list[tuple[str, str | None]] = [
        ("report", doc.report_number),
        ("type", doc_type),
        ("date", doc.date),
        ("series", series),
        ("volume", volume),
        ("authors", "; ".join(doc.authors) or "none recorded"),
        ("owner", doc.owner),
        ("doi", ", ".join(doc.dois) or None),
        ("guid", doc.guid),
        ("url", doc.url),
        ("pdf", doc.pdfurl),
        ("text", doc.txturl),
    ]
    lines = [f"{number}. {doc.title or '(no title)'}"]
    lines += [f"   {label:<8} {value}" for label, value in rows if value]
    return lines


@app.command("worldbank")
def worldbank_cmd(
    terms: str | None = typer.Argument(
        None, metavar="[TERMS]", help="Title words or other free text to search for."
    ),
    report: str | None = typer.Option(
        None,
        "--report",
        help="Report number, such as WPS9852 (spaces are dropped before sending).",
    ),
    guid: str | None = typer.Option(
        None,
        "--guid",
        help="A document's guid, or a documents.worldbank.org link: curated/... "
        "(landing page, PDF, or text file) or documentdetail/....",
    ),
    rows: int | None = typer.Option(
        None, "--rows", min=1, help="Documents to ask for in a search (default 10)."
    ),
    as_json: bool = typer.Option(
        False, "--json", help="Print the parsed records as JSON."
    ),
    offline: bool = typer.Option(
        False, "--offline", help="Answer from the cache only; make no request."
    ),
    refresh: bool = typer.Option(
        False, "--refresh", help="Ask the catalog again in place of the cached answer."
    ),
    cache: Path | None = typer.Option(
        None, "--cache", help=_CACHE_HELP.format(source="worldbank")
    ),
    cache_dir: Path | None = CacheDirOption,
    max_retries: int | None = WorldBankMaxRetriesOption,
    min_interval: float | None = WorldBankMinIntervalOption,
) -> None:
    """Search the World Bank Documents & Reports catalog.

    TERMS searches the full text; `--report` filters on the report number;
    the two combine. `--guid` takes a guid or a document link and finds the
    one document behind it, and cannot be combined with either or with
    `--rows`. Prints each
    document's title, report number, type, date, series, authors, owning
    unit, DOIs, and links; `--json` prints `query`, `total`, and the parsed
    `documents`.

    A title search returns candidates, not an answer: titles repeat across
    series, languages, and volumes. Only a guid or a link identifies a
    document. `authors` is empty when the catalog records none; the owning
    unit is printed beside it. Exits 1 when nothing matches, or with
    `--offline` when the request is not cached.
    """
    has_search = bool((terms and terms.split()) or (report and report.split()))
    if guid is not None and (has_search or rows is not None):
        typer.echo(
            "Error: --guid cannot be combined with TERMS, --report, or --rows",
            err=True,
        )
        raise typer.Exit(code=2)
    if guid is None and not has_search:
        typer.echo("Error: give TERMS, --report, or --guid", err=True)
        raise typer.Exit(code=2)
    if guid is not None and guid_from(guid) is None:
        typer.echo(f"Error: not a World Bank document guid or link: {guid}", err=True)
        raise typer.Exit(code=2)
    client = WorldBankClient(
        cache_path=_cache_path("worldbank", cache, cache_dir),
        **_client_kwargs(max_retries, min_interval),
    )
    query: dict[str, str | None]
    try:
        if guid is not None:
            query = {"guid": guid}
            with _report_errors(requests.RequestException):
                found = client.by_guid(guid, refresh=refresh, offline=offline)
            documents = [found] if found is not None else []
            total = len(documents)
        else:
            query = {"terms": terms, "report": report}
            with _report_errors(requests.RequestException):
                page = client.search_page(
                    terms,
                    report,
                    10 if rows is None else rows,
                    refresh=refresh,
                    offline=offline,
                )
            documents = parse_wds(page)
            raw_total = page.get("total")
            total = raw_total if isinstance(raw_total, int) else len(documents)
    except NotCachedError:
        typer.echo("not in the cache (run without --offline to ask)", err=True)
        raise typer.Exit(code=1) from None
    label = guid if guid is not None else " ".join(v for v in (terms, report) if v)
    if not documents:
        typer.echo(f"no World Bank document: {label}", err=True)
        raise typer.Exit(code=1)
    if as_json:
        _emit(
            {
                "query": query,
                "total": total,
                "documents": [doc.as_dict() for doc in documents],
            }
        )
        return
    typer.echo(f"{len(documents)} of {total} documents")
    for number, doc in enumerate(documents, 1):
        typer.echo("")
        for line in _wb_lines(number, doc):
            typer.echo(line)


def _pmc_lines(version: PmcVersion) -> list[str]:
    """One version as indented `label  value` lines under its id."""
    rows: list[tuple[str, str | None]] = [
        ("title", version.title),
        ("citation", version.citation),
        ("license", version.license or "none recorded"),
        ("pdf", version.pdf_url),
        ("xml", version.xml_url),
        ("text", version.text_url),
    ]
    retracted = ", RETRACTED" if version.retracted else ""
    lines = [f"{version.pmcid}.{version.number}: {version.version}{retracted}"]
    lines += [f"   {label:<8} {value}" for label, value in rows if value]
    return lines


@app.command("pmc")
def pmc_cmd(
    article: str = typer.Argument(
        ...,
        metavar="PMCID",
        help="A PMCID such as PMC12710897, or the article's link at PubMed "
        "Central or Europe PMC.",
    ),
    as_json: bool = typer.Option(
        False, "--json", help="Print the versions and their locations as JSON."
    ),
    refresh: bool = typer.Option(
        False, "--refresh", help="Ask the store again in place of the cached answer."
    ),
    cache: Path | None = typer.Option(
        None, "--cache", help=_CACHE_HELP.format(source="pmc")
    ),
    cache_dir: Path | None = CacheDirOption,
    max_retries: int | None = PmcMaxRetriesOption,
    min_interval: float | None = PmcMinIntervalOption,
) -> None:
    """Find an article's full-text files in NCBI's PMC Cloud Service.

    Prints each version the store holds: whether it is the published article,
    an accepted manuscript, or a submitted preprint; whether it is retracted;
    its license; and the addresses of its PDF, XML, and plain text. `--json`
    prints the `pmcid`, the `versions`, and the PDF and XML `locations`, best
    first. No full text is fetched.

    These addresses are for programs. A link to PubMed Central's website is
    for a person in a browser, and NCBI forbids systematic download from it.
    Exits 1 when the store lacks the article, as it does most of those whose
    only open copy is a PubMed Central page.
    """
    pmcid = normalize_pmcid(article)
    if pmcid is None:
        typer.echo(f"Error: not a PMCID or a PubMed Central link: {article}", err=True)
        raise typer.Exit(code=2)
    client = PmcClient(
        cache_path=_cache_path("pmc", cache, cache_dir),
        **_client_kwargs(max_retries, min_interval),
    )
    with _report_errors(requests.RequestException, ValueError):
        versions = client.versions(pmcid, refresh=refresh)
    if not versions:
        typer.echo(f"not in the PMC Cloud Service: {pmcid}", err=True)
        raise typer.Exit(code=1)
    if as_json:
        _emit(
            {
                "pmcid": pmcid,
                "versions": [v.as_dict() for v in versions],
                "locations": [asdict(loc) for loc in pmc_locations(versions)],
            }
        )
        return
    for number, version in enumerate(versions):
        if number:
            typer.echo("")
        for line in _pmc_lines(version):
            typer.echo(line)


def _age(seconds: float) -> str:
    """A rough age for a snapshot."""
    if seconds < 0:
        return "in the future"
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)}m ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h ago"
    return f"{int(seconds // 86400)}d ago"


@app.command("ratelimit")
def ratelimit(
    source: str = typer.Option(
        "openalex", "--source", help="Which API's quota to report."
    ),
    refresh: bool = typer.Option(
        False,
        "--refresh",
        help="Ask the API now instead of reporting the last headers seen. "
        "Costs one request (zero credits on OpenAlex). Implied when nothing "
        "is recorded yet.",
    ),
    cache: Path | None = typer.Option(
        None, "--cache", help="JSONL cache holding the snapshot."
    ),
    cache_dir: Path | None = CacheDirOption,
    mailto: str | None = typer.Option(
        None,
        "--mailto",
        help="Contact email sent with the request "
        "(also <SOURCE>_MAILTO env or config.toml).",
    ),
    api_key: str | None = ApiKeyOption,
) -> None:
    """Report what the source last said about your remaining quota.

    Reads the newest quota headers stored in the cache, at no cost. `--refresh`
    issues one request for a current reading, as does a first run.
    """
    if source not in ("openalex", "crossref"):
        typer.echo(f"Error: unknown source {source!r} (openalex or crossref)", err=True)
        raise typer.Exit(code=2)
    # The configured contact, retries, and pacing, as any other command uses:
    # Crossref's pool, and so its quota, follows the contact.
    knobs = _source_client_kwargs(source, None, None, mailto)
    path = _cache_path(source, cache, cache_dir)
    client: OpenAlexClient | CrossrefClient
    if source == "openalex":
        client = OpenAlexClient(cache_path=path, api_key=api_key, **knobs)
    else:
        client = CrossrefClient(cache_path=path, **knobs)

    snapshot = client.rate_limit
    headers = snapshot.get("headers") if isinstance(snapshot, dict) else None
    # With nothing stored, a cached reading can't answer; fetch one.
    if refresh or not isinstance(headers, dict) or not headers:
        snapshot = client.refresh_rate_limit()
        headers = snapshot.get("headers") if isinstance(snapshot, dict) else None
    if not isinstance(headers, dict) or not headers:
        typer.echo(f"{source}: the API returned no quota headers")
        return
    ts = snapshot.get("ts") if isinstance(snapshot, dict) else None
    when = _age(time.time() - ts) if isinstance(ts, (int, float)) else "age unknown"
    typer.echo(f"{source}  (recorded {when})")
    width = max(len(name) for name in headers)
    for name in sorted(headers):
        typer.echo(f"  {name:<{width}}  {headers[name]}")


# --- bib parsing & verification --------------------------------------------


@app.command("bib-to-table")
def bib_to_table_cmd(
    bib_file: Path,
    csv_out: bool = typer.Option(
        False, "--csv", help="Output CSV to stdout instead of a polars table."
    ),
    fields: str | None = typer.Option(
        None,
        "--fields",
        help="Comma-separated list of additional columns to include "
        "(besides key/entry_type). Default: all fields present in the file.",
    ),
) -> None:
    """Tabulate a `.bib` file into a wide table (one row per entry).

    `--csv` writes CSV to stdout; `--fields` filters columns (`key` and
    `entry_type` are always shown).
    """
    import polars as pl

    from citefinder.bib_table import bib_to_table

    _require_file(bib_file)

    with _report_errors(ValueError):
        df = bib_to_table(bib_file.read_text())

    if fields:
        # `dict.fromkeys` keeps order and drops repeats.
        requested = (f.strip() for f in fields.split(","))
        wanted = dict.fromkeys(["key", "entry_type", *requested])
        present = [c for c in wanted if c in df.columns]
        df = df.select(present)

    if csv_out:
        sys.stdout.write(df.write_csv())
    else:
        pl.Config.set_tbl_rows(max(len(df), 50))
        pl.Config.set_tbl_width_chars(180)
        pl.Config.set_fmt_str_lengths(80)
        print(df)


@app.command("table-to-bib")
def table_to_bib_cmd(
    csv_file: Path,
    out: Path | None = typer.Option(
        None, "--out", help="Write `.bib` here. Defaults to stdout."
    ),
) -> None:
    """Convert a CSV (from `bib-to-table --csv`) back into a `.bib` file.

    The CSV needs `key` and `entry_type` columns; the rest become bib fields,
    with empty cells treated as absent. Fields follow the CSV's column order.
    """
    import polars as pl

    from citefinder.bib_table import table_to_bib

    _require_file(csv_file)

    # `infer_schema_length=0` keeps every column a string so values round-trip verbatim.
    df = pl.read_csv(csv_file, infer_schema_length=0)
    with _report_errors(ValueError):
        bib = table_to_bib(df)
    if out:
        out.write_text(bib)
    else:
        sys.stdout.write(bib)


@app.command()
def verify(
    bib_file: Path,
    source: Literal["crossref", "openalex"] = typer.Option(
        "openalex",
        "--source",
        help="Metadata source to verify against.",
        case_sensitive=False,
    ),
    mailto: str | None = typer.Option(
        None,
        "--mailto",
        help="Contact email for the source: Crossref's polite pool, no measured "
        "effect on OpenAlex (also <SOURCE>_MAILTO env or config.toml).",
    ),
    out: Path | None = typer.Option(
        None,
        "--out",
        help="Output dir (default: <cache-dir>/<bib-dir>[-<bib-stem>]/<source>/). "
        "Overrides --cache-dir.",
    ),
    cache_dir: Path | None = VerifyCacheDirOption,
    max_retries: int | None = typer.Option(
        None,
        "--max-retries",
        min=0,
        help=_MAX_RETRIES_HELP.format(env="<SOURCE>_MAX_RETRIES"),
    ),
    min_interval: float | None = typer.Option(
        None,
        "--min-interval",
        min=0.0,
        help=_MIN_INTERVAL_HELP.format(
            default=_VERIFY_MIN_INTERVAL_DEFAULT, env="<SOURCE>_MIN_INTERVAL"
        ),
    ),
    no_fallback: bool = NoFallbackOption,
    books: bool = typer.Option(
        False,
        "--books",
        help="Check @book/@inbook/@incollection entries with an `isbn` against "
        "Open Library and the Library of Congress instead of the source; "
        "entries without one get Open Library candidates.",
    ),
) -> None:
    """Verify a `.bib` against Crossref or OpenAlex.

    Looks up each entry's `doi` directly, else searches: Crossref by author +
    title + year, OpenAlex by title alone, with the author and year checked
    against each hit. Writes a JSONL response cache and `results.json` to the
    output dir.

    With `--books`, a book entry with an `isbn` and no `doi` is checked against
    its catalog record (`method=isbn`), and `results.json` gains per-entry
    `suggestions`.

    A miss in the per-run cache falls back, read-only, to the shared cache
    that `cache merge` maintains.
    """
    _require_file(bib_file)

    if out is not None:
        out_dir = _anchor_or_exit(out, Path.cwd())
    else:
        also = ", or name this run's output folder with --out"
        out_dir = _bib_dir(bib_file, cache_dir, also) / source
    out_dir.mkdir(parents=True, exist_ok=True)

    cache_path = resolve_cache_path(source, out_dir)
    fallback = _shared_fallback(source, cache_path, cache_dir, no_fallback)
    knobs = _source_client_kwargs(source, max_retries, min_interval, mailto)
    if source == "crossref":
        client = CrossrefClient(cache_path=cache_path, fallback_cache=fallback, **knobs)
        src = Source(name="crossref", client=client)
    else:
        client = OpenAlexClient(cache_path=cache_path, fallback_cache=fallback, **knobs)
        src = Source(name="openalex", client=client)

    lookup = None
    if books:
        lookup = _book_lookup(
            cache_dir,
            None,
            None,
            None,
            out_dir=out_dir,
            fallback=not no_fallback,
        )

    entries = parse_entries(bib_file.read_text())
    starting_cache_size = src.cache_size()
    typer.echo(f"Parsed {len(entries)} entries from {bib_file}")
    typer.echo(f"Source: {source}" + (" (+ books: openlibrary, loc)" if books else ""))
    typer.echo(f"Cache: {cache_path} ({starting_cache_size} entries pre-loaded)")
    if fallback is not None:
        typer.echo(f"Fallback: {fallback} ({src.fallback_size() or 0} entries)")
    typer.echo()

    status_counts: Counter[str] = Counter()
    results: list[Result] = []
    width = len(str(len(entries)))
    t0 = time.monotonic()

    def network_calls() -> int:
        return src.network_calls + (lookup.network_calls if lookup else 0)

    def cache_hits() -> int:
        return src.cache_hits + (lookup.cache_hits if lookup else 0)

    def retries() -> int:
        return src.retries + (lookup.retries if lookup else 0)

    for i, entry in enumerate(entries, 1):
        calls_before, hits_before = network_calls(), cache_hits()
        typer.echo(f"  [{i:>{width}}/{len(entries)}] {entry.key:<30}", nl=False)
        r = verify_entry(entry, src, lookup)
        results.append(r)
        # An entry is `net` when any of its lookups reached the network, `hit`
        # when the cache answered them all, and `n/a` when it made none (a
        # DataCite DOI Crossref never has, a name that would not parse).
        if network_calls() > calls_before:
            net_or_hit = "net"
        elif cache_hits() > hits_before:
            net_or_hit = "hit"
        else:
            net_or_hit = "n/a"
        status_counts[r.status] += 1
        sim = f"{r.similarity:.2f}" if r.similarity is not None else "  - "
        running = " ".join(f"{k}={v}" for k, v in sorted(status_counts.items()))
        typer.echo(f" {r.status:<14} {r.method:<7} sim={sim} [{net_or_hit}]  {running}")

    elapsed = time.monotonic() - t0
    total_retries = retries()
    # Lookups, not entries: a book check makes several, a skipped entry none.
    typer.echo(
        f"\nDone in {elapsed:.1f}s — {network_calls()} network call(s), "
        f"{cache_hits()} cache hit(s), "
        f"{total_retries} retr{'y' if total_retries == 1 else 'ies'}."
    )
    typer.echo(
        "Final counts — "
        + ", ".join(f"{k}: {v}" for k, v in status_counts.most_common())
    )

    payload = {
        "bib_path": str(bib_file),
        "source": source,
        "results": [asdict(r) for r in results],
    }
    (out_dir / "results.json").write_text(_to_json(payload) + "\n")

    typer.echo(f"\nWrote {out_dir}/results.json")
    # A run answered wholly by the shared fallback has nothing of its own to cache.
    if cache_path.is_file():
        typer.echo(f"Lookups cached in {cache_path}")


# --- build-bib ---------------------------------------------------------------

# The command that caches the lookup a build is missing, per source.
_LOOKUP_COMMAND = {"crossref": "citefinder crossref doi", "openalex": "citefinder doi"}


def _report_build(build: Build) -> None:
    """Print a build's warnings, then every inferred field with its reason."""
    for warning in build.warnings:
        typer.echo(f"warning: {warning}", err=True)
    inferred = build.inferred()
    flagged = len({entry.doi for entry, _, _ in inferred})
    typer.echo(
        f"Inferred: {len(inferred)} field(s) on {flagged} of "
        f"{len(build.entries)} entries"
    )
    width = max((len(entry.key) for entry, _, _ in inferred), default=0)
    for entry, name, built in inferred:
        typer.echo(f"  {entry.key:<{width}}  {name:<10}  {built.reason}")


@app.command("build-bib")
def build_bib_cmd(
    bib_file: Path = typer.Argument(..., help="The `.bib` to write."),
    dois: Path | None = typer.Option(
        None,
        "--dois",
        help="DOI list, one per line "
        "(default: <cache-dir>/<bib-dir>[-<bib-stem>]/dois.txt).",
    ),
    overrides: Path | None = typer.Option(
        None,
        "--overrides",
        help="Checked corrections, as TOML "
        "(default: overrides.toml in the same directory, when present).",
    ),
    cache_dir: Path | None = BuildCacheDirOption,
    strict: bool = typer.Option(
        False,
        "--strict",
        help="Fail, and write nothing, when a field is inferred or the build "
        "has a warning.",
    ),
) -> None:
    """Build a `.bib` from cached Crossref and OpenAlex records.

    Reads the DOI list and the shared caches, with no network: a DOI whose
    lookup is not cached is an error that names the command to run. Crossref's
    fields are used where it has the DOI, OpenAlex's where it does not or
    lacks a field. Writes the bib, and `provenance.jsonl` in the bib's
    directory under the cache root: one line per entry saying where each field
    came from and whether it was copied, normalized, inferred, or overridden.

    Ends with every inferred field. Correct one in `overrides.toml` and it is
    labeled `override` on the next build.
    """
    side = _bib_dir(bib_file, cache_dir)
    root = _bib_root(cache_dir)
    dois_path = dois if dois is not None else side / "dois.txt"
    if not dois_path.is_file():
        typer.echo(
            f"Error: no DOI list at {dois_path} (one DOI per line; --dois names "
            "another file)",
            err=True,
        )
        raise typer.Exit(code=1)
    with _report_errors(OSError, ValueError, prefix=f"{dois_path}: "):
        listed = read_dois(dois_path.read_text(encoding="utf-8"))
    if not listed:
        typer.echo(f"Error: no DOIs in {dois_path}", err=True)
        raise typer.Exit(code=1)

    overrides_path = overrides if overrides is not None else side / "overrides.toml"
    if overrides is not None:
        _require_file(overrides_path, "--overrides ", code=2)
    corrections: list[Override] = []
    if overrides_path.is_file():
        with _report_errors(
            OSError, tomllib.TOMLDecodeError, ValueError, prefix=f"{overrides_path}: "
        ):
            corrections = load_overrides(overrides_path)

    lookups = {}
    for source in SOURCES:
        path = resolve_cache_path(source, root)
        rows = read_records(path) if path.is_file() else []
        lookups[source] = cached_lookups(rows, source)
    with _report_errors(ValueError):
        build = build_bib(listed, lookups["crossref"], lookups["openalex"], corrections)

    if build.missing:
        typer.echo(
            f"Error: {len(build.missing)} of {len(listed)} DOIs have no cached "
            "lookup; nothing written. Look them up, then build again:",
            err=True,
        )
        for doi, source in build.missing:
            typer.echo(
                f"  {_LOOKUP_COMMAND[source]} {shlex.quote(doi)} "
                f"--cache-dir {shlex.quote(str(root))}",
                err=True,
            )
        raise typer.Exit(code=1)

    found = {
        source: sum(
            1
            for entry in build.entries
            if (hit := entry.lookups.get(source)) is not None and hit.record is not None
        )
        for source in SOURCES
    }
    typer.echo(
        f"Built {len(build.entries)} entries from {dois_path} "
        f"(records: crossref {found['crossref']}, openalex {found['openalex']})"
    )
    if corrections:
        typer.echo(f"Overrides: {len(corrections)} from {overrides_path}")
    _report_build(build)

    if strict and (build.inferred() or build.warnings):
        typer.echo(
            f"Error: --strict: {len(build.inferred())} inferred field(s), "
            f"{len(build.warnings)} warning(s); nothing written",
            err=True,
        )
        raise typer.Exit(code=1)

    bib_file.parent.mkdir(parents=True, exist_ok=True)
    bib_file.write_text(render_bib(build.entries), encoding="utf-8")
    side.mkdir(parents=True, exist_ok=True)
    provenance = side / _PROVENANCE_NAME
    # Resolved once: the installed metadata is read on every call.
    version = package_version()
    provenance.write_text(
        "".join(
            json.dumps(provenance_row(entry, version), ensure_ascii=False) + "\n"
            for entry in build.entries
        ),
        encoding="utf-8",
    )
    typer.echo(f"\nWrote {bib_file}, {provenance}")


# --- config ------------------------------------------------------------------

# What a setting is when nothing sets it: the clients' own defaults.
_SETTING_DEFAULTS = {
    "OPENALEX_MAX_RETRIES": str(DEFAULT_MAX_RETRIES),
    "OPENALEX_MIN_INTERVAL": _MIN_INTERVAL_DEFAULT,
    "CROSSREF_MAX_RETRIES": str(DEFAULT_MAX_RETRIES),
    "OPENLIBRARY_MAX_RETRIES": str(DEFAULT_MAX_RETRIES),
    "OPENLIBRARY_MIN_INTERVAL": str(OPENLIBRARY_MIN_INTERVAL),
    "LOC_MAX_RETRIES": str(DEFAULT_MAX_RETRIES),
    "LOC_MIN_INTERVAL": str(LOC_MIN_INTERVAL),
    "ORCID_MAX_RETRIES": str(DEFAULT_MAX_RETRIES),
    "ORCID_MIN_INTERVAL": str(ORCID_MIN_INTERVAL),
    "ROR_MAX_RETRIES": str(DEFAULT_MAX_RETRIES),
    "WIKIDATA_MAX_RETRIES": str(DEFAULT_MAX_RETRIES),
    "WIKIDATA_MIN_INTERVAL": str(WIKIDATA_MIN_INTERVAL),
    "WORLDBANK_MAX_RETRIES": str(DEFAULT_MAX_RETRIES),
    "WORLDBANK_MIN_INTERVAL": str(WORLDBANK_MIN_INTERVAL),
    "PMC_MAX_RETRIES": str(DEFAULT_MAX_RETRIES),
    "PMC_MIN_INTERVAL": _MIN_INTERVAL_DEFAULT,
}


def _setting_default(env_name: str) -> str:
    """The value a setting takes when nothing sets it.

    Crossref's pacing default follows whether a `mailto` is configured, and
    ROR's whether a client id is.
    """
    if env_name == "CROSSREF_MIN_INTERVAL":
        polite = is_polite(os.environ.get("CROSSREF_MAILTO"))
        return str(CROSSREF_POLITE_MIN_INTERVAL if polite else CROSSREF_MIN_INTERVAL)
    if env_name == "ROR_MIN_INTERVAL":
        has_id = bool(os.environ.get("ROR_CLIENT_ID"))
        return str(ROR_CLIENT_MIN_INTERVAL if has_id else ROR_MIN_INTERVAL)
    return _SETTING_DEFAULTS.get(env_name, "(none)")


@app.command()
def drift(cache: Path) -> None:
    """Report keys the records in a JSONL cache carry that the models lack.

    Rows are grouped by the request host in their key into `crossref-work`,
    `crossref-search`, `openalex-work`, `openalex-search`, `openalex-author`,
    `openalex-author-search`, and `pmc-metadata`. Each undeclared dotted path
    is printed with the share of records carrying it, most common first.
    """
    _require_file(cache)
    drift_by_kind = cache_drift(read_records(cache))
    if not drift_by_kind:
        typer.echo("no crossref, openalex, or pmc records found")
        return
    for kind, (count, paths) in sorted(drift_by_kind.items()):
        typer.echo(f"{kind} ({count} records): {len(paths)} undeclared paths")
        for path, n in paths.most_common():
            typer.echo(f"  {n / count:4.0%}  {path}")


@app.command("config")
def config_cmd(cache_dir: Path | None = CacheDirOption) -> None:
    """Show each setting, where it came from, and the paths lookups would use.

    Each value is tagged with its source: `flag`, `env` (shell or `.env`),
    `project`, `user`, or `default`. Pass `--cache-dir` to preview a flag.
    """
    project = find_project_config()
    user = user_config_path()
    typer.echo(f"project config: {project or '(none)'}")
    typer.echo(f"user config:    {user if user.is_file() else f'(none: {user})'}")
    typer.echo()

    root = _cache_dir(cache_dir)
    if cache_dir is not None:
        source = "flag"
    elif root is not None:
        source = _config_sources.get("CITEFINDER_CACHE_DIR", "env")
    else:
        source = "default"
    rows = [("cache_dir", source, str(root) if root else "(unset)")]
    for env_name, (section, key) in ENV_KEYS.items():
        if section is None:
            continue
        raw = os.environ.get(env_name)
        if raw:
            # Never print a credential.
            value = "(set)" if key in CREDENTIAL_KEYS else raw
            source = _config_sources.get(env_name, "env")
        else:
            value = _setting_default(env_name)
            source = "default"
        rows.append((f"{section}.{key}", source, value))
    label_width = max(len(label) for label, _, _ in rows)
    for label, source, value in rows:
        typer.echo(f"{label:<{label_width}}  {source:<7}  {value}")

    typer.echo()
    for name in _SOURCES:
        typer.echo(f"{name + ' cache:':<19} {resolve_cache_path(name, root)}")
    if root is None:
        where = "(none: verify and build-bib need a cache_dir)"
    else:
        where = f"{root / '<bib-dir>[-<bib-stem>]'}/"
    typer.echo(f"{'bib files:':<19} {where}")


# --- cache maintenance ------------------------------------------------------
#
# Consolidation is always explicit: only `cache merge` merges anything.

ExtraOption = typer.Option(
    None,
    "--extra",
    help="Another cache file to merge in (repeatable): a copy from elsewhere, "
    "or a sync tool's conflicted duplicate. Rows are routed by their own host.",
)
KeepRecordsOption = typer.Option(
    False,
    "--keep-records",
    help="Never let a cached 404 supersede a real record, however new it is.",
)
WriteOption = typer.Option(
    False, "--write", help="Apply the merge. Without it, nothing is written."
)


def _cache_root(cache_dir: Path | None) -> Path:
    """The directory the cache commands read, or exit 1 when it is not one.

    A missing directory is an error, not an empty cache (a dropped mount or a typo).
    """
    root = _cache_dir(cache_dir) or default_cache_dir()
    if not root.is_dir():
        typer.echo(f"Error: {root}: not a directory", err=True)
        raise typer.Exit(code=1)
    return root


def _cache_files(root: Path) -> list[Path]:
    """Every JSONL cache under `root`, whatever its name.

    `build-bib`'s provenance file is JSONL too and lives under the same root;
    it is not a cache, and reading it as one warns on every line.
    """
    with _report_errors(OSError, prefix=f"cannot read {root}: "):
        found = sorted(root.rglob("*.jsonl"))
    return [path for path in found if path.name != _PROVENANCE_NAME]


def _labelled(pairs: list[tuple[str, object]]) -> None:
    width = max(len(label) for label, _ in pairs)
    for label, value in pairs:
        typer.echo(f"  {label:<{width}}  {value}")


def _when(ts: float | None) -> str:
    """A row timestamp as local ISO time, or the raw value if it is not one."""
    if ts is None:
        return "(none)"
    try:
        return datetime.fromtimestamp(ts).isoformat(timespec="seconds")
    except (OSError, OverflowError, ValueError):
        return str(ts)


def _report_merge(stats: MergeStats) -> None:
    """Print what a merge read and decided.

    The 404-versus-record counts print even at zero; the rest only when nonzero.
    """
    pairs: list[tuple[str, object]] = [
        ("rows read", stats.rows_read),
        ("distinct keys", stats.keys),
        ("duplicate rows dropped", stats.replaced),
        ("404s superseded by a record", stats.nulls_superseded),
        ("records superseded by a 404", stats.records_superseded),
    ]
    for label, value in (
        ("records kept over a newer 404", stats.records_kept),
        ("rows with no ts", stats.missing_ts),
        ("misrouted rows (host != file)", stats.misrouted),
        ("unroutable rows", stats.unroutable),
    ):
        if value:
            pairs.append((label, value))
    _labelled(pairs)


def _apply(rows: list[Any], target: Path, write: bool) -> None:
    if not write:
        typer.echo(f"  would write {target} ({len(rows)} lines); pass --write to apply")
        return
    with _report_errors(OSError, prefix=f"cannot write {target}: "):
        write_records(target, rows)
    typer.echo(f"  wrote {target} ({len(rows)} lines)")


@cache_app.command("stats")
def cache_stats_cmd(cache_dir: Path | None = CacheDirOption) -> None:
    """Inventory every JSONL cache under the cache directory.

    Recursive: the shared `<source>.jsonl` caches and every per-run `verify`
    cache are counted together. Rows are grouped by the host that answered
    them, not by file name. Distinct-key counts use the newest row per key.
    """
    root = _cache_root(cache_dir)
    paths = _cache_files(root)
    typer.echo(f"cache dir: {root}")
    typer.echo(f"files:     {len(paths)}")
    summary = summarize_caches(paths)
    if not summary:
        typer.echo("\nno cache rows found")
        return
    for name in sorted(summary):
        stats: SourceStats = summary[name]
        typer.echo(f"\n{name}")
        _labelled(
            [
                ("files", stats.files),
                ("rows", stats.rows),
                (
                    "distinct keys",
                    f"{stats.keys} ({stats.lookups} lookup(s), "
                    f"{stats.searches} search(es)"
                    + (
                        f", {stats.snapshots} quota snapshot(s)"
                        if stats.snapshots
                        else ""
                    )
                    + ")",
                ),
                ("cached 404s", stats.misses),
                ("rows with no ts", stats.missing_ts),
                ("newest fetch", _when(stats.newest_ts)),
            ]
        )


@cache_app.command("merge")
def cache_merge_cmd(
    cache_dir: Path | None = CacheDirOption,
    extra: list[Path] | None = ExtraOption,
    keep_records: bool = KeepRecordsOption,
    write: bool = WriteOption,
) -> None:
    """Consolidate every cache under the cache directory into the shared ones.

    Reads every `<cache-dir>/**/*.jsonl` and any `--extra` file, then rewrites
    `<cache-dir>/<source>.jsonl` with one line per key. Each row goes to the
    source its host names, wherever it was found. Across files the newest `ts`
    wins; within one file the later line does. Winners keep their own `ts`.

    Dry run by default. Only the shared files are rewritten, and they are
    inputs too: a row appended to one while the merge runs is lost. Per-run
    caches are never modified.
    """
    root = _cache_root(cache_dir)
    extras = [_anchor_or_exit(p, Path.cwd()) for p in extra or []]
    for path in extras:
        _require_file(path, label="--extra ", code=2)
    # A file named twice is read only once.
    inputs = _cache_files(root) + extras
    typer.echo(f"cache dir: {root}")
    # Read everything before writing: the targets are inputs too.
    merged = merge_sources(inputs, sources=_SOURCES, keep_records=keep_records)
    targets = {source: resolve_cache_path(source, root) for source in _SOURCES}
    stray = {source: strays(target) for source, target in targets.items()}
    for source, (rows, stats) in merged.items():
        typer.echo(f"\n{source} ({stats.files} file(s) read)")
        if not rows and not stray[source]:
            typer.echo("  no rows found")
            continue
        if not rows:
            # Its rows went to the sources that answered them; left as it is,
            # the next merge would find and rehome them again.
            typer.echo(
                f"  no rows of its own; {stray[source]} row(s) in "
                f"{targets[source].name} belong to another source"
            )
        else:
            _report_merge(stats)
        _apply(rows, targets[source], write)


@cache_app.command("compact")
def cache_compact_cmd(
    path: Path,
    keep_records: bool = KeepRecordsOption,
    write: bool = WriteOption,
) -> None:
    """Dedupe one JSONL cache to a single line per key, in place.

    The same merge as `cache merge` over one file. Rows from neither API are
    reported but kept, unlike a merge into a source's cache.

    Dry run by default. `--write` replaces the file atomically.
    """
    _require_file(path)
    rows, stats = merge_caches([path], keep_records=keep_records)
    typer.echo(f"{path}")
    _report_merge(stats)
    if not rows and path.stat().st_size:
        # Some other JSONL (a provenance file), or a cache damaged throughout:
        # compacting it would leave an empty file.
        typer.echo(
            "Error: no readable cache rows in a file that is not empty; "
            "nothing to compact, and nothing written",
            err=True,
        )
        raise typer.Exit(code=1)
    _apply(rows, path, write)


# --- crossref subcommand ----------------------------------------------------


@crossref_app.command("doi")
def crossref_doi(
    doi: str,
    cache: Path | None = CrossrefCacheOption,
    cache_dir: Path | None = CacheDirOption,
    mailto: str | None = CrossrefMailtoOption,
    max_retries: int | None = CrossrefMaxRetriesOption,
    min_interval: float | None = CrossrefMinIntervalOption,
) -> None:
    """Look up a single DOI via Crossref.

    A `https://doi.org/` URL or a `doi:` label is reduced to the bare DOI
    first, so every spelling of a DOI shares one cache entry.
    """
    bare = normalize_doi(doi)
    # Crossref never indexes DataCite DOIs; skip the guaranteed 404.
    registrar = datacite_registrar(bare)
    if registrar is not None:
        typer.echo(
            f"{doi}: {datacite_note(registrar)}; "
            f"try `citefinder doi {doi}`, which uses OpenAlex",
            err=True,
        )
        raise typer.Exit(code=1)
    client = _crossref_client(cache, cache_dir, mailto, max_retries, min_interval)
    _emit_or_exit(client.lookup_doi(bare), doi)


@crossref_app.command("search")
def crossref_search(
    query: str,
    rows: int = RowsOption,
    cache: Path | None = CrossrefCacheOption,
    cache_dir: Path | None = CacheDirOption,
    mailto: str | None = CrossrefMailtoOption,
    max_retries: int | None = CrossrefMaxRetriesOption,
    min_interval: float | None = CrossrefMinIntervalOption,
) -> None:
    """Search Crossref by bibliographic query (author + title + year)."""
    client = _crossref_client(cache, cache_dir, mailto, max_retries, min_interval)
    items = client.search_bibliographic(query, rows=rows)
    _emit(items)


@crossref_app.command("chapter")
def crossref_chapter(
    book_doi: str,
    chapter: str,
    cache: Path | None = CrossrefCacheOption,
    cache_dir: Path | None = CacheDirOption,
    mailto: str | None = CrossrefMailtoOption,
    max_retries: int | None = CrossrefMaxRetriesOption,
    min_interval: float | None = CrossrefMinIntervalOption,
) -> None:
    """Look up a book chapter by `{book_doi}.{NNN}` pattern."""
    chapter_arg: int | str = int(chapter) if chapter.isdigit() else chapter
    client = _crossref_client(cache, cache_dir, mailto, max_retries, min_interval)
    result = client.lookup_book_chapter(book_doi, chapter_arg)
    _emit_or_exit(result, f"{book_doi}.{chapter}")
