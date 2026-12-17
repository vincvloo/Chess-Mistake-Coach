"""What every page shares: the templates, their filters and the theme globals."""

from __future__ import annotations

import os

from fastapi.templating import Jinja2Templates

from ... import theme as colour_theme
from ...coaching import pawns_text

WEB_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATES_DIR = os.path.join(WEB_DIR, "templates")
templates = Jinja2Templates(directory=TEMPLATES_DIR)
templates.env.filters["pawns"] = pawns_text
# Mistake kinds are stored in lower case ("hung a pawn"); as a title they read
# better with a capital, without lowering anything else (unlike |capitalize).
templates.env.filters["sentence"] = lambda s: s[:1].upper() + s[1:] if s else s
templates.env.globals.update(theme_css=colour_theme.theme_css(), theme_head_script=colour_theme.HEAD_SCRIPT,
                             colour_themes=colour_theme.THEMES, colour_modes=colour_theme.MODES,
                             default_colour_theme=colour_theme.DEFAULT_THEME)
