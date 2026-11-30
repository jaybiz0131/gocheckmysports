# S-CHECKIN report, November 30, 2026

One Claude Code cloud session opened on gocheckmycrypto with gocheckmysports attached (push) and gcm-newsroom attached
read-only, Monday, November 30, 2026, 10:04 AM ET. U-5 form: one line per item. No trailer on any commit.

## Opener

- `docs/RULES.md` body hash `2b3ddc0f60f3f5433f9ef67409833dcc53186b1e486d4d4c6942eb0b9d365211`, equal to its header (Crypto's copy hashes `4179b2ac...568d`, equal to its own header; the two desks' copies differ, as at S-DONE). Read: RULES.md, HANDOFF.md, TESTS.md, the S-DONE report, main at `e773e54`. `docs/HEALTH.md` did not exist here at the opener; this session wrote it in the shape of Crypto's.

## Merges

| # | What | Tip | Merge | Onto | Pushed (UTC) | Gate | Production |
|---|---|---|---|---|---|---|---|
| 1 | Items 3 and 4, the re-read case, the S-DONE scorecard (`s-checkin`) | `6049b1e` | `83c61ef` | `e773e54` | 16:26:28 | `gate-6049b1e.log`: chain exit 0, LAYER 1 CANARY: PASS, 70 fixture tests (69 and `rollover`), 5 live-canary warnings, all older than this session (plate fit at 320 and 340 on five college team pages, two `plate same`, Lighthouse absent here); 16:04:00 to 16:26:09, load 0.03 at start, 3.54 at end. The merged tree equals the gated tree (main had not moved). | built 16:26:44Z; read 16:29:40Z: `/stamp.txt` commit `83c61ef`; IndexNow by hand, `/` and `/scores`, HTTP 200 |
| 2 | This report (documents only) | named in its merge commit | | | | its gate's status is in its merge commit's message | no build |

First gate, on `bf007b4`: chain exit 1, one red, "live in the browser: the home's open day moved on a re-read" (`S-CHECKIN-logs/gate-bf007b4.log`); nothing was pushed past the branch. The same case alone on main's code (`e773e54`) is red identically (`live-home-reread-red-on-main.log`): it cut the board's last day out of its re-read file, and on a Monday that day is the open day. Fixed in `d278a04`, green alone on the same tree (`live-home-reread-fixed.log`).

## Item 3: the Worker tick

- `scores-cadence.yml`, Nov 26 00:00 UTC to Nov 30 15:00 UTC: 40 runs; 20 `schedule` (GitHub's cron), 20 `workflow_dispatch`, all 20 "Game-day scores (handover)" by `github-actions[bot]`; 0 from the Worker.
- Worker status page, Nov 30 15:35:15 UTC (10:35 AM ET, a due minute in source): `due_this_tick` `[]`, `token_ok` true (`worker-status-2026-11-30T1535Z.json`). Source on gcm-newsroom main: `scoresDue` since `86a6329` (Nov 22). The same commit's 8:45 AM morning-read retry never dispatched on Crypto (one run a day, Nov 25 to 30). Cause: the deployed Worker predates `86a6329`.
- Thanksgiving (CHI at DET 1:00, PHI at DAL 4:30, KC at BUF 8:20 PM ET): 132 readings 12:46 PM to 11:32 PM, longest gap 5.1 min. Fri Nov 27 (DEN at PIT 3:00 PM): 39 readings, 5.3 min. Sun Nov 29 (ten games): 126 readings, 5-minute gaps to 7:36 PM, 30 min from 7:36 PM with no game on, 126.8 min from 11:21 PM to 1:28 AM at the end of LV at CLE. Mon Nov 30 (CAR at TB 8:15 PM): not played at this writing; no scores run was in progress at 10:30 AM ET, and the evening brief's 6:40 PM `scores-start` or a cron tick starts one.
- Oldest public stamp in a window: about 5 minutes Thursday and Friday (plus the raw host's up to 5), 127 minutes Sunday night (the 11:21 PM board, the game in play, until the 1:28 AM build).
- The Sunday gap's cause, found in run 46344400665: at 11:26 PM ET the tick read the game final, found the window off and ended with nothing written; a build four minutes earlier was under the 8-minute floor. Fix: `cadence.hold(..., was_on)` re-reads once more when the window closes on a tick. Red on main (TypeError on the new case), one plant caught (`closing-reread.log`).
- S-DONE point 1: red, with this evidence, in `S-DONE-REPORT.md`.

## Item 4: the day rolls over honestly (Jack, November 26)

- `site_build.held_day`: before 4 AM ET, while a game of the previous ET day is live, the home and Scores open on that day; labels keep their real dates. The home's re-read key is the slate's day (`cadence.slate_day`), so a home built before midnight takes the re-reads after it; the tab script opens on the day the build or the re-read marks open, unless the reader chose one.
- Test `rollover_canary.py` (in the gate as `rollover`): a 10:15 PM ET Sunday kickoff rendered at 11:50 PM, 12:30 AM (in play, final) and 4:30 AM ET, then four browser cases at 12:31 AM. Red on main: 7 findings (`rollover-red-on-main.log`). Plants, each caught (`rollover-plants.log`): the home ignores the hold; the re-read keyed to the calendar day; the tab script ignores the build's open day; a re-read never moves the day; no 4 AM cut for a card never closed; Scores ignores the hold.
- Production by stamp, `83c61ef`, read Nov 30 11:29 AM ET: the home's meta commit is `83c61ef`; its re-read key `data-live-day` is 2026-11-30, the slate's day at that hour; its tab script carries the open-day preference and the reader's choice; it opens on Monday (`data-wb="open"` on 2026-11-30), as the rule says at midday. In a browser at 375 and 1440: the home shows Monday with Monday's tab on, the stamp reads "Scores as of 11:26 AM ET, refreshed every 5 minutes from 8:15 PM ET", no script error, nothing wider than the viewport, on the home and `/scores.html` (`prod-read-83c61ef.json`).
- Not yet seen on production: a late game live after midnight (the next is the weekend's).

## Open

- Monday Nov 30's window, read at the next check.
- Count of record (Worker `/counts/today`, 11:31 AM ET): gocheckmysports production ready 3 for Nov 30, merge 1 among them; gocheckmycrypto ready 1 (Crypto's merge built nothing).
- `scripts/health_gate.py` is behind Crypto's by `board_asof` only, which Sports never calls.

## Jack's

1. Deploy the Worker from current gcm-newsroom main (unchanged from S-DONE): `cd ~/Desktop/"Berno Projects"/gcm-newsroom && git pull origin main`, check `git log -1 --format=%h -- slot-trigger/src/worker.js` prints `86a6329` or later and `grep -c scoresDue slot-trigger/src/worker.js` prints 4, then `cd slot-trigger && npx wrangler deploy`. There is no source diff to make: main is right and the deploy is the fix. Optional in the same deploy: `git apply ../gocheckmysports/docs/REPORTS/S-DONE-worker.patch` (the status page names its build; applies to current main, `git apply --check`). Proof after: at a minute ending in 5 between 10 AM and 2:59 AM ET, `curl -s https://gcm-slot-trigger.gocheckmybrands.workers.dev/` lists `gocheckmysports/scores-cadence` in `due_this_tick`.
