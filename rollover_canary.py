#!/usr/bin/env python3
"""rollover_canary.py: the day rolls over honestly (S-CHECKIN item 4, Jack's ruling of November 26, 2026).

THE RULING. While a game that started on the previous ET day is still live after midnight ET, the home
and the Scores page keep showing that day as the one they open on, until the game is final; then they
roll to the new day on the next run. A West Coast or late game is never shown as yesterday while it is
on. The day label says the real date; only the slate selection holds.

THE FIXTURE. Sunday, November 29, 2026: a 1:00 PM ET game, final; the late game kicks off at 10:15 PM ET
(03:15 UTC on the 30th). Monday has its own 8:15 PM ET game. The board is read at 12:30 AM ET Monday.

What is checked, rendered here with the site's own builder on fixed clocks (no network):
  - the build: the home opens on Sunday while the late game is in play and on Monday once it is final;
    its heading prints the real date ("Sunday, Nov 29"); the manifest's date stays Monday; the home's
    re-read key is the slate's day (cadence.slate_day), so a page built before midnight takes the
    re-reads after it. /scores.html is Sunday's while the game is on and Monday's after.
  - in a browser (scripts/live-reread.mjs, fixed clock): a page built at 11:50 PM Sunday, read at
    12:30 AM, stays on Sunday when the re-read still has the game on, and moves to Monday when the
    re-read has it final; a page built after midnight opens where its build says.
A card the feed never closed does not hold the day past cadence.DAY_CUT_HOURS (4 AM ET).
"""

import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
UTC = datetime.timezone.utc
LATE_KICK = "2026-11-30T03:15:00Z"         # Sunday 10:15 PM ET
AT_1230 = "2026-11-30T05:30:00Z"           # Monday 12:30 AM ET
AT_1150 = "2026-11-30T04:50:00Z"           # Sunday 11:50 PM ET
AT_0430 = "2026-11-30T09:30:00Z"           # Monday 4:30 AM ET


def _u(t):
    return datetime.datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(UTC)


def _g(i, a, h, kick, state="pre", status=""):
    return {"league": "NFL", "id": i, "state": state, "completed": state == "post", "status_short": status,
            "detail": status, "period": 4 if state == "in" else 0, "start_utc": kick, "network": "NBC",
            "venue": "Stadium", "venue_city": "Town", "venue_state": "CA",
            "away": {"abbr": a, "full": a + " Team", "name": a, "school": a, "score": "21", "id": "a" + i, "rank": None},
            "home": {"abbr": h, "full": h + " Team", "name": h, "school": h, "score": "17", "id": "h" + i, "rank": None}}


def slate(now_iso, late_state):
    late = _g("late1", "LV", "SEA", LATE_KICK, late_state,
              "8:12 - 4th" if late_state == "in" else "Final" if late_state == "post" else "")
    early = _g("early1", "NO", "CIN", "2026-11-29T18:00:00Z", "post", "Final")
    mon = _g("mon1", "CAR", "TB", "2026-12-01T01:15:00Z")
    return {"fetched_at": now_iso, "leagues": [{"league": "NFL", "games": [early, late, mon]}]}


def render(now_iso, late_state):
    """{'home': html, 'scores': {path: html}} drawn by site_build at `now_iso` from the fixture."""
    import build_manifest as bm
    import site_build as sb
    sbd = slate(now_iso, late_state)
    keep = (sb._NOW_CACHE, sb.SB_DATA, sb.W2W_DATA, sb.W2W_LIVE, sb.MANIFEST, sb.CX_DATA, sb.GAME_PAGE_IDS,
            sb.HOME_HIDE)
    try:
        sb._NOW_CACHE = _u(now_iso)
        sb.SB_DATA, sb.W2W_DATA, sb.W2W_LIVE, sb.CX_DATA, sb.GAME_PAGE_IDS = sbd, None, False, None, set()
        sb.MANIFEST = bm.build(sb._build_now(), sbd, None)
        home = sb.render_home([], "")
        scores = sb.render_scores_pages(sbd, {}, "")
        return {"home": home, "scores": scores, "date": sb.MANIFEST["date"]}
    finally:
        (sb._NOW_CACHE, sb.SB_DATA, sb.W2W_DATA, sb.W2W_LIVE, sb.MANIFEST, sb.CX_DATA, sb.GAME_PAGE_IDS,
         sb.HOME_HIDE) = keep


def _open_date(home):
    m = re.search(r'<section class="bd-mod wb-day"[^>]*data-wb="open"[^>]*data-date="([^"]+)"', home)
    return m.group(1) if m else None


def _section(home, date):
    m = re.search(r'(<section class="bd-mod wb-day"[^>]*data-date="' + date + r'".*?)(?=<section class="bd-mod wb-day"|$)',
                  home, re.S)
    return m.group(1) if m else ""


def _live_day(html):
    m = re.search(r'data-live-day="([^"]+)"', html)
    return m.group(1) if m else None


