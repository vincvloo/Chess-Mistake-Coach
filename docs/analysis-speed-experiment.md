# Could analysis be faster without missing mistakes?

**Answer: not by screening moves at a lower depth. Keep depth 14 on every move.**

Measured on 2026-12-16 with `scripts/benchmark_analysis_speed.py`, on the 30 most
recent games of one tracked player (1,080 of their moves), Stockfish 1 thread per
engine. Re-run it any time:

```
python scripts/benchmark_analysis_speed.py --db chess_tracker.db --user NAME
```

## The idea that was tested

Today every one of your moves is scored at depth 14, before and after the move.
Most moves are fine, so the idea was a two-step pipeline:

1. a quick, shallower screen of every move (depth 8 or 10);
2. the full depth-14 scoring only for moves the screen finds suspicious (losing at
   least 10, 25 or 40 centipawns).

The question is how many of today's mistakes the screen would let through.

## Results

Today's depth-14 pass found 326 inaccuracies or worse, 168 mistakes or worse and
76 blunders in those games, at 87 ms per move on average.

| Screen | Flag if it loses | Moves re-scored | Time vs today | Inaccuracies found | Mistakes found | Blunders found |
|---|---|---|---|---|---|---|
| depth 8 | 10 cp | 56% | 69% | 90.8% | 92.9% | 94.7% |
| depth 8 | 25 cp | 47% | 55% | 85.9% | 91.7% | 94.7% |
| depth 8 | 40 cp | 38% | 44% | 79.4% | 88.1% | 94.7% |
| depth 10 | 10 cp | 54% | 74% | 92.9% | 97.0% | 98.7% |
| depth 10 | 25 cp | 45% | 62% | 90.5% | 96.4% | 97.4% |
| depth 10 | 40 cp | 37% | 53% | 83.7% | 93.5% | 96.1% |

"Found" is the share of today's depth-14 findings the pipeline would still report.

Also tested: a bigger hash table (the engine's memory of positions it has already
seen), 256 MB instead of the default 16 MB, on today's depth-14 pass. 10 games
took 22.7 s instead of 21.1 s: no gain (within noise).

## Why the answer is no

- The safest screen (depth 10, flag at 10 cp) saves only a quarter of the time and
  still loses 3% of mistakes and 1.3% of blunders.
- Saving about half the time loses 1 mistake in 12 and 1 blunder in 20.
- Analysis runs once per game, in the background, and only for new games. Missing
  a blunder costs more than waiting longer for an update that runs on its own.
- Shallow searches miss mistakes for a structural reason, not a tunable one: the
  refutation of a bad move is often deeper than 8-10 moves, so the screen sees the
  move as fine.

## What already makes it faster

Large backlogs (100 games or more, e.g. a newly tracked player) are already analysed by
several Stockfish worker processes in parallel (`analysis_runner`, up to 8), which uses
more of the computer's cores without changing a single result. A routine update of a few
new games runs on one engine and is already quick. So there's nothing to change here.
