"""Colour themes: the shared stylesheet, the themes the menu offers, and the
small script that applies the saved choice before a page draws.

Used by the web app's layout (base.html) and by the exported dashboard
(html_export.py), so both look the same. The colours themselves live in
templates/theme.css.
"""

from __future__ import annotations

import os
from functools import lru_cache

DEFAULT_THEME = "redpen"

# (id, name, three colours for the menu's little preview: page, accent, mistake)
THEMES = [
    ("redpen", "Coach's red pen", ("#FBFAF7", "#1A1A1A", "#C23A2F")),
    ("green", "Club green", ("#F6F4EE", "#1F6B4F", "#C08A2B")),
    ("walnut", "Walnut and ivory", ("#FAF6EF", "#7A4A2A", "#B8892E")),
    ("night", "Night study", ("#141B2B", "#3CC9B5", "#F2A541")),
    ("classic", "Classic blue", ("#F7F7F8", "#3F6FD6", "#D6455D")),
]
MODES = [("auto", "Auto"), ("light", "Light"), ("dark", "Dark")]

_CSS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates", "theme.css")

# Runs in <head>, before the page draws, so it never flashes the wrong
# colours. Saved per device (localStorage): a phone can use another theme.
# "auto" follows the device's light/dark setting, live.
HEAD_SCRIPT = """<script>
(function () {
  var root = document.documentElement, dark = window.matchMedia("(prefers-color-scheme: dark)");
  function saved(key, fallback) {
    try { return localStorage.getItem(key) || fallback; } catch (e) { return fallback; }
  }
  function apply() {
    var mode = saved("cmc-mode", "auto");
    root.dataset.theme = saved("cmc-theme", "%s");
    root.dataset.mode = mode === "auto" ? (dark.matches ? "dark" : "light") : mode;
  }
  window.getAppTheme = saved;
  window.setAppTheme = function (key, value) {
    try { localStorage.setItem(key, value); } catch (e) {}
    apply();
  };
  apply();
  if (dark.addEventListener) dark.addEventListener("change", apply);
})();
</script>""" % DEFAULT_THEME


@lru_cache(maxsize=1)
def theme_css() -> str:
    with open(_CSS_PATH, encoding="utf-8") as f:
        return f.read()
