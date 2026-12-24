"""Settings, the caller's address and the log format, without a database."""

import json
import logging
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from starlette.requests import Request

from app.api.deps import client_ip
from app.core.config import Settings, get_settings
from app.core.logging import JsonFormatter

BACKEND = Path(__file__).parents[2]
GOOD_KEY = "a-key-of-our-own-with-more-than-32-characters"
DATABASE = "postgresql://tahaqquq@db.example/tahaqquq"


def settings(**values: Any) -> Settings:
    defaults = {"_env_file": None, "database_url": DATABASE, "secret_key": GOOD_KEY}
    return Settings(**{**defaults, **values})


def _example_key() -> str:
    lines = (BACKEND.parent / ".env.example").read_text(encoding="utf-8").splitlines()
    return next(line.partition("=")[2].strip() for line in lines if line.startswith("SECRET_KEY="))


def test_production_refuses_the_key_that_everybody_can_read() -> None:
    example = _example_key()
    assert settings(environment="development", secret_key=example)
    with pytest.raises(ValidationError, match="SECRET_KEY") as error:
        settings(environment="production", secret_key=example)
    assert example not in str(error.value)
    assert settings(environment="production").cookie_secure


def test_production_refuses_webhooks_to_private_addresses() -> None:
    assert settings(environment="development", webhook_allow_private=True)
    with pytest.raises(ValidationError, match="WEBHOOK_ALLOW_PRIVATE"):
        settings(environment="production", webhook_allow_private=True)


def test_a_short_key_is_refused_without_printing_it() -> None:
    with pytest.raises(ValidationError) as error:
        settings(secret_key="short-secret")
    assert "short-secret" not in str(error.value)
    assert GOOD_KEY not in repr(settings())


PEER = "10.0.0.1"


@pytest.mark.parametrize(
    ("trusted", "headers", "expected"),
    [
        # Nobody in front of us: the header is an invention.
        (0, ["203.0.113.1"], PEER),
        (0, [], PEER),
        # One proxy adds the address it saw at the end.
        (1, ["198.51.100.7"], "198.51.100.7"),
        (1, ["203.0.113.1, 198.51.100.7"], "198.51.100.7"),
        (1, ["203.0.113.1", "198.51.100.7"], "198.51.100.7"),
        (1, [], PEER),
        (1, ["203.0.113.1,"], PEER),
        # Two proxies: the last entry is our own first proxy.
        (2, ["198.51.100.7, 10.0.0.2"], "198.51.100.7"),
        (2, ["203.0.113.1, 198.51.100.7, 10.0.0.2"], "198.51.100.7"),
        (2, ["203.0.113.1", "198.51.100.7, 10.0.0.2"], "198.51.100.7"),
        (2, ["10.0.0.2"], PEER),
        # Other forms
        (1, ["not an address"], PEER),
        (1, ["2001:db8:1:2:3:4:5:6"], "2001:db8:1:2::/64"),
        (1, ["2001:db8:1:2:ffff::1"], "2001:db8:1:2::/64"),
        (1, ["::ffff:198.51.100.7"], "198.51.100.7"),
    ],
)
def test_the_callers_address(
    trusted: int, headers: list[str], expected: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "trusted_proxy_count", trusted)
    lines = [(b"x-forwarded-for", value.encode()) for value in headers]
    request = Request({"type": "http", "headers": lines, "client": (PEER, 1234)})
    assert client_ip(request) == expected


def test_the_log_names_every_error_of_a_chain_without_its_message() -> None:
    # Not written inside fail(), because a traceback quotes the lines of code.
    quoted = "Zeinab 0791234567", "row of Zeinab"

    def fail() -> None:
        try:
            raise ValueError(quoted[0])
        except ValueError as cause:
            raise RuntimeError(quoted[1]) from cause

    try:
        fail()
    except RuntimeError as error:
        info = (type(error), error, error.__traceback__)
    record = logging.makeLogRecord({"msg": "failed", "exc_info": info, "payment_id": 7})
    line = JsonFormatter().format(record)
    entry = json.loads(line)
    assert "\n" not in line
    assert entry["payment_id"] == 7
    assert entry["exception"].index("ValueError") < entry["exception"].index("RuntimeError")
    assert "in fail" in entry["exception"]
    assert "Zeinab" not in line
