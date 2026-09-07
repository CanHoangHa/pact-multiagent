from __future__ import annotations

import os
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Iterable

import pyarrow as pa
import pyarrow.parquet as pq

from .schemas import PAIR_CHUNK_SCHEMA


class PairSpillBuffer:
    def __init__(self, repository: str, work_dir: Path, limit: int):
        if limit < 1:
            raise ValueError("pair buffer limit must be positive")
        self.repository, self.work_dir, self.limit = repository, work_dir, limit
        self.counts: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
        self.events = 0
        self.chunks: list[Path] = []
        self.work_dir.mkdir(parents=True, exist_ok=True)

    def add(self, pair: tuple[str, str], merge: bool) -> None:
        self.counts[pair][int(merge)] += 1
        self.events += 1
        if self.events >= self.limit:
            self.flush()

    def add_many(self, pairs: Iterable[tuple[str, str]], merge: bool) -> None:
        for pair in pairs:
            self.add(pair, merge)

    def flush(self) -> None:
        if not self.counts:
            return
        rows = [{"repository": self.repository, "file_a": a, "file_b": b,
                 "ordinary_joint_count_chunk": counts[0], "merge_joint_count_chunk": counts[1]}
                for (a, b), counts in sorted(self.counts.items())]
        fd, name = tempfile.mkstemp(prefix="pairs_", suffix=".parquet.tmp", dir=self.work_dir)
        os.close(fd)
        path = Path(name)
        pq.write_table(pa.Table.from_pylist(rows, schema=PAIR_CHUNK_SCHEMA), path)
        final = path.with_suffix("")
        os.replace(path, final)
        self.chunks.append(final)
        self.counts.clear()
        self.events = 0

