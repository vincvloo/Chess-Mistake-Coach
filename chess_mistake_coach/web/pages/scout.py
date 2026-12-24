"""Scout: a report on any Chess.com player before you play them."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from ...db import get_settings, open_db
from .common import templates

router = APIRouter()


@router.get("/scout", response_class=HTMLResponse)
def scout_page(request: Request, u: str = ""):
    conn = open_db(request.app.state.db_path)
    try:
        settings = get_settings(conn)
    finally:
        conn.close()
    return templates.TemplateResponse(request, "scout.html", {
        "settings": settings, "username": u.strip(), "has_email": bool(settings["email"]),
        "primary_user": settings["primary_user"]})
