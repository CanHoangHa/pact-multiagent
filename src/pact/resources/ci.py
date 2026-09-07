import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager


class CIResource:
    def __init__(self, capacity: int) -> None:
        if capacity < 1:
            raise ValueError("CI capacity must be at least 1")
        self.capacity = capacity
        self._semaphore = asyncio.Semaphore(capacity)

    @asynccontextmanager
    async def slot(self) -> AsyncGenerator[None]:
        async with self._semaphore:
            yield
