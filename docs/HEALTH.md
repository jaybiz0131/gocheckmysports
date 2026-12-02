# The health gate, Sports

One page per desk, the same shape on Sports and Crypto (C-CHECKIN and S-CHECKIN, November 30, 2026).
What an email means and what Jack does about it is the family page, `docs/HEALTH.md` in gcm-newsroom;
this page is how this desk's gate decides. The code is `scripts/health_gate.py`, one file, byte for byte
the same on both desks since the check-in of December 1, 2026: the desk is chosen at run time, and each
desk's test pins the file's sha256 (`FAMILY_PIN` in `scripts/health_gate_test.py`, the same constant on
both), so a change is made on both desks in one session or the gate goes red on the desk that drifted.

## The one mail

`.github/workflows/health.yml` is the only workflow on this desk whose failure is meant to reach Jack.
It reads the public site and the last 24 hours of runs once a day and exits 1, which GitHub mails as
"Run failed: Health gate (7 AM Eastern)", only when the desk has been down long enough to need him.
Every other workflow reaches "failure" only when it did not do its job. A day sends one mail at most:
the day's first gate decides, and every later gate that day stands down green.

## When it runs

| Who starts it | When | What it does |
|---|---|---|
| GitHub's cron, two lines | 11:03 and 12:03 UTC (7:03 AM EDT, 7:03 AM EST) | GitHub delivers these hours late or not at all: on Sports the 7:03 AM line of November 24 ran at 4:05 PM ET and neither line had arrived by 2:30 PM on the 25th. A run created before 7 AM ET stands down and is nobody's gate. |
| The desk's own Worker-dispatched runs (`health_gate.py --start`, `by=start`) | the inactives poller, through its posting windows; the evening brief's three fires from 6:40 PM ET (both dispatched by the Worker; the job is `scores-start`) | From 7 AM ET, when no gate of today's is queued, running or done, one is started. A run list that cannot be read starts nothing. As read: 11:00 AM ET on Saturday November 28 and Sunday November 29, 5:00 PM on Monday November 30, 6:40 PM on Tuesday December 1. Sports has no Worker-dispatched run on a weekday morning, so until the Worker dispatches the gate itself the day's gate is an afternoon or evening one on those days. |
| Jack, by hand (Actions, Run workflow, no input) | any time | Always runs, and is not counted as the day's gate. |

The day's gate is the first run created at or after 7 AM ET by the cron or by the desk's start. In
standard time the 11:03 UTC line is 6:03 AM ET: it stands down as too early and does not count, so the
12:03 line is still the day's gate (before S-DONE it counted, and a punctual day had no gate at all).

## What makes it mail (Sports' thresholds)

| Finding | Threshold |
|---|---|
| The site has not built in 24 hours (`/stamp.txt`) | `PUBLISH_HOURS` 24 |
| The "Scores as of" stamp went more than two hours without a new reading while a game was on (every build snapshot and every re-read committed in 24 hours, each by its own `fetched_at`) | `SCORES_GAP_HOURS` 2 |
| The site's build stamp, or a feed it reads, does not answer after three tries | any |

Run conclusions are printed in the summary as evidence beside the findings and never fail the gate on
their own. The gate reads what a reader saw, not what the desk says about itself.

## Tested

`scripts/health_gate_test.py`, in the gate (the gate's `jobs` check also holds `health.yml` to its two cron lines). The start rule's cases (the 6:03 AM run is not the
day's gate; a start keeps the day's rule; a hand dispatch always runs; today's gates counted) are the
same on both desks, and so is the family pin: the file's sha256 against `FAMILY_PIN`, red on either desk
the moment its copy differs from its twin's by one byte.
