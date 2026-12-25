"""The one way Pyrite reads the web.

Every download goes through `fetch`, so three rules hold everywhere at once:

- Nothing is read past a limit the caller names, and a gzip answer is unzipped only up to that same limit. A small
  answer that would unzip to gigabytes is refused, not unzipped.
- Every request says it comes from Pyrite, with the same User-Agent.
- With `public_only`, for an address someone typed or pasted, the connection is made only to a public address: the
  name is looked up and every address it gives is checked at the moment of connecting, and the socket goes to the
  address that passed. A name that answers public to one lookup and this computer to the next (DNS rebinding) never
  reaches this computer. Every redirect is held to the same rule. Through an HTTP proxy the proxy looks the name up
  itself, so there only the check before connecting applies.
- The whole answer has a time limit, not only each read of it, so a site that sends a byte now and then ends as one that
  took too long, rather than holding a board check for hours (#820).

What fails comes back as urllib's own errors (`urllib.error.HTTPError` for an error status, `OSError` for a failed
connection), plus `TooLarge`, `TooSlow`, `NotWeb` and `NotPublic` here, so each caller keeps its own wording.
"""
import functools
import http.client
import io
import ipaddress
import socket
import time
import urllib.request
import zlib
from dataclasses import dataclass, field
from email.message import Message
from typing import Any
from urllib.parse import urlparse

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) job-search-pyrite/1.0"
# The most a public data file (the BLS, Census and BEA lists) may be, unzipped. The largest is a few megabytes.
MAX_DATA_FILE = 100_000_000
# How long one answer may take in all, in seconds, however steadily it comes. The largest list takes a few minutes on a
# slow connection.
WITHIN = 300


class TooLarge(OSError):
    """The answer, or what it unzips to, is bigger than the caller allows."""


class TooSlow(TimeoutError):
    """The answer took longer in all than the caller allows. Its words are read as any other timeout's are."""

    def __init__(self) -> None:
        super().__init__("timed out: the whole answer took too long")


class NotWeb(ValueError):
    """The address isn't an http or https one with a host."""


class NotPublic(ValueError):
    """The address, or a redirect, points at this computer or a private network."""


class WrongType(ValueError):
    """The answer is a kind of content the caller didn't ask for, such as a PDF where a web page was wanted. Raised
    before its body is read."""

    def __init__(self, content_type: str) -> None:
        super().__init__(content_type)
        self.content_type = content_type


@dataclass
class Response:
    body: bytes
    content_type: str
    charset: str | None
    headers: Message = field(repr=False)
    url: str


def _is_public(ip: str) -> bool:
    address = ipaddress.ip_address(ip.split("%")[0])
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped  # ::ffff:127.0.0.1 is this computer, written another way.
    return address.is_global


def _web_host(url: str) -> str:
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise NotWeb(url)
    return parts.hostname


def check_public(url: str) -> None:
    """Raise NotWeb, NotPublic or socket.gaierror unless every address the URL's host has is a public one. A check
    before connecting, for a clear refusal; the connection itself checks again (see `_public_connection`)."""
    host = _web_host(url)
    for info in socket.getaddrinfo(host, None):
        if not _is_public(str(info[4][0])):
            raise NotPublic(url)


def clock() -> float:
    """What a time limit is measured by. The tests put their own in its place."""
    return time.monotonic()


def ends_in(seconds: float) -> float:
    """The moment `seconds` from now, for `left` and Paced."""
    return clock() + seconds


def left(ends: float) -> float:
    """The seconds until `ends`, or TooSlow once it has passed."""
    seconds = ends - clock()
    if seconds <= 0:
        raise TooSlow
    return seconds


class Paced(io.RawIOBase):
    """What a socket sends, read only until `ends`. A socket's own timeout is for one read, so a server that sends a byte
    before each runs out would never be given up on."""

    def __init__(self, raw: Any, sock: socket.socket, ends: float) -> None:
        super().__init__()
        self._raw, self._sock, self._ends, self._each = raw, sock, ends, sock.gettimeout()

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int | None:
        seconds = left(self._ends)
        self._sock.settimeout(seconds if self._each is None else min(self._each, seconds))
        return self._raw.readinto(buffer)

    def close(self) -> None:
        self._raw.close()
        super().close()


class _PacedResponse(http.client.HTTPResponse):
    """An answer whose status line and headers, as well as its body, come within the limit."""

    def __init__(self, sock: socket.socket, *args: Any, ends: float, **kwargs: Any) -> None:
        super().__init__(sock, *args, **kwargs)
        self.fp = io.BufferedReader(Paced(self.fp.detach(), sock, ends))


class _HTTPConnection(http.client.HTTPConnection):
    """A connection that gives up at `ends`, whatever it's waiting for."""

    def __init__(self, host: str, *, ends: float, timeout: float, **kwargs: Any) -> None:
        super().__init__(host, timeout=min(timeout, left(ends)), **kwargs)
        self.response_class = functools.partial(_PacedResponse, ends=ends)  # type: ignore[assignment]


