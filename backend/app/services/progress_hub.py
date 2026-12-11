# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import asyncio
import json
from collections import defaultdict
from typing import Any

from app.core.config import settings


class ProgressHub:
    """In-process pub/sub hub paired with best-effort Redis Pub/Sub for live WebSocket progress."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)

    def subscribe(self, run_id: str) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)
        self._subscribers[run_id].add(queue)
        return queue

    def unsubscribe(self, run_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        subs = self._subscribers.get(run_id)
        if subs and queue in subs:
            subs.remove(queue)
        if subs is not None and not subs:
            self._subscribers.pop(run_id, None)

    def publish_sync(self, run_id: str, payload: dict[str, Any]) -> None:
        # 1. Deliver to any local async subscribers on the active event loop if present
        for queue in list(self._subscribers.get(run_id, ())):
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                pass

        # 2. Best-effort publish to Redis Pub/Sub when Celery/Redis distribution is active
        if settings.use_celery and settings.app_env != "test" and settings.redis_url:
            try:
                import redis

                client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=0.3, socket_timeout=0.3)
                client.publish(f"teliv:run_progress:{run_id}", json.dumps(payload))
                client.close()
            except Exception:
                pass


progress_hub = ProgressHub()
