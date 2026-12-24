"""Accounts and sessions through the real routes, with the cookies a browser would keep."""

import json
import re
import threading
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar, Self

import jwt
import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.errors import AppError
from app.core.security import ACCESS_COOKIE, CSRF_COOKIE, CSRF_HEADER, REFRESH_COOKIE, hash_token
from app.main import app
from app.models import EmailToken, RateLimit, User, UserSession
from app.services import auth, passwords, rate_limit

EMAIL, PASSWORD = "owner@example.com", "a long enough password"
OTHER_PASSWORD = "another long password"


class Clock(datetime):
    """The time that the rate limits see. Their windows start at fixed moments, so a real clock would make tests fail now and then."""

    moment: ClassVar[datetime] = datetime(2026, 6, 1, 12, 0, 1, tzinfo=UTC)

    @classmethod
    def now(cls, tz: Any = None) -> Self:
        return cls.fromtimestamp(cls.moment.timestamp(), tz)


class Browser:
    """Keeps cookies and sends the CSRF header, like the web app."""

    def __init__(self, ip: str = "203.0.113.1") -> None:
        self.http = TestClient(
            app, base_url="https://testserver", raise_server_exceptions=False, client=(ip, 5000)
        )

    def cookie(self, name: str) -> str | None:
        return next((cookie.value for cookie in self.http.cookies.jar if cookie.name == name), None)

    def request(self, method: str, path: str, **options: Any) -> Response:
        headers = {CSRF_HEADER: self.cookie(CSRF_COOKIE) or "", **options.pop("headers", {})}
        response: Response = self.http.request(method, f"/api{path}", headers=headers, **options)
        return response

    def post(self, path: str, **body: Any) -> Response:
        # json.dumps also writes what the client's own encoder refuses, such as half a surrogate pair.
        headers = {"content-type": "application/json"}
        return self.request("POST", f"/auth/{path}", content=json.dumps(body), headers=headers)

    def sign_in(self, email: str = EMAIL, password: str = PASSWORD) -> Response:
        return self.post("sign-in", email=email, password=password)

    def is_signed_in(self) -> bool:
        return self.request("GET", "/auth/me").status_code == 200

    def copy(self) -> "Browser":
        """A thief, or a second tab, with the same cookies."""
        other = Browser()
        for cookie in self.http.cookies.jar:
            other.http.cookies.jar.set_cookie(cookie)
        return other


@pytest.fixture(autouse=True)
def _cheap_passwords(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    if "real_hashing" not in request.fixturenames:
        cheap = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
        monkeypatch.setattr(passwords, "_hasher", cheap)
        monkeypatch.setattr(passwords, "_UNKNOWN_USER_HASH", cheap.hash("nobody"))


@pytest.fixture
def real_hashing() -> None:
    """Asks for the hashing of production."""


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> type[Clock]:
    monkeypatch.setattr(Clock, "moment", Clock.moment)
    monkeypatch.setattr(rate_limit, "datetime", Clock)
    return Clock


@pytest.fixture(autouse=True)
def outbox(db: Session, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, str]]:
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(auth, "send_email", lambda *message: sent.append(message))
    return sent


@pytest.fixture
def owner(db: Session) -> User:
    user = User(
        id=uuid.uuid4(),
        email=EMAIL,
        password_hash=passwords.hash_password(PASSWORD),
        email_verified_at=datetime.now(UTC),
    )
    db.add(user)
    db.commit()
    return user


@pytest.fixture
def browser(owner: User) -> Browser:
    browser = Browser()
    assert browser.sign_in().status_code == 200
    return browser


def token_in(message: tuple[str, str, str]) -> str:
    found = re.search(r"/(?:verify-email|reset-password)#(\S+)", message[2])
    assert found
    return found[1]


def answer(response: Response) -> tuple[int, Any, dict[str, str]]:
    """Everything a caller sees, without the id that is different every time."""
    body = response.json() if response.content else None
    if body and "error" in body:
        body["error"].pop("request_id")
    return response.status_code, body, {k: v for k, v in response.headers.items() if k != "x-request-id"}


