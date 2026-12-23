#!/usr/bin/env python3
"""offseason.py: football all year (Jack's ruling of December 16, 2026).

What the home, Scores and Where to Watch show in the weeks with no football. Pure functions: the
build and the canary hand them the scoreboard's reading, the dates file and a day.

THE SWITCH READS THE SCHEDULE. mode(sb, now) answers one of three words from the games the feed
returned, never from a date written in code:

  games   a football game is on the slate's day, or one not yet played is within DAYS days of it:
          the board leads, as it does all season
  super   the NFL's next game is the Super Bowl (so both conference title games are final), or
          the Super Bowl is on the slate's day: it leads until it is final, and through that night
  next    neither: the home opens on "Next in football"

`next` needs proof. The scoreboard's reading carries `ahead` (scoreboard._look_ahead) only when it
found nothing to play within DAYS days, looked past them, and every one of those reads answered.
With no such answer the switch stays off: a feed that failed is never read as a season that ended.

THE DATES are data/offseason-<year>.json, hand-kept, each row with its page and the day it was read. A
row leaves the morning after its last day (the slate's day, which turns at 4 AM ET). A row with no
date reads "date not set" and is dropped after its `out` day. A missing or broken file costs the
block and nothing else.
"""

import datetime
import glob
import json
import os
import re
from zoneinfo import ZoneInfo

import build_manifest as _bm
import cadence as _cad

HERE = os.path.dirname(os.path.abspath(__file__))
ET = ZoneInfo("America/New_York")
DAYS = 7              # a game this many days off or fewer turns the block off
MOST = 6              # tiles in the block
REREAD_DAYS = 45      # a row read longer ago than this is named in the build's log
NOT_SET = "date not set"
OFF = ("postpon", "cancel")


def kick(g):
    return _bm._utc((g or {}).get("start_utc"))


def day_of(g):
    k = kick(g)
    return k.astimezone(ET).date() if k else None


def off(g):
    return any(w in str((g or {}).get("status_short") or "").lower() for w in OFF)


def played(g):
    return (g or {}).get("state") == "post" or bool((g or {}).get("completed"))


def ahead(sb):
    """The games the scoreboard found past its own days: the next football week's."""
    return list(((sb or {}).get("ahead") or {}).get("games") or [])


def games(sb):
    """Every board-league game of the reading with a kickoff, the far ones included, once each."""
    out, seen = [], set()
    rows = [g for L in (sb or {}).get("leagues") or [] if L.get("league") in _cad.LEAGUES
            for g in L.get("games") or []]
    for g in rows + [g for g in ahead(sb) if g.get("league") in _cad.LEAGUES]:
        if str(g.get("id")) in seen or not kick(g):
            continue
        seen.add(str(g.get("id")))
        out.append(g)
    out.sort(key=lambda g: (kick(g), str(g.get("id"))))
    return out


def upcoming(sb, day):
    """The games still to be played on `day` or later, soonest first."""
    return [g for g in games(sb) if not off(g) and not played(g) and day_of(g) >= day]


def is_super(g):
    return bool(re.match(r"(?i)super bowl\b", str((g or {}).get("note") or "").strip()))


def _exhibition(g):
    """The Pro Bowl sits between the title games and the Super Bowl and stands in for neither."""
    return "pro bowl" in str((g or {}).get("note") or "").lower()


def super_game(sb, day):
    """The Super Bowl while it leads: the NFL's next game, or the game of the slate's own day."""
    todays = [g for g in games(sb) if is_super(g) and not off(g) and day_of(g) == day]
    if todays:
        return todays[0]
    nfl = [g for g in upcoming(sb, day) if g.get("league") == "NFL" and not _exhibition(g)]
    return nfl[0] if nfl and is_super(nfl[0]) else None


def mode(sb, now):
    day = _cad.slate_day(now)
    if super_game(sb, day):
        return "super"
    if any(day_of(g) == day and not off(g) for g in games(sb)):
        return "games"
    if any((day_of(g) - day).days <= DAYS for g in upcoming(sb, day)):
        return "games"
    return "next" if ((sb or {}).get("ahead") or {}).get("ok") else "games"


