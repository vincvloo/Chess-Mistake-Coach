"""Colour themes (theme.py, templates/theme.css): every theme is complete,
readable, and used by every page, the exported dashboard included."""

import glob
import os
import re

import pytest
from fastapi.testclient import TestClient

from chess_mistake_coach import theme
from chess_mistake_coach.db import open_db, set_settings
from chess_mistake_coach.html_export import dashboard_sections
from chess_mistake_coach.web.app import create_app

PKG = os.path.dirname(os.path.abspath(theme.__file__))

# Every theme and mode must define all of these.
COLOURS = ["bg", "panel", "border", "text", "muted", "accent", "accent-soft", "on-accent", "danger",
           "danger-soft", "mistake", "good", "good-soft", "hint", "brand", "board-light", "board-dark",
           "piece-black", "max-cell", "track"]

# (foreground, background, minimum contrast): WCAG AA for text (4.5),
# 3 for marks and large or non-text elements.
CONTRAST = [("text", "bg", 4.5), ("text", "panel", 4.5), ("muted", "panel", 4.5), ("muted", "bg", 4.5),
            ("accent", "panel", 4.5), ("on-accent", "accent", 4.5), ("danger", "danger-soft", 4.5),
            ("danger", "panel", 4.5), ("good", "panel", 4.5), ("good", "good-soft", 4.5),
            ("text", "accent-soft", 4.5), ("text", "max-cell", 4.5), ("hint", "panel", 3.0),
            ("mistake", "panel", 3.0), ("piece-black", "board-dark", 3.0),
            ("piece-black", "board-light", 3.0), ("board-light", "board-dark", 1.6)]


def _blocks() -> dict[tuple[str, str], dict[str, str]]:
    """{(theme, mode): {colour: hex}} parsed from theme.css."""
    css = theme.theme_css()
    blocks = {}
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.S)):
        found = re.search(r'\[data-theme="(\w+)"\]', selector)
        mode = "dark" if 'data-mode="dark"' in selector else "light"
        blocks[(found.group(1), mode)] = dict(re.findall(r"--([\w-]+):\s*(#[0-9A-Fa-f]{6})", body))
    return blocks


def _luminance(colour: str) -> float:
    channels = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast(a: str, b: str) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_every_theme_on_the_menu_has_a_light_and_a_dark_table():
    blocks = _blocks()
    assert {key for key, _mode in blocks} == {t[0] for t in theme.THEMES}
    for name, _label, _swatch in theme.THEMES:
        for mode in ("light", "dark"):
            assert set(COLOURS) <= set(blocks[(name, mode)]), (name, mode)
    assert theme.DEFAULT_THEME == "redpen"


@pytest.mark.parametrize("key", sorted(_blocks()))
def test_every_theme_is_readable(key):
    colours = _blocks()[key]
    for fg, bg, minimum in CONTRAST:
        assert _contrast(colours[fg], colours[bg]) >= minimum, (key, fg, bg)


def test_every_colour_a_page_uses_is_defined():
    defined = set(COLOURS) | {"good", "mistake"}
    used = set()
    files = glob.glob(os.path.join(PKG, "web", "templates", "*.html")) + \
        [os.path.join(PKG, "templates", "dashboard_template.html")]
    for path in files:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        used |= set(re.findall(r"var\(--([\w-]+)\)", text))
        defined |= set(re.findall(r"--([\w-]+)\s*:", text))
    assert used <= defined, used - defined


def test_the_menu_offers_every_theme_and_the_page_applies_the_saved_one(tmp_path):
    db = str(tmp_path / "t.db")
    conn = open_db(db)
    set_settings(conn, primary_user="alice")
    conn.close()
    html = TestClient(create_app(db)).get("/").text
    head = html[:html.index("</head>")]
    assert "localStorage.getItem(key)" in head and 'saved("cmc-theme", "redpen")' in head
    assert ':root[data-theme="night"][data-mode="dark"]' in head
    for name, label, _swatch in theme.THEMES:
        assert f'data-pick-theme="{name}"' in html
        assert label.replace("'", "&#39;") in html
    for mode, _label in theme.MODES:
        assert f'data-pick-mode="{mode}"' in html


def test_the_exported_dashboard_carries_the_themes():
    from chess_mistake_coach import html_export
    with open(html_export.TEMPLATE_PATH, encoding="utf-8") as f:
        assert "/*@theme-css*/" in f.read()
    filled = html_export._filled_template({}, "now")
    assert "/*@theme-css*/" not in filled and "<!--@theme-script-->" not in filled
    assert theme.theme_css() in filled and theme.HEAD_SCRIPT in filled
    # Inside the app, the layout already has them: the dashboard's own part doesn't repeat them.
    assert "data-theme" not in dashboard_sections({}, "now")["css"]


def test_the_getting_ready_page_uses_the_saved_theme(tmp_path):
    app = create_app(str(tmp_path / "p.db"))
    app.state.preparing = "Sorting..."
    html = TestClient(app).get("/").text
    assert theme.HEAD_SCRIPT in html and "var(--bg)" in html
