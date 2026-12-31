"""Pub/sub hub with bounded per-client queues.

Sampling never waits on a browser: `publish` is synchronous and non-blocking.
When a client is slow, the oldest *snapshot* messages are coalesced away
(counted and reported); alerts, status and error messages are retained.
"""
from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Any

SCHEMA_VERSION = 1
EVENTS_CHANNEL = "events"
_DROPPABLE = {"snapshot", "heartbeat"}


class Subscriber:
    def __init__(self, limit: int):
        self.limit = limit
        self.queue: deque[dict] = deque()
        self.event = asyncio.Event()
        self.dropped = 0
        self.closed = False

    def offer(self, message: dict) -> None:
        if self.closed:
            return
        while len(self.queue) >= self.limit:
            for i, m in enumerate(self.queue):
                if m["type"] in _DROPPABLE:
                    del self.queue[i]
                    self.dropped += 1
                    break
            else:  # queue is full of must-keep messages: drop the oldest
                self.queue.popleft()
                self.dropped += 1
        self.queue.append(message)
        self.event.set()

    async def get(self, timeout: float) -> dict | None:
        if not self.queue:
            self.event.clear()
            try:
                await asyncio.wait_for(self.event.wait(), timeout)
            except asyncio.TimeoutError:
                return None
        if not self.queue:
            return None
        message = self.queue.popleft()
        if self.dropped and message["type"] == "snapshot":
            # A copy: the same message dict is queued for every subscriber and kept for replay.
            message = {**message, "data": {**message["data"], "dropped_updates": self.dropped}}
            self.dropped = 0
        return message


class Hub:
    def __init__(self, queue_size: int = 8):
        self.queue_size = queue_size
        self._subs: dict[str, set[Subscriber]] = defaultdict(set)
        self._seq: dict[str, int] = defaultdict(int)
        self._latest: dict[str, dict] = {}

    def subscribe(self, channel: str) -> Subscriber:
        sub = Subscriber(self.queue_size)
        self._subs[channel].add(sub)
        latest = self._latest.get(channel)
        if latest:
            sub.offer(latest)
        return sub

    def unsubscribe(self, channel: str, sub: Subscriber) -> None:
        sub.closed = True
        self._subs[channel].discard(sub)

    def publish(self, channel: str, type_: str, data: Any = None, **extra: Any) -> dict:
        self._seq[channel] += 1
        message = {"v": SCHEMA_VERSION, "type": type_, "session_id": extra.pop("session_id", channel),
                   "sequence": self._seq[channel], "ts": datetime.now(timezone.utc).isoformat(),
                   "data": data, **extra}
        if type_ == "snapshot":
            self._latest[channel] = message
        for sub in list(self._subs[channel]):
            sub.offer(message)
        return message

    def close_channel(self, channel: str) -> None:
        self._latest.pop(channel, None)

    def subscriber_count(self, channel: str) -> int:
        return len(self._subs[channel])
