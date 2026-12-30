import asyncio

from app.routers.studio import _with_keepalive


def test_keepalive_emits_ping_during_silence_and_preserves_events():
    async def run():
        async def slow_gen():
            yield "event: progress\ndata: {}\n\n"
            await asyncio.sleep(0.12)
            yield "event: done\ndata: {}\n\n"

        out = []
        async for chunk in _with_keepalive(slow_gen(), interval=0.04):
            out.append(chunk)
        return out

    chunks = asyncio.run(run())
    assert chunks[0].startswith("event: progress")
    assert ": ping\n\n" in chunks
    assert chunks[-1].startswith("event: done")


def test_keepalive_cancels_producer_when_client_disconnects():
    cancelled = []

    async def run():
        async def hanging_gen():
            try:
                yield "event: start\ndata: {}\n\n"
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                cancelled.append(True)
                raise

        gen = _with_keepalive(hanging_gen(), interval=0.05)
        first = await gen.__anext__()
        assert first.startswith("event: start")
        await gen.aclose()

    asyncio.run(run())
    assert cancelled == [True]
