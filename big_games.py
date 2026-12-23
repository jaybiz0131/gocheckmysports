#!/usr/bin/env python3
"""big_games.py: which of the week's games matter most, and the order the home draws them in.

Jack, December 15, 2026: "we prioritize the most important games towards the top and put everything
in a great order". Until then the home drew a day in kickoff order and nothing else. On the Monday
that was read, a finished game sat above the one still being played; and in the week of the College
Football Playoff's first round nothing on the page said which four games those were.

  label(g)      what the feed calls the occasion, cleaned for a reader: "College Football Playoff
                first round", "AFC wild card", "Pop-Tarts Bowl". "" for an ordinary game.
  short(g)      the same in a tile's width ("CFP first round"); with no occasion, the fact that
                makes the game big: both teams ranked, both records, or the night it is played alone.
  weight(g)     how big, as a number. Every term is a fact the feed sent: the playoff round, the poll
                ranks, the two records, and whether the game has the night to itself. There is no
                opinion in it and no line, so it can never be read as a pick.
  pick(games)   the week's biggest games, at most MOST, for the strip at the top of the home.
  day_order()   a day's games: being played first, then the next to kick off, then the finished.

The module reads games and returns games or words. It draws nothing (site_build.big_strip does) and
fetches nothing. order_canary.py holds the rules.
"""

import datetime
import re

import ufl as _ufl

try:
    from zoneinfo import ZoneInfo
    ET = ZoneInfo("America/New_York")
except Exception:                                    # no tz database: the desk's own fallback
    ET = datetime.timezone(datetime.timedelta(hours=-5))

MOST = 6            # tiles in the strip: one row on a wide screen, three on a phone
LEAST = 2           # fewer than this is not a list, so the strip is not drawn
FLOOR = 33.0        # a game under this weight fills an empty place only, up to FILL
FILL = 3
MIN_PLAYED = 4      # a record says nothing about a team until it has played this many
BOTH_GOOD = 0.6     # "both records are the reason" needs both teams at this share of wins

# the College Football Playoff's rounds, as the feed writes them, biggest first
CFP = (("national championship", 60, "CFP title game"),
       ("semifinal", 50, "CFP semifinal"),
       ("quarterfinal", 40, "CFP quarterfinal"),
       ("first round", 30, "CFP first round"))
# the NFL's: "AFC Wild Card Playoffs", "NFC Divisional Playoffs", "AFC Championship", "Super Bowl LX"
NFL = (("super bowl", 90), ("championship", 70), ("divisional", 45), ("wild card", 35))


def _note(g):
    return re.sub(r"\s+", " ", str(g.get("note") or "")).strip()


def _cfp(note):
    low = note.lower()
    if "college football playoff" not in low:
        return None
    for word, w, text in CFP:
        if word in low:
            return w, text
    return 20, "College Football Playoff"


def _nfl_round(g, note):
    if g.get("league") != "NFL":
        return None
    low = note.lower()
    for word, w in NFL:
        if word in low:
            return w, re.sub(r"(?i)\s+playoffs$", "", note)
    return None


def label(g):
    """The occasion in full, for a card. The feed's own words, less the parts that are not a name."""
    n = _note(g)
    if not n:
        return ""
    n = re.sub(r"(?i)\s+presented by .*$", "", n)                 # a sponsor's line, not the game's name
    n = re.sub(r"(?i)^(college football playoff .*round) game$", r"\1", n)
    n = re.sub(r"(?i)\s+playoffs$", "", n) if g.get("league") == "NFL" else n
    n = re.sub(r"\s+-\s+", ", ", n)                                # "FCS Championship - Semifinals"
    n = re.sub(r"(?i)^(college football playoff (?:quarterfinal|semifinal)) at the ", r"\1, ", n)
    return n


def _rank(t):
    r = (t or {}).get("rank")
    return r if isinstance(r, int) and 1 <= r <= 25 else None


def _record(t):
    """(wins, losses, ties) or None."""
    m = re.match(r"^(\d+)-(\d+)(?:-(\d+))?$", str((t or {}).get("record") or "").strip())
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)) if m else None


def _share(t):
    r = _record(t)
    n = sum(r) if r else 0
    return (r[0] + r[2] / 2.0) / n if n >= MIN_PLAYED else None


