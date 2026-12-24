"""
Browser tests: the real pages, driven in Chromium with Playwright, against a
real server on this computer. They cover what the other tests can't: the
JavaScript in the templates (dashboard filters, select-all, the Stop button)
and pages that load without script errors.

Skipped unless Playwright and its Chromium are installed:

    pip install -e ".[dev,web,browser]"
    python -m playwright install chromium

Run only these with `pytest -m browser`.
"""

from __future__ import annotations

import socket
import threading
import time
import urllib.request

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
uvicorn = pytest.importorskip("uvicorn")

from chess_mistake_coach.coaching import CATEGORY_PUZZLE_THEMES  # noqa: E402
from chess_mistake_coach.db import open_db, save_game, set_settings  # noqa: E402
from chess_mistake_coach.html_export import export_html  # noqa: E402
from chess_mistake_coach.web.app import create_app  # noqa: E402

pytestmark = pytest.mark.browser

PRIMARY = "alice"
OTHERS = ["bob", "carol", "dave"]
CATEGORIES = list(CATEGORY_PUZZLE_THEMES)[:5]

# After 1.e4 e5 2.Nf3 Nc6: a real position, so pages that draw it can.
FEN = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"


# ---- a seeded database and a real server ----------------------------------------

def _seed(db_path: str) -> None:
    """Four players, a few months of games each, with mistakes spread over
    phases, severities, categories and clock times."""
    conn = open_db(db_path)
    set_settings(conn, primary_user=PRIMARY)
    severities = [("blunder", 900), ("mistake", 150), ("inaccuracy", 60)]
    phases = [("opening", 8), ("middlegame", 22), ("endgame", 35)]
    clocks = [12.0, 45.0, 140.0, None]
    for u_i, user in enumerate([PRIMARY] + OTHERS):
        for g_i in range(12):
            month = 1 + g_i // 2
            end_time = 1704067200 + g_i * 15 * 86400 + u_i * 3600
            url = f"https://example.test/{user}/{g_i}"
            save_game(conn, {
                "url": url, "username": user, "end_time": end_time,
                "date": f"2024-{month:02d}-{1 + (g_i % 2) * 14:02d}",
                "time_class": "blitz" if g_i % 3 else "rapid",
                "my_colour": "white" if g_i % 2 else "black",
                "my_rating": 1200 + u_i * 100 + g_i * 5, "opp_rating": 1300,
                "result": "win" if g_i % 2 else "loss", "eco": ["C50", "B01", "D00"][g_i % 3],
                "moves_played": 40, "opening_moves": 12, "middlegame_moves": 18,
                "endgame_moves": 10,
                "clock_moves": {"opening": [1, 3, 8], "middlegame": [4, 6, 8], "endgame": [5, 3, 2]},
            }, [
                {
                    "game_url": url, "username": user,
                    "date": f"2024-{month:02d}-{1 + (g_i % 2) * 14:02d}", "end_time": end_time,
                    "time_class": "blitz" if g_i % 3 else "rapid", "my_rating": 1200,
                    "my_colour": "white" if g_i % 2 else "black",
                    "move_number": phases[(g_i + m) % 3][1], "phase": phases[(g_i + m) % 3][0],
                    "severity": severities[(g_i + m + u_i) % 3][0],
                    "cp_loss": severities[(g_i + m + u_i) % 3][1],
                    "category": CATEGORIES[(g_i * 2 + m + u_i) % len(CATEGORIES)],
                    "played": "Ba6", "best": "Bb5", "clock_seconds": clocks[(g_i + m) % 4],
                    "fen": FEN,
                }
                for m in range(3 + (g_i + u_i) % 3)
            ], depth=14)
    conn.close()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class LiveServer:
    """The app served by uvicorn in a background thread, as `serve` runs it."""

    def __init__(self, db_path: str):
        self.app = create_app(db_path)
        self.port = _free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.server = uvicorn.Server(uvicorn.Config(
            self.app, host="127.0.0.1", port=self.port, log_level="warning"))
        self.app.state.server = self.server
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def start(self) -> LiveServer:
        self.thread.start()
        deadline = time.time() + 15
        while not self.server.started:
            if time.time() > deadline or not self.thread.is_alive():
                raise RuntimeError("the test server didn't start")
            time.sleep(0.05)
        return self

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=10)

    def is_up(self) -> bool:
        try:
            with urllib.request.urlopen(self.url + "/api/health", timeout=2) as r:
                return r.status == 200
        except OSError:
            return False


@pytest.fixture(scope="session")
def db_path(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("browser") / "browser.db")
    _seed(path)
    return path


