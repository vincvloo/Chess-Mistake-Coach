"""Files the pages use: the icon and the board's piece drawings."""

from __future__ import annotations

import os

from fastapi import APIRouter
from fastapi.responses import FileResponse, Response

from .common import WEB_DIR

router = APIRouter()


STATIC_DIR = os.path.join(WEB_DIR, "static")


@router.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(os.path.join(STATIC_DIR, "icon.ico"), media_type="image/x-icon")


# The board's piece drawings (static/pieces, see its LICENSE.md): "wK" is
# the white king, "bP" the black pawn. Only these twelve names are served.
PIECES = {colour + kind for colour in "wb" for kind in "KQRBNP"}


@router.get("/pieces/{name}.svg", include_in_schema=False)
def piece_image(name: str):
    if name not in PIECES:
        return Response(status_code=404)
    return FileResponse(os.path.join(STATIC_DIR, "pieces", name + ".svg"), media_type="image/svg+xml",
                        headers={"Cache-Control": "public, max-age=604800"})
