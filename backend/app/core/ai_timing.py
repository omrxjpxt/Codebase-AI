"""Request-local timing only. Never collect SQL, bindings, prompts, user IDs or output."""
import json
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter

from sqlalchemy import event
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)
_active = ContextVar("ai_timings", default=None)


def add(name, value=1):
    stats = _active.get()
    if stats is not None:
        stats[name] = stats.get(name, 0) + value


@contextmanager
def measure(name):
    start = perf_counter()
    try:
        yield
    finally:
        add(name + "_ms", (perf_counter() - start) * 1000)


@event.listens_for(Engine, "before_cursor_execute")
def _start(conn, cursor, statement, parameters, context, executemany):
    if _active.get() is not None:
        context.ai_started = perf_counter()


@event.listens_for(Engine, "after_cursor_execute")
def _finish(conn, cursor, statement, parameters, context, executemany):
    if hasattr(context, "ai_started"):
        add("db_queries")
        add("db_ms", (perf_counter() - context.ai_started) * 1000)


class ChatTimings:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST" or not scope["path"].endswith("/ask"):
            return await self.app(scope, receive, send)
        stats = {"retries": 0, "chunks": 0}
        token = _active.set(stats)
        start = perf_counter()

        async def timed_send(message):
            if message["type"] == "http.response.start":
                stats["status"] = message["status"]
            elif message["type"] == "http.response.body" and message.get("body"):
                frame = message["body"]
                if frame.startswith(b'{"type": "chunk"'):
                    stats.setdefault("first_token_ms", (perf_counter() - start) * 1000)
                    add("chunks")
                elif frame.startswith(b'{"type": "error"'):
                    stats["stream_error"] = True
            await send(message)

        try:
            await self.app(scope, receive, timed_send)
        finally:
            _active.reset(token)
            stats["total_ms"] = (perf_counter() - start) * 1000
            logger.info("ai_timings %s", json.dumps({k: round(v, 2) if isinstance(v, float) else v
                                                     for k, v in stats.items()}))
