"""The TLA+ model of harvest's status writes as the test oracle for the real code (trace validation).

Each scenario runs the real precheck.py and ledger.py against the fake tracker in random steps from a seed: people
set the status or edit another property, the PR lands, the owner answers an ask (or a drift nobody asked about, which
ledger.py must refuse), the owner switches status drifts to ignore and back, and precheck runs, now and then
dying at a step, failing its write, finding the version history unreadable, or losing a race with a person's edit.
After each step the recorder writes what the code did and left in the model's words, and TLC decides whether the
model (.agents/skills/harvest-status-writes/HarvestStatus.tla) can take the same steps and end each run in the same
state (oracle/HarvestStatusTrace.tla). A trace the model rejects is a difference between the code and the model,
printed with the step where the model could not follow.

    python3 -m unittest test_oracle                        # from tests/, as test-harvest.sh does
    HARVEST_ORACLE_SCENARIOS=200 HARVEST_ORACLE_SEED=1000 python3 -m unittest test_oracle

Needs java; the skill's check.sh fetches tla2tools.jar. Without java the test is skipped, except in CI.
"""
import concurrent.futures
import datetime
import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest

from test_harvest import HERE, REPO, SCRIPTS, STATUSES, T1, base_config, gh_url, pr, ticket, to_yaml

ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
SKILL = os.path.join(ROOT, ".agents", "skills", "harvest-status-writes")
TRACE_SPEC = os.path.join(HERE, "oracle", "HarvestStatusTrace.tla")

# the model's names for the real ones
STATUS = {"In review": "InReview", "Done": "Done", "Blocked": "Blocked"}
REAL_STATUS = {v: k for k, v in STATUS.items()}
STATE = {"open_pr": "open", "landed": "landed"}
PEOPLE = {"owner": "a" * 32, "other": "b" * 32, "ignored": "c" * 32}
OWNER_SELF = "AAAAAAAA-" + "a" * 24
IGNORED_USER = "user://CCCCCCCC-" + "c" * 24
MODES = ("auto", "ask")
# the file the crash hook dies after, or the fake tracker's kill_after_write
DIE_AFTER = {"after_journal": "observed.json", "after_seen": "seen.json", "after_pending": "pending.json",
             "after_saved_seen": "seen.json:2"}


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="microseconds")


def model_key(key):
    """status_mismatch:<ticket>:<state>:<status> as the model's <<state, status>>."""
    _, _, state, status = key.split(":", 3)
    return (STATE[state], STATUS[status])


def real_key(k):
    state = {v: s for s, v in STATE.items()}[k[0]]
    return f"status_mismatch:{T1}:{state}:{REAL_STATUS[k[1]]}"


