import json
import logging
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core.errors import AppError, register_error_handlers
from app.core.logging import JsonFormatter, RequestLogMiddleware
from app.core.money import PositiveMoney


class Body(BaseModel):
    amount: PositiveMoney


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    register_error_handlers(app)
    app.add_middleware(RequestLogMiddleware)

    @app.get("/known")
    def known() -> None:
        raise AppError(409, "taken", "Already used.", {"field": "email"})

    @app.get("/crash/{token}")
    def crash(token: str) -> None:
        raise RuntimeError("secret detail")

    @app.get("/half")
    def half() -> StreamingResponse:
        def content() -> Iterator[str]:
            yield "first part"
            raise RuntimeError("secret detail")

        return StreamingResponse(content())

    @app.post("/money")
    def money(body: Body) -> Body:
        return body

    return TestClient(app, raise_server_exceptions=False)


def test_known_error_has_the_shared_shape(client: TestClient) -> None:
    response = client.get("/known")
    assert response.status_code == 409
    assert response.json()["error"] == {
        "code": "taken",
        "message": "Already used.",
        "details": {"field": "email"},
        "request_id": response.headers["x-request-id"],
    }


def test_unknown_route_and_crash_reveal_nothing(client: TestClient) -> None:
    assert client.get("/nope").json()["error"]["code"] == "not_found"
    response = client.get("/crash/abc")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "secret detail" not in response.text


def test_a_crash_after_the_first_part_never_looks_like_a_complete_answer(client: TestClient) -> None:
    with pytest.raises(RuntimeError):
        TestClient(client.app).get("/half")


def test_validation_error_does_not_echo_the_input(client: TestClient) -> None:
    response = client.post("/money", json={"amount": "not-a-number-0791234567"})
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == ["body", "amount"]
    assert "0791234567" not in response.text


@pytest.mark.parametrize("amount", ["0", "-1", "1.2345", "NaN", "Infinity", "1000000000", 1.5, True])
def test_money_rejects_unsafe_amounts(client: TestClient, amount: object) -> None:
    content = json.dumps({"amount": amount})
    assert client.post("/money", content=content).status_code == 422


def test_money_is_a_three_decimal_string(client: TestClient) -> None:
    assert client.post("/money", json={"amount": "12.5"}).json() == {"amount": "12.500"}


def test_request_log_uses_the_route_template(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="app.request"):
        client.get("/crash/private-token")
    record = next(r for r in caplog.records if r.name == "app.request")
    entry = json.loads(JsonFormatter().format(record))
    assert entry["route"] == "/crash/{token}"
    assert entry["status"] == 500
    assert "private-token" not in json.dumps(entry)
