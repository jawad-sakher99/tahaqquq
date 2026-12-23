import ipaddress
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Path, Request
from sqlalchemy import exists, select
from sqlalchemy.orm import Session
from starlette.requests import HTTPConnection

from app.core.config import get_settings
from app.core.db import SessionDep
from app.core.errors import AppError, not_found
from app.core.permissions import ROLE_PERMISSIONS, Permission
from app.core.security import ACCESS_COOKIE, CSRF_COOKIE, CSRF_HEADER, read_access_token
from app.models import Membership, User, UserSession
from app.models.accounts import Role

_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def authenticate(session: Session, connection: HTTPConnection) -> User:
    """The signed-in user, for requests and WebSockets. A revoked session stops working at once."""
    ids = read_access_token(connection.cookies.get(ACCESS_COOKIE, ""))
    if ids:
        user_id, family_id = ids
        active = exists().where(
            UserSession.family_id == family_id,
            UserSession.user_id == user_id,
            UserSession.revoked_at.is_(None),
        )
        user = session.scalar(select(User).where(User.id == user_id, active))
        if user:
            return user
    raise AppError(401, "unauthenticated", "Sign in to continue.")


def check_csrf(request: Request) -> None:
    """Another site can make the browser send our cookies, but it cannot read one to copy it into a header."""
    if request.method in _SAFE_METHODS:
        return
    cookie = request.cookies.get(CSRF_COOKIE, "")
    header = request.headers.get(CSRF_HEADER, "")
    if not cookie or not secrets.compare_digest(cookie.encode(), header.encode()):
        raise AppError(403, "csrf_failed", "The security token is missing or wrong. Reload the page.")


def get_current_user(request: Request, session: SessionDep) -> User:
    user = authenticate(session, request)
    check_csrf(request)
    return user


def client_ip(request: Request) -> str:
    """The caller's address, for rate limits.

    Anyone can send X-Forwarded-For. Each of our proxies adds the address it saw at the end, so only the last
    `trusted_proxy_count` entries are real.
    """
    peer = request.client.host if request.client else "unknown"
    count = get_settings().trusted_proxy_count
    forwarded = ",".join(request.headers.getlist("x-forwarded-for")).split(",")
    value = forwarded[-count].strip() if 0 < count <= len(forwarded) else peer
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return peer
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped:
            return str(address.ipv4_mapped)
        # One home or server gets a whole /64, so counting single addresses would limit nothing.
        return str(ipaddress.IPv6Network((address, 64), strict=False))
    return str(address)


CurrentUser = Annotated[User, Depends(get_current_user)]


@dataclass(frozen=True)
class Member:
    organisation_id: uuid.UUID
    user_id: uuid.UUID
    role: Role

    def can(self, permission: Permission) -> bool:
        return permission in ROLE_PERMISSIONS[self.role]


def find_member(session: Session, organisation_id: uuid.UUID, user_id: uuid.UUID) -> Member:
    role = session.scalar(
        select(Membership.role).where(
            Membership.organisation_id == organisation_id, Membership.user_id == user_id
        )
    )
    if role is None:
        raise not_found()
    return Member(organisation_id, user_id, role)


def require(permission: Permission) -> Callable[..., Member]:
    """Use on every tenant route: `member: Annotated[Member, Depends(require(Permission.VIEW))]`.

    Someone outside the organisation gets 404, a member without the permission gets 403.
    """

    def dependency(
        organisation_id: Annotated[uuid.UUID, Path()], user: CurrentUser, session: SessionDep
    ) -> Member:
        member = find_member(session, organisation_id, user.id)
        if not member.can(permission):
            raise AppError(403, "forbidden", "Your role does not allow this.")
        return member

    return dependency
