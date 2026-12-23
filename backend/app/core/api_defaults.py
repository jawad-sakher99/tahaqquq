"""What every API answer needs, also when no nginx stands in front."""

from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# The same as client_max_body_size in infra/docker/nginx/nginx.conf.template. Change both.
MAX_BODY_BYTES = 6 * 1024 * 1024


class ApiDefaultsMiddleware:
    """Stops reading a body that is too large, and keeps answers out of every cache unless the route decided itself."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > MAX_BODY_BYTES:
                # The rest of the body is never read, so the connection cannot be used again.
                raise HTTPException(413, "The upload is larger than 6 MB.", headers={"Connection": "close"})
            return message

        async def send_with_default(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).setdefault("Cache-Control", "no-store")
            await send(message)

        await self.app(scope, limited_receive, send_with_default)
