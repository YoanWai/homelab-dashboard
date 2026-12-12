import asyncio

from dashboard.points import Point

QUEUE_SIZE = 100


class Hub:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[list[Point]]] = set()

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    def subscribe(self) -> asyncio.Queue[list[Point]]:
        queue: asyncio.Queue[list[Point]] = asyncio.Queue(maxsize=QUEUE_SIZE)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[list[Point]]) -> None:
        self._subscribers.discard(queue)

    def publish(self, points: list[Point]) -> None:
        for queue in self._subscribers:
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(points)
