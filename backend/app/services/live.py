"""Live updates through PostgreSQL NOTIFY.

A message only says "something in this organisation changed". The browser then asks the API again, so permissions
are applied by the same code as always and no data travels through this channel.
"""

import asyncio
import logging
import threading
import uuid
from collections import defaultdict

import psycopg
from sqlalchemy import func, make_url, select
from sqlalchemy.orm import Session

from app.core.config import get_settings

logger = logging.getLogger(__name__)
CHANNEL = "organisation_changed"


def publish_change(session: Session, organisation_id: uuid.UUID) -> None:
    """Sent only if the transaction commits. PostgreSQL merges repeats within one transaction."""
    session.execute(select(func.pg_notify(CHANNEL, str(organisation_id))))


class LiveHub:
    """One database listener per API process, shared by all of its WebSockets.

    The listener is a thread because psycopg's async mode does not run on the default Windows event loop.
    """

    def __init__(self) -> None:
        self._waiting: defaultdict[uuid.UUID, set[asyncio.Event]] = defaultdict(set)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._stop.clear()
        loop = asyncio.get_running_loop()
        self._thread = threading.Thread(target=self._listen, args=(loop,), name="live-listener", daemon=True)
        self._thread.start()

    async def stop(self) -> None:
        self._stop.set()
        if self._thread:
            await asyncio.to_thread(self._thread.join, 5)

    def subscribe(self, organisation_id: uuid.UUID) -> asyncio.Event:
        event = asyncio.Event()
        self._waiting[organisation_id].add(event)
        return event

    def unsubscribe(self, organisation_id: uuid.UUID, event: asyncio.Event) -> None:
        self._waiting[organisation_id].discard(event)
        if not self._waiting[organisation_id]:
            del self._waiting[organisation_id]

    def _wake(self, organisation_id: uuid.UUID | None) -> None:
        groups = (
            list(self._waiting.values())
            if organisation_id is None
            else [self._waiting.get(organisation_id, set())]
        )
        for group in groups:
            for event in group:
                event.set()

    def _listen(self, loop: asyncio.AbstractEventLoop) -> None:
        dsn = (
            make_url(get_settings().database_url)
            .set(drivername="postgresql")
            .render_as_string(hide_password=False)
        )
        while not self._stop.is_set():
            try:
                with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as connection:
                    connection.execute(f"LISTEN {CHANNEL}")
                    # Changes made while the listener was away would be missed, so everyone refreshes once.
                    loop.call_soon_threadsafe(self._wake, None)
                    while not self._stop.is_set():
                        for notice in connection.notifies(timeout=1):
                            loop.call_soon_threadsafe(self._wake, uuid.UUID(notice.payload))
            except psycopg.Error as exc:
                logger.warning("live listener lost the database", extra={"error": type(exc).__name__})
                self._stop.wait(2)
            except RuntimeError:  # the event loop closed during shutdown
                return


hub = LiveHub()
