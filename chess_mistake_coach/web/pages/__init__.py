"""The HTML pages. One module per area; each has its own router, and this
one gathers them."""

from fastapi import APIRouter

from . import home, play, practice, progress, puzzles, scout, settings, static

router = APIRouter()
for _module in (static, home, settings, progress, practice, play, puzzles, scout):
    router.include_router(_module.router)
