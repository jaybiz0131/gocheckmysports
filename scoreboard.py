#!/usr/bin/env python3
"""scoreboard.py: the Scoreboard band's data (S-A). A site-lane fetcher.

WHY A NEW FETCHER RATHER THAN scores.json. scores_pulse.py runs inside the brief
workflow and is frozen by standing rule 1. What it writes is a ticker's worth of each
game: teams, scores, state, a detail string. The Scoreboard band needs the network, the
records, the period and clock, and the situation line, and none of those are in that
file. So this reads the same public scoreboards directly and writes its own file, and
scores_pulse.py is not touched.

WHAT IT DOES NOT CARRY, deliberately. The summary endpoint returns odds, pickcenter,
againstTheSpread and predictor beside the data we want. None of it is read here, and
odds_gate.py checks the written file rather than trusting that sentence.

Fail-safe, as elsewhere in the site lane: a league that fails is skipped and the others
still write; a total failure leaves the committed file alone; a file older than
STALE_HOURS is not served as current.

USAGE  python3 scoreboard.py            refresh
       python3 scoreboard.py --report   read the committed file
"""

import datetime
import json
import os
import re
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import common  # noqa: E402

OUT = os.path.join(HERE, "site", "data", "scoreboard.json")
LIVE = os.path.join(HERE, "site", "data", "live", "scoreboard.json")     # live_board.py's copy of each re-read
COLORS = os.path.join(HERE, "site", "data", "team-colors.json")
TIMEOUT = 15
STALE_HOURS = 6

# FOOTBALL ALL YEAR (Jack, December 16, 2026): no basketball, no baseball, no hockey. This read five
# other leagues on every build (MLB, NBA, NHL, WNBA and soccer) for no page: the home and Scores have
# drawn the NFL and college football alone since October 12. Their old pages keep their addresses.
LEAGUES = [
    ("NFL", "football/nfl", "nfl"),
    ("CFB", "football/college-football", "college-football"),
    ("UFL", "football/ufl", "ufl"),        # the spring league, March to June (part 2 of the ruling)
]
BASE = "https://site.api.espn.com/apis/site/v2/sports/{path}/scoreboard"


def _leaders(comp, n=3):
    """C-2: the feed's own leaders, for the leagues where the desk computes none.

    The cards name three leaders on a live or final game from the desk's fantasy points,
    which exist for the NFL and nowhere else, so a live baseball, hockey or basketball
    card named nobody at all. The feed carries leaders for most of them.

    Carried as the feed states them: the category's short name, the athlete's short
    name, and the line the feed already wrote ("26/38, 327 YDS, 4 TD"). Nothing is
    computed here, because a number this desk derives from a box score is a number it
    then has to defend, and the feed's own line is attributable to the feed.
    """
    out = []
    for cat in (comp.get("leaders") or []):
        rows = cat.get("leaders") or []
        if not rows:
            continue
        top = rows[0]
        ath = top.get("athlete") or {}
        nm = (ath.get("shortName") or ath.get("displayName") or "").strip()
        val = str(top.get("displayValue") or "").strip()
        if not nm or not val:
            continue
        # A COMPOSITE RATING IS NOT A LABEL A READER CAN USE. Baseball's only category
        # is "MLBRating", whose short name is "RAT", so the card read "B. Bichette RAT"
        # over a line that already says everything: "1-4, HR, RBI, R, K". The category
        # is dropped where it is one of these and the line stands on its own. PASS,
        # RUSH and REC stay, because those do tell a reader what they are looking at.
        _key = str(cat.get("name") or "")
        _cat = "" if "rating" in _key.lower() else (
            cat.get("shortDisplayName") or cat.get("abbreviation") or "").strip()
        out.append({"cat": _cat,
                    "name": nm, "line": val,
                    "team": str((top.get("team") or {}).get("id") or "")})
        if len(out) >= n:
            break
    return out


