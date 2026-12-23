#!/usr/bin/env python3
"""ufl_canary.py: the UFL on the board (Jack's ruling of December 16, 2026, part 2). A fixture test, no network.

  the board     March 26, 2027: the opener is on the home, on Scores and on Where to Watch, and has a game page
                with the forecast at its stadium; June 12 draws the title game; June 15 opens on Next in football
  no line       a price in the feed is not kept, and no UFL card or page prints one; no team page is linked,
                and nothing of fantasy's is on the page
  the rank      any NFL or college game is over any UFL game: in weight, in a day's order, in a Sunday's
                windows, in the strip, in every Scores tab, and in Where to Watch's windows
  the dates     theufl.com's day, time and channel win over the feed's, for that team's home game and no other
  the forecast  the National Weather Service's hours in the conditions Worker's shape: the flags at its
                thresholds, a kickoff past the forecast named by its day, a dome, a stadium not on file, a failure
  the intake    the feed asked by month, last June's final left out, one failed month survived, two not
  the deploys   a Saturday of UFL games alone builds after its last final and not every thirty minutes

USAGE  python3 ufl_canary.py     exit 1 on any failure
"""

import contextlib
import copy
import datetime
import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import offseason_canary as oc  # noqa: E402

UTC = datetime.timezone.utc
_u, text = oc._u, oc.text


def g_ufl(i, a, h, kick, state="pre", sa="", sh="", **kw):
    g = oc._g(i, a, h, kick, state, sa, sh, lg="UFL", network="FOX", venue="Lynn Family Stadium", venue_id="7155",
              venue_city="Louisville", venue_state="KY")
    names = {"LOU": ("Louisville", "Kings"), "BHAM": ("Birmingham", "Stallions"), "STL": ("St. Louis", "Battlehawks"), "DC": ("DC", "Defenders")}
    for s in ("away", "home"):
        c, n = names.get(g[s]["abbr"], (g[s]["abbr"], g[s]["abbr"]))
        g[s].update(school=c, name=n, full=f"{c} {n}", mascot=n, record="")
    g.update(kw)
    return g


OPEN = "2027-03-27T00:00:00Z"
WEEK1 = [g_ufl("u1", "BHAM", "LOU", OPEN),
         g_ufl("u2", "DC", "STL", "2027-03-27T18:00:00Z", venue="The Dome at America's Center", venue_id="3494", venue_city="St. Louis",
               venue_state="MO", network="ESPN")]


def _card(html, gid):
    return next((a.split("</article>")[0] for a in re.split(r'(?=<article class="tk-c)', html)[1:] if f'data-gid="{gid}"' in a.split("</article>")[0]), "")


