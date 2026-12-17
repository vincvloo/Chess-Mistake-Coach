"""The app's name (Second Look) and its "?!" logo stay consistent."""

import os
import struct
import subprocess
import sys

from fastapi.testclient import TestClient

from chess_mistake_coach.web.app import create_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import make_icon  # noqa: E402


def test_pages_carry_the_new_name_logo_and_tagline(tmp_path):
    page = TestClient(create_app(str(tmp_path / "b.db"))).get("/").text
    assert "<title>Second Look</title>" in page
    assert 'class="logo"' in page and ">a chess coach</span>" in page
    assert "Chess Mistake Coach" not in page


def test_the_old_name_is_gone_from_what_people_see():
    """Only the README (as the former name) and the installers (to replace a
    shortcut with the old name) mention it."""
    found = subprocess.run(["git", "grep", "-l", "Chess Mistake Coach", "--", ":!tests/test_branding.py"], cwd=ROOT,
                           capture_output=True, text=True).stdout.split()
    assert sorted(found) == ["README.md", "install.ps1", "install.sh"]


def test_the_header_logo_draws_the_icons_shapes():
    with open(os.path.join(ROOT, "chess_mistake_coach", "web", "templates", "base.html"),
              encoding="utf-8") as f:
        base = f.read()
    cx, cy, r = make_icon.HOOK
    (bx, top), (_, bottom) = make_icon.BAR
    g = "{:g}".format
    assert f'd="M{g(cx - r)} {g(cy)}A{g(r)} {g(r)} 0 1 1 {g(cx)} {g(cy + r)}V{g(make_icon.STEM[1][1])}"' in base
    assert f'd="M{g(bx)} {g(top)}V{g(bottom)}"' in base
    for x, y in make_icon.DOTS:
        assert f'<circle cx="{g(x)}" cy="{g(y)}" r="{g(make_icon.DOT_R)}"' in base
    assert f'stroke-width="{g(make_icon.STROKE)}"' in base
    for colour in (make_icon.INK, make_icon.PAPER, make_icon.RED):
        assert "#%02X%02X%02X" % colour in base


def test_the_shipped_icon_is_what_the_script_draws():
    with open(os.path.join(ROOT, "chess_mistake_coach", "web", "static", "icon.ico"), "rb") as f:
        ico = f.read()
    count = struct.unpack("<HHH", ico[:6])[2]
    entries = {}
    for i in range(count):
        dim, _, _, _, _, _, size, offset = struct.unpack("<BBBBHHII", ico[6 + 16 * i:22 + 16 * i])
        entries[dim or 256] = ico[offset:offset + size]
    assert sorted(entries) == [16, 32, 48, 256]
    assert entries[16] == make_icon.render(16)
    assert entries[32] == make_icon.render(32)