@pytest.fixture(scope="session")
def live(db_path):
    server = LiveServer(db_path).start()
    yield server
    server.stop()


@pytest.fixture(scope="session")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:  # the Python package is there, its Chromium isn't
            pytest.skip("Playwright's Chromium isn't installed (python -m playwright install chromium): "
                        + str(exc).splitlines()[0])
        yield b
        b.close()


@pytest.fixture
def page(browser):
    """A fresh tab that fails the test on any JavaScript error or console error."""
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    pg = context.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda exc: errors.append(f"page error: {exc}"))
    pg.on("console", lambda msg: errors.append(f"console: {msg.text}") if msg.type == "error" else None)
    # The home page asks whether a newer version exists, which runs a real
    # `git fetch`; answer it here instead.
    pg.route("**/api/update/check", lambda route: route.fulfill(json={"available": False}))
    yield pg
    context.close()
    assert not errors, "\n".join(errors)


# ---- every page loads cleanly -------------------------------------------------------

@pytest.mark.parametrize("path", [
    "/", f"/dashboard?users={PRIMARY}", f"/practice?users={PRIMARY}", f"/puzzles?users={PRIMARY}",
    f"/play?users={PRIMARY}", f"/achievements?users={PRIMARY}", "/leaderboard", "/settings",
    "/demo-dashboard", "/scout",
])
def test_page_loads_without_script_errors(live, page, path):
    response = page.goto(live.url + path)
    assert response.status == 200
    page.wait_for_load_state("networkidle")
    assert page.locator("h1, h2").first.is_visible()


# ---- home: other tracked players -------------------------------------------------------

def _compare_state(page):
    return page.evaluate("""() => {
        const all = document.getElementById("compareAll");
        const boxes = [...document.querySelectorAll(".compare-check")];
        return {all: all.checked, partial: all.indeterminate,
                ticked: boxes.filter(b => b.checked).map(b => b.value),
                compareOn: !document.getElementById("compareBtn").disabled};
    }""")


def test_select_all_ticks_everyone_and_unticking_one_keeps_the_rest(live, page):
    page.goto(live.url + "/")
    select_all = page.get_by_label("Select all players")
    assert _compare_state(page) == {"all": False, "partial": False, "ticked": [], "compareOn": False}

    select_all.check()
    assert _compare_state(page) == {"all": True, "partial": False, "ticked": OTHERS, "compareOn": True}

    page.locator(".compare-check[value=carol]").uncheck()
    assert _compare_state(page) == {"all": False, "partial": True, "ticked": ["bob", "dave"],
                                    "compareOn": True}

    select_all.click()  # from partly ticked: ticks everyone again
    assert _compare_state(page)["ticked"] == OTHERS

    select_all.click()
    assert _compare_state(page) == {"all": False, "partial": False, "ticked": [], "compareOn": False}


def test_compare_opens_the_dashboard_with_the_ticked_players(live, page):
    page.goto(live.url + "/")
    page.locator(".compare-check[value=bob]").check()
    page.locator(".compare-check[value=dave]").check()
    page.get_by_role("button", name=f"Compare selected with {PRIMARY}").click()
    page.wait_for_url("**/dashboard?users=*")
    assert "users=alice%2Cbob%2Cdave" in page.url
    glance = page.locator("#glance")
    for user in ("alice", "bob", "dave"):
        assert glance.get_by_text(user, exact=True).count() == 1
    assert glance.get_by_text("carol", exact=True).count() == 0
    # The first player is "you": the verdict and the scouting are about the others.
    assert glance.locator(".verdict").inner_text().startswith("You make")
    assert page.locator("#scouting article").count() == 2
    assert page.locator("#scouting a.scoutlink").first.get_attribute("href") == "/scout?u=bob"
    assert page.locator("#gaps .dotrow").count() > 0
    assert not page.locator("#focusPanel").is_visible()


# ---- dashboard -------------------------------------------------------------------------

def _headline(page) -> str:
    return page.locator("#glance .bignum").first.inner_text()


def test_dashboard_leads_with_the_answer_and_training_links(live, page):
    page.goto(f"{live.url}/dashboard?users={PRIMARY}")
    assert float(_headline(page)) > 0
    assert page.locator("#glance .verdict").inner_text().strip()
    cards = page.locator("#focus article")
    assert cards.count() == 3
    practise = cards.first.get_by_role("link", name="Practise these")
    assert practise.is_visible()
    assert practise.get_attribute("href").startswith(f"/practice?users={PRIMARY}&category=")
    # Every panel drew something; the comparison's panels stay hidden.
    for panel in ("#phaseBars", "#clockBars"):
        assert page.locator(panel + " .barrow").count() > 0, panel
    assert page.locator("#typeList tbody tr").count() > 0
    assert not page.locator("#scoutPanel").is_visible()


