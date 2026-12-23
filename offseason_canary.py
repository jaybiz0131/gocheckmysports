#!/usr/bin/env python3
"""offseason_canary.py: football all year (Jack's ruling of December 16, 2026). A fixture test, no network.

The pages are drawn by the site's own renderer on fixed clocks from a season's end as the feed gives it:
the two conference title games of January 31, 2027, the Super Bowl of February 14, and nothing after.

  February 3    the Super Bowl leads the home; the board is its week; Scores opens on January 31's finals and
                says when games return; Where to Watch names the Super Bowl and its channel
  February 14   the Super Bowl leads before kickoff, in play, and as a final that night
  February 15   "Next in football": six events from the dates file, in order; a date not published reads
                "date not set"; Scores opens on the Super Bowl's final; Where to Watch names the UFL's opener
  a game day    a day with a game never shows the block, and nor does a day with one seven days off; eight
                days off it does
  the morning   an event is on the page through its last day and gone the next morning
  no file       with the dates file missing or broken the home, Scores and Where to Watch all stand
  the feed      a look ahead that failed never opens the block; the last week's finals stay in the reading
                after the feed drops them; a final from another season leaves; the score feed asks for
                football and for nothing else
  the file      every row of the committed file names its page and the day it was read

USAGE  python3 offseason_canary.py     exit 1 on any failure
"""

import contextlib
import copy
import datetime
import io
import json
import os
import re
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
UTC = datetime.timezone.utc
NFL_COM = "https://www.nfl.com/news/nfl-important-dates"

DOC = {"schema": 1, "season": 2027, "events": [
    {"id": "draft", "name": "NFL draft", "day": "2027-04-29", "end": "2027-05-01", "place": "Washington, D.C.", "source": NFL_COM, "read": "2026-12-23"},
    {"id": "combine", "name": "NFL combine", "day": "2027-03-01", "end": "2027-03-08", "place": "Indianapolis", "source": NFL_COM, "read": "2026-12-23"},
    {"id": "agency", "name": "Free agency", "day": "2027-03-11", "time_et": "16:00", "place": "NFL", "source": NFL_COM, "read": "2026-12-23"},
    {"id": "ufl", "name": "UFL opening day", "day": "2027-03-26", "time_et": "20:00", "channel": "FOX", "game": True,
     "place": "Louisville", "source": "https://www.theufl.com/news/x", "read": "2026-12-23"},
    {"id": "spring", "name": "Spring games", "day": None, "out": "2027-05-15", "place": "College football", "source": "https://www.ncaa.com/x", "read": "2026-12-23"},
    {"id": "release", "name": "Schedule release", "day": None, "out": "2027-06-30", "place": "NFL", "source": NFL_COM, "read": "2026-12-23"},
    {"id": "camp", "name": "Training camp", "day": None, "out": "2027-08-15", "place": "NFL", "source": NFL_COM, "read": "2026-12-23"},
]}


def _u(s):
    return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(UTC)


def _g(i, a, h, kick, state="pre", sa="", sh="", lg="NFL", **kw):
    g = {"league": lg, "id": i, "state": state, "completed": state == "post",
         "status_short": "Final" if state == "post" else "8:12 - 3rd" if state == "in" else "",
         "detail": "8:12" if state == "in" else "", "period": 4 if state == "post" else 3 if state == "in" else 0,
         "start_utc": kick, "network": "ESPN", "venue": "Stadium", "venue_city": "Town", "venue_state": "CA", "note": "",
         "away": {"abbr": a, "full": a + " Team", "name": a, "school": a, "score": sa, "id": "a" + i, "rank": None, "record": "12-5"},
         "home": {"abbr": h, "full": h + " Team", "name": h, "school": h, "score": sh, "id": "h" + i, "rank": None, "record": "13-4"}}
    g.update(kw)
    return g


TITLES = [_g("afc", "BUF", "KC", "2027-01-31T20:00:00Z", "post", "24", "20", note="AFC Championship"),
          _g("nfc", "SF", "DET", "2027-01-31T23:30:00Z", "post", "17", "31", note="NFC Championship")]


