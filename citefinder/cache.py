"""JSONL-backed cache with in-memory dict.

Each cache entry is appended to a JSONL log on disk; on load, the log is
replayed into a dict so the latest value for each key wins. This gives an
audit trail of every lookup without needing a database.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from citefinder.models import CacheRow

log = logging.getLogger("citefinder")


def read_records(path: Path) -> list[CacheRow]:
    """Every readable `{key, value, ts}` row of a JSONL cache, in file order.

    A line that does not decode, parse, or carry `key`/`value` (for example a
    write torn mid-append) is skipped with a warning. Duplicate keys are kept.
    """
    records: list[CacheRow] = []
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
            records.append(entry)
    return records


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
        for record in read_records(self.path):
            self._store[record["key"]] = record["value"]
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
}
"""Request host -> the source that answered it."""

# A row with no `ts` loses every contest but is not dropped.
_OLDEST = float("-inf")


def source_for_key(key: Any) -> str | None:
    """Which source a cache key was fetched from, by its host, else `None`."""
    if not isinstance(key, str):
        return None
    return SOURCE_HOSTS.get(urlsplit(key).netloc.lower())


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
    """Contests where a newer row displaced the one held so far."""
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
    """Distinct keys that are single-record lookups (`/works/...`, `/authors/...`)."""
    searches: int = 0
    """Distinct keys that are search pages (`/works?...`)."""
    misses: int = 0
    """Distinct keys whose newest row is a cached 404."""
    missing_ts: int = 0
    newest_ts: float | None = None


def _rank(row: CacheRow) -> tuple[float, bool, str]:
    """Sort key choosing the winning row for a key: newest `ts`.

    Ties go to a real record over a 404, then to row content, so the result
    does not depend on file order.
    """
    value = row.get("value")
    return (row_ts(row), value is not None, json.dumps(value, sort_keys=True))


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
        winner = max(self.candidates, key=_rank)
        if keep_records and winner.get("value") is None:
            records = [r for r in self.candidates if r.get("value") is not None]
            if records:
                winner = max(records, key=_rank)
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


def merge_caches(
    paths: Iterable[str | Path],
    *,
    source: str | None = None,
    keep_records: bool = False,
) -> tuple[list[CacheRow], MergeStats]:
    """Merge JSONL caches into one winning row per key, newest `ts` first.

    Each file is collapsed by line order (latest line wins), then the per-file
    winners are merged by `ts`. Winners keep their own `ts` and are returned
    oldest first.

    Rows are routed by the host in their key (`source_for_key`). `source` keeps
    only that source's rows; `None` keeps every row and only counts the
    unroutable. A newer 404 replaces a record unless `keep_records` is set.
    Missing files are skipped, and a file named twice is read once.
    """
    stats = MergeStats()
    contests: dict[str, _Contest] = {}
    known_sources = set(SOURCE_HOSTS.values())
    for path in _unique_paths(paths):
        if not path.is_file():
            continue
        stats.files += 1
        file_source = path.stem if path.stem in known_sources else None
        collapsed: dict[str, CacheRow] = {}
        for row in read_records(path):
            key = row.get("key")
            if not isinstance(key, str):
                stats.unroutable += 1
                continue
            key_source = source_for_key(key)
            if key_source is None:
                stats.unroutable += 1
                # Dropped only when merging into a source's cache; compacting
                # in place keeps readable foreign rows.
                if source is not None:
                    continue
            elif source is not None and key_source != source:
                continue
            elif (
                source is not None
                and file_source is not None
                and key_source != file_source
            ):
                # Only rows this merge keeps and rehomes.
                stats.misrouted += 1
            stats.rows_read += 1
            if row_ts(row) == _OLDEST:
                stats.missing_ts += 1
            contests.setdefault(key, _Contest()).saw(row)
            # A later line wins, except a 404 never displaces a record under
            # `keep_records`.
            held = collapsed.get(key)
            if (
                keep_records
                and row.get("value") is None
                and held is not None
                and held.get("value") is not None
            ):
                continue
            collapsed[key] = row
        for key, row in collapsed.items():
            contests[key].candidates.append(row)
    rows = sorted(
        (c.resolve(keep_records, stats) for c in contests.values()), key=row_ts
    )
    stats.keys = len(rows)
    return rows, stats


def summarize_caches(paths: Iterable[str | Path]) -> dict[str, SourceStats]:
    """Inventory the rows in `paths`, grouped by the source that answered them.

    Read-only counterpart to `merge_caches`, with the same routing; unroutable
    rows land under `"unroutable"`. Distinct-key counts use the newest-`ts`
    row, so `misses` counts keys whose current row is a cached 404. Missing
    files are skipped and a file named twice is read once.
    """
    summary: dict[str, SourceStats] = {}
    latest: dict[str, dict[str, CacheRow]] = {}
    for path in _unique_paths(paths):
        if not path.is_file():
            continue
        seen_here: set[str] = set()
        for row in read_records(path):
            name = source_for_key(row.get("key")) or "unroutable"
            stats = summary.setdefault(name, SourceStats())
            if name not in seen_here:
                seen_here.add(name)
                stats.files += 1
            stats.rows += 1
            ts = row_ts(row)
            if ts == _OLDEST:
                stats.missing_ts += 1
            elif stats.newest_ts is None or ts > stats.newest_ts:
                stats.newest_ts = ts
            key = row["key"]
            if not isinstance(key, str):
                continue
            current = latest.setdefault(name, {}).get(key)
            if current is None or ts >= row_ts(current):
                latest[name][key] = row
    for name, rows in latest.items():
        stats = summary[name]
        stats.keys = len(rows)
        for key, row in rows.items():
            if "/works?" in key:
                stats.searches += 1
            else:
                stats.lookups += 1
            if row.get("value") is None:
                stats.misses += 1
    return summary


def write_records(path: str | Path, rows: Iterable[CacheRow]) -> None:
    """Write `rows` as a JSONL cache at `path`, never in place.

    Lines go to `<path>.tmp` and are moved over `path` with `os.replace`, so a
    crash leaves the original intact. The replace fails outright if a synced or
    network filesystem holds the target open.
    """
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    os.replace(tmp, target)
