"""Sign-up, sign-in and account routes.

The routes used before signing in have no CSRF cookie to compare. They only accept JSON, which another site
cannot send without a CORS preflight, and the API answers none.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, cast

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy.orm import Session
from starlette.datastructures import Headers

from app.api.deps import CurrentUser, check_csrf, client_ip
from app.core.config import get_settings
from app.core.db import SessionDep
from app.core.errors import AppError, not_found
from app.core.security import ACCESS_COOKIE, ACCESS_TOKEN_LIFETIME, CSRF_COOKIE, REFRESH_COOKIE, new_token
from app.models import User
from app.models.accounts import Language
from app.services import auth
from app.services.rate_limit import hit

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_PATH = "/api/auth"
_HOUR = timedelta(hours=1)
_SIGN_IN_WINDOW = timedelta(minutes=15)

# The lower limit applies only when a password is chosen, so raising it later locks nobody out.
NewPassword = Annotated[str, Field(min_length=10, max_length=128)]


class SignUpIn(BaseModel):
    email: EmailStr
    password: NewPassword
    language: Language


class SignInIn(BaseModel):
    email: EmailStr
    password: Annotated[str, Field(min_length=1, max_length=128)]


class EmailIn(BaseModel):
    email: EmailStr


class TokenIn(BaseModel):
    token: Annotated[str, Field(max_length=200)]


class VerifyIn(TokenIn):
    password: Annotated[str, Field(min_length=1, max_length=128)]


class ResetIn(TokenIn):
    password: NewPassword


class PreferencesIn(BaseModel):
    language: Language


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    language: Language


def _limit(
    session: Session, request: Request, action: str, email: str, *, per_pair: int, per_ip: int, per_email: int
) -> None:
    """The strict limit is for one email from one address, so a stranger cannot lock the owner out from elsewhere.

    `per_email` is much higher. It only stops guessing, or a flood of emails, that comes from many addresses.
    """
    window = _SIGN_IN_WINDOW if action == "sign_in" else _HOUR
    ip = client_ip(request)
    # In this order, so a blocked address no longer uses up the email's own limit.
    hit(session, f"{action}:ip:{ip}", per_ip, window)
    hit(session, f"{action}:pair:{ip}:{email.lower()}", per_pair, window)
    hit(session, f"{action}:email:{email.lower()}", per_email, window)


def _set_cookie(response: Response, name: str, value: str, max_age: timedelta) -> None:
    response.set_cookie(
        name,
        value,
        max_age=int(max_age.total_seconds()),
        path=REFRESH_PATH if name == REFRESH_COOKIE else "/",
        secure=get_settings().cookie_secure,
        httponly=name != CSRF_COOKIE,  # the web app copies this one into a header
        samesite="lax",
    )


def _set_session_cookies(response: Response, tokens: auth.Tokens) -> None:
    _set_cookie(response, ACCESS_COOKIE, tokens.access, ACCESS_TOKEN_LIFETIME)
    if tokens.refresh:
        _set_cookie(response, REFRESH_COOKIE, tokens.refresh, tokens.expires_at - datetime.now(UTC))


def _delete_session_cookies(response: Response) -> None:
    for name in (ACCESS_COOKIE, REFRESH_COOKIE, CSRF_COOKIE):
        _set_cookie(response, name, "", timedelta(0))


def _ending_session(error: AppError) -> AppError:
    """The error handler builds its own response, so the cookies to delete travel with the error."""
    response = Response()
    _delete_session_cookies(response)
    cookies = [header for header in response.raw_headers if header[0] == b"set-cookie"]
    # Headers repeats a name in items(), which is what the response reads. A dict would keep one cookie only.
    error.headers = cast("dict[str, str]", Headers(raw=cookies))
    return error


@router.post("/sign-up", status_code=204)
def sign_up(body: SignUpIn, request: Request, session: SessionDep, background: BackgroundTasks) -> None:
    _limit(session, request, "sign_up", body.email, per_pair=5, per_ip=30, per_email=20)
    message = auth.sign_up(session, body.email, body.password, body.language)
    background.add_task(auth.deliver, message)


@router.post("/verify-email", status_code=204)
def verify_email(body: VerifyIn, request: Request, session: SessionDep) -> None:
    hit(session, f"verify:ip:{client_ip(request)}", 30, _SIGN_IN_WINDOW)
    # Whoever holds a link without knowing the password must not be able to guess it.
    hit(session, f"verify:token:{body.token}", 10, _HOUR)
    auth.verify_email(session, body.token, body.password)


@router.post("/resend-verification", status_code=204)
def resend_verification(
    body: EmailIn, request: Request, session: SessionDep, background: BackgroundTasks
) -> None:
    _limit(session, request, "resend", body.email, per_pair=5, per_ip=30, per_email=20)
    background.add_task(auth.send_link, body.email, "verify_email")


@router.post("/forgot-password", status_code=204)
def forgot_password(
    body: EmailIn, request: Request, session: SessionDep, background: BackgroundTasks
) -> None:
    _limit(session, request, "forgot", body.email, per_pair=5, per_ip=30, per_email=20)
    background.add_task(auth.send_link, body.email, "reset_password")


@router.post("/reset-password", status_code=204)
def reset_password(body: ResetIn, session: SessionDep, response: Response) -> None:
    auth.reset_password(session, body.token, body.password)
    _delete_session_cookies(response)


@router.post("/sign-in")
def sign_in(body: SignInIn, request: Request, session: SessionDep, response: Response) -> UserOut:
    _limit(session, request, "sign_in", body.email, per_pair=10, per_ip=50, per_email=100)
    user, tokens = auth.sign_in(session, body.email, body.password)
    return _signed_in(response, user, tokens)


@router.post("/demo")
def sign_in_to_demo(request: Request, session: SessionDep, response: Response) -> UserOut:
    """No password: it can only open the shared demo account, and only while DEMO_MODE is on."""
    if not get_settings().demo_mode:
        raise not_found()
    hit(session, f"demo:ip:{client_ip(request)}", 30, _HOUR)
    user, tokens = auth.sign_in_to_demo(session)
    return _signed_in(response, user, tokens)


def _signed_in(response: Response, user: User, tokens: auth.Tokens) -> UserOut:
    _set_session_cookies(response, tokens)
    _set_cookie(response, CSRF_COOKIE, new_token(), auth.SESSION_LIFETIME)
    return UserOut.model_validate(user)


@router.post("/refresh", status_code=204, dependencies=[Depends(check_csrf)])
def refresh(request: Request, session: SessionDep, response: Response) -> None:
    try:
        tokens = auth.refresh(session, request.cookies.get(REFRESH_COOKIE, ""))
    except AppError as error:
        raise _ending_session(error) from None
    _set_session_cookies(response, tokens)


@router.post("/sign-out", status_code=204, dependencies=[Depends(check_csrf)])
def sign_out(request: Request, session: SessionDep, response: Response) -> None:
    auth.sign_out(session, request.cookies.get(REFRESH_COOKIE, ""))
    _delete_session_cookies(response)


@router.get("/me")
def get_me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.patch("/me")
def update_me(body: PreferencesIn, user: CurrentUser, session: SessionDep) -> UserOut:
    auth.set_language(session, user, body.language)
    return UserOut.model_validate(user)