def board_cases():
    import site_build as sb
    f = []
    for name, now, st in (("at 11 AM", "2027-03-26T15:00:00Z", "pre"), ("in play", "2027-03-27T01:30:00Z", "in")):
        wk = copy.deepcopy(WEEK1)
        if st == "in":
            wk[0].update(state="in", status_short="8:12 - 3rd", detail="8:12", period=3)
            wk[0]["away"]["score"], wk[0]["home"]["score"] = "10", "14"
        rd = oc.reading(now, {"UFL": wk})
        p = oc.draw(now, rd, pages=("home", "scores"))
        if oc.is_block(p["home"]) or not _card(p["home"], "u1") or (oc.lead(p["home"]) or ("",))[0] != "Biggest games this week":
            f.append(f"ufl: March 26 {name}: the opener is not on the home's board under the week's games ({oc.lead(p['home'])})")
        if not _card(p["scores"], "u1") or 'data-league="UFL"' not in p["scores"]:
            f.append(f"ufl: March 26 {name}: the opener is not on Scores under a UFL tab")
        if 'href="/games/u1.html"' not in p["home"]:
            f.append(f"ufl: March 26 {name}: the home does not link the opener's game page")
        for page, html in p.items():
            if re.findall(r'class="lens-b[^"]*" data-lens="(\w+)"', html) != ["all", "watch"]:
                f.append(f"ufl: the {page} page offers a Lines or a Fantasy button over a week that has neither")
            if "/teams/" in re.sub(r"(?s)<script.*?</script>", "", _card(html, "u1")):
                f.append(f"ufl: the {page} card links a team page")
    # Where to Watch and the game page
    keep = {n: getattr(sb, n) for n in ("_NOW_CACHE", "SB_DATA", "W2W_DATA", "MANIFEST", "BOARD_IDS", "CX_DATA", "IA_DESIG")}
    try:
        import build_manifest as bm
        now = "2027-03-26T15:00:00Z"
        rd = oc.reading(now, {"UFL": WEEK1})
        sb._NOW_CACHE, sb.SB_DATA, sb.W2W_DATA, sb.CX_DATA, sb.IA_DESIG = _u(now), rd, None, None, None
        sb.MANIFEST = bm.build(sb._build_now(), rd, None)
        sb.BOARD_IDS = {"u1", "u2"}
        old = {"season": 2026, "week": 5, "games": [{"league": "NFL", "away": "BUF", "home": "DET", "kickoff_utc": "2027-02-14T23:30Z", "id": "sb61", "state": "post"}], "cfb_games": []}
        w = sb.render_where_to_watch(old, [old], "", current=True)
        t = text(w)
        if "BHAM at LOU" not in t or "8:00 PM ET" not in t or "Fox" not in t or "BUF at DET" in t or "Week 5" in t or "This week" not in t:
            f.append("ufl: Where to Watch on March 26 does not list the opener with its kickoff and channel, or still shows February's week")
        if not sb._has_game_page(WEEK1[0]):
            f.append("ufl: the opener has no game page")
        sb.CX_DATA = {"games": {"u1": _entry()}}
        pg = sb.render_game_page(WEEK1[0], None, None, None, [], "")
        main = re.search(r"(?s)<main.*?</main>", pg).group(0)
        t = text(main)
        for want in ("Stallions at Kings", "UFL", "58", "12 mph", "Fox", "Lynn Family Stadium"):
            if want.lower() not in t.lower():
                f.append(f"ufl: the opener's game page does not carry {want!r}")
        for bad in ("Inactives", "Fantasy", "/teams/", "gocheckmyweather.com/stadiums"):
            if bad.lower() in main.lower():
                f.append(f"ufl: the opener's game page carries {bad!r}")
    finally:
        for n, v in keep.items():
            setattr(sb, n, v)
    # the title game, and the block after it
    ub = g_ufl("ub", "DC", "LOU", "2027-06-12T19:00:00Z", note="United Bowl")
    p = oc.draw("2027-06-12T15:00:00Z", oc.reading("2027-06-12T15:00:00Z", {"UFL": [ub]}), pages=("home",))
    if oc.is_block(p["home"]) or not _card(p["home"], "ub"):
        f.append("ufl: June 12: the title game is not on the board")
    done = dict(copy.deepcopy(ub), state="post", completed=True, status_short="Final")
    p = oc.draw("2027-06-15T15:00:00Z", oc.reading("2027-06-15T15:00:00Z", {"UFL": [done]}, []))
    if not oc.is_block(p["home"]) or not _card(p["scores"], "ub"):
        f.append("ufl: June 15: the home does not open on Next in football, or Scores not on the title game")
    if re.findall(r'class="lens-b[^"]*" data-lens="(\w+)"', p["scores"]) != ["all", "watch"]:
        f.append("ufl: June 15: Scores offers a Lines or a Fantasy button over the title game alone")
    return f


def line_cases():
    import scoreboard as scb
    f = []
    ev = {"id": "9", "date": "2027-03-27T00:00Z", "status": {"type": {"state": "pre", "shortDetail": "3/26 - 8:00 PM EDT"}}, "competitions": [{
        "odds": [{"provider": {"name": "Book"}, "details": "LOU -3.5", "overUnder": 41.5, "spread": -3.5}],
        "competitors": [{"homeAway": "home", "team": {"abbreviation": "LOU", "location": "Louisville", "name": "Kings"}},
                        {"homeAway": "away", "team": {"abbreviation": "BHAM", "location": "Birmingham", "name": "Stallions"}}]}]}
    if scb._games([ev], "NFL", "nfl", {})[0]["line"] is None:
        f.append("ufl: the fixture's price is not one the intake reads, so the no-line case proves nothing")
    if scb._games([ev], "UFL", "ufl", {})[0]["line"] is not None:
        f.append("ufl: a betting line on a UFL game was kept")
    return f


