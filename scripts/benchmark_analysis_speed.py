"""
Could analysis be faster without missing mistakes? A measurement, not a change.

For a sample of one player's stored games, every one of their moves is scored
three ways, each by its own Stockfish process (so no engine warms another's
memory):

- the way the app does it today: depth 14 before and after the move;
- a quick screen at a shallower depth (8 and 10).

From those it works out, for a "screen first, then depth 14 only on moves the
screen finds suspicious" pipeline at several thresholds: how much engine time
it would take compared with today, and how many of today's mistakes it would
still find (recall), per severity.

It also times today's depth-14 pass with a bigger hash table (Hash, the
engine's memory for positions it has seen), which needs no other change.

Usage (takes ~10-20 minutes for 30 games):
    python scripts/benchmark_analysis_speed.py --db chess_tracker.db --user NAME
"""

from __future__ import annotations

import argparse
import io
import json
import sqlite3
import statistics
import sys
import time
from pathlib import Path

import chess
import chess.engine
import chess.pgn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from chess_mistake_coach.analysis import (BLUNDER, INACCURACY, MISTAKE,  # noqa: E402
                                          _iter_own_moves, resolve_colour, score_cp)
from chess_mistake_coach.engine import find_engine  # noqa: E402

DEEP = 14


def stored_games(db: str, user: str, n: int) -> list[dict]:
    """The player's n most recent standard games from the stored downloads."""
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    games = []
    for (body,) in conn.execute("SELECT body FROM archives WHERE username = ? ORDER BY month DESC",
                                (user.lower(),)):
        if isinstance(body, bytes):
            import zstandard
            body = zstandard.ZstdDecompressor().decompress(body)
        month = [g for g in json.loads(body) if g.get("rules") == "chess" and g.get("pgn")]
        games += sorted(month, key=lambda g: g.get("end_time", 0), reverse=True)
        if len(games) >= n:
            break
    return games[:n]


def timed_loss(engine, board: chess.Board, played: chess.Move, me: chess.Color,
               depth: int) -> tuple[int, float]:
    """cp lost by `played`, as the app scores it, and the engine seconds it took."""
    limit = chess.engine.Limit(depth=depth)
    t = time.perf_counter()
    info = engine.analyse(board, limit)
    best = info.get("pv", [None])[0]
    if best is None or best == played:
        return 0, time.perf_counter() - t
    after = board.copy()
    after.push(played)
    loss = score_cp(info, me) - score_cp(engine.analyse(after, limit), me)
    return loss, time.perf_counter() - t


def open_engine(path: str, hash_mb: int | None = None):
    engine = chess.engine.SimpleEngine.popen_uci(path)
    engine.configure({"Threads": 1, **({"Hash": hash_mb} if hash_mb else {})})
    return engine


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--db", default="chess_tracker.db")
    p.add_argument("--user", required=True)
    p.add_argument("--games", type=int, default=30)
    p.add_argument("--screens", default="8,10")
    p.add_argument("--hash-games", type=int, default=10)
    p.add_argument("--out", default=None, help="Also write the raw results here (JSON).")
    args = p.parse_args()

    path = find_engine()
    if not path:
        sys.exit("No Stockfish found.")
    screens = [int(d) for d in args.screens.split(",")]
    games = stored_games(args.db, args.user, args.games)
    print(f"{len(games)} games of {args.user}, Stockfish {path}, 1 thread per engine")

    deep = open_engine(path)
    shallow = {d: open_engine(path) for d in screens}
    moves = []
    started = time.perf_counter()
    for gi, g in enumerate(games, 1):
        game = chess.pgn.read_game(io.StringIO(g["pgn"]))
        resolved = resolve_colour(g, args.user)
        if game is None or resolved is None:
            continue
        me = resolved[0]
        for board, played, _ in _iter_own_moves(game, me):
            row = {"game": gi}
            row["deep_loss"], row["deep_s"] = timed_loss(deep, board, played, me, DEEP)
            for d, eng in shallow.items():
                row[f"d{d}_loss"], row[f"d{d}_s"] = timed_loss(eng, board, played, me, d)
            moves.append(row)
        print(f"  game {gi}/{len(games)}: {len(moves)} moves so far, "
              f"{time.perf_counter() - started:.0f}s", flush=True)
    deep.quit()
    for eng in shallow.values():
        eng.quit()

    # Bigger hash table, today's depth-14 pass, on the first few games.
    hash_results = {}
    for hash_mb in (16, 256):
        eng = open_engine(path, hash_mb)
        total = 0.0
        for g in games[:args.hash_games]:
            game = chess.pgn.read_game(io.StringIO(g["pgn"]))
            resolved = resolve_colour(g, args.user)
            if game is None or resolved is None:
                continue
            for board, played, _ in _iter_own_moves(game, resolved[0]):
                total += timed_loss(eng, board, played, resolved[0], DEEP)[1]
        eng.quit()
        hash_results[hash_mb] = total

    report(moves, screens, hash_results, args.hash_games)
    if args.out:
        Path(args.out).write_text(json.dumps({"moves": moves, "hash": hash_results}))


def report(moves: list[dict], screens: list[int], hash_results: dict, hash_games: int) -> None:
    deep_total = sum(m["deep_s"] for m in moves)
    classes = {"inaccuracy+": INACCURACY, "mistake+": MISTAKE, "blunder": BLUNDER}
    truth = {name: [m for m in moves if m["deep_loss"] >= cp] for name, cp in classes.items()}
    print(f"\n{len(moves)} moves. Today (depth {DEEP}): {deep_total:.1f} engine-seconds, "
          f"{deep_total / len(moves) * 1000:.0f} ms per move")
    print("Found today: " + ", ".join(f"{len(v)} {k}" for k, v in truth.items()))
    print(f"\n{'screen':>7} {'flag at':>8} {'flagged':>8} {'time vs today':>14}  "
          + "  ".join(f"{k:>12}" for k in classes) + "   (recall: share of today's still found)")
    for d in screens:
        screen_total = sum(m[f"d{d}_s"] for m in moves)
        for threshold in (10, 25, 40):
            flagged = [m for m in moves if m[f"d{d}_loss"] >= threshold]
            pipeline = screen_total + sum(m["deep_s"] for m in flagged)
            recalls = []
            for name in classes:
                found = [m for m in truth[name] if m[f"d{d}_loss"] >= threshold]
                recalls.append(f"{len(found) / len(truth[name]):12.1%}" if truth[name] else
                               f"{'n/a':>12}")
            print(f"{'d' + str(d):>7} {threshold:>6}cp {len(flagged) / len(moves):8.1%} "
                  f"{pipeline / deep_total:14.0%}  " + "  ".join(recalls))
    if hash_results:
        base, big = hash_results[16], hash_results[256]
        print(f"\nHash, depth {DEEP} on {hash_games} games: 16 MB {base:.1f}s, 256 MB {big:.1f}s "
              f"({(big - base) / base:+.0%})")
    per_move = [m["deep_s"] for m in moves]
    print(f"Depth-{DEEP} time per move: median {statistics.median(per_move) * 1000:.0f} ms, "
          f"max {max(per_move) * 1000:.0f} ms")


if __name__ == "__main__":
    main()