def sblxi(state="pre", teams=("TBD", "TBD"), sa="", sh=""):
    return _g("sb61", teams[0], teams[1], "2027-02-14T23:30:00Z", state, sa, sh, note="Super Bowl LXI", venue="SoFi Stadium",
              venue_city="Inglewood")


def reading(now, leagues, ahead=None, ok=True):
    """The scoreboard file as refresh() leaves it. `ahead` None: the look was not needed."""
    d = {"fetched_at": now, "failed": [], "leagues": [{"league": k, "games": copy.deepcopy(v)} for k, v in leagues.items() if v]}
    if ahead is not None:
        d["ahead"] = {"read_at": now, "ok": ok, "games": copy.deepcopy(ahead)}
    return d


def draw(now, sbd, doc=DOC, pages=("home", "scores", "watch")):
    """The pages site_build draws at `now` from the reading and the dates."""
    import build_manifest as bm
    import site_build as sb
    names = ("_NOW_CACHE", "SB_DATA", "W2W_DATA", "W2W_LIVE", "MANIFEST", "CX_DATA", "GAME_PAGE_IDS", "HOME_HIDE",
             "IA_BOARD", "BOARD_IDS", "_off_doc", "LANE_QUIET", "EDITION_LATEST")
    keep = {n: getattr(sb, n) for n in names}
    try:
        sb._NOW_CACHE = _u(now)
        sb.SB_DATA, sb.W2W_DATA, sb.W2W_LIVE, sb.CX_DATA, sb.IA_BOARD = sbd, None, True, None, None
        sb._off_doc = lambda: copy.deepcopy(doc)
        sb.LANE_QUIET, sb.EDITION_LATEST = {}, None
        sb.MANIFEST = bm.build(sb._build_now(), sbd, None)
        sb.BOARD_IDS = {str(g["id"]) for _k, g in sb.board_games(sbd)}
        sb.GAME_PAGE_IDS = {str(g["id"]) for g in sb._offs.games(sbd) if sb._has_game_page(g)}
        out = {}
        if "home" in pages:
            out["home"] = sb.render_home([], "")
        if "scores" in pages:
            out["scores"] = sb.render_scores_pages(sbd, {}, "").get("/scores.html") or ""
        if "watch" in pages:
            out["watch"] = sb.render_watch_next(None, [], "")
        if "wire" in pages:
            out["wire"] = sb.render_wire([], "", sb._NOW_CACHE) or ""
        return out
    finally:
        for n, v in keep.items():
            setattr(sb, n, v)


def lead(home):
    """(heading, [tile ids]) of the first panel on the home, or None when it has none."""
    m = re.search(r'<div class="wrap bg-wrap" data-live="big">(<section class="bg.*?)</section></div>', home, re.S)
    if not m:
        return None
    head = re.search(r'id="bg-h">(.*?) <span>', m.group(1)).group(1)
    return head, re.findall(r'data-(?:off|big)="([^"]+)"', m.group(1))


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<(script|style)\b.*?</\1>", " ", html))).replace("&middot;", "·")


def is_block(home):
    return "Next in football" in home