def rank_cases():
    import big_games as big
    import s60
    import site_build as sb
    f = []
    now = _u("2027-03-28T18:00:00Z")
    worst = [oc._g("n", "TEN", "NYG", "2027-03-28T23:00:00Z"), oc._g("c", "AKR", "UMASS", "2027-03-28T23:00:00Z", lg="CFB")]
    for g, r in ((worst[0], "1-14"), (worst[1], "0-11")):
        g["away"]["record"] = g["home"]["record"] = r
    bowl = g_ufl("ub", "DC", "LOU", "2027-03-28T17:00:00Z", "in", "14", "14", note="United Bowl", status_short="1:12 - 4th", detail="1:12", period=4)
    bowl["away"]["record"], bowl["home"]["record"] = "10-0", "10-0"
    if big.weight(bowl) >= min(big.weight(g) for g in worst):
        f.append("ufl: the UFL's title game outweighs an NFL or a college game")
    rows = [(_u(g["start_utc"]), g) for g in [bowl] + worst]
    if [g["id"] for _k, g in big.day_order(rows)][-1] != "ub":
        f.append("ufl: in a day's order a UFL game being played stands over an NFL or college game to come")
    groups = {"afternoon": [rows[0]], "night": rows[1:]}
    if big.window_order(groups, ["afternoon", "night"]) != ["night", "afternoon"]:
        f.append("ufl: a Sunday window of UFL games stands over one with an NFL game")
    if [g["id"] for g in big.pick([bowl] + worst, "2027-03-28")][-1:] != ["ub"]:
        f.append("ufl: the strip draws a UFL game over an NFL or college game")
    if len(big.pick([g_ufl(str(i), "DC", "LOU", "2027-04-03T17:00:00Z") for i in range(4)], "2027-04-01")) != 4:
        f.append("ufl: a week of four UFL games is not drawn whole in the strip")
    for tab in s60.TABS:
        st = {"live": "in", "upcoming": "pre", "final": "post"}[tab]
        gs = [dict(bowl, state=st, final_seen_utc="2027-03-28T20:00:00Z")] + [dict(g, state=st, start_utc="2027-03-28T23:00:00Z") for g in worst]
        if [g["id"] for g in s60.ORDER[tab](gs, now)][-1] != "ub":
            f.append(f"ufl: the Scores page's {tab} tab lists a UFL game over an NFL or college game")
    if sb._day_league_order(now)[-1] != "UFL" or sb.BOARD_LEAGUES[-1] != "UFL":
        f.append("ufl: the UFL's tab is not after the NFL's and college's")
    wk = {"games": [{"league": "NFL", "id": "n", "kickoff_utc": "2027-03-28T23:30Z"}], "ufl_games": [{"league": "UFL", "id": "u", "kickoff_utc": "2027-03-28T20:00Z"}]}
    if [g["id"] for _k, g in sb._w2w_games(wk)] != ["n", "u"]:
        f.append("ufl: Where to Watch lists a UFL game over an NFL game")
    return f


def date_cases():
    import ufl
    f = []
    rows = [{"home": "Louisville", "day": "2027-03-26", "time_et": "20:00", "channel": "FOX"}]
    a = g_ufl("a", "BHAM", "LOU", "2027-03-27T23:00:00Z", network="ESPN")
    b = g_ufl("b", "DC", "STL", "2027-03-27T18:00:00Z", network="ESPN")
    c = g_ufl("c", "DC", "LOU", "2027-04-10T18:00:00Z", network="ESPN")
    ufl.correct([c], rows)              # with the opener not in the feed yet, the next home game is not it
    ufl.correct([a, b, c], rows)
    if (a["start_utc"], a["network"]) != ("2027-03-27T00:00Z", "FOX"):
        f.append(f"ufl: the feed's {a['start_utc']} on {a['network']} stood over the date theufl.com published")
    if b["network"] != "ESPN" or c["start_utc"] != "2027-04-10T18:00:00Z":
        f.append("ufl: a published date moved another game")
    d = g_ufl("d", "BHAM", "LOU", "2027-03-27T00:05:00Z", "in", "3", "0")
    ufl.correct([d], rows)
    if d["start_utc"] != "2027-03-27T00:05:00Z":
        f.append("ufl: a published date rewrote a game that has started")
    ufl.correct([a], [{"home": "Louisville", "day": "soon", "time_et": None}, {}])
    for r in ufl._rows(ufl.SCHEDULE, "games"):
        if not str(r.get("source") or "").startswith("https://www.theufl.com/") or not re.fullmatch(r"\d{4}-\d\d-\d\d", str(r.get("read"))) \
                or not re.fullmatch(r"\d\d:\d\d", str(r.get("time_et"))) or not r.get("home"):
            f.append(f"ufl: data/ufl-schedule.json: {r.get('home')}: no theufl.com page, no day read, or no time")
    if not ufl._rows(ufl.SCHEDULE, "games"):
        f.append("ufl: data/ufl-schedule.json holds no game")
    for r in ufl.stadiums():
        if not r.get("lat") or not r.get("latlon_source") or not r.get("name") or not r.get("city"):
            f.append(f"ufl: data/ufl-stadiums.json: {r.get('name')}: no coordinates or no source")
    if len(ufl.stadiums()) < 8:
        f.append("ufl: data/ufl-stadiums.json holds fewer stadiums than the league has teams")
    return f


