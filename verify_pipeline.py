#!/usr/bin/env python3
"""
verify_pipeline.py: self-verify the GoCheckMySports pipeline. Same two-layer discipline as
the Pet recall verifier (_pipeline/verify_curated.py): an offline hard gate that blocks, and
a live notify-only check that never blocks a run.

  LAYER 1  offline canary (HARD FAIL, exit 1, blocks promotion). Proves the pipeline is wired
    and fails closed, with NO network and NO API key:
     - config.json, shill_rules.json well-formed; models carry no temperature/top_p/top_k
       (those 400 on the current model family).
     - prompts exist and carry their load-bearing guardrail tokens (editor: shill/rank;
       verifier: the three verdicts + adversarial; writer: DRAFT + not betting advice +
       human take).
     - shill canary: the deterministic belt scores a known tout headline as rejected, a
       sportsbook promo item as flagged, and a primary-source real story as clean.
     - dedupe canary: two near-identical headlines collapse into one cluster.
     - full offline replay end-to-end (aggregate->editor->verifier->writer->digest) over the
       fixture: exact cluster count, exact editor split, all three verdicts present, only
       VERIFIED+REVIEW drafted, every draft DRAFT-tagged with an empty human_take + disclaimer.
     - fail-closed canaries: a missing API key fails the LLM call closed; a REJECT/hold story
       is never published; a replay-mode approval is refused by publish.
    Any deviation -> ::error:: + exit 1.

  LAYER 2  live source check (NOTIFY-ONLY, exit 3 on content mismatch, never blocks a run).
    Fetches each configured RSS feed and asserts HTTP 200 + looks-like-a-feed + at least one
    item on two reads (a valid channel serving zero items is a dead lane that reads as
    healthy). A broken feed -> ::error:: + exit 3 (CI marks it failed / opens an issue) but
    never blocks. A network error -> ::warning:: only.

USAGE
  python3 verify_pipeline.py canary     # Layer 1 only (exit 0 pass / 1 fail)
  python3 verify_pipeline.py sources    # Layer 2 only (exit 0 pass / 3 mismatch)
  python3 verify_pipeline.py            # both; only Layer 1 affects the exit code
"""

import inspect
import glob
import json
import os
import re
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import common
import shill as shill_mod
import llm as llmlib

FIXTURE = os.path.join(HERE, "fixtures", "sample_feed.xml")


def gh(level, msg):
    print(f"::{level}::{msg}")


# ---- Layer 1 -----------------------------------------------------------------

def _check(cond, fails, msg):
    if not cond:
        fails.append(msg)


# ---- S-61: two kinds of check, and the runner enforces the difference ------------------------
#
# A FIXTURE TEST reads a fixed input and fails the gate. A LIVE CANARY reads the day's data (the
# gate's own build of today's feed, the browser's read of today's pages, a tool the machine may not
# have) and WARNS: one ::warning:: per finding, naming the page and the measurement, and the gate's
# status is untouched. The gate was red on main on ordinary game days because both kinds ran in one
# pass with one status (four stops of the desk in 30 days, N-1 report section 8). The kind is the
# runner's, not the check's: whatever a canary returns, raises or prints, _run hands back nothing
# for the gate to count, so a canary cannot return a failing status. docs/TESTS.md is the table.
FIXTURE_TEST, CANARY = "fixture", "canary"   # FIXTURE above is the sample feed's path
CANARY_WARNINGS = []     # (name, finding), in the order printed; the report lists them
CHECKS_RUN = []          # (kind, name, number of findings)


def _run(kind, name, fn, sink=None):
    """Run one check under its kind. A fixture's findings are returned for the gate to fail on; a
    canary's are printed as warnings and recorded, and the return is always empty. An exception in
    either is a finding of that check, never a crash of the gate."""
    if kind not in (FIXTURE_TEST, CANARY):
        raise ValueError(f"check {name}: kind {kind!r} is neither fixture nor canary")
    try:
        got = [str(x) for x in (fn() or [])]
    except Exception as e:                                   # noqa: BLE001
        got = [f"{name}: raised {type(e).__name__}: {str(e)[:200]}"]
    CHECKS_RUN.append((kind, name, len(got)))
    if kind == FIXTURE_TEST:
        return got
    out = CANARY_WARNINGS if sink is None else sink
    for x in got:
        out.append((name, x))
        if sink is None:
            gh("warning", f"live canary ({name}): {x}")
    return []


def _runner_canary():
    """S-61: the runner refuses a failing status from a canary. Planted: a canary that returns two
    findings and one that raises must come back empty with three warnings recorded; the same two as
    fixtures must come back as three findings. Its warnings go to a private sink, so the plant never
    prints a warning of its own (the advisory-check doctrine)."""
    fails, sink = [], []
    planted = lambda: ["planted finding one", "planted finding two"]      # noqa: E731

    def boom():
        raise RuntimeError("planted")
    got = _run(CANARY, "plant", planted, sink) + _run(CANARY, "plant raise", boom, sink)
    _check(got == [], fails, f"runner: a canary returned findings to the gate ({got[:2]})")
    _check(len(sink) == 3, fails, f"runner: a planted canary's findings were not recorded as warnings ({len(sink)})")
    fx = _run(FIXTURE_TEST, "plant", planted) + _run(FIXTURE_TEST, "plant raise", boom)
    _check(len(fx) == 3, fails, f"runner: a planted fixture failure was not returned to the gate ({len(fx)})")
    del CHECKS_RUN[-4:]
    try:
        _run("advisory", "plant", planted)
        fails.append("runner: a check of no kind ran")
    except ValueError:
        pass
    return fails


def plant_demo():
    """python3 verify_pipeline.py plant: a failing canary run through the runner, in the open. It prints
    the warning the gate would print and exits with the runner's status for it, which is 0."""
    fails = _run(CANARY, "planted canary", lambda: ["a planted failure: /index.html at 320 is 331px wide"])
    print(f"runner: the planted canary returned {len(fails)} failure(s) to the gate; "
          f"{len(CANARY_WARNINGS)} warning(s) printed")
    return 1 if fails else 0


def _undefined_name_canary():
    """Every pipeline module must not reference a name it never binds.

    THIS EXISTS BECAUSE THE CANARY BELOW IT PASSED WHILE THE DESK WAS DOWN. On 2026-07-31 a
    scripted port added two call sites to autopilot.main() and left their `def`s behind. The
    dedupe canary was green, the replay was green, the offline gate was green, and every
    scheduled run died with `NameError: name '_rehash_of' is not defined` because the replay
    fixtures are all held by an earlier gate and never reach that branch. Two desks were down
    for two runs each before anyone read a traceback.

    A canary that exercises functions cannot see a caller that names a function which does
    not exist. Nothing dynamic is needed to catch it: the name is absent at parse time. This
    walks the AST of every module the pipeline actually runs and asserts that every loaded
    name is bound somewhere in that module, imported, or a builtin.

    Deliberately stdlib-only. `ruff check --select F821` finds the same thing and is better at
    it, but the canary is the hard gate in front of every run and must not depend on a tool
    the runner may not have installed. Scope-insensitive on purpose: it collects every
    binding anywhere in the file, so it cannot report a name that is merely out of scope. It
    catches the absent, which is the failure that took the desks down."""
    import ast
    import builtins
    fails = []
    mods = ["aggregate", "autopilot", "editor", "verifier", "researcher", "writer",
            "approver", "publish", "digest", "run", "site_build", "dedupe", "common"]
    for m in mods:
        path = os.path.join(HERE, f"{m}.py")
        if not os.path.exists(path):
            continue
        try:
            tree = ast.parse(open(path, encoding="utf-8").read(), path)
        except SyntaxError as e:
            fails.append(f"undefined-name: {m}.py does not parse ({e})")
            continue
        bound = set(dir(builtins))
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                bound.add(n.name)
            elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                bound.add(n.id)
            elif isinstance(n, ast.arg):
                bound.add(n.arg)
            elif isinstance(n, ast.alias):
                bound.add((n.asname or n.name).split(".")[0])
            elif isinstance(n, ast.ExceptHandler) and n.name:
                bound.add(n.name)
            elif isinstance(n, (ast.Global, ast.Nonlocal)):
                bound.update(n.names)
        used = {n.id for n in ast.walk(tree)
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
        missing = sorted(u for u in used - bound if not u.startswith("__"))
        _check(not missing, fails,
               f"undefined-name: {m}.py references {missing} which it never defines or "
               f"imports. Every scheduled run that reaches those lines dies with a "
               f"NameError, and no replay fixture has to reach them for that to be true.")
    return fails



def _one_definition_canary():
    """No pipeline module may define the same top-level name twice.

    Python takes the last definition and says nothing, so a duplicated function is invisible
    at import, at runtime, and to the undefined-name gate above, which only asks whether a
    name is bound at all. A scripted port on 2026-07-31 copied "everything from this function
    to end of file" out of one desk and pasted it into two others, carrying that desk's run()
    and main() along with it. Both desks then held two run() definitions, one referencing a
    module that does not exist on them, and every canary stayed green because the surviving
    definition happened to be the right one. It was luck, not design."""
    import ast
    fails = []
    mods = ["aggregate", "autopilot", "editor", "verifier", "researcher", "writer",
            "approver", "publish", "digest", "run", "site_build", "dedupe", "common", "llm"]
    for m in mods:
        path = os.path.join(HERE, f"{m}.py")
        if not os.path.exists(path):
            continue
        try:
            tree = ast.parse(open(path, encoding="utf-8").read(), path)
        except SyntaxError:
            continue  # the undefined-name canary already reports this
        seen, dupes = {}, []
        for node in tree.body:  # top level only; a nested helper may legitimately repeat
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if node.name in seen:
                    dupes.append(f"{node.name} (lines {seen[node.name]} and {node.lineno})")
                seen[node.name] = node.lineno
        _check(not dupes, fails,
               f"one-definition: {m}.py defines {'; '.join(dupes)} more than once at top "
               f"level. Python silently keeps the last, so half this file is dead code and "
               f"which half runs is an accident of ordering.")
    return fails

def _corpus_integrity_canary():
    """Two data defects the event matcher structurally cannot see.

    dedupe.py answers "is this the same STORY", which is the hard question and it
    answers it well. These two are not that question, which is why they slipped
    past every existing guard:

      DUPLICATE SLUGS. Two content records naming the same slug write the same
      file, and whichever builds last silently wins. The other story is gone with
      no error, no log line and no missing page to notice. Five on this desk when
      first measured, 2026-08-28.

      CIRCULAR update_of. Two records each naming the other as the story it
      updates, so neither is the origin. "Develops our earlier reporting" then
      points in a loop, and dupe_audit's canonical suggestion has no earliest
      match to anchor to.

    Reported here rather than in dedupe.py because they are corpus hygiene, not
    event similarity, and because dedupe.py is a synchronised chassis copy across
    three repos: it should not grow a second responsibility.
    """
    fails = []
    # BASELINED, and deliberately. This is a HARD GATE: adding it with a backlog
    # of known defects would stop the desk publishing on the first run, which is
    # exactly how a dated fixture took all three desks down for two days. So the
    # defects that already existed when the check was written are recorded in
    # corpus-baseline.json and reported without blocking, while anything NEW
    # fails immediately. Clearing an entry from the baseline is how the backlog
    # gets retired; the file should only ever shrink.
    baseline = set()
    _bl = os.path.join(HERE, "corpus-baseline.json")
    if os.path.exists(_bl):
        try:
            baseline = set(json.load(open(_bl, encoding="utf-8")).get("known", []))
        except Exception:
            baseline = set()

    def _report(key, msg):
        if key in baseline:
            gh("notice", "corpus (baselined, not blocking): " + msg)
        else:
            _check(False, fails, msg)

    recs = []
    for p in glob.glob(os.path.join(HERE, "site", "content", "*.json")):
        try:
            recs.append(json.load(open(p, encoding="utf-8")))
        except Exception:
            continue
    live = [r for r in recs if r.get("slug") and not r.get("example")]

    seen = {}
    for r in live:
        seen.setdefault(r["slug"], []).append(r)
    dupes = sorted(s for s, v in seen.items() if len(v) > 1)
    for slug in dupes:
        _report("slug:" + slug,
                "corpus: %d records share slug '%s' (one silently overwrites the other)"
                % (len(seen[slug]), slug[:58]))

    upd = {}
    for r in live:
        upd.setdefault(r["slug"], r.get("update_of") or "")
    circular = sorted({tuple(sorted((s, u))) for s, u in upd.items()
                       if u and upd.get(u) == s})
    for a, b in circular:
        _report("circular:%s|%s" % (a, b),
                "corpus: circular update_of, '%s' and '%s' each update the other"
                % (a[:34], b[:34]))
    return fails


# The desk's own furniture: pages this desk writes end to end. Story bodies are not
# here on purpose, because a source may be quoted using a date form the house does not
# use and a quotation is not ours to restyle.
CHROME_PAGES = ("index.html", "scores.html", "wire.html", "news.html", "archive.html",
                "method.html", "about.html", "standards.html",
                "fantasy/index.html", "fantasy/inactives.html", "fantasy/injuries.html")
# NOT bottom-line.html. That page is PROSE the desk writes about the day's stories, in
# unclassed paragraphs, and its dates are sentences: "sentencing set for 29 September".
# A lint that rewrote those would be editing copy, which is the line destyle was already
# ruled back from once. The writer's own date order is a job at the writer, not a
# find-and-replace on a rendered page, and it is written down here so the next reader
# knows the omission is a decision and not an oversight.


def _conflict_canary():
    """U-13: a commit never carries a conflict marker, and preflight proves it.

    29 September 2026, from the Weather desk: its service worker carried
    `<<<<<<< Updated upstream` for SIX DAYS, from a stash applied on the 23rd.
    The file did not parse, so the offline shell and web push were dead the
    whole time; a published page carried an empty conflict where a reader could
    see it; and nothing looked broken because the site loads from the network
    anyway. Their preflight read the cache version with a pattern that found the
    FIRST of two values and passed.

    Three checks, as U-13 asks: no marker anywhere in the tree this desk
    publishes or runs, every script it serves or runs parses, and exactly one
    value wherever a conflict leaves two.

    WHY `=======` IS NOT MATCHED ON ITS OWN. Markdown underlines a title with a
    row of equals signs, and this repository's own handoff QUOTES all three
    markers in U-13's text. `<<<<<<<` and `>>>>>>>` at the start of a line are
    unambiguous; a bare `=======` line counts only in a file that already shows
    one of those. That is the difference between a gate and a nuisance.

    THE TRACKED TREE, NOT THE DISK. This desk carries 919 untracked files whose
    names the Mac duplicated, "HANDOFF 2.md" and a whole "site/publish 7/" among
    them. Walking the disk would scan stale copies and report findings from files
    no deploy can reach. What a commit carries is what git tracks. This repo is
    the reason the check is written this way.
    """
    import os as _o
    import subprocess as _sp
    fails = []
    root = _o.path.dirname(_o.path.abspath(__file__))
    exts = (".py", ".js", ".mjs", ".json", ".html", ".css", ".yml", ".yaml", ".md",
            ".txt", ".xml", ".svg", ".webmanifest", ".sh")
    try:
        tracked = _sp.run(["git", "ls-files"], cwd=root, capture_output=True,
                          text=True, check=True).stdout.split("\n")
    except Exception as e:
        _check(False, fails, f"conflict canary: git ls-files failed ({e}), so nothing was scanned")
        return fails

    scanned = 0
    for rel in tracked:
        if not rel or not rel.endswith(exts):
            continue
        path = _o.path.join(root, rel)
        if not _o.path.exists(path):
            continue
        try:
            text = open(path, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        scanned += 1
        lines = text.split("\n")
        marked = False
        for i, l in enumerate(lines):
            if l.startswith("<<<<<<<") or l.startswith(">>>>>>>"):
                marked = True
                _check(False, fails, f"conflict canary: {rel} line {i + 1} starts with a "
                                     f"conflict marker: {l[:40]!r}")
        if marked:
            for i, l in enumerate(lines):
                if l.strip() == "=======":
                    _check(False, fails, f"conflict canary: {rel} line {i + 1} is a bare "
                                         f"separator inside a file that has a marker")
    _check(scanned > 50, fails,
           f"conflict canary: only {scanned} tracked file(s) scanned, so this proves nothing")

    # EVERY SCRIPT PARSES. Python through the language's own compiler; JavaScript
    # through node, which the runners carry. A missing node is said out loud
    # rather than passing quietly.
    for rel in tracked:
        if not rel.endswith(".py"):
            continue
        path = _o.path.join(root, rel)
        if not _o.path.exists(path):
            continue
        try:
            compile(open(path, encoding="utf-8").read(), rel, "exec")
        except SyntaxError as e:
            _check(False, fails, f"conflict canary: {rel} does not parse: {e.msg} "
                                 f"at line {e.lineno}")
    node = None
    for cand in ("/opt/homebrew/bin/node", "/usr/bin/node", "/usr/local/bin/node"):
        if _o.path.exists(cand):
            node = cand
            break
    if node is None:
        from shutil import which as _which
        node = _which("node")
    js = [r for r in tracked
          if r.endswith((".js", ".mjs")) and "publish/" not in r
          and _o.path.exists(_o.path.join(root, r))]
    # This desk tracks no JavaScript today (its only served scripts live in an
    # untracked "site/publish 7/" the Mac duplicated), so this check is a guard
    # for the first one that lands, not a measurement of anything now.
    if node is None:
        print(f"conflict canary: SKIPPED the parse of {len(js)} script(s): node not found")
    else:
        for rel in js:
            r = _sp.run([node, "--check", _o.path.join(root, rel)], capture_output=True, text=True)
            first = (r.stderr or "").strip().splitlines()
            _check(r.returncode == 0, fails,
                   f"conflict canary: {rel} does not parse (node --check exit "
                   f"{r.returncode}): {first[0] if first else ''}")

    # EXACTLY ONE VALUE WHERE A CONFLICT LEAVES TWO. On this desk that is the
    # build stamp: two BUILD_COMMIT assignments is what a conflict in
    # site_build.py's header looks like, and whichever Python saw last would win
    # silently.
    sbp = _o.path.join(root, "site_build.py")
    if _o.path.exists(sbp):
        sb = open(sbp, encoding="utf-8").read()
        n = sum(1 for l in sb.split("\n") if l.startswith("BUILD_COMMIT = "))
        _check(n == 1, fails,
               f"conflict canary: site_build.py assigns BUILD_COMMIT {n} time(s) at the top "
               f"level, and a conflict is how it becomes two")
    return fails


def _workflow_canary():
    """CAUSE A of the 29 September failed-run audit: every workflow must LOAD.

    Found on the Crypto desk, ported here because the two repos share this
    pipeline's shape and nothing stopped the same key appearing in either.
    There, site-refresh.yml had `on: schedule:` with every cron line commented out,
    which Actions rejects: it created a run with ZERO JOBS, named by the file's
    path rather than its `name:`, and concluded failure on every push for eight
    days, from e2f3dd1 on 21 September. Nobody saw it because the mail says
    "site-refresh.yml" and the run has nothing in it to read.

    Checked WITHOUT pyyaml, because this pipeline is stdlib-only and the
    workflows install nothing but Pillow. A `schedule:` key must be followed by
    at least one `- cron:` before the next key at its own indentation.
    """
    import os as _o
    fails = []
    root = _o.path.dirname(_o.path.abspath(__file__))
    wf_dir = _o.path.join(root, ".github", "workflows")
    if not _o.path.isdir(wf_dir):
        _check(False, fails, "workflow canary: no .github/workflows directory")
        return fails
    files = sorted(f for f in _o.listdir(wf_dir) if f.endswith((".yml", ".yaml")))
    _check(bool(files), fails, "workflow canary: no workflow files to check")
    for fn in files:
        lines = open(_o.path.join(wf_dir, fn), encoding="utf-8").read().split("\n")
        _check(any(l.startswith("name:") for l in lines), fails,
               f"workflow canary: {fn} has no top-level name:, so Actions names it by path")
        for i, l in enumerate(lines):
            if l.strip() != "schedule:" or l.lstrip().startswith("#"):
                continue
            indent = len(l) - len(l.lstrip())
            crons = 0
            for nxt in lines[i + 1:]:
                if not nxt.strip() or nxt.lstrip().startswith("#"):
                    continue
                if len(nxt) - len(nxt.lstrip()) <= indent:
                    break
                if nxt.lstrip().startswith("- cron:"):
                    crons += 1
            _check(crons > 0, fails,
                   f"workflow canary: {fn} line {i + 1} has a schedule: key with no "
                   f"- cron: under it, which Actions refuses to load")
    return fails


def _poller_alarm_canary():
    """11 October 2026: a red gate in the Inactives poller failed it every five minutes.

    Two things are pinned. The decision table: the first red tick fails the run and opens an
    issue, a repeat stays green, a green tick closes the issue. And the wiring: the poller
    workflow routes its push step through poller_alarm.py and does not run a copy of this
    canary on every tick.
    """
    import poller_alarm as _pa
    fails = []
    _check(_pa.decide("failure", False) == ("open", True), fails,
           "poller alarm canary: the first red tick must open an issue and fail the run")
    _check(_pa.decide("failure", True) == ("note", False), fails,
           "poller alarm canary: a repeat red tick with an issue open must stay green")
    _check(_pa.decide("success", True) == ("close", False), fails,
           "poller alarm canary: a green tick must close the open issue")
    _check(_pa.decide("success", False) == ("none", False), fails,
           "poller alarm canary: a green tick with nothing open must do nothing")
    _wf = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       ".github", "workflows", "inactives.yml")
    _check(os.path.exists(_wf), fails, "poller alarm canary: inactives.yml is missing")
    if os.path.exists(_wf):
        _lines = [l for l in open(_wf, encoding="utf-8").read().split("\n")
                  if not l.lstrip().startswith("#")]
        _txt = "\n".join(_lines)
        _check("verify_pipeline.py canary" not in _txt, fails,
               "poller alarm canary: the Inactives poller runs its own copy of the pipeline "
               "canary again; one red fixture then fails it every five minutes")
        _check("poller_alarm.py --outcome failure" in _txt, fails,
               "poller alarm canary: the poller does not report a red gate through poller_alarm.py")
        _check("id: gate" in _txt and "continue-on-error: true" in _txt, fails,
               "poller alarm canary: the push step is not a continue-on-error step, so a red "
               "gate would fail every tick instead of once")
    return fails


def _us_date_canary():
    """US date order on the desk's own chrome. Owner ruling, 21 September 2026.

    The Board stamped itself "21 Sep 2026" and the Wire's day headers read "SUNDAY 20
    SEPTEMBER". The audience is American and reads month first, so those are "Sep 21,
    2026" and "Sunday, September 20". Both were seen live rather than in review, which
    is why this is a check and not a note.

    CHROME ONLY, and deliberately. A story's own body may quote a source who wrote a
    date the other way round, and rewriting a quotation to match house style is a thing
    this desk has already ruled against once (see destyle). What the desk controls is
    its own furniture, and that is what this reads.
    """
    import os as _os
    import re as _re
    fails = []
    pub = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "site", "publish")
    if not _os.path.isdir(pub):
        return fails
    months = ("January|February|March|April|May|June|July|August|September|October|"
              "November|December|Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec")
    rx = _re.compile(r"\b(\d{1,2})\s+(" + months + r")\b")
    tag = _re.compile(r"<[^>]+>")
    for rel in CHROME_PAGES:
        fp = _os.path.join(pub, rel)
        if not _os.path.exists(fp):
            continue
        html = open(fp, encoding="utf-8", errors="ignore").read()
        # Strip <script> and <style> wholesale: a cron line or a JS date format is not
        # reader-facing copy and would report a date nobody sees.
        html = _re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", html)
        # A LISTING PAGE IS NOT ALL FURNITURE. The archive and the front page carry
        # story headlines and summaries, which are the writers' words and may quote a
        # source's own date form. The docstring above says chrome only and this is what
        # makes that true: story blocks and links into /articles/ come out before the
        # scan, so the check reads the desk's furniture and not the desk's journalism.
        html = _re.sub(r"(?is)<article\b.*?</article>", " ", html)
        html = _re.sub(r'(?is)<a[^>]+href="/articles/[^"]*"[^>]*>.*?</a>', " ", html)
        html = _re.sub(r'(?is)<a[^>]+href="/edition/[^"]*"[^>]*>.*?</a>', " ", html)
        text = tag.sub(" ", html)
        for m in rx.finditer(text):
            around = text[max(0, m.start() - 40):m.end() + 20].strip()
            fails.append(f"US date canary: {rel} renders \"{m.group(0)}\" in day-month "
                         f"order; the audience reads month first. Near: "
                         f"{' '.join(around.split())[:90]}")
            break
    return fails


_BUILT = {"path": None, "done": False, "dirty_before": None,
          "untracked_before": None}


