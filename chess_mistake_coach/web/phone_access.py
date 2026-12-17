"""
Using the app from a phone (or tablet, or another computer) on your home Wi-Fi.

Off until turned on in Settings. When on:

- The app also listens on this computer's home-network address (e.g.
  http://192.168.1.23:8000), in addition to 127.0.0.1 where it always runs.
- Every request from another device needs the PIN once: the phone then gets
  a cookie and stays signed in (90 days, or until the PIN is changed).
- Wrong PINs lock that device out for longer each time (30 s, doubling, up
  to an hour), so a 4-digit PIN can't be guessed in any useful time.
- Some things stay on the computer: Settings (including this), backups,
  updating the app and Stop. Phones can do everything else.

Requests from this computer itself never need the PIN. Traffic on the home
network is plain HTTP, like most home devices' own web pages: fine on a
network you trust, not meant for public Wi-Fi.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import secrets
import socket
import threading
import time
from dataclasses import dataclass, field
from http.cookies import SimpleCookie
from urllib.parse import quote

PIN_DIGITS = (4, 8)
COOKIE = "cmc_phone"
COOKIE_MAX_AGE = 90 * 24 * 3600
PBKDF2_ITERATIONS = 200_000

# Allowed for a device that hasn't entered the PIN yet.
OPEN_PATHS = {"/pin", "/favicon.ico"}
# Only on the computer running the app (prefixes).
COMPUTER_ONLY = ("/settings", "/backup", "/api/shutdown", "/api/update")

FREE_FAILURES = 5
FIRST_LOCK = 30
MAX_LOCK = 3600


def is_loopback(host: str | None) -> bool:
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return host == "localhost"


def valid_pin(pin: str) -> bool:
    return pin.isdigit() and pin.isascii() and PIN_DIGITS[0] <= len(pin) <= PIN_DIGITS[1]


def hash_pin(pin: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def check_pin(pin: str, stored: str) -> bool:
    try:
        _, iterations, salt, expected = stored.split("$")
        digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), int(iterations))
    except (ValueError, AttributeError):
        return False
    return hmac.compare_digest(digest.hex(), expected)


def lan_addresses() -> list[str]:
    """This computer's private IPv4 addresses on the local network (what a
    phone on the same Wi-Fi can reach), most likely one first."""
    found: list[str] = []
    try:
        # Which local address would be used to reach the internet. A UDP
        # "connect" only picks a route: no packet is sent.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(info[4][0])
    except OSError:
        pass
    result = []
    for addr in found:
        ip = ipaddress.ip_address(addr)
        if ip.is_private and not ip.is_loopback and not ip.is_link_local and addr not in result:
            result.append(addr)
    return result


class Lockout:
    """Wrong-PIN tracking per device (IP address)."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._failures: dict[str, int] = {}
        self._until: dict[str, float] = {}

    def wait_seconds(self, ip: str) -> int:
        with self._lock:
            return max(0, int(self._until.get(ip, 0) - self._clock() + 0.999))

    def failed(self, ip: str) -> None:
        with self._lock:
            n = self._failures.get(ip, 0) + 1
            self._failures[ip] = n
            if n >= FREE_FAILURES:
                self._until[ip] = self._clock() + min(MAX_LOCK, FIRST_LOCK * 2 ** (n - FREE_FAILURES))

    def succeeded(self, ip: str) -> None:
        with self._lock:
            self._failures.pop(ip, None)
            self._until.pop(ip, None)


