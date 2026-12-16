#!/usr/bin/env python3
"""order_canary.py: the most important games towards the top (Jack, December 15, 2026).

  the names     big_games.label and short read the feed's own strings (every form below was read off
                the feed on December 15, 2026): the playoff's rounds, the bowls, the NFL's rounds.
                The first version kept none of it: in the week of the playoff's first round no card
                said which four games those were.
  the intake    scoreboard._league keeps the occasion, and only the note typed "event"
  the strip     the week's six biggest games, by name, first on the home at every width: the
                playoff's four and the two NFL games between teams with the league's best records,
                and not a 12-1 team's visit to a 2-11 one. A finished game leaves with its day. It
                is a live part, it draws no card, and it carries no line.
  the order     a day reads being played, then next to kick off, then finished; a Sunday's windows
                the same. On Monday, December 14, the finished game sat over the one still on.
  the cards     the bowl's name once on its card; a delayed card says since when once

and words_canary, the four sentences the same read found untrue:

  the count     "No games scheduled" over a list of the week's sixteen (the fantasy page, any Tuesday
                with a bowl game); the week's own days say when these leagues play next
  the carriers  "Check local listings" beside the network the game is on, and the feed's code in the
                page's event data
  the Wire      "stamped when it happened" over kickoff times
  the lead      "Final as of 11:11 PM ET" on Tuesday, for Monday's game

USAGE  python3 order_canary.py     exit 1 on any failure; no network
"""

import copy
import datetime
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
UTC = datetime.timezone.utc

# (the feed's string, the league, the card's line, the tile's)
NAMES = (
    ("College Football Playoff First Round Game", "CFB", "College Football Playoff First Round", "CFP first round"),
    ("College Football Playoff Quarterfinal at the Vrbo Fiesta Bowl", "CFB",
     "College Football Playoff Quarterfinal, Vrbo Fiesta Bowl", "CFP quarterfinal"),
    ("College Football Playoff Quarterfinal at the Rose Bowl Presented by Prudential", "CFB",
     "College Football Playoff Quarterfinal, Rose Bowl", "CFP quarterfinal"),
    ("College Football Playoff Semifinal at the Capital One Orange Bowl", "CFB",
     "College Football Playoff Semifinal, Capital One Orange Bowl", "CFP semifinal"),
    ("College Football Playoff National Championship Presented by AT&T", "CFB",
     "College Football Playoff National Championship", "CFP title game"),
    ("FCS Championship - Semifinals", "CFB", "FCS Championship, Semifinals", "FCS Championship, Semifinals"),
    ("Pop-Tarts Bowl", "CFB", "Pop-Tarts Bowl", "Pop-Tarts Bowl"),
    ("AFC Wild Card Playoffs", "NFL", "AFC Wild Card", "AFC Wild Card"),
    ("NFC Divisional Playoffs", "NFL", "NFC Divisional", "NFC Divisional"),
    ("AFC Championship", "NFL", "AFC Championship", "AFC Championship"),
    ("Super Bowl LX", "NFL", "Super Bowl LX", "Super Bowl LX"),
    ("", "NFL", "", None),
)


def _u(s):
    return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(UTC)


def _g(i, lg, a, h, kick, ra="", rh="", state="pre", sa="0", sh="0", **kw):
    g = {"league": lg, "id": i, "state": state, "completed": state == "post", "status_short": "Final" if state == "post" else "",
         "detail": "", "period": 4 if state != "pre" else 0, "start_utc": kick, "network": "ESPN", "venue": "Stadium",
         "venue_city": "Town", "venue_state": "OH",
         "away": {"abbr": a, "full": a + " Team", "name": a, "school": a, "score": sa, "id": "a" + i, "rank": kw.pop("ka", None), "record": ra},
         "home": {"abbr": h, "full": h + " Team", "name": h, "school": h, "score": sh, "id": "h" + i, "rank": kw.pop("kh", None), "record": rh}}
    g.update(kw)
    return g


