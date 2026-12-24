"""Webhook addresses are chosen by customers. None of them may reach our own network, and no answer may hold a worker."""

import datetime as dt
import ipaddress
import re
import socket
import ssl
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpcore
import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from app.core.config import get_settings
from app.services import safe_http

PUBLIC = "93.184.216.34"
OK = b"HTTP/1.1 204 No Content\r\n\r\n"

Talk = Callable[[socket.socket], None]


class Server:
    """Counts connections, so a test can prove that none was made."""

    def __init__(self, talk: Talk, tls: ssl.SSLContext | None = None) -> None:
        self.connections = 0
        self.requests: list[bytes] = []
        self._talk = talk
        self._tls = tls
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.port: int = self._listener.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        while True:
            try:
                connection, _ = self._listener.accept()
            except OSError:
                return
            self.connections += 1
            with connection:
                connection.settimeout(5)
                try:
                    if self._tls:
                        with self._tls.wrap_socket(connection, server_side=True) as secured:
                            self._answer(secured)
                    else:
                        self._answer(connection)
                except OSError:
                    pass  # the client left, which many of these tests expect

    def _answer(self, connection: socket.socket) -> None:
        request = connection.recv(65536)
        length = re.search(rb"(?i)content-length: (\d+)", request)
        if length:
            while len(request.partition(b"\r\n\r\n")[2]) < int(length[1]):
                request += connection.recv(65536)
        self.requests.append(request)
        self._talk(connection)

    def close(self) -> None:
        # Closing alone does not wake accept() on every system.
        with socket.create_connection(("127.0.0.1", self.port), 5):
            self._listener.close()
        self._thread.join(10)


@pytest.fixture
def serve() -> Iterator[Callable[..., Server]]:
    servers: list[Server] = []

    def start(answer: bytes | Talk = OK, tls: ssl.SSLContext | None = None) -> Server:
        talk: Talk = (lambda connection: connection.sendall(answer)) if isinstance(answer, bytes) else answer
        servers.append(Server(talk, tls))
        return servers[-1]

    yield start
    for server in servers:
        server.close()


class Names:
    """Replaces DNS. Nothing here ever asks a real name server."""

    def __init__(self) -> None:
        self.answers: dict[str, list[list[str]]] = {}
        self.asked: list[str] = []
        self._real = socket.getaddrinfo

    def set(self, name: str, *answers: list[str]) -> None:
        """One answer per lookup. The last one repeats."""
        self.answers[name] = list(answers)

    def lookup(self, host: str, port: Any, *args: Any, **options: Any) -> Any:
        if re.fullmatch(r"[0-9a-fx.:]+|localhost", host):
            if ":" not in host:
                # Linux reads 2130706433 or 0x7f000001 as an address. Windows would ask a name server.
                host = "127.0.0.1" if host == "localhost" else socket.inet_ntoa(socket.inet_aton(host))
            return self._real(host, port, *args, **options)
        self.asked.append(host)
        answers = self.answers.get(host)
        if answers is None:
            raise socket.gaierror(socket.EAI_NONAME, "unknown name")
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        return [
            (
                socket.AF_INET6 if ":" in address else socket.AF_INET,
                socket.SOCK_STREAM,
                6,
                "",
                (address, port),
            )
            for address in answer
        ]


@pytest.fixture
def names(monkeypatch: pytest.MonkeyPatch) -> Names:
    fake = Names()
    monkeypatch.setattr(socket, "getaddrinfo", fake.lookup)
    return fake


@pytest.fixture
def local_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "webhook_allow_private", True)


def refusal(url: str) -> str:
    with pytest.raises(safe_http.DeliveryError) as refused:
        safe_http.post(url, b"{}", {})
    return refused.value.code


# Addresses


@pytest.mark.parametrize(
    "address",
    [
        *("127.0.0.1", "127.255.255.254", "0.0.0.0", "0.1.2.3", "10.0.0.1", "172.16.0.1", "172.31.255.255"),
        *("192.168.1.1", "169.254.1.1", "169.254.169.254", "169.254.170.2", "168.63.129.16"),
        *("100.64.0.1", "100.100.100.200", "100.127.255.255", "192.0.0.1", "192.0.2.1", "198.18.0.1"),
        *("198.51.100.1", "203.0.113.1", "224.0.0.1", "239.1.1.1", "240.0.0.1", "255.255.255.255"),
        *("::", "::1", "fe80::1", "fe80::1%1", "fc00::1", "fd00:ec2::254", "fec0::1", "ff02::1", "ff0e::1"),
        *("2001:db8::1", "2001::1", "100::1"),
        *("::ffff:127.0.0.1", "::ffff:10.0.0.1", "::ffff:169.254.169.254", "::ffff:100.64.0.1"),
        *("::ffff:168.63.129.16", "::127.0.0.1", "::ffff:0:127.0.0.1"),
        *("64:ff9b::7f00:1", "64:ff9b::a00:1", "64:ff9b::a9fe:a9fe", "64:ff9b::a83f:8110", "64:ff9b:1::1"),
        *("2002:7f00:1::", "2002:a00:1::1", "2002:a9fe:a9fe::1", "2002:c0a8:101::1", "2002:e000:1::1"),
    ],
)
def test_internal_addresses_are_not_public(address: str) -> None:
    assert not safe_http.is_public(address)