def _nws(start, wind="12 mph", temp=58, pop=10, sky="Partly Cloudy", hours=30, alerts=()):
    s = _u(start)
    iso = lambda n: (s + datetime.timedelta(hours=n)).strftime("%Y-%m-%dT%H:%M:%S+00:00")    # noqa: E731

    def get(url):
        if "/points/" in url:
            return 200, {"properties": {"forecastHourly": "x/hourly", "forecastGridData": "x/grid"}}
        if url == "x/hourly":
            return 200, {"properties": {"generatedAt": start, "periods": [
                {"startTime": iso(n), "endTime": iso(n + 1), "temperature": temp, "temperatureUnit": "F", "windSpeed": wind, "windDirection": "NW",
                 "probabilityOfPrecipitation": {"value": pop}, "shortForecast": sky, "isDaytime": False} for n in range(hours)]}}
        if url == "x/grid":
            return 200, {"properties": {"windGust": {"values": [{"validTime": iso(0) + "/P2D", "value": 32.0}]}}}
        return 200, {"features": [{"properties": dict(a)} for a in alerts]}
    return get


def _entry(get=None, game=None, now="2027-03-26T12:00:00Z"):
    """One game's entry through conditions.refresh, its file kept out of the tree."""
    import tempfile
    import conditions
    import ufl
    was = conditions.OUT
    with tempfile.TemporaryDirectory() as t:
        try:
            conditions.OUT = os.path.join(t, "c.json")
            p = conditions.refresh([game or WEEK1[0]], now=_u(now), get=lambda path: (0, None), published=dict, log=lambda *a: None,
                                   spring=lambda row, kick: ufl.forecast(row, kick, _u(now), get or _nws("2027-03-26T12:00:00Z")))
        finally:
            conditions.OUT = was
    e = p["games"][str((game or WEEK1[0])["id"])]
    return dict(e, _log=p["missing"] + p["errors"])


def forecast_cases():
    f = []
    e = _entry()                                       # the Worker down: the UFL does not need it
    if e["status"] != "forecast" or e["words"].get("temp") != "58°" or e["words"].get("wind") != "12 mph from the NW, gusting 20" \
            or (e["flags"] or {}).get("any") is not False or len(e["hours"]) != 6:
        f.append(f"ufl: the forecast at the opener's stadium reads {e['status']}, {e.get('words')}, {len(e.get('hours') or [])} hours")
    if e.get("credit", {}).get("url") or "National Weather Service" not in e.get("credit", {}).get("text", ""):
        f.append(f"ufl: the forecast's credit is {e.get('credit')}, not the National Weather Service")
    for name, kw, flag in (("wind of 15 mph", {"wind": "10 to 15 mph"}, "wind"), ("a 40 percent chance of rain", {"pop": 40, "sky": "Rain Showers"}, "precip"),
                           ("31 degrees", {"temp": 31}, "feels"), ("91 degrees", {"temp": 91}, "feels"),
                           ("a warning", {"alerts": [{"event": "Tornado Warning", "ends": "2027-03-27T06:00:00+00:00"}]}, "alert")):
        x = _entry(_nws("2027-03-26T12:00:00Z", **kw))
        if not ((x.get("flags") or {}).get(flag) or {}).get("on"):
            f.append(f"ufl: {name} at kickoff lights no {flag} flag")
    x = _entry(now="2027-03-19T12:00:00Z")
    if x["status"] != "out_of_range" or x["words"].get("line") != "Conditions from Saturday":
        f.append(f"ufl: a kickoff past the forecast reads {x['status']}, {x.get('words')}")
    if _entry(game=WEEK1[1])["status"] != "indoor":
        f.append("ufl: a dome is not read as a dome")
    x = _entry(game=dict(WEEK1[0], venue="Some Field", venue_id="1"))
    if x["status"] != "missing" or not x["_log"]:
        f.append("ufl: a stadium not on file is not named in the build's log")
    for name, get in (("down", lambda url: (0, None)), ("without its hours", lambda url: (200, {"properties": {}}))):
        x = _entry(get)
        if x["status"] != "error" or x.get("words"):
            f.append(f"ufl: with the weather service {name} the entry reads {x['status']}, {x.get('words')}")
    x = _entry(game=dict(WEEK1[0], venue_id="", venue="Weidner Field", venue_city="Colorado Springs"))
    if x["status"] != "forecast":
        f.append("ufl: a stadium the feed gave no id for is not found by its name and city")
    return f


