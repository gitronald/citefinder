"""JSONL-backed cache with in-memory dict.

Each cache entry is appended to a JSONL log on disk; on load, the log is
replayed into a dict so the latest value for each key wins. This gives an
audit trail of every lookup without needing a database.

`LayeredCache` adds read-only fallbacks behind one writable cache. The merge,
inventory, and atomic-write functions keep the files up.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from citefinder.models import CacheRow

log = logging.getLogger("citefinder")


def iter_records(path: Path) -> Iterator[CacheRow]:
    """`read_records`, one row at a time.

    For a reader that keeps one row per key: a file's superseded rows are
    then never all in memory at once.
    """
    with path.open("rb") as f:
        for lineno, raw in enumerate(f, 1):
            try:
                line = raw.decode("utf-8").strip()
                if not line:
                    continue
                entry = json.loads(line)
                entry["key"], entry["value"]
            except (ValueError, KeyError, TypeError):
                log.warning("%s:%d: skipping unreadable cache line", path, lineno)
                continue
            yield entry


def read_records(path: Path) -> list[CacheRow]:
    """Every readable `{key, value, ts}` row of a JSONL cache, in file order.

    A line that does not decode, parse, or carry `key`/`value` (for example a
    write torn mid-append) is skipped with a warning. Duplicate keys are kept.
    """
    return list(iter_records(path))


class JsonlCache:
    """Append-only JSONL log replayed into an in-memory dict.

    The dict is rebuilt from the log on construction; `put` appends to both.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser()
        self._store: dict[str, Any] = {}
        self._needs_newline = False
        if self.path.exists():
            self._replay()

    def _replay(self) -> None:
        skipped = 0
        for record in iter_records(self.path):
            key = record["key"]
            # A list or an object cannot key the dict; the rows after it still can.
            if not isinstance(key, str):
                skipped += 1
                continue
            self._store[key] = record["value"]
        if skipped:
            log.warning(
                "%s: skipping %d row(s) whose key is not a string", self.path, skipped
            )
        # A last line with no newline is an interrupted write; the next `put`
        # has to start on a fresh line or both records are lost.
        with self.path.open("rb") as f:
            f.seek(0, 2)
            if f.tell() == 0:
                self._needs_newline = False
            else:
                f.seek(-1, 2)
                self._needs_newline = f.read(1) != b"\n"

    def get(self, key: str) -> Any | None:
        return self._store.get(key)

    def __contains__(self, key: str) -> bool:
        return key in self._store

    def put(self, key: str, value: Any) -> None:
        # Serialise first so a value json can't encode never reaches the dict.
        record = {"key": key, "value": value, "ts": time.time()}
        line = json.dumps(record, ensure_ascii=False) + "\n"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            if self._needs_newline:
                f.write("\n")
                self._needs_newline = False
            f.write(line)
        self._store[key] = value

    def keys(self) -> Iterable[str]:
        return self._store.keys()

    def items(self) -> Iterable[tuple[str, Any]]:
        """Each key with its current value, in the order the keys first appeared."""
        return self._store.items()

    def __len__(self) -> int:
        return len(self._store)


class LayeredCache:
    """A writable primary cache backed by read-only fallbacks.

    Lookups try the primary, then each fallback in order. Writes go to the
    primary only. Membership is layered too, so a cached `None` (a 404) counts
    as a hit.
    """

    def __init__(self, primary: JsonlCache, *fallbacks: JsonlCache) -> None:
        self.primary = primary
        self.fallbacks = fallbacks

    def _layers(self) -> tuple[JsonlCache, ...]:
        return (self.primary, *self.fallbacks)

    def get(self, key: str) -> Any | None:
        for layer in self._layers():
            if key in layer:
                return layer.get(key)
        return None

    def __contains__(self, key: str) -> bool:
        return any(key in layer for layer in self._layers())

    def put(self, key: str, value: Any) -> None:
        self.primary.put(key, value)

    def __len__(self) -> int:
        """Distinct keys across every layer."""
        keys: set[str] = set()
        for layer in self._layers():
            keys.update(layer.keys())
        return len(keys)


# --- Maintenance ------------------------------------------------------------