class _HTTPSConnection(_HTTPConnection, http.client.HTTPSConnection):
    """The same, over TLS."""


def _public_connection(address: tuple[str, int], timeout: Any = socket._GLOBAL_DEFAULT_TIMEOUT,  # type: ignore[attr-defined]
                       source_address: tuple[str, int] | None = None, *args: Any, **kwargs: Any) -> socket.socket:
    """socket.create_connection, made only to an address that was checked in this same lookup."""
    host, port = address
    found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not found or not all(_is_public(str(info[4][0])) for info in found):
        raise NotPublic(host)
    failed: OSError | None = None
    for info in found:
        try:
            return socket.create_connection((str(info[4][0]), port), timeout, source_address)
        except OSError as err:
            failed = err
    raise failed or OSError(f"Couldn't connect to {host}")


class _PublicHTTPConnection(_HTTPConnection):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._create_connection = _public_connection


class _PublicHTTPSConnection(_HTTPSConnection):
    # The TLS layer still checks the certificate against the name, since SNI and the check use self.host, not the IP.
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._create_connection = _public_connection


def _proxied(req: urllib.request.Request) -> bool:
    # Through a proxy, the socket goes to the proxy, which looks the name up itself, so only the check before
    # connecting applies.
    return req.has_proxy() or getattr(req, "_tunnel_host", None) is not None


class _Request(urllib.request.Request):
    """A request that knows when its answer has to be in by, and whether it may only go to a public address."""
    ends = 0.0
    public_only = False


class _HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req: _Request) -> http.client.HTTPResponse:  # type: ignore[override]
        made = _PublicHTTPConnection if req.public_only and not _proxied(req) else _HTTPConnection
        return self.do_open(functools.partial(made, ends=req.ends), req)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req: _Request) -> http.client.HTTPResponse:  # type: ignore[override]
        made = _PublicHTTPSConnection if req.public_only and not _proxied(req) else _HTTPSConnection
        return self.do_open(functools.partial(made, ends=req.ends), req, context=self._context)  # type: ignore[attr-defined]


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if req.public_only:
            check_public(newurl)
        found = super().redirect_request(req, fp, code, msg, headers, newurl)
        if found is not None:
            vars(found).update(ends=req.ends, public_only=req.public_only)  # One limit and one rule for every hop.
        return found


@functools.cache
def _opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_HTTPHandler, _HTTPSHandler, _Redirects)


def _open(request: _Request, timeout: float) -> Any:
    return _opener().open(request, timeout=timeout)


def _gunzip(body: bytes, limit: int) -> bytes:
    """A gzip body unzipped, every member of it, refusing it as soon as the whole passes `limit` bytes rather than
    after."""
    out = b""
    rest = body
    while rest:
        unzip = zlib.decompressobj(16 + zlib.MAX_WBITS)
        try:
            out += unzip.decompress(rest, limit + 1 - len(out))
        except zlib.error as err:
            raise OSError(f"The answer isn't valid gzip: {err}") from None
        if len(out) > limit or unzip.unconsumed_tail:
            raise TooLarge(f"The answer unzips to more than {limit:,} bytes.")
        if not unzip.eof:
            raise OSError("The answer's gzip stops partway.")
        rest = unzip.unused_data
    return out


def fetch(url: str, *, max_bytes: int, timeout: float = 30, data: bytes | None = None, headers: dict[str, str] | None = None,
          public_only: bool = False, types: tuple[str, ...] = (), within: float = WITHIN) -> Response:
    """GET `url` (POST when `data` is given) and return its body, read and unzipped to at most `max_bytes`. `timeout` is
    for each read, and `within` for the whole answer, redirects and all, which raises TooSlow once it's past. With
    `types`, an answer of any other content type raises WrongType before its body is read."""
    _web_host(url)
    if public_only:
        check_public(url)
    sent = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip", **(headers or {})}
    request = _Request(url, data=data, headers=sent)  # _web_host allowed http and https only.
    request.ends, request.public_only = ends_in(within), public_only
    with _open(request, timeout) as resp:
        if types and resp.headers.get_content_type() not in types:
            raise WrongType(resp.headers.get_content_type())
        body = resp.read(max_bytes + 1)
        if len(body) > max_bytes:
            raise TooLarge(f"The answer is more than {max_bytes:,} bytes.")
        if resp.headers.get("Content-Encoding", "").lower() == "gzip":
            body = _gunzip(body, max_bytes)
        return Response(body, resp.headers.get_content_type(), resp.headers.get_content_charset(), resp.headers, resp.url)


__all__ = ["USER_AGENT", "NotPublic", "NotWeb", "Response", "TooLarge", "TooSlow", "WrongType", "check_public", "fetch"]
