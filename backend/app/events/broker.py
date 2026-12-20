"""Real-time pub/sub message brokers (Redis and local-dev in-memory fallback)."""

from __future__ import annotations

import asyncio
import logging
from abc import ABC, abstractmethod
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

logger = logging.getLogger(__name__)


class PubSubBroker(ABC):
    mode: str

    @abstractmethod
    async def start(self) -> None: ...

    @abstractmethod
    async def close(self) -> None: ...

    @abstractmethod
    async def publish(self, channel: str, payload: str) -> None: ...

    @abstractmethod
    @asynccontextmanager
    async def subscribe(self, channel: str) -> AsyncIterator[asyncio.Queue[str]]: ...


class InMemoryPubSubBroker(PubSubBroker):
    mode = "memory"

    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[str]]] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        logger.info("Pub/Sub broker initialized in local in-memory mode.")

    async def close(self) -> None:
        async with self._lock:
            self._subscribers.clear()

    async def publish(self, channel: str, payload: str) -> None:
        async with self._lock:
            targets = list(self._subscribers.get(channel, ()))
        for queue in targets:
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                logger.debug("Dropped oldest/new pubsub message on saturated queue for %s", channel)

    @asynccontextmanager
    async def subscribe(self, channel: str) -> AsyncIterator[asyncio.Queue[str]]:
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=256)
        async with self._lock:
            self._subscribers[channel].add(queue)
        try:
            yield queue
        finally:
            async with self._lock:
                subs = self._subscribers.get(channel)
                if subs is not None:
                    subs.discard(queue)
                    if not subs:
                        self._subscribers.pop(channel, None)


class RedisPubSubBroker(PubSubBroker):
    mode = "redis"

    def __init__(self, redis_url: str) -> None:
        self._redis_url = redis_url
        self._client = None

    async def start(self) -> None:
        import redis.asyncio as aioredis

        self._client = aioredis.from_url(
            self._redis_url,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=2,
        )
        await self._client.ping()
        logger.info("Pub/Sub broker connected to Redis at %s", self._redis_url)

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def publish(self, channel: str, payload: str) -> None:
        if self._client is None:
            raise RuntimeError("Redis broker is not started.")
        await self._client.publish(channel, payload)

    @asynccontextmanager
    async def subscribe(self, channel: str) -> AsyncIterator[asyncio.Queue[str]]:
        if self._client is None:
            raise RuntimeError("Redis broker is not started.")
        pubsub = self._client.pubsub()
        await pubsub.subscribe(channel)
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=256)
        stop_event = asyncio.Event()

        async def _reader() -> None:
            try:
                while not stop_event.is_set():
                    message = await pubsub.get_message(
                        ignore_subscribe_messages=True, timeout=0.5
                    )
                    if message and message.get("type") == "message":
                        data = message.get("data")
                        if isinstance(data, bytes):
                            data = data.decode("utf-8")
                        if isinstance(data, str):
                            if queue.full():
                                try:
                                    queue.get_nowait()
                                except asyncio.QueueEmpty:
                                    pass
                            await queue.put(data)
            except asyncio.CancelledError:
                pass
            except Exception as exc:  # pragma: no cover - transient network handling
                logger.warning("Redis subscriber loop error on %s: %s", channel, exc)

        reader_task = asyncio.create_task(_reader())
        try:
            yield queue
        finally:
            stop_event.set()
            reader_task.cancel()
            try:
                await reader_task
            except asyncio.CancelledError:
                pass
            try:
                await pubsub.unsubscribe(channel)
                await pubsub.aclose()
            except Exception:  # pragma: no cover
                pass