def test_a_filter_changes_the_numbers_and_reset_brings_them_back(live, page):
    page.goto(f"{live.url}/dashboard?users={PRIMARY}")
    before = _headline(page)
    endgame_bar = page.locator("#phaseBars .barrow", has_text="endgame")
    assert endgame_bar.count() == 1
    reset = page.get_by_role("button", name="Reset filters")
    assert not reset.is_visible()

    page.locator("#grp-phases summary").click()
    page.locator("#chk-phases label", has_text="endgame").locator("input").uncheck()
    assert _headline(page) != before
    assert "endgame" not in page.locator("#val-phases").inner_text()
    assert endgame_bar.count() == 0  # an unticked phase drops out of the phase chart

    assert reset.is_visible()
    reset.click()
    assert _headline(page) == before
    assert endgame_bar.count() == 1
    assert page.locator("#chk-phases label", has_text="endgame").locator("input").is_checked()


def _wait_until_open(page, ids):
    """Wait (up to 5 s) until exactly these filter dropdowns are open. The
    browser reports a dropdown opening a moment after the click, and the
    dashboard closes the others in response, so checking at once would race."""
    page.wait_for_function(
        "ids => JSON.stringify([...document.querySelectorAll('details.fchip[open]')].map(d => d.id))"
        " === JSON.stringify(ids)", arg=ids, timeout=5000)


def _open_dropdown(page, group):
    """Click a filter dropdown open and wait until the dashboard has reacted.
    The browser reports the opening (its `toggle` event) a moment after the
    click; the dashboard then closes the others and moves the panel back onto
    the screen. A listener added now runs after the dashboard's own, so once
    it fires the panel is in its final place."""
    page.evaluate("""g => {
        window.__toggled = null;
        document.getElementById(g).addEventListener(
            "toggle", () => { window.__toggled = g; }, {once: true});
    }""", group)
    page.locator(f"#{group} summary").click()
    page.wait_for_function("g => window.__toggled === g", arg=group, timeout=5000)


def test_only_one_filter_dropdown_is_open_and_escape_or_a_click_outside_closes_it(live, page):
    page.goto(f"{live.url}/dashboard?users={PRIMARY}")

    page.locator("#grp-phases summary").click()
    _wait_until_open(page, ["grp-phases"])
    page.locator("#grp-tc summary").click()
    _wait_until_open(page, ["grp-tc"])

    page.keyboard.press("Escape")
    _wait_until_open(page, [])

    page.locator("#grp-severities summary").click()
    _wait_until_open(page, ["grp-severities"])
    page.locator("h1").click()
    _wait_until_open(page, [])


def test_filter_dropdowns_stay_on_screen_on_a_phone(browser, live):
    context = browser.new_context(viewport={"width": 375, "height": 812}, is_mobile=True)
    try:
        page = context.new_page()
        page.goto(f"{live.url}/dashboard?users={PRIMARY}")
        shown = [g for g in ("grp-users", "grp-phases", "grp-tc", "grp-severities", "grp-cats")
                 if page.locator(f"#{g} summary").is_visible()]
        assert len(shown) >= 4  # the Players filter only appears with several players
        # The page itself never scrolls sideways.
        assert page.evaluate("document.documentElement.scrollWidth") <= 375
        for group in shown:
            _open_dropdown(page, group)
            box = page.locator(f"#{group} .fpanel").bounding_box()
            assert box["x"] >= 0 and box["x"] + box["width"] <= 375, (group, box)
            page.keyboard.press("Escape")
    finally:
        context.close()


def test_the_exported_dashboard_file_hides_the_app_only_parts(db_path, page, tmp_path):
    out = tmp_path / "dashboard.html"
    conn = open_db(db_path)
    try:
        export_html(conn, [PRIMARY], str(out))
    finally:
        conn.close()
    page.goto(out.as_uri())
    assert float(_headline(page)) > 0
    assert not page.locator("#mainNav").is_visible()
    assert page.get_by_role("link", name="Practice these").count() == 0
    assert page.locator("#stopAppBtn").count() == 0 or not page.locator("#stopAppBtn").is_visible()


# ---- the Stop button ----------------------------------------------------------------------
# Each gets its own server, since stopping it is the point.