# The week of Tuesday, December 15, 2026, as the feed held it that day
R1 = "College Football Playoff First Round Game"
WEEK = [
    _g("sflac", "NFL", "SF", "LAC", "2026-12-18T01:15Z", "12-1", "2-11"),
    _g("seaphi", "NFL", "SEA", "PHI", "2026-12-19T22:00Z", "8-5", "4-9"),
    _g("chibuf", "NFL", "CHI", "BUF", "2026-12-20T01:20Z", "11-2", "11-2"),
    _g("miagb", "NFL", "MIA", "GB", "2026-12-20T18:00Z", "1-12", "7-6"),
    _g("clenyg", "NFL", "CLE", "NYG", "2026-12-20T18:00Z", "8-5", "7-5-1"),
    _g("cincar", "NFL", "CIN", "CAR", "2026-12-20T18:00Z", "9-4", "7-6"),
    _g("denlv", "NFL", "DEN", "LV", "2026-12-20T21:25Z", "10-3", "5-8"),
    _g("detmin", "NFL", "DET", "MIN", "2026-12-21T01:20Z", "10-3", "10-3"),
    _g("kentls", "CFB", "KENN", "TLSA", "2026-12-15T22:30Z", "6-6", "7-5", note="IS4S Salute to Veterans Bowl"),
    _g("cinala", "CFB", "CIN", "ALA", "2026-12-18T19:30Z", "6-6", "9-3", kh=13, note="Union Home Mortgage Gasparilla Bowl"),
    _g("iubyu", "CFB", "IU", "BYU", "2026-12-19T01:00Z", "11-2", "10-2", ka=9, kh=8, note=R1),
    _g("iowten", "CFB", "IOWA", "TENN", "2026-12-19T17:00Z", "10-2", "10-2", ka=11, kh=6, note=R1),
    _g("boitex", "CFB", "BOIS", "TEX", "2026-12-19T20:30Z", "11-2", "10-3", ka=12, kh=5, note=R1),
    _g("sdkssd", "CFB", "SDAK", "SDST", "2026-12-19T21:00Z", "11-3", "12-2", note="FCS Championship - Semifinals"),
    _g("ttumia", "CFB", "TTU", "MIA", "2026-12-20T00:30Z", "11-2", "11-2", ka=10, kh=7, note=R1),
]
BIG = ["iubyu", "iowten", "boitex", "ttumia", "chibuf", "detmin"]


def _set(games, **states):
    """A copy of the games with some of them moved: id=("in", away, home, "0:48 - 4th") and so on."""
    out = copy.deepcopy(games)
    for g in out:
        s = states.get(g["id"])
        if not s:
            continue
        g["state"], g["away"]["score"], g["home"]["score"] = s[0], s[1], s[2]
        g["completed"], g["period"] = s[0] == "post", 4
        g["status_short"] = "Final" if s[0] == "post" else s[3]
        g["detail"] = "" if s[0] == "post" else s[3].split(" - ")[0]
    return out


def _intake():
    import scoreboard as scb
    f = []

    def ev(i, notes):
        return {"id": i, "date": "2026-12-19T01:00Z", "status": {"type": {"state": "pre"}},
                "competitions": [{"notes": notes, "competitors": [
                    {"homeAway": "home", "team": {"abbreviation": "BYU", "id": "1"}},
                    {"homeAway": "away", "team": {"abbreviation": "IU", "id": "2"}}]}]}
    was = scb._events
    try:
        scb._events = lambda name, path: [ev("1", [{"type": "rotation", "headline": "7:00 PM"}, {"type": "event", "headline": R1}]),
                                          ev("2", []), ev("3", [{"type": "event", "headline": ""}])]
        got = [g.get("note") for g in scb._league("CFB", "football/college-football", "cfb", {})]
    finally:
        scb._events = was
    if got != [R1, "", ""]:
        f.append(f"order: the scoreboard keeps {got} as the games' occasions, expected the playoff's name and two blanks")
    return f