def super_cases():
    f = []
    # February 3, 11 AM ET: the title games are final, the Super Bowl is eleven days off, found by the look ahead
    p = draw("2027-02-03T16:00:00Z", reading("2027-02-03T16:00:00Z", {"NFL": TITLES}, [sblxi()]))
    if lead(p["home"]) != ("Super Bowl LXI", ["sb61"]):
        f.append(f"offseason: February 3: the home leads with {lead(p['home'])}, the ruling says the Super Bowl")
    if is_block(p["home"]):
        f.append("offseason: February 3: the home shows Next in football while the Super Bowl is to come")
    if 'data-gid="sb61"' not in p["home"] or ">Next up</h1>" not in p["home"]:
        f.append("offseason: February 3: the board is not the Super Bowl's week")
    t = text(p["home"])
    for want in ("Sunday, Feb 14", "6:30 PM", "1 game Feb 14"):
        if want not in t:
            f.append(f"offseason: February 3: the home does not say {want!r}")
    s = p["scores"]
    if 'data-gid="nfc"' not in s or "Games return Sunday, February 14 at 6:30 PM ET on ESPN: Super Bowl LXI." not in text(s):
        f.append("offseason: February 3: Scores does not open on January 31's finals with the day games return")
    if "Super Bowl LXI" not in text(p["watch"]) or "ESPN" not in text(p["watch"]):
        f.append("offseason: February 3: Where to Watch does not name the Super Bowl and its channel")
    import carriage
    import where_to_watch
    if carriage.window_key(_u("2027-02-14T23:30:00Z"), "NFL") != "night" or where_to_watch.window_name(
            _u("2027-02-14T23:30:00Z").astimezone(carriage.ET)) != "Sunday night":
        f.append("offseason: the Super Bowl's 6:30 PM ET kickoff is filed under 4:05 and 4:25")
    # the Pro Bowl is between them and changes nothing
    pro = _g("pro", "AFC", "NFC", "2027-02-10T01:00:00Z", note="Pro Bowl Games")
    p = draw("2027-02-03T16:00:00Z", reading("2027-02-03T16:00:00Z", {"NFL": TITLES + [pro]}, [sblxi()]), pages=("home",))
    if (lead(p["home"]) or ("",))[0] != "Super Bowl LXI":
        f.append("offseason: the Pro Bowl took the Super Bowl's place at the top of the home")
    # before the title games are final the week's own games lead
    early = [dict(copy.deepcopy(g), state="pre", completed=False, status_short="") for g in TITLES]
    p = draw("2027-01-30T16:00:00Z", reading("2027-01-30T16:00:00Z", {"NFL": early}), pages=("home",))
    if (lead(p["home"]) or ("",))[0] != "Biggest games this week":
        f.append(f"offseason: January 30: the home leads with {lead(p['home'])}, not the title games")
    # February 14, in three states
    for name, now, g, want in (
            ("at noon", "2027-02-14T17:00:00Z", sblxi("pre", ("BUF", "DET")), "BUF at DET"),
            ("in play", "2027-02-15T01:00:00Z", sblxi("in", ("BUF", "DET"), "14", "10"), "BUF 14-10 DET"),
            ("final that night", "2027-02-15T04:30:00Z", sblxi("post", ("BUF", "DET"), "27", "24"), "BUF 27-24 DET")):
        p = draw(now, reading(now, {"NFL": TITLES + [g]}, [] if name.startswith("final") else None), pages=("home",))
        if lead(p["home"]) != ("Super Bowl LXI", ["sb61"]) or is_block(p["home"]):
            f.append(f"offseason: February 14 {name}: the home leads with {lead(p['home'])}, the ruling says the Super Bowl")
        elif want not in text(p["home"]):
            f.append(f"offseason: February 14 {name}: the lead does not read {want!r}")
    return f


FIN = [sblxi("post", ("BUF", "DET"), "27", "24")]