class Home:
    """A bot home with the fakes, one ticket T1 linked to PR 2 (open, In review), and a baseline run: the model's
    Init. `scripts` is the folder precheck.py and ledger.py run from, so a broken copy can stand in for it."""

    def __init__(self, root, scripts, modes, ignored):
        self.root, self.scripts = root, scripts
        self.state = os.path.join(root, "state", "harvest")
        self.bin = os.path.join(root, "bin")
        os.makedirs(self.bin)
        os.symlink(os.path.join(HERE, "fake_gh.py"), os.path.join(self.bin, "gh"))
        self.gh_fixture, self.gh_log = os.path.join(root, "gh.json"), os.path.join(root, "gh.jsonl")
        self.tr_fixture, self.tr_log = os.path.join(root, "tracker.json"), os.path.join(root, "tracker.jsonl")
        config = base_config(os.path.join(HERE, "fake_tracker.py"))
        # the model's status_map: open allows In review and sets it; landed allows Done and sets it
        config["status_map"].update(open_pr={"allowed": ["In review"], "set_to": "In review"},
                                    landed={"allowed": ["Done"], "set_to": "Done"})
        config["fix_status"] = dict(zip(("github_moved", "owner_changed", "other_changed"), modes))
        if ignored:
            config["ignored_setters"] = {"teammate": {"user": IGNORED_USER}}
        self.config = config
        os.makedirs(os.path.join(root, "config", "automations"))
        self.write_config()
        self.gh = {"repos": [REPO], "items": [pr(2)], "cost": 2}
        self.tracker = {"accounts": [{"name": "Example", "workspace": "Example Inc."}],
                        "schema": {"properties": {"Name": "title", "Status": "status", "PR URL": "url",
                                                  "Edited": "last_edited_time"},
                                   "status_options": STATUSES + ["Blocked"]},
                        "tickets": [ticket(T1, "In review", urls=[gh_url(2)])], "find": {}, "self": OWNER_SELF,
                        "edits": []}
        r = self.script("precheck.py")
        assert "baseline" in r.stdout, r.stdout + r.stderr

    def write_config(self):
        with open(os.path.join(self.root, "config", "automations", "harvest.yaml"), "w", encoding="utf-8") as f:
            f.write(to_yaml(self.config) + "\n")

    def script(self, name, *args, env=None):
        for path, data in ((self.gh_fixture, self.gh), (self.tr_fixture, self.tracker)):
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f)
        full = dict(os.environ, PATH=self.bin + os.pathsep + os.environ["PATH"], FAKE_GH_FIXTURE=self.gh_fixture,
                    FAKE_GH_LOG=self.gh_log, FAKE_TRACKER_FIXTURE=self.tr_fixture, FAKE_TRACKER_LOG=self.tr_log,
                    **(env or {}))
        return subprocess.run([sys.executable, os.path.join(self.scripts, name), "--home", self.root, *args],
                              capture_output=True, text=True, env=full, timeout=120)

    def read(self, name):
        try:
            with open(os.path.join(self.state, f"{name}.json"), encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return None

    def calls(self):
        if not os.path.exists(self.tr_log):
            return []
        with open(self.tr_log, encoding="utf-8") as f:
            return [json.loads(line) for line in f]

    @property
    def status(self):
        return self.tracker["tickets"][0]["status"]

    def edit(self, who, status=None):
        """A person edits T1: its status when `status` is given, else another property."""
        e = {"id": T1, "at": stamp(), "by": PEOPLE[who]}
        if status:
            e.update({"from": self.status, "status": status})
            self.tracker["tickets"][0]["status"] = status
        self.tracker["edits"].append(e)


class Recorder:
    """Takes the steps of a scenario on a Home and writes each one as a step of the model's Trace."""

    def __init__(self, home):
        self.home, self.trace, self.asked = home, [], []

    def set_status(self, who, to):
        self.home.edit(who, REAL_STATUS[to])
        self.trace.append({"op": "set_status", "who": who, "to": to})

    def edit_property(self, who):
        self.home.edit(who)
        self.trace.append({"op": "edit_property", "who": who})

    def set_action(self, act):
        """The owner sets actions.status_mismatch: "ignore", or "report" (the default, notify)."""
        self.home.config["actions"] = {"status_mismatch": "ignore"} if act == "ignore" else {}
        self.home.write_config()
        self.trace.append({"op": "set_action", "act": act})

    def github_lands(self):
        self.home.gh["items"] = [pr(2, state="MERGED", merged_at="2026-12-12T00:00:00Z")]
        self.trace.append({"op": "github_lands"})

    def unasked(self):
        """The status drifts seen.json holds that no ask event went out about: ledger.py must refuse an answer."""
        drifts = (self.home.read("seen") or {}).get("drifts") or {}
        return [model_key(k) for k, d in sorted(drifts.items()) if k.startswith("status_mismatch:")
                and not (d.get("fix") or {}).get("asked") and model_key(k) not in self.asked]

    def answer(self, k, answer):
        r = self.home.script("ledger.py", answer, real_key(k))
        assert r.returncode in (0, 2), r.stdout + r.stderr
        if k in self.asked:
            self.asked.remove(k)
        self.trace.append({"op": "answer", "key": k, "answer": answer, "accepted": r.returncode == 0})

    def run(self, crash="none", moved=(), unreadable=False, write_fails=False):
        """One precheck run. `crash` is where the test makes it die; the step records where it did. `moved` is
        (who, status, when): a person sets the status after the run read the scope view, before its first read of the
        version history when `when` is "before_history" and that read happens, else after it."""
        h = self.home
        before = len(h.calls())
        if moved:  # set_status reads the page again and finds it
            h.tracker["moved"] = {T1: REAL_STATUS[moved[1]]}
        if moved and moved[2] == "before_history":
            h.tracker["late_edit"] = {"id": T1, "by": PEOPLE[moved[0]], "status": REAL_STATUS[moved[1]],
                                      "late": len(self.trace)}
        if unreadable:
            h.tracker["history_unreadable"] = "You need edit access to read this page's history."
        if write_fails:
            h.tracker["fail"] = {"set_status": {"kind": "write", "message": "validation error"}}
        env = {}
        if crash in DIE_AFTER:
            env = {"PYTHONPATH": os.path.join(HERE, "crash_hook"), "HARVEST_DIE_AFTER": DIE_AFTER[crash]}
        if crash == "after_write":
            h.tracker["kill_after_write"] = True
        r = h.script("precheck.py", env=env)
        for k in ("moved", "late_edit", "history_unreadable", "fail", "kill_after_write"):
            h.tracker.pop(k, None)
        calls = h.calls()[before:]
        wrote = [c["payload"] for c in calls if c["op"] == "wrote"]
        sent = [c for c in calls if c["op"] == "set_status"]
        observed = h.read("observed") or {}
        writes = {model_key(k): ("failed" if w.get("not_fixed") else "done")
                  for k, w in (observed.get("writes") or {}).items() if k.startswith("status_mismatch:")}
        journaled = {model_key(k) for k in (observed.get("pending") or {}) if k.startswith("status_mismatch:")}
        died = r.returncode == -signal.SIGKILL
        if not died:
            assert r.returncode in (0, 1), r.stdout + r.stderr
            crash = "none"
        elif crash == "after_journal" and not journaled:
            crash = "none"  # it died after its last state file, not after a journal: a whole run
        for w in wrote:  # Notion shows what harvest wrote
            h.tracker["tickets"][0]["status"] = w["status"]
        # a late edit is in the version history already, from the fake's log
        if any(c["op"] == "edited" and "late" in c["payload"] for c in calls):
            h.tracker["tickets"][0]["status"] = REAL_STATUS[moved[1]]
        elif moved:
            moved = (moved[0], moved[1], "after_reads")
            h.edit(moved[0], REAL_STATUS[moved[1]])
        pending = h.read("pending") or {}
        if pending:
            os.remove(os.path.join(h.state, "pending.json"))  # the agent takes the events
        events = [e for e in pending.get("events", []) if e["key"].startswith("status_mismatch:")]
        assert len(events) <= 1, events
        event = events[0]["action"] if events else "none"
        if event == "ask" and model_key(events[0]["key"]) not in self.asked:
            self.asked.append(model_key(events[0]["key"]))
        result = ("none" if not sent else "failed" if write_fails else "done" if wrote else "deferred")
        seen = {model_key(k): (d.get("fix") or {}).get("cause", "-")
                for k, d in ((h.read("seen") or {}).get("drifts") or {}).items() if k.startswith("status_mismatch:")}
        status = (observed.get("statuses") or {}).get(T1, {}).get("status", "In review")
        self.trace.append({"op": "run", "crash": crash, "moved": tuple(moved), "unreadable": unreadable,
                           "out": {"status": STATUS[h.status], "seen": seen, "writes": writes, "pending": journaled,
                                   "observed_status": STATUS[status], "event": event, "result": result}})


class Scenario:
    """A random scenario from a seed: the fix_status modes, whether one person is an ignored setter, and the steps."""

    def __init__(self, seed):
        self.seed = seed
        rnd = random.Random(seed)
        # github_moved is auto in most, so harvest writes and people can race or undo its writes
        self.modes = (rnd.choice(("auto", "auto", "ask")), rnd.choice(MODES), rnd.choice(MODES))
        self.ignored = rnd.random() < 0.3
        self.steps = rnd.randint(6, 14)
        self.toggles = rnd.random() < 0.3

    def people(self):
        return ["owner", "other"] + (["ignored"] if self.ignored else [])

    def play(self, scripts, root):
        """Runs the scenario against the scripts in `scripts`; returns the Recorder with its trace."""
        rnd = random.Random(self.seed * 7919 + 1)
        # its own stream, so a scenario without toggles takes the same steps as before they were added
        flip = random.Random(self.seed * 7919 + 2)
        rec = Recorder(Home(root, scripts, self.modes, self.ignored))
        crashes, landed, act = 0, False, "report"
        for i in range(self.steps):
            last = i == self.steps - 1
            if self.toggles and not last and flip.random() < 0.2:
                act = "ignore" if act == "report" else "report"
                rec.set_action(act)
            pick = "run" if last else rnd.choices(
                ["run", "set_status", "edit_property", "github_lands", "answer"], [40, 25, 8, 12, 15])[0]
            if pick == "set_status":
                rec.set_status(rnd.choice(self.people()),
                               rnd.choice([s for s in STATUS.values() if s != STATUS[rec.home.status]]))
            elif pick == "edit_property":
                rec.edit_property(rnd.choice(self.people()))
            elif pick == "github_lands" and not landed:
                landed = True
                rec.github_lands()
            elif pick == "answer" and (rec.asked or rec.unasked()):
                keys = rec.asked if rec.asked and rnd.random() < 0.7 else rec.unasked() or rec.asked
                rec.answer(rnd.choice(keys), rnd.choice(["fix", "fix", "keep"]))
            else:
                kind = "normal" if last else rnd.choices(
                    ["normal", "crash", "write_fails", "moved", "unreadable"], [55, 15, 10, 10, 10])[0]
                if kind == "crash" and crashes < 2:
                    crashes += 1
                    rec.run(crash=rnd.choice(["after_journal", "after_write", "after_seen", "after_pending",
                                                 "after_saved_seen"]))
                elif kind == "write_fails":
                    rec.run(write_fails=True)
                elif kind == "moved":
                    rec.run(moved=(rnd.choice(self.people()),
                                   rnd.choice([s for s in STATUS.values() if s != STATUS[rec.home.status]]),
                                   rnd.choice(["before_history", "after_reads"])))
                elif kind == "unreadable":
                    rec.run(unreadable=True)
                else:
                    rec.run()
        return rec


def tla(v):
    """A Python value as a TLA+ value: str, bool, int, tuple (sequence), set or dict of keys (function), dict of
    strings (record)."""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, str):
        return json.dumps(v)
    if isinstance(v, (tuple, list)):
        return "<<" + ", ".join(tla(x) for x in v) + ">>"
    if isinstance(v, set):
        return "{" + ", ".join(sorted(tla(x) for x in v)) + "}"
    if isinstance(v, dict) and all(isinstance(k, tuple) for k in v):  # a map: the set of <<key, value>> pairs
        return tla({(k, x) for k, x in v.items()})
    return "[" + ", ".join(f"{k} |-> {tla(x)}" for k, x in v.items()) + "]"