def code(response: Response) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def later(db: Session, seconds: int) -> None:
    """Moves everything that was revoked into the past."""
    db.execute(
        update(UserSession)
        .where(UserSession.revoked_at.is_not(None))
        .values(revoked_at=UserSession.revoked_at - timedelta(seconds=seconds))
    )
    db.commit()


# Sign-up and confirmation


def test_a_new_account_works_after_the_link_and_the_password(outbox: list[tuple[str, str, str]]) -> None:
    browser = Browser()
    assert (
        browser.post("sign-up", email="New@Example.com", password=PASSWORD, language="ar").status_code == 204
    )
    assert not browser.http.cookies
    assert outbox[0][0].lower() == "new@example.com"
    token = token_in(outbox[0])
    assert code(browser.sign_in("new@example.com")) == (403, "email_not_verified")

    # A wrong password keeps the link.
    assert code(browser.post("verify-email", token=token, password="wrong")) == (401, "invalid_credentials")
    assert code(browser.sign_in("new@example.com")) == (403, "email_not_verified")
    assert browser.post("verify-email", token=token, password=PASSWORD).status_code == 204
    assert code(browser.post("verify-email", token=token, password=PASSWORD)) == (400, "link_invalid")
    signed_in = browser.sign_in("NEW@example.com")
    assert signed_in.status_code == 200
    assert signed_in.json()["language"] == "ar"


def test_a_click_on_somebody_elses_sign_up_does_not_open_their_account(
    outbox: list[tuple[str, str, str]],
) -> None:
    stranger, victim = Browser("198.51.100.1"), Browser("198.51.100.2")
    stranger.post("sign-up", email=EMAIL, password="password of the stranger", language="en")
    click = victim.post("verify-email", token=token_in(outbox[0]), password=PASSWORD)
    assert code(click) == (401, "invalid_credentials")
    # The owner of the address takes the account with a reset.
    victim.post("sign-up", email=EMAIL, password=PASSWORD, language="en")
    assert victim.post("reset-password", token=token_in(outbox[1]), password=PASSWORD).status_code == 204
    assert victim.sign_in().status_code == 200
    assert code(stranger.sign_in(EMAIL, "password of the stranger")) == (401, "invalid_credentials")
    click = stranger.post("verify-email", token=token_in(outbox[0]), password="password of the stranger")
    assert code(click) == (400, "link_invalid")


