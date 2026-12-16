"""
Keeps other websites from using the app.

The app is a web server on this computer, so any page open in the browser
can send it requests. The browser stops such a page from *reading* the
answers, but not from *sending* a form: without a check, a page could start
an update, change settings, stop the app or restore a backup over your data
(cross-site request forgery). Two checks, both in one middleware:

- Changes (POST and friends) must come from the app's own pages. Browsers
  say where a request comes from (`Sec-Fetch-Site`, and `Origin`); anything
  from another site, or another port on this computer, is refused. A request
  carrying neither header isn't from a web page (command-line tools, tests),
  so it can't be a forged one and is let through.
- Every request must be addressed to this computer by name (`Host`). This
  stops "DNS rebinding", where a website points its own name at 127.0.0.1
  to get around the browser's same-origin rule and read your data.
"""

from __future__ import annotations

from collections.abc import Iterable
from urllib.parse import urlsplit

LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "[::1]")

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

# "same-origin": the app's own page. "none": typed in the address bar, a
# bookmark, or a shortcut opening the app.
_ALLOWED_FETCH_SITES = {"same-origin", "none"}


class HostAllowlist(set):
    """The names the app answers to. A set that can grow while the app runs:
    turning on phone access adds this computer's home-network address."""

    def __init__(self, hosts: Iterable[str] = ()):
        super().__init__(h.lower() for h in hosts)

    def add(self, host: str) -> None:
        super().add(host.lower())

    def discard(self, host: str) -> None:
        super().discard(host.lower())


def _hostname(host_header: str) -> str:
    """'localhost:8000' -> 'localhost', '[::1]:8000' -> '[::1]'."""
    host = host_header.strip().lower()
    if host.startswith("["):
        return host[: host.index("]") + 1] if "]" in host else host
    return host.split(":", 1)[0]


def _origin_matches(origin: str, host_header: str) -> bool:
    if origin == "null":  # sandboxed frames, local files, some redirects
        return False
    parts = urlsplit(origin)
    return bool(parts.netloc) and parts.netloc.lower() == host_header.strip().lower()


class SameOriginGuard:
    """ASGI middleware applying both checks. `allowed_hosts=None` skips the
    Host check (tests, and a server deliberately opened to the network)."""

    def __init__(self, app, allowed_hosts: Iterable[str] | None = LOOPBACK_HOSTS):
        self.app = app
        if allowed_hosts is None or isinstance(allowed_hosts, HostAllowlist):
            self.allowed_hosts = allowed_hosts      # shared: may grow later
        else:
            self.allowed_hosts = HostAllowlist(allowed_hosts)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        host = headers.get("host", "")

        if self.allowed_hosts is not None and _hostname(host) not in self.allowed_hosts:
            return await _refuse(send, 400, "Unknown host. Open Chess Mistake Coach at "
                                            "http://127.0.0.1 or http://localhost.")

        if scope["method"] not in SAFE_METHODS:
            fetch_site = headers.get("sec-fetch-site")
            origin = headers.get("origin")
            if fetch_site is not None and fetch_site not in _ALLOWED_FETCH_SITES:
                return await _refuse(send, 403, "Refused: this request came from another website.")
            if origin is not None and not _origin_matches(origin, host):
                return await _refuse(send, 403, "Refused: this request came from another website.")

        return await self.app(scope, receive, send)


async def _refuse(send, status: int, message: str) -> None:
    body = message.encode("utf-8")
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"text/plain; charset=utf-8"),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})