def order_canary():
    import big_games as B
    import build_manifest as bm
    import live_board as lb
    import site_build as sb
    f = []
    for note, lg, full, tile in NAMES:
        g = {"league": lg, "note": note, "away": {}, "home": {}}
        if B.label(g) != full:
            f.append(f"order: {note!r} reads {B.label(g)!r} on a card, expected {full!r}")
        if tile is not None and B.short(g) != tile:
            f.append(f"order: {note!r} reads {B.short(g)!r} on a tile, expected {tile!r}")
    f.extend(_intake())

    keep = (sb._NOW_CACHE, sb.SB_DATA, sb.W2W_DATA, sb.W2W_LIVE, sb.MANIFEST, sb.CX_DATA, sb.GAME_PAGE_IDS, sb.IA_BOARD)

    def home(now, games):
        sb._NOW_CACHE = _u(now)
        by = {"NFL": [g for g in games if g["league"] == "NFL"], "CFB": [g for g in games if g["league"] == "CFB"]}
        sb.SB_DATA = {"fetched_at": now, "leagues": [{"league": k, "games": v} for k, v in by.items()]}
        sb.MANIFEST = bm.build(sb._build_now(), sb.SB_DATA, None)
        return sb.render_home([], "")

    def cards(html, day):
        sec = re.search(r'(?s)<section class="bd-mod wb-day" id="day-%s".*?</section>' % day, html)
        return re.findall(r'<article class="tk-c[^"]*" data-gid="([^"]+)"', sec.group(0)) if sec else []

    def tiles(html):
        return re.findall(r'<a class="bg-t"[^>]* data-big="([^"]+)"', html)
    try:
        sb.W2W_DATA, sb.W2W_LIVE, sb.CX_DATA = None, False, None
        sb.GAME_PAGE_IDS = {g["id"] for g in WEEK}
        sb.IA_BOARD = {"teams": [], "last_change": ""}

        # 1. Tuesday morning, nothing played: the strip is the week's six biggest, in the schedule's order
        h = home("2026-12-15T15:00:00Z", WEEK)
        if tiles(h) != BIG:
            f.append(f"order: the strip names {tiles(h)}, expected the playoff's four games and the two biggest NFL games: {BIG}")
        strip = re.search(r'(?s)<div class="wrap bg-wrap" data-live="big">(.*?)</section></div>', h)
        if not strip:
            return f + ["order: the home draws no strip of the week's biggest games"]
        at = {k: h.find(v) for k, v in (("strip", 'data-live="big"'), ("wall", 'data-live="wall"'), ("band", 'data-live-root="home"'),
                                        ("board", 'data-live="board"'))}
        if not (0 < at["strip"] < at["wall"] < at["band"] < at["board"]):
            f.append(f"order: the strip is not the first of the home's parts ({at})")
        if "<article" in strip.group(1) or "data-gid" in strip.group(1):
            f.append("order: the strip draws a card; a game id would be on the board twice")
        txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", strip.group(1)))
        if txt.count("CFP first round") != 4 or "Both 11-2" not in txt or "Both 10-3" not in txt:
            f.append(f"order: the strip does not say why each game is in it: {txt.strip()[:200]}")
        if re.search(r"O/U|[-+]\d+\.5|\bpick|\bodds", txt, re.I):
            f.append(f"order: the strip carries a line or a pick: {txt.strip()[:200]}")
        parts, _root = lb.parts(h)
        if "bg-t" not in parts.get("big", ""):
            f.append("order: the strip is not a live part, so a re-read would leave its scores behind")
        for gid, name in (("iubyu", "College Football Playoff First Round"), ("kentls", "IS4S Salute to Veterans Bowl")):
            c = re.search(r'(?s)<article class="tk-c[^"]*" data-gid="%s".*?</article>' % gid, h)
            n = c.group(0).count(name) if c else 0
            if n != 1:
                f.append(f"order: the card for {gid} says {name!r} {n} times, expected once")
        c = re.search(r'(?s)<article class="tk-c[^"]*" data-gid="sflac".*?</article>', h)
        if c and "tk-occ" in c.group(0):
            f.append("order: an ordinary game's card carries an empty occasion line")

        # 2. Saturday, 4:10 PM ET: one playoff game final, one on, two NFL games and a playoff game to come
        sat = _set(WEEK, iubyu=("post", "24", "31"), iowten=("post", "13", "20"), boitex=("in", "14", "17", "6:12 - 2nd"),
                   kentls=("post", "10", "13"), cinala=("post", "7", "30"), sflac=("post", "31", "14"), sdkssd=("in", "7", "0", "1:10 - 1st"))
        h = home("2026-12-19T21:10:00Z", sat)
        got, want = cards(h, "sat"), ["boitex", "sdkssd", "seaphi", "ttumia", "chibuf", "iowten"]
        if got != want:
            f.append(f"order: Saturday at 4:10 PM reads {got}, expected the games on, then the next to kick off, then the finished: {want}")
        want = ["boitex", "ttumia", "chibuf", "cincar", "detmin", "iowten"]
        if tiles(h) != want:
            f.append(f"order: the strip on Saturday at 4:10 PM is {tiles(h)}, expected {want}: today's finals last, Friday's gone")
        s = re.search(r'(?s)<a class="bg-t"[^>]* data-big="boitex".*?</a>', h)
        s = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s.group(0))) if s else ""
        if "14-17" not in s or "2nd" not in s:
            f.append(f"order: a game under way in the strip does not carry its score and clock: {s.strip()!r}")

        # 3. Sunday, 4:40 PM ET: the late window is on, one o'clock is over, the night is to come
        sun = _set(sat, boitex=("post", "17", "38"), ttumia=("post", "27", "30"), chibuf=("post", "20", "27"), seaphi=("post", "23", "17"),
                   sdkssd=("post", "7", "24"), miagb=("post", "3", "31"), clenyg=("post", "24", "27"), cincar=("post", "28", "21"),
                   denlv=("in", "7", "0", "4:02 - 1st"))
        h = home("2026-12-20T21:40:00Z", sun)
        heads = re.findall(r'<h3 class="wb-wl" id="win-([^"]*)">', h)
        if heads != ["late", "night", "1pm"]:
            f.append(f"order: Sunday's windows at 4:40 PM read {heads}, expected the one on now, then the night, then the finished")
        if cards(h, "sun")[:2] != ["denlv", "detmin"]:
            f.append(f"order: Sunday at 4:40 PM opens on {cards(h, 'sun')[:3]}, expected the game on now and then the night's")
        tick = re.search(r'<article class="tk-c[^"]*" data-gid="([^"]+)" data-sbc="ticket"', h[h.find('id="day-sun"'):])
        if not tick or tick.group(1) != "denlv":
            f.append("order: the full scoreboard is not on the first card Sunday draws")
        # among one o'clock's games before kickoff, the bigger first
        h = home("2026-12-20T15:00:00Z", _set(sun, miagb=("pre", "0", "0", ""), clenyg=("pre", "0", "0", ""),
                                              cincar=("pre", "0", "0", ""), denlv=("pre", "0", "0", "")))
        if cards(h, "sun") != ["cincar", "clenyg", "miagb", "denlv", "detmin"]:
            f.append(f"order: Sunday morning reads {cards(h, 'sun')}, expected each window in turn and the bigger game first inside it")

        # 4. two games on: the close one in its last minutes over the rout (Monday, December 14's shape)
        mon = [_g("jaxpit", "NFL", "PIT", "JAX", "2026-12-15T01:15Z", "8-5", "9-4", "in", "9", "27", status_short="2:00 - 4th", detail="2:00"),
               _g("bufgb", "NFL", "BUF", "GB", "2026-12-14T23:00Z", "11-2", "7-6", "in", "40", "37", status_short="0:40 - 4th", detail="0:40"),
               _g("early", "NFL", "NYJ", "MIA", "2026-12-14T18:00Z", "4-9", "1-12", "post", "10", "13")]
        h = home("2026-12-15T03:50:00Z", mon)
        if cards(h, "mon") != ["bufgb", "jaxpit", "early"]:
            f.append(f"order: two games on and one finished read {cards(h, 'mon')}, expected the close one, the rout, the final")

        # 5. a week with one game has no strip, and its slot is empty
        h = home("2026-12-15T03:50:00Z", mon[:1])
        if tiles(h) or not re.search(r'<div class="wrap bg-wrap" data-live="big"></div>', h):
            f.append("order: a week of one game still draws the strip")
        # 6. a delayed card says since when once, and the script dates that line rather than adding one
        js = sb.HONEST_JS
        if "querySelector('.tk-stale')" not in js:
            f.append("order: the delayed card's script adds its line beside the one the build drew")
    finally:
        (sb._NOW_CACHE, sb.SB_DATA, sb.W2W_DATA, sb.W2W_LIVE, sb.MANIFEST, sb.CX_DATA, sb.GAME_PAGE_IDS, sb.IA_BOARD) = keep
    return f