@pytest.fixture
def own_server(db_path):
    server = LiveServer(db_path).start()
    yield server
    server.stop()


def test_stop_asks_first_and_cancelling_keeps_the_app_running(own_server, page):
    page.goto(own_server.url + "/")
    messages = []

    def dismiss(dialog):
        messages.append(dialog.message)
        dialog.dismiss()

    page.on("dialog", dismiss)
    page.get_by_role("button", name="Stop").click()
    page.wait_for_timeout(500)
    assert messages == ["Stop Second Look?"]
    assert own_server.is_up()


def test_stop_closes_the_app_and_says_so(own_server, page):
    page.goto(own_server.url + "/")
    page.on("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="Stop").click()
    page.get_by_text("Second Look has stopped").wait_for()
    own_server.thread.join(timeout=10)
    assert not own_server.thread.is_alive()
    assert not own_server.is_up()


# ---- spaced repetition -----------------------------------------------------------------------

def test_solving_a_position_takes_it_out_of_todays_practice(live, page):
    category = CATEGORIES[0]
    url = f"{live.url}/practice?users={PRIMARY}&category={category}"
    page.goto(url)
    heading = page.locator("h2").first.inner_text()
    left = int(heading.split("—")[1].split()[0])
    # The best move in every seeded position is Bb5: bishop f1 to b5.
    page.get_by_role("button", name="f1, white bishop").click()
    page.get_by_role("button", name="b5, empty").click()
    page.locator("#feedback.correct").wait_for()
    page.goto(url)
    assert f"{left - 1} left today" in page.locator("h2").first.inner_text()

    page.goto(f"{live.url}/practice?users={PRIMARY}")
    page.get_by_text("kinds of mistake").click()          # unfold the full list
    row = page.locator("table.picker tr", has_text=category)
    assert row.locator("td").nth(4).inner_text().strip().endswith("1")   # 1 mastered


# ---- plain words for losses ------------------------------------------------------------------

def test_the_browser_and_the_server_describe_losses_identically(live, page):
    from chess_mistake_coach.coaching import pawns_text
    page.goto(live.url + "/settings")
    values = list(range(0, 1300, 5))
    in_browser = page.evaluate("values => values.map(pawnsText)", values)
    assert in_browser == [pawns_text(v) for v in values]


# ---- other websites -----------------------------------------------------------------------

def _settings_email(db_path):
    conn = open_db(db_path)
    try:
        row = conn.execute("SELECT value FROM settings WHERE key = 'email'").fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def test_saving_settings_from_the_app_itself_still_works(live, db_path, page):
    page.goto(live.url + "/settings")
    page.locator("form[action='/settings'] input[name=email]").fill("me@example.test")
    page.locator("form[action='/settings']").get_by_role("button", name="Save").click()
    page.wait_for_url("**/settings?saved=1")
    assert _settings_email(db_path) == "me@example.test"


def test_a_page_on_another_site_cant_change_settings(live, db_path, browser):
    # http://localhost:PORT and http://127.0.0.1:PORT are different sites to
    # the browser: a page on one sending a form to the other is exactly what
    # a malicious website would do. (Not the `page` fixture: the refusal
    # shows up as a console error, which is the point here.)
    before = _settings_email(db_path)
    context = browser.new_context()
    try:
        page = context.new_page()
        page.route("**/api/update/check", lambda route: route.fulfill(json={"available": False}))
        page.goto(live.url.replace("127.0.0.1", "localhost") + "/leaderboard")
        statuses = []
        page.on("response", lambda r: statuses.append(r.status) if r.url.endswith("/settings") else None)
        page.evaluate("""async url => {
            const form = new FormData();
            form.append("email", "attacker@example.test");
            await fetch(url, {method: "POST", body: form, mode: "no-cors"});
        }""", live.url + "/settings")
    finally:
        context.close()
    assert statuses == [403]
    assert _settings_email(db_path) == before


def test_a_big_comparison_says_where_you_rank(tmp_path, page):
    """More than three others: one sentence with your rank, the best and the
    most, rather than a list of every player."""
    conn = open_db(str(tmp_path / "five.db"))
    players = ["ann", "ben", "cal", "dot", "eve"]  # more mistakes per game down the list
    for u_i, user in enumerate(players):
        for g_i in range(4):
            url = f"https://example.test/{user}/{g_i}"
            game = {"url": url, "username": user, "end_time": 1704067200 + g_i * 86400,
                    "date": "2024-01-%02d" % (1 + g_i), "time_class": "blitz", "my_colour": "white",
                    "my_rating": 1200, "opp_rating": 1200, "result": "win", "eco": "C50",
                    "moves_played": 40, "opening_moves": 12, "middlegame_moves": 18,
                    "endgame_moves": 10}
            save_game(conn, game, [{
                "game_url": url, "username": user, "date": game["date"], "end_time": game["end_time"],
                "time_class": "blitz", "my_rating": 1200, "my_colour": "white", "move_number": 20,
                "phase": "middlegame", "severity": "mistake", "cp_loss": 150,
                "category": CATEGORIES[0], "played": "Ba6", "best": "Bb5", "clock_seconds": None,
                "fen": FEN} for _ in range(u_i + 1)], depth=14)
    out = tmp_path / "five.html"
    export_html(conn, ["cal", "ann", "ben", "dot", "eve"], str(out))  # cal is "you"
    conn.close()
    page.goto(out.as_uri())
    verdict = page.locator("#glance .verdict").inner_text()
    assert verdict == ("You're 3rd of 5 for fewest mistakes per move: 7.5, against "
                       "2.5 for ann (the best) and 12.5 for eve (the most).")
    assert page.locator("#glance .pcard").first.locator(".name").inner_text().startswith("cal")


def test_scouting_a_player_shows_their_report(live, page, db_path, monkeypatch):
    """The Scout page draws a report from their games (the download is faked:
    no request goes to Chess.com)."""
    from chess_mistake_coach import opponent_scout
    from chess_mistake_coach.db import get_settings

    def game(n, result, opp_result):
        me = {"username": "rival", "rating": 1400, "result": result}
        opp = {"username": "someone", "rating": 1300, "result": opp_result}
        return {"url": f"https://example.test/r/{n}", "rules": "chess", "time_class": "blitz",
                "time_control": "180", "end_time": 1704067200 + n * 86400, "white": me, "black": opp,
                "pgn": '[Event "x"]\n\n1. e4 {[%clk 0:00:05]} 1... c5 {[%clk 0:02:50]} 1-0\n'}
    games = [game(n, "timeout", "win") if n % 2 else game(n, "win", "resigned") for n in range(20)]
    monkeypatch.setattr(opponent_scout, "download_recent", lambda client, username: games)
    conn = open_db(db_path)
    email = get_settings(conn)["email"]
    set_settings(conn, email="me@example.test")
    conn.close()
    try:
        page.goto(f"{live.url}/scout?u=rival")
        report = page.locator("#scoutReport")
        report.wait_for()
        assert "50% wins" in report.inner_text()
        assert "they open 1.e4 most" in report.inner_text()
        assert report.locator("ol.tips li").first.inner_text().startswith("Keep it complicated")
    finally:
        conn = open_db(db_path)
        set_settings(conn, email=email)
        conn.close()


def test_a_comparison_offers_your_time_control_with_those_who_play_it(tmp_path, page):
    """No time control that everyone plays: offer yours, with just the
    players who play it too, and filter both at once."""
    conn = open_db(str(tmp_path / "tc.db"))
    for user, tc in (("cal", "blitz"), ("ann", "blitz"), ("ben", "rapid")):
        for g_i in range(12):
            url = f"https://example.test/{user}/{g_i}"
            game = {"url": url, "username": user, "end_time": 1704067200 + g_i * 86400,
                    "date": "2024-01-%02d" % (1 + g_i), "time_class": tc, "my_colour": "white",
                    "my_rating": 1200, "opp_rating": 1200, "result": "win", "eco": "C50",
                    "moves_played": 40, "opening_moves": 12, "middlegame_moves": 18,
                    "endgame_moves": 10}
            save_game(conn, game, [{
                "game_url": url, "username": user, "date": game["date"], "end_time": game["end_time"],
                "time_class": tc, "my_rating": 1200, "my_colour": "white", "move_number": 20,
                "phase": "middlegame", "severity": "mistake", "cp_loss": 150,
                "category": CATEGORIES[0], "played": "Ba6", "best": "Bb5", "clock_seconds": None,
                "fen": FEN}], depth=14)
    out = tmp_path / "tc.html"
    export_html(conn, ["cal", "ann", "ben"], str(out))  # cal is "you"
    conn.close()
    page.goto(out.as_uri())
    note = page.locator("#fairNote")
    assert "you can compare yours with the players who play it" in note.inner_text()
    note.get_by_role("button", name="Blitz only, with ann").click()
    assert page.locator("#val-tc").inner_text() == "blitz"
    assert page.locator("#glance .pcard").count() == 2  # ben, who plays rapid, is left out
