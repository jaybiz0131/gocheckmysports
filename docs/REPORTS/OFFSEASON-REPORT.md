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