SOURCE_HOSTS: dict[str, str] = {
    "api.crossref.org": "crossref",
    "api.openalex.org": "openalex",
    "openlibrary.org": "openlibrary",
    "lx2.loc.gov:210": "loc",
    "pub.orcid.org": "orcid",
    "api.ror.org": "ror",
    "www.wikidata.org": "wikidata",
    "search.worldbank.org": "worldbank",
    "pmc-oa-opendata.s3.amazonaws.com": "pmc",
}
"""Request host -> the source that answered it."""

# A row with no `ts` loses every contest but is not dropped.
_OLDEST = float("-inf")


def source_for_key(key: Any) -> str | None:
    """Which source a cache key was fetched from, by its host, else `None`."""
    if not isinstance(key, str):
        return None
    try:
        host = urlsplit(key).netloc.lower()
    except ValueError:  # a bracketed host that is not an address
        return None
    return SOURCE_HOSTS.get(host)


def row_ts(row: CacheRow) -> float:
    """A row's fetch time, or `-inf` when it carries none or a non-number."""
    ts = row.get("ts")
    if isinstance(ts, bool) or not isinstance(ts, (int, float)):
        return _OLDEST
    return float(ts)


@dataclass
class MergeStats:
    """What one `merge_caches` pass read, decided, and found wrong."""

    files: int = 0
    """Files opened, whether or not they held a row for the source."""
    rows_read: int = 0
    """Rows kept after routing."""
    keys: int = 0
    replaced: int = 0
    """Rows dropped because another row for their key won."""
    nulls_superseded: int = 0
    """Cached 404s replaced by a real record."""
    records_superseded: int = 0
    """Records replaced by a later 404. `keep_records` prevents these."""
    records_kept: int = 0
    """Newer 404s refused because `keep_records` was set."""
    missing_ts: int = 0
    misrouted: int = 0
    """Rows rehomed because their host disagrees with the file's source.

    Zero when compacting a file in place.
    """
    unroutable: int = 0
    """Rows whose host matches no source."""


@dataclass
class SourceStats:
    """One source's slice of a cache inventory, from `summarize_caches`."""

    files: int = 0
    """Files that carried at least one row for this source."""
    rows: int = 0
    keys: int = 0
    lookups: int = 0
    """Distinct keys that name one record (a DOI, an author ID, an ISBN)."""
    searches: int = 0
    """Distinct keys that are a search or a list page."""
    snapshots: int = 0
    """Distinct keys that hold a quota snapshot, not a response."""
    misses: int = 0
    """Distinct keys whose newest row is a cached 404."""
    missing_ts: int = 0
    newest_ts: float | None = None


def _beats(row: CacheRow, held: CacheRow) -> bool:
    """Whether `row` wins a key over `held`: the newer `ts` does.

    Ties go to a real record over a 404, then to row content, so the result
    does not depend on file order. Content is serialized only for that last
    tie, which few contests reach.
    """
    a = (row_ts(row), row.get("value") is not None)
    b = (row_ts(held), held.get("value") is not None)
    if a != b:
        return a > b
    return json.dumps(row.get("value"), sort_keys=True) > json.dumps(
        held.get("value"), sort_keys=True
    )


def _best(rows: Iterable[CacheRow]) -> CacheRow:
    """The row of `rows` (at least one) that `_beats` the rest."""
    winner: CacheRow | None = None
    for row in rows:
        if winner is None or _beats(row, winner):
            winner = row
    assert winner is not None
    return winner


@dataclass
class _Contest:
    """Every routed row seen for one key.

    `candidates` holds one row per file; the winner is picked from those.
    `newest_null` and `newest_record` span all rows, including shadowed ones.
    """

    candidates: list[CacheRow] = field(default_factory=list)
    rows: int = 0
    newest_null: float | None = None
    newest_record: float | None = None

    def saw(self, row: CacheRow) -> None:
        self.rows += 1
        ts = row_ts(row)
        # `is None`, not falsy: a `ts` of 0.0 is a real timestamp.
        if row.get("value") is None:
            if self.newest_null is None or ts > self.newest_null:
                self.newest_null = ts
        elif self.newest_record is None or ts > self.newest_record:
            self.newest_record = ts

    def resolve(self, keep_records: bool, stats: MergeStats) -> CacheRow:
        """The winning row, folding this key's outcome into `stats`."""
        stats.replaced += self.rows - 1
        winner = _best(self.candidates)
        if keep_records and winner.get("value") is None:
            records = [r for r in self.candidates if r.get("value") is not None]
            if records:
                winner = _best(records)
        if winner.get("value") is None:
            if self.newest_record is not None:
                stats.records_superseded += 1
        elif self.newest_null is not None:
            # A newer null than the winner was refused by `keep_records`.
            if self.newest_null > row_ts(winner):
                stats.records_kept += 1
            else:
                stats.nulls_superseded += 1
        return winner


