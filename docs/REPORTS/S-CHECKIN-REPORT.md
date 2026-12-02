# S-CHECKIN report

Two sessions. The check of December 1, 2026 is first; the report of November 30, 2026 follows it unchanged.

## The check of December 1, 2026

One Claude Code cloud session, opened Tuesday, December 1, 2026, 9:07 PM ET (02:07 UTC December 2), on gocheckmysports with gocheckmycrypto attached (push) and gcm-newsroom attached read-only. The brief names it the other way round (opened on Crypto, Sports attached); both halves were done. U-5 form: one line per item. No trailer on any commit.

### Opener

- `docs/RULES.md` body hash `2b3ddc0f60f3f5433f9ef67409833dcc53186b1e486d4d4c6942eb0b9d365211`, equal to its header (Crypto's copy `4179b2ac...568d`, equal to its own header). Read: RULES.md, HANDOFF.md, TESTS.md, HEALTH.md, the S-DONE report, the report of November 30 below, main at `ea9bffe`.
- Items 3 and 4 of the brief were built and merged on November 30 (`83c61ef`). This session took the reads again from the run history and production, and built what the reads found.

### Merges

| # | What | Tip | Merge | Onto | Pushed (UTC, Dec 2) | Gate | Production |
|---|---|---|---|---|---|---|---|
| 1 | The health gate one file on both desks, with its pin; a skipped step is not exit 0 (`s-checkin`) | `a734ea9` | `822d7c7` | `ea9bffe` | 02:48:01 | `S-CHECKIN-logs/gate-a734ea9.log`: chain exit 0, LAYER 1 CANARY: PASS, 70 fixture tests, 3 live-canary warnings, all older than this session (plate fit at 320 on five college team pages and at 340 on two; Lighthouse absent here); 02:30:57 to 02:47:46, load 0.45 at start, 2.61 at end. The merged tree equals the gated tree (main had not moved). `[skip netlify]`: the merge changes no page, and this desk's ignore rule counts `scripts/` and `.github/` as the site's, so without the marker it would have built | no build: the merge touches `scripts/`, `.github/`, `docs/` and `CLAUDE.md` only; stamp read after it: `ea9bffe`, built 11:00:48Z Dec 1, read 02:49 UTC |
| 2 | The S-DONE scorecard, this report, the Worker patch for Jack (documents only) | named in its merge commit | | | | its gate's status is in its merge commit's message | no build |

- U-8 on merge 1: HEAD `822d7c7` = origin/main `822d7c7`, 0 ahead. The push-time gate on CI for `822d7c7` (verify-sports-pipeline run 426) was in progress at this writing.
- Two gate runs on `40aaf9d` were stopped by this desk before they ended and nothing was pushed from either: the first (02:18 to 02:27 UTC) printed that the browser halves of three checks had not run, because this container did not set `PLAYWRIGHT_NODE_MODULES` and had no Python Playwright; both were supplied and the gate that counts ran every check. The second was stopped to add the skipped-step fix to the same merge.

### Item 3: the Worker tick

- `scores-cadence.yml`, Nov 26 00:00 UTC to Dec 2 02:15 UTC: 48 runs, 48 success. Trigger of each, in `S-CHECKIN-logs/scores-runs-2026-11-26-to-12-02.tsv`: 24 `schedule` (GitHub's cron); 24 `workflow_dispatch` by `github-actions[bot]`, of which 21 the job's hand-over and 3 the evening brief's start job (Dec 1, 6:40, 7:10 and 8:10 PM ET); **0 from the Worker**.
- Worker status page at a due minute, Dec 1 9:15:04 PM ET: `due_this_tick` `[]`, `token_ok` true (`worker-status-2026-12-02T0215Z.json`). The Worker dispatched `inactives.yml` 60 times in the same two days (started by `jaybiz0131`), so its token and its clock work.
- Source, gcm-newsroom main `6804db2` (unchanged since Nov 25): `scoresDue` since `86a6329` (Nov 22), four times in `worker.js`; `wrangler.toml` cron `*/5 * * * *`. Cause, unchanged: the deployed Worker predates `86a6329`. No source diff is needed; the deploy is the fix.
- Windows since Nov 26, the longest gap between readings and the oldest the public stamp got: Thanksgiving (three games) 5.1 min, about 5 min; Fri Nov 27 5.3 min; Sun Nov 29 126.8 min from 11:21 PM to 1:28 AM ET at the end of LV at CLE, 127 min (cause fixed Nov 30, `cadence.hold`); **Mon Nov 30 (CAR at TB 8:15 PM ET): 41 readings 8:00 PM to 11:20 PM ET, longest gap 5.15 min (309 s), stamp about 5 min old at most on main plus up to 5 on the raw host** (`window-2026-11-30.log`). Monday's run was started by a GitHub cron tick at 2:39 PM ET (#112) and handed over at 8:00 PM (#114).
- S-DONE point 1: red, with this evidence, in `S-DONE-REPORT.md`.

### Item 4: the day rolls over honestly

- Built Nov 30 (`site_build.held_day`, the gate's `rollover` check). Production by stamp `ea9bffe` (it holds `83c61ef`), read Dec 1 9:37 PM ET at 375 and 1440: build `ea9bffe` on the home and Scores, no page wider than the viewport, the home's re-read key `data-live-day` 2026-12-01, the home open on Thu Dec 3 (the first day with a game not yet played), "Scores as of 6:00 AM ET, refreshed every 5 minutes from Thu 8:15 PM ET" (`prod-read-ea9bffe.json`).
- Not yet seen on production: a game live past midnight ET. None has been since the merge (Monday's final was read at 11:20 PM ET).

### Built from what the reads found

- **The health gate is one file on both desks.** `scripts/health_gate.py` here is now Crypto's file byte for byte (sha256 `3f10c4b7...abfd`; Sports gained `board_asof`, which it never calls), and `FAMILY_PIN` in each desk's `scripts/health_gate_test.py` holds it. Red on main: 2 findings (`family-pin-red-on-main.log`). Plants, each caught (`family-pin-plants.log`): Sports' threshold edited on this desk alone (caught by the pin only: no other Sports case reads `SCORES_GAP_HOURS`); the Board read from the envelope alone; one trailing newline. `docs/HEALTH.md` on both desks says so, with the hours the gate has run at.
- **A skipped step is not exit 0.** Found in Crypto's logs: its "Edition stage failed" issue of Dec 1 was closed 26 minutes after it opened by a run that had stood down. The closing step's condition, `steps.wrap.outputs.rc == '0'`, is true when wrap is skipped (the output is null, and a workflow reads null == '0' as true). The same line was in `sports-news-brief.yml`; the job is off here, so nothing was closed wrongly on this desk. Now `steps.wrap.outcome == 'success' && ...`, and `scripts/n1_workflows_test.py` reads every workflow for a step output compared with '0' without it. Red on main: 2 findings (`skipped-step-red-on-main.log`). Plants, each caught (`skipped-step-plants.log`): the line as main had it; another step's outcome asked; the detector switched off; a new folded condition of the same kind elsewhere.
- Tests after merge 1: 70 fixture tests gate, as before; the new cases run inside two of them (`scripts/health_gate_test.py` and `scripts/n1_workflows_test.py`, both in the gate's inline group). Byte pins: every existing pin held; one new pin, `FAMILY_PIN` (the sha256 of `scripts/health_gate.py`), which has no old value.

### Open

- A late game live after midnight ET on production (item 4), read at the next check.
- The health gate's hour on a weekday: Mon Nov 30 at 5:00 PM ET, Tue Dec 1 at 6:40 PM (the poller's and the brief's start); Sat and Sun at 11:00 AM. One mail a day holds; "7 AM" does not, until the Worker dispatches the gate (Jack's, item 2 below).
- Count of record (Worker `/counts/today`, 9:49 PM ET Dec 1): gocheckmysports production ready 1 for 2026-12-01 (the 6:00 AM build of `ea9bffe`), none from this session; gocheckmycrypto ready 2 (the morning read and the evening run), none from this session.
- IndexNow: not sent; no merge of this session changed an indexed page.

### Jack's

1. **Deploy the Worker from current gcm-newsroom main** (unchanged since S-DONE; this alone turns point 1 green): `cd ~/Desktop/"Berno Projects"/gcm-newsroom && git pull origin main`, check `git log -1 --format=%h -- slot-trigger/src/worker.js` prints `86a6329` or later and `grep -c scoresDue slot-trigger/src/worker.js` prints 4, then `cd slot-trigger && npx wrangler deploy`. Proof after: at a minute ending in 5 between 10 AM and 2:59 AM ET, `curl -s https://gcm-slot-trigger.gocheckmybrands.workers.dev/` lists `gocheckmysports/scores-cadence` in `due_this_tick`.
2. **Optional, in the same deploy, one patch:** `git apply ../gocheckmysports/docs/REPORTS/S-CHECKIN-worker.patch` from gcm-newsroom's root, before `npx wrangler deploy`. It holds S-DONE's patch (the status page names its build and the scores schedule, so a deploy can be checked at any minute) and dispatches `health.yml` on both desks at 7:05 AM ET with `by=start`, which makes that run the day's gate and stands every later one down. It replaces `S-DONE-worker.patch` and Crypto's `C-DONE-worker-health-dispatch.patch`: the two do not apply together (both edit the same lines; Crypto's report of November 30 said they did), and Crypto's dispatches with no input, which the gate has read since November 30 as a hand dispatch that is not the day's gate. Checked against main `6804db2`: `git apply --check` clean; the Worker's four test files pass with it (95, 13, 31 and 18 cases); its new test seen red three ways (`S-CHECKIN-logs/worker-patch-plants.log`). Proof after: the status page prints `build`; at 7:05 AM ET `due_this_tick` lists `gocheckmysports/health` and `gocheckmycrypto/health`.
3. Nothing else. No Netlify setting and no Worker code was changed by this desk.

---

## The report of November 30, 2026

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
