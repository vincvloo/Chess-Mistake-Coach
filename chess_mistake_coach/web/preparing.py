"""
"Getting things ready" while one-time upgrade work runs at start-up.

After an upgrade, the first start may compress stored downloads and sort
mistakes into new kinds: up to a minute on a big history. The app's window
opens straight away and shows this page (it refreshes itself) until that's
done, instead of nothing appearing for a minute. Nothing else touches the
database meanwhile, so no page can show half-converted data.

/api/health keeps answering, so a second double-click on the shortcut opens
another window onto this copy instead of starting a second one.
"""

from __future__ import annotations

import json

from .. import theme as colour_theme

PASS_THROUGH = {"/api/health", "/favicon.ico"}

_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="3">
<title>Getting ready - Chess Mistake Coach</title>
<!--@theme-->
<style>
body {{ margin: 0; background: var(--bg); color: var(--text);
       font: 15px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif; }}
div {{ max-width: 460px; margin: 14vh auto; padding: 0 20px; text-align: center; }}
h1 {{ font-size: 20px; margin: 0 0 8px; }}
p {{ margin: 6px 0; opacity: .75; }}
</style></head>
<body><div role="status">
<h1>Getting things ready</h1>
<p>{message}</p>
<p>This happens once after an update and can take up to a minute. This page continues by itself.</p>
</div></body></html>"""


# The saved theme, like every other page (theme.py).
_THEME = f"{colour_theme.HEAD_SCRIPT}\n<style>\n{colour_theme.theme_css()}</style>"


class PreparingGate:
    """ASGI middleware: while app.state.preparing holds a message, answer
    every request (except PASS_THROUGH) with the "getting ready" page."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        message = getattr(scope["app"].state, "preparing", None)
        if not message or scope["path"] in PASS_THROUGH:
            return await self.app(scope, receive, send)
        if scope["method"] in ("GET", "HEAD") and not scope["path"].startswith("/api/"):
            body = _PAGE.format(message=message).replace("<!--@theme-->", _THEME).encode()
            ctype = b"text/html; charset=utf-8"
        else:
            body = json.dumps({"error": "getting ready", "preparing": message}).encode()
            ctype = b"application/json"
        await send({"type": "http.response.start", "status": 503,
                    "headers": [(b"content-type", ctype),
                                (b"content-length", str(len(body)).encode()),
                                (b"retry-after", b"3"), (b"cache-control", b"no-store")]})
        await send({"type": "http.response.body", "body": body})