@dataclass
class PhoneAccess:
    """The current phone-access settings plus the running network listeners.
    Kept on app.state.phone; changed only through Settings."""
    enabled: bool = False
    pin_hash: str = ""
    secret: str = ""
    allowed_hosts: set | None = None        # security.HostAllowlist, shared with the guard
    lockout: Lockout = field(default_factory=Lockout)
    servers: list = field(default_factory=list)      # [(address, uvicorn.Server, thread)]
    error: str = ""

    @classmethod
    def from_settings(cls, settings: dict, allowed_hosts=None) -> PhoneAccess:
        return cls(enabled=bool(settings.get("phone_access")),
                   pin_hash=settings.get("phone_pin_hash") or "",
                   secret=settings.get("phone_secret") or "",
                   allowed_hosts=allowed_hosts)

    # -- signing in --------------------------------------------------------------
    def token(self) -> str:
        return hmac.new(self.secret.encode(), b"phone-session", hashlib.sha256).hexdigest()

    def signed_in(self, cookie_header: str) -> bool:
        if not self.secret:
            return False
        cookie = SimpleCookie()
        try:
            cookie.load(cookie_header or "")
        except Exception:
            return False
        morsel = cookie.get(COOKIE)
        return morsel is not None and hmac.compare_digest(morsel.value, self.token())

    # -- network listeners -------------------------------------------------------
    @property
    def addresses(self) -> list[str]:
        return [addr for addr, _, _ in self.servers]

    def start(self, app, port: int, addresses: list[str] | None = None) -> None:
        """Listen on each home-network address too (same port as the app).
        Failures (address in use, no network) are kept in self.error."""
        import uvicorn

        self.stop()
        self.error = ""
        addresses = lan_addresses() if addresses is None else addresses
        if not addresses:
            self.error = "This computer isn't connected to a network."
            return
        for addr in addresses:
            server = uvicorn.Server(uvicorn.Config(app, host=addr, port=port, lifespan="off",
                                                   log_level="warning",
                                                   timeout_graceful_shutdown=5))
            thread = threading.Thread(target=server.run, name=f"phone-{addr}", daemon=True)
            thread.start()
            deadline = time.monotonic() + 5
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(0.05)
            if server.started:
                self.servers.append((addr, server, thread))
                if self.allowed_hosts is not None:
                    self.allowed_hosts.add(addr)
            else:
                server.should_exit = True
                self.error = f"Couldn't listen on {addr}:{port}."

    def stop(self) -> None:
        for addr, server, thread in self.servers:
            server.should_exit = True
            thread.join(timeout=5)
            if self.allowed_hosts is not None:
                self.allowed_hosts.discard(addr)
        self.servers = []


def new_secret() -> str:
    return secrets.token_hex(32)


class PhoneGate:
    """ASGI middleware: requests from other devices need phone access on and
    the PIN entered, and can't reach the computer-only pages. Marks them
    (request.state.phone) so pages can leave out Settings and Stop."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        client = scope.get("client")
        # Real connections always carry an IP address; "testclient" is
        # Starlette's in-process test client, which is this computer too.
        if client is None or is_loopback(client[0]) or client[0] == "testclient":
            return await self.app(scope, receive, send)

        phone: PhoneAccess | None = getattr(scope["app"].state, "phone", None)
        if phone is None or not phone.enabled:
            return await _respond(send, 403, "Phone access is turned off. Turn it on in "
                                             "Settings, on the computer running the app.")
        scope.setdefault("state", {})["phone"] = True
        path = scope["path"]
        if path in OPEN_PATHS:
            return await self.app(scope, receive, send)

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        if not phone.signed_in(headers.get("cookie", "")):
            if scope["method"] in ("GET", "HEAD"):
                target = path + ("?" + scope["query_string"].decode("latin-1")
                                 if scope.get("query_string") else "")
                return await _respond(send, 303, "", location="/pin?next=" + quote(target, safe=""))
            return await _respond(send, 401, "Enter the PIN first.")

        if path.startswith(COMPUTER_ONLY):
            return await _respond(send, 403, "This is only available on the computer running "
                                             "Chess Mistake Coach.", html=True)
        return await self.app(scope, receive, send)


async def _respond(send, status: int, message: str, location: str | None = None,
                   html: bool = False) -> None:
    if html:
        body = (f'<!doctype html><meta name="viewport" content="width=device-width,'
                f'initial-scale=1"><title>Chess Mistake Coach</title>'
                f'<p style="font:16px system-ui;margin:2em">{message} '
                f'<a href="/">Back to Home</a></p>').encode()
        ctype = b"text/html; charset=utf-8"
    else:
        body, ctype = message.encode(), b"text/plain; charset=utf-8"
    headers = [(b"content-type", ctype), (b"content-length", str(len(body)).encode())]
    if location:
        headers.append((b"location", location.encode()))
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


def safe_next(target: str) -> str:
    """Only paths inside the app (never another site) after signing in."""
    if not target.startswith("/") or target.startswith("//") or "\\" in target:
        return "/"
    return target
