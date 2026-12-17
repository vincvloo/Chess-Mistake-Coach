"""The board draws its pieces from the Cburnett drawings (static/pieces)."""

import os

from fastapi.testclient import TestClient

from chess_mistake_coach.web.app import create_app
from chess_mistake_coach.web.pages.static import PIECES, STATIC_DIR


def test_all_twelve_pieces_are_served_as_svg(tmp_path):
    client = TestClient(create_app(str(tmp_path / "p.db")))
    assert len(PIECES) == 12
    for name in PIECES:
        r = client.get(f"/pieces/{name}.svg")
        assert r.status_code == 200, name
        assert r.headers["content-type"].startswith("image/svg+xml")
        assert "<svg" in r.text and "<script" not in r.text.lower()
        assert "max-age" in r.headers["cache-control"]


def test_only_the_twelve_pieces_are_served(tmp_path):
    client = TestClient(create_app(str(tmp_path / "p.db")))
    for name in ("xK", "wk", "LICENSE", "..%2Ficon"):
        assert client.get(f"/pieces/{name}.svg").status_code == 404


def test_the_pieces_ship_with_their_license():
    folder = os.path.join(STATIC_DIR, "pieces")
    with open(os.path.join(folder, "LICENSE.md"), encoding="utf-8") as f:
        notice = f.read()
    assert "Colin M.L. Burnett" in notice and "BSD" in notice
    assert {n[:-4] for n in os.listdir(folder) if n.endswith(".svg")} == PIECES


def test_the_board_names_each_piece_for_its_drawing():
    from chess_mistake_coach.web.pages.common import TEMPLATES_DIR
    with open(os.path.join(TEMPLATES_DIR, "_board.html"), encoding="utf-8") as f:
        board = f.read()
    assert 'div.dataset.piece = (piece === piece.toUpperCase() ? "w" : "b") + piece.toUpperCase()' in board
    for name in PIECES:
        assert f'.sq[data-piece="{name}"] {{ background-image: url(/pieces/{name}.svg); }}' in board