def block_cases():
    f = []
    now = "2027-02-15T15:00:00Z"
    p = draw(now, reading(now, {"NFL": FIN}, []))
    want = ["combine", "agency", "ufl", "draft", "spring", "release"]
    if lead(p["home"]) != ("Next in football", want):
        f.append(f"offseason: February 15: the home leads with {lead(p['home'])}, expected Next in football with {want}")
    t = text(p["home"])
    for w in ("Mon, Mar 1 to 8 NFL combine Indianapolis", "Thu, Mar 11 Free agency 4:00 PM · NFL",
              "Fri, Mar 26 UFL opening day 8:00 PM · Fox", "date not set Schedule release"):
        if w not in t:
            f.append(f"offseason: February 15: no tile reads {w!r}")
    if NFL_COM not in p["home"]:
        f.append("offseason: February 15: a tile does not link the page its date was read on")
    n = len(p["home"].encode("utf-8"))
    if n >= 140000:
        f.append(f"offseason: February 15: the home is {n} bytes, over 140,000")
    s = text(p["scores"])
    if 'data-gid="sb61"' not in p["scores"] or "Games return Friday, March 26 at 8:00 PM ET on Fox: UFL opening day." not in s:
        f.append("offseason: February 15: Scores does not open on the Super Bowl's final with the day games return")
    w = text(p["watch"])
    if not all(x in w for x in ("Friday, March 26", "UFL opening day", "8:00 PM ET", "Fox")):
        f.append("offseason: February 15: Where to Watch does not name the next televised event, its time and its channel")
    # two weeks on: this week's board is empty, and the page says when games are back
    p = draw("2027-03-02T15:00:00Z", reading("2027-03-02T15:00:00Z", {"NFL": FIN}, []))
    if "Games return Friday, March 26" not in text(p["home"]) or 'data-gid="sb61"' not in p["scores"]:
        f.append("offseason: March 2: the empty board does not say when games return, or Scores lost the last week played")
    # June 15: nothing dated is left; the feed's first game of the summer is
    hof = _g("hof", "ARI", "CAR", "2027-08-06T00:00:00Z", network="NBC", note="Pro Football Hall of Fame Game")
    p = draw("2027-06-15T15:00:00Z", reading("2027-06-15T15:00:00Z", {"NFL": FIN}, [hof]))
    if lead(p["home"]) != ("Next in football", ["game-hof", "release", "camp"]):
        f.append(f"offseason: June 15: the home leads with {lead(p['home'])}, expected the block with the feed's next game first")
    if "Games return Thursday, August 5 at 8:00 PM ET on NBC" not in text(p["scores"]):
        f.append("offseason: June 15: Scores does not say when games return from the feed's next game")
    p = draw("2027-06-15T15:00:00Z", reading("2027-06-15T15:00:00Z", {"NFL": FIN}, []))
    if "Games return: date not set." not in text(p["scores"]) or "date not set" not in text(p["watch"]):
        f.append("offseason: June 15 with nothing dated: the pages do not say date not set")
    return f


def switch_cases():
    import offseason as off
    f = []
    now = "2027-05-10T15:00:00Z"                      # a Monday with nothing else in the feed
    for name, kick, state, want in (
            ("a game that day", "2027-05-11T00:00:00Z", "pre", "games"),
            ("a game that day, final", "2027-05-10T13:00:00Z", "post", "games"),
            ("a game tomorrow", "2027-05-11T23:00:00Z", "pre", "games"),
            ("a game seven days off", "2027-05-17T23:00:00Z", "pre", "games"),
            ("a game eight days off", "2027-05-18T23:00:00Z", "pre", "next")):
        g = _g("x", "AAA", "BBB", kick, state, "7", "3")
        d = reading(now, {"NFL": [g]}, []) if (_u(kick) - _u(now)).days < 7 else reading(now, {"NFL": FIN}, [g])
        got = off.mode(d, _u(now))
        if got != want:
            f.append(f"offseason: the switch with {name}: {got}, expected {want}")
        if want == "games" and is_block(draw(now, d, pages=("home",))["home"]):
            f.append(f"offseason: the home shows Next in football with {name}")
    # postponed is not a game
    d = reading(now, {"NFL": [_g("x", "AAA", "BBB", "2027-05-11T00:00:00Z", status_short="Postponed")]}, [])
    if off.mode(d, _u(now)) != "next":
        f.append("offseason: a postponed game holds the block off")
    # a look that failed is not a season that ended, and nor is a reading that never looked
    for name, d in (("failed", reading(now, {"NFL": FIN}, [], ok=False)), ("was not made", reading(now, {"NFL": FIN})), ("has no file", None)):
        if off.mode(d, _u(now)) != "games" or (d and is_block(draw(now, d, pages=("home",))["home"])):
            f.append(f"offseason: the block opens when the look ahead {name}")
    return f


