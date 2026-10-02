"""Lossless, read-only CSV mappings for memory-bounded analysis.

Every field and its exact text are retained. Only storage changes: rows share
the header lookup and repeated strings. No projection, numeric conversion,
filtering, reordering or statistical aggregation occurs in this reader.
"""
from __future__ import annotations

import csv
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


@dataclass(frozen=True, slots=True, eq=False)
class CompactRow(Mapping[str, str]):
    header: tuple[str, ...]
    positions: Mapping[str, int]
    values: tuple[str, ...]

    def __getitem__(self, key: str) -> str:
        return self.values[self.positions[key]]

    def __iter__(self) -> Iterator[str]:
        return iter(self.header)

    def __len__(self) -> int:
        return len(self.header)

    def get(self, key: str, default=None):
        position = self.positions.get(key)
        return default if position is None else self.values[position]

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Mapping):
            return NotImplemented
        if len(self) != len(other):
            return False
        try:
            return all(other[key] == self[key] for key in self.header)
        except KeyError:
            return False

    __hash__ = None


def iter_compact_episode_rows(paths: Iterable[str | Path], *, pool_limit: int = 4096) -> Iterator[CompactRow]:
    if pool_limit < 1:
        raise ValueError("pool_limit must be positive")
    schemas = {}
    required = {"manifest_checksum", "repository", "method", "gamma", "modeled_social_cost", "termination", "evidence_class"}
    for path in paths:
        with Path(path).open("r", encoding="utf-8", newline="") as stream:
            reader = csv.reader(stream)
            header = tuple(next(reader, ()))
            if not header or len(header) != len(set(header)):
                raise ValueError(f"missing or duplicate CSV header: {path}")
            if missing := required - set(header):
                raise ValueError(f"episode rows are missing required columns {sorted(missing)}")
            if header not in schemas:
                schemas[header] = ({name: i for i, name in enumerate(header)}, [{} for _ in header])
            positions, pools = schemas[header]
            for line_number, values in enumerate(reader, 2):
                if not values:  # DictReader also skips blank lines.
                    continue
                if len(values) != len(header):
                    raise ValueError(f"CSV field count mismatch: {path}:{line_number}")
                for i, value in enumerate(values):
                    pool = pools[i]
                    prior = pool.get(value)
                    if prior is None:
                        if len(pool) >= pool_limit:
                            pool.clear()
                        pool[value] = value
                    else:
                        values[i] = prior
                yield CompactRow(header, positions, tuple(values))


def read_compact_episode_rows(paths: Iterable[str | Path], *, pool_limit: int = 4096) -> list[CompactRow]:
    rows = list(iter_compact_episode_rows(paths, pool_limit=pool_limit))
    if not rows:
        raise ValueError("analysis input contains no episode rows")
    return rows
