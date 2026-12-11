import asyncio

from app.realtime.hub import ConnectionHub
from app.table_actor import CallerContext


class BlockingWebSocket:
    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.frames: list[dict[str, object]] = []
        self.close_code: int | None = None

    async def send_json(self, frame: dict[str, object]) -> None:
        self.started.set()
        await self.release.wait()
        self.frames.append(frame)

    async def close(self, *, code: int) -> None:
        self.close_code = code


def test_slow_connection_overflow_does_not_block_healthy_connection() -> None:
    async def scenario() -> None:
        hub = ConnectionHub(outbound_size=1, send_timeout=10)
        slow_socket = BlockingWebSocket()
        healthy_socket = BlockingWebSocket()
        slow = await hub.register(
            "demo",
            slow_socket,
            CallerContext("slow", player_id="player-a"),  # type: ignore[arg-type]
        )
        healthy = await hub.register(
            "demo",
            healthy_socket,
            CallerContext("healthy", player_id="player-b"),  # type: ignore[arg-type]
        )
        first: dict[str, object] = {"type": "one"}
        second: dict[str, object] = {"type": "two"}
        assert hub.enqueue(slow, first)
        assert hub.enqueue(healthy, first)
        await slow_socket.started.wait()
        await healthy_socket.started.wait()
        assert hub.enqueue(slow, second)
        assert hub.enqueue(healthy, second)
        assert not hub.enqueue(slow, {"type": "overflow"})
        healthy_socket.release.set()
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert healthy.writer.done() is False
        await asyncio.gather(slow.writer, return_exceptions=True)
        assert slow.writer.cancelled()
        assert slow_socket.close_code == 1013
        slow_socket.release.set()
        await hub.close()

    asyncio.run(scenario())
