#!/usr/bin/env python3
"""ufl.py: the spring league on the board (Jack's ruling of December 16, 2026, part 2).

The games come from the feed the site already reads, as football/ufl (scoreboard.py). This holds the
three things that feed does not:

  the league's own dates   data/ufl-schedule.json. Where theufl.com publishes another day, time or channel
                           for a game, its row wins over the feed's (correct). Each row names its page and
                           the day it was read.
  the stadiums             data/ufl-stadiums.json. The conditions Worker's table holds NFL and college
                           stadiums only (read December 23, 2026: one of the UFL's nine 2026 venues is in it).
  the forecast             forecast(): the National Weather Service's own hourly forecast at the stadium, in the
                           Worker's answer shape and at its thresholds, so every page reads one kind of entry.

A game always ranks under any NFL or college game (junior, used by big_games, s60 and Where to Watch).
No line, no team page and no fantasy: the feed carries no line and none is printed.
"""

import datetime
import json
import os
import re
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
STADIUMS = os.path.join(HERE, "data", "ufl-stadiums.json")
SCHEDULE = os.path.join(HERE, "data", "ufl-schedule.json")
ET = ZoneInfo("America/New_York")
UTC = datetime.timezone.utc
NWS = "https://api.weather.gov"
UA = "GoCheckMySports build (desk@gocheckmysports.com)"
TIMEOUT = 15
SAME_GAME_DAYS = 3        # a published date this close to the feed's is the same game
RANGE_HOURS = 156         # the hourly forecast's length, and so the Worker's: when a kickoff comes into range
WIND, RAIN, COLD, HOT = 15, 40, 32, 90      # the conditions Worker's own thresholds (read December 23, 2026)


def junior(g):
    """1 for a UFL game, 0 for any other: the first term of every order that could mix them."""
    return 1 if (g or {}).get("league") == "UFL" else 0


def _rows(path, key):
    try:
        with open(path, encoding="utf-8") as f:
            return [r for r in json.load(f).get(key) or [] if isinstance(r, dict)]
    except (OSError, ValueError, AttributeError):
        return []


def stadiums():
    return _rows(STADIUMS, "rows")