def build_cases():
    f = []
    cases = [
        ("12:30 AM ET Monday, Sunday's 10:15 PM game in play", AT_1230, "in", "2026-11-29"),
        ("12:30 AM ET Monday, Sunday's 10:15 PM game final", AT_1230, "post", "2026-11-30"),
        ("11:50 PM ET Sunday, the late game in play", AT_1150, "in", "2026-11-29"),
        ("4:30 AM ET Monday, a card the feed never closed", AT_0430, "in", "2026-11-30"),
    ]
    for name, now_iso, state, want in cases:
        try:
            r = render(now_iso, state)
        except Exception as e:                                # noqa: BLE001
            f.append(f"rollover: {name}: the pages did not render ({type(e).__name__}: {str(e)[:160]})")
            continue
        home, landing = r["home"], r["scores"].get("/scores.html") or ""
        got = _open_date(home)
        if got != want:
            f.append(f"rollover: {name}: the home opens on {got}, the ruling says {want}")
        if want == "2026-11-29" and 'data-gid="late1"' not in _section(home, "2026-11-29"):
            f.append(f"rollover: {name}: the late game is not under Sunday on the home")
        if "Sunday, Nov 29" not in _section(home, "2026-11-29"):
            f.append(f"rollover: {name}: Sunday's heading does not print its real date")
        real = _u(now_iso).astimezone(__import__("zoneinfo").ZoneInfo("America/New_York")).date().isoformat()
        if r["date"] != real:
            f.append(f"rollover: {name}: the manifest's date is {r['date']}; the real date is {real}")
        import cadence
        key = cadence.slate_day(_u(now_iso)).isoformat()
        if _live_day(home) != key:
            f.append(f"rollover: {name}: the home's re-read key is {_live_day(home)}; the slate's day is {key}")
        has = 'data-gid="late1"' in landing
        if has != (want == "2026-11-29"):
            f.append(f"rollover: {name}: /scores.html {'draws' if has else 'does not draw'} the late game")
        if want == "2026-11-29" and real != want and re.search(r"\bgames? today\b", landing):
            f.append(f"rollover: {name}: /scores.html calls Sunday's games 'today'")
    return f


def _doc(html, at):
    """The re-read a tick at `at` would commit for a page drawn as `html` (live_board's shape)."""
    import live_board as lb
    parts, root = lb.parts(html)
    return {"v": 1, "asof_utc": at, "day": root["data-live-day"], "look": root["data-live-look"], "parts": parts}


def browser_cases():
    node = shutil.which("node")
    if not node:
        return ["rollover in the browser: node is not on this machine; the hold was not proved on a page"]
    try:
        built = render(AT_1150, "in")["home"]           # the last build before midnight
        on = render(AT_1230, "in")["home"]
        fin = render(AT_1230, "post")["home"]
    except Exception as e:                                # noqa: BLE001
        return [f"rollover in the browser: the pages did not render ({type(e).__name__}: {str(e)[:160]})"]
    tmp = tempfile.mkdtemp(prefix="rollover-")
    try:
        for name, html in (("built.html", built), ("on.html", on), ("fin.html", fin)):
            open(os.path.join(tmp, name), "w", encoding="utf-8").write(html)
        later = "2026-11-30T05:31:00Z"
        cases = [
            {"name": "built 11:50 PM, re-read 12:30 AM with the game on", "path": "/built.html",
             "doc": _doc(on, AT_1230), "now": later},
            {"name": "built 11:50 PM, re-read 12:30 AM with the game final", "path": "/built.html",
             "doc": _doc(fin, AT_1230), "now": later},
            {"name": "built 12:30 AM with the game on", "path": "/on.html", "doc": None, "now": later},
            {"name": "built 12:30 AM with the game final", "path": "/fin.html", "doc": None, "now": later},
        ]
        cp = os.path.join(tmp, "cases.json")
        json.dump(cases, open(cp, "w", encoding="utf-8"))
        r = subprocess.run([node, os.path.join(HERE, "scripts", "live-reread.mjs"), tmp, cp],
                           capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as e:
        return [f"rollover in the browser: the sweep did not run ({type(e).__name__})"]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    rows = {}
    for line in r.stdout.splitlines():
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if o.get("fail"):
            return [f"rollover in the browser: {o.get('name') or 'the sweep'}: {o['fail']}"]
        rows[o["name"]] = o
    if len(rows) != len(cases) or r.returncode != 0:
        return [f"rollover in the browser: the sweep read {len(rows)} of {len(cases)} cases (exit {r.returncode})"]
    f = []
    want = {"built 11:50 PM, re-read 12:30 AM with the game on": ("sun", 1),
            "built 11:50 PM, re-read 12:30 AM with the game final": ("mon", 1),
            "built 12:30 AM with the game on": ("sun", 0),
            "built 12:30 AM with the game final": ("mon", 0)}
    for name, (day, events) in want.items():
        o = rows[name]
        if o.get("days_shown") != [day]:
            f.append(f"rollover in the browser: {name}: the home shows {o.get('days_shown')}, the ruling says {day}")
        if (o.get("events") or 0) < events:
            f.append(f"rollover in the browser: {name}: the re-read was not taken ({o.get('events')} event(s), "
                     f"{o.get('asked')} request(s))")
        # the tree here is the home alone, so its stylesheet answers 404; a script error is a finding
        bad = [e for e in o.get("errors") or [] if e.startswith("uncaught")]
        if bad:
            f.append(f"rollover in the browser: {name}: {bad[0]}")
    return f


def rollover():
    return build_cases() + browser_cases()


if __name__ == "__main__":
    fs = rollover()
    for x in fs:
        print("FAIL " + x)
    print(f"rollover: {len(fs)} finding(s)")
    sys.exit(1 if fs else 0)
