#!/usr/bin/env python3
"""beauty_canary.py: S-DONE point 10, the rules behind what a stranger sees first on the home.

  today first     the home's byte budget draws today's college games before any other day's. It
                  drew by rank alone, so on a Tuesday with two unranked games the open day held no
                  card at all, only "2 more college games. All scores".
  who is cut      December 16, 2026 (cut_order): "today" was the calendar day, and after midnight the
                  board opens on the night before. At 12:30 AM on a Saturday the budget went to
                  Saturday's games and Friday's game still being played was not on the page.
  the windows     the row of Sunday kickoff windows under the day tabs says it is Sunday's
                  ("1:00 6, 4:05 and 4:25 3, Night 1" named nothing)
  the wall        a game under way whose kickoff forecast is gone draws one plate, "Under way",
                  not three reading n/a

The band's geometry (the page under the band starts where the band ends; under 720px the band
ends under its controls) is read in a browser by plate_canary.type_widths.

USAGE  python3 beauty_canary.py     exit 1 on any failure; no network
"""

import datetime
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
UTC = datetime.timezone.utc


def _u(s):
    return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(UTC)


def _g(i, lg, a, h, kick, rank=None, state="pre", **kw):
    g = {"league": lg, "id": i, "state": state, "completed": state == "post", "status_short": "", "detail": "",
         "period": 0, "start_utc": kick, "network": "ESPN", "venue": "Stadium", "venue_city": "Town", "venue_state": "OH",
         "away": {"abbr": a, "full": a + " Team", "name": a, "school": a, "score": "0", "id": "a" + i, "rank": None},
         "home": {"abbr": h, "full": h + " Team", "name": h, "school": h, "score": "0", "id": "h" + i, "rank": rank}}
    g.update(kw)
    return g