def _utc(iso):
    try:
        d = datetime.datetime.fromisoformat(str(iso or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


# ---- the league's own dates --------------------------------------------------------------------------

def _is(side, name):
    """A row names a team by its place ("Louisville"), as the feed's location does."""
    return bool(name) and str((side or {}).get("school") or "").strip().lower() == str(name).strip().lower()


def correct(games, rows=None):
    """The league's published day, time and channel over the feed's, in place. A row names the home team
    (and the visitor when the page did); the game is that team's home game within SAME_GAME_DAYS of the
    row's day. A game that has started keeps the feed's record."""
    for r in _rows(SCHEDULE, "games") if rows is None else rows:
        try:
            day = datetime.date.fromisoformat(str(r.get("day")))
            hh, mm = str(r.get("time_et")).split(":")
            when = datetime.datetime(day.year, day.month, day.day, int(hh), int(mm), tzinfo=ET)
        except (ValueError, TypeError):
            continue
        near = [(abs(k - when), g) for g in games for k in [_utc(g.get("start_utc"))]
                if k and g.get("state") == "pre" and _is(g.get("home"), r.get("home"))
                and (not r.get("away") or _is(g.get("away"), r["away"]))
                and abs((k.astimezone(ET).date() - day).days) <= SAME_GAME_DAYS]
        if not near:
            continue
        g = min(near, key=lambda x: x[0])[1]
        g["start_utc"] = when.astimezone(UTC).strftime("%Y-%m-%dT%H:%MZ")
        if r.get("channel"):
            g["network"] = r["channel"]
    return games


# ---- the forecast at the stadium ---------------------------------------------------------------------

def match(game, rows=None):
    """The stadium row: the feed's venue id, else the venue's exact name in its own city."""
    rows = stadiums() if rows is None else rows
    vid = str(game.get("venue_id") or "")
    for r in rows:
        if vid and str(r.get("espn_venue_id") or "") == vid:
            return r
    for r in rows:
        if game.get("venue") and r.get("name") == game["venue"] and r.get("city") == game.get("venue_city"):
            return r
    return None


def fetch(url):
    """(status, json or None). Never raises."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/geo+json"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, None
    except Exception:                                         # noqa: BLE001
        return 0, None


def _read(get, url):
    for _n in range(2):                                       # the service answers 500 now and then; once more
        code, d = get(url)
        if code == 200 and d:
            return d.get("properties") or d
    return None


def _mph(text):
    n = [int(x) for x in re.findall(r"\d+", str(text or ""))]
    return max(n) if n else None


def _grid(prop, t):
    """A gridpoint series' value at `t`, or None. A series is [{"validTime": "<start>/PT3H", "value"}]."""
    for v in (prop or {}).get("values") or []:
        m = re.fullmatch(r"([^/]+)/P(?:(\d+)D)?(?:T(?:(\d+)H)?)?", str(v.get("validTime") or ""))
        s = _utc(m.group(1)) if m else None
        if s and s <= t < s + datetime.timedelta(days=int(m.group(2) or 0), hours=int(m.group(3) or 0)):
            return v.get("value")
    return None


def _f(c):
    return None if c is None else round(c * 9 / 5 + 32)


COMPASS = {"N": 0, "NNE": 22, "NE": 45, "ENE": 67, "E": 90, "ESE": 112, "SE": 135, "SSE": 157, "S": 180,
           "SSW": 202, "SW": 225, "WSW": 247, "W": 270, "WNW": 292, "NW": 315, "NNW": 337}


def _hour(p, grid):
    t = _utc(p.get("startTime"))
    temp = p.get("temperature")
    if temp is not None and p.get("temperatureUnit") == "C":
        temp = _f(temp)
    feels = kind = None
    for name, words in (("windChill", "wind chill"), ("heatIndex", "heat index")):
        v = _f(_grid(grid.get(name), t))
        if v is not None and feels is None:
            feels, kind = v, words
    gust = _grid(grid.get("windGust"), t)
    sky = p.get("shortForecast") or ""
    low = sky.lower()
    return {"start": p.get("startTime"), "end": p.get("endTime"), "temp_f": temp, "feels_like_f": feels,
            "feels_like_kind": kind, "wind_mph": _mph(p.get("windSpeed")),
            "gust_mph": None if gust is None else round(gust * 0.621371),
            "wind_dir": p.get("windDirection") or None, "wind_from_deg": COMPASS.get(p.get("windDirection") or ""),
            "pop_pct": (p.get("probabilityOfPrecipitation") or {}).get("value"),
            "precip_type": "snow" if "snow" in low else "rain" if re.search(r"rain|shower|thunder|drizzle", low) else None,
            "sky": sky or None, "is_daytime": p.get("isDaytime")}


def _wind(h):
    if h.get("wind_mph") is None:
        return {"text": None}
    if h["wind_mph"] == 0:
        return {"text": "calm", "relative": False}
    s = f'{h["wind_mph"]} mph' + (f' from the {h["wind_dir"]}' if h.get("wind_dir") else "")
    if h.get("gust_mph") and h["gust_mph"] > h["wind_mph"]:
        s += f', gusting {h["gust_mph"]}'
    deg = h.get("wind_from_deg")
    return {"text": s, "relative": False, "angle_deg": None, "along_mph": None, "across_mph": None, "arrow_field_deg": None,
            "arrow_true_deg": None if deg is None else (deg + 180) % 360}


def _flags(hours, alerts):
    def top(k, fn):
        v = [h[k] for h in hours if h.get(k) is not None]
        return fn(v) if v else None
    feel = [h["feels_like_f"] if h.get("feels_like_f") is not None else h.get("temp_f") for h in hours]
    feel = [x for x in feel if x is not None]
    wind, pop = top("wind_mph", max), top("pop_pct", max)
    lo, hi = (min(feel), max(feel)) if feel else (None, None)
    out = {"wind": {"on": wind is not None and wind >= WIND, "threshold_mph": WIND, "max_mph": wind},
           "precip": {"on": pop is not None and pop >= RAIN, "threshold_pct": RAIN, "max_pct": pop},
           "feels": {"on": lo is not None and (lo < COLD or hi > HOT), "below_f": COLD, "above_f": HOT, "min_f": lo, "max_f": hi},
           "alert": {"on": None if alerts is None else bool(alerts), "count": None if alerts is None else len(alerts)}}
    out["any"] = any(v["on"] for v in out.values())
    return out


def forecast(row, kick_iso, now=None, get=fetch):
    """(status, answer) in the conditions Worker's /game shape for a stadium row and a kickoff."""
    now = now or datetime.datetime.now(UTC)
    if row.get("roof") == "indoor":
        return 200, {"roof": "indoor"}
    k = _utc(kick_iso)
    if row.get("lat") is None or row.get("lon") is None or not k:
        return 503, {"error": "no_coordinates"}
    if k + datetime.timedelta(hours=4) < now:
        return 200, {"roof": row.get("roof"), "in_range": False, "in_range_from": None, "reason": "the game is over"}
    opens = k - datetime.timedelta(hours=RANGE_HOURS)
    far = {"roof": row.get("roof"), "in_range": False, "in_range_from": opens.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "reason": "the kickoff is past the hourly forecast"}
    if now < opens:
        return 200, far
    here = f'{NWS}/points/{row["lat"]:.4f},{row["lon"]:.4f}'
    pt = _read(get, here)
    hourly = _read(get, pt["forecastHourly"]) if (pt or {}).get("forecastHourly") else None
    if not hourly:
        return 502, {"error": "nws_unavailable"}
    grid = (_read(get, pt["forecastGridData"]) if pt.get("forecastGridData") else None) or {}
    w0, end = k - datetime.timedelta(hours=1), k + datetime.timedelta(minutes=210)
    w1 = end + datetime.timedelta(hours=1)
    ps = [(s, e, p) for p in hourly.get("periods") or [] for s, e in [(_utc(p.get("startTime")), _utc(p.get("endTime")))] if s and e]
    at = next((p for s, e, p in ps if s <= k < e), None)
    if at is None:
        return (200, far) if ps and k >= max(e for _s, e, _p in ps) else (502, {"error": "nws_no_hour"})
    hours = [_hour(p, grid) for s, e, p in ps if e > w0 and s < w1]
    kh = _hour(at, grid)
    al = _read(get, f'{NWS}/alerts/active?point={row["lat"]:.4f},{row["lon"]:.4f}')
    alerts = None if al is None else [
        {"event": a.get("event"), "headline": a.get("headline"), "severity": a.get("severity"), "sender_name": a.get("senderName"),
         "onset": a.get("onset"), "expires": a.get("expires"), "ends": a.get("ends")}
        for a in ((f.get("properties") or {}) for f in al.get("features") or [])]
    iso = lambda t: t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")      # noqa: E731
    et = lambda t: t.astimezone(ET).strftime("%a, %b %-d, %-I:%M %p ET")   # noqa: E731
    made = _utc(hourly.get("generatedAt")) or now
    return 200, {"roof": row.get("roof"), "in_range": True,
                 "window": {"kickoff": iso(k), "kickoff_et": et(k), "from": iso(w0), "expected_end": iso(end), "to": iso(w1),
                            "game_minutes": 210, "complete": bool(ps) and max(e for _s, e, _p in ps) >= w1},
                 "hours": hours, "kickoff_hour": dict(kh, wind=_wind(kh)), "flags": _flags(hours, alerts),
                 "alerts": alerts, "alerts_status": "ok" if alerts is not None else "error", "stale": False,
                 "nws": {"generated_at": iso(made), "generated_et": et(made), "read_at": iso(now), "stale": False},
                 "worker_at": {"utc": iso(now)},
                 "credit": {"text": "National Weather Service, " + made.astimezone(ET).strftime("%-I:%M %p") + " ET", "url": ""}}
