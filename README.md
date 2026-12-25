# Second Look: a chess coach

[![CI](https://github.com/vincvloo/Chess-Mistake-Coach/actions/workflows/ci.yml/badge.svg)](https://github.com/vincvloo/Chess-Mistake-Coach/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)

**Find the mistakes you keep making, then train them away.**

*Formerly "Chess Mistake Coach". The command (`chess-mistake-coach`), the Python
package and the database file (`chess_tracker.db`) keep their names, so nothing
you already have changes.*

Reviewing one game tells you what went wrong in that game. Second Look
tells you what goes wrong in *your* chess, and then helps you fix it. It pulls
your Chess.com history, runs Stockfish over every position where it was your
move, sorts each significant error into a type ("left a piece undefended",
"missed a forcing check", ...) and shows which ones keep happening. Then it turns
your own mistakes into training: retry them, solve puzzles, and play a bot that
rates your moves as you go.

It runs entirely on your computer. Your games and progress are stored in a local
file and never leave it.

![The dashboard: whether you're improving, then your three most common mistakes, each on a position from your own games](docs/dashboard-preview.png)

*The dashboard, shown here with made-up players and games rather than a real account.*

---

## What you can do

| | |
|---|---|
| **Dashboard** | Starts with a one-sentence answer to "am I improving?", then your three most common kinds of mistake, each shown on a position from your own games with arrows for your move and the better one, and your practice progress on it. Then where your mistakes happen (game phase, time control, clock, colour) and every kind of mistake with whether it's rising or falling lately. Filter by phase, time control, severity and mistake type. |
| **Compare** | Put yourself side by side with other players you track: where you rank, where you differ most, and a scouting report for each of them, with the openings to expect against yours and tips drawn from their own weak spots. |
| **Practice** | Replay your own stored mistakes on a board. Pick a type to work on, try the move again, ask for a hint. After a miss the best move is drawn on the board (green, yours in red or amber) with a one-line reminder of what went wrong in your game. Spaced repetition: a position solved without a hint is mastered; a missed one comes back the next day, then after 3 and 7 days. Each type shows how many are due, new and mastered. **Today's practice**, on Home, is 5 positions a day (about 3 minutes): reviews that are due, then your focus and what you get wrong more often lately. Mistakes from your games against the bot come here too, but they never count in your statistics. |
| **Play** | A full game against Stockfish or Maia at the strength you choose, optionally steered toward the kind of position you struggle with. **Coach me as I play** (on by default) rates each of your moves as you make it, shows the engine's best move and what kind of mistake it was, and lets you take a move back and try again. A finished game is analysed like your real ones, and its serious mistakes go to Practice. |
| **Scout** | Before a game, type any Chess.com username to see how they play: the openings to expect against yours, how their games end, how often they get into time trouble, and up to three tips. One click starts a game against a bot that plays like them: their own moves from those games for as long as they would, then Stockfish at their rating. The people you played recently are listed for a quick look. It reads their last few months of games, without analysing them or adding them to your players. |
| **Puzzles** | Lichess puzzles from a local copy of their public database. Filter by rating and theme; a wrong answer shows the right move as an arrow. Includes a **daily puzzle** and a timed **puzzle rush**. |
| **Achievements** | Your streak, skill rating (overall and by theme) and badges at a glance, and which kinds of mistake you make more or less often lately, measured exactly as on the dashboard. |
| **Leaderboard** | Every player tracked on your computer, side by side. Purely local. |
| **Backup** | One-click backup and restore of everything you've built up. |

![Comparing three players: where you stand, and how to play against each of the others](docs/dashboard-compare.png)

*A comparison of three made-up players, with a scouting report for each of the others.*

---

## Install on Windows (no Python needed)

Download `ChessMistakeCoach-Setup-<version>.exe` from the
[latest release](https://github.com/vincvloo/Chess-Mistake-Coach/releases/latest) and run it.
It includes everything, Stockfish too, installs just for you (no administrator rights), and
adds **Second Look** to the Start menu (and the desktop if you tick the box).

- **Your data** (games, mistakes, practice history, settings) is kept in
  `%LOCALAPPDATA%\Second Look`, separately from the program, so updating or
  uninstalling never touches it.
- **To update:** run the newer installer. It replaces the program and keeps your data.
- **Coming from the script install below?** Your data is in that project folder. In the
  old app use **Settings → Download backup**, then **Settings → Restore** in the installed one.

Windows may warn that the installer is from an unknown publisher: it isn't code-signed.
Choose **More info → Run anyway**.

## Quick install from the code

One script does the whole setup (Python environment, the app, Stockfish), creates a
**Second Look** shortcut, and starts the app:

- **Windows:** double-click `install.cmd`, or run `powershell -ExecutionPolicy Bypass -File install.ps1`.
  The shortcut goes on your desktop and in the Start menu.
- **macOS / Linux:** `bash install.sh`. On macOS a Second Look app goes on your Desktop;
  on Linux it's in your applications menu and on your desktop.

It needs Python 3.10 or newer already installed. After that you never need the command line:

- **To start:** double-click the shortcut. The app opens in its own window. If it's already
  running, the shortcut just opens another window onto it.
- **To stop:** click **Stop** at the top right of any page. If an update is running, it asks
  first; everything analysed so far is kept and the next Update carries on.
- **To get a new version:** when there is one, a banner on the Home page offers it. Click its
  **Update** button: the app closes, installs the new version and opens again by itself, and
  the page reloads on its own.

Running the installer again is safe, and it refreshes the shortcut. Add `-NoLaunch` /
`--no-launch` to set things up without starting the app, or `-NoShortcut` / `--no-shortcut`
to skip the shortcut.

### Updating from a version before 17 December 2026

Versions from before then can't close and reopen themselves, so their **Update** button
needs a hand once. After that, updates are automatic. What to do depends on how you start
the app:

- **Windows, from the desktop shortcut:** the button may say *"There are local changes in
  the app folder"*. That's only the app's own log file. Delete `chess-mistake-coach.log`
  from the app folder, click **Update** again, then close the app with **Stop** and open it
  from the shortcut.
- **Windows, by typing `chess-mistake-coach serve`:** don't use the button this once. The
  old version can't reinstall itself while it's running, and the app might not start
  afterwards. Close the app, run `git pull` in the app folder, then double-click
  `install.cmd`. If you already clicked **Update** and the app won't start, double-clicking
  `install.cmd` repairs it.
- **macOS and Linux:** click **Update**, then close the app with **Stop** and open it again.

The app is now called Second Look. Running the installer again replaces the old
"Chess Mistake Coach" shortcut with a "Second Look" one. Your games and settings are
untouched either way.

The first time you open the app it asks for your Chess.com username (the last part
of your profile URL, `chess.com/member/YOUR_USERNAME`; not your Google email) and a
contact email. Chess.com requires a contact address on requests, and it's never used
to log in or sent anywhere else. The app then analyses your 100 most recent games so
you can start quickly; press **Update** any time to fetch and analyse more in the
background. Progress is saved game by game, so you can stop whenever you like.

<details>
<summary>Manual setup instead</summary>

```
python -m venv .venvs/chess
.venvs/chess/Scripts/activate          # macOS / Linux: source .venvs/chess/bin/activate
pip install -e ".[web]"
```

Install Stockfish (`winget install Stockfish` on Windows, `brew install stockfish`
on macOS, `sudo apt install stockfish` on Debian and Ubuntu), or download it from
stockfishchess.org. The app finds it automatically; see
[Where the engine is found](#where-the-engine-is-found). Then:

```
chess-mistake-coach serve
```

This opens a browser window pointed at the app (in "app mode", with no address bar, if
Chrome or Edge is found). It uses port 8000, or the next free one; if the app is already
running it just opens a window onto it. Add `--no-browser` to just start the server and
open the URL yourself, or `--port` to choose the port. `--db` and `--engine` work as they
do on the command line. When started from the shortcut there's no console, so messages
go to `chess-mistake-coach.log` next to the database.

The plain `pip install -e .` (without `[web]`) gives you only the command-line tool.
</details>

---

## Use it from your phone

On the computer running the app, open **Settings → Phone access**, choose a PIN (4 to 8 digits)
and click **Turn on phone access**. Settings then shows an address such as
`http://192.168.1.23:8000`: open it on your phone, connected to the same Wi-Fi, and enter the PIN
once. The phone stays signed in.

- The first time, Windows may ask whether to allow Second Look on private networks.
  Choose **Allow**, or phones can't connect.
- Phones can use everything except Settings, backups, updating the app and Stop, which stay on
  the computer.
- Wrong PINs lock that device out for longer each time (from 30 seconds up to an hour).
- **Change the PIN** signs every phone out; **Turn off** shuts them all out at once. The setting
  is remembered when the app restarts.
- Only turn it on at home. The connection on your network is plain HTTP, like most home devices'
  own pages: fine on a network you trust, not on public Wi-Fi.

## Skill rating, streaks and badges

Practising or solving a puzzle keeps a **daily streak** going. You get one automatic
**streak freeze** per week, which bridges a single missed day. Days are counted in your
computer's local time.

Your **skill rating** has an overall number and a number per theme (fork, pin, endgame, ...):

- **Puzzles** move it live, Elo-style: beating a harder puzzle moves it more. A puzzle
  tagged "fork pin" updates your overall, fork and pin ratings.
- **Your analysed games** move it based on how cleanly you played (average centipawn loss
  per move), not on whether you won. They feed the overall rating and the opening /
  middlegame / endgame ratings. Tactical themes stay puzzle-only.
- **Bot games** move it once, when you press "Analyze this game". A game where you took
  moves back doesn't count.

The game part is a heuristic estimate, not a true Elo. It is rebuilt from scratch in date
order after every analysis run, so fetching old games or re-analysing can't skew it. On the
Puzzles page the rating range is pre-filled from your skill rating; whatever you type in
still wins.

**Badges** (streak lengths, puzzles solved, hint-free practice, rating milestones) are
awarded when you earn them and kept permanently.

---

## Understanding your results

**Recurring error types.** The ranked list of what actually goes wrong. This is the part
that should change how you train. If "left a piece undefended" is 40% of your serious
errors, no amount of opening study will help you.

**When they happen.** Split by phase and by move number. Errors clustered in moves 1 to 10
point at opening preparation. Errors after move 30 usually point at fatigue or the clock,
not knowledge.

**Time pressure.** Errors bucketed by seconds remaining. If most of your damage lands under
30 seconds, the problem is time management, and tactics puzzles won't fix it.

**Trend.** Serious errors per 100 moves by month, plus a comparison of the first half of
the period against the second, by category. This shows which weakness is genuinely
shrinking and which one is stuck, which a single run cannot tell you.

**By colour and time control.** A gap between white and black is a repertoire problem. A
gap between blitz and rapid is a speed problem.

**Openings you play often** (three or more games, ranked by serious errors per game) and
the **top positions to review** (the biggest evaluation swings, with your move, the
engine's choice, your clock and a link to the game).

---

## Command line

Everything the app does with your games is also available without a browser:

```
chess-mistake-coach --user YOURNAME --email you@example.com          # fetch, analyse, report
chess-mistake-coach --user YOURNAME --report-only                    # report only, no network or engine
chess-mistake-coach --user YOURNAME --report-only --last-days 90
chess-mistake-coach --user YOURNAME --email you@example.com --since 2026-01 --time-class blitz --limit 50
```

Only games it hasn't seen get analysed; a routine re-run makes two HTTP requests plus
whatever new games you've played. You can interrupt with Ctrl+C and everything analysed
so far stays saved.

| Flag | Purpose |
|---|---|
| `--user` | Chess.com username. Comma-separate for several: `--user me,rival1`. Required. |
| `--email` | Contact address for the User-Agent. Required unless `--report-only`. |
| `--list-users` | Show every user in the database with sample size and error rate, then exit. |
| `--compare` | Side-by-side comparison instead of per-user reports. Needs two or more users. |
| `--db` | Database location. Defaults to `chess_tracker.db` next to the script. |
| `--engine` | Path to Stockfish. Auto-detected if omitted. |
| `--depth` | Search depth. Default 14. See below. |
| `--since` | Earliest month, format `YYYY-MM`. |
| `--time-class` | `bullet`, `blitz`, `rapid` or `daily`. |
| `--limit` | Cap on new games analysed this run. |
| `--min-loss` | Centipawn loss before a move counts as an error. Default 50. |
| `--threads` | Engine threads. Default 2. |
| `--pause` | Seconds between HTTP requests. Default 0.6. |
| `--report-only` | Report from the database. No network, no engine. |
| `--last-days` | Restrict the report to recent games. |
| `--export` | Write all stored mistakes to a CSV. |
| `--export-html` | Write the interactive dashboard to an HTML file. Report-only, no network. |
| `--config` | Path to a JSON file of defaults for the options above. |
| `--quiet` / `--verbose` | Less or more output. |

Other commands: `serve` (the web app), and `backup` / `restore` (see [Backing up](#backing-up)).

### Config file

If you always pass the same `--email`, `--depth`, `--threads` etc., put them in a JSON file
instead. By default the tool looks for `~/.chess-mistake-coach.json`; pass
`--config path/to/file.json` for a different one.

```json
{ "email": "you@example.com", "depth": 18, "threads": 4, "pause": 0.8 }
```

Any of `email`, `db`, `engine`, `depth`, `threads`, `pause`, `min_loss`, `time_class` can go
in the file. A flag on the command line wins over the file, which wins over the built-in
default. `--user` stays a required, per-run flag.

### Choosing a depth

Depth 12 is fast and fine for spotting hung pieces. Depth 14 is the default and the right
trade-off for most purposes. Depth 18 or 20 is several times slower and only worth it if
you're studying specific positions closely. You can deepen later without losing anything:
re-running with a higher `--depth` re-analyses the affected games and cleanly replaces the
old rows.

### Where the engine is found

In order: the `CHESS_ENGINE` environment variable, then `PATH`, then the standard install
locations for your platform. To pin it permanently on Windows:

```
setx CHESS_ENGINE "C:\Tools\stockfish\stockfish-windows-x86-64-avx2.exe"
```

---

## Your data

Everything lives in one SQLite file, `chess_tracker.db` next to the script by default
(the name is kept from earlier versions so existing data keeps working).

The app's web server only listens on this computer (`127.0.0.1`), answers only to this
computer's own names (`localhost`, `127.0.0.1`), and refuses any change sent from another
website. A page you visit in the same browser can't start an update, change settings,
stop the app or restore a backup over your data.

| Table | Contents |
|---|---|
| `games` | One row per analysed game **per tracked user**, keyed on (url, username). |
| `mistakes` | One row per error: move number, category, severity, centipawn loss, clock, FEN. |
| `archives` | Monthly Chess.com downloads as fetched, compressed (about a fifth of their raw size). |
| `runs` | Audit log of every run: timestamp, requests made, games added. |
| `settings` | Web app only: which player is "you", plus fetch settings. |
| `practice_attempts`, `puzzle_attempts` | One row per practice move / finished puzzle. |
| `puzzles`, `puzzle_source_stats` | The locally imported Lichess puzzles, and how many exist in the full database. |
| `user_streaks`, `user_puzzle_ratings`, `user_game_ratings`, `badges_earned`, `daily_puzzles`, `puzzle_rush_scores` | Streaks, skill ratings, badges, the daily puzzle and rush scores. |
| `position_evals` | The engine's verdict on opening positions, remembered so the same position isn't analysed again for every game that reaches it. Only a speed-up; safe to delete. |

Everything is scoped by username, so one database can hold any number of people without
their data mixing. The FEN column means every stored mistake can be pasted straight into a
board, and any SQL client will open the file:

```sql
-- your worst categories under time pressure
SELECT category, COUNT(*) FROM mistakes
WHERE username = 'yourname' AND clock_seconds < 30
GROUP BY category ORDER BY 2 DESC;
```

`--export mistakes.csv` dumps the same data for a spreadsheet.

### Backing up

```
chess-mistake-coach backup                 # saves to a backups/ folder next to the database
chess-mistake-coach backup --to mine.db    # or anywhere you like
chess-mistake-coach restore mine.db        # asks first, and keeps a safety copy of what it replaces
```

The same is on the app's Settings page (Download backup, Restore). A backup is an ordinary
SQLite file holding your analysed games, mistakes, practice and puzzle history, streaks,
ratings, badges and settings (so it includes your email). It leaves out the downloaded
Chess.com games and the Lichess puzzle library, which can be fetched again and make up most
of the database; add `--full` (or "Download everything") to include them. For reference, a
database of 42,000 games is about 380 MB and its data-only backup about 140 MB.

Backing up is safe while the app is running. Restoring while an update is running is
refused; from the command line, close the app first.

The app also backs up on its own: before an Update (at most once an hour) and before every
restore. These are compressed (a 216 MB backup becomes about 40 MB), the last 5 of each are
kept in the same `backups/` folder, and Settings lists them with a Restore button each, so
going back to how things were before an Update is one click. `restore` accepts them too.

On Windows, if your user folder is redirected to OneDrive, put the database somewhere local
with `--db`. SQLite and cloud sync don't mix.

---

## Chess.com and API safety

Your Chess.com account is never at risk, because the tool never authenticates. It uses the
public Published-Data API: read-only, no key, no login. Chess.com's stated policy is that
serial access is unlimited and parallel requests are what trigger a 429, so the tool is
built to stay far below any threshold:

- Strictly serial, one request at a time, with a pause between them
- Past monthly archives are stored permanently and never requested again
- The current month is revalidated with an ETag, so an unchanged month costs a 304 with no payload
- A 429 triggers exponential backoff and honours `Retry-After`

The first run makes one request per month of your history; every run after that makes two.
The contact email matters because with a recognisable User-Agent Chess.com will try to
reach you before blocking anything, and a block would apply to the client, not your account.

### Tracking several people

Add friends or rivals from the app's home page, or with `--user me,rival1,rival2`. Each
person is fetched and analysed in turn, and one person's history is never mixed into
another's. A game between two tracked people is stored once for each of them, scored from
each player's own side.

`--compare` puts them side by side. Rates are per 100 of that player's own moves, so
unequal sample sizes stay comparable, and categories are ordered by the size of the gap.
Read the gaps, not the totals: two players with the same overall error rate can have
completely different problems. The useful hypothesis to test against a stronger player is
that they make a similar number of errors but far fewer catastrophic ones, which turns
"make fewer mistakes" into "stop making the expensive ones". Compare like with like (for
example `--time-class blitz`).

Public and reasonable to use are not the same thing. Benchmarking against a few stronger
players is fine. Publishing a named person's weakness profile, sending it to them
unsolicited, or pointing this at hundreds of accounts is not.

---

## Troubleshooting

**403 from Chess.com.** The User-Agent was rejected. Give a real address as the contact email.

**404, no such user.** Wrong username. Check the end of your profile URL. A closed or
restricted profile can also produce this.

**Stockfish not found.** Pass `--engine` with the full path or set `CHESS_ENGINE`. The error
message lists install commands per platform.

**`pip install chess` grabbed the wrong package.** There is an abandoned package of a
similar name on PyPI. Inside the virtual environment, `pip uninstall chess` then
`pip install chess` again, and check with `python -c "import chess; print(chess.__version__)"`
(it should be 1.11 or later).

**Analysis is slow.** Lower `--depth` to 12, raise `--threads`, and use `--limit` to work
through your history in batches. Progress is saved per game.

**429 responses.** The tool backs off on its own. If it keeps happening, raise `--pause`.

---

## Limitations worth knowing

The classifier is a set of heuristics on top of engine output. "Positional or planning
error" is partly a catch-all for mistakes it couldn't name specifically. Treat the named
categories as reliable and that one as a residual.

Blame attribution is imperfect. When a bad plan takes three moves to go wrong, the engine
often flags the last move in the sequence rather than the first.

Sample size matters. Fifty games is enough to see your top two or three error types, but not
to trust the opening breakdown or small differences between categories. Those need a few
hundred games, which is what the persistent database is for.

The skill rating is an estimate, and the engine's judgement is not a training plan.
Stockfish will tell you a move loses 60 centipawns; it won't tell you that at your level
that mistake is irrelevant next to the piece you hung on move 12. Read the frequency
rankings, act on the top two, ignore the rest.

---

## For developers

The code is a small package, `chess_mistake_coach/`, split along its natural seams:

| Module | Responsibility |
|---|---|
| `engine.py` | Locates a Stockfish binary on the current platform. |
| `db.py` | The SQLite schema and saving/loading data. |
| `chesscom.py` | The Chess.com API client: serial, cached, conditional requests. |
| `analysis.py` | Stockfish analysis and mistake classification. |
| `analysis_runner.py` | Orchestrates a fetch-and-analyse run, shared by the CLI and the app's background jobs. |
| `position_cache.py` | Remembers the engine's verdict on opening positions between games and runs. |
| `reports.py`, `html_export.py` | Text reports and the interactive dashboard. |
| `coaching.py` | Move ratings and the plain-language explanation of each mistake type. |
| `bot.py` | Play mode's opponent: move choice at a target Elo. |
| `puzzles.py` | The Lichess puzzle database: import, random pick, answer checking. |
| `gamification.py` | Streaks, skill ratings, badges, daily puzzle, puzzle rush and the leaderboard. |
| `backup.py` | Backup and restore. |
| `cli.py` | Command-line entry point (dispatches to `web/` for `serve`). |
| `web/` | The local web app: pages, API, background jobs, and templates (one shared chessboard template for Practice, Play and Puzzles). |

To run the tests:

```
pip install -e ".[dev,web]"
pytest
```

The suite covers the pure logic (classification, ratings, streaks, backup, the position
cache), the Chess.com client's error handling with `requests` mocked, and the web app's
routes and job manager with FastAPI's `TestClient`. It needs neither Stockfish nor network
access. Install both extras together as shown: several test files import FastAPI at module
level and fail to collect without the `web` extra.

To check the code for likely bugs (unused or undefined names, swallowed errors and similar)
with [Ruff](https://docs.astral.sh/ruff/), and to see which lines the tests exercise:

```
ruff check .
pytest --cov=chess_mistake_coach --cov-report=term-missing:skip-covered
```

The browser tests (`tests/test_browser.py`) open the real pages in Chromium with
[Playwright](https://playwright.dev/python/) and click through them: the dashboard filters,
select-all on the home page, the Stop button, and every main page loading without script
errors. They are skipped unless Playwright and its browser are installed:

```
pip install -e ".[dev,web,browser]"
python -m playwright install chromium
pytest -m browser
```

CI runs on every push to `master` and every pull request: Ruff, the browser tests, then the
other tests on Linux (Python 3.10 and 3.12) and Windows (Python 3.12). The coverage table appears on each run's
Summary page; it is informational, with no minimum to pass.

### Building the Windows installer

`packaging/windows/build.ps1` packs Python, the app and its libraries with PyInstaller,
bundles the official Stockfish release (checked against its published SHA-256), and turns
it all into `dist/ChessMistakeCoach-Setup-<version>.exe` with
[Inno Setup 6](https://jrsoftware.org/isinfo.php):

```
powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
```

`-SkipInstaller` stops before Inno Setup (the program is then in `dist/Second Look/`)
and `-SkipStockfish` leaves Stockfish out. The **Windows installer** GitHub workflow builds it
on every pull request that touches the packaging, installs it on a clean machine, checks the
installed app starts and scores a move with its bundled Stockfish, and uninstalls it again.
Pushing a version tag (`git tag v0.2.0`, then `git push origin v0.2.0`) also publishes the
installer on a GitHub Release. Bump `version` in `pyproject.toml` first: the installer is named
after it.