def feed_cases():
    import common
    import scoreboard as scb
    f = []
    was = scb._get, common.read_once
    asked = []

    def ev(i, d):
        return {"id": i, "date": d}
    months = {"202703": [ev("old", "2026-06-13T19:00Z"), ev("open", "2027-03-27T00:00Z")], "202704": [ev("two", "2027-04-02T00:00Z"), ev("late", "2027-04-25T00:00Z")]}

    def get(url, bad=()):
        m = url.rsplit("=", 1)[1]
        asked.append(url)
        if m in bad:
            raise OSError("down")
        return {"events": months.get(m, [])}
    try:
        common.read_once = lambda url, fn: fn(url)
        scb._get = get
        ids = [e["id"] for e in scb._ufl_events("football/ufl", _u("2027-03-26T15:00:00Z"))]
        if ids != ["open", "two"] or len(asked) != 2:
            f.append(f"ufl: on March 26 the intake keeps {ids} from {len(asked)} reads, expected the opener and the week after from two")
        scb._get = lambda u: get(u, ("202704",))
        if [e["id"] for e in scb._ufl_events("football/ufl", _u("2027-03-26T15:00:00Z"))] != ["open"]:
            f.append("ufl: one failed month cost the other")
        scb._get = lambda u: get(u, ("202703", "202704"))
        try:
            scb._ufl_events("football/ufl", _u("2027-03-26T15:00:00Z"))
            f.append("ufl: both reads failing reads as a week with no games")
        except OSError:
            pass
    finally:
        scb._get, common.read_once = was
    return f


def deploy_cases():
    import cadence as cad
    f = []
    sat = lambda t: _u(f"2027-03-27T{t}:00Z")              # noqa: E731
    u = lambda st: dict(g_ufl("s", "DC", "STL", "2027-03-27T18:00:00Z"), state=st)      # noqa: E731
    d = lambda *gs: {"leagues": [{"league": g["league"], "games": [g]} for g in gs]}      # noqa: E731
    if cad.decide(sat("19:41"), d(u("in")), d(u("in")), sat("19:00"))[0]:
        f.append("ufl: a Saturday with one UFL game on builds every thirty minutes")
    if not cad.decide(sat("21:10"), d(u("post")), d(u("in")), sat("11:00"))[0]:
        f.append("ufl: nothing builds after the day's last UFL final")
    if not cad.hold(sat("19:41"), d(u("in")))["live"]:
        f.append("ufl: a UFL game being played is not re-read every five minutes")
    col = oc._g("c", "AKR", "OHIO", "2027-03-27T18:00:00Z", "in", lg="CFB")
    if not cad.decide(sat("19:41"), d(u("in"), col), d(u("in"), col), sat("19:00"))[0]:
        f.append("ufl: a UFL game took a college Saturday's half-hour builds away")
    return f


def ufl_canary():
    f = []
    for part in (board_cases, line_cases, rank_cases, date_cases, forecast_cases, feed_cases, deploy_cases):
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                f += part()
        except Exception as e:                                # noqa: BLE001
            f.append(f"ufl: {part.__name__} did not run ({type(e).__name__}: {str(e)[:200]})")
    return f


if __name__ == "__main__":
    fs = ufl_canary()
    for x in fs:
        print("FAIL " + x)
    print("UFL CANARY: " + ("FAIL" if fs else "PASS"))
    sys.exit(1 if fs else 0)
