"""Serves the built web app from FastAPI, for hosting with a single service.

Everywhere else nginx does this. The headers are the same as in infra/docker/nginx/nginx.conf.template. Change both.
"""

from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp, public_url: str) -> None:
        self.app = app
        host = urlsplit(public_url).netloc
        self.headers = {
            # Older Safari versions do not count ws: and wss: as part of 'self'.
            "Content-Security-Policy": (
                f"default-src 'self'; connect-src 'self' ws://{host} wss://{host}; object-src 'none'; "
                "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
            ),
            "X-Content-Type-Options": "nosniff",
            # Private links hold a token, so no page ever sends its address.
            "Referrer-Policy": "no-referrer",
            "Permissions-Policy": "camera=(), geolocation=(), microphone=(), payment=(), usb=()",
            "Cross-Origin-Opener-Policy": "same-origin",
            "Strict-Transport-Security": "max-age=31536000",
        }

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.update(self.headers)
                if scope["path"].startswith(("/p/", "/api/")):
                    headers["X-Robots-Tag"] = "noindex, nofollow"
            await send(message)

        await self.app(scope, receive, send_with_headers)


def serve_static_site(app: FastAPI, directory: Path, public_url: str) -> None:
    """Call it after the API routes are added: its route takes every other address."""
    files = StaticFiles(directory=directory)

    @app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def web_app(path: str, request: Request) -> Response:
        if path.startswith("api/"):
            raise HTTPException(404)
        is_asset = path.startswith("assets/")
        try:
            response = await files.get_response(path, request.scope)
        except HTTPException as exc:
            if is_asset or exc.status_code != 404:
                raise
            # A page of the web app, which has its own router.
            response = await files.get_response("index.html", request.scope)
        # Asset names contain a hash of their content.
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if is_asset else "no-store"
        return response

    app.add_middleware(SecurityHeadersMiddleware, public_url=public_url)
