import asyncio
from dataclasses import asdict
import json
from pathlib import Path

from pact_artifact.pact.core.events import Event


class JsonlEventLogger:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # ponytail: process-local lock; use one writer process for multi-process runs.
        self._lock = asyncio.Lock()

    async def emit(self, event: Event) -> None:
        record = asdict(event)
        record["resource"] = record.pop("resource_id")
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        async with self._lock:
            with self.path.open("a", encoding="utf-8") as stream:
                stream.write(f"{line}\n")