def _built_tree():
    """Build the site ONCE per process into a temporary directory, and return its path.

    CAUSE B of the 29 September failed-run audit, in this desk's version of it. On Crypto the
    stamp canary read the publish directory in the working tree and FAILED when it was absent:
    66 failures from a gate asserting the output of a step that never ran. Here the same reads
    were wrapped in `if os.path.exists(...)`, so in a job that builds nothing they were SKIPPED.
    That is the worse half of the same defect. A failure gets looked at; a silent pass is a
    check that cannot fail, which U-9 says is not a check yet. Three of them: the build stamp,
    the inactives board, and the N-9 chrome prose.

    So the canary builds its own tree and every one of those reads is unconditional. One build
    per process, cached here, because the three callers must not build three times.

    Three things this has to be careful about, each found by running it:

    1. `build()` reads the module global PUBLISH and begins by removing that tree. Pointing it
       at a temporary directory is therefore both how this works and the thing to get right:
       the global is restored immediately, and the real publish directory is never touched.
    2. `build()` prints its own `::error::` annotations. Unredirected, a throwaway build would
       annotate the runner's log with errors belonging to no deploy. Its output is captured.
    3. `build()` writes tracked files OUTSIDE the publish tree, most of `site/data/` among
       them. That is how this desk's two dropped data stashes were born. Every tracked file
       this build dirties, and that was clean beforehand, is restored from the index byte for
       byte at exit, and never with git checkout, which is the 1 October rule.
    """
    if _BUILT["done"]:
        return _BUILT["path"]
    _BUILT["done"] = True
    import io as _io
    import atexit as _at
    import shutil as _sh
    import tempfile as _tf
    import subprocess as _sp
    import contextlib as _cl
    import site_build as _sb
    from datetime import datetime as _dt_utc, timezone as _tz_utc
    root = os.path.dirname(os.path.abspath(__file__))

    def _dirty():
        r = _sp.run(["git", "diff", "--name-only"], cwd=root, capture_output=True, text=True)
        return set(l for l in r.stdout.split("\n") if l)

    def _untracked():
        r = _sp.run(["git", "ls-files", "--others", "--exclude-standard"], cwd=root,
                    capture_output=True, text=True)
        return set(l for l in r.stdout.split("\n") if l)

    _BUILT["dirty_before"] = _dirty()
    _BUILT["untracked_before"] = _untracked()
    real = _sb.PUBLISH
    # S-3b.4: THE GATE'S BUILD HAS NO PUSH KEY, whatever the machine's environment holds. The
    # absent-key checks read this tree, so a developer's exported key would turn them into a pass
    # about a keyed build. push_canary renders the keyed pages itself, from this build's state.
    _push_env = os.environ.pop("WEB_PUSH_VAPID_PUBLIC_KEY", None)
    tmp = _tf.mkdtemp(prefix="gate-build-")
    log = _io.StringIO()

    def _cleanup():
        _sh.rmtree(tmp, ignore_errors=True)
        # Files the build CREATED, not only ones it changed. Found on 1 October when a
        # rebase refused to run: two files this build left behind blocked a pull of the
        # poller's own snapshot of the same data. Only files that did not exist before
        # this build are removed, so nothing of the author's is touched.
        for rel in sorted(_untracked() - (_BUILT["untracked_before"] or set())):
            try:
                os.remove(os.path.join(root, rel))
                print(f"gate build: removed {rel}, which the throwaway build created")
            except OSError as e:
                print(f"::error::gate build: {rel} was created by the throwaway build and "
                      f"could not be removed ({e}); the working tree is dirty")
        for rel in sorted(_dirty() - (_BUILT["dirty_before"] or set())):
            blob = _sp.run(["git", "show", ":" + rel], cwd=root, capture_output=True)
            if blob.returncode == 0:
                with open(os.path.join(root, rel), "wb") as fh:
                    fh.write(blob.stdout)
                print(f"gate build: restored {rel}, which the throwaway build rewrote")
            else:
                print(f"::error::gate build: {rel} was rewritten by the throwaway build and "
                      f"could not be restored from the index; the working tree is dirty")
    _at.register(_cleanup)
    import player_index as _pix
    _pix_save = (_pix.build, _pix.load)
    try:
        _sb.PUBLISH = os.path.join(tmp, "publish")
        # THE PLAYER INDEX IS A FIXTURE HERE. build() fetches the team list and every roster
        # from ESPN, and when that fails the site falls back to the committed
        # site/data/players.json, which load() refuses once it is past STALE_HOURS (30). That
        # file is only refreshed by the poller and the brief, both of which run THIS canary
        # first, so one red canary froze the file, the file went stale, and S-2 turned red on
        # any machine that could not reach ESPN ("the build wrote no player pages"): a gate
        # whose input is refreshed only by what it gates. The sitemap check is about the
        # build's own code, not about the league, so the index is fixed, fresh by the run's
        # clock, and carries a designation so page_set() has a reason to write a page.
        # Nothing is fetched and nothing is written to the tracked file.
        _pnow = _dt_utc.now(_tz_utc.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        _pfix = {"built_at": _pnow, "teams_failed": 0, "players": [{
            "name": "Canary Fixture", "slug": "canary-fixture", "team": "KC", "pos": "WR",
            "jersey": "1", "roster": "active", "designation": "Questionable",
            "detail": "Hamstring", "inactive_seen": _pnow[:10],
            "designations": [], "next": {}}]}
        _pix.build = lambda: _pfix
        _pix.load = lambda: _pfix
        with _cl.redirect_stdout(log), _cl.redirect_stderr(log):
            _sb.build()
        _BUILT["path"] = _sb.PUBLISH
        _BUILT["log"] = log.getvalue()
        print(f"gate build: built a throwaway tree ({len(os.listdir(_BUILT['path']))} entries); "
              f"the build's own log is captured, not this job's")
    except Exception as e:
        print(f"::error::gate build: the build raised {type(e).__name__}: {e}")
        for l in log.getvalue().strip().split("\n")[-6:]:
            print("    build log: " + l[:160])
        _BUILT["path"] = None
    finally:
        _sb.PUBLISH = real
        _pix.build, _pix.load = _pix_save
        if _push_env is not None:
            os.environ["WEB_PUSH_VAPID_PUBLIC_KEY"] = _push_env
    return _BUILT["path"]


# S-61: THE FIXTURE SLATE. The gate's own build (_built_tree) reads the day's feed, so a layout check on it
# reads whatever the day sent, and an ordinary game day turned the gate red. The layout floor is judged on
# this second build instead: the same build() with the scoreboard fixed to the 3:43 PM ET reading of
# Saturday November 21, 2026 (N-1's fixture, byte for byte from commit d852ed8: 70 college games, a
# kickoff the feed had not flipped, a 2OT card), moved onto the run's clock by one offset so its games
# are today's (a canary input must never be refreshed only by the thing the canary gates, and a fixture
# with a calendar date ages out: the 2026-10-11 red canary). Every other input is the build's own.
SLATE_FIXTURE = os.path.join(HERE, "fixtures", "n1", "scoreboard-2026-11-21T2043Z.json")
_SLATE = {"path": None, "done": False}


def slate_snapshot(now=None, path=SLATE_FIXTURE):
    """The fixture scoreboard moved onto `now`: fetched_at four minutes ago, every kickoff shifted by the
    same whole-minute offset, so the reading's age and every game's place against its kickoff are the
    fixture's own."""
    from datetime import datetime as _d, timedelta as _td, timezone as _tz
    d = json.load(open(path, encoding="utf-8"))
    now = now or _d.now(_tz.utc)
    was = _d.strptime(d["fetched_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=_tz.utc)
    shift = _td(minutes=int(((now - _td(minutes=4)) - was).total_seconds() // 60))
    d["fetched_at"] = (was + shift).strftime("%Y-%m-%dT%H:%M:%SZ")
    for L in d.get("leagues") or []:
        for g in L.get("games") or []:
            k = str(g.get("start_utc") or "")
            try:
                t = _d.fromisoformat(k.replace("Z", "+00:00"))
            except ValueError:
                continue
            g["start_utc"] = (t + shift).strftime("%Y-%m-%dT%H:%MZ")
    return d


def _fixture_tree():
    """Build the fixture slate ONCE per process, after the day's build, and return its path. The scoreboard
    module reads a temporary copy of the moved fixture and does not fetch; its committed file and the real
    publish directory are never touched (the day's build registered the restore of anything else)."""
    if _SLATE["done"]:
        return _SLATE["path"]
    _SLATE["done"] = True
    _built_tree()      # first: it records what was dirty before any gate build, and registers the restore
    import io as _io
    import tempfile as _tf
    import contextlib as _cl
    import site_build as _sb
    import scoreboard as _sbm
    import player_index as _pix
    import atexit as _at
    import shutil as _sh
    tmp = _tf.mkdtemp(prefix="gate-slate-")
    _at.register(_sh.rmtree, tmp, True)
    fx = os.path.join(tmp, "scoreboard.json")
    with open(fx, "w", encoding="utf-8") as fh:
        json.dump(slate_snapshot(), fh)
    real, saved = _sb.PUBLISH, (_sbm.OUT, _sbm.refresh, _pix.build, _pix.load)
    pfix = _pix.load()
    log = _io.StringIO()
    try:
        _sb.PUBLISH = os.path.join(tmp, "publish")
        _sbm.OUT = fx
        _sbm.refresh = lambda check=False: None
        _pix.build = _pix.load = (lambda: pfix)
        with _cl.redirect_stdout(log), _cl.redirect_stderr(log):
            _sb.build()
        _SLATE["path"] = _sb.PUBLISH
        print(f"gate build: built the fixture slate ({len(os.listdir(_SLATE['path']))} entries, scoreboard "
              f"{os.path.relpath(SLATE_FIXTURE, HERE)} moved onto the run's clock)")
    except Exception as e:                                   # noqa: BLE001
        print(f"gate build: the fixture slate build raised {type(e).__name__}: {e}")
        for l in log.getvalue().strip().split("\n")[-6:]:
            print("    build log: " + l[:160])
        _SLATE["path"] = None
    finally:
        _sb.PUBLISH = real
        _sbm.OUT, _sbm.refresh, _pix.build, _pix.load = saved
    return _SLATE["path"]


def _stamp_canary():
    """U-11's other half: every page names the deploy that built it, and so does /stamp.txt.

    Without it a live read cannot name the deploy it is reading, and on 24 September neither
    desk could show that a documents-only push had NOT rebuilt the site, because Netlify posts
    no status to GitHub and a skipped build reads exactly like a paused one.

    THE DEFECT IS DRIFT BETWEEN THE TWO WRITERS: the meta tag and /stamp.txt must name the same
    commit as each other, and, because the build now happens in this process, the commit it was
    made from. The old inline version could only print a note about that last part, since it
    could not tell a stale local build from the defect. Whether the DEPLOY carries that commit
    is a different question, asked against the deployed page by live_read.py, which is U-10's
    rule and not this one's.
    """
    import re as _r
    import site_build as _sb
    import live_read as _lr
    fails = []
    _c = _sb.BUILD_COMMIT
    _check(bool(_c) and _c != "unknown", fails,
           f"build stamp canary: the build cannot name its own commit ({_c!r}); every live "
           f"read would then assert against 'unknown' and pass")
    out = _built_tree()
    _check(out is not None, fails,
           "build stamp canary: the gate's own build failed, so nothing below was checked")
    if out:
        _sf = os.path.join(out, "stamp.txt")
        _check(os.path.exists(_sf), fails, "build stamp canary: the build wrote no /stamp.txt")
        if os.path.exists(_sf):
            _stxt = open(_sf, encoding="utf-8").read()
            _mb = _r.search(r"commit ([0-9a-fA-F]{7,40}|unknown)", _stxt)
            _check(_mb is not None, fails,
                   "build stamp canary: /stamp.txt carries no commit line")
            _built = _mb.group(1) if _mb else ""
            _check(_built != "unknown", fails,
                   "build stamp canary: /stamp.txt says the build could not name its commit")
            if _built and _built != "unknown":
                _check(_built == _c, fails,
                       f"build stamp canary: this build wrote {_built[:12]} into /stamp.txt "
                       f"while BUILD_COMMIT is {_c[:12]}; the build cannot name the commit it "
                       f"was made from")
            _pages = [f for f in ["index.html", "scores.html", "about.html"]
                      if os.path.exists(os.path.join(out, f))]
            _check(len(_pages) >= 2, fails,
                   "build stamp canary: fewer than two built pages, so the checks below prove "
                   "nothing")
            for _pg in _pages:
                _ph = open(os.path.join(out, _pg), encoding="utf-8").read()
                _mt = _r.search(r'<meta name="build-commit" content="([^"]*)"', _ph)
                _check(_mt is not None, fails,
                       f"build stamp canary: {_pg} carries no build-commit meta tag")
                if _mt:
                    _check(_mt.group(1) == _built, fails,
                           f"build stamp canary: {_pg}'s stamp {_mt.group(1)[:12]} and "
                           f"/stamp.txt's {_built[:12]} name different commits; the two writers "
                           f"drifted")
    # The assertion itself must reject an empty stamp, or it compares nothing to nothing.
    _check(_lr.META.search('<meta name="build-commit" content="0123456789abcdef">') is not None,
           fails, "build stamp canary: live_read cannot find a stamp it is given")
    _check(_lr.META.search('<meta name="build-commit" content="">') is None, fails,
           "build stamp canary: live_read accepts an empty stamp as a commit")
    return fails


def _sitemap_canary(out=None):
    """S-2: THE SITEMAP CARRIES ONLY PAGES THAT DESERVE A SEARCH SLOT.

    The 21 September Search Console read showed 505 URLs on this desk in "Discovered,
    currently not indexed", and the 29 September live read counted 16 per-game pages in
    sitemap-archive.xml. A sitemap that asks for everything gets less of what matters
    crawled on a young domain. The game pages stay built, live and linked; they leave the
    sitemaps only. Everything is read from the sitemap index and the files it names, in the
    gate's own throwaway tree, so there is no read of a tree this process did not build.
    """
    import re as _r
    fails = []
    out = out or _built_tree()
    _check(bool(out), fails, "S-2 canary: the gate's own build failed, so nothing below was checked")
    if not out:
        return fails
    _idx = os.path.join(out, "sitemap.xml")
    _check(os.path.exists(_idx), fails, "S-2 canary: the build wrote no sitemap.xml")
    if not os.path.exists(_idx):
        return fails
    _origin = "https://gocheckmysports.com/"
    _files = _r.findall(r"<sitemap><loc>([^<]*)</loc></sitemap>",
                        open(_idx, encoding="utf-8").read())
    _names = sorted(f.replace(_origin, "") for f in _files)
    _check(_names == ["news-sitemap.xml", "sitemap-archive.xml", "sitemap-priority.xml"], fails,
           f"S-2 canary: the sitemap index lists {_names}, not its three files")
    _urls = {}
    for _n in _names:
        _fp = os.path.join(out, _n)
        _check(os.path.exists(_fp), fails, f"S-2 canary: the index lists {_n} and it was not written")
        if os.path.exists(_fp):
            _body = open(_fp, encoding="utf-8").read()
            _urls[_n] = _r.findall(r"<loc>([^<]*)</loc>", _body)
            # no <lastmod> is written on this desk, and none may appear as a side effect
            _check("<lastmod" not in _body, fails,
                   f"S-2 canary: {_n} carries a lastmod, which this change does not write")
    for _n in ("sitemap-priority.xml", "sitemap-archive.xml"):
        _check(len(_urls.get(_n, [])) > 0, fails,
               f"S-2 canary: {_n} parsed to no URLs, so the no-games check below proves nothing")
    # S-2b item 2 (Program 7, 13 October 2026): the week board's game pages are the product and
    # are in the priority sitemap. Every OTHER game page stays out, as S-2 ruled. The board is
    # the keys of the tree's own /data/conditions.json, which the build writes for the board.
    _cxp = os.path.join(out, "data", "conditions.json")
    _board = set(((json.load(open(_cxp, encoding="utf-8")) if os.path.exists(_cxp) else {})
                  .get("games") or {}).keys())
    for _n, _u in sorted(_urls.items()):
        _g = [x for x in _u if "/games/" in x
              and x.rsplit("/", 1)[-1].replace(".html", "") not in _board]
        _check(not _g, fails,
               f"S-2 canary: {_n} lists {len(_g)} per-game URL(s) off the week board, first {(_g or [''])[0]}")
    # THE OTHER DIRECTION: only the games left. Every player page the build wrote is still
    # offered, so a change that emptied the loop instead of narrowing it goes red here.
    _pdir = os.path.join(out, "players")
    _pb = sorted(f for f in (os.listdir(_pdir) if os.path.isdir(_pdir) else [])
                 if f.endswith(".html"))
    _arch = set(_urls.get("sitemap-archive.xml", []))
    _miss = [f for f in _pb if _origin + "players/" + f[:-5] not in _arch]
    _check(bool(_pb), fails, "S-2 canary: the build wrote no player pages, so the players "
           "check proves nothing")
    _check(not _miss, fails, f"S-2 canary: {len(_miss)} built player page(s) left the archive "
           f"sitemap, first {(_miss or [''])[0]}")
    _gdir = os.path.join(out, "games")
    _built = sorted(f for f in (os.listdir(_gdir) if os.path.isdir(_gdir) else [])
                    if f.endswith(".html"))
    if not _built:
        # an NFL off-season has no game pages, and a red here would stop the poller for months
        print("::warning::S-2 canary: this build holds no game pages, so the built-and-linked "
              "checks were not run")
    else:
        # S-5.4: Scores is paged by day; a game is linked from the page of its day, so read them all
        _scores = os.path.join(out, "scores.html")
        _sh = open(_scores, encoding="utf-8").read() if os.path.exists(_scores) else ""
        _sdir = os.path.join(out, "scores")
        for _sf in (sorted(os.listdir(_sdir)) if os.path.isdir(_sdir) else []):
            if _sf.endswith(".html"):
                _sh += open(os.path.join(_sdir, _sf), encoding="utf-8").read()
        for _f in _built:
            _check(os.path.getsize(os.path.join(_gdir, _f)) > 0, fails,
                   f"S-2 canary: game page {_f} was built empty")
            _check(f'href="/games/{_f}"' in _sh, fails,
                   f"S-2 canary: game page {_f} is built but no Scores page links it")
    return fails


def _game_link_canary(out=None):
    """Item 1 (6 October 2026): A LINK ON A BUILT PAGE TO A PAGE THAT IS NOT BUILT IS A RED.

    Game pages are built for the NFL only (box score and inactives), but every card on the
    board linked /games/<id>.html whatever its league, so a reader tapping a CFB, NBA, NHL,
    MLB, soccer or WNBA game got a 404: 38 on /scores.html on 6 October, found by the first
    cloud session. A link exists only where its page does. Two halves: the card renderers on
    fixtures (a CFB game must carry no /games/ link, an NFL game must), and every /games/
    href in the gate's own throwaway tree, which must resolve to a built file."""
    import re as _r
    import site_build as _sb
    fails = []
    def _g(lg, gid, state):
        return {"league": lg, "id": gid, "state": state, "status_short": "Final" if state == "post" else "",
                "start_utc": "2026-10-10T23:30:00Z", "network": "ABC",
                "away": {"abbr": "UGA", "full": "Georgia Bulldogs", "name": "Bulldogs",
                         "score": "21" if state == "post" else None},
                "home": {"abbr": "ALA", "full": "Alabama Crimson Tide", "name": "Crimson Tide",
                         "score": "24" if state == "post" else None}}
    for _lg in ("CFB", "NBA", "NHL", "MLB", "Soccer", "WNBA"):
        for _st in ("pre", "post"):
            _gm = _g(_lg, "9001", _st)
            for _nm, _html in (("card", _sb._tk_card(_gm, {}, items=[])),
                               ("fold", _sb._tk_fold(_gm, {}))):
                _check("/games/9001" not in _html, fails,
                       f"game link canary: a {_lg} {_st} {_nm} links /games/9001.html, a page "
                       f"that is built for the NFL only")
    for _nm, _html in (("card", _sb._tk_card(_g("NFL", "9002", "pre"), {}, items=[])),
                       ("fold", _sb._tk_fold(_g("NFL", "9002", "pre"), {}))):
        _check("/games/9002.html" in _html, fails,
               f"game link canary: an NFL {_nm} lost its game page link, so the rule is "
               f"eating every link")
    out = out or _built_tree()
    _check(bool(out), fails, "game link canary: the gate's own build failed, nothing below was checked")
    if not out:
        return fails
    _built = set()
    _gdir = os.path.join(out, "games")
    if os.path.isdir(_gdir):
        _built = {f[:-5] for f in os.listdir(_gdir) if f.endswith(".html")}
    _dead, _links = {}, 0
    for _root, _d, _fs in os.walk(out):
        for _f in _fs:
            if not _f.endswith(".html"):
                continue
            _pg = os.path.join(_root, _f)
            _body = open(_pg, encoding="utf-8", errors="replace").read()
            for _m in _r.finditer(r'href="/games/([^"#?/]+)\.html', _body):
                _links += 1
                if _m.group(1) not in _built:
                    _dead.setdefault(_m.group(1), set()).add(os.path.relpath(_pg, out))
    print(f"game link canary: {len(_built)} game page(s) built, {_links} /games/ link(s) read, "
          f"{len(_dead)} dead")
    _check(not _dead, fails,
           f"game link canary: {len(_dead)} /games/ link(s) point at a page that is not built, "
           f"first {sorted(_dead)[:3]} on {sorted(next(iter(_dead.values())))[:2] if _dead else ''}")
    return fails


def _report_link_canary():
    """RL-1 (19 October 2026): A REPORT ROW LINKS A GAME PAGE ONLY WHERE THIS BUILD WRITES IT.

    The first Monday after the first Saturday report turned the whole canary red: the conditions
    reports name last Saturday's FBS games, those games left the feed's board, their pages were
    not built, and the report pages still linked all 16. The S-3a rule is "a row links a game
    page only when the build wrote it". Here a report page, the home slot and a team conditions
    log are rendered from a fixture where one game has a built page and one does not: the built
    one must be linked, the unbuilt one must print in full with no /games/ link."""
    import site_build as _sb
    fails = []
    _was = getattr(_sb, "GAME_PAGE_IDS", set())
    try:
        _sb.GAME_PAGE_IDS = {"700001"}
        _fl = lambda i, lg: {"id": i, "league": lg, "href": f"/games/{i}.html",
                             "head": f"Head {i}.", "body": f"Body {i}."}
        _qt = lambda i, lg: {"id": i, "league": lg, "href": f"/games/{i}.html", "line": f"Line {i}."}
        _rep = {"id": "2026-01-01-tst", "title": "Test report", "lead": "Lead.", "card": "/share/x.png",
                "written_et": "", "stamp": "", "flagged": [_fl("700001", "NFL"), _fl("700002", "CFB")],
                "quiet": [_qt("700001", "NFL"), _qt("700002", "CFB")]}
        _pages = {"report page": (_sb.render_report_page(_rep, ""), ("Head 700002", "Line 700002")),
                  "home slot": (_sb.cr_slot(_rep), ("Head 700002",))}
        for _nm, (_html, _texts) in _pages.items():
            _check('href="/games/700001.html"' in _html, fails,
                   f"report link canary: the {_nm} dropped the link to a game page this build writes")
            _check("/games/700002" not in _html, fails,
                   f"report link canary: the {_nm} links a game page this build does not write")
            _check(all(_t in _html for _t in _texts), fails,
                   f"report link canary: the {_nm} dropped the text of the unlinked game")
        _tm = lambda i: {"id": i, "league": "NFL", "start_utc": "2026-10-15T00:15Z",
                         "away": {"name": "Aways", "abbr": "AWY"}, "home": {"name": "Homes", "abbr": "HOM"},
                         "tags": [{"kind": "alert", "text": "Test"}]}
        _lg = _sb._tms_log([_tm("700001"), _tm("700002")], "Homes")
        _check('href="/games/700001.html"' in _lg, fails,
               "report link canary: the team conditions log dropped the link to a game page this build writes")
        _check("/games/700002" not in _lg and 'data-log-gid="700002"' in _lg, fails,
               "report link canary: the team conditions log links a game page this build does not write, "
               "or dropped the row")
    finally:
        _sb.GAME_PAGE_IDS = _was
    return fails


def _n1_canary():
    """N-1 (21 November 2026): the runs stop failing and the stamps stop lying. scripts/n1_scores_test.py (an old reading is
    never drawn as current: the kickoff-passed card, the overtime card, the raw network code), scripts/n1_workflows_test.py
    (one trigger, one writer per file, a push that cannot land warns, the health gate's shape) and
    scripts/health_gate_test.py (the gate's rules on the November 21 snapshots). Helpers leave sys.modules again (U-11)."""
    import sys as _sys
    _sd = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts")
    _sys.path.insert(0, _sd)
    fails = []
    try:
        import n1_scores_test as _a
        import n1_workflows_test as _b
        import health_gate_test as _c
        for tag, mod in (("n1 scores", _a), ("n1 workflows", _b), ("n1 health", _c)):
            try:
                fails += [f"{tag}: " + f for f in mod.unit()]
            except Exception as e:                       # noqa: BLE001
                fails.append(f"{tag}: could not run [{type(e).__name__}: {str(e)[:120]}]")
    finally:
        for m in ("n1_scores_test", "n1_workflows_test", "health_gate_test", "health_gate"):
            _sys.modules.pop(m, None)
        if _sd in _sys.path:
            _sys.path.remove(_sd)
    return fails


def _register_canary(out=None, log=None):
    """Item 2: EVERY GENERATED PAGE IS IN EXACTLY ONE PLACE, A SITEMAP OR THE REGISTER.

    Read from the gate's own throwaway tree: the pages on disk, the three sitemap files the
    build wrote, and /data/deep-urls.json. Never both, never neither. A page in neither is an
    accident (the build made it and told nobody), a page in both means the register is lying
    about what it left out. The register's kind is checked too: "other" is a page whose
    absence from the sitemaps nobody decided.
    """
    import json as _j
    import re as _r
    import site_build as _sb
    fails = []
    out = out or _built_tree()
    log = log if log is not None else _BUILT.get("log", "")
    _check(bool(out), fails, "register canary: the gate's own build failed, so nothing below was checked")
    if not out:
        return fails
    _origin = "https://gocheckmysports.com"
    _rp = os.path.join(out, "data", "deep-urls.json")
    _check(os.path.exists(_rp), fails, "register canary: the build wrote no /data/deep-urls.json")
    if not os.path.exists(_rp):
        return fails
    try:
        _reg = _j.load(open(_rp, encoding="utf-8"))
    except ValueError as _e:
        return fails + [f"register canary: /data/deep-urls.json does not parse ({_e})"]
    _ents = _reg.get("entries") or []
    _check(_reg.get("count") == len(_ents), fails,
           f"register canary: the file says {_reg.get('count')} entries and carries {len(_ents)}")
    _st = _reg.get("stamp") or {}
    _check(bool(_st.get("commit")) and bool(_st.get("built")), fails,
           "register canary: the register carries no build stamp")
    _check(_st.get("commit") == _sb.BUILD_COMMIT, fails,
           f"register canary: the register is stamped {str(_st.get('commit'))[:12]}, not this "
           f"build's {str(_sb.BUILD_COMMIT)[:12]}")
    # the pages on disk, and what each sitemap file lists
    _pages = set()
    for _root, _d, _fs in os.walk(out):
        for _f in _fs:
            if _f.endswith(".html"):
                _pages.add(_sb._page_url(os.path.relpath(os.path.join(_root, _f), out)))
    _listed = set()
    for _n in ("sitemap-priority.xml", "sitemap-archive.xml", "news-sitemap.xml"):
        _fp = os.path.join(out, _n)
        _check(os.path.exists(_fp), fails, f"register canary: {_n} was not written")
        if os.path.exists(_fp):
            for _l in _r.findall(r"<loc>([^<]*)</loc>", open(_fp, encoding="utf-8").read()):
                _listed.add(_l[len(_origin):] or "/")
    _deep = set()
    for _e in _ents:
        _u = _e.get("url", "")
        _check(_u.startswith(_origin + "/"), fails, f"register canary: an entry's url is {_u!r}")
        _deep.add(_u[len(_origin):] or "/")
    _check(len(_pages) > 100 and len(_listed) > 100, fails,
           f"register canary: {len(_pages)} pages and {len(_listed)} sitemap URLs read, too few "
           f"for the checks below to mean anything")
    _both = sorted(_deep & _listed)
    _check(not _both, fails, f"register canary: {len(_both)} page(s) in a sitemap AND the "
           f"register, first {(_both or [''])[0]}")
    _neither = sorted(_pages - _listed - _deep)
    _check(not _neither, fails, f"register canary: {len(_neither)} page(s) in NEITHER a sitemap "
           f"nor the register, first {(_neither or [''])[0]}")
    _ghost = sorted(_deep - _pages)
    _check(not _ghost, fails, f"register canary: {len(_ghost)} register entr(ies) name no built "
           f"page, first {(_ghost or [''])[0]}")
    _check(len(_ents) == len(_deep), fails, "register canary: a URL is registered twice")
    for _e in _ents:
        _check(_e.get("kind") in _sb.DEEP_KINDS, fails,
               f"register canary: {_e.get('url')} has kind {_e.get('kind')!r}; nobody decided "
               f"to leave it out of the sitemaps")
        _lf = _e.get("linked_from")
        if _lf:
            _src = _lf[len(_origin):] or "/"
            _sp = os.path.join(out, "index.html" if _src == "/" else _src.lstrip("/") + ".html")
            _tgt = _e["url"][len(_origin):]
            _ok = os.path.exists(_sp) and (f'href="{_tgt}"' in open(_sp, encoding="utf-8").read()
                                          or f'href="{_tgt}.html' in open(_sp, encoding="utf-8").read())
            _check(_ok, fails, f"register canary: {_e['url']} says it is linked from {_lf}, "
                   f"which does not link it")
    # every game page the build wrote is a game entry
    _gdir = os.path.join(out, "games")
    # S-2b item 2: a week-board game page is in the priority sitemap, so it is NOT registered;
    # every other game page is deep and registered as a game.
    _cxp = os.path.join(out, "data", "conditions.json")
    _board = set(((json.load(open(_cxp, encoding="utf-8")) if os.path.exists(_cxp) else {})
                  .get("games") or {}).keys())
    for _f in (sorted(os.listdir(_gdir)) if os.path.isdir(_gdir) else []):
        _k = {e["url"]: e["kind"] for e in _ents}.get(f"{_origin}/games/{_f[:-5]}")
        _want = None if _f[:-5] in _board else "game"
        _check(_k == _want, fails, f"register canary: game page {_f} is registered as {_k!r}, "
               f"expected {_want!r}")
    # and the build log says the count, beside the sitemap counts
    _check(f"deep urls: {len(_ents)} in no sitemap" in log, fails,
           "register canary: the build log does not print the register's count")
    return fails


def _h6_hour_sweep():
    """CAUSE C: THE H-6 LINE WAS RIGHT AND THE FIXTURE WAS WRONG FOR FOUR HOURS A DAY.

    The Inactives poller failed 100 times from 2026-09-19 00:01Z to 2026-09-21 03:25Z on
    "a panel of 15 finals plus an upcoming game said '15 games today - 0 live now'". The
    fixture built "yesterday" as now-1day at 23:10 UTC, which is 7:10 PM Eastern of the
    PREVIOUS UTC day. Between 00:00Z and 03:59Z the Eastern date has not yet rolled, so those
    finals were TODAY on the reader's clock, and the line said so correctly. It healed at
    04:00Z with no commit because the Eastern date rolled, which is why nothing "fixed" it.
    The fixture was anchored in Eastern on 2026-09-21 (f4a1df1); this makes that permanent.

    Two things are proved here. The line is swept across all 24 hours on a summer date and
    a winter date, with the clock pinned, so no hour of the day can fail it again. And the
    legacy UTC-anchored fixture is run at 02:00Z and must STILL reproduce the poller's exact
    string, because a sweep that cannot reproduce the failure it exists for proves nothing.
    """
    import datetime as _d
    import re as _r
    import site_build as _sb
    fails = []
    _old = _sb._NOW_CACHE

    def _game(now, dd, state, anchor, tag):
        if anchor == "et":
            _et = now.astimezone(_sb._ET)
            _t = (_et + _d.timedelta(days=dd)).replace(
                hour=19, minute=10, second=0, microsecond=0).astimezone(_d.timezone.utc)
        else:   # the legacy fixture
            _t = (now + _d.timedelta(days=dd)).replace(hour=23, minute=10, second=0,
                                                       microsecond=0)
        return {"league": "MLB", "id": f"{tag}{dd}{state}{id(_t) % 9973}", "state": state,
                "status_short": "Final" if state == "post" else "",
                "start_utc": _t.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "away": {"abbr": "PHI", "name": "Phillies", "score": "4"},
                "home": {"abbr": "NYM", "name": "Mets", "score": "2"}}

    def _line(now, games):
        # the shipped path: the manifest's count line, built from the clock it is handed
        import build_manifest as _bmh
        return _bmh.count_line(_bmh.build(
            now, {"leagues": [{"league": "MLB", "games": games}],
                  "fetched_at": now.strftime("%Y-%m-%dT%H:%M:%SZ")}, None))
    try:
        for _day in ((2026, 10, 6), (2026, 1, 12)):
            for _hr in range(24):
                _now = _d.datetime(*_day, _hr, 25, tzinfo=_d.timezone.utc)
                _c = _line(_now, [_game(_now, -1, "post", "et", "f") for _ in range(15)]
                           + [_game(_now, 7, "pre", "et", "n")])
                # fifteen finals dated yesterday in Eastern and one game a week out: nothing
                # is today, and the manifest says what is next, by weekday
                _wd = (_now.astimezone(_sb._ET) + _d.timedelta(days=7)).strftime("%A")
                _check(_c == f"No games today \u00b7 1 game {_wd}", fails,
                       f"H-6 sweep: at {_now:%Y-%m-%d %H:%MZ} 15 finals plus an upcoming "
                       f"game said {_c!r}")
        # two games in play today, finals yesterday: the count is the date's
        _now = _d.datetime(2026, 10, 6, 20, 25, tzinfo=_d.timezone.utc)
        _c = _line(_now, [_game(_now, -1, "post", "et", "f") for _ in range(15)]
                   + [dict(_game(_now, 0, "in", "et", "l"), id=f"play{k}") for k in range(2)])
        _check(_c == "2 games today", fails,
               f"H-6 sweep: two games in play today were counted as {_c!r}")
        # the legacy fixture must still reproduce the poller's string at 02:00Z, and heal at
        # 05:00Z, or this sweep cannot fail for the reason it was written
        for _hr, _want in ((2, "15 games today"), (5, "No games today")):
            _now = _d.datetime(2026, 9, 20, _hr, 0, tzinfo=_d.timezone.utc)
            _c = _line(_now, [_game(_now, -1, "post", "utc", "f") for _ in range(15)]
                       + [_game(_now, 7, "pre", "utc", "n")])
            _check(_c.startswith(_want), fails,
                   f"H-6 sweep: the legacy fixture at {_hr:02d}:00Z said {_c!r}, not "
                   f"{_want!r}, so the sweep no longer reproduces Cause C")
    finally:
        _sb._NOW_CACHE = _old
    return fails


def _indexnow_canary(out=None, script=None):
    """IndexNow: the key file is exactly the key, and the submitter sends what it should.

    Read from the gate's own throwaway tree and scripts/indexnow.py with its network seams
    replaced by fixtures: no request leaves this process. The key is public by design.
    """
    import importlib.util as _iu
    import io as _io
    import contextlib as _cl
    fails = []
    _KEY = "75487c1df3b38a38ef2793600c7e7bf7"
    out = out or _built_tree()
    _check(bool(out), fails, "indexnow canary: the gate's own build failed, so nothing below was checked")
    if out:
        _kf = os.path.join(out, _KEY + ".txt")
        _check(os.path.exists(_kf), fails, f"indexnow canary: the build wrote no /{_KEY}.txt")
        if os.path.exists(_kf):
            _raw = open(_kf, "rb").read()
            _check(_raw == _KEY.encode(), fails,
                   f"indexnow canary: the key file holds {_raw!r}, not exactly the key (no newline)")
    _sp = script or os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts", "indexnow.py")
    _check(os.path.exists(_sp), fails, "indexnow canary: scripts/indexnow.py does not exist")
    if not os.path.exists(_sp):
        return fails
    _spec = _iu.spec_from_file_location("indexnow_under_test", _sp)
    _m = _iu.module_from_spec(_spec)
    _spec.loader.exec_module(_m)
    _check(_m.KEY == _KEY, fails, f"indexnow canary: the script's key is {_m.KEY!r}, not the family key")
    _check(_m.KEY_LOCATION == f"https://gocheckmysports.com/{_KEY}.txt", fails,
           f"indexnow canary: keyLocation is {_m.KEY_LOCATION!r}")
    _H = "https://gocheckmysports.com"
    _pages = {
        _H + "/sitemap.xml": (f"<sitemapindex><sitemap><loc>{_H}/a.xml</loc></sitemap>"
                              f"<sitemap><loc>{_H}/b.xml</loc></sitemap></sitemapindex>"),
        _H + "/a.xml": f"<urlset><url><loc>{_H}/one</loc></url><url><loc>{_H}/two</loc></url></urlset>",
        _H + "/b.xml": (f"<urlset><url><loc>{_H}/two</loc></url><url><loc>https://other.example/x"
                        f"</loc></url><url><loc>{_H}/three</loc></url></urlset>"),
    }
    _got = _m.sitemap_urls(lambda u: _pages[u])
    _check(_got == [_H + "/one", _H + "/two", _H + "/two", "https://other.example/x", _H + "/three"],
           fails, f"indexnow canary: the sitemap fixture parsed to {_got}")
    _one = {_H + "/sitemap.xml": f"<urlset><url><loc>{_H}/solo</loc></url></urlset>"}
    _check(_m.sitemap_urls(lambda u: _one[u]) == [_H + "/solo"], fails,
           "indexnow canary: a site with one sitemap and no index parsed wrongly")
    _sent = []

    def _ok(status):
        def _send(payload):
            _sent.append(payload)
            return status, "body-text"
        return _send
    _buf = _io.StringIO()
    with _cl.redirect_stdout(_buf):
        _rc = _m.main([], get=lambda u: _pages[u], send=_ok(200))
    _check(_rc == 0 and len(_sent) == 1, fails, f"indexnow canary: a clean send returned {_rc} with {len(_sent)} batch(es)")
    if _sent:
        _b = _sent[0]
        _check(_b.get("host") == "gocheckmysports.com" and _b.get("key") == _KEY
               and _b.get("keyLocation") == _m.KEY_LOCATION, fails,
               f"indexnow canary: the request body carries {sorted(_b)} with host {_b.get('host')!r}")
        _check(_b.get("urlList") == [_H + "/one", _H + "/two", _H + "/three"], fails,
               f"indexnow canary: the urlList is {_b.get('urlList')}, not the own-host URLs once each")
    _check("1 batch" in _buf.getvalue() or "batch 1: 3 URL(s), HTTP 200" in _buf.getvalue(), fails,
           f"indexnow canary: the run did not print the count and status: {_buf.getvalue()!r}")
    for _st in (202,):
        with _cl.redirect_stdout(_io.StringIO()):
            _check(_m.main([_H + "/x"], send=_ok(_st)) == 0, fails, f"indexnow canary: {_st} was treated as a failure")
    for _st in (400, 403, 422, 429):
        _b2 = _io.StringIO()
        with _cl.redirect_stdout(_b2):
            _rc = _m.main([_H + "/x"], send=_ok(_st))
        _check(_rc != 0, fails, f"indexnow canary: HTTP {_st} exited {_rc}, not non-zero")
        _check("body-text" in _b2.getvalue() and str(_st) in _b2.getvalue(), fails,
               f"indexnow canary: HTTP {_st} did not print the response body: {_b2.getvalue()!r}")
    # the workflow step exists and submits what the brief commit changed, after the deploy served
    _wf = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".github", "workflows",
                       "sports-news-brief.yml")
    _wt = open(_wf, encoding="utf-8").read() if os.path.exists(_wf) else ""
    _check("scripts/indexnow.py --content" in _wt and "name: IndexNow" in _wt, fails,
           "indexnow canary: sports-news-brief.yml has no IndexNow step")
    _check(_wt.find("name: IndexNow") > _wt.find("run: python3 deploy_check.py") > 0, fails,
           "indexnow canary: the IndexNow step does not come after the deploy check")
    _check("indexnow: submission refused or failed (advisory" in _wt and "::error::indexnow" not in _wt,
           fails, "indexnow canary: the IndexNow step is not advisory")
    # batches of at most 10,000
    _sent.clear()
    _many = [f"{_H}/p{n}" for n in range(10001)]
    with _cl.redirect_stdout(_io.StringIO()):
        _m.main(_many, send=_ok(200))
    _check([len(b["urlList"]) for b in _sent] == [10000, 1], fails,
           f"indexnow canary: 10,001 URLs went as {[len(b['urlList']) for b in _sent]}")
    return fails


def _trailer_canary():
    """Item 0 (6 October 2026): no attribution trailer of any kind in any commit message.

    Not Co-Authored-By, not Claude-Session, not Generated-with. The first Weather cloud
    session broke the law because a session reminder asked for the line; the owner's
    instruction takes precedence. This reads the messages of the commits a branch carries
    beyond origin/main and fails on a hit, and proves the reader on fixture messages first,
    so a reader that matches nothing cannot pass for a clean branch."""
    fails = []
    import commit_trailers as _ct
    clean = "docs: the count ruling (documents only)\n\nProduction builds only.\n"
    _check(_ct.hits(clean) == [], fails,
           "trailer canary: a clean message was flagged")
    for _line in ("Claude-Session: https://claude.ai/code/session_x",
                  "Co-Authored-By: Someone <a@b.c>",
                  "co-authored-by: Someone <a@b.c>",
                  "Generated with [Claude Code](https://claude.ai/code)",
                  "\U0001F916 Generated-with: a tool"):
        _check(_ct.hits("fix: a thing\n\nBody.\n\n" + _line + "\n") != [], fails,
               f"trailer canary: a message carrying {_line!r} was NOT flagged")
    _check(_ct.hits("fix: stop writing Co-Authored-By lines\n") == [], fails,
           "trailer canary: a subject that merely names the rule was flagged "
           "(only a trailer line counts)")
    # the real branch: every commit beyond origin/main, when the ref exists in this checkout
    bad = _ct.branch_hits()
    _check(not bad, fails,
           f"trailer canary: commit message(s) on this branch carry an attribution "
           f"trailer: {bad[:3]}")
    return fails


def _byline_date_canary():
    """H-5b (6 October 2026): THE BYLINE CARRIES THE DATE WHEN IT DIFFERS.

    A byline that shows only a time reads as today's. When the story's updated stamp falls
    on a different EASTERN date from its published stamp, the byline carries the date beside
    the time, in the format the site uses for dates elsewhere ("Sun, Oct 4"), so a reader on
    Tuesday reading a Sunday story sees Sunday. Same Eastern date, the byline is unchanged.
    The date is the Eastern date: the Cause C trap, a pair that crosses midnight UTC without
    crossing midnight ET, must NOT show a date, and the reverse pair must."""
    import site_build as _sb
    fails = []
    def _it(pub, upd=None):
        d = {"slug": "x", "title": "x", "published_utc": pub}
        if upd:
            d["updated_utc"] = upd
        return d
    _same = _sb.byline_stamp(_it("2026-10-04T23:30:00Z", "2026-10-04T23:50:00Z"))
    _check(_same == "7:30 PM ET", fails,
           f"H-5b canary: a story updated the same Eastern day changed its byline: {_same!r}")
    _none = _sb.byline_stamp(_it("2026-10-04T23:30:00Z"))
    _check(_none == "7:30 PM ET", fails,
           f"H-5b canary: a story with no updated stamp changed its byline: {_none!r}")
    _next = _sb.byline_stamp(_it("2026-10-04T23:30:00Z", "2026-10-06T14:00:00Z"))
    _check(_next == "Sun, Oct 4 \u00b7 7:30 PM ET", fails,
           f"H-5b canary: a story updated two days later does not show its date: {_next!r}")
    # crosses midnight UTC, not midnight ET: 7:30 PM and 10:00 PM on the same Eastern day
    _utc = _sb.byline_stamp(_it("2026-10-04T23:30:00Z", "2026-10-05T02:00:00Z"))
    _check(_utc == "7:30 PM ET", fails,
           f"H-5b canary: midnight UTC was read as a new day, the Cause C trap: {_utc!r}")
    # same UTC date, different Eastern date: 10 PM Sunday and 10 AM Monday
    _et = _sb.byline_stamp(_it("2026-10-05T02:00:00Z", "2026-10-05T14:00:00Z"))
    _check(_et == "Sun, Oct 4 \u00b7 10:00 PM ET", fails,
           f"H-5b canary: an Eastern date change inside one UTC date showed no date: {_et!r}")
    _check(_sb.byline_stamp({"slug": "x", "date": "2026-10-04"}) == "October 4, 2026", fails,
           "H-5b canary: a legacy story with a date only lost its dateline")
    return fails


def _sunday_slate_canary():
    """H-12 under a fixture: THE SUNDAY SLATE AT 1:30 PM ET, ANY DAY OF THE WEEK.

    The live check is Sunday 1:30 PM ET; this is the same instant on a fixture, with the
    clock the build reads pinned to it. Fixture `sunday-130pm-early-live`: four early-window
    games live (a tie in the fourth, a one-score game in the fourth, a four-point game in
    the second, a blowout in the fourth), the 4:05 and 4:25 games pending, the 8:20 night
    game pending. Asserted: live first in the scoreboard's urgency order, then the 4:05 and
    4:25 as the next window, the night game last; the header, the tab and the panel count
    each match the groups; and the Next line names the 4:05. Read through the real band
    and the real /scores page, not the sort function alone."""
    import datetime as _d
    import re as _r
    import site_build as _sb
    fails = []
    _et = _sb._ET
    def _u(et):
        return _d.datetime.fromisoformat(et).replace(tzinfo=_et).astimezone(_d.timezone.utc)
    def _g(a, h, kick, st, sa=None, sh=None, per=None):
        return {"league": "NFL", "id": a + h, "state": st, "period": per, "status_short": "",
                "start_utc": _u(kick).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "away": {"abbr": a, "score": sa, "name": a, "full": a},
                "home": {"abbr": h, "score": sh, "name": h, "full": h}}
    _games = [_g("CLS", "EARLY1", "2026-10-11T13:00", "in", "20", "17", 4),
              _g("TIE", "EARLY2", "2026-10-11T13:00", "in", "21", "21", 4),
              _g("MID", "EARLY3", "2026-10-11T13:00", "in", "14", "10", 2),
              _g("BLO", "EARLY4", "2026-10-11T13:00", "in", "38", "3", 4),
              _g("LATE", "ONE", "2026-10-11T16:05", "pre"),
              _g("LATE", "TWO", "2026-10-11T16:25", "pre"),
              _g("NIG", "HT", "2026-10-11T20:20", "pre")]
    _data = {"fetched_at": "2026-10-11T17:29:00Z", "leagues": [{"league": "NFL", "games": _games}]}
    import build_manifest as _bm12
    _was = (_sb._NOW_CACHE, _sb.SB_DATA, _sb.W2W_DATA, _sb.MANIFEST)
    _sb._NOW_CACHE = _u("2026-10-11T13:30")
    try:
        _sb.SB_DATA, _sb.W2W_DATA = _data, None
        _sb.MANIFEST = _bm12.build(_sb._build_now(), _data, None)
        _home = _sb.render_home([], "")
        _page = _sb.render_scores_page(_data, {}, "")
    except Exception as _e:
        return [f"H-12 canary: the Sunday 1:30 PM slate raised {type(_e).__name__}: {_e}"]
    finally:
        _sb._NOW_CACHE, _sb.SB_DATA, _sb.W2W_DATA, _sb.MANIFEST = _was
    # S-1 item 2: the shipped home is the week board. DECEMBER 15, 2026 (Jack: the most important games towards the
    # top): the home now reads in the Scores page's order, games in play first and the closest of them first. It was
    # kickoff order with ties by id, which put the 38-3 blowout over the tie. Each game once on each.
    _live = ["TIEEARLY2", "CLSEARLY1", "MIDEARLY3", "BLOEARLY4"]
    _ko = _live + ["LATEONE", "LATETWO", "NIGHT"]
    _hm = _r.findall(r'<article[^>]*class="tk-c[^"]*" data-gid="([^"]*)"', _home)
    _check(_hm == _ko, fails, f"H-12 canary: the home board at Sunday 1:30 PM is {_hm}, not {_ko}")
    _pg = _r.findall(r'<article class="tk-c[^"]*" data-gid="([^"]*)"', _page or "")
    _want = _live + ["LATEONE", "LATETWO", "NIGHT"]
    _check(_pg == _want, fails, f"H-12 canary: /scores order at Sunday 1:30 PM is {_pg}, not {_want}")
    # counts: the header reads the manifest's seven games today, on both pages
    for _name, _h in (("home", _home), ("scores", _page or "")):
        _hdr = _r.findall(r'class="sb-count" data-mf="count">([^<]*)', _h)
        _check(_hdr == ["7 games today"], fails,
               f"H-12 canary: the {_name} header reads {_hdr}, the slate is 7 games")
    _tabs = _r.findall(r'class="tk-tab wb-t[^"]*" data-day="([^"]*)"[^>]*>[^<]*(?:<small>(\d+)</small>)?', _home)
    _check(_tabs == [("all", ""), ("sun", "7")], fails,
           f"H-12 canary: the day tabs read {_tabs}, not Sunday 7")
    _wins = _r.findall(r'class="tk-tab" href="#win-([^"]*)">[^<]*<small>(\d+)</small>', _home)
    _check(_wins == [("1pm", "4"), ("late", "2"), ("night", "1")], fails,
           f"H-12 canary: the Sunday windows read {_wins}")
    # S-60: the league counts are the page's own list; the NFL tab reads the seven cards the page renders
    _lg = _r.findall(r'data-league="NFL" href="[^"]*">NFL<small>(\d+)</small>', _page or "")
    _check(_lg == ["7"], fails,
           f"H-12 canary: the NFL tab on /scores reads {_lg}, not the seven games the page renders")
    return fails


def _register_read_canary():
    """S-6 (6 October 2026): THE REGISTER READ FOR THE FIRST SEARCH CONSOLE EXPORT.

    scripts/register-read.mjs reads the two exports Jack makes (Performance, Pages; Indexing,
    Pages, indexed and not indexed) against the register and the sitemaps, and prints the
    four lists: every page with its class, the deep pages indexed anyway, the linked pages
    missing from the index, and the URLs the site does not know. Proved on fixture CSVs: the
    classes, a trailing slash and a query string matched to their page, a .html suffix, and
    a page with NO ROW counted as absent and never as zero."""
    import json as _j
    import subprocess as _sp
    fails = []
    fx = os.path.join(common.HERE, "fixtures", "search-console")
    script = os.path.join(common.HERE, "scripts", "register-read.mjs")
    base = ["node", script, "--register", os.path.join(fx, "register.json"),
            "--sitemaps", os.path.join(fx, "sitemap.xml"),
            "--performance", os.path.join(fx, "performance.csv"),
            "--indexed", os.path.join(fx, "indexed.csv"),
            "--not-indexed", os.path.join(fx, "not-indexed-discovered-currently-not-indexed.csv"),
            "--now", "2026-10-20T20:05:00Z", "--stdout"]
    if not os.path.exists(script):
        return [f"register read canary: {script} does not exist"]
    r = _sp.run(base + ["--json"], capture_output=True, text=True)
    if r.returncode != 0:
        return [f"register read canary: the reader exited {r.returncode}: {r.stderr[-300:]}"]
    d = _j.loads(r.stdout)
    pth = lambda rows: sorted(x["path"] for x in rows)
    _check(pth(d["unknowns"]) == ["/junk", "/mystery-page", "/weird-indexed"], fails,
           f"register read canary: unknowns are {pth(d['unknowns'])}")
    _check(pth(d["deepIndexed"]) == ["/articles/old-story", "/games/1"], fails,
           f"register read canary: deep pages indexed anyway are {pth(d['deepIndexed'])}")
    _check(pth(d["linkedMissing"]) == ["/articles/live-b", "/scores"], fails,
           f"register read canary: linked pages missing from the index are {pth(d['linkedMissing'])}")
    rows = {x["path"]: x for x in d["pages"]}
    _check(rows["/articles/live-a"]["class"] == "linked" and rows["/games/1"]["class"] == "deep",
           fails, "register read canary: a class is wrong")
    # a trailing slash and a query string are the same page; their rows add
    _check((rows["/articles/live-a"]["clicks"], rows["/articles/live-a"]["impressions"]) == (15, 390),
           fails, f"register read canary: the slash and query rows of live-a read "
                  f"{rows['/articles/live-a']['clicks']}/{rows['/articles/live-a']['impressions']}, not 15/390")
    # a real row of zero clicks is zero; a page with no row is absent, not zero
    _check(rows["/games/1"]["clicks"] == 0 and rows["/games/1"]["impressions"] == 4, fails,
           "register read canary: a real zero-click row did not read as 0")
    _check(rows["/scores"]["clicks"] is None and rows["/scores"]["impressions"] is None, fails,
           "register read canary: a page with no performance row was counted as zero")
    _check(rows["/scores"]["indexed"] == "absent", fails,
           "register read canary: a page in neither indexing export was not called absent")
    _check(rows["/articles/live-b"]["indexed"].startswith("not indexed"), fails,
           "register read canary: a not-indexed page lost its reason")
    _check("1,009" not in json_dumps_safe(d) and any(
        x["impressions"] == 1009 for x in d["unknowns"]), fails,
           "register read canary: a quoted 1,009 was not read as 1009")
    m = _sp.run(base, capture_output=True, text=True)
    md = m.stdout
    _check(m.returncode == 0 and "\u2014" not in md, fails,
           "register read canary: the report failed or carries an em dash")
    _check(md.find("## Unknown to the site") != -1
           and md.find("## Unknown to the site") < md.find("## Deep pages indexed anyway")
           < md.find("## Linked pages missing from the index"), fails,
           "register read canary: the report does not lead with the unknowns")
    _check("2026-10-20" in md and "ET" in md, fails,
           "register read canary: the report carries no dated ET stamp")
    return fails


def json_dumps_safe(d):
    import json as _j
    return _j.dumps(d)


def _edition_link_canary():
    """Sprint A, A4: "The Edition" links the newest Edition only inside 48 hours, else /archive."""
    import datetime as _d
    import site_build as sb
    fails = []
    now = _d.datetime(2026, 11, 8, 18, 0, tzinfo=_d.timezone.utc)
    ed = lambda day, t: {"category": "daily edition", "date": day, "published_utc": t, "id": "wrap-x"}
    for name, items, want in (
            ("an Edition 26 hours old", [ed("2026-11-07", "2026-11-07T16:00:00Z")], "/edition/2026-11-07.html"),
            ("the newest of two", [ed("2026-11-06", "2026-11-06T23:00:00Z"), ed("2026-11-07", "2026-11-07T23:00:00Z")],
             "/edition/2026-11-07.html"),
            ("an Edition 27 days old", [ed("2026-10-12", "2026-10-12T23:00:43Z")], "/archive.html"),
            ("no Edition", [{"category": "nfl", "published_utc": "2026-11-08T12:00:00Z"}], "/archive.html")):
        href, _it = sb.edition_link(items, now)
        if href != want:
            fails.append(f"edition link: {name} links {href}, expected {want}")
    was = sb.EDITION_HREF
    try:
        sb.EDITION_HREF, _ = sb.edition_link([ed("2026-10-12", "2026-10-12T23:00:43Z")], now)
        f = sb.footer()
        if "/edition/2026-10-12" in f or '<a href="/archive.html">The Edition</a>' not in f:
            fails.append("edition link: the footer's The Edition does not go to /archive.html with no fresh Edition")
    finally:
        sb.EDITION_HREF = was
    return fails


def _stale_module_canary():
    """Sprint A, A5: a module older than its cadence hides or names its empty state."""
    import datetime as _d
    import site_build as sb
    fails = []
    U = _d.timezone.utc
    was = (sb._NOW_CACHE, sb.SB_DATA, sb.CR_REPORTS)
    try:
        sb._NOW_CACHE = _d.datetime(2026, 11, 8, 23, 0, tzinfo=U)       # Sunday 6:00 PM ET
        row = lambda gid, head: {"id": gid, "head": head, "body": "x", "league": "NFL", "href": ""}
        thu = {"id": "2026-11-05-thu", "title": "Conditions report, Thursday Nov 5", "lead": "Jaguars at Ravens.",
               "written_at": "2026-11-05T18:54:00Z", "written_et": "Thu, Nov 5, 1:54 PM ET",
               "stamp": "Conditions by GoCheckMyWeather, from the National Weather Service. Forecasts issued "
                        "5:40 AM to 11:35 AM ET Tuesday, Nov 3.", "flagged": [row("JB", "Jaguars at Ravens.")]}
        sun_old = dict(thu, id="2026-11-08-sun", title="Conditions report, Sunday Nov 8",
                       written_at="2026-11-08T16:43:00Z", written_et="Sun, Nov 8, 11:43 AM ET")
        sun_new = dict(sun_old, issued_first_utc="2026-11-08T10:40:00Z", issued_last_utc="2026-11-08T15:00:00Z",
                       stamp="Conditions by GoCheckMyWeather, from the National Weather Service. Forecasts issued "
                             "5:40 AM to 10:00 AM ET Sunday, Nov 8.",
                       lead="Two games.", flagged=[row("JB", "Jaguars at Ravens."), row("DM", "Lions at Dolphins.")])
        g = lambda gid, st: {"id": gid, "league": "NFL", "state": st, "start_utc": "2026-11-08T18:00:00Z",
                             "away": {"abbr": "A"}, "home": {"abbr": "H"}}
        sb.SB_DATA = {"fetched_at": "2026-11-08T22:55:00Z",
                      "leagues": [{"league": "NFL", "games": [g("JB", "post"), g("DM", "pre")]}]}
        sb.CR_REPORTS = [thu, sun_old]
        html = sb.cr_slot(sb.cr_latest())
        for bad in ("Nov 5", "Nov 3"):
            if bad in html:
                fails.append(f"stale: the home report slot prints {bad!r} on a Nov 8 build")
        if html:
            fails.append("stale: a report from Tuesday's forecasts still fills the home slot on Sunday")
        sb.CR_REPORTS = [thu, sun_new]
        html = sb.cr_slot(sb.cr_latest())
        if "Lions at Dolphins" not in html:
            fails.append("stale: a report written today from today's forecasts does not show")
        if "Jaguars at Ravens" in html:
            fails.append("stale: the home report slot lists a game the board shows Final as upcoming")
        if "Two games." in html:
            fails.append("stale: the report's lead prints after a game it names left the list")
        wire = sb.render_wire([], "", sb._NOW_CACHE) or ""
        if sb.WIRE_EMPTY not in wire:
            fails.append("stale: an empty Wire window does not print its named empty state")
        old = [{"slug": f"s{i}", "title": f"t{i}", "published_utc": "2026-10-09T12:00:00Z", "date": "2026-10-09"}
               for i in range(4)]
        lane = sb._record_lane("media-rights", "Media rights", old, set(), page=True)
        if "Nothing new since Oct 9" not in lane:
            fails.append("stale: a Record lane quiet for a month does not say when it was last added to")
    except Exception as e:
        fails.append(f"stale: the module checks raised {type(e).__name__}: {e}")
    finally:
        sb._NOW_CACHE, sb.SB_DATA, sb.CR_REPORTS = was
    return fails


def _home_lead_canary():
    """Sprint A, A6: the home's lead is the day's Edition, else the Wire's three newest finals,
    else its named empty state, and it is always a headline."""
    import datetime as _d
    import site_build as sb
    fails = []
    U = _d.timezone.utc
    was = (sb._NOW_CACHE, sb.SB_DATA, sb.EDITION_HREF, sb.EDITION_LATEST)
    try:
        sb._NOW_CACHE = _d.datetime(2026, 11, 8, 23, 0, tzinfo=U)
        ed = {"category": "daily edition", "id": "wrap-pm-2026-11-08", "date": "2026-11-08",
              "published_utc": "2026-11-08T22:40:00Z", "title": "The Evening Brief: a test",
              "bottom_line": "The bottom line of the day.",
              "sources": [{"title": f"Story {i}", "url": f"/articles/s{i}.html"} for i in range(5)]}
        g = lambda gid, lg, st, k, sa, sh: {"id": gid, "league": lg, "state": st, "start_utc": k,
                                            "away": {"abbr": "A" + gid, "score": sa}, "home": {"abbr": "H" + gid, "score": sh}}
        games = [g("1", "CFB", "post", "2026-11-08T17:00:00Z", "21", "14"),
                 g("2", "NFL", "post", "2026-11-08T18:00:00Z", "24", "20"),
                 g("3", "NFL", "post", "2026-11-08T21:05:00Z", "17", "10"),
                 g("4", "CFB", "post", "2026-11-08T15:00:00Z", "3", "0"),
                 g("5", "NFL", "pre", "2026-11-09T01:20:00Z", None, None)]
        sb.SB_DATA = {"fetched_at": "2026-11-08T22:55:00Z", "leagues": [
            {"league": "NFL", "games": [x for x in games if x["league"] == "NFL"]},
            {"league": "CFB", "games": [x for x in games if x["league"] == "CFB"]},
            {"league": "NBA", "games": [g("9", "NBA", "post", "2026-11-08T22:30:00Z", "101", "99")]}]}
        sb.EDITION_HREF, sb.EDITION_LATEST = sb.edition_link([ed], sb._NOW_CACHE)
        h = sb.home_lead([ed])
        if 'data-lead="edition"' not in h or "The Evening Brief: a test" not in h \
                or "The bottom line of the day." not in h or h.count("/articles/s") != 3:
            fails.append("lead: a fresh Edition does not lead with its headline, Bottom Line and three links")
        sb.EDITION_HREF, sb.EDITION_LATEST = sb.edition_link([], sb._NOW_CACHE)
        h = sb.home_lead([])
        if 'data-lead="finals"' not in h or h.count("<li>") != 3:
            fails.append("lead: with no Edition the lead is not the Wire's three newest finals")
        elif not (h.index("A3") < h.index("A2") < h.index("A1")) or "A4" in h or "A9" in h:
            fails.append("lead: the finals are not the three newest board finals, newest first")
        if "kickoff" in h or ("Final, " not in h and "Final as of" not in h):
            fails.append("lead: the finals print without their state, or still call a final a kickoff")
        sb.SB_DATA = {"fetched_at": "2026-11-08T22:55:00Z", "leagues": []}
        h = sb.home_lead([])
        if 'data-lead="empty"' not in h or sb.WIRE_EMPTY not in h:
            fails.append("lead: with no Edition and no final the lead does not name its empty state")
        if '<h2 class="cr-h">' not in h:
            fails.append("lead: the empty lead is not headline-shaped")
    except Exception as e:
        fails.append(f"lead: the lead checks raised {type(e).__name__}: {e}")
    finally:
        sb._NOW_CACHE, sb.SB_DATA, sb.EDITION_HREF, sb.EDITION_LATEST = was
    return fails


def _rain_and_windows_canary():
    """Sprint A: every rain plate reads the kickoff hour's chance, 0 to 100 or the plate fails;
    the kickoff windows note is computed for the day it sits under."""
    import datetime as _d
    import re as _re
    import site_build as sb
    fails = []
    U = _d.timezone.utc
    was = (sb._NOW_CACHE, sb.cx_entry)
    try:
        for v, want in ((130, None), (101, None), (-1, None), (63, 63), (0, 0), (100, 100), (3.4, 3)):
            if sb.cx_pct(v, "canary") != want:
                fails.append(f"rain: a precipitation chance of {v} reads {sb.cx_pct(v, 'canary')}, expected {want}")
        g = {"id": "DETMIA", "league": "NFL", "state": "pre", "start_utc": "2026-11-15T18:00:00Z",
             "away": {"abbr": "DET", "name": "Lions"}, "home": {"abbr": "MIA", "name": "Dolphins"}}
        ent = lambda pop, peak: {"id": "DETMIA", "status": "forecast", "words": {},
                                 "kickoff_hour": {"temp_f": 63, "wind_mph": 9, "pop_pct": pop},
                                 "flags": {"precip": {"on": False, "max_pct": peak}}, "hours": []}
        for pop, peak, want in ((3, 63, "3%"), (130, 101, "n/a")):
            sb.cx_entry = lambda _g, e=ent(pop, peak): e
            row, card = sb.wall_row(g), sb.sbc_card(g, {})
            cells = _re.findall(r'class="wl-pl[^"]*">([^<]*)<', row)
            if len(cells) < 5 or cells[4] != want:
                fails.append(f"rain: the wall tile for a kickoff chance of {pop} reads {cells[4:5]}, expected {want!r}")
            rplate = _re.search(r'Rain</[^>]+>\s*(?:<[^>]+>\s*)*([^<]+)<', card)
            if not rplate or rplate.group(1).strip() != want:
                fails.append(f"rain: the card's rain plate for a kickoff chance of {pop} reads "
                             f"{rplate.group(1).strip() if rplate else None!r}, expected {want!r}")
            if "130" in row + card or "101%" in row + card:
                fails.append("rain: a percentage over 100 reached a plate")
        sb._NOW_CACHE = _d.datetime(2026, 11, 11, 15, 0, tzinfo=U)     # Wednesday
        sat = _d.date(2026, 11, 14)
        gs = [{"start_utc": f"2026-11-14T{h}:00:00Z"} for h in ("17", "17", "20", "23")] + \
             [{"start_utc": "2026-11-11T23:00:00Z"}]
        orn = sb._sb_ornament(gs, sat)
        lab = _re.search(r'aria-label="([^"]*)"', orn)
        if not lab or lab.group(1) != "Kickoff windows Saturday: 3 windows, busiest carries 2 games.":
            fails.append(f"windows: Saturday's band note reads {lab.group(1) if lab else None!r}")
    except Exception as e:
        fails.append(f"rain: the plate checks raised {type(e).__name__}: {e}")
    finally:
        sb._NOW_CACHE, sb.cx_entry = was
    return fails


def layer1_canary():
    fails = []
    fails.extend(_run(FIXTURE_TEST, "conflict", lambda: _conflict_canary()))   # U-13
    fails.extend(_run(FIXTURE_TEST, "trailer", lambda: _trailer_canary()))    # 6 October 2026: no attribution trailers
    fails.extend(_run(FIXTURE_TEST, "workflow", lambda: _workflow_canary()))   # Cause A of the 29 September audit
    import jobs_canary as _jc
    fails.extend(_run(FIXTURE_TEST, "jobs", lambda: _jc.jobs_canary()))    # S-1 item 3: the desk's jobs (12 October 2026)
    import cadence as _cad
    fails.extend(_run(FIXTURE_TEST, "cadence", lambda: _cad.canary()))        # Sprint A, A2: when the site rebuilds for scores
    import beauty_canary as _bec
    fails.extend(_run(FIXTURE_TEST, "beauty", _bec.beauty_canary))            # S-DONE point 10: today's games first, the windows named, the wall's plate
    import order_canary as _orc
    fails.extend(_run(FIXTURE_TEST, "order", _orc.order_canary))              # December 15, 2026: the biggest games first, a day's order, the bowls' names
    import offseason_canary as _ofc
    fails.extend(_run(FIXTURE_TEST, "offseason", _ofc.offseason_canary))      # December 16, 2026: football all year, the weeks with no game
    import ufl_canary as _ufc
    fails.extend(_run(FIXTURE_TEST, "ufl", _ufc.ufl_canary))      # December 16, 2026: football all year, the UFL on the board
    fails.extend(_run(FIXTURE_TEST, "words", _orc.words_canary))              # December 15, 2026: the count, the carriers, the Wire's and the lead's times
    import current_canary as _cuc
    fails.extend(_run(FIXTURE_TEST, "current", _cuc.current_canary))          # S-DONE point 7: the fantasy week by date; the stale-lane rule
    import edition_check as _edc
    fails.extend(_run(FIXTURE_TEST, "edition check", lambda: _edc.canary()))        # Sprint A, A3: one missed slot warns, it does not error
    fails.extend(_run(FIXTURE_TEST, "edition link", lambda: _edition_link_canary()))   # Sprint A, A4: the Edition link resolves at build
    fails.extend(_run(FIXTURE_TEST, "stale module", lambda: _stale_module_canary()))   # Sprint A, A5: the stale-module rule
    fails.extend(_run(FIXTURE_TEST, "home lead", lambda: _home_lead_canary()))   # Sprint A, A6: the home's lead
    fails.extend(_run(FIXTURE_TEST, "rain and windows", lambda: _rain_and_windows_canary()))   # Sprint A: rain plates 0 to 100, windows by day
    import small_canary as _sm
    fails.extend(_run(FIXTURE_TEST, "small", lambda: _sm.small_canary()))   # S-1 item 4: the small truths
    fails.extend(_run(FIXTURE_TEST, "poller alarm", lambda: _poller_alarm_canary()))   # 11 October: a red poller gate fails once
    fails.extend(_run(FIXTURE_TEST, "us date", lambda: _us_date_canary()))
    # FIRST, because it is the cheapest and it catches the class that took two
    # desks down while every other canary here stayed green.
    fails.extend(_run(FIXTURE_TEST, "undefined name", lambda: _undefined_name_canary()))
    fails.extend(_run(FIXTURE_TEST, "one definition", lambda: _one_definition_canary()))
    # PORTED FROM THE NEWS DESK 2026-08-29: catches two classes that shipped
    # on every desk and were invisible to every other check here, duplicate
    # slugs (two files silently sharing one URL) and circular or
    # self-referential update_of left behind by a retirement.
    fails.extend(_run(FIXTURE_TEST, "corpus integrity", lambda: _corpus_integrity_canary()))
    cfg = common.load_config()

    # config + models
    for stage in ("editor", "verifier", "writer"):
        mc = cfg["models"].get(stage, {})
        _check(mc.get("model"), fails, f"config: models.{stage}.model missing")
        for bad in ("temperature", "top_p", "top_k"):
            _check(bad not in mc, fails, f"config: models.{stage} sets '{bad}' (rejected by the model API)")
    _check(cfg["publish"]["require_human_approval"] is True, fails,
           "config: publish.require_human_approval must be true (the human gate is load-bearing)")
    _check("REJECT" in cfg["publish"]["never_publish_verdict"], fails,
           "config: REJECT must be in never_publish_verdict")

    # shill rules
    rules = shill_mod.load_rules()
    _check(rules.get("tells"), fails, "shill_rules: no tells")
    for t in rules.get("tells", []):
        for f in ("id", "pattern", "weight", "reason"):
            _check(f in t, fails, f"shill_rules: tell missing '{f}': {t.get('id','?')}")

    # prompts carry their guardrails
    guards = {
        "editor.md": ["shill", "rank", "JSON"],
        "verifier.md": ["VERIFIED", "NEEDS-HUMAN-REVIEW", "REJECT", "adversarial"],
        "researcher.md": ["brief", "confidence", "bear_case", "unconfirmed", "thin"],
        "writer.md": ["DRAFT", "betting advice", "human take", "human_take", "brief",
                      "never pad", "what to watch"],
        "approver.md": ["APPROVE", "REJECT", "accuracy", "balance", "clarity", "compliance",
                        "smuggled"],
        "wrap.md": ["voice of reason", "what to watch", "never what to do", "no em dashes",
                    "todays_stories", "desk_boards"],
    }
    for name, toks in guards.items():
        try:
            text = common.load_prompt(name)
        except Exception as e:
            fails.append(f"prompt {name}: cannot read ({e})")
            continue
        low = text.lower()
        for tk in toks:
            _check(tk.lower() in low, fails, f"prompt {name}: missing guardrail token '{tk}'")

    # shill belt canary: a tout post is rejected; a sportsbook promo item is flagged
    # (but not auto-rejected); a primary-source item is clean
    tout = {"headline": "Lock of the day: guaranteed winner tonight, don't miss",
            "snippet": "promo code bonus bets, risk-free bet before the line moves",
            "source": "x", "source_tier": "unknown", "url": "http://x"}
    promo = {"headline": "New sportsbook offers promo code bonus bets for the playoffs",
             "snippet": "", "source": "dealsite", "source_tier": "aggregator", "url": "http://d"}
    real = {"headline": "NFL suspends Acme Falcons cornerback six games for wagering policy violation",
            "snippet": "", "source": "NFL", "source_tier": "primary", "url": "http://nfl"}
    shill_mod.annotate([tout, promo, real], rules)
    _check(tout["shill_rejected"] is True
           and tout["shill_score"] >= rules["thresholds"]["reject_score"], fails,
           f"shill canary: tout post not rejected (score={tout['shill_score']})")
    _check(promo["shill_score"] >= rules["thresholds"]["flag_score"], fails,
           f"shill canary: sportsbook promo item not flagged (score={promo['shill_score']})")
    _check(real["shill_rejected"] is False and real["shill_score"] == 0, fails,
           f"shill canary: primary-source item wrongly flagged (score={real['shill_score']})")

    # dedupe canary: two near-identical headlines collapse
    import aggregate
    dup = [
        {"headline": "NBA suspends Acme Rockets guard ten games over wagering violation",
         "source": "A", "source_tier": "primary", "url": "u1", "timestamp": "", "snippet": ""},
        {"headline": "NBA suspends Acme Rockets guard ten games over wagering violation, team plans appeal",
         "source": "B", "source_tier": "major", "url": "u2", "timestamp": "", "snippet": ""},
        {"headline": "Yankees ace throws first no-hitter of the season",
         "source": "C", "source_tier": "major", "url": "u3", "timestamp": "", "snippet": ""},
    ]
    clusters = aggregate.dedupe(dup, cfg)
    _check(len(clusters) == 2, fails, f"dedupe canary: expected 2 clusters, got {len(clusters)}")

    # S-L1 STANDINGS: A TABLE OF ZEROS IS NOT A STANDING. The upstream endpoint answers
    # for the season it thinks is current, and in September that is the 2026-27 NBA and
    # NHL seasons: thirty teams at 0-0. Rendering that looks like a result and breaks the
    # desk's oldest law. standings._played is the guard; this proves it both ways, so a
    # refactor that "simplifies" it fails here rather than on the page.
    import standings as _st
    def _ent(w, l, t="0"):
        return {"stats": [{"name": "wins", "displayValue": w},
                          {"name": "losses", "displayValue": l},
                          {"name": "ties", "displayValue": t}],
                "team": {"displayName": "Acme Rockets", "abbreviation": "ACM"}}
    _check(not _st._played(_ent("0", "0")), fails,
           "standings canary: a 0-0 row was treated as a played standing")
    _check(_st._played(_ent("1", "0")), fails,
           "standings canary: a 1-0 row was not treated as played")
    _check(_st._played(_ent("0", "1")), fails,
           "standings canary: an 0-1 row was not treated as played")
    _check(not _st._played({"stats": [], "team": {}}), fails,
           "standings canary: a row with no stats was treated as played")
    # and the committed file must never carry a group in which nobody has played
    _stf = _st.load()
    if _stf:
        _bad = [f'{lg["league"]} {g["name"]}'
                for lg in (_stf.get("leagues") or []) for g in lg["groups"]
                if not any(str(r.get("wins") or "0") != "0" or str(r.get("losses") or "0") != "0"
                           or str(r.get("ties") or "0") != "0" for r in g["rows"])]
        _check(not _bad, fails,
               f"standings canary: group(s) with no games played were written: {_bad[:3]}")

    # S-L2 TEAM PAGES: THE KEY FACT IS NOT THE SUBJECT. The first cut matched a team's
    # full name anywhere in a story's summary fields and put a 49ers story on the Titans
    # page, because the key fact named the Titans as the opponent. A page about a team
    # takes the claim from the headline or the dek. This is the same family as the
    # nickname rule below it and the tag-integrity case under that: a name appearing
    # somewhere in a story is not a statement about what the story is about.
    import site_build as _sb
    _sf = {"slug": "shanahan-preseason", "title": "Shanahan to coach preseason opener",
           "dek": "San Francisco 49ers head coach Kyle Shanahan intends to coach the "
                  "team's preseason opener.",
           "key_fact": "Shanahan intends to coach the 49ers' preseason opener Thursday "
                       "against the Tennessee Titans.",
           "published_utc": "2026-08-01T00:00:00Z"}
    _real = {"slug": "titans-sign", "title": "Tennessee Titans sign veteran guard",
             "dek": "The move fills the interior line.",
             "published_utc": "2026-08-02T00:00:00Z"}
    _sb._page_reset()
    _got = [i["slug"] for i in _sb._team_stories("Tennessee Titans", "Titans",
                                                 [_sf, _real])]
    _check("shanahan-preseason" not in _got, fails,
           "team-page canary: a story matched on a team named only in its key fact")
    _check("titans-sign" in _got, fails,
           "team-page canary: a story about the team was not matched")
    # and the nickname rule the game page learned: a nickname counts in a headline only
    _nick = {"slug": "tv-ratings", "title": "Sunday night ratings climb",
             "dek": "The broadcast drew 25.7M viewers, with the Bills game leading.",
             "published_utc": "2026-08-03T00:00:00Z"}
    _sb._page_reset()
    _check("tv-ratings" not in [i["slug"] for i in
                                _sb._team_stories("", "Bills", [_nick])], fails,
           "team-page canary: a nickname in a dek was treated as the subject")

    # B-1: THE ORDERING LAW. One function decides it for the band, the scoreboard and
    # the strip: live by urgency, then anything kicking off inside the hour, then
    # today's finals, then the rest of upcoming, then older finals, with a delayed game
    # at the end of the bucket it came from.
    import datetime as _dtb
    _ETb = _sb._ET

    def _gb(lg, a, h, kick_et, st, sa=None, sh=None, per=None, short=""):
        _k = _dtb.datetime.fromisoformat(kick_et).replace(tzinfo=_ETb) \
                  .astimezone(_dtb.timezone.utc)
        return {"league": lg, "id": a + h, "state": st, "period": per,
                "status_short": short,
                "start_utc": _k.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "away": {"abbr": a, "score": sa}, "home": {"abbr": h, "score": sh}}

    def _ordb(games, when):
        _n = _dtb.datetime.fromisoformat(when).replace(tzinfo=_ETb) \
                  .astimezone(_dtb.timezone.utc)
        return [x["away"]["abbr"] for x in
                sorted(games, key=lambda q: _sb._sb_sort_key_in_league(q, _n))]

    # Sunday 4:30: the slate live, one game kicking at 4:25 already gone, a final from
    # the morning, and tonight's game hours away.
    _sun = [_gb("NFL", "BLOW", "OUT", "2026-09-20T13:00", "in", "38", "3", 4),
            _gb("NFL", "CLOSE", "GAME", "2026-09-20T13:00", "in", "20", "17", 4),
            _gb("NFL", "TIED", "LATE", "2026-09-20T13:00", "in", "21", "21", 4),
            _gb("NFL", "SOON", "KICK", "2026-09-20T17:20", "pre"),
            _gb("NFL", "MORN", "FINAL", "2026-09-20T09:30", "post", "17", "14"),
            _gb("NFL", "NIGHT", "GAME", "2026-09-20T20:20", "pre")]
    _o = _ordb(_sun, "2026-09-20T16:30")
    _check(_o[0] == "TIED", fails,
           f"B-1 canary: the closest live game did not lead: {_o}")
    _check(_o.index("BLOW") > _o.index("CLOSE"), fails,
           f"B-1 canary: a blowout outranked a one-score game: {_o}")
    _check(_o.index("SOON") < _o.index("MORN"), fails,
           f"B-1 canary: a game kicking inside the hour ranked below a final: {_o}")
    _check(_o.index("MORN") < _o.index("NIGHT"), fails,
           f"B-1 canary: today's final ranked below a fixture hours away: {_o}")

    # Sunday 9 AM: nothing live, last night's final still holds above today's slate.
    _morn = [_gb("NFL", "LAST", "NIGHT", "2026-09-19T20:15", "post", "24", "21"),
             _gb("NFL", "ONE", "PM", "2026-09-20T13:00", "pre")]
    _check(_ordb(_morn, "2026-09-20T09:00")[0] == "LAST", fails,
           "B-1 canary: on Sunday morning last night's final did not lead")
    # and by 12:30 the 1 PM game is inside the hour and takes it
    _check(_ordb(_morn, "2026-09-20T12:30")[0] == "ONE", fails,
           "B-1 canary: at 12:30 the 1 PM game did not take the lead from the final")

    # A delayed game sits at the end of the live bucket, not among the games that are on.
    _dly = [_gb("NFL", "RAIN", "DELAY", "2026-09-20T13:00", "in", "0", "0", 1,
                "Delayed"),
            _gb("NFL", "PLAY", "ING", "2026-09-20T13:00", "in", "10", "7", 2)]
    _check(_ordb(_dly, "2026-09-20T14:00")[0] == "PLAY", fails,
           "B-1 canary: a delayed game ranked above a game in progress")

    # Thursday 7:30, and the line between the two rules. WITHIN a tab, live beats
    # upcoming, so live baseball leads the baseball board; it is the MARQUEE that an
    # imminent marquee-league game takes, which is M-20 and lives in the picker, not in
    # this sort. Asserting the sort here would have been asserting the wrong rule.
    _thu = [_gb("MLB", "LIVE", "BALL", "2026-09-17T19:10", "in", "2", "1", 5),
            _gb("NFL", "DET", "BUF", "2026-09-17T20:15", "pre")]
    _check(_ordb(_thu, "2026-09-17T19:30")[0] == "LIVE", fails,
           "B-1 canary: within a tab a live game did not outrank an upcoming one")
    _mq_thu = _sb._sb_marquee_pick(
        _thu, _dtb.datetime.fromisoformat("2026-09-17T19:30").replace(tzinfo=_ETb)
                   .astimezone(_dtb.timezone.utc))
    _check(_mq_thu and _mq_thu["away"]["abbr"] == "DET", fails,
           "B-1 canary: the marquee did not go to the imminent NFL game (M-20)")

    # netlify_ignore decides whether a deploy runs AT ALL, and it had no test on either
    # desk, though its own docstring says "Pure, so the test below is the whole proof".
    # What it got wrong was the case with no test to catch it: an empty diff read as
    # "nothing to do", when an empty diff means a scheduled or hook build and this
    # desk's board refetches at build time. A-1's hooks were being declined here.
    import netlify_ignore as _ni
    import datetime as _dw
    _sk, _wy = _ni.decide([])
    _check(_sk is False, fails,
           f"netlify ignore canary: a build with no changed files was SKIPPED, which "
           f"is every scheduled refresh and every A-1 hook ping: {_wy}")
    _check(_ni.decide(None)[0] is False, fails,
           "netlify ignore canary: a build that cannot be diffed was skipped; every "
           "unclear case must resolve to building")
    _check(_ni.decide(["site_build.py"])[0] is False, fails,
           "netlify ignore canary: a change to the generator did not build")
    _q = _dw.datetime(2026, 9, 22, 8, 0, tzinfo=_dw.timezone.utc)
    _check(_ni.in_posting_window(_q) is False, fails,
           "netlify ignore canary: the quiet-hours fixture is inside a posting window, "
           "so the checks below prove nothing")
    _check(_ni.decide(["site/data/inactives/x.json"], _q)[0] is True, fails,
           "netlify ignore canary: an inactives snapshot outside every posting window "
           "now builds, so the fix just switched the file off")
    _check(_ni.decide(["ledger.json"], _q)[0] is True, fails,
           "netlify ignore canary: an ops-ledger row now builds")
    # U-11 (24 September 2026): a commit that changes nothing in the published tree does
    # not build the site. Two handoff commits on 22 September each spent a production
    # deploy on a file that changes no pixel.
    for _d in ["HANDOFF.md", "docs/HANDOFF.md", "README.md", "netlify_ignore.py",
               "shots/x.png", "docs/notes/a.md",
               # Item 0 (6 October 2026) added .claude/settings.json and its documents-only
               # merge BUILT the site: this list did not know the directory.
               ".claude/settings.json",
               # S-DONE: a reviewer's screenshot and a report's screenshot (S-61 left four uncommitted
               # because review/ built the site)
               "review/s-done/home-375.png", "docs/REPORTS/S-DONE-shots/home-375-before.png"]:
        _check(_ni.decide([_d], _q)[0] is True, fails,
               f"netlify ignore canary (U-11): {_d} built the site, and it cannot change "
               f"a pixel of it")
    _check(_ni.decide(["HANDOFF.md", "docs/a.md"], _q)[0] is True, fails,
           "netlify ignore canary (U-11): a commit of nothing but documents built")
    # AND THE OTHER HALF, which is the half that costs a reader if it is wrong: one real
    # file among the documents must still build.
    _check(_ni.decide(["HANDOFF.md", "site_build.py"], _q)[0] is False, fails,
           "netlify ignore canary (U-11): the generator changed and the build was SKIPPED "
           "because a handoff file was in the same commit")
    _check(_ni.decide(["site_build.py"], _q)[0] is False, fails,
           "netlify ignore canary (U-11): a generator change was skipped")
    _check(_ni.decide(["review/s-done/home-375.png", "site_build.py"], _q)[0] is False, fails,
           "netlify ignore canary (S-DONE): a generator change was skipped because a screenshot rode with it")
    _check(_ni.decide(["site/reports/conditions/2026-11-26.json"], _q)[0] is False, fails,
           "netlify ignore canary (S-DONE): a conditions report (site/reports/, a published page) did not build")
    _check(_ni.decide(["site/publish/index.html"], _q)[0] is False, fails,
           "netlify ignore canary (U-11): a published page changed and did not build")
    _check(_ni.decide(["site/data/scoreboard.json"], _q)[0] is False, fails,
           "netlify ignore canary (U-11): board data changed and did not build")
    # S-DONE: the re-read. A push that carries only the board's live parts is a number changing, not a
    # deploy (about 150 of them on a Saturday); the same push with the build's snapshot is a due build.
    _live = ["site/data/live/home.json", "site/data/live/scores.json", "site/data/live/scoreboard.json"]
    _check(_ni.decide(_live, _q)[0] is True, fails,
           "netlify ignore canary (S-DONE): a re-read of the board (site/data/live/ only) built the site; "
           "every five minutes through a game window that is the team's deploy allowance")
    _check(_ni.decide(_live + ["site/data/scoreboard.json"], _q)[0] is False, fails,
           "netlify ignore canary (S-DONE): a due score build (the snapshot with the re-read) was SKIPPED")
    _check(_ni.decide(_live + ["site_build.py"], _q)[0] is False, fails,
           "netlify ignore canary (S-DONE): a generator change was skipped because a re-read rode with it")
    _check(_ni.is_doc("site/data/x.md") is False, fails,
           "netlify ignore canary (U-11): a markdown file INSIDE the published tree was "
           "treated as a document; it can be served")

    fails.extend(_run(FIXTURE_TEST, "stamp", lambda: _stamp_canary()))   # Cause B: it builds its own tree now
    fails.extend(_run(FIXTURE_TEST, "sitemap", lambda: _sitemap_canary()))   # S-2: games stay built and linked, out of the sitemaps
    fails.extend(_run(FIXTURE_TEST, "register", lambda: _register_canary()))   # Item 2: every page is in a sitemap or the register
    fails.extend(_run(FIXTURE_TEST, "byline date", lambda: _byline_date_canary()))   # H-5b
    fails.extend(_run(FIXTURE_TEST, "sunday slate", lambda: _sunday_slate_canary()))   # H-12 under a fixture
    import truth_canary as _tc
    fails.extend(_run(FIXTURE_TEST, "truth", lambda: _tc.truth_canary()))   # S-1 item 0: one truth for counts and stamps
    import s60_canary as _s60c0
    fails.extend(_run(FIXTURE_TEST, "s60", lambda: _s60c0.s60_canary()))   # S-60: Live, Upcoming and Final, honest cards, one count
    import watch_canary as _wc
    fails.extend(_run(FIXTURE_TEST, "watch", lambda: _wc.watch_canary()))   # S-1 item 1: Where to Watch by day and window
    import home_canary as _hc
    fails.extend(_run(FIXTURE_TEST, "home", lambda: _hc.home_canary()))   # S-1 item 2: the home is the week board
    import conditions_canary as _cxc
    fails.extend(_run(FIXTURE_TEST, "conditions", lambda: _cxc.conditions_canary()))   # S-2b item 0: the conditions intake
    import strip_canary as _stc
    fails.extend(_run(FIXTURE_TEST, "strip", lambda: _stc.strip_canary(_built_tree())))   # S-2b/S-2d item 0: the conditions on every card
    import gamepage_canary as _gpc
    fails.extend(_run(FIXTURE_TEST, "gamepage", lambda: _gpc.gamepage_canary(_built_tree())))   # S-2b item 2: the game pages
    import report_canary as _rpc
    fails.extend(_run(FIXTURE_TEST, "report", lambda: _rpc.report_canary()))   # S-2b item 3: the conditions report and its card
    import roof_canary as _rfc
    fails.extend(_run(FIXTURE_TEST, "roof", lambda: _rfc.roof_canary()))   # S-3a: a roofed stadium reads like a dome, on every surface
    import teams_canary as _tmc
    fails.extend(_run(FIXTURE_TEST, "teams", lambda: _tmc.teams_canary(_built_tree())))   # S-3a: the team pages, structured data and IndexNow
    import fbs_canary as _fbc
    fails.extend(_run(FIXTURE_TEST, "fbs", lambda: _fbc.fbs_canary(_built_tree())))   # S-3b.3: the college slate is every FBS game of the week
    import look_canary as _lkc
    _live_look = []
    fails.extend(_run(FIXTURE_TEST, "look", lambda: _lkc.look_canary(_built_tree(), live=_live_look)))   # S-5.5: one look on every page a reader can reach
    fails.extend(_run(CANARY, "look rendered (the day's pages)", lambda: _live_look))   # S-61: what the day's pages render
    import plate_canary as _plc
    _live_plate = []
    fails.extend(_run(FIXTURE_TEST, "plate", lambda: _plc.plate_canary(_built_tree(), live=_live_plate)))   # S-5.6: the label fixtures, blind and longest
    fails.extend(_run(CANARY, "plate fit and plate same (the day's pages)", lambda: _live_plate))   # S-61: the day's build, every width
    import build_cost_canary as _bcc
    fails.extend(_run(FIXTURE_TEST, "build cost", lambda: _bcc.build_cost_canary(_built_tree())))   # S-5.4: the build's cost, scores paged by day, the heading clear
    import registry_canary as _rgc
    fails.extend(_run(FIXTURE_TEST, "registry", lambda: _rgc.registry_canary(_built_tree())))   # S-5.0: college team pages are permanent (J-9)
    import sharecard_canary as _shc
    fails.extend(_run(FIXTURE_TEST, "sharecard", lambda: _shc.sharecard_canary(_built_tree())))   # S-3b.1: the 1080 square card and the tags that name it
    import affiliate_canary as _afc
    fails.extend(_run(FIXTURE_TEST, "affiliate", lambda: _afc.affiliate_canary(_built_tree())))   # S-3b.2: affiliate links, the plain link, the money line
    import push_canary as _pcn
    fails.extend(_run(FIXTURE_TEST, "push", lambda: _pcn.push_canary(_built_tree())))   # S-3b.4: web push, the one-push rule, the absent key
    import measure_canary as _msc
    _live_perf = []
    fails.extend(_run(FIXTURE_TEST, "measure", lambda: _msc.measure_canary(_built_tree(), live=_live_perf)))   # S-5.2: lines 7 and 10 (structured data, console)
    fails.extend(_run(CANARY, "performance (Lighthouse, a report)", lambda: _live_perf))   # S-61: line 4 is a report, not a gate
    fails.extend(_run(FIXTURE_TEST, "register read", lambda: _register_read_canary()))   # S-6: the Search Console read
    fails.extend(_run(FIXTURE_TEST, "game link", lambda: _game_link_canary()))   # Item 1: every /games/ link resolves to a built page
    fails.extend(_run(FIXTURE_TEST, "report link", lambda: _report_link_canary()))   # RL-1: a report row links only a page the build writes
    fails.extend(_run(FIXTURE_TEST, "h6 hour sweep", lambda: _h6_hour_sweep()))   # Cause C: the H-6 line at every hour of the day
    fails.extend(_run(FIXTURE_TEST, "indexnow", lambda: _indexnow_canary()))   # IndexNow: the key file and the submitter
    # AN INACTIVES SNAPSHOT NEVER BUILDS, in a window or out of one. This asserted the
    # opposite until 21 September, when Netlify paused every site on the team over
    # 1,188 deploys in a period and that rule was found to be the largest single source
    # of them. The board is still the product inside a window; it now reaches the page
    # from the committed JSON on the client instead of from a deploy.
    _iw = _dw.datetime(2026, 9, 20, 18, 0, tzinfo=_dw.timezone.utc)
    _check(_ni.in_posting_window(_iw) is True, fails,
           "netlify ignore canary: the Sunday-slate fixture is not in a posting window, "
           "so the check below proves nothing")
    _check(_ni.decide(["site/data/inactives/x.json"], _iw)[0] is True, fails,
           "netlify ignore canary: an inactives snapshot inside a posting window still "
           "builds the site; the poller pushes every 15 minutes and that is 1,188 "
           "deploys a period")
    # And the page must be able to refresh itself, or the line above is just staleness.
    # CAUSE B, this desk's form: this read used to sit behind "if os.path.exists", so in a
    # job that builds nothing every check below was skipped and the canary passed. The gate
    # builds its own tree now, so the read is unconditional.
    _ibt = _built_tree()
    _iap = os.path.join(_ibt, "fantasy", "inactives.html") if _ibt else ""
    _check(bool(_iap) and os.path.exists(_iap), fails,
           "netlify ignore canary: the gate's build produced no fantasy/inactives.html, "
           "so the inactives-board checks would have been skipped in silence")
    if _iap and os.path.exists(_iap):
        _iah = open(_iap, encoding="utf-8", errors="ignore").read()
        _check("data-ia-board" in _iah and "raw.githubusercontent" in _iah, fails,
               "netlify ignore canary: the inactives board no longer builds on a "
               "snapshot and cannot fetch one either, so it would simply go stale")
        # THE FILE IS NAMED BY THE DAY OF THE POLL, NOT THE DAY OF THE BUILD. The poller
        # names its file by the UTC date of the poll and the morning build runs at
        # 09:40Z, which is still the previous day in UTC, so a page built on a Sunday
        # morning asked for SATURDAY's file all morning and the 11:30 lists never
        # appeared until the kickoff build. That is the one case this whole change
        # exists to cover, so the order is checked and not just the presence.
        _check("toISOString().slice(0, 10)" in _iah, fails,
               "S-budget canary: the board does not try today's UTC date, so a page "
               "built before 00:00Z asks for yesterday's snapshot all day")
        _i_now = _iah.find("toISOString().slice(0, 10)")
        _i_built = _iah.find("out.indexOf(built)")
        _check(0 < _i_now < _i_built, fails,
               "S-budget canary: the build's own day is tried before today's, which is "
               "the bug with the order reversed")
        _check("data-ia-day=" in _iah, fails,
               "S-budget canary: the fallback day is not on the page, so a Sunday night "
               "reader, already on Monday in UTC, loses the Sunday night list")
        # A LATE LIST SAYS WHICH GAME. The answer comes from the page's own list of
        # games, matched on the team id, so the build still owns it. Exactly one match
        # names the opponent; none or more than one names nothing, because a wrong
        # opponent on an inactives list is worse than no opponent.
        # December 23, 2026: from March the week file holds no NFL game, so there is no panel to carry one
        _wwb = json.load(open(os.path.join(_ibt, "data", "where-to-watch.json"), encoding="utf-8"))
        _check(not any(w.get("games") for w in _wwb.get("weeks") or []) or ('class="wpw-g"' in _iah and "data-aid=" in _iah), fails,
               "S-budget canary: the who-plays-when panel carries no game data, so a "
               "list painted after the build cannot say which game it belongs to")
        _check("hits.length === 1" in _iah, fails,
               "S-budget canary: the late block names a game without requiring exactly "
               "one match, so an ambiguous team gets an opponent picked for it")

    # N-9: US SPELLING IN THE DESK'S OWN PROSE, AND NEVER IN A QUOTATION.
    #
    # The desk writes for an American audience and its own sentences carried programme,
    # licence, travelling, defence and cancelled. The fixture is those five words.
    _fx9 = "The programme was cancelled while travelling; their defence had a licence."
    _got9 = _sb.us_spelling(_fx9)
    for _w in ("programme", "cancelled", "travelling", "defence", "licence"):
        _check(_w not in _got9, fails,
               f"N-9 canary: {_w!r} survived the US-spelling pass: {_got9!r}")
    # A QUOTATION IS NOT THE DESK'S TO RESTYLE. This is the line destyle was ruled back
    # from once; house style is the desk's own voice.
    _q9 = 'He said \u201cthe programme was cancelled\u201d and left.'
    _check(_sb.us_spelling(_q9) == _q9, fails,
           f"N-9 canary: a quotation was restyled, which changes what a named person is "
           f"quoted as saying: {_sb.us_spelling(_q9)!r}")
    # And the mixed case: desk prose either side of a quotation.
    _m9 = 'Their defence held. \u201cOur defence was superb,\u201d he said.'
    _o9 = _sb.us_spelling(_m9)
    _check(_o9.startswith("Their defense held."), fails,
           f"N-9 canary: prose before a quotation was not corrected: {_o9!r}")
    _check("\u201cOur defence was superb,\u201d" in _o9, fails,
           f"N-9 canary: the quotation was corrected: {_o9!r}")

    # The desk's own chrome carries neither the doubled word nor the British spelling.
    for _pg9 in ("about.html", "method.html", "standards.html"):
        # CAUSE B again: this continued past a missing page, so the prose checks were
        # skipped in silence in any job that did not build.
        _fp9 = os.path.join(_built_tree() or "", _pg9)
        _check(os.path.exists(_fp9), fails,
               f"N-9 canary: the gate's build produced no {_pg9}, so its prose was "
               f"not checked")
        if not os.path.exists(_fp9):
            continue
        _t9 = re.sub(r"<[^>]+>", " ",
                     open(_fp9, encoding="utf-8", errors="ignore").read())
        _check(not re.search(r"\b(the|a|of|and)\s+\1\b", _t9, re.I), fails,
               f"N-9 canary: {_pg9} repeats a word")
        _check(not re.search(r"\blabelled\b", _t9, re.I), fails,
               f"N-9 canary: {_pg9} still says 'labelled'")

    # N-8: a column that is blank on every row is broken or should not exist.
    import glob as _g9
    _tp = sorted(_g9.glob(os.path.join(_built_tree() or "", "teams", "*.html")))
    _check(bool(_tp), fails,
           "N-9 canary: no team pages in the gate's own build, so the checks below glob "
           "nothing and pass (Cause B)")
    if _tp:
        _th = open(_tp[0], encoding="utf-8", errors="ignore").read()
        # EVERY UNPLAYED FIXTURE SAYS SOMETHING. Checking that the page contains a
        # carrier ANYWHERE passes on a table with one filled row and sixteen blank
        # ones, which is the bug with one exception. Each future row carries either a
        # named carrier or the reason there is not one yet. S-3a: the schedule is the
        # scoreboard (tms-row), and a row's TV cell is always printed, "TV TBA" when the
        # league has not named a carrier.
        _rows = re.findall(r'<(?:a|div) class="tms-row[^"]*" data-state="pre"(.*?)</(?:a|div)>', _th, re.S)
        _blank = [r for r in _rows if 'class="tms-tv' not in r]
        _check(not _blank, fails,
               f"N-8 canary: {len(_blank)} fixture row(s) have no TV cell, which "
               f"reads as broken rather than as pending")
        # A BYE IS NOT A FIXTURE: it carries data-state="bye" and no TV cell.
        _check("tms-ab" in _th and "tms-nm" in _th, fails,
               "N-8 canary: the schedule names the opponent only one way; the full name "
               "belongs at desktop and the abbreviation under 700px")

    # N-4, N-5, N-6: three small things, each of which was telling a reader something
    # untrue about the page.
    _css_p = os.path.join(_sb.ASSETS, "site.css")
    if os.path.exists(_css_p):
        _cs = open(_css_p, encoding="utf-8").read()
        _i = _cs.find(".tk-g3{")
        _check(_i >= 0 and "align-items:start" in _cs[_i:_i + 220], fails,
               "N-4 canary: the card grid stretches every card in a row to the tallest, "
               "so one card with a story leaves its neighbours with an empty lower half")

    # N-5: THURSDAY, SUNDAY AND MONDAY NIGHT ARE THE LEAGUE'S STANDARD WINDOWS. Flagging
    # them as unusual put the tag on three of the four most ordinary slots in the
    # schedule, which is the same as putting it on none.
    for _w in ("Thursday night", "Sunday night", "Monday night", "Sunday afternoon"):
        _check(not _sb._ODD_WINDOW.search(_w), fails,
               f"N-5 canary: {_w!r} is flagged as an unusual window; it is the league's "
               f"standard grid and has been for decades")
    for _w in ("Saturday", "Friday night", "Thanksgiving"):
        _check(bool(_sb._ODD_WINDOW.search(_w)), fails,
               f"N-5 canary: {_w!r} is not flagged, so the tag now marks nothing at all")

    # N-6: the link says what it is and rides with the tabs.
    # CHECKED ON THE BUILT PAGE, not by calling the function. _week_link() returns ""
    # when the week data is not loaded, which it is not in this process, so guarding on
    # its truthiness skipped the whole check and the break stayed green.
    for _pg6 in ("index.html", "scores.html"):
        _fp6 = os.path.join(_built_tree() or "", _pg6)
        if not os.path.exists(_fp6):
            continue
        _h6a = open(_fp6, encoding="utf-8", errors="ignore").read()
        _m6 = re.search(r'class="wk-link"[^>]*>([^<]+)', _h6a)
        if not _m6:
            continue
        _check("schedule" in _m6.group(1), fails,
               f"N-6 canary: on {_pg6} the week link reads as a sentence fragment: "
               f"{_m6.group(1)[:50]!r}")
    for _pg in ("index.html", "scores.html"):
        _fp = os.path.join(_built_tree() or "", _pg)
        if os.path.exists(_fp) and "wk-link" in open(_fp, encoding="utf-8",
                                                     errors="ignore").read():
            _h6 = open(_fp, encoding="utf-8", errors="ignore").read()
            _before = _h6[:_h6.find('class="wk-link"')]
            _check("sb-tabs" in _before[-900:] or "sb-tabrow" in _before[-900:], fails,
                   f"N-6 canary: on {_pg} the week link is not with the league tabs; it "
                   f"is a link about WHICH GAMES, not about what each card shows")

    # TWO NITS FROM THE 22 SEPTEMBER READ.
    #
    # A POSTPONED GAME HAS NO SCORE. The feed sends 0 and 0 and marks it Postponed, and
    # the card printed both zeros under "MLB / Final": a nil-nil result for a game that
    # was never played, which is the fabricated-number rule in the score slot.
    _pp = {"league": "MLB", "id": "PP", "state": "post", "status_short": "Postponed",
           "start_utc": "2026-09-22T23:05:00Z", "network": "ESPN Unlmtd",
           "away": {"abbr": "TOR", "full": "Toronto Blue Jays", "score": "0"},
           "home": {"abbr": "BAL", "full": "Baltimore Orioles", "score": "0"}}
    _ppc = _sb._tk_card(_pp, {}, items=[])
    _slots = re.findall(r'class="tk-sc">([^<]*)</span>', _ppc)
    _check(_slots and not any(x.strip() for x in _slots), fails,
           f"N-nit canary: a postponed game printed digits in its score slots: {_slots}")
    _check("Postponed" in _sb._tk_kicker(_pp), fails,
           f"N-nit canary: a postponed game is labelled "
           f"{re.sub(r'<[^>]+>', '', _sb._tk_kicker(_pp))!r}; it was never played")
    _check("Final" not in _sb._tk_kicker(_pp), fails,
           "N-nit canary: a postponed game still reads as a final")
    # A real final is untouched.
    _fin = dict(_pp, status_short="Final")
    _fin["away"] = dict(_pp["away"], score="4")
    _fin["home"] = dict(_pp["home"], score="2")
    _fs = re.findall(r'class="tk-sc">([^<]*)</span>', _sb._tk_card(_fin, {}, items=[]))
    _check([x for x in _fs if x.strip()], fails,
           "N-nit canary: a real final lost its score, so the postponed rule is eating "
           "every result")

    # THE FEED'S ABBREVIATION IS NOT THE NETWORK'S NAME. Anything the desk has not seen
    # prints as the feed gives it, which is why this checks the mapped one and not the
    # size of the map.
    _check(_sb.network_name("ESPN Unlmtd") == "ESPN Unlimited", fails,
           "N-nit canary: the feed's shorthand reaches the card unmapped")
    _check(_sb.network_name("Some New Channel") == "Some New Channel", fails,
           "N-nit canary: an unmapped network is not printed as the feed gives it")
    _check("ESPN Unlmtd" not in _ppc, fails,
           "N-nit canary: the card prints the feed's shorthand")

    # N-1: ONE NAME FOR A TEAM, EVERYWHERE THE SITE NAMES ONE.
    #
    # Seven surfaces, six spellings, one team. The pro cards printed the location alone,
    # so "Los Angeles 14" sat over "Los Angeles 26" in one column on a Sunday and
    # neither line said which Los Angeles. The standings were the only surface that had
    # it right, so the whole site prints what they print.
    _fx = [
        ({"full": "New York Giants", "abbr": "NYG"}, "New York Giants"),
        ({"full": "New York Jets", "abbr": "NYJ"}, "New York Jets"),
        ({"full": "Los Angeles Rams", "abbr": "LAR"}, "Los Angeles Rams"),
        ({"full": "Los Angeles Chargers", "abbr": "LAC"}, "Los Angeles Chargers"),
        ({"full": "Miami Dolphins", "abbr": "MIA"}, "Miami Dolphins"),
        ({"full": "Miami Hurricanes", "abbr": "MIA"}, "Miami Hurricanes"),
        ({"full": "Athletics", "abbr": "ATH"}, "Athletics"),
        ({"full": "AFC Bournemouth", "abbr": "BOU"}, "AFC Bournemouth"),
        ({"full": "Central Michigan Chippewas", "abbr": "CMU"},
         "Central Michigan Chippewas"),
    ]
    for _t, _want in _fx:
        _got = _sb._team_label({"league": "NFL"}, _t)
        _check(_got == _want, fails,
               f"N-1 canary: the label for {_t['abbr']} is {_got!r}, not {_want!r}")
    # The two Los Angeles teams and the two Miamis must not collide, which is the whole
    # reason the location alone was not a name.
    _labels = [_sb._team_label({"league": "NFL"}, t) for t, _ in _fx]
    _check(len(set(_labels)) == len(_labels), fails,
           "N-1 canary: two teams in the fixture share a label")
    # A row with no displayName still gets a name, and the mascot is inside it.
    _check(_sb._team_label({"league": "CFB"},
                           {"school": "Miami", "mascot": "Hurricanes", "abbr": "MIA"})
           == "Miami Hurricanes", fails,
           "N-1 canary: a feed row without displayName lost its mascot")
    # THE MASCOT TAIL IS GONE, because the name carries it.
    _check(_sb._team_mascot({"league": "CFB"},
                            {"mascot": "Hurricanes", "school": "Miami"}) == "", fails,
           "N-1 canary: the compact card still prints a mascot beside a name that "
           "already contains it")
    # Long names are marked for the stylesheet rather than truncated.
    _check(_sb._tk_long({"league": "CFB"}, {"full": "Central Michigan Chippewas"}), fails,
           "N-1 canary: a 26-character name is not marked long")
    _check(not _sb._tk_long({"league": "NFL"}, {"full": "Miami Dolphins"}), fails,
           "N-1 canary: a short name is marked long, so every name steps down to fit "
           "the longest one")
    # AND THE BUILT SITE CARRIES NO BARE CITY as a team-name element.
    import re as _re_n1
    _bare = 0
    _walk_root = _built_tree() or ""
    _check(os.path.isdir(_walk_root), fails,
           "canary: the gate's own build left no tree to walk, so the checks below visit "
           "nothing and pass (Cause B)")
    for _root, _d, _fs in os.walk(_walk_root):
        for _f in _fs:
            if not _f.endswith(".html"):
                continue
            _h = open(os.path.join(_root, _f), encoding="utf-8",
                      errors="ignore").read()
            _bare += len(_re_n1.findall(r">\s*(?:New York|Los Angeles)\s*<", _h))
    _check(_bare == 0, fails,
           f"N-1 canary: {_bare} element(s) on the built site are a bare city, which "
           f"names neither of the two teams that share it")

    # S-1 item 0: THE WORD "LIVE" IS ON NO PAGE THE DESK DOES NOT WRITE BY HAND. Until the
    # Worker of Sprint S-4 makes it true, no template says it (visible text, titles, alt,
    # aria-labels, meta). The desk's own articles, editions and story lists are exempt: they
    # are authored text and "live" is an ordinary word in a sentence.
    import truth_canary as _tc2
    fails.extend(_run(FIXTURE_TEST, "live word scan", lambda: _tc2.live_word_scan(_walk_root)))
    import s60_canary as _s60c
    fails.extend(_run(FIXTURE_TEST, "s60 tree scan", lambda: _s60c.tree_scan(_walk_root)))   # S-60: no verify, no bare code, no "missing" in reader text
    import home_canary as _hc2
    fails.extend(_run(FIXTURE_TEST, "nav consistency scan", lambda: _hc2.nav_consistency_scan(_walk_root)))   # S-1: one header on every page

    # N-2: TODAY IS A DATE, NOT EVERY CARD ON THE PAGE.
    #
    # The band held 31 cards on a Monday and said "31 games today" over an All tab the
    # build had written as 14, which was right: a Monday has one NFL game and the rest
    # of those cards are next Saturday's college slate. The header and the tab
    # contradicted each other on one screen. Ground truth from the committed snapshot
    # for 21 September is 14: NFL 1, MLB 3, NHL 8, WNBA 2.
    #
    # The browser half was read live; what a canary can hold is the SHAPE of the client
    # rule, because every part of this bug was a line of that script.
    # S-1 item 0 (12 October 2026): the browser recount that this block pinned is gone. A
    # second author of "N games today" in the browser is what let the header and the tabs
    # disagree, and the counts are now the manifest's (truth_canary). What a canary holds
    # is that the poll does not come back: no script on the band re-counts cards.
    _check(not hasattr(_sb, "SB_LIVE_JS"), fails,
           "N-2 canary: SB_LIVE_JS is back; the browser poll that re-counted the day and "
           "wrote 'live' states was removed on 12 October 2026 (Program 7, S-1 item 0)")
    _check(not hasattr(_sb, "SB_TABS_JS") and not hasattr(_sb, "MINI_SB_JS")
           and "recount" not in _sb.WB_TABS_JS and "etDay(" not in _sb.WB_TABS_JS, fails,
           "N-2 canary: a script re-counts games in the browser; the counts have one "
           "source, build_manifest.py")

    # N-3: THE STANDALONE PAGES TAKE THE PAGE'S INK, NOT THE BAND'S.
    #
    # The week pages and the Wire shipped with the dark scoreboard band's palette
    # hardcoded (#EBE9E3 for names, #A6ABB4 for stamps, white-alpha for rules) on two
    # pages that render on the cream page ground. In light mode every row, every week
    # number and every Wire entry was white on cream and could not be read at all. They
    # read perfectly in dark mode, which is the only mode they were checked in, and the
    # person who checked them was me.
    #
    # A colour is a token or it is a bug on one of the two schemes, and a grep is the
    # only form of this check that runs without a browser.
    import re as _re_n3
    _css = os.path.join(_sb.ASSETS, "site.css")
    if os.path.exists(_css):
        _c = open(_css, encoding="utf-8").read()
        _bad = []
        for _m in _re_n3.finditer(r"([^{}]*)\{([^{}]*)\}", _c):
            _sel = _m.group(1).strip()
            if not (_sel.startswith(".wr-") or _sel.startswith(".wk-")):
                continue
            if _re_n3.search(r"(?:^|;)\s*(?:color|background|background-color|"
                             r"border-color)\s*:\s*(?:#[0-9A-Fa-f]{3,6}|"
                             r"rgba?\(255,\s*255,\s*255)", _m.group(2)):
                _bad.append(_sel[:40])
        _check(not _bad, fails,
               f"N-3 canary: {len(_bad)} rule(s) on the standalone week and Wire pages "
               f"set a literal colour instead of a token, which is the dark band's "
               f"palette on a cream page: {_bad[:3]}")
        _check(".wk-page" in _c and ".wr-page" in _c, fails,
               "N-3 canary: the week and Wire pages have no side padding rule, so their "
               "text sits on the screen edge at 375")

    # E-2: THE WIRE. A log of what happened, newest first. Nothing is written for it,
    # so what has to hold is that it reports only what is real and in the right order.
    import datetime as _dw
    _noww = _sb._build_now()

    def _ago(h):
        return (_noww - _dw.timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")

    _wi = [{"slug": "fresh", "title": "A story from this morning", "verdict": "VERIFIED",
            "published_utc": _ago(3)},
           {"slug": "stale", "title": "A story from last week", "verdict": "VERIFIED",
            "published_utc": _ago(200)},
           {"slug": "gone", "title": "A retired story", "verdict": "VERIFIED",
            "published_utc": _ago(2), "superseded_by": "fresh"},
           {"slug": "ex", "title": "An example", "example": True,
            "published_utc": _ago(1)}]
    _sbsave = _sb.SB_DATA
    _sb.SB_DATA = {"leagues": [{"league": "NFL", "games": [
        {"id": "G1", "state": "post", "league": "NFL", "start_utc": _ago(6),
         "away": {"abbr": "DET", "score": "31"}, "home": {"abbr": "BUF", "score": "41"}},
        {"id": "G2", "state": "post", "league": "NFL", "start_utc": _ago(300),
         "away": {"abbr": "OLD", "score": "1"}, "home": {"abbr": "OLD2", "score": "2"}},
        {"id": "G3", "state": "in", "league": "NFL", "start_utc": _ago(1),
         "away": {"abbr": "LIV", "score": "7"}, "home": {"abbr": "LIV2", "score": "3"}},
        {"id": "G4", "state": "post", "league": "NFL", "start_utc": _ago(5),
         "away": {"abbr": "NOS", "score": None}, "home": {"abbr": "NOS2"}}]}]}
    try:
        _rows = _sb._wire_rows(_wi, _noww)
        _txt = [r["text"] for r in _rows]
        _check("A story from this morning" in _txt, fails,
               f"E-2 canary: this morning's story is not on the wire: {_txt}")
        _check("A story from last week" not in _txt, fails,
               "E-2 canary: a story from last week is on a 48-hour wire")
        _check("A retired story" not in _txt, fails,
               "E-2 canary: a superseded story is on the wire, where it is unreachable "
               "everywhere else on the site")
        _check("An example" not in _txt, fails,
               "E-2 canary: an example story is on the wire as if it were real")
        _check("DET 31, BUF 41" in _txt, fails,
               f"E-2 canary: a final from six hours ago is not on the wire: {_txt}")
        _check(not any("OLD" in x for x in _txt), fails,
               "E-2 canary: a final from twelve days ago is on a 48-hour wire")
        _check(not any("LIV" in x for x in _txt), fails,
               "E-2 canary: a game still in play is on the wire as a final")
        _check(not any("NOS" in x for x in _txt), fails,
               "E-2 canary: a final with no score on it reached the wire, which is the "
               "fabricated-number rule with a timestamp on it")
        _check(_rows == sorted(_rows, key=lambda r: r["t"], reverse=True), fails,
               "E-2 canary: the wire is not newest first")
        _check(len(_txt) == len(set(_txt)), fails,
               f"E-2 canary: the wire repeats itself: {_txt}")
        # The filter names its kinds in real English, and offers nothing when there is
        # only one kind on the page to filter.
        _f = _sb._wire_filter(_rows)
        _check("Stories" in _f and "Storys" not in _f, fails,
               f"E-2 canary: the wire filter's plural is built by adding an s: {_f}")
        _check(" hidden" in _f, fails,
               "E-2 canary: the wire filter ships visible, so a reader with no script "
               "gets buttons that do nothing")
        _one = [r for r in _rows if r["kind"] == "Final"]
        _check(_sb._wire_filter(_one) == "", fails,
               "E-2 canary: a wire with one kind on it still drew a filter")
    finally:
        _sb.SB_DATA = _sbsave

    # E-1: THE LEAD RULE GAINS THE DAY. The weekday table it used is a calendar kept by
    # hand: it gives the NFL 4.5 on a Sunday in June and college football 3.5 every
    # Saturday including the ones in March. The board says what is actually being played.
    import datetime as _de
    _sb._DAY_SLATE = None
    _nowe = _sb._build_now()
    _tdy = _nowe.astimezone(_sb._ET)

    def _ge(dd, state="pre", hours=0):
        _k = (_tdy + _de.timedelta(days=dd, hours=hours))
        return {"state": state,
                "start_utc": _k.astimezone(_de.timezone.utc)
                               .strftime("%Y-%m-%dT%H:%M:%SZ")}

    # The shape the board actually returns on a Monday morning: the NFL board carries
    # the whole week, and the college board carries NEXT weekend.
    _sb.SB_DATA = {"leagues": [
        {"league": "NFL", "games": [_ge(0, "post", -12), _ge(0, "post", -12), _ge(0)]},
        {"league": "CFB", "games": [_ge(5), _ge(5), _ge(5), _ge(5), _ge(5)]}]}
    _sb._DAY_SLATE = None
    _sl = _sb._day_slate(_nowe)
    _check("CFB" not in _sl, fails,
           f"E-1 canary: college games five days away counted as today's slate, which "
           f"would make Saturday's football the story on a Monday: {_sl}")
    _check(_sl.get("NFL", (0, 0))[0] == 3, fails,
           f"E-1 canary: last night's finals and tonight's game are not today's slate: "
           f"{_sl}")
    # A league with nothing on today cannot be lifted above its base by the calendar.
    # TESTED ON A SATURDAY, because that is the only day the calendar lifts college
    # football at all: asked on a Monday this passes with the cut deleted, since the
    # table was not lifting anything to begin with.
    _satd = _tdy + _de.timedelta(days=(5 - _tdy.weekday()) % 7 or 7)
    _satu = _satd.astimezone(_de.timezone.utc)
    _check(_satd.weekday() == 5, fails, "E-1 canary: the Saturday fixture is not a "
                                        "Saturday")
    _check(_sb.LEAGUE_WEIGHT["CFB"][1].get(5) == 3.5, fails,
           "E-1 canary: the table no longer lifts college football on a Saturday, so "
           "the check below proves nothing")
    _sb.SB_DATA = {"leagues": [{"league": "NFL", "games": [
        {"state": "pre", "start_utc": _satu.strftime("%Y-%m-%dT%H:%M:%SZ")}]}]}
    _sb._DAY_SLATE = None
    _wc = _sb._league_weight("CFB", _satu)
    _check(_wc <= _sb.LEAGUE_WEIGHT["CFB"][0] + 1e-9, fails,
           f"E-1 canary: on a Saturday with no college game on the board, college "
           f"football kept its calendar lift: {_wc}")
    _sb._DAY_SLATE = None
    # And the board being unavailable leaves the table exactly as it was.
    _sb.SB_DATA = None
    _sb._DAY_SLATE = None
    _sat = _tdy.replace(year=2026, month=9, day=26)   # a Saturday
    _check(_sb._league_weight("CFB", _sat.astimezone(_de.timezone.utc)) == 3.5, fails,
           "E-1 canary: with no board the weekday table no longer stands alone, so a "
           "failed fetch changes the front page's judgement")
    _sb._DAY_SLATE = None

    # THE LIFT SATURATES. A fifteen-game Sunday is not twice the day a seven-game one
    # is, and without a ceiling the league with the biggest slate leads every time
    # regardless of what is on it: a forty-game midweek baseball card would outweigh a
    # conference championship.
    def _slate_w(league, count):
        _sb.SB_DATA = {"leagues": [{"league": league, "games": [
            _ge(0, "post", -2) for _ in range(count)]}]}
        _sb._DAY_SLATE = None
        return _sb._league_weight(league, _nowe)

    _w8, _w40 = _slate_w("MLB", 8), _slate_w("MLB", 40)
    _check(abs(_w40 - _w8) < 1e-9, fails,
           f"E-1 canary: the slate lift does not saturate, so the biggest card of the "
           f"day always leads: 8 games gave {_w8:.2f} and 40 gave {_w40:.2f}")
    _check(_slate_w("MLB", 2) < _w8, fails,
           "E-1 canary: the lift is flat below the ceiling too, so the size of the "
           "day's slate no longer counts for anything")
    _sb.SB_DATA = None
    _sb._DAY_SLATE = None

    # THE DESK'S TAGS AND THE TABLE'S KEYS. The desk writes "college"; the table says
    # "CFB". Unconnected, a correctly tagged college story fell through to whatever
    # other league tag was on it.
    _check(_sb.TAG_LEAGUE.get("college") == "CFB", fails,
           "E-1 canary: the desk's own college tag does not map to a league")
    # Tags are DERIVED from the text here, not read from a field, so the fixture is
    # text. Before the alias table this resolved to nothing at all: the tag the desk
    # writes was not a key the weight table knew, so the league fell through and the
    # story was weighted as if it belonged to no sport.
    _st = {"title": "college football realignment bill advances in the Senate",
           "dek": "", "key_fact": "", "body": []}
    _check("college-football" in _sb.tags_for(_st), fails,
           f"E-1 canary: the fixture no longer produces a college tag, so the check "
           f"below proves nothing: {_sb.tags_for(_st)}")
    _check(_sb._story_league(_st) == "CFB", fails,
           f"E-1 canary: a story whose league tag is the desk's own college spelling "
           f"resolved to {_sb._story_league(_st)!r} instead of CFB")

    # THE ONE-WORD FLOOR. The college vocabulary has 639 schools in it and some are
    # ordinary first names.
    # THE VOCABULARY IS SET HERE, not read from the schedule file. Guarding this on
    # TEAM_DATA being loaded meant the canary never ran it at all: the build loads that
    # file and the canary does not, so the whole block was skipped in silence and
    # deleting the floor left the canary green.
    _vsave = _sb._TEAM_VOCAB
    _sb._TEAM_VOCAB = {"NFL": {"San Francisco 49ers", "Buffalo Bills"},
                       "CFB": {"Taylor", "Ohio State", "Texas A&M", "Miami"}}
    try:
        _fake = {"title": "FBI case against fake 49ers player expands",
                 "dek": "women defrauded by Daejon Love and Taylor Chan in a scam"}
        _check(_sb._league_from_teams(_fake) == "", fails,
               "E-1 canary: a single one-word school name decided a story's league, so "
               "a romance scam is filed as college football because a suspect is "
               "called Taylor and there is a Taylor University")
        _real = {"title": "Jeremiah Smith becomes Ohio State's receiving leader",
                 "dek": ""}
        _check(_sb._league_from_teams(_real) == "CFB", fails,
               "E-1 canary: a multi-word school name no longer decides, so the floor "
               "above is just switching the check off")
        _two = {"title": "Miami and Taylor agree to a series", "dek": ""}
        _check(_sb._league_from_teams(_two) == "CFB", fails,
               "E-1 canary: two one-word school names together did not corroborate "
               "each other, which is the other half of the floor")
    finally:
        _sb._TEAM_VOCAB = _vsave

    # C-5: THE SHARE CARD carries the line, under the same law as the page. A card is a
    # PNG: the gate greps written files and cannot read one, and no reader can check it
    # against anything. So the decision is a function and this tests the function.
    # THIS CANARY RUNS WITH NOTHING INSTALLED. It is stdlib-only by design and the
    # workflow pip-installs nothing, so any module it imports must be importable with a
    # bare Python. share_cards imported PIL at module level, this line imported
    # share_cards, and the entire hard gate died on CI with ModuleNotFoundError while
    # passing here, because Pillow is installed on this machine. A check that only runs
    # where the author sits is not a gate.
    import re as _re_pil
    _sc_src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "share_cards.py"), encoding="utf-8").read()
    _top_pil = [ln for ln in _sc_src.splitlines()
                if _re_pil.match(r"^(from PIL|import PIL)", ln)]
    _check(not _top_pil, fails,
           f"C-5 canary: share_cards imports PIL at module level ({_top_pil[:1]}), so "
           f"this canary cannot import it on CI, where nothing is installed. Import it "
           f"inside the functions that draw.")
    import share_cards as _scm
    _check(_scm.line_text({"line": {"provider": "DraftKings", "detail": "KC -6.5",
                                    "total": 47.5}})
           == ("KC -6.5  \u00b7  O/U 47.5", "DraftKings via ESPN"), fails,
           "C-5 canary: the card's line and its attribution are not produced together")
    for _bad, _why in (
            ({"line": {"detail": "KC -6.5", "total": 47.5}}, "a spread with no provider"),
            ({"line": {}, "ruling": "KC covered"}, "a cover ruling with no provider"),
            ({"line": {"provider": "DraftKings"}}, "a provider with no number")):
        _check(_scm.line_text(_bad) == ("", ""), fails,
               f"C-5 canary: the share card would paint {_why}: "
               f"{_scm.line_text(_bad)}")
    # The ruling on the card comes from the same function as the ruling on the page.
    _sb.LINES_DATA = None
    _gsc = {"id": "SC", "state": "post", "league": "NFL",
            "away": {"abbr": "IND", "score": "10"}, "home": {"abbr": "KC", "score": "24"},
            "line": {"provider": "DraftKings", "detail": "KC -6.5", "total": 47.5}}
    _txt = _sb._ruling_text(_gsc)
    _check("KC covered" in _txt and "Under 47.5" in _txt, fails,
           f"C-5 canary: the card's ruling text does not match the page's: {_txt!r}")
    _check("<" not in _txt and "&" not in _txt, fails,
           f"C-5 canary: markup reached the card's text: {_txt!r}")
    _check("via ESPN" not in _txt, fails,
           "C-5 canary: the attribution is inside the ruling text, so the card would "
           "draw it twice")

    # C-4: THE PINS PANEL. The behaviour is in the browser and was proved there; what
    # this checks is the contract the build is responsible for, which is that a reader
    # with no pins and no script is shown nothing at all rather than an empty box
    # promising teams they have not chosen.
    _mp = _sb.pins_panel()
    _check(" hidden" in _mp, fails,
           "C-4 canary: the my-teams panel does not ship hidden, so every reader who "
           "has pinned nothing gets an empty box")
    _check("mine-l" in _mp and "<li" not in _mp, fails,
           "C-4 canary: the panel ships with rows baked in; the pins are on the device "
           "and the build has never heard of them")
    _check('aria-labelledby="mine-h"' in _mp and 'id="mine-h"' in _mp, fails,
           "C-4 canary: the panel is a region with no accessible name")
    # It must be on a page that also carries the script and the name index, or it can
    # never fill: the panel prints abbreviations and the index is what turns them into
    # names.
    _sp = os.path.join(_built_tree() or "", "scores.html")
    _check(os.path.exists(_sp), fails,
           "canary: the gate's own build produced no scores.html, so its checks would have "
           "been skipped in silence (Cause B)")
    if os.path.exists(_sp):
        _sh = open(_sp, encoding="utf-8", errors="ignore").read()
        # NOT "data-mine": the script contains querySelectorAll('[data-mine]'), so that
        # string is on the page whether the panel is or not and the check could never
        # fail. Removing the panel entirely left it green. The heading id belongs to the
        # panel and to nothing else.
        _check('id="mine-h"' in _sh, fails,
               "C-4 canary: /scores carries no my-teams panel")
        _check("gcms_teams" in _sh, fails,
               "C-4 canary: the page with the panel does not carry the pin script")
        _check("data-tabbr" in _sh and "data-tname" in _sh, fails,
               "C-4 canary: the page with the panel carries no team-name index, so "
               "every row would read as a bare abbreviation")

    # C-3: THE WIN PROBABILITY. The desk publishes no forecast of its own, so this can
    # exist only the way the line does: one named model's reading, carried as a fact
    # about what that model said.
    _sb.LIVE_WP = {"WP1": 0.68, "WP2": 0.32, "WP3": 1.0}

    def _gwp(gid, state):
        return {"league": "NFL", "id": gid, "state": state, "status_short": "2nd",
                "start_utc": "2026-09-20T17:00:00Z",
                "away": {"abbr": "IND"}, "home": {"abbr": "KC"}}

    _w1 = _sb._tk_winprob(_gwp("WP1", "in"))
    _check("KC 68% to win" in _w1, fails,
           f"C-3 canary: the home side's 0.68 did not read as KC 68%: {_w1!r}")
    _check('data-wp-model="ESPN"' in _w1 and "ESPN" in _w1, fails,
           "C-3 canary: a win probability was shown with no model named, which makes it "
           "this desk's forecast")
    # THE SIDE MUST BE NAMED, AND IT MUST BE THE RIGHT ONE. 0.32 for the home team is
    # 68% for the away team, and a card that prints the home abbreviation beside 68 has
    # said the opposite of what the model said.
    _w2 = _sb._tk_winprob(_gwp("WP2", "in"))
    _check("IND 68% to win" in _w2, fails,
           f"C-3 canary: a home probability of 0.32 was not stated as the away side's "
           f"68%: {_w2!r}")
    _check("KC" not in _w2.split("wp-v")[1][:40] if "wp-v" in _w2 else False, fails,
           f"C-3 canary: the wrong team is named beside the number: {_w2!r}")
    # NEVER ON A FINAL: the track ends with the game, so every finished game reads 100%.
    _check(_sb._tk_winprob(_gwp("WP3", "post")) == "", fails,
           "C-3 canary: a finished game showed a win probability, which is always 100% "
           "for the winner and restates the score as a percentage")
    _check(_sb._tk_winprob(_gwp("WP1", "pre")) == "", fails,
           "C-3 canary: a game that has not kicked off showed a win probability")
    _check(_sb._tk_winprob(_gwp("NONE", "in")) == "", fails,
           "C-3 canary: a game with no model reading drew an empty probability row")
    _sb.LIVE_WP = {}

    # C-2: THE LINESCORE AND THE LEADERS. The card said 41-31 and nothing about the four
    # quarters that produced it, and on every league but the NFL it named nobody at all,
    # because the desk computes fantasy points for the NFL and nowhere else.
    def _gls(state, pa, ph, sa="31", sh="41"):
        return {"league": "NFL", "id": "LS", "state": state, "status_short": "Final",
                "start_utc": "2026-09-20T17:00:00Z",
                "away": {"abbr": "DET", "score": sa, "periods": pa},
                "home": {"abbr": "BUF", "score": sh, "periods": ph}}

    _full = _sb._tk_linescore(_gls("post", ["0", "10", "7", "14"],
                                   ["14", "13", "7", "7"]))
    _check("<table" in _full, fails,
           "C-2 canary: a final with both linescores drew no table")
    _check(_full.count("<td") == 10, fails,
           f"C-2 canary: the table is not two rows of four periods and a total: "
           f"{_full.count('<td')} cells")
    _check(">31<" in _full and ">41<" in _full, fails,
           "C-2 canary: the total column does not carry the score the card already shows")
    # AND IT MUST BE THE SCORE, NOT A SUM OF THE ROW. The fixture above has periods that
    # add up to exactly the score, so a total computed by adding the cells passes it and
    # the test proves nothing. This one does not add up: the feed has dropped a period,
    # which is the case that actually occurs, and the row must still total what the
    # scoreboard says rather than what the visible cells happen to make.
    _gap = _sb._tk_linescore(_gls("post", ["0", "10"], ["14", "13"], sa="31", sh="41"))
    _check(">31<" in _gap and ">41<" in _gap, fails,
           f"C-2 canary: with a period missing the total was computed from the cells "
           f"(10 and 27) instead of read from the score (31 and 41): {_gap!r}")
    _check(">10<" in _gap and ">27<" not in _gap, fails,
           f"C-2 canary: the linescore invented a total: {_gap!r}")
    # A HALF-FILLED LINESCORE IS A TABLE WITH A HOLE IN IT.
    _check(_sb._tk_linescore(_gls("post", ["0", "10", "7", "14"], [])) == "", fails,
           "C-2 canary: a game with periods on one side only still drew a table")
    _check(_sb._tk_linescore(_gls("post", ["0", "10"], ["14", "13", "7", "7"])) == "",
           fails,
           "C-2 canary: a game whose two sides disagree on how many periods have been "
           "played still drew a table, so one row is short and the columns lie")
    _check(_sb._tk_linescore(_gls("pre", ["0"], ["0"])) == "", fails,
           "C-2 canary: a game that has not started drew a linescore")

    # The feed's leaders stand in only where the desk computes none, and a composite
    # rating prints no label: "B. Bichette RAT" over a line that already says
    # "1-4, HR, RBI, R, K" is a label that is worse than no label.
    _sb.LIVE_POINTS = {}
    _gld = {"league": "MLB", "id": "LD", "state": "in", "status_short": "Top 6th",
            "start_utc": "2026-09-20T17:00:00Z",
            "away": {"abbr": "TOR"}, "home": {"abbr": "NYY"},
            "leaders": [{"cat": "", "name": "B. Bichette",
                         "line": "1-4, HR, RBI, R, K", "team": "21"},
                        {"cat": "PASS", "name": "J. Goff",
                         "line": "26/38, 327 YDS", "team": "8"}]}
    _lr = _sb._tk_leaders(_gld)
    _check(_lr and _lr[0][0] == "B. Bichette", fails,
           f"C-2 canary: an unlabelled leader gained a label: {_lr and _lr[0]}")
    _check(len(_lr) == 2 and _lr[1][0] == "J. Goff PASS", fails,
           f"C-2 canary: a labelled leader lost its label: {_lr}")
    _check(_sb._tk_leaders(dict(_gld, state="pre")) == [], fails,
           "C-2 canary: a game that has not started named leaders")
    _check(_sb._tk_leaders(dict(_gld, leaders=[])) == [], fails,
           "C-2 canary: a game the feed names nobody for drew an empty leader block "
           "rather than none, which reads as nothing having happened")

    # B-4: THE WEEK, rebuilt from the 32 team schedules because the scoreboard feed is
    # today and only today. Every game is in the file TWICE, once from each side, so the
    # two things that can go wrong are a doubled slate and a flipped fixture, and a
    # flipped fixture is the worse one: it is silent, it reads perfectly well, and it
    # says a team played away when it played at home.
    _sch = {"teams": {
        "KC": {"short": "Chiefs", "events": [
            {"id": "g1", "week": 4, "home": True, "opp": "DEN", "state": "post",
             "date": "2026-09-28T00:20Z", "score": 31, "opp_score": 10,
             "network": "NBC", "time_set": True},
            {"id": "g2", "week": 5, "home": False, "opp": "BUF", "state": "pre",
             "date": "2026-10-05T05:00Z", "time_set": False}]},
        "DEN": {"short": "Broncos", "events": [
            {"id": "g1", "week": 4, "home": False, "opp": "KC", "state": "post",
             "date": "2026-09-28T00:20Z", "score": 10, "opp_score": 31}]},
        "BUF": {"short": "Bills", "events": [
            {"id": "g2", "week": 5, "home": True, "opp": "KC", "state": "pre",
             "date": "2026-10-05T05:00Z", "time_set": False}]}}}
    _w4 = _sb._sched_week(_sch, 4)
    _check(len(_w4) == 1, fails,
           f"B-4 canary: a game in both teams' files produced {len(_w4)} fixtures")
    _check(_w4 and _w4[0]["home"] == "KC" and _w4[0]["away"] == "DEN", fails,
           f"B-4 canary: the fixture is the wrong way round: "
           f"{_w4 and _w4[0].get('away')} at {_w4 and _w4[0].get('home')}")
    _check(_w4 and _w4[0]["home_score"] == 31 and _w4[0]["away_score"] == 10, fails,
           f"B-4 canary: the scores went to the wrong sides: {_w4 and _w4[0]}")
    _w5 = _sb._sched_week(_sch, 5)
    _check(_w5 and _w5[0]["home"] == "BUF" and _w5[0]["away"] == "KC", fails,
           "B-4 canary: a fixture seen only from the away side lost which team is home")
    _check(_w5 and _w5[0]["home_score"] is None
           and _w5[0]["away_score"] is None, fails,
           f"B-4 canary: an unplayed game carries a score: {_w5 and _w5[0]}")
    _names = {"KC": "Chiefs", "DEN": "Broncos", "BUF": "Bills"}
    _r4 = _sb._week_row(_w4[0], _names)
    _check(">31<" in _r4 and ">10<" in _r4, fails,
           "B-4 canary: the played fixture did not print its result")
    _r5 = _sb._week_row(_w5[0], _names)
    _check("0" not in _r5.replace("2026", "").replace("05", ""), fails,
           f"B-4 canary: an unplayed fixture printed a zero: {_r5!r}")
    # timeValid false means the league has not set the clock, only the date.
    _check("PM ET" not in _r5 and "AM ET" not in _r5, fails,
           f"B-4 canary: a kickoff the league has not set printed a precise time: {_r5!r}")
    _check("PM ET" in _r4, fails,
           "B-4 canary: a kickoff the league HAS set printed no time, so the check "
           "above passes for the wrong reason")
    _sel = _sb.week_selector(3, 2)
    _check(_sel.count('aria-current="page"') == 1, fails,
           "B-4 canary: the week being read is not marked for a screen reader")
    _check('wk-b on' in _sel and 'wk-b now' in _sel, fails,
           "B-4 canary: the week being read and the week the season is in are not "
           "distinguished, so a reader in week 6 in November cannot tell them apart")

    # B-3: THE LENS. A tab chooses which games are on the board; a lens chooses which
    # facts each card shows. The whole mechanism is one attribute per part, so what has
    # to hold is the CONTRACT: the parts that belong to a lens declare it, and the parts
    # that belong to every lens declare nothing, because a part that wrongly declares one
    # disappears under the other three and the page still builds and still looks right on
    # the lens it was written for.
    _sbd_lens, _sb.SB_DATA = _sb.SB_DATA, None      # the control itself, not this week's: a week of UFL games alone draws two
    _lc = _sb.lens_control()
    _sb.SB_DATA = _sbd_lens
    _check(" hidden" in _lc, fails,
           "B-3 canary: the lens control does not ship hidden, so a reader with no "
           "JavaScript is shown four buttons that do nothing")
    _check(_lc.count("<button") == 4, fails,
           f"B-3 canary: the control does not carry four lenses: {_lc.count('<button')}")
    _check(_lc.count('aria-pressed="true"') == 1, fails,
           "B-3 canary: the control does not have exactly one lens pressed")
    _check(">Lines<" in _lc and ">Bets<" not in _lc, fails,
           "B-3 canary: the lens is named for an activity the desk does not do. The "
           "desk shows a line as a fact and makes no bet.")

    _gl = _gb("NFL", "IND", "KC", "2026-09-27T20:20", "pre")
    _gl["network"] = "NBC"
    _gl["line"] = {"provider": "DraftKings", "detail": "KC -6.5", "total": 47.5}
    _gl["away"]["id"], _gl["home"]["id"] = "11", "12"
    _gl["away"]["name"], _gl["home"]["name"] = "Colts", "Chiefs"
    # A nameless team must cost one line and never the build: "".split()[-1] raises.
    _gn = dict(_gl, id="NONAME")
    _gn["away"] = dict(_gl["away"], name="")
    _sb._tk_card(_gn, {}, desig={"chiefs": {"out": 2}}, items=[])
    _cardl = _sb._tk_card(_gl, {}, items=[])
    # NOT the countdown. Owner's ruling of 21 September: it ticks on the marquee only,
    # so a band card no longer has one and this loop would be asserting that a thing
    # which must not be there declares a lens. The marquee's own countdown is checked
    # below instead, which is where it now lives.
    for _part, _lens in (('class="tk-line"', "lines"),
                         ('class="tk-chip"', "watch")):
        _i = _cardl.find(_part)
        _check(_i >= 0 and f'data-lens-only="{_lens}"' in _cardl[_i - 60:_i + 120], fails,
               f"B-3 canary: {_part} does not declare the {_lens} lens, so it vanishes "
               f"under every lens including its own")
    # The score, the teams and the desk's own story belong to EVERY lens. A declaration
    # on any of them would empty the card.
    # THE COUNTDOWN IS THE MARQUEE'S AND NOWHERE ELSE. Twelve counters on a phone is
    # noise on the page and a minute of work every minute for the poll, on the battery.
    _check('data-countdown' not in _cardl, fails,
           "B-3 canary: a band card carries a ticking countdown; the ruling of 21 "
           "September puts it on the marquee only and a row states its kickoff in "
           "Eastern without moving")
    _check("data-countdown" in _sb._tk_countdown(_gl, marquee=True), fails,
           "B-3 canary: the marquee lost its countdown, so no game counts down at all")
    _check(_sb._tk_countdown(_gl) == "", fails,
           "B-3 canary: the card countdown is not switched off at the source")

    _mu = _cardl.find('class="tk-mu"')
    _check(_mu >= 0 and 'data-lens-only' not in _cardl[_mu:_mu + 90], fails,
           "B-3 canary: the matchup declared a lens, so three of the four lenses would "
           "show a card with no teams and no score on it")

    # D-2: A FORECAST IS ONLY A FORECAST WHILE IT IS IN THE FUTURE. Checkpoint 4 read
    # "Sunday's lists post about 6:50 PM ET" at 9:20 PM on Sunday, beside the page's own
    # count of 29 lists already posted, because the summary forecast from the earliest
    # game still without a list whether or not that game had kicked off hours earlier.
    # Checkpoint 3 found the same shape on the 4:05 and 4:25 cards. Third sighting.
    import datetime as _d2
    _n2 = _sb._build_now()

    def _g2(hours):
        _k = _n2 + _d2.timedelta(hours=hours)
        return {"id": f"g{hours}", "away_id": "1", "home_id": "2",
                "kickoff_utc": _k.strftime("%Y-%m-%dT%H:%M:%SZ")}

    # One game three hours gone with no list, one kicking the evening after next. The
    # gap is 30 hours and not 21 deliberately: at 21 the forecast time and the passed
    # game's time are the same clock reading a day apart, so a test that quoted one
    # would silently accept the other.
    _sum = _sb._ia_week_summary({"teams": []}, [_g2(-3), _g2(30)])
    _check("no list yet for 2 teams" in _sum, fails,
           f"D-2 canary: a game three hours past kickoff with no list was not reported "
           f"as one the desk is holding nothing for, counted per team: {_sum!r}")
    _check(_sum.count("post about") == 1, fails,
           f"D-2 canary: the summary forecast more than one posting time: {_sum!r}")
    _fc = _n2 + _d2.timedelta(hours=30) - _d2.timedelta(minutes=90)
    _check(_sb._et_clock(_fc) in _sum, fails,
           f"D-2 canary: the forecast did not come from the game still ahead: {_sum!r}")
    # and the past game's own time must not be the one quoted.
    _past = _sb._et_clock(_n2 - _d2.timedelta(hours=3) - _d2.timedelta(minutes=90))
    _check(_past not in _sum, fails,
           f"D-2 canary: the summary forecast a posting time that has already passed "
           f"({_past}): {_sum!r}")
    # with nothing waiting at all, neither sentence appears.
    _clean = _sb._ia_week_summary(
        {"teams": [{"id": "1", "count": 5, "first_seen": "2026-09-20",
                    "by_day": {}}]}, [])
    _check("post about" not in _clean and "no list yet" not in _clean, fails,
           f"D-2 canary: a week with nothing waiting still forecast something: {_clean!r}")

    # C-1: THE LINE AT OPEN. ESPN carries its odds object only while a game is still
    # scheduled and drops it at kickoff: measured on the Sunday night slate, 0 of 61
    # finals and 0 of 6 live games carried one. So the open line is whatever the last
    # build logged before kickoff, the cover ruling on a final has no other source, and
    # a logger that quietly forgets the open reading takes both clauses of the law with
    # it while every page still builds clean.
    import lines as _ln
    import tempfile as _tf, os as _lo
    import datetime as _cdt
    # THE CLOCK. lines.log() drops a game whose kickoff is more than KEEP_DAYS old, so a
    # fixture kickoff written as a calendar date goes stale on its own: 2026-09-27 plus
    # KEEP_DAYS (12) was 2026-10-09, and from that day every C-1 case below read an empty
    # file and the canary blocked every brief and every poller run. The kickoffs are now
    # built from one frozen clock, the run's own, and handed to log() as `now`, so the
    # window can never close under the fixture. The expired game is KEEP_DAYS + 30 behind
    # the same clock, so it is out of the window by the same arithmetic on every day.
    _cnow = _cdt.datetime.now(_cdt.timezone.utc).replace(microsecond=0)
    _cfmt = "%Y-%m-%dT%H:%M:%SZ"
    _ckick = (_cnow + _cdt.timedelta(days=2)).strftime(_cfmt)
    _cold = (_cnow - _cdt.timedelta(days=_ln.KEEP_DAYS + 30)).strftime(_cfmt)
    _lsave = _ln.OUT
    _ln.OUT = _lo.path.join(tempfile_dir := _tf.mkdtemp(), "lines.json")
    try:
        def _lg(detail, total, kick=_ckick):
            return [{"id": "L1", "start_utc": kick,
                     "line": {"provider": "DraftKings", "detail": detail,
                              "spread": -6.5, "total": total}}]
        _d1 = _ln.log(_lg("KC -6", 46.5), now=_cnow)
        _d2 = _ln.log(_lg("KC -6.5", 47.5), now=_cnow)
        _r = _ln.for_game(_d2, "L1")
        _check(_r and (_r["open"] or {}).get("detail") == "KC -6", fails,
             f"C-1 canary: the open line was overwritten by a later reading: "
             f"{(_r or {}).get('open')}")
        _check(_r and (_r["now"] or {}).get("detail") == "KC -6.5", fails,
             "C-1 canary: the latest reading was not kept")
        _check(_r and int(_r.get("moves") or 0) == 1, fails,
             f"C-1 canary: the move was not counted: {(_r or {}).get('moves')}")

        # An expired game leaves the file; a live one does not go with it.
        _old = _ln.log([{"id": "OLD", "start_utc": _cold,
                         "line": {"provider": "DraftKings", "detail": "X -1"}}], now=_cnow)
        _check("OLD" not in (_old.get("games") or {}), fails,
             "C-1 canary: a game months past its kickoff stayed in the file")
        _check("L1" in (_old.get("games") or {}), fails,
             "C-1 canary: the expiry sweep took a live game with it")

        # THE RULING. Arithmetic on two numbers, stated only about a named provider's
        # line, and a tie on either number is a push.
        _sb.LINES_DATA = _d2

        def _fin(sa, sh, total=47.5, detail="KC -6.5"):
            return {"id": "L1", "state": "post", "league": "NFL",
                    "away": {"abbr": "IND", "score": str(sa), "id": "11"},
                    "home": {"abbr": "KC", "score": str(sh), "id": "12"},
                    "line": {"provider": "DraftKings", "detail": detail,
                             "total": total}}
        _cov = _sb._tk_ruling(_fin(10, 24))      # KC by 14, over 6.5, 34 under 47.5
        _check("KC covered" in _cov, fails,
             f"C-1 canary: a 14-point win by a 6.5-point favourite did not cover: {_cov}")
        _check("Under 47.5" in _cov, fails,
             f"C-1 canary: 34 points did not read as under 47.5: {_cov}")
        _no = _sb._tk_ruling(_fin(21, 24))       # KC by 3, under 6.5, 45 under
        _check("KC did not cover" in _no, fails,
             f"C-1 canary: a 3-point win by a 6.5-point favourite covered: {_no}")
        _psh = _sb._tk_ruling(_fin(20, 26, 46, "KC -6"))   # exactly 6, exactly 46
        _check("KC pushed" in _psh and "Pushed 46" in _psh, fails,
             f"C-1 canary: an exact spread and an exact total were not pushes: {_psh}")
        _ovr = _sb._tk_ruling(_fin(31, 24, 47.5))
        _check("Over 47.5" in _ovr, fails,
             f"C-1 canary: 55 points did not read as over 47.5: {_ovr}")
        # The favourite comes from the detail string, never from the spread's sign: the
        # away side favoured must rule on the away side's margin.
        _awy = _sb._tk_ruling(_fin(30, 10, 47.5, "IND -6.5"))
        _check("IND covered" in _awy, fails,
             f"C-1 canary: an away favourite was ruled on the home team's margin: {_awy}")
        # No provider, no ruling, WHATEVER THE NUMBERS SAY. The first cut of this test
        # stripped the provider and the numbers together, so the ruling came back empty
        # because there was nothing to rule on, and the test passed with the attribution
        # guard deleted. The fixture keeps every number and removes only the name.
        _bare = dict(_fin(10, 24))
        _bare["line"] = {"detail": "KC -6.5", "total": 47.5}
        _sb.LINES_DATA = {"games": {}}
        _check(_sb._tk_ruling(_bare) == "", fails,
             "C-1 canary: a cover was ruled with no provider named")
        # and the same line WITH a name does rule, so the test above is about the name
        # and not about the fixture being unrulable.
        _named = dict(_bare)
        _named["line"] = dict(_bare["line"], provider="DraftKings")
        _check("KC covered" in _sb._tk_ruling(_named), fails,
             "C-1 canary: the attribution fixture cannot be ruled even when named, so "
             "the guard above proves nothing")
    finally:
        _ln.OUT = _lsave
        _sb.LINES_DATA = None

    # SC-3 (M-20, M-21): THE MARQUEE. Four shapes, on one fixture slate, because the
    # rule is about WHEN it is asked, not about what is on the board. On 17 Sep the
    # front page put a 0-0 Mets game in the marquee eight minutes before the only NFL
    # game of the night, and by 9 the next morning it had replaced the Bills result with
    # a 3 PM soccer fixture.
    import datetime as _dt3
    _ET3 = _sb._ET

    def _g3(league, away, home, kick_et, state, sa=None, sh=None):
        _k = _dt3.datetime.fromisoformat(kick_et).replace(tzinfo=_ET3) \
                 .astimezone(_dt3.timezone.utc)
        return {"league": league, "id": f"{away}{home}{kick_et}", "state": state,
                "start_utc": _k.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "away": {"abbr": away, "name": away, "score": sa},
                "home": {"abbr": home, "name": home, "score": sh}}

    def _at3(s):
        return _dt3.datetime.fromisoformat(s).replace(tzinfo=_ET3) \
                   .astimezone(_dt3.timezone.utc)

    def _mq3(games, when):
        m = _sb._sb_marquee_pick(games, _at3(when))
        return f"{m['away']['abbr']} at {m['home']['abbr']}" if m else None

    # Thursday night: the NFL game at 8:15, live MLB and WNBA alongside, and Sunday's
    # NFL slate already on the board.
    _thu = [_g3("NFL", "DET", "BUF", "2026-09-17T20:15", "pre"),
            _g3("MLB", "CHC", "CIN", "2026-09-17T19:10", "in", "2", "1"),
            _g3("WNBA", "CON", "ATL", "2026-09-17T19:30", "in", "70", "69"),
            _g3("NFL", "CAR", "ATL", "2026-09-20T13:00", "pre"),
            _g3("Soccer", "CHE", "BRE", "2026-09-18T15:00", "pre")]
    _check(_mq3(_thu, "2026-09-17T19:30") == "DET at BUF", fails,
           f"SC-3 canary: 45 minutes before kickoff the marquee was "
           f"{_mq3(_thu, '2026-09-17T19:30')}, not the NFL game")
    # the exact build that got it wrong: the 8:06 PM inactives snapshot
    _check(_mq3(_thu, "2026-09-17T20:06") == "DET at BUF", fails,
           f"SC-3 canary: the last snapshot before kickoff chose "
           f"{_mq3(_thu, '2026-09-17T20:06')}")
    # and two hours out it is NOT yet imminent, so a live game of another league leads
    _check(_mq3(_thu, "2026-09-17T18:00") != "DET at BUF", fails,
           "SC-3 canary: an NFL game two hours out took the marquee from a live game")

    _live = [dict(g) for g in _thu]
    _live[0].update(state="in", away={"abbr": "DET", "name": "DET", "score": "10"},
                    home={"abbr": "BUF", "name": "BUF", "score": "14"})
    _check(_mq3(_live, "2026-09-17T21:00") == "DET at BUF", fails,
           f"SC-3 canary: a live NFL game lost the marquee to "
           f"{_mq3(_live, '2026-09-17T21:00')}")

    # By Friday morning last night's games are all final: a Thursday 7:10 PM baseball
    # game is not still live at 9 AM, and a fixture that says so is testing a board that
    # cannot happen.
    _fin = [dict(g) for g in _thu]
    _fin[0].update(state="post", away={"abbr": "DET", "name": "DET", "score": "31"},
                   home={"abbr": "BUF", "name": "BUF", "score": "41"})
    _fin[1].update(state="post")
    _fin[2].update(state="post")
    _check(_mq3(_fin, "2026-09-18T09:00") == "DET at BUF", fails,
           f"SC-3 canary: the morning after, the marquee was "
           f"{_mq3(_fin, '2026-09-18T09:00')}, not the night's result")
    _check(_mq3(_fin, "2026-09-18T12:30") != "DET at BUF", fails,
           "SC-3 canary: the final still held the marquee after noon the next day")
    # Sunday: the 1 PM slate takes over from inside ninety minutes
    _check(_mq3(_fin, "2026-09-20T12:30") == "CAR at ATL", fails,
           f"SC-3 canary: at 12:30 on Sunday the marquee was "
           f"{_mq3(_fin, '2026-09-20T12:30')}, not the 1 PM slate")
    # M-20: upcoming sorts by league before kickoff
    _up = [_g3("Soccer", "CHE", "BRE", "2026-09-19T15:00", "pre"),
           _g3("NFL", "CAR", "ATL", "2026-09-20T13:00", "pre")]
    _check(_mq3(_up, "2026-09-19T09:00") == "CAR at ATL", fails,
           f"SC-3 canary: an earlier soccer fixture outranked the NFL game "
           f"({_mq3(_up, '2026-09-19T09:00')})")
    # M-21: a recent final outranks an upcoming game in the card order
    _check(_sb._sb_state_rank(_fin[0], _at3("2026-09-18T09:00"))
           < _sb._sb_state_rank(_thu[3], _at3("2026-09-18T09:00")), fails,
           "SC-3 canary: a final from last night ranked below a fixture three days out")

    # N-7b: A LISTING BELONGS TO THE DAY IT WAS SEEN, AND A REPEAT IS TWO LISTINGS.
    # The merge kept a player once, at his first sighting, so a player inactive on the
    # 13th and again on the 17th carried only the 13th and the 17th's list undercounted
    # him. It keeps every sighting now, keyed on the Eastern day it was seen, with one
    # exception that is not an exception: a list put up for a Sunday game is still on
    # the feed on Monday, and an NFL team never plays on consecutive days, so a sighting
    # on the day after a day the player was already seen is the same list still
    # standing.
    import tempfile as _tf7, os as _os7, json as _js7
    import inactives as _ia7
    _t7 = _tf7.mkdtemp()

    def _snap7(day, stamp, names):
        _js7.dump({"day": day, "last_poll": stamp, "teams": {"2": {
            "id": "2", "team": "Acme Rockets",
            "players": {n: {"name": n, "pos": "DT", "first_seen": stamp}
                        for n in names}}}},
            open(_os7.path.join(_t7, f"inactives-{day}.json"), "w"))

    # Sunday's list, the same list still on the feed on Monday, then Thursday's list.
    _snap7("2026-09-13", "2026-09-13T18:03:08Z", ["Repeat Player", "Week One Only"])
    _snap7("2026-09-14", "2026-09-14T13:00:00Z", ["Repeat Player", "Week One Only"])
    _snap7("2026-09-17", "2026-09-17T23:06:43Z", ["Repeat Player", "Week Two Only"])
    _old7 = _ia7.SNAP_DIR
    try:
        _ia7.SNAP_DIR = _t7
        _b7 = _ia7.board()
        _tm7 = _b7["teams"][0]
        _days7 = {d["day"]: [p["name"] for p in d["players"]] for d in _tm7["by_day"]}
        _check(sorted(_days7) == ["2026-09-13", "2026-09-17"], fails,
               f"N-7b canary: listings grouped under {sorted(_days7)}, expected the "
               f"13th and the 17th (Monday is Sunday's list still standing)")
        _check("Repeat Player" in _days7.get("2026-09-13", []), fails,
               "N-7b canary: the repeat is missing from the 13th")
        _check("Repeat Player" in _days7.get("2026-09-17", []), fails,
               "N-7b canary: the repeat is missing from the 17th")
        _check("Week Two Only" in _days7.get("2026-09-17", []), fails,
               "N-7b canary: the 17th's own listing is missing")
        _check(_tm7["first_seen"].startswith("2026-09-17"), fails,
               f"N-7b canary: the team is stamped {_tm7['first_seen']}, "
               f"not its latest list")
        _seen7 = {}
        for d in _tm7["by_day"]:
            for _pp in d["players"]:
                _seen7.setdefault(_pp["name"], set()).add(_pp.get("first_seen"))
        _check(len(_seen7.get("Repeat Player", set())) == 2, fails,
               "N-7b canary: the repeat's two listings do not carry their own dates")
        # and a stray file in the directory must not take a real day's place
        _js7.dump({"day": "x", "teams": {}},
                  open(_os7.path.join(_t7, "inactives-2026-09-17 2.json"), "w"))
        _js7.dump({"day": "x", "teams": {}},
                  open(_os7.path.join(_t7, "inactives-backup.json"), "w"))
        # A window of three must be the three latest DATES, not the three last
        # filenames: with the old slice the two strays and one real file were the
        # window and two real days fell out.
        _w7 = _ia7.load_week(days=3) or {"teams": {}}
        _days7b = sorted({p.get("day") for t in (_w7.get("teams") or {}).values()
                          for p in (t.get("players") or {}).values() if p.get("day")})
        # Two days, not three: the 14th is the 13th's list still standing, so it
        # carries the 13th's date. What this proves is that the 13th survived a window
        # of three; with the old filename slice the strays took its place and the
        # window held only the 17th.
        _check(_days7b == ["2026-09-13", "2026-09-17"], fails,
               f"N-7b canary: stray files took a real day's place; window held "
               f"{_days7b}")
    finally:
        _ia7.SNAP_DIR = _old7

    # A-5: THE FANTASY CORRECTIONS. Each one was a shallow test answering yes about
    # the whole week when the question was about one game.
    import datetime as _dt5
    _ET5 = _sb._ET

    def _gm5(away, home, aid, hid, kick_et):
        _k = _dt5.datetime.fromisoformat(kick_et).replace(tzinfo=_ET5) \
                  .astimezone(_dt5.timezone.utc)
        return {"away": away, "home": home, "away_id": aid, "home_id": hid,
                "kickoff_utc": _k.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "kickoff_et": "1:00 PM ET", "day_et": "Sun 20 Sep"}

    def _pl5(name, seen_et):
        _t = _dt5.datetime.fromisoformat(seen_et).replace(tzinfo=_ET5) \
                  .astimezone(_dt5.timezone.utc)
        return {"name": name, "pos": "WR", "day": seen_et[:10],
                "first_seen": _t.strftime("%Y-%m-%dT%H:%M:%SZ")}

    # ATL's list is up for the 1 PM game; TEN's 4:25 list is not.
    _atl5 = {"team": "Atlanta Falcons", "id": "1", "count": 1,
             "players": [_pl5("Posted Player", "2026-09-20T11:31")],
             "first_seen": "2026-09-20T15:31:00Z"}
    _ten5 = {"team": "Tennessee Titans", "id": "10", "count": 1,
             "players": [_pl5("Last Week Only", "2026-09-13T14:03")],
             "first_seen": "2026-09-13T18:03:00Z"}
    _board5 = {"teams": [_atl5, _ten5], "total": 2}
    _w2w5 = {"weeks": [{"week": 2, "games": [
        _gm5("CAR", "ATL", "29", "1", "2026-09-20T13:00"),
        _gm5("PHI", "TEN", "21", "10", "2026-09-20T16:25")]}]}

    _old5 = getattr(_sb, "W2W_DATA", None)
    _oldwk = _sb._ia_week
    try:
        _sb.W2W_DATA = _w2w5
        _sb._ia_week = lambda: (2, False)
        # the flag only where the list has posted
        _r_atl = _sb._dg_ruling({"team": "Atlanta Falcons", "name": "Posted Player"},
                                _board5, _w2w5, set())
        _check("active" in _r_atl, fails,
               f"A-5 canary: a posted list produced no ruling: {_r_atl!r}")
        _r_ten = _sb._dg_ruling({"team": "Tennessee Titans", "name": "Someone"},
                                _board5, _w2w5, set())
        _check("active" not in _r_ten and "inactive" not in _r_ten, fails,
               f"A-5 canary: a team whose list has not posted was ruled on: {_r_ten!r}")
        _check("posts about" in _r_ten, fails,
               f"A-5 canary: the row did not say when the list posts: {_r_ten!r}")
        # the hub counts the week, not the merge
        _lists, _players = _sb._ia_week_totals(_board5, _w2w5)
        _check((_lists, _players) == (1, 1), fails,
               f"A-5 canary: the hub counted {_lists} lists and {_players} players, "
               f"not this week's one and one")
    finally:
        _sb.W2W_DATA = _old5
        _sb._ia_week = _oldwk

    # the league tag is checked against the teams the story names
    _sb._TEAM_VOCAB = {"NFL": {"Buffalo Bills", "Detroit Lions", "Atlanta Falcons"},
                       "CFB": {"Vanderbilt", "NC State"}}
    _vandy = {"title": "Vanderbilt defeats NC State 35-31 on a final-play fumble",
              "dek": "", "tags": ["nfl", "scores-results", "college"]}
    _check(_sb._league_from_teams(_vandy) == "CFB", fails,
           "A-5 canary: a college recap did not read as college from its teams")
    _check("nfl" not in [t.lower() for t in _sb.display_tags(_vandy)], fails,
           f"A-5 canary: the nfl chip survived on a college recap: "
           f"{_sb.display_tags(_vandy)}")
    _bills = {"title": "Buffalo Bills open Highmark Stadium against the Detroit Lions",
              "dek": "", "tags": ["nfl"]}
    _check(_sb._league_from_teams(_bills) == "NFL", fails,
           "A-5 canary: an NFL story did not read as NFL from its teams")
    # NO EVIDENCE MEANS NO OVERRIDE. The vocabulary is full names, because half the
    # NFL's nicknames are ordinary English, so a story that only says "Bills" gives
    # this check nothing to go on and keeps exactly the tags the desk gave it.
    _nick = {"title": "Bills open Highmark Stadium in a Lions matchup", "dek": "",
             "tags": ["nfl"]}
    _check(_sb._league_from_teams(_nick) == "", fails,
           "A-5 canary: a bare nickname was treated as evidence of a league")
    _check([t.lower() for t in _sb.display_tags(_nick)] == ["nfl"], fails,
           f"A-5 canary: a story with no team evidence lost its tag: "
           f"{_sb.display_tags(_nick)}")
    _sb._TEAM_VOCAB = {"NFL": set(), "CFB": {"Buffalo"}}
    _check(_sb._league_from_teams(_bills) == "", fails,
           "A-5 canary: the check ran without an NFL vocabulary to subtract")
    _sb._TEAM_VOCAB = None

    # N-7c: A LISTING BELONGS TO A GAME. N-7b kept every sighting with its own date,
    # which is right, and the page still grouped by team across the whole eight-day
    # window: on Friday /fantasy/inactives read "Week 2 inactives, 207 players, 31
    # teams" when Week 2 had two lists and fourteen players, Detroit's section under DET
    # at BUF carried its 13 September list as well, and the homepage rail said Sunday's
    # lists were posted.
    import datetime as _dt7c
    _ET7 = _sb._ET

    def _gm7(away, home, aid, hid, kick_et):
        _k = _dt7c.datetime.fromisoformat(kick_et).replace(tzinfo=_ET7) \
                  .astimezone(_dt7c.timezone.utc)
        return {"away": away, "home": home, "away_id": aid, "home_id": hid,
                "kickoff_utc": _k.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "kickoff_et": "8:15 PM ET", "day_et": "Thu 17 Sep"}

    def _pl7(name, seen_et, day):
        _t = _dt7c.datetime.fromisoformat(seen_et).replace(tzinfo=_ET7) \
                  .astimezone(_dt7c.timezone.utc)
        return {"name": name, "pos": "DT", "day": day,
                "first_seen": _t.strftime("%Y-%m-%dT%H:%M:%SZ")}

    # Detroit carries both weeks' listings, as the board does after N-7b.
    _det7 = {"team": "Detroit Lions", "id": "8", "count": 3,
             "players": [_pl7("Week Two Player", "2026-09-17T19:05", "2026-09-17"),
                         _pl7("Both Weeks", "2026-09-17T19:05", "2026-09-17"),
                         _pl7("Week One Only", "2026-09-13T14:03", "2026-09-13")],
             "first_seen": "2026-09-17T23:05:00Z"}
    _buf7 = {"team": "Buffalo Bills", "id": "2", "count": 2,
             "players": [_pl7("Bills One", "2026-09-17T19:06", "2026-09-17"),
                         _pl7("Bills Two", "2026-09-17T19:06", "2026-09-17")],
             "first_seen": "2026-09-17T23:06:00Z"}
    _car7 = {"team": "Carolina Panthers", "id": "29", "count": 2,
             "players": [_pl7("Panther One", "2026-09-13T14:03", "2026-09-13"),
                         _pl7("Panther Two", "2026-09-13T14:03", "2026-09-13")],
             "first_seen": "2026-09-13T18:03:00Z"}
    _board7 = {"teams": [_det7, _buf7, _car7], "total": 7}
    _games7 = [_gm7("DET", "BUF", "8", "2", "2026-09-17T20:15"),
               _gm7("CAR", "ATL", "29", "1", "2026-09-20T13:00")]

    _got7 = _sb._ia_team_for_game(_det7, _games7[0])
    _check(_got7 and _got7["count"] == 2, fails,
           f"N-7c canary: Detroit's section under DET at BUF held "
           f"{_got7 and _got7['count']} listings, not the two from that game")
    _check(_got7 and all("Week One" not in p["name"] for p in _got7["players"]), fails,
           "N-7c canary: a 13 September listing appeared under the 17 September game")
    _check(_sb._ia_team_for_game(_car7, _games7[1]) is None, fails,
           "N-7c canary: Carolina showed a list for a game whose list has not posted")
    _sum7 = _sb._ia_week_summary(_board7, _games7)
    _check(_sum7.startswith("2 lists posted, 4 players"), fails,
           f"N-7c canary: the header read {_sum7!r}, not this week's lists")
    # D-2: this assertion used to read "post about 11:30 AM ET" from a 20 September
    # fixture, which is a forecast of a time that passed months ago and is the exact
    # defect checkpoint 4 found on the live page. The fixture keeps its posted lists and
    # gains a game that is genuinely ahead, so the header is still tested for saying
    # when the rest post, against a game where "the rest" are still to come.
    import datetime as _d7
    _ahead7 = (_sb._build_now() + _d7.timedelta(hours=26))
    _games7b = _games7 + [_gm7("NYJ", "MIA", "20", "15",
                               _ahead7.astimezone(_sb._ET).strftime("%Y-%m-%dT%H:%M"))]
    _sum7b = _sb._ia_week_summary(_board7, _games7b)
    _check("post about " + _sb._et_clock(_ahead7 - _d7.timedelta(minutes=90))
           in _sum7b, fails,
           f"N-7c canary: the header did not say when the rest post: {_sum7b!r}")
    _check("post about" not in _sum7, fails,
           f"N-7c canary: a slate whose games have all kicked off still forecast a "
           f"posting time (D-2): {_sum7!r}")
    _check("posts about" in _sb._ia_expected(_games7[1]), fails,
           f"N-7c canary: the awaiting card read {_sb._ia_expected(_games7[1])!r}")
    # and nothing is lost: what is not this week's is on the earlier page
    _earlier7 = _sb._ia_earlier(_board7, _games7)
    _n7 = sum(t["count"] for t in _earlier7)
    _check(_n7 == 3, fails,
           f"N-7c canary: {_n7} earlier listings kept, expected the 3 from 13 September")

    # H-1: THIS GAME'S LIST COMES FROM THIS GAME'S DAY, NOT THE WEEK'S MERGE.
    # board() merges eight days and keeps a player's FIRST sighting, so a team that had
    # a list in Week 1 carries a Week 1 stamp forever and the game-page window rejected
    # it for every later game; a player inactive in both weeks also kept his Week 1
    # stamp and vanished from Week 2's list. On 17 Sep that left tonight's game page
    # saying "post about 6:45 PM ET" at 7:07 PM with both lists already up.
    import tempfile as _tf, os as _os1, json as _js1, datetime as _dt1
    import inactives as _ia1
    _kick = _dt1.datetime.now(_dt1.timezone.utc) + _dt1.timedelta(hours=1)
    _day = _kick.astimezone(_sb._ET).strftime("%Y-%m-%d")
    _tmp = _tf.mkdtemp()
    _js1.dump({"day": _day, "teams": {"2": {
        "id": "2", "team": "Acme Rockets",
        "players": {"p1": {"name": "Tonight Player", "pos": "DT",
                           "first_seen": (_kick - _dt1.timedelta(minutes=90))
                           .strftime("%Y-%m-%dT%H:%M:%SZ")}}}}},
        open(_os1.path.join(_tmp, f"inactives-{_day}.json"), "w"))
    _old_dir = _ia1.SNAP_DIR
    try:
        _ia1.SNAP_DIR = _tmp
        _g1 = {"league": "NFL", "start_utc": _kick.strftime("%Y-%m-%dT%H:%M:%SZ"),
               "home": {"id": "2", "abbr": "ACM"}, "away": {"id": "99", "abbr": "OTH"}}
        # the merged board says this team was last seen a week ago
        _stale = {("NFL", "2"): {"team": "Acme Rockets", "id": "2", "count": 8,
                                 "first_seen": (_kick - _dt1.timedelta(days=4))
                                 .strftime("%Y-%m-%dT%H:%M:%SZ"), "players": []}}
        _got1 = _sb._ia_for_game(_g1, _stale, "home")
        _check(bool(_got1), fails,
               "H-1 canary: tonight's day-file list was rejected because the week's "
               "merge stamped the team with an earlier week")
        _check(bool(_got1) and _got1.get("count") == 1, fails,
               f"H-1 canary: wrong list returned: {_got1 and _got1.get('count')}")
        # and a team with no list for this day still returns nothing
        _g2 = dict(_g1, home={"id": "77", "abbr": "NON"})
        _check(_sb._ia_for_game(_g2, {}, "home") is None, fails,
               "H-1 canary: a team with no list for this game returned one")
    finally:
        _ia1.SNAP_DIR = _old_dir

    # H-6: THE COUNT LINE NAMES WHAT THE TAB HOLDS. A panel showing fifteen final
    # scorecards said "No games today - 1 game Thursday", because the finals branch sat
    # after the upcoming-games branch and a pool that holds yesterday's finals almost
    # always holds the next fixture too. Finals are named first when the panel has them.
    import datetime as _dt6
    import re as _re6
    import site_build as _sb
    # THE FIXTURE AND THE LINE READ ONE CLOCK. The line asks _build_now(), which the gate's
    # own build had already cached minutes earlier, while this fixture read the wall clock:
    # two clocks that agree except across a day boundary. Cause C was a different bug, but
    # it was this same shape, a fixture anchored to a clock the code under test does not use.
    _now6 = _sb._build_now()

    def _g6(state, dd):
        # ANCHORED IN EASTERN, not in UTC. This built "yesterday" as now-1day at 23:10
        # UTC, and after 8 PM Eastern the UTC date has already rolled, so the finals
        # landed at 7:10 PM TODAY and the count line correctly said "15 games today".
        # A fixture that changes meaning with the hour it runs at is not a fixture.
        _et_now = _now6.astimezone(_sb._ET)
        _t = (_et_now + _dt6.timedelta(days=dd)).replace(
            hour=19, minute=10, second=0, microsecond=0).astimezone(_dt6.timezone.utc)
        return {"league": "MLB", "id": f"x{dd}{state}", "state": state,
                "status_short": "Final" if state == "post" else "",
                "start_utc": _t.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "away": {"abbr": "PHI", "name": "Phillies", "score": "4"},
                "home": {"abbr": "NYM", "name": "Mets", "score": "2"}}

    def _count6(games):
        import build_manifest as _bm6
        return _bm6.count_line(_bm6.build(
            _now6, {"leagues": [{"league": "MLB", "games": games}],
                    "fetched_at": _now6.strftime("%Y-%m-%dT%H:%M:%SZ")}, None))

    _c6 = _count6([_g6("post", -1) for _ in range(15)] + [_g6("pre", 7)])
    # S-1 item 0: the count is the manifest's. Finals dated yesterday are not today's games;
    # the line says nothing is on today and names the next day that has a game.
    _wd6 = (_now6.astimezone(_sb._ET) + _dt6.timedelta(days=7)).strftime("%A")
    _check(_c6 == f"No games today \u00b7 1 game {_wd6}", fails,
           f"H-6 canary: a panel of 15 finals plus an upcoming game said {_c6!r}")
    _c6b = _count6([_g6("pre", 1) for _ in range(3)])
    _check(_c6b.startswith("No games today"), fails,
           f"H-6 canary: a panel with only upcoming games said {_c6b!r}")

    # S-L3 DATA-ABBR CARRIES AN ABBREVIATION. The folded band rows put the side name in
    # data-abbr ("away", "home"), so anything reading that attribute across the band met
    # 34 of each before it met a single team, and the my-teams reorder silently matched
    # nothing. The attribute is a contract now: the side lives in data-side.
    _fold = _sb._tk_fold({"league": "NFL", "state": "pre",
                          "away": {"abbr": "BUF", "name": "Bills", "score": None},
                          "home": {"abbr": "DET", "name": "Lions", "score": None}}, {}) \
        if hasattr(_sb, "_tk_fold") else ""
    if _fold:
        import re as _re2
        _abbrs = _re2.findall(r'data-abbr="([^"]*)"', _fold)
        _check(_abbrs and not ({"away", "home"} & set(_abbrs)), fails,
               f"band canary: data-abbr carries a side name, not a team: {_abbrs[:4]}")

    # TAG-INTEGRITY REGRESSION (owner directive 2026-07-28, proven test case): the
    # "Severe weather" chip once linked a Tour de France story whose dek mentioned a
    # wildfire once. That exact mismatch must fail the build forever.
    import re as _re
    import site_build as _sb
    _rx = _re.compile(r"\b(?:hurricane|tropical storm|landfall|wildfire|evacuation order)\b", _re.I)
    _tdf = {"title": "Tadej Pogacar wins 2026 Tour de France, his fifth title",
            "dek": "The final stage was shortened due to police reassignment for "
                   "wildfire emergency response in southwest France.",
            "key_fact": "Pogacar sealed the win in Paris."}
    _wx = {"title": "Wildfire advances to nine miles from Bordeaux amid evacuation order",
           "dek": "Crews battled the blaze overnight.", "key_fact": "42,000 hectares burned."}
    _check(_sb.tracking_match(_tdf, _rx) is False, fails,
           "tag integrity: a passing 'wildfire' mention still hijacks the Severe weather "
           "chip (the exact 2026-07-27 mislink)")
    _check(_sb.tracking_match(_wx, _rx) is True, fails,
           "tag integrity: a genuine severe-weather story no longer matches its chip")

    # full offline replay end-to-end over the fixture
    e2e_fails = _run(FIXTURE_TEST, "replay e2e", _replay_e2e)
    fails.extend(e2e_fails)
    fails.extend(_run(FIXTURE_TEST, "dedupe guard", lambda: _dedupe_guard_canary()))
    fails.extend(_run(FIXTURE_TEST, "boundary", lambda: _boundary_canary()))
    fails.extend(_run(FIXTURE_TEST, "merge state", lambda: _merge_state_canary()))
    fails.extend(_run(FIXTURE_TEST, "edition repair", lambda: _edition_repair_canary()))

    # fail-closed canaries
    fails.extend(_run(FIXTURE_TEST, "fail closed", lambda: _failclosed_canaries(cfg)))

    # contract ladder + slot recovery (the 2026-07-15 self-healing layer)
    fails.extend(_run(FIXTURE_TEST, "contract ladder", lambda: _contract_ladder_canary(cfg)))
    fails.extend(_run(FIXTURE_TEST, "n1", lambda: _n1_canary()))

    # S-61: last, because its build() resets site_build's globals to the fixture slate's
    import plate_canary as _plc
    _live_slate = []
    fails.extend(_run(FIXTURE_TEST, "slate layout 375 and 1440", lambda: _plc.slate_layout(_fixture_tree(), live=_live_slate)))   # S-61: the floor is 375
    fails.extend(_run(CANARY, "slate layout 320", lambda: _live_slate))   # S-61: 320 warns, never fails
    import fast_canary as _fsc
    # S-DONE point 6: the faults Lighthouse named on production (an aria-label with no role) and the bytes of the two new scripts
    fails.extend(_run(FIXTURE_TEST, "fast", lambda: _fsc.fast_canary(_fixture_tree())))
    import found_canary as _fnc
    # S-DONE point 9: the words a searcher types on the home's title, description and masthead; an About page
    # that says who runs the site; a SportsEvent for each of the day's games on the home and Scores
    fails.extend(_run(FIXTURE_TEST, "found", lambda: _fnc.found_canary(_fixture_tree()) + _fnc.events(_built_tree())))
    import whole_canary as _whc
    # S-DONE point 5: every internal link, every page's head and the sitemaps, counted on the day's build;
    # and no page of any type wider than 375 or 1440, with the phone tab bar drawn on each
    fails.extend(_run(FIXTURE_TEST, "whole", lambda: _whc.whole_canary(_built_tree())))
    fails.extend(_run(FIXTURE_TEST, "page width, every page type", lambda: _plc.type_widths(_fixture_tree())))
    import clean_canary as _clc
    # S-DONE point 4: the words a page prints (zero of each on the day's build and the slate), and in a browser
    # on every page type nothing cut by an ellipsis, a clamp or a hidden overflow and nothing drawn empty
    fails.extend(_run(FIXTURE_TEST, "clean", lambda: _clc.unit() + _clc.clean_canary(_built_tree(), "the day's build")
                      + _clc.clean_canary(_fixture_tree(), "the slate")))
    fails.extend(_run(FIXTURE_TEST, "clean read, every page type", lambda: _plc.clean_read(_fixture_tree())))
    import honest_canary as _hnc
    # S-DONE point 2: every count on the board against the cards under it, on the day's build and on the slate
    fails.extend(_run(FIXTURE_TEST, "honest counts", lambda: _hnc.honest_canary(_built_tree()) + _hnc.honest_canary(_fixture_tree())))
    # S-DONE point 3: a name on every card, and on the slate a line and conditions (or why not) on every game to come
    fails.extend(_run(FIXTURE_TEST, "readable", lambda: _hnc.late_night() + _hnc.readable(_built_tree()) + _hnc.readable(_fixture_tree(), slate=True)))
    # S-CHECKIN item 4 (Jack, November 26): after midnight the home and Scores stay on the day a late
    # game is still on, every label keeps its real date, and the home rolls with the re-read that has it final
    import rollover_canary as _roc
    fails.extend(_run(FIXTURE_TEST, "rollover", lambda: _roc.rollover()))
    import live_canary as _lvc
    fails.extend(_run(FIXTURE_TEST, "live", lambda: _lvc.live_canary(_fixture_tree())))   # S-DONE: the board re-read in place, no deploy
    fails.extend(_run(FIXTURE_TEST, "runner", _runner_canary))   # S-61: a canary cannot return a failing status

    # S-61: the two kinds, counted by the runner, and every warning a live canary printed, by name
    nfx = sum(1 for k, _n, _c in CHECKS_RUN if k == FIXTURE_TEST)
    ncn = sum(1 for k, _n, _c in CHECKS_RUN if k == CANARY)
    print(f"\nchecks: {nfx} fixture test(s) gate this run, {ncn} live canar(y/ies) warn only "
          f"({', '.join(n for k, n, _c in CHECKS_RUN if k == CANARY)})")
    print(f"live canaries: {len(CANARY_WARNINGS)} warning(s)")
    for n, x in CANARY_WARNINGS:
        print(f"  warning ({n}): {x}")
    if fails:
        for f in fails:
            gh("error", "canary: " + f)
        print(f"\nLAYER 1 CANARY: FAIL ({len(fails)} problem(s)) -> promotion BLOCKED (exit 1)")
        return 1
    print("LAYER 1 CANARY: PASS -> pipeline wired, shill/dedupe belts work, offline replay "
          "end-to-end produces a DRAFT-tagged review queue, and every fail-closed gate holds.")
    return 0


def _boundary_canary():
    """The inverted-advisory failure, pinned as fixtures.

    On 2026-07-30 the desk drafted a hardware-wallet firmware advisory twice and the approver
    rejected it twice on accuracy, correctly: the second draft implied users on the PATCHED
    version were the ones at risk. These cases lock the four properties that stop that draft
    ever existing, plus the one case that must still publish, because a gate that holds every
    security story is just a slower way to leave readers uninformed."""
    fails = []
    import boundary as bnd
    import publish as pubmod
    import researcher
    import writer

    # CHASSIS SYNC, same discipline as dedupe.py: one file, three repositories, one hash.
    _sha = __import__("hashlib").sha256(open(bnd.__file__, "rb").read()).hexdigest()[:16]
    _check(_sha == "0cf27e0f447f1031", fails,
           f"boundary: this desk's boundary.py is {_sha}, the chassis copy is 0cf27e0f447f1031. "
           f"The module was changed in one repo and not the others; re-sync all three.")

    # (1) CLASSIFICATION. A firmware advisory with a version in it is boundary-class; a
    # security story with no boundary in it is not, or every story becomes a held story.
    _check(bnd.is_boundary_story(
        "Conference bans the bat model, with the rule taking effect from August 1",
        "The recall notice covers model years 2023 through 2025."), fails,
        "boundary: a firmware advisory naming a version is not classified boundary-class; "
        "the fields that stop an inverted range would never be required")
    # Both negatives fire exactly ONE half of the classifier. That is deliberate: an earlier
    # pair fired neither, so relaxing the rule from AND to OR left them passing and the
    # sabotage run went clean. A negative fixture that no plausible break can flip is not a
    # test, and this is the second time on this desk a canary has passed over nothing.
    _check(not bnd.is_boundary_story(
        "Home side wins 4 to 2 before a crowd of more than 60,000",
        "The result moves them above their rivals in the table."), fails,
        "boundary: an ordinary market story is classified boundary-class on its numbers "
        "alone; the gate will hold stories that have no boundary to confirm")
    _check(not bnd.is_boundary_story(
        "Equipment maker issues a product recall and names no models yet",
        "The company said a full notice would follow and gave no further detail."), fails,
        "boundary: a security story with no version, date or threshold anywhere in it is "
        "classified boundary-class, so it can never satisfy fields that do not exist for it")

    # (2) VERBATIM, NOT PARAPHRASE. This is the whole point: "4.0.1 and earlier" tidied into
    # "up to 4.0.1" means the same thing to a reader and means the check has stopped running.
    advisory = [{"url": "https://blog.coinkite.com/advisory-2026-07",
                 "source_text": "Affected: Mk4 firmware 4.0.0 and earlier. Fixed in firmware "
                                "4.0.1. Users should update to 4.0.1 immediately."}]
    good = {"affected": "Mk4 firmware 4.0.0 and earlier", "fixed": "firmware 4.0.1",
            "user_action": "update to 4.0.1 immediately",
            "advisory_url": "https://blog.coinkite.com/advisory-2026-07"}
    ok, why = bnd.check_against_sources(good, advisory)
    _check(ok, fails, f"boundary: a block quoted verbatim from the advisory failed the "
                      f"check ({why}); the gate would hold every advisory story")

    tidied = dict(good, affected="versions up to 4.0.0")
    ok2, _ = bnd.check_against_sources(tidied, advisory)
    _check(not ok2, fails,
           "boundary: a paraphrased affected-versions string passed as verbatim; paraphrase "
           "is the exact step that inverted the Coldcard draft")

    inverted = dict(good, affected="Mk4 firmware 4.0.1 and later")
    ok3, _ = bnd.check_against_sources(inverted, advisory)
    _check(not ok3, fails,
           "boundary: an INVERTED range passed the advisory check; this is the published "
           "claim the whole change exists to prevent")

    # (3) SECOND-HAND IS NOT PRIMARY. A field quoted out of a news write-up of the advisory
    # is where the direction flips, so only text fetched from the advisory URL counts.
    ok4, why4 = bnd.check_against_sources(
        good, [{"url": "https://example.test/news-story",
                "source_text": "Affected: Mk4 firmware 4.0.0 and earlier. Fixed in firmware "
                               "4.0.1."}])
    _check(not ok4 and any("primary" in r for r in why4), fails,
           "boundary: the check accepted a news write-up as the advisory; second-hand "
           "sourcing is where a version range gets restated and inverted")

    for f in ("affected", "fixed", "user_action", "advisory_url"):
        ok5, _ = bnd.check_against_sources({k: v for k, v in good.items() if k != f}, advisory)
        _check(not ok5, fails, f"boundary: a block missing {f!r} passed as complete")

    # (4) THE WRITER GETS NO SAY. writer.py COPIES the block; if it ever starts trusting the
    # model's rendering of it, a paraphrase is back in the pipeline.
    art = {"title": "T", "body": "b", "boundary": {"affected": "WHATEVER THE MODEL SAID",
                                                   "fixed": "x", "user_action": "y",
                                                   "advisory_url": "z"}}
    writer._carry_boundary(art, {"brief": {"boundary": good, "boundary_required": True,
                                           "boundary_ok": True}})
    _check(art.get("boundary") == good, fails,
           "boundary: writer._carry_boundary did not overwrite the model's block with the "
           "brief's; the writer is restating the version range again")
    _check("_carry_boundary" in inspect.getsource(writer.validate), fails,
           "boundary: writer.validate no longer calls _carry_boundary, so nothing copies the "
           "fields and the draft carries whatever the model wrote")

    # (5) THE GATE IS FAIL-CLOSED AND READS THE DRAFT. An unconfirmed boundary holds, with no
    # retry path: retrying cannot make a vendor advisory fetchable.
    # Built fresh, NOT from art: _carry_boundary stamped boundary_ok=True onto art above, so
    # reusing it made the never-checked case inherit that True and pass for the wrong reason.
    # The absent-key case is the one that matters most here, so it has to be genuinely absent.
    base = {"title": "T", "body": "b", "boundary": dict(good)}
    _check(pubmod.boundary_block({"article_draft": dict(base, boundary_required=True,
                                                        boundary_ok=True)}) == "", fails,
           "boundary: publish is holding a story whose boundary IS confirmed")
    for bad in ({"boundary_required": True, "boundary_ok": False},
                {"boundary_required": True, "boundary_ok": None},
                {"boundary_required": True}):
        _check(pubmod.boundary_block({"article_draft": dict(base, **bad)}) != "", fails,
               f"boundary: publish let a boundary-class story through with {bad}; an "
               f"unconfirmed who-is-affected claim reached a reader")
    _check(pubmod.boundary_block({"article_draft": {"boundary_required": True,
                                                    "boundary_ok": True}}) != "", fails,
           "boundary: publish let through a story marked confirmed that carries no block to "
           "render; the panel would be absent and the prose says nothing about it, by design")
    _check(pubmod.boundary_block({"article_draft": {"title": "ordinary story"}}) == "", fails,
           "boundary: publish is holding an ordinary story that has no boundary at all")
    _check("boundary_block(" in inspect.getsource(pubmod.run), fails,
           "boundary: publish.run no longer calls boundary_block; the gate is unreachable "
           "and this canary is testing dead code")

    # (6) THE RESEARCHER STAMPS BOTH DIRECTIONS. A missing key and a negative answer look
    # identical downstream, and only one of them means the check ran.
    brief = {"id": "c011", "core_claim": "Coinkite patched a firmware flaw in 4.0.1."}
    researcher._stamp_boundary(brief, {"headline": "Coldcard firmware vulnerability lets an "
                                                   "attacker extract the seed",
                                       "source_texts": advisory})
    _check(brief.get("boundary_required") is True and brief.get("boundary_ok") is False, fails,
           f"boundary: a boundary-class brief with no block was stamped "
           f"required={brief.get('boundary_required')!r} ok={brief.get('boundary_ok')!r}; "
           f"the publish gate reads these and would let it through")
    plain = {"id": "c020", "core_claim": "Bitcoin traded near flat."}
    researcher._stamp_boundary(plain, {"headline": "Bitcoin holds steady", "source_texts": []})
    _check(plain.get("boundary_required") is False, fails,
           "boundary: an ordinary story was stamped boundary_required; every story would "
           "need a vendor advisory to publish")
    _check("_stamp_boundary" in inspect.getsource(researcher.validate), fails,
           "boundary: researcher.validate no longer calls _stamp_boundary, so no brief is "
           "ever classified and the gate never fires")

    # (7) RENDERING. Nothing is composed into a sentence, and an incomplete block renders
    # nothing at all rather than a panel with a blank row where the fix version goes.
    _check([lab for lab, _ in bnd.rows(good)] == ["Affected", "Fixed in", "What to do",
                                                  "Advisory"], fails,
           "boundary: the rendered panel changed shape; a reader scanning for the fix version "
           "should find it in the same place on every advisory story")
    _check(bnd.rows({"affected": "x"}) == [], fails,
           "boundary: an incomplete block still renders; a panel missing the fixed version "
           "answers the question wrong by omission")
    return fails


def _dedupe_guard_canary():
    """The three-in-one-day failure, pinned as fixtures.

    On 2026-07-30 the desk published one Treasury designation three times. same_event() was
    never the problem: it matched all three pairs. These cases lock the four things that were
    wrong downstream, and the one case that must still get through, because a guard that
    holds everything is just a slower way to publish nothing."""
    fails = []
    import datetime as _dt
    import autopilot as ap
    import dedupe

    # THE FIXTURES BELOW CARRY ABSOLUTE DATES, so the clock they are judged against is pinned
    # beside them. Without this the canary is a time bomb: classify_published builds a 21-day
    # window from the wall clock, the Ostium origin is dated 2026-07-16, and on 2026-08-06 it
    # walked out of that window. The follow-up stopped matching, classified 'new' instead of
    # 'update', this canary's own assertion fired, and because layer 1 is a HARD GATE all
    # three desks stopped publishing for two days. Nothing was wrong with the guard.
    NOW = _dt.datetime(2026, 7, 31, 12, 0, tzinfo=_dt.timezone.utc)

    # CHASSIS SYNC. dedupe.py is one file copied into three repositories, so the only thing
    # keeping them honest is this hash plus the shared fixtures below. Editing the guard in
    # one desk and not the others reds every desk that was not updated.
    _sha = __import__("hashlib").sha256(
        open(dedupe.__file__, "rb").read()).hexdigest()[:16]
    _check(_sha == "49730f35f8d91525", fails,
           f"dedupe: this desk's dedupe.py is {_sha}, the chassis copy is 49730f35f8d91525. "
           f"The guard was changed in one repo and not the others; re-sync all three.")

    # (4) Title Case is not evidence. A headline yields capitalised tokens for ordinary
    # words, so novelty must be read from sentence-cased prose.
    title_sig = dedupe._signature(
        "US Sanctions Iranian Marine Insurers Accepting Bitcoin for Strait of Hormuz Passage")
    _check({"accepting", "insurers", "passage"} <= title_sig, fails,
           "dedupe: this fixture assumed Title Case pollutes _signature and it no longer "
           "does; re-check whether _claim_signature still needs to avoid headlines")
    # The fixture MUST carry a title, or pulling the headline back into the claim signature
    # changes nothing and this assertion tests nothing.
    claim = dedupe._claim_signature(
        {"title": "US Sanctions Iranian Marine Insurers Accepting Bitcoin for Strait of "
                  "Hormuz Passage",
         "key_fact": "HormuzSafe, an Iranian state-linked firm, accepts Bitcoin to collect "
                     "mandatory insurance fees from vessels transiting the Strait of Hormuz."})
    _check(not ({"accepting", "insurers", "passage"} & claim), fails,
           "dedupe: _claim_signature is reading the headline again; a reworded headline will "
           "look like new reporting and the same event will publish twice")

    # (1)(2) A retelling that adds nothing is a rehash, even when the wording differs enough
    # to beat a word-overlap threshold, and even when an older unrelated story also matched.
    pub = {"title": "US Treasury Sanctions Iranian Firms Using Bitcoin for Maritime Extortion",
           "key_fact": "US Treasury sanctioned two Iranian firms accepting Bitcoin to fund "
                       "IRGC operations via a coercive maritime insurance extortion scheme.",
           # Verbatim from the story that actually published at 18:40, not a paraphrase.
           # A shortened body made this fixture pass for the wrong reason on first run:
           # the retelling looked novel only because the excerpt omitted the Strait.
           "body": ["HormuzSafe Marine Services Authority and Persian Gulf Marine Insurance "
                    "Company were designated under Executive Order 13902.",
                    "HormuzSafe advertises itself as offering digital insurance, traffic "
                    "control, security and emergency response to vessels transiting the "
                    "Strait of Hormuz."]}
    retell = {"key_fact": "HormuzSafe, an Iranian state-linked firm, accepts Bitcoin and "
                          "digital assets to collect mandatory insurance fees from vessels "
                          "transiting the Strait of Hormuz, generating revenue for the IRGC."}
    covered = dedupe._covered_signature(pub)
    _check(len(dedupe._claim_signature(retell) - covered - dedupe._OUTLETS)
           < dedupe.NOVELTY_MIN, fails,
           "dedupe: a retelling that adds no new fact scores as novel; this is the shape "
           "that published one Treasury designation three times")

    # the case that MUST still pass: a real development adds a new actor and a new amount
    # Verbatim from the two stories the desk actually published on 2026-07-16. A paraphrase
    # here failed to trip same_event at all, so the follow-up came back "new" and the
    # assertion tested nothing.
    followup = {"key_fact": "The Ostium OLP vault lost approximately $24M USDC via oracle "
                            "manipulation; the exploiter converted stolen stablecoins to "
                            "12,086 ETH total and routed 10,540 ETH through Tornado Cash."}
    origin = {"title": "Ostium Suffers $18 Million Exploit as Oracle Attack Wave Continues "
                       "to Hit DeFi",
              "key_fact": "An attacker drained $18 million in USDC from Ostium's vault by "
                          "submitting oracle reports with future-dated timestamps, exposing "
                          "a critical gap in price-feed validation.",
              "body": ["The attack targeted Ostium's price-feed validation."]}
    _check(len(dedupe._claim_signature(followup) - dedupe._covered_signature(origin)
               - dedupe._OUTLETS) >= dedupe.NOVELTY_MIN, fails,
           "dedupe: a genuine follow-up with a new actor and a new amount is being held as a "
           "rehash; the guard has become a publish-nothing gate")

    # (2) NOVELTY AGAINST ALL PRIOR COVERAGE, exercised end to end against a controlled
    # corpus rather than inspected in source. An earlier version of this check only grepped
    # classify_published for "min(matches" and a revert to the oldest-match rule passed it
    # clean, which is the same weakness that let a canary sit over dead code for two days.
    stale = {"id": "c001", "slug": "iran-strikes",
             "title": "Crypto Little Changed as U.S. Launches Fresh Iran Strikes",
             "date": "2026-07-12",
             "key_fact": "Markets held steady after a reported Strait of Hormuz closure.",
             "body": ["Traders shrugged off the escalation."]}
    first = dict(pub, id="c112", slug="iran-sanctions-first", date="2026-07-30",
                 published_utc="2026-07-30T15:25:01Z")
    corpus = [stale, first]
    verdict, _t, _s = dedupe.classify_published(
        "US Sanctions Iranian Marine Insurers Accepting Bitcoin for Strait of Hormuz Passage",
        retell["key_fact"], corpus=corpus, now=NOW)
    _check(verdict == "rehash", fails,
           f"dedupe: a same-day retelling classified as {verdict!r} with an unrelated older "
           f"story in the corpus; that older story is exactly what made all three Iran "
           f"duplicates look novel on 2026-07-30")

    # and the same corpus must still let a real development through
    verdict2, _t2, _s2 = dedupe.classify_published(
        "Ostium Vault Exploiter Routes 10,540 ETH to Tornado Cash",
        followup["key_fact"], corpus=[dict(origin, id="c900", slug="ostium-origin",
                                           date="2026-07-16",
                                           published_utc="2026-07-16T07:33:18Z")],
        now=NOW)
    _check(verdict2 == "update", fails,
           f"dedupe: a genuine follow-up classified as {verdict2!r}; the guard has become a "
           f"publish-nothing gate")

    # (3) the guard must judge the shipped title
    _check('_shipped_title' in inspect.getsource(ap.main), fails,
           "dedupe: main() is judging the editor's headline again rather than the writer's "
           "title; the string checked must be the string shipped")
    return fails

def _edition_repair_canary():
    """The edition floor (family audit 2026-09-02): sentence-grain cuts of what the
    trace checker flagged, belt repairs at the same grain, and the digest built only
    from published stories. Each must refuse when it would damage the product."""
    import edition_repair as er
    import wrap as wrapmod
    fails = []
    body = ("The first paragraph carries a real fact from the inputs. It also carries "
            "an invented figure of 412 goals that no input supports. A third sentence "
            "closes the paragraph honestly.\n\n"
            + "The second paragraph is long enough to keep the body over the floor once a "
              "sentence is cut, so the repair is legal rather than refused. " * 6)
    obj = {"hook_title": "A day of results and one invented number", "dek": "A dek.",
           "key_takeaway": "k", "body": body,
           "bottom_line": "The theme was results. The checkpoints are Friday's slate."}
    new, cuts = er.excise_claims(
        obj, ["It also carries an invented figure of 412 goals that no input supports."])
    _check(new is not None and cuts == 1 and "412 goals" not in new["body"], fails,
           "edition repair: a flagged sentence was not cut cleanly")
    _check(er.excise_claims(obj, ["a claim that appears nowhere in this edition"])[0] is None,
           fails, "edition repair: an unlocatable claim must refuse the cut")
    _check(er.excise_claims(obj, ["The theme was results.",
                                  "The checkpoints are Friday's slate."])[0] is None,
           fails, "edition repair: hollowing out The Bottom Line must refuse")
    short = dict(obj, body="One short paragraph with the invented figure of 412 goals. Two.")
    _check(er.excise_claims(short, ["invented figure of 412 goals"])[0] is None, fails,
           "edition repair: a cut that leaves the body under the floor must refuse")

    def belts(o):
        return wrapmod.belts(str(o.get("body", "")), str(o.get("dek", "")),
                                     str(o.get("bottom_line", "")))
    dirty = dict(obj, bottom_line=obj["bottom_line"] + " The favorite is poised to rally.")
    _check(belts(dirty), fails, "edition repair: the lane belt did not fire on the fixture")
    fixed, _ = er.belt_repair(dirty, belts, er.sentence_probe(belts))
    _check(fixed is not None and not belts(fixed) and "poised" not in fixed["bottom_line"],
           fails, "edition repair: a lane violation was not cut at sentence grain")

    stories = [{"title": f"Story {i} headline", "summary": "A verified summary sentence. "
                "Another sentence with a number, 12.", "key_fact": f"Key fact {i}.",
                "first_paragraphs": ["First paragraph of the story, verified and published."],
                "bottom_line": "The next checkpoint is the filing deadline on September 9.",
                "date": "2026-09-0" + str(1 + i % 2), "url": f"/articles/s{i}.html"}
               for i in range(6)]
    dg = er.digest_edition(stories, belts, wrapmod.bottom_line_lint)
    _check(dg is not None and dg.get("digest") is True and not belts(dg)
           and er.word_count(dg["body"]) >= er.MIN_BODY_WORDS, fails,
           "edition repair: the digest floor did not build a belts-clean edition")
    _check(er.digest_edition([], belts, wrapmod.bottom_line_lint) is None, fails,
           "edition repair: a digest with no stories must be None")
    return fails


def _merge_state_canary():
    """Lock the resolution rules for the file(s) two overlapping publishes always collide on.

    The brief's retry rebases when main moves mid-run, and the watcher's drifted retries
    land in pairs, so this happens. site/content/ is per-slug and never conflicts;
    editorial-log.json and site/data/scores.json are rewritten by every run and always does. These assertions pin what each merge
    must preserve, because getting editorial-log wrong silently deletes another run's
    editorial record and nothing else would notice."""
    fails = []
    import merge_state as ms

    up = [{"date": "2026-07-29", "approved": 3, "rejected": [{"id": "other"}]}]
    mine = [{"date": "2026-07-29", "approved": 5, "rejected": [{"id": "mine"}]}]
    got = ms.merge_editorial_log(up, mine)
    ids = [r["id"] for e in got for r in e.get("rejected", [])]
    _check("other" in ids and "mine" in ids, fails,
           "merge_state: editorial-log merge dropped a run's record")
    _check(ms.merge_editorial_log(up, up) == up, fails,
           "merge_state: editorial-log merge duplicated an identical record")
    _check(ms.merge_editorial_log(None, mine) == mine
           and ms.merge_editorial_log(up, None) == up, fails,
           "merge_state: editorial-log merge mishandled a missing side")

    # snapshot, not a record: newer generated_utc wins, tie goes to upstream
    a = {"generated_utc": "2026-07-30T08:00:00Z", "leagues": {"n": 1}}
    b = {"generated_utc": "2026-07-30T09:00:00Z", "leagues": {"n": 2}}
    _check(ms.merge_scores(a, b) is b, fails, "merge_state: scores ignored the newer snapshot")
    _check(ms.merge_scores(b, a) is b, fails,
           "merge_state: an older replayed snapshot overwrote a newer upstream one")
    _check(ms.merge_scores(a, a) is a, fails, "merge_state: scores tie did not go to upstream")

    _check(set(ms.KNOWN) == {"editorial-log.json", "site/data/scores.json"}, fails,
           "merge_state: the auto-resolve allowlist changed; anything added here can "
           "silently overwrite real work during a rebase")
    return fails

def _replay_e2e():
    """Run the whole pipeline in replay mode over the fixture and assert the invariants."""
    fails = []
    os.environ["DESK_LLM_MODE"] = "replay"
    cfg = common.load_config()
    client = llmlib.Client(cfg, mode="replay")
    import aggregate, editor, verifier, researcher, writer, approver, digest
    try:
        rc = aggregate.run(fixture=FIXTURE, out_path=os.path.join(common.OUT_DIR, "items.json"))
        _check(rc == 0, fails, f"replay: aggregate exit {rc}")
        items = common.read_out("items.json")
        _check(items["_meta"]["clusters"] == 5, fails,
               f"replay: expected 5 fixture clusters, got {items['_meta']['clusters']}")

        ed = editor.run(client=client)
        _check(len(ed["ranked"]) == 3 and len(ed["rejected"]) == 2, fails,
               f"replay: editor split expected 3/2, got {len(ed['ranked'])}/{len(ed['rejected'])}")

        ve = verifier.run(client=client)
        verds = {v["verdict"] for v in ve["verdicts"]}
        _check(verds == {"VERIFIED", "NEEDS-HUMAN-REVIEW", "REJECT"}, fails,
               f"replay: expected all three verdicts, got {sorted(verds)}")

        # Researcher: every draftable story gets a brief with a measured source_chars, and
        # REJECT stories are never briefed (no tokens spent on the dead).
        re_ = researcher.run(client=client)
        briefed = {b["id"] for b in re_["briefs"]}
        draftable = {v["id"] for v in ve["verdicts"] if v["verdict"] != "REJECT"}
        _check(briefed == draftable, fails,
               f"replay: researcher briefed {sorted(briefed)}, expected {sorted(draftable)}")
        _check(all("source_chars" in b for b in re_["briefs"]), fails,
               "replay: a brief is missing its measured source_chars")

        wr = writer.run(client=client)
        drafted = {d["id"] for d in wr["drafts"]}
        rejected_ids = {v["id"] for v in ve["verdicts"] if v["verdict"] == "REJECT"}
        _check(drafted and drafted.isdisjoint(rejected_ids), fails,
               f"replay: writer drafted a REJECT story or drafted nothing (drafted={drafted})")
        for d in wr["drafts"]:
            art = d["article_draft"]
            _check(art["status"] == "DRAFT", fails, f"replay: draft {d['id']} not DRAFT-tagged")
            _check(art["human_take"] == "", fails, f"replay: draft {d['id']} human_take not empty")
            _check("betting" in art["not_financial_advice"].lower()
                   and "advice" in art["not_financial_advice"].lower(), fails,
                   f"replay: draft {d['id']} missing not-betting-advice disclaimer")

        # Approver: one categorized decision per draft; an unjudged draft would REJECT
        # (fail-closed coverage is exercised by the validate path itself).
        ap = approver.run(client=client)
        judged = {a["id"] for a in ap["approvals"]}
        _check(judged == drafted, fails,
               f"replay: approver judged {sorted(judged)}, expected {sorted(drafted)}")
        _check(all(a.get("category") in approver.CATEGORIES
                   for a in ap["approvals"] if a["decision"] == "REJECT"), fails,
               "replay: an approver REJECT is missing its category")

        # Depth gate (deterministic): short body + rich sources holds; short body + thin
        # sources passes (honest brevity); long body always passes.
        import autopilot
        _check(autopilot.depth_gate_holds(40, 5000) is True, fails,
               "depth gate: 40 words from 5000 chars of source material was NOT held")
        _check(autopilot.depth_gate_holds(40, 0) is False, fails,
               "depth gate: honest-thin story (40 words, no sources) was wrongly held")
        _check(autopilot.depth_gate_holds(450, 5000) is False, fails,
               "depth gate: full-length story was wrongly held")

        # BREAKING two-source gate (deterministic, fail-closed): a single-source breaking
        # story HOLDS unless its headline carries the unconfirmed label; two independent
        # sources publish; duplicate source names do not count as independence.
        _check(autopilot.breaking_two_source_holds(
                   "Star quarterback traded to Acme Falcons", ["ESPN"]) is True, fails,
               "breaking gate: single-source story published as fact was NOT held")
        _check(autopilot.breaking_two_source_holds(
                   "Star quarterback traded to Acme Falcons", ["ESPN", "The Athletic"]) is False, fails,
               "breaking gate: two-source story was wrongly held")
        _check(autopilot.breaking_two_source_holds(
                   "Unconfirmed: star quarterback may be traded to Acme Falcons", ["ESPN"]) is False,
               fails, "breaking gate: labeled-unconfirmed single-source was wrongly held")
        _check(autopilot.breaking_two_source_holds(
                   "Star quarterback traded to Acme Falcons", ["ESPN", "espn", ""]) is True, fails,
               "breaking gate: duplicate source names wrongly counted as independent")
        # INDEPENDENCE IS BY PUBLISHER (2026-07-31): this desk carries eight ESPN feeds, so
        # two ESPN URLs are ONE source, not two. Measured that 64% of apparently
        # corroborated clusters were a single publisher wearing two feed names; that must
        # never satisfy the two-source gate.
        _check(autopilot.breaking_two_source_holds(
                   "League suspends executive after investigation",
                   ["https://www.espn.com/nfl/story/a", "https://www.espn.com/mlb/story/b"]) is True,
               fails, "breaking gate: two feeds from ONE publisher counted as independent")
        _check(autopilot.breaking_two_source_holds(
                   "League suspends executive after investigation",
                   ["https://www.espn.com/nfl/story/a", "https://www.bbc.co.uk/sport/b"]) is False,
               fails, "breaking gate: two genuinely independent publishers wrongly held")

        # Daily edition (wrap): replay dry-run must produce a belts-clean edition item
        # that leads the page (negative rank) and carries the desk's stories as sources.
        # A desk with ZERO published stories honestly declines the edition (no preview
        # exists to assert against); the full check runs whenever content exists.
        import subprocess
        import wrap as wrapmod
        env = dict(os.environ, DESK_LLM_MODE="replay")
        r = subprocess.run([sys.executable, os.path.join(HERE, "wrap.py"),
                            "--dry-run", "--edition", "morning"],
                           capture_output=True, text=True, env=env)
        _check(r.returncode == 0, fails, f"wrap dry-run failed: {(r.stdout + r.stderr)[-200:]}")
        if r.returncode == 0 and wrapmod.gather_stories():
            wp = common.read_out("wrap-preview.json")
            _check(wp.get("rank", 0) < 0, fails, "wrap: edition rank must be negative (leads the page)")
            _check(wp.get("human_take") == "", fails, "wrap: human_take must be empty")
            _check("—" not in json.dumps(wp), fails, "wrap: em dash leaked into the edition")
            _check(wp.get("sources"), fails, "wrap: edition must cite the desk's own stories")
        elif r.returncode == 0:
            print("canary: wrap dry-run had no published stories to synthesize "
                  "(fresh desk); preview assertions run once content exists")

        digest.run(date="canary")
        qmd = os.path.join(common.OUT_DIR, "review_queue", "canary.md")
        _check(os.path.exists(qmd), fails, "replay: digest did not write the review queue")
        tmpl = common.read_out("approval_template.json")
        _check(all(s["decision"] == "hold" for s in tmpl["stories"].values()), fails,
               "replay: approval template must default every story to 'hold'")
        _check(all(v["id"] not in tmpl["stories"] for v in ve["verdicts"] if v["verdict"] == "REJECT"),
               fails, "replay: a REJECT story leaked into the approval template")
    except Exception as e:
        fails.append(f"replay: end-to-end raised {type(e).__name__}: {e}")
    return fails


def _contract_ladder_canary(cfg):
    """The recovery layer (2026-07-15): a contract violation retries on the same model,
    then escalates ONE call to the rescue model, and replay mode never escalates."""
    fails = []

    class StubClient(llmlib.Client):
        def __init__(self, cfg, answers):
            super().__init__(cfg, mode="live")
            self.answers = list(answers)
            self.models_used = []

        def _live_raw(self, stage, model_cfg, system, user):
            self.models_used.append(model_cfg["model"])
            return self.answers.pop(0)

    def need_ranked(o):
        if "ranked" not in o:
            raise llmlib.LLMError("editor output missing 'ranked'")
        return o

    # (a) bad shape then good on rung 2: recovered, no escalation
    c = StubClient(cfg, ['{"id": "c000"}', '{"ranked": [], "rejected": []}'])
    try:
        obj = c.call_json("editor", "sys", "user", validate=need_ranked)
        _check("ranked" in obj and len(c.models_used) == 2, fails,
               f"ladder: retry did not recover (calls={c.models_used})")
        _check(c.models_used[0] == c.models_used[1], fails,
               "ladder: rung 2 must reuse the configured model")
    except llmlib.LLMError as e:
        fails.append(f"ladder: recoverable violation wrongly failed: {e}")

    # (b) two bad answers: rung 3 runs on the rescue model
    c2 = StubClient(cfg, ['nonsense', '{"wrong": 1}', '{"ranked": [], "rejected": []}'])
    try:
        c2.call_json("editor", "sys", "user", validate=need_ranked)
        _check(len(c2.models_used) == 3 and c2.models_used[2] == llmlib.RESCUE_MODEL, fails,
               f"ladder: third rung was not the rescue model (calls={c2.models_used})")
    except llmlib.LLMError as e:
        fails.append(f"ladder: rescue rung wrongly failed: {e}")

    # (c) three bad answers: fails closed
    c3 = StubClient(cfg, ['x', 'y', 'z'])
    try:
        c3.call_json("editor", "sys", "user", validate=need_ranked)
        fails.append("ladder: triple violation did NOT fail closed")
    except llmlib.LLMError:
        pass

    # (d) replay never retries/escalates: a fixture that fails validation fails the canary
    rc = llmlib.Client(cfg, mode="replay")
    try:
        rc.call_json("editor", "sys", "user",
                     validate=lambda o: (_ for _ in ()).throw(llmlib.LLMError("fixture bad")))
        fails.append("ladder: replay validation failure did NOT raise")
    except llmlib.LLMError:
        _check(rc.budget.calls == 1, fails,
               f"ladder: replay made {rc.budget.calls} calls (must be exactly 1, no ladder)")

    # (e) watcher slot recovery: past deadline + missing edition -> that slot; edition
    # present -> quiet; before deadline -> quiet
    import datetime as _dt
    import tempfile
    import watcher
    # PROGRAM 4, T-1 (2026-09-16): this tested the MORNING slot, which no longer runs.
    # The three properties it was checking are properties of slot recovery itself, not
    # of the morning slot, so they are checked against the slot that survives: past the
    # deadline with no edition it fires, with the edition present it stays quiet, and
    # before the deadline it stays quiet.
    #
    # A fourth check is added, and it is the one that would have caught tonight: NO
    # SLOT THE DESK NO LONGER RUNS MAY BE RECOVERABLE. A slot left in SLOT_DEADLINES
    # with no cron is re-fired on every tick forever, and each fire spends a full model
    # run. The table and the workflow's cron list must change together.
    # These three run in their OWN directory. Writing the evening edition into the one
    # the window audit below uses would satisfy that audit's "missed evening" case for
    # it, and the test would pass for the wrong reason.
    with tempfile.TemporaryDirectory() as td_r:
        late = _dt.datetime(2026, 7, 16, 2, 0, tzinfo=_dt.timezone.utc)
        _check(watcher.missed_slot(late, td_r) == "evening-brief", fails,
               "watcher recovery: past the deadline with no edition, did not fire")
        open(os.path.join(td_r, "2026-07-15-evening-brief.json"), "w").write("{}")
        _check(watcher.missed_slot(late, td_r) is None, fails,
               "watcher recovery: fired despite the edition existing")
        early = _dt.datetime(2026, 7, 15, 20, 0, tzinfo=_dt.timezone.utc)
        _check(watcher.missed_slot(early, td_r) is None, fails,
               "watcher recovery: fired before the deadline")
    _check({s[0] for s in watcher.SLOT_DEADLINES} == {"evening-brief"}, fails,
           "watcher recovery: a slot with no cron is in SLOT_DEADLINES and would be "
           "re-fired on every tick for the rest of time")

    # (i) H-11: VENUE CORRECTIONS EXPIRE BY THEMSELVES. Each entry records the name
    # the feed carried when it was entered. If the feed now says something else, the
    # source has either fixed its record or drifted, and either way the entry must not
    # sit there quietly: the canary fails naming it so it can be deleted.
    _here = os.path.dirname(os.path.abspath(__file__))
    _vc = os.path.join(_here, "site", "data", "venue_corrections.json")
    _sb = os.path.join(_here, "site", "data", "scoreboard.json")
    if os.path.exists(_vc):
        _fix = (json.load(open(_vc, encoding="utf-8")) or {}).get("corrections") or {}
        _feed = {}
        if os.path.exists(_sb):
            for _L in (json.load(open(_sb, encoding="utf-8")) or {}).get("leagues", []):
                for _g in _L.get("games") or []:
                    _ab = (_g.get("home") or {}).get("abbr")
                    if _g.get("venue") and _ab:
                        # LEAGUE:TEAM. HOU is the Texans at NRG and the Astros at
                        # Daikin Park; the first cut keyed on the abbreviation alone
                        # and this check failed on the collision, which is the whole
                        # reason the key carries the league.
                        _feed[f'{_L.get("league") or ""}:{_ab}'] = _g["venue"]
        # A team not playing at home this week is simply absent from the feed; that is
        # not evidence the correction is stale, so only a name we can actually see is
        # compared.
        for _vid, _e in _fix.items():
            _check(bool(_e.get("feed_name") and _e.get("name") and _e.get("source")
                        and _e.get("entered") and _e.get("owner")), fails,
                   f"venue correction {_vid}: needs feed_name, name, source, entered "
                   f"and owner")
            _check(_e.get("feed_name") != _e.get("name"), fails,
                   f"venue correction {_vid}: corrects a name to itself")
            _seen = _feed.get(_vid)
            if _seen:
                _check(_seen == _e.get("feed_name"), fails,
                       f"venue correction {_vid}: the feed now says {_seen!r}, not "
                       f"{_e.get('feed_name')!r}; the source changed its record, so "
                       f"delete this entry")

    # (j) C-4: THE DESK REGISTER AND THE WORKFLOW FILES MUST AGREE, EXACTLY. desk.json
    # is how a person knows the newsroom is configured the way they think it is, and a
    # register nobody checks is a comment. Every active cron in a file must be in the
    # register, and every cron in the register must be in a file: no more and no less,
    # so a stale cron or a placeholder that never fires cannot survive a push.
    #
    # Comment out a cron and forget the register and this fails. Add one to the register
    # and forget the file and this fails. That is the point.
    _dj = os.path.join(_here, "desk.json")
    _wfdir = os.path.join(_here, ".github", "workflows")
    if os.path.exists(_dj):
        _reg = json.load(open(_dj, encoding="utf-8"))
        _regwf = _reg.get("workflows") or {}
        _seen = set()
        for _fn in sorted(os.listdir(_wfdir)):
            if not _fn.endswith((".yml", ".yaml")):
                continue
            _seen.add(_fn)
            _txt = open(os.path.join(_wfdir, _fn), encoding="utf-8").read()
            # active cron lines only: a commented one is not a schedule
            # Strip the comment FIRST, then the quotes: a cron line reads
            #   - cron: "38 23 * * *"   # Evening Wrap slot
            # and stripping quotes before the comment leaves the closing one attached.
            _live = set(re.findall(r'^\s*-\s*cron:\s*["\']([^"\']+)["\']',
                                   _txt, re.M))
            _check(_fn in _regwf, fails,
                   f"desk register: {_fn} is not in desk.json")
            _want = {c.get("utc") for c in (_regwf.get(_fn) or {}).get("crons") or []}
            _check(_live == _want, fails,
                   f"desk register: {_fn} crons {sorted(_live)} do not match the "
                   f"register's {sorted(_want)}")
        for _fn in _regwf:
            _check(_fn in _seen, fails,
                   f"desk register: desk.json lists {_fn}, which has no workflow file")
        # the served slots are the recovery table, in one place (C-3)
        _check(set(_reg.get("served_slots") or []) ==
               {s[0] for s in watcher.SLOT_DEADLINES}, fails,
               f"desk register: served_slots {_reg.get('served_slots')} do not match "
               f"watcher.SLOT_DEADLINES")

    # (h) PROGRAM 4, X-2: THE SLOT GUARD, ON ITS NO-MODEL PATH. The guard lives in the
    # workflow YAML, so it is extracted and executed here with origin/main mocked. It
    # is the rule that makes "one Edition a day" true regardless of who dispatches, and
    # it was gated on EVENT == "schedule" until tonight, which let every dispatch spend.
    import re as _re
    import tempfile as _tf
    _wf = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       ".github", "workflows", "sports-news-brief.yml")

    def _guard_code():
        s = open(_wf, encoding="utf-8").read()
        m = _re.search(r"python3 - <<'PYEOF'\n(.*?)\n          PYEOF", s, _re.S)
        if not m:
            return None
        return "\n".join(l[10:] if l.startswith(" " * 10) else l
                          for l in m.group(1).split("\n"))

    def _guard(code, event, slot, cron, breaking, served):
        out = _tf.NamedTemporaryFile("w+", delete=False, suffix=".txt"); out.close()
        env = {"EVENT": event, "SLOT_NAME": slot, "SLOT_CRON": cron,
               "BREAKING": "1" if breaking else "0", "GITHUB_OUTPUT": out.name}
        old = dict(os.environ); os.environ.update(env)

        class _R:
            returncode = 0 if served else 1
            stdout = stderr = b""
        import io as _io
        import subprocess as _sp
        real, so = _sp.run, sys.stdout
        _sp.run = lambda *a, **k: _R()
        sys.stdout = _io.StringIO()
        try:
            exec(compile(code, "<guard>", "exec"), {"__name__": "__main__"})
        finally:
            sys.stdout = so; _sp.run = real
            os.environ.clear(); os.environ.update(old)
        res = dict(l.split("=", 1) for l in open(out.name).read().strip().split("\n")
                   if "=" in l)
        os.unlink(out.name)
        return res.get("serve")

    _code = _guard_code()
    _check(_code is not None, fails, "slot guard: could not read the guard from the workflow")
    if _code:
        # C-1: THE EDITION PATH, AS ONE TEST. The desk promises one Edition a day and
        # this is the rule that keeps that promise: at the slot, with no Edition file
        # for that slot and day on origin/main, the run WRITES one, whatever else
        # happened that day; with the file present it stands down at zero.
        #
        # On 2026-09-16 the crypto slot run never reached this guard. It died at the
        # offline canary gate on an assertion about a slot that had been removed an
        # hour earlier, and the desk got its Edition by luck, from a breaking run at
        # 8:43 PM. The rule was never the problem; nothing was checking that the rule
        # could be reached.
        _check(_guard(_code, "schedule", "", "38 23 * * *", False, False) == "true", fails,
               "C-1: at the slot with no Edition for the day, the run must write one")
        _check(_guard(_code, "schedule", "", "38 23 * * *", False, True) == "false", fails,
               "C-1: with the Edition already on origin/main, the run must stand down")
        _cases = [
            ("a cron for a slot already served must stand down",
             "schedule", "", "38 23 * * *", False, True, "false"),
            ("a cron for an unserved slot must run",
             "schedule", "", "38 23 * * *", False, False, "true"),
            ("a DISPATCH for a slot already served must stand down",
             "workflow_dispatch", "evening-brief", "", False, True, "false"),
            ("a dispatch naming no slot must stand down even with nothing served",
             "workflow_dispatch", "", "", False, False, "false"),
            ("a breaking run must still pass the guard",
             "workflow_dispatch", "evening-brief", "", True, True, "true"),
            # X-2b: the old Worker names slots on its old schedule until the deploy
            # lands. A dispatch naming a slot the desk no longer serves must stand
            # down even with nothing served, or it spends a run writing an Edition
            # for a retired slot.
            ("a dispatch naming a slot the desk no longer serves must stand down",
             "workflow_dispatch", "morning-brief", "", False, False, "false"),
            ("the same for afternoon-brief",
             "workflow_dispatch", "afternoon-brief", "", False, False, "false"),
        ]
        for _label, _ev, _slot, _cron, _brk, _served, _want in _cases:
            _check(_guard(_code, _ev, _slot, _cron, _brk, _served) == _want, fails,
                   "slot guard: " + _label)

    with tempfile.TemporaryDirectory() as td:
        open(os.path.join(td, "2026-07-15-morning-brief.json"), "w").write("{}")
        # (f) closed-window audit: a served window stays quiet after it closes; a missed
        # evening is only checkable the next morning and must be reported then
        afternoon = _dt.datetime(2026, 7, 15, 15, 0, tzinfo=_dt.timezone.utc)
        _check("2026-07-15-morning-brief" not in watcher.missed_windows(afternoon, td),
               fails, "missed-edition audit: flagged a window whose edition exists")
        next_morning = _dt.datetime(2026, 7, 16, 9, 0, tzinfo=_dt.timezone.utc)
        _check("2026-07-15-evening-brief" in watcher.missed_windows(next_morning, td),
               fails, "missed-edition audit: yesterday's missed evening not detected")
        evening = _dt.datetime(2026, 7, 15, 23, 50, tzinfo=_dt.timezone.utc)
        _check(watcher.missed_slot(evening, td) == "evening-brief", fails,
               "watcher recovery: missed evening slot not detected")
        # (g) the evening window crosses midnight (2026-09-03): a 00:17 tick recovers
        # yesterday's missing evening, dated to yesterday, and the closed-window audit
        # does not call it permanently missed until the window ends at 05:00
        after_midnight = _dt.datetime(2026, 7, 16, 0, 17, tzinfo=_dt.timezone.utc)
        _check(watcher.missed_slot(after_midnight, td) == "evening-brief", fails,
               "watcher recovery: yesterday's missed evening not recovered after midnight")
        _check("2026-07-15-evening-brief" not in watcher.missed_windows(after_midnight, td),
               fails, "missed-edition audit: flagged an evening still inside its recovery window")
        open(os.path.join(td, "2026-07-15-evening-brief.json"), "w").write("{}")
        _check(watcher.missed_slot(after_midnight, td) is None, fails,
               "watcher recovery: fired after midnight despite yesterday's evening existing")

    # THE BOTTOM LINE lane gate (owner directive 2026-07-15): the signature element's
    # own guardrail must block directional/predictive language and pass clean synthesis.
    import wrap as wrapmod
    clean = ("The day's theme was the trade deadline outpacing the contenders: two front "
             "offices dealt and the standings barely budged. The honest read is that the "
             "sellers stayed patient while the headlines ran hot. The coming checkpoints "
             "are Thursday's arbitration hearing and the league's next injury report.")
    _check(wrapmod.bottom_line_lint(clean) == [], fails,
           f"Bottom Line lane: clean synthesis wrongly flagged: {wrapmod.bottom_line_lint(clean)}")
    dirty = "Tonight's sweep sets up for a move higher in the seeding race."
    _check(len(wrapmod.bottom_line_lint(dirty)) >= 1, fails,
           "Bottom Line lane: 'sets up for a move higher' was NOT blocked")
    _check(len(wrapmod.bottom_line_lint("The Rockets look poised to rally, brace for a wild deadline week.")) >= 2,
           fails, "Bottom Line lane: poised-to/brace-for was NOT blocked")
    return fails


def _failclosed_canaries(cfg):
    fails = []
    # (a) missing key fails the LLM call closed
    saved = os.environ.pop("ANTHROPIC_API_KEY", None)
    try:
        live = llmlib.Client(cfg, mode="live")
        try:
            live.call_json("editor", "sys", "user")
            fails.append("fail-closed: live call with no API key did NOT raise")
        except llmlib.LLMError:
            pass
    finally:
        if saved is not None:
            os.environ["ANTHROPIC_API_KEY"] = saved

    # (b) budget cap trips
    tiny = llmlib.Budget(max_tokens=10, max_usd=100)
    try:
        tiny.record("claude-opus-4-8", {"input_tokens": 1000, "output_tokens": 1000})
        fails.append("fail-closed: budget cap did NOT trip on overspend")
    except llmlib.BudgetError:
        pass

    # (c) publish refuses a replay-mode approval and an unapproved/hold story
    import publish
    tmp = os.path.join(common.OUT_DIR, "approval_replay.json")
    common.write_out(os.path.basename(tmp), {"mode": "replay", "stories": {
        "c000": {"decision": "approve", "human_take": "x"}}})
    res = publish.run(approval_path=tmp)
    _check(res["published"] == [], fails, "fail-closed: publish accepted a replay-mode approval")

    common.write_out(os.path.basename(tmp), {"mode": "live", "stories": {
        "c000": {"decision": "hold", "human_take": ""}}})
    res2 = publish.run(approval_path=tmp)
    _check(res2["published"] == [], fails, "fail-closed: publish accepted a 'hold' story")
    return fails


# ---- Layer 2 -----------------------------------------------------------------

def _entry_count(body):
    """Count RSS <item> / Atom <entry> elements in a lowercased feed body. Regex, not
    ElementTree: this check must never throw on a malformed document, and a feed that
    uses a namespace prefix it never declares hard-fails a real parse (see
    aggregate._declare_missing_namespaces) while still carrying readable items."""
    return len(re.findall(r"<(?:[a-z0-9_.-]+:)?(?:item|entry)[\s/>]", body))


def layer2_sources():
    cfg = common.load_config()
    fails = []
    for f in cfg["sources"]["rss"]:
        name, url = f["name"], f["url"]
        try:
            req = urllib.request.Request(url, headers={"User-Agent": common.ua_for(url)})
            with urllib.request.urlopen(req, timeout=30) as r:
                code = r.getcode()
                # Read the WHOLE body, not the first 2000 bytes: the shape check below
                # still only needs the head, but the item count added after it needs the
                # channel. These are ~25 small feeds, so the full read costs nothing.
                body = r.read().decode("utf-8", "replace").lower()
                head = body[:2000]
        except Exception as e:
            gh("warning", f"sources: '{name}' fetch failed ({url}): {e} -- soft warning only, NOT failing")
            continue
        if code != 200:
            # A feed with a configured API fallback is healthy when the FALLBACK serves
            # (the ESPN RSS hosts answer runner IPs with HTTP 202 bot challenges by
            # design; the pipeline never reads those URLs from CI, the aggregate's API
            # fallback does). Only a feed with no working fallback is a real liveness
            # failure. The probe gets two attempts: the 2026-08 Monday reds were
            # transient probe misses dressed up as seven dead feeds.
            fb = f.get("fallback_api")
            fb_note = "no fallback configured"
            if fb:
                fb_note = "fallback probe failed twice"
                for attempt in (1, 2):
                    try:
                        freq = urllib.request.Request(fb, headers={"User-Agent": common.ua_for(fb)})
                        with urllib.request.urlopen(freq, timeout=30) as fr:
                            if fr.getcode() == 200:
                                fb_note = "fallback OK"
                                break
                    except Exception:
                        pass
                    if attempt == 1:
                        time.sleep(3)
                if fb_note == "fallback OK":
                    print(f"LAYER 2 sources: OK '{name}' -> RSS {code} but API "
                          f"fallback resolves 200 (the path the pipeline uses).")
                    continue
            why = ("HTTP 202 bot challenge (runner-IP block)" if code == 202
                   else f"HTTP {code}")
            gh("error", f"sources: '{name}' -> {why}; {fb_note}: {url}")
            fails.append({"feed": name, "url": url, "status": why, "fallback": fb_note})
            continue
        if not ("<rss" in head or "<feed" in head or "<rdf" in head or "<?xml" in head):
            gh("error", f"sources: '{name}' did not look like an RSS/Atom feed: {url}")
            fails.append({"feed": name, "url": url,
                          "status": "HTTP 200 but not feed-shaped", "fallback": "n/a"})
        else:
            # A feed-shaped body is not a working feed: a channel can be perfectly valid
            # and carry ZERO items, and the shape check above calls that healthy forever.
            # On 2026-09-03 all four Google News lanes served 0 items in production (12
            # each an hour earlier) and this layer reported nothing wrong. Same two
            # attempts as the fallback probe above, and for the same reason: an empty read
            # is usually a transient miss, and one empty read is not a dead feed.
            n_items = _entry_count(body)
            if n_items == 0:
                # Second attempt (the read above was the first), same 3 second pause.
                time.sleep(3)
                try:
                    rreq = urllib.request.Request(url, headers={"User-Agent": common.ua_for(url)})
                    with urllib.request.urlopen(rreq, timeout=30) as rr:
                        if rr.getcode() == 200:
                            n_items = _entry_count(
                                rr.read().decode("utf-8", "replace").lower())
                except Exception:
                    pass
            if n_items == 0:
                gh("error", f"sources: '{name}' served a feed with zero items on two reads: {url}")
                fails.append({"feed": name, "url": url,
                              "status": "HTTP 200 but zero items", "fallback": "n/a"})
            else:
                print(f"LAYER 2 sources: OK '{name}' -> HTTP 200, feed-shaped.")
    if fails:
        # Machine-readable failure list: the verify workflow's flag issue names the
        # feeds from this file instead of sending the owner into the run logs.
        os.makedirs("out", exist_ok=True)
        with open(os.path.join("out", "layer2_failures.json"), "w", encoding="utf-8") as fh:
            json.dump(fails, fh, indent=1)
        print(f"\nLAYER 2 SOURCES: {len(fails)} feed(s) failing -> notify (exit 3). Does NOT block a run.")
        return 3
    print("LAYER 2 SOURCES: PASS -> all configured feeds resolve 200 and look like feeds.")
    return 0

def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"
    if cmd == "canary":
        sys.exit(layer1_canary())
    if cmd == "plant":
        sys.exit(plant_demo())
    if cmd == "sources":
        sys.exit(layer2_sources())
    c = layer1_canary()
    s = layer2_sources()
    print(f"\n[gate] Layer1 canary = {'PASS' if c == 0 else 'FAIL'} | "
          f"Layer2 sources = {'PASS' if s == 0 else 'MISMATCH (notify, non-blocking)'}")
    sys.exit(c)  # ONLY Layer 1 blocks


if __name__ == "__main__":
    main()
