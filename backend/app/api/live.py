import asyncio
import uuid

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from app.api.deps import authenticate, find_member
from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.errors import AppError
from app.core.permissions import Permission
from app.services.live import hub

router = APIRouter(tags=["live"])

# How long a removed member or a signed-out user can still learn that something changed.
RECHECK_SECONDS = 30


def _may_listen(websocket: WebSocket, organisation_id: uuid.UUID) -> int | None:
    """None if allowed, otherwise the code to close with (4000 + the HTTP status)."""
    try:
        with get_sessionmaker()() as session:
            user = authenticate(session, websocket)
            member = find_member(session, organisation_id, user.id)
            return None if member.can(Permission.VIEW) else 4403
    except AppError as exc:
        return 4000 + exc.status


async def _until_closed(websocket: WebSocket) -> None:
    while True:
        await websocket.receive_text()


@router.websocket("/organisations/{organisation_id}/live")
async def live(websocket: WebSocket, organisation_id: uuid.UUID) -> None:
    # Browsers send cookies to WebSockets from any site, and CORS does not apply, so the origin is checked here.
    if websocket.headers.get("origin") != get_settings().public_url.rstrip("/"):
        await websocket.close(4403)
        return
    refused = await run_in_threadpool(_may_listen, websocket, organisation_id)
    await websocket.accept()  # The browser only sees the close code of an accepted connection.
    if refused:
        await websocket.close(refused)
        return

    changed = hub.subscribe(organisation_id)
    reader = asyncio.create_task(_until_closed(websocket))
    clock = asyncio.get_running_loop()
    next_check = clock.time() + RECHECK_SECONDS
    try:
        while not reader.done():
            waiter = asyncio.create_task(changed.wait())
            await asyncio.wait(
                {waiter, reader},
                timeout=max(0, next_check - clock.time()),
                return_when=asyncio.FIRST_COMPLETED,
            )
            waiter.cancel()
            if clock.time() >= next_check:
                refused = await run_in_threadpool(_may_listen, websocket, organisation_id)
                if refused:
                    await websocket.close(refused)
                    return
                next_check = clock.time() + RECHECK_SECONDS
            if changed.is_set() and not reader.done():
                changed.clear()
                await websocket.send_text("changed")
                await asyncio.sleep(0.5)  # A busy import becomes at most two refreshes per second.
    except (WebSocketDisconnect, RuntimeError):
        pass  # The browser left while we were sending.
    finally:
        hub.unsubscribe(organisation_id, changed)
        reader.cancel()
        await asyncio.gather(reader, return_exceptions=True)
