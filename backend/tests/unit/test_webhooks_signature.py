"""The signature as the example receiver checks it, and the encryption of the secret."""

import importlib.util
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr

from app.core.config import get_settings
from app.services.encryption import decrypt, derive_key, encrypt
from app.services.webhooks import sign

NOW = 1_800_000_000
BODY = b'{"id":"1","data":{"paid":"15.000"}}'


def load_receiver() -> Any:
    path = Path(__file__).parents[3] / "examples" / "webhook-receiver" / "receiver.py"
    spec = importlib.util.spec_from_file_location("example_receiver", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


receiver = load_receiver()


def genuine(
    *,
    secret: str = "whsec_a",
    stamp: str = str(NOW),
    body: bytes = BODY,
    now: float = NOW,
    signature: str = "",
) -> bool:
    result: bool = receiver.is_genuine(secret, stamp, signature or sign("whsec_a", str(NOW), BODY), body, now)
    return result


def test_the_example_receiver_accepts_our_signature() -> None:
    assert genuine()


def test_the_example_receiver_refuses_anything_that_was_changed() -> None:
    assert not genuine(secret="whsec_b")
    assert not genuine(body=BODY.replace(b"15.000", b"25.000"))
    assert not genuine(stamp=str(NOW + 1))
    assert not genuine(signature=sign("whsec_a", str(NOW), BODY).removeprefix("v1="))
    assert not genuine(signature="v1=")
    assert not genuine(signature="v1=é")


@pytest.mark.parametrize(("age", "accepted"), [(300, True), (301, False), (-300, True), (-301, False)])
def test_the_example_receiver_accepts_five_minutes_of_difference(age: int, accepted: bool) -> None:
    assert genuine(now=NOW + age) is accepted


@pytest.mark.parametrize("stamp", ["", "abc", "-1", "1e9", "١٨٠٠٠٠٠٠٠٠", f" {NOW}", f"{NOW}.0"])
def test_the_example_receiver_refuses_a_timestamp_that_is_not_a_number(stamp: str) -> None:
    assert not genuine(stamp=stamp, signature=sign("whsec_a", stamp, BODY))


def test_a_stored_secret_is_readable_only_with_its_key_and_purpose(monkeypatch: pytest.MonkeyPatch) -> None:
    token = encrypt("webhook-secret", "whsec_a")
    assert "whsec_a" not in token
    assert token != encrypt("webhook-secret", "whsec_a")
    assert decrypt("webhook-secret", token) == "whsec_a"
    assert decrypt("idempotency", token) is None
    assert decrypt("webhook-secret", token[:-6] + "AAAA==") is None
    assert decrypt("webhook-secret", "") is None
    key = derive_key("webhook-secret")
    monkeypatch.setattr(get_settings(), "secret_key", SecretStr("another-secret-key-that-is-long-enough"))
    assert derive_key("webhook-secret") != key
    assert decrypt("webhook-secret", token) is None