def morning_cases():
    f = []
    for day, now, there in (("its last day", "2027-03-08T15:00:00Z", True), ("2 AM after its last day", "2027-03-09T07:00:00Z", True),
                            ("the next morning", "2027-03-09T11:05:00Z", False)):
        got = lead(draw(now, reading(now, {"NFL": FIN}, []), pages=("home",))["home"]) or ("", [])
        if ("combine" in got[1]) != there:
            f.append(f"offseason: the combine on {day}: {'on' if not there else 'not on'} the home")
    got = lead(draw("2027-05-16T15:00:00Z", reading("2027-05-16T15:00:00Z", {"NFL": FIN}, []), pages=("home",))["home"]) or ("", [])
    if "spring" in got[1]:
        f.append("offseason: a row still without a date stays past its `out` day")
    return f


def file_cases():
    import offseason as off
    f = []
    now = "2027-02-15T15:00:00Z"
    tmp = tempfile.mkdtemp(prefix="offseason-")
    try:
        for name, body in (("missing", None), ("broken", "{\"events\": ["), ("not a list", "{\"events\": 4}")):
            p = os.path.join(tmp, "offseason-2027.json")
            if os.path.exists(p):
                os.remove(p)
            if body is not None:
                open(p, "w", encoding="utf-8").write(body)
            doc = off.load(tmp)
            try:
                pg = draw(now, reading(now, {"NFL": FIN}, []), doc=doc)
            except Exception as e:                            # noqa: BLE001
                f.append(f"offseason: a {name} dates file took a page down ({type(e).__name__}: {str(e)[:120]})")
                continue
            if doc is not None or is_block(pg["home"]) or 'data-gid="sb61"' not in pg["home"] or 'data-gid="sb61"' not in pg["scores"] \
                    or "date not set" not in text(pg["watch"]):
                f.append(f"offseason: with a {name} dates file the home, Scores or Where to Watch does not stand")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # the committed file: every row has its page on one of the three sites and the day it was read
    doc = off.load()
    if not doc:
        return f + ["offseason: data/offseason-<year>.json is missing or unreadable"]
    for e in doc["events"]:
        host = re.match(r"https://www\.(nfl|ncaa|theufl)\.com/", str(e.get("source") or ""))
        if not host or not off._date(e.get("read")):
            f.append(f"offseason: {e.get('name')}: no source page on nfl.com, ncaa.com or theufl.com, or no day read")
        if e.get("day") and not off._date(e["day"]) or e.get("time_et") and not off.clock(e["time_et"]):
            f.append(f"offseason: {e.get('name')}: a day or a time that cannot be read")
        if not e.get("day") and (not off._date(e.get("out")) or e.get("time_et") or e.get("channel")):
            f.append(f"offseason: {e.get('name')}: no date, and no `out` day or a time without a day")
    return f


