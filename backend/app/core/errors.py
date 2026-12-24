"""Every error leaves the API as {"error": {code, message, details, request_id}}.

`code` is stable. The web app translates it, so `message` stays in English for developers.
"""

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logging import request_id_var

logger = logging.getLogger(__name__)


class AppError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        details: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details
        self.headers = headers


def not_found() -> AppError:
    """Also used for another organisation's record, so its existence is never revealed."""
    return AppError(404, "not_found", "The record does not exist.")


_HTTP_CODES = {
    400: "invalid_input",  # a body that cannot be read at all
    401: "unauthenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    413: "file_too_large",
}


def _response(
    status: int, code: str, message: str, details: Any = None, headers: dict[str, str] | None = None
) -> JSONResponse:
    body = {"code": code, "message": message, "details": details, "request_id": request_id_var.get()}
    return JSONResponse({"error": body}, status_code=status, headers=headers)


def _internal_error() -> JSONResponse:
    return _response(500, "internal_error", "Something went wrong on our side.")


class CrashMiddleware:
    """Answers an unexpected error inside all other middleware, so the 500 gets the same headers as every answer.

    A handler for Exception runs outside of them: the request id is gone by then, for the answer and for the log.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def noted_send(message: Message) -> None:
            nonlocal started
            started = True
            await send(message)

        try:
            await self.app(scope, receive, noted_send)
        except Exception:
            if started:  # half an answer is on its way, so only closing the connection can tell the caller
                raise
            logger.exception("unexpected error")
            await _internal_error()(scope, receive, send)


def register_error_handlers(app: FastAPI) -> None:
    """Call it before adding other middleware: the first one added is the innermost."""
    app.add_middleware(CrashMiddleware)

    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        return _response(exc.status, exc.code, exc.message, exc.details, exc.headers)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _HTTP_CODES.get(exc.status_code, "http_error")
        return _response(exc.status_code, code, str(exc.detail), headers=dict(exc.headers or {}))

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # The rejected input is left out: it can hold a password, a name or a phone number.
        details = [{"field": list(e["loc"]), "type": e["type"], "message": e["msg"]} for e in exc.errors()]
        return _response(422, "invalid_input", "Some fields are not valid.", details)

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_: Request, exc: Exception) -> JSONResponse:
        """The last guard, for an error in the middleware itself."""
        return _internal_error()
