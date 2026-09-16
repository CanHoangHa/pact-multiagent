import asyncio

from pact_artifact.pact.agents.model_client import FakeModelClient


def test_fake_model_returns_scripted_response() -> None:
    client = FakeModelClient(lambda request: {"echo": request["prompt"]})

    response = asyncio.run(client.complete({"prompt": "fix the test"}))

    assert response == {"echo": "fix the test"}