def _kick(g):
    try:
        return datetime.datetime.fromisoformat(str(g.get("start_utc") or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def night(g):
    """"Sunday night", for an NFL game that has the night to itself; "" otherwise. Sunday and Monday
    and Thursday nights are the league's own windows; a late-season Saturday night is another."""
    k = _kick(g)
    if g.get("league") != "NFL" or not k:
        return ""
    t = k.astimezone(ET)
    return f'{t.strftime("%A")} night' if t.hour >= 19 else ""


def short(g):
    """The tile's first line."""
    n = _note(g)
    c = _cfp(n)
    if c:
        return c[1]
    r = _nfl_round(g, n)
    if r:
        return r[1]
    a, h = g.get("away") or {}, g.get("home") or {}
    if g.get("league") == "CFB" and _rank(a) and _rank(h):
        return "Both ranked"
    sa, sh = _share(a), _share(h)
    if g.get("league") == "NFL" and sa is not None and sh is not None and min(sa, sh) >= BOTH_GOOD:
        return (f'Both {a.get("record")}' if a.get("record") == h.get("record")
                else f'{a.get("record")} at {h.get("record")}')
    return label(g) or night(g) or (f'{a.get("record")} at {h.get("record")}'
                                    if a.get("record") and h.get("record") else g.get("league") or "")


def weight(g):
    """How big the game is. The scale: a playoff game is over 200; two good records or two ranked
    teams land between FLOOR and 100; everything else is under FLOOR."""
    if _ufl.junior(g):
        # Jack, December 16, 2026: an NFL or college game always ranks above a UFL game. Every weight
        # below is over 0, so the spring league's scale sits under it, its own title game at the top.
        low = _note(g).lower()
        s = [x for x in (_share(g.get("away")), _share(g.get("home"))) if x is not None]
        return -100.0 + (60.0 if "united bowl" in low else 40.0 if "semifinal" in low else 0.0) + 10.0 * (
            s[0] * s[1] if len(s) == 2 else 0.25) + (2.0 if (_kick(g) and _kick(g).astimezone(ET).hour >= 19) else 0.0)
    n = _note(g)
    a, h = g.get("away") or {}, g.get("home") or {}
    ra, rh = _rank(a), _rank(h)
    c = _cfp(n)
    if c:
        return 200.0 + c[0] + (26 - min(ra or 25, rh or 25)) / 10.0
    r = _nfl_round(g, n)
    if r:
        return 200.0 + r[0]
    sa, sh = _share(a), _share(h)
    both = sa * sh if sa is not None and sh is not None else None
    if g.get("league") == "NFL":
        return 100.0 * (both if both is not None else 0.25) + (8.0 if night(g) else 0.0)
    if ra and rh:
        return 100.0 - (ra + rh)
    if ra or rh:
        return 31.0 - 0.6 * (ra or rh)
    return (12.0 if n else 4.0) + 8.0 * (both if both is not None else 0.0)


def _off(g):
    s = " ".join([str(g.get("status_short") or ""), str(g.get("detail") or "")]).lower()
    return any(w in s for w in ("postpon", "cancel"))


def _day(g):
    k = _kick(g)
    return k.astimezone(ET).date().isoformat() if k else ""


BUCKET = {"in": 0, "pre": 1, "post": 2}


def state_order(g):
    """Being played 0, to come 1, finished 2, off the board 3."""
    return 3 if _off(g) else BUCKET.get(g.get("state"), 1)


def pick(games, day, most=MOST):
    """The strip's games. `day` is the slate's day (ISO): a finished game stays through its own day
    and leaves with it. Chosen by weight; drawn being played first, then in kickoff order, then the
    finished, because the strip is read as a schedule. [] when there are fewer than LEAST."""
    can = [g for g in games if not _off(g) and (g.get("state") != "post" or _day(g) == day)]
    can.sort(key=lambda g: (-weight(g), g.get("start_utc") or "", str(g.get("id"))))
    big = [g for g in can if weight(g) >= FLOOR][:most]
    spring = all(_ufl.junior(g) for g in can)          # a UFL week is four games: all of them, or it is a list with a hole
    if len(big) < FILL:
        big = can[:4 if spring else FILL]
    if len(big) < LEAST:
        return []
    return sorted(big, key=lambda g: (_ufl.junior(g), state_order(g), g.get("start_utc") or "", -weight(g)))


def day_order(rows, urgency=None):
    """One day's (kickoff, game) pairs in the order a reader wants them: the games being played, the
    closest and latest first when `urgency` says which those are; then the next to kick off, the
    bigger first among games that start together; then the finished, the newest first."""
    live = urgency or (lambda g: ())

    def key(kg):
        k, g = kg
        b, j = state_order(g), _ufl.junior(g)          # the NFL and college first, whatever a UFL game is doing
        if b == 0:
            return (j, 0, tuple(live(g)), -weight(g), str(g.get("id")))
        if b == 1:
            return (j, 1, (k.timestamp(),), -weight(g), str(g.get("id")))
        return (j, b, (-k.timestamp(),), -weight(g), str(g.get("id")))
    return sorted(rows, key=key)


def window_order(groups, order):
    """A Sunday's kickoff windows: one with a game being played first, then those still to come,
    then the finished. Inside each, the clock's own order. `groups` is {window: [(kickoff, game)]}."""
    return sorted((w for w in order if groups.get(w)),
                  key=lambda w: (min(_ufl.junior(g) for _k, g in groups[w]),
                                 min(state_order(g) for _k, g in groups[w]), order.index(w)))
