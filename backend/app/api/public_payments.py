from collections.abc import Callable, Coroutine
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.routing import APIRoute

from app.api.deps import client_ip
from app.core.db import SessionDep
from app.core.errors import AppError
from app.services import public_payments
from app.services.public_payments import PublicPayment

_PRIVATE_HEADERS = {
    "X-Robots-Tag": "noindex",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


class PrivatePageRoute(APIRoute):
    """Adds the headers to errors too. A dependency can only add them to a successful answer."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle = super().get_route_handler()

        async def handle_with_headers(request: Request) -> Response:
            try:
                response = await handle(request)
            except AppError as error:
                error.headers = {**(error.headers or {}), **_PRIVATE_HEADERS}
                raise
            response.headers.update(_PRIVATE_HEADERS)
            return response

        return handle_with_headers


router = APIRouter(prefix="/public/payments", tags=["public"], route_class=PrivatePageRoute)

ClientIp = Annotated[str, Depends(client_ip)]


@router.get("/{token}")
def view_payment(token: str, ip: ClientIp, session: SessionDep) -> PublicPayment:
    return public_payments.view_payment(session, token, ip)


# No CSRF check: the route reads no cookie, so another site cannot borrow anyone's rights. The secret is the token
# in the path, and a site that knows it could call this directly anyway.
@router.post("/{token}/claim")
def claim_payment(token: str, ip: ClientIp, session: SessionDep) -> PublicPayment:
    return public_payments.claim_payment(session, token, ip)