def feed_cases():
    import scoreboard as scb
    import scores_pulse as sp
    f = []
    want = {"scoreboard.py": ["NFL", "CFB", "UFL"], "scores_pulse.py": ["NFL", "CFB"]}
    for name, got in (("scoreboard.py", [r[0] for r in scb.LEAGUES]), ("scores_pulse.py", [r[0] for r in sp.LEAGUES])):
        if got != want[name]:
            f.append(f"offseason: {name} reads {got}; the ruling is football and nothing else")
    now = _u("2027-06-15T15:00:00Z")
    old = _g("jun26", "DC", "LOU", "2026-06-13T19:00:00Z", "post", "21", "20")
    prev = reading("2027-06-14T10:00:00Z", {"NFL": TITLES + FIN}, [])
    look = lambda t: {"read_at": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "ok": True, "games": []}
    got = scb.settle(reading("2027-06-15T15:00:00Z", {"CFB": [dict(old, league="CFB")]}), prev, now, look)
    ids = sorted(g["id"] for L in got["leagues"] for g in L["games"])
    if ids != ["sb61"]:
        f.append(f"offseason: with the feed empty in June the reading keeps {ids}, expected the last week played: ['sb61']")
    bad = lambda t: {"read_at": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "ok": False, "games": []}
    if not scb.settle(reading("x", {}), prev, now, bad)["ahead"]["ok"]:
        f.append("offseason: a look that failed did not fall back to yesterday's")
    if scb.settle(reading("x", {}), dict(prev, ahead=dict(prev["ahead"], read_at="2027-06-10T10:00:00Z")), now, bad)["ahead"]["ok"]:
        f.append("offseason: a look that failed fell back to one five days old")
    asked = []
    live = reading("x", {"NFL": [_g("n", "A", "B", "2027-06-18T15:00:00Z")]})
    scb.settle(live, prev, now, lambda t: asked.append(1) or look(t))
    if asked or "ahead" in live:
        f.append("offseason: the look ahead ran with a game three days off")
    # the look itself: February is asked by month and stops at the month that holds a game
    ev = {"id": "401", "date": "2027-02-14T23:30Z", "status": {"type": {"state": "pre", "shortDetail": "2/14 - 6:30 PM EST"}},
          "competitions": [{"notes": [{"type": "event", "headline": "Super Bowl LXI"}], "broadcasts": [{"names": ["ESPN"]}], "competitors": [
              {"homeAway": "home", "team": {"abbreviation": "TBD", "id": "-2"}}, {"homeAway": "away", "team": {"abbreviation": "TBD", "id": "-1"}}]}]}
    urls, was = [], scb._get

    def get(u):
        urls.append(u)
        if "fail" in urls[0:1]:
            raise OSError("down")
        return {"events": [ev] if "dates=202702" in u and "/nfl/" in u else []}
    try:
        scb._get = get
        a = scb._look_ahead(_u("2027-02-03T16:00:00Z"), {})
        months = [u for u in urls if "/nfl/" in u]
        if not a["ok"] or [g["id"] for g in a["games"]] != ["401"] or a["games"][0]["note"] != "Super Bowl LXI" or len(months) != 1:
            f.append(f"offseason: the look ahead on February 3 found {a['games']} in {len(months)} month(s), ok {a['ok']}")
        urls[:] = ["fail"]
        if scb._look_ahead(_u("2027-02-03T16:00:00Z"), {})["ok"]:
            f.append("offseason: a look ahead whose reads all failed calls itself read")
    finally:
        scb._get = was
    return f


def report_cases():
    """The conditions report over a week with no game: nothing is written. With a game, it is."""
    import tempfile
    import conditions_report as cr
    f = []
    was = cr.board, cr.REPORTS, cr.in_freeze
    g = _g("w1", "BUF", "DET", "2027-01-24T20:00:00Z")
    e = {"status": "forecast", "words": {"temp": "40°", "wind": "Calm", "precip": "0%"}, "flags": {"any": False}, "nws": {}}
    try:
        cr.in_freeze = lambda now: False
        for name, games, data, n in (("with no game on the board", [], {}, 0), ("with its one game under a dome", [g], {"w1": {"status": "indoor"}}, 0),
                                     ("with only a spring league's game", [dict(g, league="UFL")], {"w1": e}, 0), ("in season", [g], {"w1": e}, 1)):
            with tempfile.TemporaryDirectory() as t:
                cr.REPORTS = t
                cr.board = lambda now, games=games, data=data: (games, {"games": data})
                rc = cr.main(["--publish"])
                got = len(os.listdir(t))
            if rc or got != n:
                f.append(f"offseason: {name} the conditions report exits {rc} and publishes {got} file(s), expected {n}")
    finally:
        cr.board, cr.REPORTS, cr.in_freeze = was
    return f


