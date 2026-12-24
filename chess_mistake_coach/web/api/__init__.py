"""The app's JSON API, under /api. One module per feature; each has its own
router, and this one gathers them."""

from fastapi import APIRouter

from . import games, play, practice, puzzles, scout, system

router = APIRouter(prefix="/api")
for _module in (system, games, practice, play, puzzles, scout):
    router.include_router(_module.router)