def _unique_paths(paths: Iterable[str | Path]) -> list[Path]:
    """`paths` in order, deduplicated by resolved path.

    A file reached twice (glob plus explicit name, or via a symlink) would
    double every count.
    """
    seen: set[Path] = set()
    unique: list[Path] = []
    for raw in paths:
        path = Path(raw).expanduser()
        try:
            resolved = path.resolve()
        except OSError:  # pragma: no cover - a path the OS refuses to resolve
            resolved = path
        if resolved in seen:
            continue
        seen.add(resolved)
        unique.append(path)
    return unique


class _Merge:
    """One merge under way: the rows kept for it, file by file."""

    def __init__(self, keep_records: bool) -> None:
        self.keep_records = keep_records
        self.stats = MergeStats()
        self._contests: dict[str, _Contest] = {}
        self._collapsed: dict[str, CacheRow] = {}

    def add(self, key: str, row: CacheRow) -> None:
        """Take a row of the file being read."""
        self.stats.rows_read += 1
        if row_ts(row) == _OLDEST:
            self.stats.missing_ts += 1
        self._contests.setdefault(key, _Contest()).saw(row)
        # A later line wins, except a 404 never displaces a record under
        # `keep_records`.
        held = self._collapsed.get(key)
        if (
            self.keep_records
            and row.get("value") is None
            and held is not None
            and held.get("value") is not None
        ):
            return
        self._collapsed[key] = row

    def end_file(self) -> None:
        """Enter the file's row for each key into that key's contest."""
        self.stats.files += 1
        for key, row in self._collapsed.items():
            self._contests[key].candidates.append(row)
        self._collapsed = {}

    def result(self) -> tuple[list[CacheRow], MergeStats]:
        rows = sorted(
            (c.resolve(self.keep_records, self.stats) for c in self._contests.values()),
            key=row_ts,
        )
        self.stats.keys = len(rows)
        return rows, self.stats


def _file_source(path: Path) -> str | None:
    """The source a file is named for (`crossref.jsonl`), if it is one."""
    return path.stem if path.stem in SOURCE_HOSTS.values() else None


def merge_caches(
    paths: Iterable[str | Path],
    *,
    source: str | None = None,
    keep_records: bool = False,
) -> tuple[list[CacheRow], MergeStats]:
    """Merge JSONL caches into one winning row per key.

    Choosing the winner: each file is collapsed by line order (the latest
    line wins), then the newest `ts` wins among the files, a record over a
    404 on a tie. Winners keep their own `ts`. The result is ordered oldest
    first.

    Rows are routed by the host in their key (`source_for_key`). `source` keeps
    only that source's rows; `None` keeps every row and only counts the
    unroutable. A newer 404 replaces a record unless `keep_records` is set.
    Missing files are skipped, and a file named twice is read once.
    """
    if source is not None:
        return merge_sources(paths, sources=(source,), keep_records=keep_records)[
            source
        ]
    merge = _Merge(keep_records)
    for path in _unique_paths(paths):
        if not path.is_file():
            continue
        for row in iter_records(path):
            key = row.get("key")
            if not isinstance(key, str):
                merge.stats.unroutable += 1
                continue
            # Compacting in place keeps a readable row from an unknown host.
            if source_for_key(key) is None:
                merge.stats.unroutable += 1
            merge.add(key, row)
        merge.end_file()
    return merge.result()


def merge_sources(
    paths: Iterable[str | Path],
    *,
    sources: Iterable[str] | None = None,
    keep_records: bool = False,
) -> dict[str, tuple[list[CacheRow], MergeStats]]:
    """`merge_caches` for each of `sources` (every known one by default), with
    each file read once.

    Every row goes to the merge of the source its host names; a row from no
    known host is counted as unroutable in every merge and kept in none.
    """
    names = tuple(sorted(set(SOURCE_HOSTS.values())) if sources is None else sources)
    merges = {name: _Merge(keep_records) for name in names}
    for path in _unique_paths(paths):
        if not path.is_file():
            continue
        file_source = _file_source(path)
        for row in iter_records(path):
            key = row.get("key")
            key_source = source_for_key(key)
            if not isinstance(key, str) or key_source is None:
                for merge in merges.values():
                    merge.stats.unroutable += 1
                continue
            merge = merges.get(key_source)
            if merge is None:
                continue
            if file_source is not None and key_source != file_source:
                merge.stats.misrouted += 1
            merge.add(key, row)
        for merge in merges.values():
            merge.end_file()
    return {name: merge.result() for name, merge in merges.items()}