def test_sign_up_does_not_say_that_the_email_exists(
    owner: User, outbox: list[tuple[str, str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    work: list[str] = []
    hash_password = passwords.hash_password

    def counted(password: str) -> str:
        work.append("hash")
        return hash_password(password)

    monkeypatch.setattr(passwords, "hash_password", counted)
    browser = Browser()
    new = browser.post("sign-up", email="new@example.com", password=OTHER_PASSWORD, language="en")
    new_work, work[:] = list(work), []
    known = browser.post("sign-up", email=EMAIL.upper(), password=OTHER_PASSWORD, language="en")
    assert answer(new) == answer(known)
    assert new_work == work == ["hash"]
    assert len(outbox) == 2
    assert outbox[1][0] == EMAIL
    assert "already" in outbox[1][1]
    # Nothing about the account changed.
    assert browser.sign_in().status_code == 200
    assert code(browser.sign_in(password=OTHER_PASSWORD)) == (401, "invalid_credentials")


def test_sign_in_does_not_say_that_the_email_exists(
    owner: User, monkeypatch: pytest.MonkeyPatch, db: Session
) -> None:
    work: list[str] = []
    verify = passwords.verify_password

    def counted(password_hash: str | None, password: str) -> bool:
        work.append("verify")
        return verify(password_hash, password)

    monkeypatch.setattr(passwords, "verify_password", counted)
    unknown = Browser().sign_in("nobody@example.com")
    wrong = Browser().sign_in(password="wrong")
    assert answer(unknown) == answer(wrong)
    assert code(wrong) == (401, "invalid_credentials")
    assert work == ["verify", "verify"]
    # An unconfirmed account is only told to somebody who knows its password.
    db.execute(update(User).values(email_verified_at=None))
    db.commit()
    assert answer(Browser().sign_in(password="wrong")) == answer(wrong)


def test_an_unknown_user_costs_the_same_hashing_as_a_wrong_password(real_hashing: None) -> None:
    stored = passwords.hash_password(PASSWORD)
    assert stored.startswith("$argon2id$")
    assert passwords._UNKNOWN_USER_HASH.rsplit("$", 2)[0] == stored.rsplit("$", 2)[0]
    assert not passwords.verify_password(None, PASSWORD)
    assert not passwords.verify_password(stored, PASSWORD + " ")
    assert passwords.verify_password(stored, PASSWORD)


@pytest.mark.parametrize("path", ["forgot-password", "resend-verification"])
def test_asking_for_a_link_does_not_say_that_the_email_exists(
    path: str, owner: User, outbox: list[tuple[str, str, str]]
) -> None:
    browser = Browser()
    known, unknown = browser.post(path, email=EMAIL), browser.post(path, email="nobody@example.com")
    assert answer(known) == answer(unknown)
    assert known.status_code == 204
    # A confirmed address gets no second confirmation link.
    assert [message[0] for message in outbox] == ([EMAIL] if path == "forgot-password" else [])


def test_a_broken_mail_server_is_not_visible_in_the_answer(
    owner: User, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*_: str) -> None:
        raise OSError(f"mailbox {EMAIL} refused")

    monkeypatch.setattr(auth, "send_email", broken)
    assert Browser().post("forgot-password", email=EMAIL).status_code == 204
    assert "email not sent" in caplog.text
    assert EMAIL not in caplog.text


@pytest.mark.parametrize(
    "body",
    [
        {"email": EMAIL, "password": "nine char", "language": "en"},
        {"email": EMAIL, "password": "x" * 129, "language": "en"},
        {"email": "no address", "password": PASSWORD, "language": "en"},
        {"email": "a\x00b@example.com", "password": PASSWORD, "language": "en"},
        {"email": EMAIL, "password": "\ud800" * 12, "language": "en"},
        {"email": EMAIL, "password": PASSWORD, "language": "fr"},
    ],
)
def test_bad_sign_ups_are_refused_without_repeating_the_password(body: dict[str, str], db: Session) -> None:
    response = Browser().post("sign-up", **body)
    assert code(response) == (422, "invalid_input")
    assert PASSWORD not in response.text
    assert "nine char" not in response.text
    assert db.scalar(select(User)) is None


# Links


def test_a_link_works_once_in_time_and_for_its_own_purpose(
    owner: User, outbox: list[tuple[str, str, str]], db: Session
) -> None:
    browser = Browser()
    browser.post("sign-up", email="new@example.com", password=PASSWORD, language="en")
    browser.post("forgot-password", email=EMAIL)
    confirm, reset = token_in(outbox[0]), token_in(outbox[1])
    invalid = (400, "link_invalid")
    assert code(browser.post("reset-password", token=confirm, password=OTHER_PASSWORD)) == invalid
    assert code(browser.post("verify-email", token=reset, password=PASSWORD)) == invalid
    assert code(browser.post("reset-password", token="unknown", password=OTHER_PASSWORD)) == invalid

    lifetimes = {t.purpose: t.expires_at - datetime.now(UTC) for t in db.scalars(select(EmailToken))}
    assert timedelta(hours=23) < lifetimes["verify_email"] <= timedelta(hours=24)
    assert timedelta(minutes=59) < lifetimes["reset_password"] <= timedelta(hours=1)
    db.execute(update(EmailToken).values(expires_at=datetime.now(UTC)))
    db.commit()
    assert code(browser.post("reset-password", token=reset, password=OTHER_PASSWORD)) == invalid
    assert code(browser.post("verify-email", token=confirm, password=PASSWORD)) == invalid
    # Stored as hashes only.
    assert {t.token_hash for t in db.scalars(select(EmailToken))} == {hash_token(confirm), hash_token(reset)}


def test_a_reset_ends_every_session_and_every_other_link(
    browser: Browser, outbox: list[tuple[str, str, str]]
) -> None:
    phone = Browser()
    phone.sign_in()
    stranger = Browser("198.51.100.9")
    for _ in range(2):
        stranger.post("forgot-password", email=EMAIL)
    first, second = map(token_in, outbox)
    response = phone.post("reset-password", token=second, password=OTHER_PASSWORD)
    assert response.status_code == 204
    assert not list(phone.http.cookies.jar)
    assert not browser.is_signed_in()
    assert code(browser.post("refresh")) == (401, "unauthenticated")
    assert code(stranger.post("reset-password", token=first, password=PASSWORD)) == (400, "link_invalid")
    assert code(browser.sign_in()) == (401, "invalid_credentials")
    assert browser.sign_in(password=OTHER_PASSWORD).status_code == 200


def test_a_reset_during_a_sign_in_with_the_old_password_wins(
    owner: User, monkeypatch: pytest.MonkeyPatch, db: Session
) -> None:
    verify = passwords.verify_password

    def slow(password_hash: str | None, password: str) -> bool:
        result = verify(password_hash, password)
        db.execute(update(User).values(password_hash=passwords.hash_password(OTHER_PASSWORD)))
        db.commit()
        return result

    monkeypatch.setattr(passwords, "verify_password", slow)
    assert code(Browser().sign_in()) == (401, "invalid_credentials")
    assert db.scalar(select(UserSession)) is None


# Sessions


def test_the_cookies_are_set_safely(owner: User, db: Session) -> None:
    browser = Browser()
    response = browser.sign_in()
    flags = {}
    for header in response.headers.get_list("set-cookie"):
        first, *rest = header.split("; ")
        name, value = first.split("=", 1)
        flags[name] = {part.lower() for part in rest}
        assert name == CSRF_COOKIE or value not in response.text
    assert flags.keys() == {ACCESS_COOKIE, REFRESH_COOKIE, CSRF_COOKIE}
    for name, found in flags.items():
        assert {"secure", "samesite=lax"} <= found
        assert ("httponly" in found) == (name != CSRF_COOKIE)
        assert not [flag for flag in found if flag.startswith("domain")]
    assert {"path=/", "max-age=600"} <= flags[ACCESS_COOKIE]
    assert "path=/api/auth" in flags[REFRESH_COOKIE]
    age = next(int(flag[8:]) for flag in flags[REFRESH_COOKIE] if flag.startswith("max-age="))
    assert 0 <= 30 * 24 * 3600 - age < 60
    refresh = browser.cookie(REFRESH_COOKIE)
    assert refresh
    assert db.scalars(select(UserSession.token_hash)).all() == [hash_token(refresh)]


def test_refreshing_replaces_the_token_and_keeps_the_end_of_the_session(
    browser: Browser, db: Session
) -> None:
    old = browser.cookie(REFRESH_COOKIE)
    ends = db.scalar(select(UserSession.expires_at))
    assert browser.post("refresh").status_code == 204
    assert browser.cookie(REFRESH_COOKIE) not in (None, old)
    assert browser.is_signed_in()
    db.rollback()
    rows = db.scalars(select(UserSession).order_by(UserSession.created_at)).all()
    assert [row.revoked_at is None for row in rows] == [False, True]
    assert {row.expires_at for row in rows} == {ends}
    assert len({row.family_id for row in rows}) == 1


def test_an_old_refresh_token_ends_the_whole_session(browser: Browser, db: Session) -> None:
    phone = Browser()
    phone.sign_in()
    thief = browser.copy()
    browser.post("refresh")
    later(db, 11)
    stolen = thief.post("refresh")
    assert code(stolen) == (401, "unauthenticated")
    assert not list(thief.http.cookies.jar)
    # The access token that is still valid stops too.
    assert not browser.is_signed_in()
    assert code(browser.post("refresh")) == (401, "unauthenticated")
    assert phone.is_signed_in()


def test_a_stolen_token_used_first_is_noticed_when_the_owner_comes_back(
    browser: Browser, db: Session
) -> None:
    thief = browser.copy()
    assert thief.post("refresh").status_code == 204
    later(db, 11)
    assert code(browser.post("refresh")) == (401, "unauthenticated")
    assert not thief.is_signed_in()
    assert code(thief.post("refresh")) == (401, "unauthenticated")


def test_a_second_tab_gets_an_access_token_but_no_refresh_token(browser: Browser, db: Session) -> None:
    tab = browser.copy()
    old = tab.cookie(REFRESH_COOKIE)
    browser.post("refresh")
    later(db, 8)
    response = tab.post("refresh")
    assert response.status_code == 204
    assert [h.split("=")[0] for h in response.headers.get_list("set-cookie")] == [ACCESS_COOKIE]
    assert tab.cookie(REFRESH_COOKIE) == old
    assert tab.is_signed_in()
    assert browser.is_signed_in()
    assert browser.post("refresh").status_code == 204


def test_the_grace_period_does_not_revive_an_ended_session(browser: Browser) -> None:
    tab = browser.copy()
    browser.post("refresh")
    assert browser.post("sign-out").status_code == 204
    assert code(tab.post("refresh")) == (401, "unauthenticated")
    assert not tab.is_signed_in()


def test_a_session_ends_after_its_time(browser: Browser, db: Session) -> None:
    db.execute(update(UserSession).values(expires_at=datetime.now(UTC)))
    db.commit()
    response = browser.post("refresh")
    assert code(response) == (401, "unauthenticated")
    assert not list(browser.http.cookies.jar)


def _signed(claims: dict[str, Any], key: str | None = None, algorithm: str = "HS256") -> str:
    secret = get_settings().secret_key.get_secret_value() if key is None else key
    return jwt.encode(claims, secret, algorithm=algorithm)


def test_only_an_unexpired_access_token_of_ours_signs_in(browser: Browser) -> None:
    good = browser.cookie(ACCESS_COOKIE)
    assert good
    claims = jwt.decode(good, options={"verify_signature": False})
    lifetime = datetime.fromtimestamp(claims["exp"], UTC) - datetime.now(UTC)
    assert timedelta(minutes=9) < lifetime <= timedelta(minutes=10)
    bad = {
        "expired": _signed({**claims, "exp": datetime.now(UTC) - timedelta(seconds=1)}),
        "another key": _signed(claims, "another-secret-key-that-is-long-enough"),
        "no signature": _signed(claims, "", "none"),
        "no expiry": _signed({k: v for k, v in claims.items() if k != "exp"}),
        "no family": _signed({k: v for k, v in claims.items() if k != "fam"}),
        "another user": _signed({**claims, "sub": str(uuid.uuid4())}),
        "another family": _signed({**claims, "fam": str(uuid.uuid4())}),
        "no ids": _signed({**claims, "sub": "x", "fam": "y"}),
        "refresh token": browser.cookie(REFRESH_COOKIE) or "",
        "nothing": "",
    }

    def status(token: str) -> int:
        fresh = Browser()
        return fresh.request("GET", "/auth/me", headers={"cookie": f"{ACCESS_COOKIE}={token}"}).status_code

    assert status(_signed(claims)) == 200
    assert {name: status(token) for name, token in bad.items()} == dict.fromkeys(bad, 401)


def test_signing_out_ends_the_session_everywhere_it_was_copied(browser: Browser) -> None:
    copy, phone = browser.copy(), Browser()
    phone.sign_in()
    assert browser.post("sign-out").status_code == 204
    assert not list(browser.http.cookies.jar)
    assert not copy.is_signed_in()
    assert code(copy.post("refresh")) == (401, "unauthenticated")
    assert phone.is_signed_in()


def _together(*calls: Callable[[], Any]) -> list[Any]:
    start, results = threading.Barrier(len(calls)), [None] * len(calls)

    def run(index: int, call: Callable[[], Any]) -> None:
        start.wait(5)
        results[index] = call()

    threads = [
        threading.Thread(target=run, args=(index, call), daemon=True) for index, call in enumerate(calls)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(15)
    assert not [thread for thread in threads if thread.is_alive()]
    return results


def test_tabs_that_refresh_at_once_make_one_new_token(browser: Browser, db: Session) -> None:
    tabs = [browser.copy() for _ in range(6)]
    responses = _together(*[lambda tab=tab: tab.post("refresh") for tab in tabs])
    assert [response.status_code for response in responses] == [204] * 6
    new = [r for r in responses if any(REFRESH_COOKIE in h for h in r.headers.get_list("set-cookie"))]
    assert len(new) == 1
    db.rollback()
    assert len(db.scalars(select(UserSession).where(UserSession.revoked_at.is_(None))).all()) == 1


def test_a_refresh_at_the_moment_of_a_sign_out_does_not_survive_it(browser: Browser, db: Session) -> None:
    browser.post("sign-out")
    for _ in range(5):
        browser.sign_in()
        tab = browser.copy()
        _together(lambda: browser.post("sign-out"), lambda tab=tab: tab.post("refresh"))  # type: ignore[misc]
        db.rollback()
        assert db.scalars(select(UserSession).where(UserSession.revoked_at.is_(None))).all() == []
        assert not tab.is_signed_in()


# Requests from other sites


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("sign-in", {"email": EMAIL, "password": PASSWORD}),
        ("sign-up", {"email": "new@example.com", "password": PASSWORD, "language": "en"}),
        ("forgot-password", {"email": EMAIL}),
        ("resend-verification", {"email": EMAIL}),
    ],
)
@pytest.mark.parametrize(
    "content_type", ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data", None]
)
def test_what_another_site_can_send_without_asking_is_refused(
    content_type: str | None, path: str, body: dict[str, str], owner: User, outbox: list[Any], db: Session
) -> None:
    headers = {"content-type": content_type} if content_type else {}
    browser = Browser()
    response = browser.request("POST", f"/auth/{path}", content=json.dumps(body), headers=headers)
    assert response.status_code == 422
    assert not list(browser.http.cookies.jar)
    assert outbox == []
    assert len(db.scalars(select(User)).all()) == 1


def test_no_other_site_is_allowed_by_cors(browser: Browser) -> None:
    asks = {"origin": "https://attacker.example", "access-control-request-method": "POST"}
    for path in ("/auth/sign-in", "/organisations"):
        response = browser.request("OPTIONS", path, headers=asks)
        assert response.status_code == 405
        assert not [name for name in response.headers if name.startswith("access-control")]


# Rate limits


def test_ten_sign_ins_per_email_and_address(owner: User, clock: type[Clock]) -> None:
    browser = Browser()
    for attempt in range(10):
        email = EMAIL.upper() if attempt % 2 else EMAIL
        assert code(browser.sign_in(email, "wrong")) == (401, "invalid_credentials")
    limited = browser.sign_in()  # the right password does not help
    assert code(limited) == (429, "rate_limited")
    assert int(limited.headers["retry-after"]) == 15 * 60
    # The owner is not locked out from another place, and other accounts work from here.
    assert Browser("203.0.113.2").sign_in().status_code == 200
    assert code(browser.sign_in("other@example.com")) == (401, "invalid_credentials")
    clock.moment += timedelta(minutes=15)
    assert browser.sign_in().status_code == 200


def test_fifty_sign_ins_per_address(owner: User) -> None:
    browser = Browser()
    for number in range(50):
        assert browser.sign_in(f"user{number}@example.com").status_code == 401
    assert code(browser.sign_in("user50@example.com")) == (429, "rate_limited")
    assert Browser("203.0.113.2").sign_in().status_code == 200


def test_a_hundred_sign_ins_per_email_and_a_blocked_address_uses_up_none(owner: User) -> None:
    attacker = Browser("198.51.100.200")
    for _ in range(30):
        attacker.sign_in(password="wrong")  # only ten of them count
    for number in range(90):
        assert Browser(f"198.51.100.{number}").sign_in(password="wrong").status_code == 401
    assert code(Browser("203.0.113.2").sign_in()) == (429, "rate_limited")


@pytest.mark.parametrize("path", ["sign-up", "resend-verification", "forgot-password"])
def test_emails_are_limited_per_pair_address_and_receiver(path: str, outbox: list[Any], db: Session) -> None:
    def send(ip: str, email: str) -> int:
        body = {"email": email}
        if path == "sign-up":
            body |= {"password": PASSWORD, "language": "en"}
        return Browser(ip).post(path, **body).status_code

    assert [send("203.0.113.1", EMAIL) for _ in range(6)] == [204] * 5 + [429]
    assert [send("203.0.113.3", f"u{n}@example.com") for n in range(31)] == [204] * 30 + [429]
    many = [send(f"198.51.100.{n // 5}", "victim@example.com") for n in range(21)]
    assert many == [204] * 20 + [429]


def test_guessing_the_password_of_a_link_is_limited(outbox: list[tuple[str, str, str]]) -> None:
    Browser().post("sign-up", email=EMAIL, password=PASSWORD, language="en")
    token = token_in(outbox[0])
    for number in range(10):
        guess = Browser(f"198.51.100.{number}").post("verify-email", token=token, password="wrong")
        assert guess.status_code == 401
    last = Browser("198.51.100.99").post("verify-email", token=token, password=PASSWORD)
    assert code(last) == (429, "rate_limited")
    guesser = Browser("203.0.113.9")
    answers = [guesser.post("verify-email", token=f"t{n}", password=PASSWORD).status_code for n in range(31)]
    assert answers == [400] * 30 + [429]


def test_the_counters_hold_no_email_and_no_address(owner: User, db: Session) -> None:
    Browser().sign_in()
    keys = db.scalars(select(RateLimit.key)).all()
    assert len(keys) == 3
    assert all(re.fullmatch("[0-9a-f]{64}", key) for key in keys)


def test_attempts_at_the_same_moment_all_count(db: Session) -> None:
    def attempt() -> bool:
        with get_sessionmaker()() as session:
            try:
                rate_limit.hit(session, "race", 5, timedelta(minutes=1))
            except AppError:
                return False
            return True

    assert sum(_together(*[attempt] * 12)) == 5


@pytest.fixture
def trusted_proxies(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[int], None]]:
    yield lambda count: monkeypatch.setattr(get_settings(), "trusted_proxy_count", count)


@pytest.mark.parametrize("count", [0, 1, 2])
def test_an_invented_forwarded_address_does_not_avoid_the_limit(
    count: int, owner: User, trusted_proxies: Callable[[int], None]
) -> None:
    trusted_proxies(count)
    real = ["", ", 198.51.100.7", ", 198.51.100.7, 10.0.0.2"][count]

    def attempt(number: int, seen: str = real) -> int:
        headers = {"x-forwarded-for": f"203.0.113.{number}{seen}"}
        body = {"email": EMAIL, "password": "wrong"}
        response = Browser("10.0.0.1").request("POST", "/auth/sign-in", json=body, headers=headers)
        return response.status_code

    assert [attempt(number) for number in range(11)] == [401] * 10 + [429]
    # Behind our proxies another visitor has a limit of their own.
    if count:
        assert attempt(1, real.replace("198.51.100.7", "198.51.100.8")) == 401


# The profile


def test_the_language_is_the_only_thing_a_user_changes_here(browser: Browser, db: Session) -> None:
    body = {"language": "ar", "email": "other@example.com", "id": str(uuid.uuid4())}
    response = browser.request("PATCH", "/auth/me", json=body)
    assert response.status_code == 200
    assert (response.json()["language"], response.json()["email"]) == ("ar", EMAIL)
    assert response.json().keys() == {"id", "email", "language"}


def test_the_demo_account_is_closed_outside_the_demo() -> None:
    assert code(Browser().post("demo")) == (404, "not_found")