def tla2tools():
    r = subprocess.run([os.path.join(SKILL, "check.sh"), "--jar"], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr)
    return r.stdout.strip()


def check(trace, scenario, jar):
    """(accepted, steps the model followed). The constants bound the people, edits, and crashes to
    those the trace has, so they only narrow what the model may do to what the trace needs."""
    work = tempfile.mkdtemp(prefix="harvest-oracle.")
    try:
        shutil.copy(os.path.join(SKILL, "HarvestStatus.tla"), work)
        shutil.copy(TRACE_SPEC, work)
        with open(os.path.join(work, "TraceRun.tla"), "w", encoding="utf-8") as f:
            f.write("---- MODULE TraceRun ----\nEXTENDS HarvestStatusTrace\nTraceDef == <<\n  "
                    + ",\n  ".join(tla(s) for s in trace) + "\n>>\n====\n")
        runs = [s for s in trace if s["op"] == "run"]
        status_edits = sum(1 for s in trace if s["op"] == "set_status") + sum(1 for s in runs if s["moved"])
        people = "{" + ", ".join(tla(p) for p in scenario.people()) + "}"
        constants = {
            "Runs": "{1}", "Gap": "FALSE",
            "MaxCrashes": str(sum(1 for s in runs if s["crash"] != "none")),
            "CrashAt": '{"reread", "rereadAndWrite", "dropGone", "commitPending", "commitSeen", "commitObserved"}',
            "MaxStatusEdits": str(status_edits),
            "MaxPropEdits": str(sum(1 for s in trace if s["op"] == "edit_property")),
            "HistoryFails": "FALSE", "UnsureWrites": "FALSE",
            "Ignored": '{"ignored"}' if scenario.ignored else "{}",
            "StatusSetters": people, "OncePerPerson": "FALSE", "PropEditors": people,
            "ModeGithubMoved": tla(scenario.modes[0]), "ModeOwnerChanged": tla(scenario.modes[1]),
            "ModeOtherChanged": tla(scenario.modes[2]),
            "ActionFlips": str(sum(1 for s in trace if s["op"] == "set_action"))}
        with open(os.path.join(work, "TraceRun.cfg"), "w", encoding="utf-8") as f:
            f.write("INIT TraceInit\nNEXT TraceNext\nCONSTANTS\n    Trace <- TraceDef\n    HistoryOk <- TraceHistoryOk\n"
                    + "".join(f"    {k} = {v}\n" for k, v in constants.items())
                    + "INVARIANT TraceNotDone\nCONSTRAINT Furthest\n")
        # its own tmpdir: TLC unpacks its standard modules there, and parallel runs would share them
        r = subprocess.run(["java", "-XX:+UseParallelGC", f"-Djava.io.tmpdir={work}", "-cp", jar, "tlc2.TLC",
                            "-config", "TraceRun.cfg", "-workers", "1", "-deadlock",
                            "-metadir", os.path.join(work, "states"), "TraceRun.tla"],
                           cwd=work, capture_output=True, text=True, timeout=600)
        out = r.stdout + r.stderr
        if "Invariant TraceNotDone is violated" in out:
            return True, len(trace)
        if "No error has been found" not in out:
            raise RuntimeError("TLC failed:\n" + out)
        return False, max([int(n) for n in re.findall(r'<<"matched", (\d+)>>', out)] or [0])
    finally:
        shutil.rmtree(work, ignore_errors=True)


