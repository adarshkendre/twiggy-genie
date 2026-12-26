"""One shared schedule per server process, only for read-only model requests."""

import asyncio
import time
from email.utils import parsedate_to_datetime
from threading import Lock

from openai import RateLimitError

from .config import settings


def retry_delay(headers, attempt):
    value = headers.get("retry-after")
    if value:
        try:
            return max(0, float(value)) + 0.25
        except ValueError:
            try:
                return max(0, parsedate_to_datetime(value).timestamp() - time.time()) + 0.25
            except (TypeError, ValueError, OverflowError):
                pass
    return 2 ** (attempt + 1)


class QueueTimeout(TimeoutError):
    """The provider request was never sent because the schedule is full."""


class XKiroSchedule:
    def __init__(self):
        self.lock = Lock()
        self.next_start = 0.0

    async def wait(self, deadline, emit):
        while True:
            with self.lock:
                now = time.monotonic()
                delay = self.next_start - now
                if self.next_start > deadline or now > deadline:
                    raise QueueTimeout("xKiro queue exceeds this turn's wait budget")
                if delay <= 0:
                    self.next_start = now + settings.xkiro_min_interval_seconds
                    return
            if delay > 0.5:
                emit("waiting", {"seconds": round(delay, 1)})
            await asyncio.sleep(delay)

    async def complete(self, create, emit, **kwargs):
        deadline = time.monotonic() + 27
        for attempt in range(4):
            await self.wait(deadline, emit)
            try:
                return await create(**kwargs)
            except RateLimitError as exc:
                delay = retry_delay(exc.response.headers, attempt)
                with self.lock:
                    self.next_start = max(self.next_start, time.monotonic() + delay)
                    exhausted = self.next_start > deadline
                emit("rate_limit", {"attempt": attempt + 1})
                if exhausted or attempt == 3:
                    raise


schedule = XKiroSchedule()
