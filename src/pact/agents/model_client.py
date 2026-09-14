from collections.abc import Callable
from typing import Any


class FakeModelClient:
    def __init__(self, scripted_response: Callable[[Any], Any]) -> None:
        self._scripted_response = scripted_response

    async def complete(self, request: Any) -> Any:
        return self._scripted_response(request)
