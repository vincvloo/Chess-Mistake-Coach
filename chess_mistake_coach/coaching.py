"""Plain-language coaching: how to rate a move, and what a mistake means.

The ratings use the same centipawn thresholds as the rest of the app
(analysis.INACCURACY / MISTAKE / BLUNDER), so "mistake" means the same thing in
live play, practice and the dashboard.
"""

from __future__ import annotations

import math

from .analysis import BLUNDER, INACCURACY, MISTAKE

# One sentence per category analysis.classify() can return: what went wrong,
# and the habit that prevents it.
CATEGORY_EXPLANATIONS = {
    "allowed forced mate":
        "This let your opponent force checkmate. Before you move, check every check and "
        "capture they could reply with.",
    "missed forced mate":
        "There was a forced checkmate here. When the enemy king looks exposed, list every "
        "check first.",
    "moved a piece onto an attacked square":
        "The piece you moved could simply be captured. Before you move, ask what attacks "
        "the square you're moving to.",
    "left a piece undefended":
        "A piece was left with nothing protecting it, so it could be taken for free. After "
        "your move, check that each piece is defended.",
    "hung a pawn":
        "A pawn was left to be taken for nothing. Check what your opponent can capture "
        "after your move.",
    "underdefended piece, lost the exchange":
        "Your piece was defended, but the piece attacking it was worth less, so the trade "
        "lost material. Count attackers and defenders, and their values.",
    "allowed a strong check or fork":
        "This gave your opponent a strong check or a fork. Look at their forcing moves "
        "(checks, captures, threats) before you commit.",
    "missed a capture winning material":
        "A capture here would have won material. Scan the captures before anything else.",
    "missed a favourable capture":
        "A capture was available that came out ahead. Look at the captures first.",
    "missed a forcing check":
        "A check here was strong. Look at checks first: they limit your opponent's replies.",
    "missed a tactic setting up material gain":
        "A stronger move set up a material win a move later. Ask what your move threatens.",
    # Positional kinds (analysis.positional_kind): no tactic, but a recognisable habit.
    "delayed castling":
        "Castling was the best move here. Get your king to safety before starting action "
        "elsewhere.",
    "gave up the right to castle":
        "This move cost you the right to castle. Move your king or rooks early only when "
        "you must.",
    "weakened your king's pawn cover":
        "You pushed a pawn in front of your own king, opening lines towards it. Leave those "
        "pawns alone unless there's a clear reason.",
    "slow development in the opening":
        "A knight or bishop was still waiting at home. In the opening, bring a new piece "
        "out with each move before moving pieces twice.",
    "brought the queen out early":
        "Moving the queen early lets your opponent develop with tempo by attacking it. "
        "Develop knights and bishops first.",
    "didn't activate your king in the endgame":
        "In the endgame the king is a strong piece. Bring it towards the centre and the "
        "pawns.",
    "didn't push a passed pawn":
        "A passed pawn wanted to advance. Passed pawns must be pushed: every step makes "
        "them more dangerous.",
    "traded or captured when you shouldn't have":
        "This capture helped your opponent: it traded off a good piece, opened a line for "
        "them, or released the tension too early. Ask what each trade changes.",
    "missed a pawn break":
        "A pawn move was stronger here: it opened the position or won space. Look for "
        "pawn breaks that challenge your opponent's pawns.",
    "a pawn move that loosened your position":
        "Pawns can't move back, so each push leaves squares behind it undefended for good. "
        "Ask what a pawn move gives up before playing it.",
    "retreated a piece too passively":
        "Retreating handed the initiative back. Keep your pieces active unless they're in "
        "real danger.",
    "positional or planning error":
        "No single tactic decided this: the engine simply preferred a different plan or "
        "placement.",
}

# Lichess puzzle themes that train each mistake type ("any of"). A type with
# no entry has no fitting puzzles: planning isn't something tactics puzzles
# teach. Every theme here exists in the imported puzzle set.
CATEGORY_PUZZLE_THEMES = {
    "allowed forced mate": ["defensiveMove"],
    "missed forced mate": ["mate"],
    "moved a piece onto an attacked square": ["hangingPiece"],
    "left a piece undefended": ["hangingPiece"],
    "hung a pawn": ["hangingPiece"],
    "underdefended piece, lost the exchange": ["capturingDefender", "hangingPiece"],
    "allowed a strong check or fork": ["fork"],
    "missed a capture winning material": ["hangingPiece"],
    "missed a favourable capture": ["hangingPiece"],
    "missed a forcing check": ["exposedKing"],
    "missed a tactic setting up material gain": ["fork", "pin", "skewer", "discoveredAttack"],
    "delayed castling": ["exposedKing", "kingsideAttack"],
    "gave up the right to castle": ["exposedKing", "kingsideAttack"],
    "weakened your king's pawn cover": ["exposedKing", "kingsideAttack"],
    "slow development in the opening": ["opening"],
    "brought the queen out early": ["opening"],
    "didn't activate your king in the endgame": ["pawnEndgame", "zugzwang"],
    "didn't push a passed pawn": ["advancedPawn", "promotion"],
    "traded or captured when you shouldn't have": ["quietMove", "intermezzo"],
}

RATING_LABELS = {
    "best": "Best move",
    "good": "Good move",
    "inaccuracy": "Inaccuracy",
    "mistake": "Mistake",
    "blunder": "Blunder",
}


def explain(category: str | None) -> str:
    return CATEGORY_EXPLANATIONS.get(category or "", "")


def rate_move(cp_loss: int, played_best: bool) -> str:
    """best / good / inaccuracy / mistake / blunder from how many centipawns
    the move gave up compared with the engine's best."""
    if played_best:
        return "best"
    if cp_loss >= BLUNDER:
        return "blunder"
    if cp_loss >= MISTAKE:
        return "mistake"
    if cp_loss >= INACCURACY:
        return "inaccuracy"
    return "good"


# Losses in plain words instead of engine units (100 centipawns = one pawn).
# pawnsText() in web/templates/base.html is the same function for text drawn
# in the browser; test_plain_words.py keeps the two in step.
DECISIVE_CP = 1000


def pawns_text(cp: int) -> str:
    """'about 1.5 pawns', 'about half a pawn', 'almost nothing', or 'a
    winning advantage' for 1000+ (the engine scores those as decisive)."""
    if cp >= DECISIVE_CP:
        return "a winning advantage"
    if cp < 25:
        return "almost nothing"
    if cp < 75:
        return "about half a pawn"
    n = math.floor(cp / 50 + 0.5) / 2   # halves round up, as JavaScript's Math.round does
    amount = f"{n:g}"
    return f"about {amount} pawn" if n == 1 else f"about {amount} pawns"