def explain(scenario, trace, matched):
    """The trace with the first step the model cannot take marked."""
    lines = [f"seed {scenario.seed}: fix_status {scenario.modes}, ignored setter {scenario.ignored}; "
             f"the model follows {matched} of {len(trace)} steps"]
    for i, s in enumerate(trace):
        mark = ">>" if i == matched else "  "
        lines.append(f"{mark} {i + 1}. {tla(s)}")
    return "\n".join(lines)


def validate(seeds, scripts, jar, stop_at_first=False):
    """[explanation of each rejected trace] for the scenarios of `seeds`, run against `scripts`."""
    def one(seed):
        scenario = Scenario(seed)
        root = tempfile.mkdtemp(prefix="harvest-oracle-home.")
        try:
            trace = scenario.play(scripts, root).trace
        finally:
            shutil.rmtree(root, ignore_errors=True)
        accepted, matched = check(trace, scenario, jar)
        return None if accepted else explain(scenario, trace, matched)
    rejected = []
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(4, os.cpu_count() or 1)))
    try:
        for found in pool.map(one, seeds):
            if found:
                rejected.append(found)
                if stop_at_first:
                    break
    finally:
        pool.shutdown(cancel_futures=True)
    return rejected


# Broken copies of the code: (name, file, the text, its broken form, the seed whose trace the model rejected when the
# mutant was added). Each must make some trace of MUTANT_SEEDS one the model rejects; one that never does is a break
# the oracle cannot see. MUTANT_SEEDS stays fixed, whatever the environment asks the other test for, so a smaller sweep
# cannot hide a blind spot or invent one. The test plays the recorded seed first and sweeps the rest only when it no
# longer tells the copy apart, so the check stays the same and usually takes one scenario instead of up to 24.
MUTANTS = [
    ("a person's edit taken for GitHub moving on: no check that the status changed", "model.py",
     'if ticket.status == previous.get("status"):', "if True:", 1),
    ("an editor taken for the one who set the status, with no check that the history shows that status", "model.py",
     'if row["status"] != ticket.status or not row["editors"]:', 'if not row["editors"]:', 8),
    ("a write changed back is not a new drift (no undone)", "precheck.py",
     "            out.add(key)\n    return out", "            out.add(key)\n    return set()", 7),
    ("a failed write is reported as written", "precheck.py",
     '**({"not_fixed": fix.not_fixed} if fix.not_fixed else {}))', "**{})", 13),
    ("an answer taken for a drift no ask event asked about", "ledger.py",
     'if not asked or not asked.get("asked"):', "if not asked:", 15),
    ("a drift reported again after ignore has its cause decided anew", "precheck.py",
     "        if d.key not in seen_drifts:", "        if d.key in new_keys:", 5),
]


