"""The web app served by the API itself, for hosting with a single service."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from prometheus_client import generate_latest

from app.core.config import get_settings
from app.main import create_app

INDEX = "<!doctype html><title>web app</title>"


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    folder = tmp_path / "site"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text(INDEX)
    (folder / "favicon.svg").write_text("<svg/>")
    (folder / "assets" / "app-1a2b.js").write_text("code")
    (tmp_path / "secret.txt").write_text("SECRET")
    (tmp_path / "site-backup").mkdir()
    (tmp_path / "site-backup" / "secret.txt").write_text("SECRET")
    monkeypatch.setattr(get_settings(), "static_dir", folder)
    # Not entered as a context, so nothing asks for the database.
    return TestClient(create_app(), base_url="https://testserver", raise_server_exceptions=False)


@pytest.mark.parametrize("path", ["/", "/index.html", "/sign-in", "/app/123/collections", "/p/token", "/a.b"])
def test_every_page_address_opens_the_web_app(path: str, site: TestClient) -> None:
    answer = site.get(path)
    assert (answer.status_code, answer.text) == (200, INDEX)
    assert answer.headers["cache-control"] == "no-store"
    assert answer.headers["content-type"].startswith("text/html")
    assert site.head(path).status_code == 200


def test_files_are_served_and_only_assets_are_cached(site: TestClient) -> None:
    asset = site.get("/assets/app-1a2b.js")
    assert (asset.status_code, asset.text) == (200, "code")
    assert "immutable" in asset.headers["cache-control"]
    icon = site.get("/favicon.svg")
    assert (icon.text, icon.headers["cache-control"]) == ("<svg/>", "no-store")


@pytest.mark.parametrize("path", ["/assets/old-9z.js", "/assets/", "/assets/../assets"])
def test_a_missing_asset_is_an_error_that_is_not_cached(path: str, site: TestClient) -> None:
    answer = site.get(path.replace("..", "%2e%2e"))
    assert answer.status_code == 404
    assert answer.json()["error"]["code"] == "not_found"
    assert "immutable" not in answer.headers.get("cache-control", "")


@pytest.mark.parametrize(
    "path",
    [
        *("/%2e%2e/secret.txt", "/..%2fsecret.txt", "/%2e%2e%2f%2e%2e%2fsecret.txt", "/..%5csecret.txt"),
        *(
            "/assets/..%2f..%2fsecret.txt",
            "/assets/%2e%2e/%2e%2e/secret.txt",
            "/..%2fsite-backup%2fsecret.txt",
        ),
        *("/%252e%252e/secret.txt", "//secret.txt", "/%2fsecret.txt", "/secret.txt%00.html", "/%00"),
    ],
)
def test_no_address_leaves_the_folder(path: str, site: TestClient) -> None:
    answer = site.get("https://testserver" + path)
    assert "SECRET" not in answer.text
    assert answer.status_code in (200, 404)


def test_an_absolute_path_is_not_opened(site: TestClient, tmp_path: Path) -> None:
    for path in (f"/{tmp_path.as_posix()}/secret.txt", f"//{tmp_path.as_posix()}/secret.txt"):
        assert "SECRET" not in site.get(f"https://testserver{path}").text


@pytest.mark.parametrize("method", ["GET", "POST", "DELETE"])
@pytest.mark.parametrize("path", ["/api/unknown", "/api/", "/api/organisations/x/unknown", "/api/index.html"])
def test_an_unknown_api_address_stays_a_json_error(method: str, path: str, site: TestClient) -> None:
    answer = site.request(method, path)
    assert answer.status_code == (404 if method == "GET" else 405)
    assert answer.json()["error"]["code"] in ("not_found", "method_not_allowed")
    assert answer.headers["cache-control"] == "no-store"
    assert answer.headers["x-robots-tag"] == "noindex, nofollow"


def test_the_api_still_answers(site: TestClient) -> None:
    assert site.get("/api/health/live").json() == {"status": "ok"}
    assert site.post("/sign-in").status_code == 405


@pytest.mark.parametrize(
    "path", ["/", "/p/token", "/assets/app-1a2b.js", "/assets/none.js", "/api/health/live"]
)
def test_every_answer_has_the_security_headers(path: str, site: TestClient) -> None:
    headers = site.get(path).headers
    assert "default-src 'self'" in headers["content-security-policy"]
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert "unsafe" not in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "no-referrer"
    assert "max-age" in headers["strict-transport-security"]


def test_private_links_are_not_indexed_and_do_not_reach_the_metrics(site: TestClient) -> None:
    assert site.get("/p/private-token-1").headers["x-robots-tag"] == "noindex, nofollow"
    assert "x-robots-tag" not in site.get("/").headers
    assert b"private-token-1" not in generate_latest()