def words_canary():
    import build_manifest as bm
    import networks as nw
    import site_build as sb
    f = []
    # the count: Tuesday with one bowl game, the NFL's next game on Thursday; then Wednesday
    sbd = {"fetched_at": "2026-12-15T15:00:00Z", "leagues": [{"league": "NFL", "games": [g for g in WEEK if g["league"] == "NFL"]},
                                                              {"league": "CFB", "games": [g for g in WEEK if g["league"] == "CFB"] + [
                                                                  # Wednesday's bowl: the next day anyone plays, and not the NFL's
                                                                  _g("usafre", "CFB", "USA", "FRES", "2026-12-17T00:30Z", "7-5", "6-6")]}]}
    for now, lgs, want in (("2026-12-15T15:00:00Z", "NFL", "No games today \u00b7 1 game Thursday"),
                           ("2026-12-16T15:00:00Z", "NFL", "No games today \u00b7 1 game tomorrow"),
                           ("2026-12-15T15:00:00Z", ["NFL", "CFB"], "1 game today"),
                           ("2026-12-15T15:00:00Z", "WNBA", "No games scheduled")):
        got = bm.count_line(bm.build(_u(now), sbd, None), lgs)
        if got != want:
            f.append(f"words: at {now} the count for {lgs} reads {got!r}, expected {want!r}")
    # the carriers
    for names, want in ((["ESPN", "ERADM"], ["ESPN"]), (["ABC", "ERADM", "ESPN"], ["ABC", "ESPN"]), (["ERADM"], ["Check local listings"]),
                        ([], []), (["CBSSN", "CBS Sports Network"], ["CBS Sports Network"])):
        got = nw.names([{"name": n} for n in names])
        if got != want:
            f.append(f"words: the carriers {names} print {got}, expected {want}")
    keep = (sb._NOW_CACHE, sb.SB_DATA, sb.W2W_DATA, sb.MANIFEST, sb.LANE_QUIET, sb.EDITION_LATEST)
    try:
        g = copy.deepcopy([x for x in WEEK if x["id"] == "iubyu"][0])
        sb.W2W_DATA = {"weeks": [{"games": [], "cfb_games": [{"id": "iubyu", "carriers": [{"name": "ESPN"}, {"name": "ERADM"}]}]}]}
        ld = sb._game_ld(g)
        if "ERADM" in ld or "ESPN" not in ld:
            f.append("words: the game page's event data names the feed's code as a broadcaster")
        # the Wire and the lead: Monday's game, first read as final at 11:11 PM ET, and one nobody saw turn
        seen = _g("jaxpit", "NFL", "PIT", "JAX", "2026-12-15T01:15Z", "8-5", "9-4", "post", "9", "27", final_seen_utc="2026-12-15T04:11:00Z")
        miss = _g("bufgb", "NFL", "BUF", "GB", "2026-12-14T18:00Z", "11-2", "7-6", "post", "40", "37")
        sb._NOW_CACHE = _u("2026-12-15T15:00:00Z")
        sb.SB_DATA = {"fetched_at": "2026-12-15T14:55:00Z", "leagues": [{"league": "NFL", "games": [seen, miss]}]}
        sb.MANIFEST, sb.LANE_QUIET, sb.EDITION_LATEST = bm.build(sb._NOW_CACHE, sb.SB_DATA, None), {}, None
        txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", sb.render_wire([], "")))
        if "11:11 PM ET Final" not in txt or "8:15 PM ET Final" in txt:
            f.append("words: the Wire gives a final its kickoff's time, not the time it was read as final")
        if "Began 1:00 PM ET Final" not in txt:
            f.append("words: a final the desk never saw turn does not say its time is the kickoff's")
        if "stamped when it happened" in txt:
            f.append("words: the Wire still says every line is stamped when it happened")
        lead = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", sb.home_lead([])))
        if "Final, Mon 11:11 PM ET" not in lead:
            f.append(f"words: on Tuesday the lead does not say Monday's final is Monday's: {lead.strip()[:160]}")
        sb._NOW_CACHE = _u("2026-12-15T04:30:00Z")
        lead = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", sb.home_lead([])))
        if "Final as of 11:11 PM ET" not in lead:
            f.append(f"words: on the night itself the lead lost its 'Final as of': {lead.strip()[:160]}")
    finally:
        (sb._NOW_CACHE, sb.SB_DATA, sb.W2W_DATA, sb.MANIFEST, sb.LANE_QUIET, sb.EDITION_LATEST) = keep
    return f


if __name__ == "__main__":
    fs = order_canary() + words_canary()
    for x in fs:
        print("::error::" + x)
    print("ORDER CANARY: " + ("FAIL" if fs else "PASS"))
    sys.exit(1 if fs else 0)