def board_start(now, sb):
    """The Tuesday 6:00 AM ET the board's week starts on. This week's, unless it holds no football
    and the next game is known and leads (within DAYS days, or the Super Bowl): then that game's
    week, so a home that is not on the block never opens on an empty board."""
    ws = _bm.week_start(now)
    we = ws + datetime.timedelta(days=7)
    if any(ws <= kick(g) < we for g in games(sb)):
        return ws
    if mode(sb, now) == "next":
        return ws
    nxt = [g for g in upcoming(sb, _cad.slate_day(now)) if not _exhibition(g)]
    lead = super_game(sb, _cad.slate_day(now)) or (nxt[0] if nxt else None)
    if not lead or not (is_super(lead) or (day_of(lead) - _cad.slate_day(now)).days <= DAYS):
        return ws
    return _bm.week_start(kick(lead))


# ---- the dates file -------------------------------------------------------------------------------

def _date(s):
    try:
        return datetime.date.fromisoformat(str(s))
    except ValueError:
        return None


def load(root=None):
    """The newest data/offseason-<year>.json, or None. Never raises: the page stands without it."""
    try:
        paths = sorted(glob.glob(os.path.join(root or os.path.join(HERE, "data"), "offseason-[0-9][0-9][0-9][0-9].json")))
        if not paths:
            return None
        with open(paths[-1], encoding="utf-8") as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) and isinstance(doc.get("events"), list) else None
    except (OSError, ValueError):
        return None


def rows(doc, day):
    """The rows still ahead on `day`: those with a date in date order, then those without, in the
    file's order. A row that is not whole (no name, no source) is not shown."""
    dated, undated = [], []
    for e in (doc or {}).get("events") or []:
        if not isinstance(e, dict) or not e.get("name") or not str(e.get("source") or "").startswith("https://"):
            continue
        d = _date(e.get("day"))
        if d:
            if (_date(e.get("end")) or d) >= day:
                dated.append((d, str(e.get("time_et") or "99"), dict(e, _day=d, _end=_date(e.get("end")))))
        elif not (_date(e.get("out")) and _date(e["out"]) < day):
            undated.append(dict(e, _day=None, _end=None))
    dated.sort(key=lambda r: r[:2])
    return [r[2] for r in dated] + undated


def stale_rows(doc, day):
    """The rows on file whose page was last read more than REREAD_DAYS ago, for the build's log."""
    return [e.get("name") for e in rows(doc, day)
            if not _date(e.get("read")) or (day - _date(e["read"])).days > REREAD_DAYS]


def clock(hhmm):
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(hhmm or ""))
    if not m:
        return ""
    return datetime.time(int(m.group(1)), int(m.group(2))).strftime("%-I:%M %p")


def _game_row(g):
    """A feed game as a row beside the file's: the season's next kickoff."""
    import big_games as _big
    a, h = g.get("away") or {}, g.get("home") or {}
    k = kick(g).astimezone(ET)
    teams = f'{a.get("abbr") or ""} at {h.get("abbr") or ""}'
    lab = _big.label(g)
    return {"id": f'game-{g.get("id")}', "name": lab or teams, "place": teams if lab else g.get("league") or "",
            "time_et": k.strftime("%H:%M"), "channel": g.get("network") or None, "game": True,
            "gid": str(g.get("id")), "_day": k.date(), "_end": None}


def block(doc, sb, day, most=MOST):
    """The block's rows: the file's, with the feed's next game in its place by date once the feed has
    one past the file's own next game day. [] with no file (Jack: the page stands without it)."""
    if not doc:
        return []
    out = rows(doc, day)
    nxt = upcoming(sb, day)
    if nxt:
        g = _game_row(nxt[0])
        if not any(e.get("game") and e["_day"] == g["_day"] for e in out):
            n = sum(1 for e in out if e["_day"] and e["_day"] <= g["_day"])
            out.insert(n, g)
    return out[:most]


def next_game(doc, sb, day):
    """The next day football is played, as a row: the feed's game or the file's, whichever is sooner. None
    when neither has a date."""
    nxt = upcoming(sb, day)
    cand = [_game_row(nxt[0])] if nxt else []
    cand += [e for e in rows(doc, day) if e.get("game") and e["_day"]]
    return min(cand, key=lambda e: (e["_day"], str(e.get("time_et") or "99"))) if cand else None


def next_on_tv(doc, sb, day):
    """The next football event with a published channel, as a row, or None."""
    cand = [_game_row(g) for g in upcoming(sb, day) if g.get("network")][:1]
    cand += [e for e in rows(doc, day) if e.get("channel") and e["_day"]]
    return min(cand, key=lambda e: (e["_day"], str(e.get("time_et") or "99"))) if cand else None