MUTANT_SEEDS = range(1, 25)


def seeds():
    first = int(os.environ.get("HARVEST_ORACLE_SEED", "1"))
    return range(first, first + int(os.environ.get("HARVEST_ORACLE_SCENARIOS", "24")))


# Each scenario and each mutant is a test of its own, so a parallel runner can spread them.


@unittest.skipUnless(shutil.which("java") or os.environ.get("CI"), "java is not on PATH")
class OracleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jar = tla2tools()

    def accepts(self, seed):
        rejected = validate([seed], SCRIPTS, self.jar)
        self.assertEqual(rejected, [], "\n\n".join(rejected))

    def rejects(self, file, text, broken, seed):
        copy = tempfile.mkdtemp(prefix="harvest-mutant.")
        self.addCleanup(shutil.rmtree, copy, True)
        # harvest.py finds orca/lib three folders up from scripts/
        scripts = os.path.join(copy, "orca", "automations", "harvest", "scripts")
        shutil.copytree(SCRIPTS, scripts)
        os.symlink(os.path.join(ROOT, "orca", "lib"), os.path.join(copy, "orca", "lib"))
        path = os.path.join(scripts, file)
        with open(path, encoding="utf-8") as f:
            code = f.read()
        self.assertEqual(code.count(text), 1, f"{file} no longer has the text this mutant breaks")
        with open(path, "w", encoding="utf-8") as f:
            f.write(code.replace(text, broken))
        self.assertIn(seed, MUTANT_SEEDS)
        if validate([seed], scripts, self.jar):
            return
        self.assertTrue(validate([s for s in MUTANT_SEEDS if s != seed], scripts, self.jar, stop_at_first=True),
                        "no scenario tells this broken copy from the code")


for _seed in seeds():
    setattr(OracleTest, f"test_the_model_accepts_the_trace_of_the_code_for_seed_{_seed}",
            lambda self, s=_seed: self.accepts(s))
for _n, (_name, *_mutant) in enumerate(MUTANTS, 1):
    _test = lambda self, m=tuple(_mutant): self.rejects(*m)  # noqa: E731
    _test.__doc__ = _name
    setattr(OracleTest, f"test_the_model_rejects_a_trace_of_broken_copy_{_n}", _test)


if __name__ == "__main__":
    unittest.main()