@pytest.mark.parametrize(
    "address",
    [
        *("8.8.8.8", "1.1.1.1", PUBLIC, "172.15.0.1", "172.32.0.1", "100.63.0.1", "100.128.0.1"),
        *("2606:4700:4700::1111", "::ffff:8.8.8.8", "64:ff9b::808:808", "2002:808:808::1"),
    ],
)
def test_internet_addresses_are_public(address: str) -> None:
    assert safe_http.is_public(address)


@pytest.mark.parametrize(
    "host",
    [
        *("127.0.0.1", "2130706433", "0x7f000001", "0x7f.0.0.1", "0177.0.0.1", "127.1", "0", "localhost"),
        *("[::1]", "[::ffff:127.0.0.1]", "[::ffff:7f00:1]", "１２７.0.0.1", "127。0。0。1", "①②⑦.0.0.1"),
    ],
)
def test_no_spelling_of_this_computer_is_called(
    host: str, serve: Callable[..., Server], names: Names, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = serve()
    monkeypatch.setattr(safe_http, "_PORTS", {server.port})
    assert refusal(f"https://{host}:{server.port}/") == "address_refused"
    assert server.connections == 0


@pytest.mark.parametrize(
    "answer",
    [
        [PUBLIC, "10.0.0.1"],
        ["10.0.0.1", PUBLIC],
        [PUBLIC, PUBLIC, "::1"],
        ["2606:4700:4700::1111", "::ffff:127.0.0.1"],
        ["169.254.169.254"],
        [],
    ],
)
def test_one_internal_answer_refuses_the_whole_name(answer: list[str], names: Names) -> None:
    names.set("hooks.example.com", answer)
    assert refusal("https://hooks.example.com/") == "address_refused"


def test_an_unknown_name_looks_like_an_internal_one(names: Names) -> None:
    names.set("internal.example.com", ["10.0.0.1"])
    assert refusal("https://unknown.example.com/") == refusal("https://internal.example.com/")


def test_a_name_that_became_internal_after_the_check_is_refused(
    serve: Callable[..., Server], names: Names, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = serve()
    monkeypatch.setattr(safe_http, "_PORTS", {server.port})
    names.set("hooks.example.com", [PUBLIC], ["127.0.0.1"])
    assert safe_http.resolve("hooks.example.com", server.port) == PUBLIC
    assert refusal(f"https://hooks.example.com:{server.port}/") == "address_refused"
    assert server.connections == 0


def test_the_socket_opens_to_the_address_that_was_checked(
    names: Names, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second lookup inside the connection would get the internal answer."""
    opened: list[str] = []

    def connect(_: httpcore.SyncBackend, host: str, *__: Any, **___: Any) -> httpcore.NetworkStream:
        opened.append(host)
        raise httpcore.ConnectError

    monkeypatch.setattr(httpcore.SyncBackend, "connect_tcp", connect)
    names.set("hooks.example.com", [PUBLIC], ["127.0.0.1"])
    assert refusal("https://hooks.example.com/") == "connection_failed"
    assert opened == [PUBLIC]
    assert names.asked == ["hooks.example.com"]


# URLs


@pytest.mark.parametrize(
    "url",
    [
        *("http://hooks.example.com/", "ftp://hooks.example.com/", "file:///etc/passwd", "gopher://h:443/"),
        *("https://hooks.example.com:22/", "https://hooks.example.com:80/", "https://hooks.example.com:0/"),
        *("https://hooks.example.com:5432/", "https://hooks.example.com:99999/"),
        *(
            "https://user@hooks.example.com/",
            "https://user:pw@hooks.example.com/",
            "https://@hooks.example.com/",
        ),
        *("https://:@hooks.example.com/", "https://hooks.example.com\\@127.0.0.1/"),
        *("https://hooks.example.com/#part", "//hooks.example.com/", "hooks.example.com", "https://", ""),
        *("https:///path", "https://hooks.example.com/\r\nX-Header: 1", "https://hooks.example.com/\x00"),
        "https://hooks.example.com/" + "a" * safe_http.MAX_URL_LENGTH,
    ],
)
def test_urls_of_another_form_are_refused(url: str) -> None:
    with pytest.raises(safe_http.UnsafeUrl):
        safe_http.parse_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://hooks.example.com",
        "https://hooks.example.com:443/a",
        "https://hooks.example.com:8443/a?b=c@d",
        "HTTPS://HOOKS.example.com/@team",
    ],
)
def test_ordinary_urls_are_accepted(url: str) -> None:
    assert safe_http.parse_url(url).host == "hooks.example.com"


# Answers


def test_a_redirect_is_an_answer_and_is_not_followed(
    serve: Callable[..., Server], local_allowed: None
) -> None:
    inside = serve()
    location = f"http://127.0.0.1:{inside.port}/".encode()
    server = serve(b"HTTP/1.1 307 Moved\r\nLocation: " + location + b"\r\nContent-Length: 0\r\n\r\n")
    assert safe_http.post(f"http://127.0.0.1:{server.port}/", b"{}", {}) == 307
    assert inside.connections == 0


def test_the_request_names_the_customers_host_and_ignores_proxy_settings(
    serve: Callable[..., Server], names: Names, local_allowed: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    proxy, server = serve(), serve()
    for variable in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "all_proxy"):
        monkeypatch.setenv(variable, f"http://127.0.0.1:{proxy.port}")
    names.set("hooks.example.com", ["127.0.0.1"])
    url = f"http://hooks.example.com:{server.port}/a?b=c"
    assert safe_http.post(url, b'{"a":1}', {"X-Test": "1"}) == 204
    head, _, body = server.requests[0].partition(b"\r\n\r\n")
    lines = head.decode().split("\r\n")
    assert lines[0] == "POST /a?b=c HTTP/1.1"
    assert [line for line in lines if line.lower().startswith("host:")] == [
        f"Host: hooks.example.com:{server.port}"
    ]
    assert "X-Test: 1" in lines
    assert body == b'{"a":1}'
    assert proxy.connections == 0


def test_an_endless_body_is_never_read(serve: Callable[..., Server], local_allowed: None) -> None:
    sent = 0

    def endless(connection: socket.socket) -> None:
        nonlocal sent
        connection.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n")
        while True:
            connection.sendall(b"4000\r\n" + b"a" * 0x4000 + b"\r\n")
            sent += 1

    server = serve(endless)
    started = time.monotonic()
    assert safe_http.post(f"http://127.0.0.1:{server.port}/", b"{}", {}) == 200
    assert time.monotonic() - started < 2
    server.close()
    server.close = lambda: None  # type: ignore[method-assign]
    assert sent < 1000


def _one_byte_at_a_time(connection: socket.socket) -> None:
    for byte in b"HTTP/1.1 200 OK\r\nX-Slow: " + b"a" * 500:
        connection.sendall(bytes([byte]))
        time.sleep(0.02)


def _silent(connection: socket.socket) -> None:
    connection.recv(1)


def _endless_interim_answers(connection: socket.socket) -> None:
    while True:
        connection.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")
        time.sleep(0.005)


@pytest.mark.parametrize("talk", [_one_byte_at_a_time, _silent, _endless_interim_answers])
def test_the_whole_answer_has_one_deadline(
    talk: Talk, serve: Callable[..., Server], local_allowed: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(safe_http, "DEADLINE_SECONDS", 0.3)
    server = serve(talk)
    started = time.monotonic()
    assert refusal(f"http://127.0.0.1:{server.port}/") == "timeout"
    assert time.monotonic() - started < 1.5


def test_a_server_that_never_finishes_the_tls_handshake_has_the_same_deadline(
    serve: Callable[..., Server], local_allowed: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(safe_http, "DEADLINE_SECONDS", 0.3)
    server = serve(_silent)
    started = time.monotonic()
    assert refusal(f"https://127.0.0.1:{server.port}/") == "timeout"
    assert time.monotonic() - started < 1.5


@pytest.mark.parametrize(
    "answer",
    [b"", b"garbage\r\n\r\n", b"HTTP/1.1 200 OK\r\nX-Big: " + b"a" * 300_000, b"HTTP/1.1 abc OK\r\n\r\n"],
    ids=["nothing", "garbage", "huge header", "no status"],
)
def test_a_broken_answer_is_a_failed_delivery(
    answer: bytes, serve: Callable[..., Server], local_allowed: None
) -> None:
    server = serve(answer)
    assert refusal(f"http://127.0.0.1:{server.port}/") == "connection_failed"


def test_a_closed_port_is_a_failed_delivery(local_allowed: None) -> None:
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port = listener.getsockname()[1]
    assert refusal(f"http://127.0.0.1:{port}/") == "connection_failed"


# TLS


class Authority:
    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._key = ec.generate_private_key(ec.SECP256R1())
        self._name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test authority")])
        self.certificate = self._sign(self._name, self._key.public_key(), None, days=30)

    def _sign(
        self, subject: x509.Name, key: ec.EllipticCurvePublicKey, host: str | None, days: int
    ) -> x509.Certificate:
        now = dt.datetime.now(dt.UTC)
        builder = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(self._name)
            .public_key(key)
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=60))
            .not_valid_after(now + dt.timedelta(days=days))
            .add_extension(x509.BasicConstraints(ca=host is None, path_length=None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key), critical=False)
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(self._key.public_key()), critical=False
            )
        )
        if host is None:
            usage = x509.KeyUsage(False, False, False, False, False, True, True, False, False)
            builder = builder.add_extension(usage, critical=True)
        else:
            builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
        return builder.sign(self._key, hashes.SHA256())

    def server_context(self, host: str, days: int = 30) -> ssl.SSLContext:
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
        file = self._folder / "server.pem"
        file.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
            + self._sign(name, key.public_key(), host, days).public_bytes(serialization.Encoding.PEM)
        )
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(file)
        return context


@pytest.fixture
def authority(tmp_path: Path) -> Authority:
    return Authority(tmp_path)


@contextmanager
def trusting(authority: Authority, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The real context with one more authority. Its checks stay as the code configured them."""
    create = httpx.create_ssl_context
    pem = authority.certificate.public_bytes(serialization.Encoding.PEM).decode()

    def with_authority(*args: Any, **options: Any) -> ssl.SSLContext:
        context = create(*args, **options)
        context.load_verify_locations(cadata=pem)
        return context

    with monkeypatch.context() as patch:
        patch.setattr(httpx, "create_ssl_context", with_authority)
        yield


def test_tls_is_checked_against_the_host_name_not_the_address(
    serve: Callable[..., Server],
    names: Names,
    authority: Authority,
    local_allowed: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tls = authority.server_context("hooks.example.com")
    asked_for: list[str | None] = []
    tls.sni_callback = lambda _, name, __: asked_for.append(name)
    server = serve(tls=tls)
    for name in ("hooks.example.com", "other.example.com"):
        names.set(name, ["127.0.0.1"])
    with trusting(authority, monkeypatch):
        assert safe_http.post(f"https://hooks.example.com:{server.port}/", b"{}", {}) == 204
        assert asked_for == ["hooks.example.com"]
        refusal(f"https://other.example.com:{server.port}/")
        refusal(f"https://127.0.0.1:{server.port}/")
    assert len(server.requests) == 1, "nothing may be sent before the certificate is accepted"


def test_an_unknown_authority_and_an_old_certificate_are_refused(
    serve: Callable[..., Server],
    names: Names,
    authority: Authority,
    local_allowed: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    names.set("hooks.example.com", ["127.0.0.1"])
    unknown = serve(tls=authority.server_context("hooks.example.com"))
    refusal(f"https://hooks.example.com:{unknown.port}/")
    old = serve(tls=authority.server_context("hooks.example.com", days=-1))
    with trusting(authority, monkeypatch):
        refusal(f"https://hooks.example.com:{old.port}/")
    assert unknown.requests == old.requests == []


def test_a_refused_certificate_is_reported_as_such(
    serve: Callable[..., Server], names: Names, authority: Authority, local_allowed: None
) -> None:
    """The delivery log shows this code, and the owner has to know that the certificate is the problem."""
    names.set("hooks.example.com", ["127.0.0.1"])
    server = serve(tls=authority.server_context("hooks.example.com"))
    assert refusal(f"https://hooks.example.com:{server.port}/") == "tls_failed"


def test_an_address_in_the_url_is_checked_like_an_answer() -> None:
    assert ipaddress.ip_address(PUBLIC).is_global
    assert safe_http.resolve(PUBLIC, 443) == PUBLIC
    with pytest.raises(safe_http.AddressRefused):
        safe_http.resolve("10.0.0.1", 443)