def _line(comp):
    """The line as the feed reports it, with the provider that set it.

    Returns None unless BOTH a provider and at least one number are present: an
    unattributed spread would read as the desk's own estimate, which is the one thing
    the new law does not allow."""
    o = (comp.get("odds") or [None])[0]
    if not o:
        return None
    prov = ((o.get("provider") or {}).get("name") or "").strip()
    if not prov:
        return None
    out = {"provider": prov}
    if o.get("details"):
        out["detail"] = str(o["details"]).strip()
    if o.get("spread") is not None:
        out["spread"] = o["spread"]
    if o.get("overUnder") is not None:
        out["total"] = o["overUnder"]
    for side, key in (("awayTeamOdds", "ml_away"), ("homeTeamOdds", "ml_home")):
        t = o.get(side) or {}
        ml = t.get("moneyLine")
        if ml is None:
            ml = (t.get("current") or {}).get("moneyLine")
        if isinstance(ml, dict):
            ml = ml.get("american") or ml.get("value")
        if ml not in (None, ""):
            out[key] = ml
        if t.get("favorite"):
            out["favorite"] = "away" if side == "awayTeamOdds" else "home"
    return out if len(out) > 1 else None


def _get(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": common.ua_for(url), "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.loads(r.read())


def _colors():
    try:
        return json.load(open(COLORS, encoding="utf-8"))
    except Exception:
        return {}


def _net(comp):
    """The carrier, from whichever field the league populates: the television network, else the
    stream. S-DONE: never the radio call. The typed list was read first to last whatever its type,
    and for Purdue at Indiana (November 28, 2026) the feed listed ESPN Radio ("ERADM") ahead of
    FS1, so the card said "Check local listings" for a game on FS1."""
    typed = [(str((g.get("type") or {}).get("shortName") or "").strip().lower(),
              ((g.get("media") or {}).get("shortName") or "").strip())
             for g in comp.get("geoBroadcasts") or []]
    for want in ("tv", "streaming"):
        for kind, n in typed:
            if kind == want and n:
                return n
    for kind, n in typed:
        if n and kind not in ("tv", "streaming", "radio"):
            return n            # a list the feed did not type (older leagues): its first entry
    for b in comp.get("broadcasts") or []:
        for n in b.get("names") or []:
            if n:
                return n
    return ""


def _progress(ev, comp, league):
    """How far through the game we are, 0 to 1, or None when it cannot be known.
    Never guessed: a sport whose length is not fixed returns None and the card draws
    no bar."""
    st = (ev.get("status") or {})
    t = st.get("type") or {}
    if t.get("state") != "in":
        return None
    per = st.get("period")
    if not isinstance(per, (int, float)) or per <= 0:
        return None
    regulation = {"NFL": 4, "CFB": 4, "UFL": 4}.get(league)
    if not regulation:
        return None
    clock = st.get("displayClock") or ""
    frac = 0.0
    try:
        mm, ss = clock.split(":")
        frac = 1.0 - ((int(mm) * 60 + int(ss)) / (15 * 60))
    except Exception:
        frac = 0.5
    done = (per - 1) + max(0.0, min(1.0, frac))
    return max(0.02, min(1.0, done / regulation))


def _week_days():
    """The next seven days in Eastern, as the feed's dates= wants them (YYYYMMDD)."""
    from zoneinfo import ZoneInfo
    today = datetime.datetime.now(ZoneInfo("America/New_York")).date()
    return [(today + datetime.timedelta(days=n)).strftime("%Y%m%d") for n in range(7)]


FBS_GROUP = "80"        # ESPN's group id for all of FBS; the default group is a 16-game slice
FBS_LIMIT = 300         # a Saturday holds 44 FBS games, past the feed's default page


def _board_days(now=None):
    """The seven days of the board's week in Eastern, as the feed's dates= wants them. The week
    is the manifest's: it rolls at 6:00 AM ET Tuesday (build_manifest.week_start), so on a Monday
    the board is still the week that began last Tuesday and its Saturday is already played."""
    import build_manifest as bm
    now = now or datetime.datetime.now(datetime.timezone.utc)
    first = bm.week_start(now).date()
    return [(first + datetime.timedelta(days=n)).strftime("%Y%m%d") for n in range(7)]


def _fbs_events(path, default_failed):
    """S-3b.3: every FBS game of the board's week. The default college scoreboard is ESPN's
    default group (16 games on 19 October 2026, where the Saturday alone holds 44), so the board,
    the game pages and the top-forty programs were a third of the slate. The FBS group is asked
    for each day, the way where_to_watch.py asks for it: a range in dates= answers 400, so each
    day is its own read. A day that fails is skipped and named; when the default read AND every
    day failed there is nothing to show and the league raises, as it did, so the file is not
    written as an empty slate."""
    out, failed = [], 0
    days = _board_days()
    for day in days:
        try:
            d = common.read_once(BASE.format(path=path) + f"?groups={FBS_GROUP}&limit={FBS_LIMIT}&dates={day}", _get)
        except Exception as e:
            failed += 1
            print(f"scoreboard: CFB {day} unavailable ({type(e).__name__})")
            continue
        out.extend(d.get("events") or [])
    if default_failed and failed == len(days):
        raise OSError("scoreboard: every college read failed")
    return out


def _ufl_events(path, now=None):
    """The UFL's games of the board's week and the next one. Its feed answers a month at a time, and its
    default slate is last June's title game for nine months of the year, so the month reads are the read.
    A month that fails is skipped; both failing is the league failing."""
    from zoneinfo import ZoneInfo
    import build_manifest as bm
    now = now or datetime.datetime.now(datetime.timezone.utc)
    ws = bm.week_start(now)
    we = ws + datetime.timedelta(days=14)
    et = ZoneInfo("America/New_York")
    months = sorted({t.astimezone(et).strftime("%Y%m") for t in (ws, we)})
    out, seen, bad = [], set(), None
    for m in months:
        try:
            evs = common.read_once(BASE.format(path=path) + f"?dates={m}", _get).get("events") or []
        except Exception as e:
            bad = e
            print(f"scoreboard: UFL {m} unavailable ({type(e).__name__})")
            continue
        for e in evs:
            k = _kick({"start_utc": e.get("date")})
            if e.get("id") not in seen and k and ws <= k < we:
                seen.add(e.get("id"))
                out.append(e)
    if bad and not out:
        raise bad
    return out


def _events(name, path):
    """The league's default slate, plus for the NFL each of the next seven days and for college
    football every FBS game of the board's week (_fbs_events).

    13 OCTOBER 2026: THE DEFAULT SLATE IS NOT THE WEEK. At noon on Tuesday the feed's default
    NFL scoreboard still served week 5 (Oct 8 to 13), so Thursday night's Seahawks at Broncos
    was in Where to Watch, which asks by day, and missing from the board, which asked once.
    A range in dates= answers 400, so each day is its own read, as where_to_watch does. A day
    that fails is skipped and the default slate stands; a game seen twice is kept once."""
    if name == "CFB":
        try:
            out = list((_get(BASE.format(path=path)).get("events")) or [])
            default_failed = False
        except Exception as e:
            out, default_failed = [], True
            print(f"scoreboard: CFB default slate unavailable ({type(e).__name__})")
        seen = {e.get("id") for e in out}
        for e in _fbs_events(path, default_failed):
            if e.get("id") not in seen:
                seen.add(e.get("id"))
                out.append(e)
        return out
    if name == "UFL":
        return _ufl_events(path)
    out = list((_get(BASE.format(path=path)).get("events")) or [])
    seen = {e.get("id") for e in out}
    for day in _week_days():
        try:
            d = _get(BASE.format(path=path) + f"?dates={day}")
        except Exception as e:
            print(f"scoreboard: NFL {day} unavailable ({type(e).__name__})")
            continue
        for e in d.get("events") or []:
            if e.get("id") not in seen:
                seen.add(e.get("id"))
                out.append(e)
    return out


def _occasion(comp):
    """The name the feed gives the occasion: the first of the game's notes typed "event", "" when
    there is none. Other note types are the feed's own housekeeping and are not read."""
    for n in comp.get("notes") or []:
        if n.get("type") == "event" and (n.get("headline") or "").strip():
            return n["headline"].strip()
    return ""


def _league(name, path, colorkey, cmap):
    return _games(_events(name, path), name, colorkey, cmap)


def _games(events, name, colorkey, cmap):
    """The feed's events as this file's game records."""
    games = []
    for ev in events:
        comp = (ev.get("competitions") or [{}])[0]
        st = (ev.get("status") or {})
        t = st.get("type") or {}
        sides = {}
        for c in comp.get("competitors") or []:
            team = c.get("team") or {}
            ab = team.get("abbreviation") or team.get("shortDisplayName") or ""
            rec = ""
            for r in c.get("records") or []:
                if r.get("type") == "total":
                    rec = r.get("summary") or ""
                    break
            # CFB-1: THE POLL RANK RIDES WITH THE GAME. curatedRank is the rank the
            # feed had for this team at this kickoff, which is the one a card should
            # print: a game played in week 3 is not relabelled when the week 4 poll
            # lands. The feed says 99 for unranked, so anything outside the top 25 is
            # dropped here rather than being printed as a rank of 99.
            cr = (c.get("curatedRank") or {}).get("current")
            rank = cr if isinstance(cr, int) and 1 <= cr <= 25 else None
            sides[c.get("homeAway")] = {
                "abbr": ab,
                # N-1: THE FULL NAME, from the feed's own displayName, which carries it
                # for every league this desk follows: "New York Giants", "Florida State
                # Seminoles", "Liverpool", "Athletics". The site printed the location
                # alone on pro cards, so "Los Angeles 14" sat over "Los Angeles 26" in
                # one column on a Sunday and neither said which Los Angeles.
                "full": team.get("displayName") or "",
                "name": team.get("shortDisplayName") or team.get("name") or ab,
                # CFB-1: the school in full, for the leagues whose cards print it.
                # `location` is the school ("Ohio State"), `name` is the mascot
                # ("Buckeyes"); the pair is what standings.py already learned not to
                # concatenate. No location in the feed, no school: the card falls back
                # to the short name rather than inventing one.
                "school": team.get("location") or "",
                # CFB-2: THE MASCOT, SEPARATELY. `name` is the mascot in every league
                # ("Hurricanes", "Dolphins", "Scarlet Knights"); `shortDisplayName`,
                # which the line above prefers, is the mascot in the pro leagues but
                # the school again in college ("Rutgers"). Kept as its own field so a
                # card can say which Miami it means without the pairs being concatenated
                # at the source, which is the mistake standings.py already learned.
                "mascot": team.get("name") or "",
                "rank": rank,
                "score": c.get("score"),
                "record": rec,
                # C-2: the periods, as the feed displays them. A quarter in football, an
                # inning in baseball, a period in hockey: the desk does not name them
                # here, it carries them in order and lets the league's own count say
                # what they are. displayValue and not value, because value is a float
                # and 0.0 is not how a scoreboard writes nothing.
                "periods": [str(x.get("displayValue") or "")
                            for x in (c.get("linescores") or [])],
                "id": str(team.get("id") or ""),
                "color": ((cmap.get(colorkey) or {}).get(ab) or {}).get("color", ""),
                # S-2c (Jack, 14 October): the feed's alternate colour, for the game page's
                # field when both teams' primaries are one family (Denver and Seattle, navy).
                "alt_color": ("#" + team["alternateColor"]) if re.fullmatch(
                    r"[0-9a-fA-F]{6}", team.get("alternateColor") or "") else "",
            }
        sit = comp.get("situation") or {}
        games.append({
            "id": str(ev.get("id") or ""),
            "league": name,
            "state": t.get("state") or "",
            "completed": bool(t.get("completed")),
            "status_short": t.get("shortDetail") or "",
            "detail": st.get("displayClock") or "",
            "period": st.get("period"),
            "start_utc": ev.get("date") or "",
            "network": _net(comp),
            # 15 December 2026: THE OCCASION. The feed names every bowl and every playoff round here
            # ("College Football Playoff First Round Game", "AFC Wild Card Playoffs"); the desk read
            # past it, so in the week of the playoff's first round no card said which games those
            # were. big_games.label is the only reader of it. An ordinary game has none.
            "note": _occasion(comp),
            "home": sides.get("home") or {}, "away": sides.get("away") or {},
            "leaders": _leaders(comp),
            "situation": (sit.get("downDistanceText") or "") if sit else "",
            "possession": (sit.get("possession") or "") if sit else "",
            # B-2: the three facts a live football card is missing, all of them already
            # in the situation object the down-and-distance line came from. Timeouts are
            # carried as they are given, INCLUDING zero, which is a fact a reader wants
            # ("no timeouts left") and not an absence; None means the feed said nothing.
            "red_zone": bool(sit.get("isRedZone")) if sit else False,
            "to_home": sit.get("homeTimeouts") if sit else None,
            "to_away": sit.get("awayTimeouts") if sit else None,
            "progress": _progress(ev, comp, name),
            "venue_indoor": (comp.get("venue") or {}).get("indoor"),
            # H-11: the venue's name comes from the FEED. It used to come from our own
            # venues.json, which still called Houston's stadium "Reliant" eleven years
            # after it was renamed NRG. A table of ours goes stale silently; the feed
            # does not. A game the feed does not name gets no venue line.
            "venue": (comp.get("venue") or {}).get("fullName") or "",
            # S-2b item 0: the conditions intake matches the game to a stadium row. The id
            # and the address are the feed's own; the country says whether NWS covers it.
            "venue_id": str((comp.get("venue") or {}).get("id") or ""),
            "venue_city": ((comp.get("venue") or {}).get("address") or {}).get("city") or "",
            "venue_state": ((comp.get("venue") or {}).get("address") or {}).get("state") or "",
            "venue_country": ((comp.get("venue") or {}).get("address") or {}).get("country") or "",
            "line": _line(comp),
        })
    if name == "UFL":
        import ufl
        ufl.correct(games)            # theufl.com's published day, time and channel win over the feed's
        for g in games:
            g["line"] = None          # Jack's ruling: no line on a UFL game, should the feed ever carry one
    return games


def last_reading(paths=None):
    """The newest reading on disk by its own fetched_at: the committed snapshot or the re-read's
    copy beside the live parts. {} when neither can be read."""
    best = {}
    for p in (paths or (OUT, LIVE)):
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
        except Exception:
            continue
        if str(d.get("fetched_at") or "") > str(best.get("fetched_at") or ""):
            best = d
    return best


# ---- football all year: the weeks with no game (Jack, December 16, 2026) ---------------------------
# In season the reads above always hold a game inside seven days and nothing here runs. When they hold
# none, the reading says two more things: when football is next played, and what was played last.
MONTH_LEAGUES = ("NFL", "UFL")      # leagues whose feed answers dates=YYYYMM (read December 23, 2026; college ignores it)
LOOK_MONTHS = 8               # this month and seven more: February reaches the preseason
AHEAD_HOURS = 72              # an older answer stands in this long for a look that failed
OLD_DAYS = 45                 # a final older than this is another season's, unless it is the last one played


def _month(d, n):
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    return f"{y}{m + 1:02d}"


def _look_ahead(now, cmap):
    """{"read_at", "ok", "games"}: the football week that holds the next game, read past the days the
    leagues above were asked for. `ok` is true only when every read answered, because an empty look is
    what opens the off-season block and a failed one must not."""
    import offseason as _off
    from zoneinfo import ZoneInfo
    today = now.astimezone(ZoneInfo("America/New_York")).date()
    ok, found = True, []
    for name, path, ck in LEAGUES:
        got = []
        if name in MONTH_LEAGUES:
            asks = [f"?dates={_month(today, n)}" for n in range(LOOK_MONTHS)]
        else:
            asks = [f"?groups={FBS_GROUP}&limit={FBS_LIMIT}&dates={(today + datetime.timedelta(days=n)).strftime('%Y%m%d')}"
                    for n in range(_off.DAYS + 1)]
        for q in asks:
            try:
                evs = common.read_once(BASE.format(path=path) + q, _get).get("events") or []
            except Exception as e:
                ok = False
                print(f"scoreboard: the look ahead at {name} {q} failed ({type(e).__name__})")
                continue
            got += [g for g in _games(evs, name, ck, cmap)
                    if (_kick(g) or now) > now and g["state"] == "pre" and not _off.off(g)]
            if got and name in MONTH_LEAGUES:
                break
        found += got
    if found:
        import build_manifest as bm
        ws = bm.week_start(min(_kick(g) for g in found))
        found = [g for g in found if _kick(g) < ws + datetime.timedelta(days=7)]
        found = list({g["id"]: g for g in found}.values())
    return {"read_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "ok": ok, "games": found}


def settle(payload, prev, now, look):
    """Make the reading whole for the weeks with no game, in place. `look` is _look_ahead (the canary
    hands in its own).

      ahead    set only when nothing is left to play within offseason.DAYS days. A look that failed
               falls back to the last one that answered, for AHEAD_HOURS.
      finals   the last week played stays in the reading after the feed has stopped returning it, from
               the reading before; finals of an earlier week leave. In season only finals more than
               OLD_DAYS old leave (a league's own off-season returns its last game all year)."""
    import build_manifest as bm
    import cadence
    import offseason as _off
    day = cadence.slate_day(now)
    leagues = payload["leagues"]
    done = [g for L in leagues + list((prev or {}).get("leagues") or [])
            if L.get("league") in cadence.LEAGUES for g in L.get("games") or []
            if _off.played(g) and not _off.off(g) and _kick(g)]
    last = bm.week_start(max(_kick(g) for g in done)) if done else None
    quiet = not any((_off.day_of(g) - day).days <= _off.DAYS for g in _off.upcoming(payload, day))
    floor = now - datetime.timedelta(days=OLD_DAYS)
    if last:
        floor = last if quiet else min(floor, last)
    if quiet:
        got = look(now)
        if not got["ok"]:
            old = (prev or {}).get("ahead") or {}
            t = bm._utc(old.get("read_at"))
            if old.get("ok") and t and now - t <= datetime.timedelta(hours=AHEAD_HOURS):
                got = old
        payload["ahead"] = got
        have = {L["league"]: L for L in leagues}
        for g in done:
            L = have.get(g["league"])
            if L is None:
                L = have[g["league"]] = {"league": g["league"], "games": []}
                leagues.append(L)
            if _kick(g) >= last and str(g["id"]) not in {str(x["id"]) for x in L["games"]}:
                L["games"].append(g)
    for L in leagues:
        L["games"] = [g for g in L["games"] if not (_off.played(g) and _kick(g) and _kick(g) < floor)]
    payload["leagues"] = [L for L in leagues if L["games"]]
    return payload


def refresh(check=False):
    """Fetch every league. `check` fetches without writing the committed file (the gate's retry,
    W-45). Returns the payload, or None when every league failed."""
    cmap = _colors()
    out, failed = [], []
    for name, path, ck in LEAGUES:
        try:
            g = _league(name, path, ck, cmap)
            if g:
                out.append({"league": name, "games": g})
        except Exception as e:
            failed.append(f"{name} ({type(e).__name__})")
    if not out and failed:
        print("scoreboard: every league failed; committed file left alone")
        return None
    now = datetime.datetime.now(datetime.timezone.utc)
    payload = {"fetched_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "leagues": out, "failed": failed}
    # S-60: the time this desk first read each game as final, carried from the last snapshot, so a
    # final card says "Final as of 3:08 PM ET" and the Final tab runs newest first. It is the
    # desk's read, never the league's end time, and the card says "as of".
    # S-DONE: the last reading is the newer of the committed file and the re-read's copy
    # (site/data/live/scoreboard.json, written every few minutes through a game window). Read
    # against the committed file alone, which changes only when a build is due, a final was seen
    # for the first time again on every tick and its "as of" moved with the clock.
    _prev = last_reading()
    settle(payload, _prev, now, lambda t: _look_ahead(t, cmap))
    import s60
    s60.stamp_finals(payload, _prev, payload["fetched_at"])
    if check:
        return payload
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=1)
    n = sum(len(x["games"]) for x in out)
    print(f"scoreboard: {len(out)} league(s), {n} game(s)"
          + (f"; failed: {', '.join(failed)}" if failed else ""))
    return payload


def load():
    try:
        d = json.load(open(OUT, encoding="utf-8"))
        t = datetime.datetime.strptime(d["fetched_at"], "%Y-%m-%dT%H:%M:%SZ") \
            .replace(tzinfo=datetime.timezone.utc)
    except Exception:
        return None
    age = (datetime.datetime.now(datetime.timezone.utc) - t).total_seconds() / 3600
    d["age_hours"] = round(age, 1)
    # H-7 / L-4: A STALE SNAPSHOT IS RENDERED, MARKED. This used to return None past
    # STALE_HOURS, which withdrew the whole band and dropped the homepage onto the old
    # scores strip. L-4 is the opposite rule: stale data renders with its own stamp and
    # a stale mark, and nothing on the page shows a number the source did not send. A
    # reader who arrives at 7:57 AM to a band that says "Updated 7:57 AM ET · stale"
    # knows exactly what they have; one who arrives to a different component does not.
    d["stale"] = age > STALE_HOURS
    if d["stale"]:
        print(f"scoreboard: file is {age:.0f}h old, past {STALE_HOURS}h; "
              f"band renders marked stale")
    return honest(d)


# N-1 (21 November 2026): A CARD NEVER DRAWS AN OLD READING AS CURRENT. At 3:43 PM ET the reading
# of 20:43 UTC carried LSU at Tennessee as "pre" thirteen minutes after kickoff, so the Scoreboard
# drew a kickoff card for a game in play, and BYU at Kansas as "2OT" with a "0:00" clock, so its
# card printed neither a clock nor a final. The house rule for a reading past its window: shown
# with its age, never lit as current. Applied once here, so every card reads the same game.
def _kick(g):
    try:
        return datetime.datetime.fromisoformat(str(g.get("start_utc") or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def _et_time(t):
    from zoneinfo import ZoneInfo
    return t.astimezone(ZoneInfo("America/New_York")).strftime("%-I:%M %p")


def honest(d, now=None):
    """Rewrite, in place, the games a reader would otherwise misread, and return `d`:
      a game past its kickoff that the reading still calls "pre" reads "No update since <reading
      time> ET, waiting for the feed", with no score and no kickoff time, never as upcoming;
      a game in overtime with no running clock reads "<2OT> as of <reading time> ET".
    The reading time is the snapshot's own fetched_at (the "Scores as of" stamp), not the build's."""
    try:
        t = datetime.datetime.strptime(d["fetched_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    except (KeyError, TypeError, ValueError):
        return d
    now = now or datetime.datetime.now(datetime.timezone.utc)
    stamp = _et_time(t)
    for L in d.get("leagues") or []:
        for g in L.get("games") or []:
            short = str(g.get("status_short") or "")
            low = short.lower()
            if any(w in low for w in ("postpon", "delay", "suspend", "canc", "tbd")):
                continue
            k = _kick(g)
            if g.get("state") == "pre" and k and k <= now:
                g["state"] = "in"
                g["feed_lag"] = True
                g["status_short"] = f"No update since {stamp} ET, waiting for the feed"
                g["detail"] = ""
                g["progress"] = None
                for side in ("away", "home"):
                    if isinstance(g.get(side), dict):
                        g[side]["score"] = ""
            elif (g.get("state") == "in" and "OT" in short.upper()
                  and str(g.get("detail") or "").strip() in ("", "0:00") and " as of " not in short):
                g["status_short"] = f"{short} as of {stamp} ET"
    return d


def main():
    d = load() if "--report" in sys.argv else refresh()
    if not d:
        return 0
    for L in d["leagues"]:
        states = {}
        for g in L["games"]:
            states[g["state"]] = states.get(g["state"], 0) + 1
        print(f"  {L['league']:8} {len(L['games']):3} games {states}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
