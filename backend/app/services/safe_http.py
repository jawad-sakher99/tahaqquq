"""POST to an address a customer chose, without letting it reach our own network (SSRF).

The name is resolved once, inside the connection: every address must be public, and the socket is opened to exactly
one of the checked addresses. TLS still verifies the certificate against the host name. There are no redirects, no
proxies, and the response body is never read.
"""

import ipaddress
import re
import socket
import ssl
import time
from collections.abc import Iterable
from typing import Any

import httpcore
import httpx

from app.core.config import get_settings

DEADLINE_SECONDS = 10.0
MAX_URL_LENGTH = 2000

_PORTS = {443, 8443}
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_GLOBAL_UNICAST = ipaddress.ip_network("2000::/3")
# Azure's metadata and platform service sits on a public address.
_CLOUD_INTERNAL = {ipaddress.ip_address("168.63.129.16")}


class UnsafeUrl(ValueError):
    """The URL has a form we never call."""


class AddressRefused(Exception):
    """The host is unknown or not on the public internet. One error for both, so nobody can probe internal names."""


class DeliveryError(Exception):
    """No answer arrived. `code` is stable and safe to show."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def parse_url(url: str) -> httpx.URL:
    """The same parsed value is checked and called, so two parsers can never disagree about the host."""
    try:
        parsed = httpx.URL(url)
    except (httpx.InvalidURL, UnicodeError) as error:
        raise UnsafeUrl("not a URL") from error
    if len(url) > MAX_URL_LENGTH or not parsed.raw_host:
        raise UnsafeUrl("not a complete URL")
    # "@" is looked for as text too: "https://@host" parses with empty credentials.
    if parsed.userinfo or "@" in re.split("[/?#]", url.partition("://")[2])[0]:
        raise UnsafeUrl("credentials in the URL")
    if parsed.fragment:
        raise UnsafeUrl("fragment in the URL")
    if get_settings().webhook_allow_private:
        if parsed.scheme not in ("http", "https"):
            raise UnsafeUrl("scheme")
    elif parsed.scheme != "https" or (443 if parsed.port is None else parsed.port) not in _PORTS:
        raise UnsafeUrl("scheme or port")
    return parsed


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        # Addresses that carry an IPv4 address are judged by the one they carry.
        carried = ip.ipv4_mapped or ip.sixtofour
        if carried is None and ip in _NAT64:
            carried = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if carried is not None:
            return is_public(str(carried))
        if ip not in _GLOBAL_UNICAST:
            return False
    return ip.is_global and not ip.is_multicast and not ip.is_reserved and ip not in _CLOUD_INTERNAL


def resolve(host: str, port: int) -> str:
    """One address to connect to. A single address that is not public refuses the whole name."""
    # shortcut: the lookup is limited by the system resolver, not by our deadline; use dnspython if it ever hangs.
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as error:
        raise AddressRefused from error
    addresses = [str(entry[4][0]) for entry in found]
    if not addresses:
        raise AddressRefused
    if not get_settings().webhook_allow_private and not all(is_public(address) for address in addresses):
        raise AddressRefused
    return addresses[0]


class _DeadlineStream(httpcore.NetworkStream):
    """Limits the whole exchange. A timeout per read would let a server hold a worker by sending one byte at a time."""

    def __init__(self, stream: httpcore.NetworkStream, deadline: float) -> None:
        self._stream = stream
        self._deadline = deadline

    def _left(self) -> float:
        left = self._deadline - time.monotonic()
        if left <= 0:
            raise httpcore.ReadTimeout("deadline")
        return left

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        return self._stream.read(max_bytes, self._left())

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self._stream.write(buffer, self._left())

    def close(self) -> None:
        self._stream.close()

    def start_tls(
        self, ssl_context: ssl.SSLContext, server_hostname: str | None = None, timeout: float | None = None
    ) -> httpcore.NetworkStream:
        stream = self._stream.start_tls(ssl_context, server_hostname, self._left())
        return _DeadlineStream(stream, self._deadline)

    def get_extra_info(self, info: str) -> Any:
        return self._stream.get_extra_info(info)


class _CheckedBackend(httpcore.NetworkBackend):
    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.NetworkStream:
        address = resolve(host, port)
        # Counted after the lookup, which has its own limit.
        deadline = time.monotonic() + DEADLINE_SECONDS
        stream = httpcore.SyncBackend().connect_tcp(address, port, DEADLINE_SECONDS)
        return _DeadlineStream(stream, deadline)


def post(url: str, body: bytes, headers: dict[str, str]) -> int:
    """The status code. Raises DeliveryError when there was none."""
    try:
        parsed = parse_url(url)
        target = httpcore.URL(
            scheme=parsed.raw_scheme, host=parsed.raw_host, port=parsed.port, target=parsed.raw_path
        )
        # Straight to httpcore: unlike an httpx client it knows no redirects, cookies or proxy variables.
        with (
            httpcore.ConnectionPool(
                ssl_context=httpx.create_ssl_context(trust_env=False), network_backend=_CheckedBackend()
            ) as pool,
            pool.stream(
                "POST",
                target,
                headers=[("Host", parsed.netloc.decode("ascii")), *headers.items()],
                content=body,
            ) as response,
        ):
            return response.status
    except (UnsafeUrl, AddressRefused) as error:
        raise DeliveryError("address_refused") from error
    except httpcore.TimeoutException as error:
        raise DeliveryError("timeout") from error
    except (httpcore.NetworkError, httpcore.ProtocolError) as error:
        # httpcore's pool raises its errors `from None`, which empties __cause__ and leaves __context__.
        tls = isinstance(error.__context__, ssl.SSLError)
        raise DeliveryError("tls_failed" if tls else "connection_failed") from error
