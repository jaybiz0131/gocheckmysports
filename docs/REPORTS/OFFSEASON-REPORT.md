# Football all year: the report

Wednesday, December 23, 2026. Jack's ruling of December 16: football all year, in two merges. Branch `claude/dazzling-davinci-mq1ztw`, from `main` at `0a57440`.

## Part 1, the weeks with no game

**What it does.** `offseason.py` reads the schedule the site already holds and answers one word: "games" (a football game inside seven days), "super" (from the last conference title game's final to the Super Bowl's final) or "next". No date is typed in the code. On "next" the home opens on the next six dated events, in the tiles of "Biggest games this week"; Scores opens on the last week played, with a line saying when games return; Where to Watch lists the next televised football event. `scoreboard.py` and `scores_pulse.py` read the NFL and college only. The old league pages keep their addresses.

**The dates.** `data/offseason-2027.json`. Every row carries the page it came from and the day it was read. A date the source had not published says "date not set". The build warns when the block is up and a row was read more than 45 days ago.

**Tests.** `offseason_canary.py`, row 60n of `docs/TESTS.md`, runs in the gate. Thirty-eight breaks were planted in the code, one at a time, and the canary went red on every one. The list and the commands: `OFFSEASON-logs/part1-breaks.txt`.

**What the feed and the sources do not have yet**, read December 23, 2026:

- No published day: the NFL schedule release, training camp's opening, college spring games.
- The college transfer window: ten days from the first business day after January 1, so the 2027 window is over before February 15. The next one, January 2028, has no published date.
- No published time or channel: the combine and the draft.
- The NFL's opening game of 2027 is not on nfl.com. The Hall of Fame Game, August 5, is on profootballhof.com alone.

**Found by running the gate with the clock moved.** The gate was run on this tree at February 15, March 10 and June 15, 2027, with that week's schedule. It would have gone red on `main` from the first week with no game, because its count check wanted day tabs on a home that has no games. That is fixed, and so are four things a reader would have seen: "Week None" on the fantasy inactives page, "Back after tonight's games" in June, day tabs and Show buttons over an empty week, and a conditions report three times a week about "0 games".

**Merged.** Gate on `0f084c87`: `LAYER 1 CANARY: PASS`, exit 0, 73 fixture tests. Merged to `main` as `a375811b` on December 23, 2026, at 11:19 AM ET; `HEAD` and `origin/main` both `a375811b`, count 0. The branch has no preview address: Netlify builds one here for a pull request only, and none was asked for. The pages were built with Netlify's own command and read at 375 and 1440 before the merge.

## Part 2, the UFL

**What it does.** In the weeks the UFL plays, its games are on the home, on Scores and on Where to Watch, each with a page that carries the forecast at its stadium. No line is kept or printed, no team page is made or linked, and nothing of fantasy's is on its pages. An NFL or college game is always above a UFL game: in the strip, in a day, in a Sunday's windows, in each Scores tab and on Where to Watch.

**theufl.com's dates win.** `data/ufl-schedule.json` holds what theufl.com had published on December 23, 2026: four home openers, each with its page. The rest of the 2027 schedule was not out. Where a row stands, its day, time and channel replace the feed's for that team's game.

**The forecast.** The conditions service this site uses for the NFL and college knows one UFL stadium of ten, so the build reads the National Weather Service directly at each stadium's coordinates (`data/ufl-stadiums.json`, from OpenStreetMap). The marks on the plates use the same limits as every other game: wind of 15 mph, a 40 percent chance of rain, a feel under 32 or over 90 degrees.

**Tests.** `ufl_canary.py`, row 60o, runs in the gate. Thirty-nine breaks were planted, one at a time, and the canary went red on every one: `OFFSEASON-logs/part2-breaks.txt`. The pages were also built from the UFL's real 2026 games, moved 364 days to the 2027 dates.

**Found on the May 2 page.** The feed numbers the playoffs 1 to 5 again and stays on 5 until August, so Scores would have linked to Week 1 of September from the first playoff round and to Week 5 of October all spring. The link is now drawn in the regular season alone, with a case in `offseason_canary.py` seen red twice. The fantasy pages still print the feed's number in those months.

**What to know.**

- The feed held no 2027 UFL game on December 23. The first real reading is the first one that carries the season.
- A day of UFL games alone does not build the site every half hour. Its scores still move every five minutes.
- The morning health gate does not watch UFL scores. Its league list is in a file pinned across the desks.
- No source gives the title game's day.