def beauty_canary():
    import build_manifest as bm
    import site_build as sb
    f = []
    # Tuesday November 24, 2026, 10:00 AM ET. Two unranked college games tonight; forty ranked ones Saturday.
    tue = [_g("t1", "CFB", "KENT", "EMU", "2026-11-25T00:00Z"), _g("t2", "CFB", "M-OH", "WMU", "2026-11-25T00:00Z")]
    sat = [_g(f"s{n}", "CFB", f"A{n}", f"B{n}", "2026-11-28T17:00Z", rank=(n % 25) + 1) for n in range(40)]
    sun = [_g("n1", "NFL", "NO", "CIN", "2026-11-29T18:00Z"), _g("n2", "NFL", "SEA", "SF", "2026-11-29T21:25Z")]
    sbd = {"fetched_at": "2026-11-24T14:55:00Z", "leagues": [{"league": "NFL", "games": sun}, {"league": "CFB", "games": tue + sat}]}
    keep = (sb._NOW_CACHE, sb.SB_DATA, sb.W2W_DATA, sb.W2W_LIVE, sb.MANIFEST, sb.HOME_BUDGET, sb.CX_DATA, sb.GAME_PAGE_IDS)
    try:
        sb._NOW_CACHE = _u("2026-11-24T15:00:00Z")
        sb.SB_DATA, sb.W2W_DATA, sb.W2W_LIVE, sb.CX_DATA = sbd, None, False, None
        sb.GAME_PAGE_IDS = set()
        sb.MANIFEST = bm.build(sb._build_now(), sbd, None)
        full = sb.render_home([], "")
        if 'data-gid="t1"' not in full or 'data-gid="s39"' not in full:
            return ["beauty: the fixture's home does not draw its games with room for all; the cases prove nothing"]
        # a budget that fits the chrome, the NFL games and about fourteen of the 42 college cards
        sb.HOME_BUDGET = 1
        bare = len(sb.render_home([], "").encode("utf-8"))          # every college card cut
        one = (len(full.encode("utf-8")) - bare) / 42.0
        sb.HOME_BUDGET = int(bare + 14.5 * one)
        cut = sb.render_home([], "")
        drawn = set(re.findall(r'<article class="tk-c[^"]*" data-gid="([^"]+)"', cut))
        if not (10 <= len(drawn) <= 30):
            f.append(f"beauty: the cut fixture draws {len(drawn)} cards; the budget case proves nothing")
        if not {"t1", "t2"} <= drawn:
            f.append(f"beauty: with the budget cutting college games, the home leaves out today's ({sorted({'t1', 't2'} - drawn)}) "
                     f"and draws {len(drawn & {g['id'] for g in sat})} of Saturday's")
        if "more college game" not in cut:
            f.append("beauty: the cut fixture cut nothing")
        # the windows row names its day
        band = re.search(r'(?s)<div class="tk-tabs wb-wins">.*?</div>', cut)
        if not band:
            f.append("beauty: the fixture's home draws no Sunday windows row")
        elif "Sunday" not in re.sub(r"<[^>]+>", " ", band.group(0)):
            f.append("beauty: the Sunday windows row does not say it is Sunday's: "
                     + re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", band.group(0))).strip())
        # the wall: a game under way with its kickoff hour gone
        live = _g("w1", "NFL", "KC", "BUF", "2026-11-24T14:00Z", state="in", status_short="5:53 - 2nd")
        sb.SB_DATA = {"fetched_at": "2026-11-24T14:55:00Z", "leagues": [{"league": "NFL", "games": [live] + sun}]}
        sb.MANIFEST = bm.build(sb._build_now(), sb.SB_DATA, None)
        sb.CX_DATA = {"games": {"w1": {"status": "forecast", "kickoff_hour": {}, "flags": {}, "words": {}}}}
        wall = sb.wall(sb.SB_DATA)
        row = re.search(r'(?s)KC.*?BUF.*?(?=<a class="wl-row"|<div class="wl-row"|</div>\s*</div>)', wall or "")
        txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", row.group(0))) if row else ""
        if not row:
            f.append("beauty: the fixture's wall draws no row for the game under way")
        elif "n/a" in txt or "Under way" not in txt:
            f.append(f"beauty: the wall draws a game under way with no kickoff forecast as {txt.strip()[:120]!r}")
    finally:
        (sb._NOW_CACHE, sb.SB_DATA, sb.W2W_DATA, sb.W2W_LIVE, sb.MANIFEST, sb.HOME_BUDGET, sb.CX_DATA, sb.GAME_PAGE_IDS) = keep
    return f + cut_order()


def _cut_home(sb, bm, now, games, room):
    """The home of `games` at `now` with room for about `room` college cards:
    (the ids its board draws, the ids its strip names, the date it opens on)."""
    at = _u(now)
    sbd = {"fetched_at": (at - datetime.timedelta(minutes=4)).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "leagues": [{"league": "NFL", "games": [g for g in games if g["league"] == "NFL"]},
                       {"league": "CFB", "games": [g for g in games if g["league"] == "CFB"]}]}
    sb._NOW_CACHE = at
    sb.SB_DATA, sb.W2W_DATA, sb.W2W_LIVE, sb.CX_DATA, sb.GAME_PAGE_IDS = sbd, None, False, None, set()
    sb.MANIFEST = bm.build(sb._build_now(), sbd, None)
    sb.HOME_BUDGET = 10 ** 9
    full = len(sb.render_home([], "").encode("utf-8"))
    sb.HOME_BUDGET = 1
    bare = len(sb.render_home([], "").encode("utf-8"))
    sb.HOME_BUDGET = int(bare + (room + 0.5) * (full - bare) / max(1, len(sbd["leagues"][1]["games"])))
    h = sb.render_home([], "")
    opened = re.search(r'<section class="bd-mod wb-day"[^>]*data-wb="open"[^>]*data-date="([^"]+)"', h)
    return (set(re.findall(r'<article class="tk-c[^"]*" data-gid="([^"]+)"', h)),
            set(re.findall(r'data-big="([^"]+)"', h)), opened.group(1) if opened else "")


def cut_order():
    """Which college games the home keeps when it is over its byte budget (site_build._home_keep)."""
    import build_manifest as bm
    import site_build as sb
    f = []
    keep = (sb._NOW_CACHE, sb.SB_DATA, sb.W2W_DATA, sb.W2W_LIVE, sb.MANIFEST, sb.HOME_BUDGET, sb.CX_DATA, sb.GAME_PAGE_IDS)
    nfl = [_g("n1", "NFL", "NO", "CIN", "2026-11-29T18:00Z"), _g("n2", "NFL", "SEA", "SF", "2026-11-29T21:25Z")]
    done = dict(state="post", status_short="Final", detail="Final")
    on = dict(state="in", status_short="7:12 - 3rd", detail="7:12 - 3rd Quarter", period=3)
    try:
        # 12:30 AM Saturday: Friday's late game is still on, and Saturday's forty are the calendar day's
        fri = [_g("f1", "CFB", "ORST", "WSU", "2026-11-28T00:00Z", **done), _g("f2", "CFB", "FRES", "SDSU", "2026-11-28T03:30Z", **on)]
        sat = [_g(f"s{n}", "CFB", f"A{n}", f"B{n}", "2026-11-28T17:00Z", rank=(n % 25) + 1) for n in range(40)]
        drawn, _big, day = _cut_home(sb, bm, "2026-11-28T05:30:00Z", nfl + fri + sat, 14)
        if day != "2026-11-27":
            f.append(f"who is cut: at 12:30 AM on Saturday with Friday's game still on, the home opens on {day!r}; the case proves nothing")
        if not {"f1", "f2"} <= drawn:
            f.append(f"who is cut: at 12:30 AM on Saturday the home opens on Friday and leaves out Friday's {sorted({'f1', 'f2'} - drawn)}, "
                     f"with {len(drawn & {g['id'] for g in sat})} of Saturday's drawn")
        # 12:40 AM Sunday: forty ranked finals of Saturday's, and one unranked game still on
        late = [dict(g, **done) for g in sat] + [_g("haw", "CFB", "UNLV", "HAW", "2026-11-29T04:00Z", **on)]
        drawn, _big, day = _cut_home(sb, bm, "2026-11-29T05:40:00Z", nfl + late, 14)
        if day != "2026-11-28" or len(drawn) > 30:
            f.append(f"who is cut: the Saturday night case opens on {day!r} with {len(drawn)} cards; it proves nothing")
        if "haw" not in drawn:
            f.append("who is cut: after midnight the home is still on Saturday for a game being played, and does not draw that game")
        # 9:10 PM Saturday, nobody ranked: the noon finals go before the night games still on
        noon = [_g(f"e{n}", "CFB", f"C{n}", f"D{n}", "2026-11-28T17:00Z", **done) for n in range(20)]
        night = [_g(f"l{n}", "CFB", f"E{n}", f"F{n}", "2026-11-29T00:30Z", **on) for n in range(12)]
        drawn, _big, day = _cut_home(sb, bm, "2026-11-29T02:10:00Z", nfl + noon + night, 14)
        out = {g["id"] for g in night} - drawn
        if out and drawn & {g["id"] for g in noon}:
            f.append(f"who is cut: at 9:10 PM the home leaves out {len(out)} unranked game(s) being played and draws "
                     f"{len(drawn & {g['id'] for g in noon})} unranked final(s) from noon")
        # noon Wednesday: forty games today, and the week's biggest is on Saturday
        wed = [_g(f"w{n}", "CFB", f"G{n}", f"H{n}", "2026-11-26T00:00Z") for n in range(40)]
        top = _g("top", "CFB", "OSU", "MICH", "2026-11-28T17:00Z", rank=2)
        top["away"]["rank"] = 1
        drawn, named, day = _cut_home(sb, bm, "2026-11-25T17:00:00Z", nfl + wed + [top], 14)
        if "top" not in named:
            f.append("who is cut: the strip does not name number 1 at number 2; the case proves nothing")
        if named - drawn:
            f.append(f"who is cut: the strip of the week's biggest games names {sorted(named - drawn)}, and the board under it leaves them out")
    finally:
        (sb._NOW_CACHE, sb.SB_DATA, sb.W2W_DATA, sb.W2W_LIVE, sb.MANIFEST, sb.HOME_BUDGET, sb.CX_DATA, sb.GAME_PAGE_IDS) = keep
    return f


if __name__ == "__main__":
    fs = beauty_canary()
    for x in fs:
        print("::error::" + x)
    print("BEAUTY CANARY: " + ("FAIL" if fs else "PASS"))
    sys.exit(1 if fs else 0)