def empty_cases():
    """March 10: a week with no game and no final inside the Wire's window. Nothing on the home is about tonight, and
    no tab or button stands over an empty board; the gate's count check takes the page for what it is."""
    import honest_canary as hc
    f = []
    now = "2027-03-10T15:00:00Z"
    p = draw(now, reading(now, {"NFL": FIN}, []), pages=("home", "wire"))
    for name in ("home", "wire"):
        if "tonight" in text(p[name]):
            f.append(f"offseason: March 10: the {name} page says it is back after tonight's games")
    if "Games return Friday, March 26" not in text(p["home"]) or "Games return Friday, March 26" not in text(p["wire"]):
        f.append("offseason: March 10: the home or the Wire does not say when games return")
    if 'class="tk-tab wb-t' in p["home"] or 'class="lens"' in p["home"]:
        f.append("offseason: March 10: a day tab or a Show button stands over a week with no game")
    if hc.home_page(p["home"]):
        f.append(f"offseason: March 10: the count check fails a week with no game ({hc.home_page(p['home'])[0]})")
    if not hc.home_page(p["home"].replace("wb-none", "wb-x")) or not hc.home_page(p["home"] + '<article class="tk-c" data-gid="1">'):
        f.append("offseason: the count check passes a home with no tabs that does not say it has no game")
    return f


def week_link_cases():
    """The Scores page's link to the NFL week: there in the regular season, gone from the first playoff game to August."""
    import site_build as sb
    f, keep = [], (sb._NOW_CACHE, sb.W2W_DATA)
    try:
        for now, kind, n, kick, want in (("2026-12-23T16:00:00Z", 2, 16, "2026-12-27T18:00:00Z", True),
                                         ("2027-01-14T16:00:00Z", 3, 1, "2027-01-17T18:00:00Z", False),
                                         ("2027-05-02T16:00:00Z", 3, 5, "2027-02-14T23:30:00Z", False)):
            sb._NOW_CACHE = _u(now)
            sb.W2W_DATA = {"weeks": [{"season": 2026, "season_type": kind, "week": n, "games": [
                {"league": "NFL", "away": "BUF", "home": "DET", "kickoff_utc": kick}], "cfb_games": []}]}
            link = sb._week_link()
            if (f"/nfl/week-{n}.html" in link) is not want:
                f.append(f"offseason: {now[:10]}: the Scores link to the NFL week reads {link!r}")
    finally:
        sb._NOW_CACHE, sb.W2W_DATA = keep
    return f


def fantasy_cases():
    """With no NFL week in the schedule file, the inactives page's heading names no week. It read "Week None"."""
    import site_build as sb
    f = []
    was = sb._ia_earlier, sb._ia_week, sb._inactives_team_card
    try:
        sb._ia_earlier, sb._inactives_team_card = (lambda board, games: [{"count": 2}]), (lambda t: "")
        for wk in (None, 5):
            sb._ia_week = lambda wk=wk: (wk, None)
            for name, h in (("page's switch", sb._ia_week_switch({"teams": [1]}, [])), ("earlier lists", sb.render_inactives_earlier({"teams": [1]}, {}, ""))):
                if "None" in text(h) or ("This week" not in h and wk is None) or (wk and "Week 5" not in h):
                    f.append(f"offseason: with the week read as {wk} the inactives {name} reads {re.sub(r'(?s).*<nav class=.st-nav. aria-label=.Weeks.>', '', h)[:120]!r}")
    finally:
        sb._ia_earlier, sb._ia_week, sb._inactives_team_card = was
    return f


def offseason_canary():
    f = []
    for part in (super_cases, block_cases, switch_cases, morning_cases, file_cases, feed_cases, report_cases, empty_cases, week_link_cases, fantasy_cases):
        try:
            with contextlib.redirect_stdout(io.StringIO()):       # the reads this fails on purpose say so
                f += part()
        except Exception as e:                                # noqa: BLE001
            f.append(f"offseason: {part.__name__} did not run ({type(e).__name__}: {str(e)[:200]})")
    return f


if __name__ == "__main__":
    fs = offseason_canary()
    for x in fs:
        print("FAIL " + x)
    print("OFFSEASON CANARY: " + ("FAIL" if fs else "PASS"))
    sys.exit(1 if fs else 0)
