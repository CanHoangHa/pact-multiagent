import asyncio

from pact_artifact.pact.resources.ci import CIResource


def test_ci_resource_never_exceeds_capacity() -> None:
    ci = CIResource(capacity=2)
    active = 0
    maximum_active = 0

    async def job() -> None:
        nonlocal active, maximum_active
        async with ci.slot():
            active += 1
            maximum_active = max(maximum_active, active)
            await asyncio.sleep(0)
            active -= 1

    async def scenario() -> None:
        await asyncio.gather(*(job() for _ in range(4)))

    asyncio.run(scenario())

    assert maximum_active == 2
    assert ci.capacity == 2
