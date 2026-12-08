"""Spend guard for the endpoints that call the model. The SPA ships its API key
to every browser, so that key cannot protect the bill. In-memory on purpose:
one web process, and counters reset on restart."""

import threading
import time
from collections import deque

from fastapi import HTTPException, Request, status

from app.config import get_settings

_HOUR = 3600
_DAY = 86400
_lock = threading.Lock()
_by_client: dict[str, deque] = {}
_all_requests: deque = deque()


def reset() -> None:
    with _lock:
        _by_client.clear()
        _all_requests.clear()


def _prune(hits: deque, now: float, window: int) -> None:
    while hits and now - hits[0] >= window:
        hits.popleft()


def limit_llm_requests(request: Request) -> None:
    settings = get_settings()
    # First X-Forwarded-For entry is the original client behind a proxy chain. It
    # is spoofable, so the global daily cap is the real backstop.
    forwarded = request.headers.get("x-forwarded-for", "")
    client = forwarded.split(",")[0].strip() or (request.client.host if request.client else "unknown")
    now = time.monotonic()
    with _lock:
        _prune(_all_requests, now, _DAY)
        hits = _by_client.setdefault(client, deque())
        _prune(hits, now, _HOUR)
        if len(_all_requests) >= settings.max_llm_requests_per_day:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Daily generation limit reached. Try tomorrow.")
        if len(hits) >= settings.max_llm_requests_per_hour_per_client:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests. Try again in an hour.")
        hits.append(now)
        _all_requests.append(now)