def strays(path: str | Path) -> int:
    """Rows in a source's own file (`crossref.jsonl`) that another source answered.

    A merge rehomes them, so the file must be rewritten without them even
    when it holds no row of its own. Zero for a file not named for a source.
    """
    file = Path(path).expanduser()
    file_source = _file_source(file)
    if file_source is None or not file.is_file():
        return 0
    return sum(
        1
        for row in iter_records(file)
        if (source_for_key(row.get("key")) or file_source) != file_source
    )


def _key_kind(source: str, key: str) -> str:
    """What a routed key holds: a `lookup`, a `search`, or a quota `snapshot`."""
    parts = urlsplit(key)
    path = parts.path.rstrip("/")
    if path.endswith("/__ratelimit"):
        return "snapshot"
    if source in ("openalex", "crossref"):
        # `/works?...` and `/authors?...` are pages; `/works/<id>` is one record.
        return "search" if path in ("/works", "/authors") else "lookup"
    if source == "openlibrary":
        return "search" if path == "/search.json" else "lookup"
    query = parse_qs(parts.query)
    if source == "ror":
        return "search" if "affiliation" in query else "lookup"
    if source == "wikidata":
        return "search" if query.get("action") == ["wbsearchentities"] else "lookup"
    if source == "worldbank":
        return "lookup" if "guid" in query else "search"
    return "lookup"


def summarize_caches(paths: Iterable[str | Path]) -> dict[str, SourceStats]:
    """Inventory the rows in `paths`, grouped by the source that answered them.

    Read-only counterpart to `merge_caches`, with the same routing and the
    same winner for each key (the latest line of a file, then the newest `ts`
    among files); unroutable rows land under `"unroutable"`. `misses` counts
    keys whose winning row is a cached 404. Missing files are skipped and a
    file named twice is read once.
    """
    summary: dict[str, SourceStats] = {}
    latest: dict[str, dict[str, CacheRow]] = {}
    for path in _unique_paths(paths):
        if not path.is_file():
            continue
        collapsed: dict[str, dict[str, CacheRow]] = {}
        for row in iter_records(path):
            name = source_for_key(row.get("key")) or "unroutable"
            stats = summary.setdefault(name, SourceStats())
            if name not in collapsed:
                collapsed[name] = {}
                stats.files += 1
            stats.rows += 1
            ts = row_ts(row)
            if ts == _OLDEST:
                stats.missing_ts += 1
            elif stats.newest_ts is None or ts > stats.newest_ts:
                stats.newest_ts = ts
            key = row["key"]
            if isinstance(key, str):
                collapsed[name][key] = row
        for name, rows in collapsed.items():
            held = latest.setdefault(name, {})
            for key, row in rows.items():
                if key not in held or _beats(row, held[key]):
                    held[key] = row
    for name, rows in latest.items():
        stats = summary[name]
        stats.keys = len(rows)
        for key, row in rows.items():
            kind = _key_kind(name, key)
            if kind == "snapshot":
                stats.snapshots += 1
            elif kind == "search":
                stats.searches += 1
            else:
                stats.lookups += 1
            if row.get("value") is None:
                stats.misses += 1
    return summary


def write_records(path: str | Path, rows: Iterable[CacheRow]) -> None:
    """Write `rows` as a JSONL cache at `path`, never in place.

    Lines go to a temporary file of this call's own beside `path`, which is
    moved over it with `os.replace`: a crash leaves the original intact, and
    two writers cannot share a temporary file. The replace fails outright if
    a synced or network filesystem holds the target open.
    """
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(
        dir=target.parent, prefix=f"{target.name}.", suffix=".tmp"
    )
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        # `mkstemp` makes the file private; a cache is an ordinary file.
        if target.exists():
            os.chmod(tmp, target.stat().st_mode & 0o777)
        else:
            umask = os.umask(0)
            os.umask(umask)
            os.chmod(tmp, 0o666 & ~umask)
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
