"""Which PR is verified next, what a PR waits for, what is carried over without a worker, and what becomes of a worker
that died. Runs the real scripts against tests/fake_gh.py and tests/fake_orca.py.
"""
import datetime
import json
import os
import time
import unittest

import test_moody_blues
from test_moody_blues import HERE, OTHER_REPO, REPO, check_run, make_artifact, make_finding, moody_blues, pr_node

LIVE = {"state": "ready", "stage": "running", "liveness": "live"}
SETTLED = {"state": "succeeded", "stage": "settled", "liveness": "exited"}
CI_RUNS = {"contexts": [check_run("ci", None, status="IN_PROGRESS")], "rollup_state": "PENDING"}
CI_FAILED = {"contexts": [check_run("ci", "FAILURE")], "rollup_state": "FAILURE"}
NO_CHECKS = {"contexts": [], "has_rollup": False}


def key(number, repo=REPO):
    return f"{repo}#{number}"


def sha(number, version=1):
    return f"{number:03d}{version:04d}" + "a" * 7


def stack(*numbers, repo=REPO, **nodes):
    """PRs stacked in this order, the first on main. nodes gives more fields of one, as pr3={...}."""
    bases = ["main", *(f"feature/{n}" for n in numbers)]
    return [pr_node(n, repo=repo, **{"sha": sha(n), "base": base, **nodes.get(f"pr{n}", {})})
            for n, base in zip(numbers, bases)]


def ago(**delta):
    return (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(**delta)).isoformat()


class TurnCase(unittest.TestCase):
    """The home and the runners of PrecheckAndStateTests, without its tests."""
    write_config = test_moody_blues.PrecheckAndStateTests.write_config
    seed_seen = test_moody_blues.PrecheckAndStateTests.seed_seen
    read_calls = test_moody_blues.PrecheckAndStateTests.read_calls

    def setUp(self):
        test_moody_blues.PrecheckAndStateTests.setUp(self)
        os.symlink(os.path.join(HERE, "fake_orca.py"), os.path.join(self.bin, "orca"))
        self.orca_file = os.path.join(self.home, "orca.json")
        self.orca()
        self.config()
        self.seed_seen()
        self.gh = {}

    def run_script(self, name, *args, **kwargs):
        return test_moody_blues.PrecheckAndStateTests.run_script(
            self, name, *args, extra_env={"FAKE_ORCA": self.orca_file}, **kwargs)

    def config(self, *lines):
        self.write_config("\n".join([f"repositories:\n  - {REPO}\n  - {OTHER_REPO}", *lines]) + "\n")

    def orca(self, **workers):
        with open(self.orca_file, "w", encoding="utf-8") as f:
            json.dump(workers, f)

    def orca_calls(self):
        try:
            with open(f"{self.orca_file}.log", encoding="utf-8") as f:
                return [json.loads(line) for line in f]
        except FileNotFoundError:
            return []

    def crazy(self, prs=None, decided=None, script=None):
        """Installs a crazy-diamond whose `state.py outlook` prints this. prs is {number: work, True for ci, or None}."""
        if script is None:
            entries = {key(n): {"head_sha": sha(n), "work": why if isinstance(why, str) else None, "ci": why is True}
                       for n, why in (prs or {}).items()}
            script = f"import json\nprint(json.dumps({({'prs': entries, 'decided': decided or {}})!r}))\n"
        for rel, text in (("scripts/crazy-diamond/state.py", script), ("config/automations/crazy-diamond.yaml", "")):
            path = os.path.join(self.home, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)

    def tick(self, *nodes, **gh):
        """One minute: the precheck, and an agent that starts what it may. Returns the numbers of the PRs that started."""
        if nodes:
            self.gh["prs"] = list(nodes)
        self.gh.update(gh)
        with open(self.fixture, "w", encoding="utf-8") as f:
            json.dump({"viewer": "alice", "repos": [REPO, OTHER_REPO], **self.gh}, f)
        r = self.run_script("precheck.py")
        self.assertIn(r.returncode, (0, 1), r.stderr)
        self.stderr = r.stderr
        return [self.numbered(record["key"]) for record in self.start_all()] if r.returncode == 0 else []

    def numbered(self, pr_key):
        repo, number = pr_key.split("#")
        return int(number) if repo == REPO else pr_key

    def start_all(self):
        started = []
        while (r := self.run_script("state.py", "next")).returncode == 0:
            record = json.loads(r.stdout)
            self.started(record["key"], record["run"], f"ctx_{record['run']}")
            started.append(record)
        self.assertEqual(r.returncode, 1, r.stderr)
        return started

    def started(self, pr_key, run, dispatch, code=0):
        r = self.run_script("state.py", "started", pr_key, "--run", run, "--dispatch", dispatch)
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)

    def state_json(self, name):
        with open(os.path.join(self.home, "state", "moody-blues", name), encoding="utf-8") as f:
            return json.load(f)

    def edit_state(self, name, change):
        data = self.state_json(name)
        change(data)
        with open(os.path.join(self.home, "state", "moody-blues", name), "w", encoding="utf-8") as f:
            json.dump(data, f)

    def workers(self):
        return self.state_json("workers.json")

    def running(self):
        return sorted(self.numbered(k) for k, r in self.workers().items() if r["state"] == "running")

    def write_artifact(self, number, version=1, repo=REPO, **fields):
        artifact = make_artifact(repo=repo, pr_number=number, target_sha=sha(number, version), **fields)
        run = (self.workers().get(key(number, repo)) or {}).get("run")
        r = self.run_script("state.py", "write-artifact", *(["--run", run] if run else []), stdin_text=json.dumps(artifact))
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def done(self, number, run=None, code=0):
        r = self.run_script("state.py", "done", key(number), "--run", run or self.workers()[key(number)]["run"])
        self.assertEqual(r.returncode, code, r.stderr)
        return r

    def verify(self, number, version=1, **fields):
        """The worker of the PR saves its result, and the agent handles the report."""
        artifact = self.write_artifact(number, version, **fields)
        self.done(number)
        return artifact

    def artifact(self, number, version=1, repo=REPO):
        path = moody_blues.artifact_path(os.path.join(self.home, "state", "verifications"), repo, number,
                                         sha(number, version))
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def waiting(self, number):
        shown = json.loads(self.run_script("state.py", "show").stdout)
        return shown["heads"]["prs"][key(number)]["waiting"]

    def age_moves(self, number, **delta):
        self.edit_state("heads.json", lambda h: h["prs"][key(number)]["moves"].update(since=ago(**delta)))


class BottomFirst(TurnCase):
    def test_a_stack_of_three_is_verified_from_the_bottom(self):
        self.assertEqual(self.tick(*reversed(stack(1, 2, 3))), [1])
        self.assertEqual(self.tick(), [])
        self.assertIn(f"waits for {key(1)} below it: it is being verified", self.waiting(2))
        self.assertIn(f"waits for {key(1)} below it", self.waiting(3))
        self.verify(1)
        self.assertEqual(self.tick(), [2])
        self.verify(2)
        self.assertEqual(self.tick(), [3])

    def test_an_upper_pr_waits_for_checks_of_a_lower_one(self):
        self.assertEqual(self.tick(*stack(1, 2, 3, pr1=CI_RUNS)), [])
        self.assertIn("its checks still run", self.waiting(3))
        self.assertEqual(self.tick(*stack(1, 2, 3)), [1])

    def test_an_upper_pr_waits_for_the_first_check_of_a_new_head_until_the_next_precheck(self):
        nodes = stack(1, 2, pr1=NO_CHECKS)
        self.assertEqual(self.tick(*nodes), [])
        self.edit_state("heads.json", lambda h: h["prs"][key(1)].update(seen_at=ago(seconds=59)))
        self.assertEqual(self.tick(), [2])
        self.assertIn("not green", self.waiting(1))

    def test_a_check_that_appears_later_than_that_costs_one_more_verification_at_most(self):
        self.tick(*stack(1, 2, pr1=NO_CHECKS))
        self.edit_state("heads.json", lambda h: h["prs"][key(1)].update(seen_at=ago(minutes=2)))
        self.assertEqual(self.tick(), [2])
        self.verify(2)
        self.assertEqual(self.tick(*stack(1, 2, pr1=CI_RUNS)), [])  # nothing is verified before its checks are green
        self.assertEqual(self.tick(*stack(1, 2)), [1])
        self.verify(1)
        self.assertEqual(self.tick(), [])  # what was saved for PR 2 still holds
        fixed = stack(1, 2, pr1=dict(CI_RUNS, sha=sha(1, 2)), pr2=dict(sha=sha(2, 2)))
        self.assertEqual(self.tick(*fixed), [])  # a fix below makes a new head above, which waits its turn
        self.assertEqual(self.tick(*stack(1, 2, pr1=dict(sha=sha(1, 2)), pr2=dict(sha=sha(2, 2)))), [1])
        self.verify(1, 2)
        self.assertEqual(self.tick(), [2])

    def test_an_upper_pr_waits_while_crazy_diamond_is_on_a_lower_one(self):
        self.crazy({1: None, 2: None, 3: None})
        self.tick(*stack(1, 2, 3))
        self.verify(1, findings=[make_finding()])
        self.crazy({1: "the verifier has findings no agent has taken up yet", 2: None, 3: None})
        self.assertEqual(self.tick(), [])
        self.assertIn("crazy-diamond is on it: the verifier has findings", self.waiting(2))
        self.crazy({1: None, 2: None, 3: None}, decided={key(1): {"f" * 24: "blocking"}})  # it asked the owner, and nothing is left
        self.assertEqual(self.tick(), [2])

    def test_an_upper_pr_waits_while_a_failing_check_of_a_verified_one_would_start_crazy_diamond(self):
        self.tick(*stack(1, 2))
        self.verify(1)
        self.crazy({1: True, 2: None})
        self.assertEqual(self.tick(*stack(1, 2, pr1=CI_RUNS)), [])
        self.assertIn("crazy-diamond fixes a failure", self.waiting(2))

    def test_an_upper_pr_waits_until_crazy_diamond_has_seen_the_new_head_below(self):
        self.crazy({1: None, 2: None})
        self.assertEqual(self.tick(*stack(1, 2, pr1=dict(CI_FAILED, sha=sha(1, 2)))), [])
        self.assertIn("has not looked at its new head yet", self.waiting(2))


class NobodyWaitsForever(TurnCase):
    def test_the_lower_pr_is_merged_or_somebody_elses(self):
        self.assertEqual(self.tick(stack(1, 2)[1]), [2])

    def test_the_lower_pr_was_there_before_moody_blues(self):
        self.seed_seen({key(1): sha(1)})
        self.assertEqual(self.tick(*stack(1, 2)), [2])

    def test_the_lower_pr_is_excluded(self):
        self.config("exclude:", '  drafts: "true"', "  labels:", "    - skip")
        self.assertEqual(self.tick(*stack(1, 2, 3, pr1={"draft": True}, pr2={"labels": ["skip"]})), [3])

    def test_the_lower_pr_does_not_match_path_globs(self):
        self.config("path_globs:", '  - "src/**"')
        self.assertEqual(self.tick(*stack(1, 2, pr1={"files": ["docs/a.md"]}, pr2={"files": ["src/a.py"]})), [2])

    def test_the_checks_of_the_lower_pr_failed_and_nobody_fixes_them(self):
        self.assertEqual(self.tick(*stack(1, 2, pr1=CI_FAILED)), [2])

    def test_the_lower_pr_failed_and_crazy_diamond_does_nothing_more_on_it(self):
        self.crazy({1: None, 2: None})  # held, at its round limit, or waiting for the owner
        self.assertEqual(self.tick(*stack(1, 2, pr1=CI_FAILED)), [2])

    def test_checks_or_a_worker_on_the_lower_pr_never_end(self):
        self.tick(*stack(1, 2, pr1=CI_RUNS))
        self.age_moves(1, hours=5, minutes=59)
        self.assertEqual(self.tick(), [])
        self.age_moves(1, hours=6, minutes=1)
        self.assertEqual(self.tick(), [2])

    def test_a_lower_pr_whose_workers_keep_failing(self):
        self.assertEqual(self.tick(*stack(1, 2)), [1])
        self.age_moves(1, hours=5, minutes=50)
        self.done(1)
        self.assertEqual(self.tick(), [1])  # queued and running are one wait
        self.age_moves(1, hours=6, minutes=1)
        self.assertEqual(self.tick(), [2])

    def test_a_wait_goes_on_while_its_reason_changes(self):
        self.tick(*stack(1, 2))
        self.age_moves(1, hours=6, minutes=1)
        self.verify(1)
        self.crazy({1: "a worker runs on it"})
        self.assertEqual(self.tick(), [2])

    def test_a_wait_goes_on_while_the_upper_pr_is_not_ready(self):
        self.tick(*stack(1, 2))
        self.verify(1)
        self.crazy({1: "a worker runs on it"})
        self.assertEqual(self.tick(), [])
        self.age_moves(1, hours=6, minutes=1)
        self.assertEqual(self.tick(*stack(1, 2, pr2=CI_RUNS)), [])
        self.assertEqual(self.tick(*stack(1, 2)), [2])

    def test_a_crazy_diamond_that_never_ends(self):
        self.tick(*stack(1, 2))
        self.verify(1)
        self.crazy({1: "a worker runs on it"})
        self.assertEqual(self.tick(), [])
        self.age_moves(1, hours=6, minutes=1)
        self.assertEqual(self.tick(), [2])

    def test_a_crazy_diamond_that_is_off_does_not_answer_or_does_not_watch_the_pr(self):
        for number, script in ((1, "print('{\"prs\": {}, \"decided\": {}}')"), (11, "raise SystemExit(10)"),
                               (21, "print('[]')")):
            with self.subTest(script):
                self.crazy(script=script)
                nodes = stack(number, number + 1, **{f"pr{number}": CI_FAILED})
                self.assertEqual(self.tick(*nodes), [number + 1])
                self.assertEqual("without crazy-diamond" in self.stderr, number != 1)

    def test_prs_stacked_in_a_circle(self):
        nodes = [pr_node(1, sha=sha(1), base="feature/2"), pr_node(2, sha=sha(2), base="feature/1")]
        self.assertEqual(self.tick(*nodes), [1, 2])

    def test_a_fork_branch_with_the_name_of_the_base_is_not_below(self):
        nodes = stack(1, 2, pr1=dict(CI_RUNS, fork=True))
        self.assertEqual(self.tick(*nodes), [2])


class SideBySide(TurnCase):
    def test_two_stacks_a_single_pr_and_another_repository_run_at_once(self):
        self.config("max_parallel_workers: 9")
        other = pr_node(2, repo=OTHER_REPO, sha=sha(2), base="feature/1")
        started = self.tick(*stack(1, 2), *stack(4, 5), pr_node(7, sha=sha(7)), other)
        self.assertEqual(sorted(started, key=str), sorted([1, 4, 7, key(2, OTHER_REPO)], key=str))

    def test_branches_on_one_pr_run_at_once(self):
        self.seed_seen({key(1): sha(1)})
        upper = [pr_node(n, sha=sha(n), base="feature/1") for n in (2, 3)]
        self.assertEqual(self.tick(stack(1)[0], *upper), [2, 3])

    def test_the_next_pr_starts_as_soon_as_one_worker_ends(self):
        self.config("max_parallel_workers: 2")
        self.assertEqual(self.tick(*(pr_node(n, sha=sha(n)) for n in (1, 2, 3))), [1, 2])
        self.verify(2)
        self.assertEqual((self.tick(), self.running()), ([3], [1, 3]))

    def test_a_head_never_has_two_workers(self):
        self.assertEqual(self.tick(pr_node(1, sha=sha(1))), [1])
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.tick(pr_node(1, sha=sha(1, 2))), [])  # one worker on a PR, also when its head moved
        self.verify(1)
        self.assertEqual(self.tick(), [1])

    def test_two_agents_do_not_get_the_same_pr(self):
        self.tick(pr_node(1, sha=sha(1)))
        pending = {"max_parallel_workers": 4, "skills": [], "prs": [
            dict(repo=REPO, number=1, key=key(1), url="u", head_sha=sha(1), base_sha="b")]}
        with open(os.path.join(self.home, "state", "moody-blues", "pending.json"), "w", encoding="utf-8") as f:
            json.dump(pending, f)
        self.assertEqual(self.start_all(), [])


class Limit(TurnCase):
    def test_the_default_limit_is_four_and_no_pr_is_lost_at_it(self):
        nodes = [pr_node(n, sha=sha(n)) for n in range(1, 7)]
        self.assertEqual(self.tick(*nodes), [1, 2, 3, 4])
        self.assertEqual(self.run_script("precheck.py").returncode, 1)  # wakes no agent that could start nothing
        for number in (3, 1):
            self.verify(number)
        self.assertEqual((self.tick(), self.running()), ([5, 6], [2, 4, 5, 6]))

    def test_a_new_head_does_not_go_before_a_pr_that_waits(self):
        self.config("max_parallel_workers: 1")
        self.assertEqual(self.tick(pr_node(5, sha=sha(5)), pr_node(9, sha=sha(9))), [5])
        self.edit_state("heads.json", lambda h: h["prs"][key(9)].update(seen_at=ago(minutes=5)))
        self.verify(5)
        self.assertEqual(self.tick(pr_node(5, sha=sha(5, 2)), pr_node(9, sha=sha(9))), [9])
        self.verify(9)
        self.assertEqual(self.tick(), [5])

    def test_show_tells_a_pr_that_waits_for_a_slot_from_one_that_waits_for_a_lower_pr(self):
        self.config("max_parallel_workers: 1")
        self.assertEqual(self.tick(*stack(1, 2), pr_node(7, sha=sha(7))), [1])
        self.tick()
        self.assertIn("stacked: waits for", self.waiting(2))
        self.assertEqual(self.waiting(7), "ready: waits for a free slot")


class LostWorkers(TurnCase):
    def setUp(self):
        super().setUp()
        self.config("max_parallel_workers: 1")
        self.assertEqual(self.tick(*stack(1, 2), pr_node(7, sha=sha(7))), [1])
        self.record = self.workers()[key(1)]
        self.edit_state("heads.json", lambda h: [h["prs"][key(n)].update(seen_at=ago(minutes=m))
                                                 for n, m in ((1, 10), (7, 5))])

    def age(self, **fields):
        self.edit_state("workers.json", lambda w: w[key(1)].update(fields))

    def test_orca_is_asked_only_about_a_running_worker_and_only_every_five_minutes(self):
        self.assertEqual(self.orca_calls(), [])
        self.orca(**{self.record["dispatch"]: LIVE})
        self.age(started_at=ago(hours=30))
        self.assertEqual((self.tick(), self.tick()), ([], []))
        self.assertEqual(self.orca_calls(), [["orchestration", "worker-show", "--dispatch", self.record["dispatch"], "--json"]])
        self.assertEqual(self.running(), [1])

    def test_a_worker_that_ended_frees_its_slot_and_its_pr_is_verified_again(self):
        for state in (SETTLED, None):
            with self.subTest(state):
                self.orca(**({self.record["dispatch"]: state} if state else {}))
                self.edit_state("workers.json", lambda w: (w.clear(), w.update({key(1): self.record})))
                self.age(started_at=ago(minutes=6))
                self.assertEqual((self.tick(), self.running()), ([], [1]))  # its report may still come
                self.age(ended_at=ago(minutes=11))
                self.assertEqual(self.tick(), [7])  # a PR that waited goes before a second try
                self.done(1, run=self.record["run"], code=1)
        self.verify(7)
        self.assertEqual(self.tick(), [1])

    def test_an_agent_that_died_before_it_recorded_a_dispatch(self):
        self.age(dispatch=None, started_at=ago(minutes=14))
        self.assertEqual((self.tick(), self.running()), ([], [1]))
        self.age(started_at=ago(minutes=16))
        self.assertEqual(self.tick(), [7])
        self.assertEqual(self.orca_calls(), [])
        self.started(key(1), self.record["run"], "ctx_late", code=1)
        self.done(1, run=self.record["run"], code=1)

    def test_a_late_worker_changes_nothing_before_the_next_one_recorded_its_dispatch(self):
        self.config("max_parallel_workers: 2")
        self.age(dispatch=None, started_at=ago(minutes=16))
        self.assertEqual(self.run_script("precheck.py").returncode, 0)
        self.assertEqual(json.loads(self.run_script("state.py", "next").stdout)["key"], key(7))
        self.assertEqual(json.loads(self.run_script("state.py", "next").stdout)["key"], key(1))
        self.started(key(1), self.record["run"], "ctx_late", code=1)
        self.assertIsNone(self.workers()[key(1)]["dispatch"])

    def test_a_result_that_was_saved_frees_the_slot_without_a_report(self):
        self.write_artifact(1)
        self.assertEqual(self.tick(), [7])

    def test_a_second_worker_of_the_same_run_changes_nothing(self):
        self.started(key(1), self.record["run"], "ctx_twin", code=1)
        self.assertEqual(self.workers()[key(1)]["dispatch"], self.record["dispatch"])

    def test_a_head_whose_workers_keep_failing_waits_longer_each_time(self):
        self.assertFalse(json.loads(self.done(1).stdout)["verified"])
        self.write_artifact(7)
        self.assertEqual(self.tick(), [1])
        self.done(1)
        self.assertEqual(self.tick(), [])
        self.assertIn("failed: 2 workers ended without a result", self.waiting(1))
        self.age(failed_at=ago(minutes=31))
        self.assertEqual(self.tick(), [1])
        self.done(1)
        self.assertEqual(self.tick(*stack(1, 2, pr1={"sha": sha(1, 2)})), [1])  # a new head starts over

    def test_an_agent_that_died_between_two_starts_leaves_the_rest_for_the_next(self):
        self.config("max_parallel_workers: 3")
        self.assertEqual(self.run_script("precheck.py").returncode, 0)
        self.edit_state("workers.json", lambda w: w.clear())
        first = json.loads(self.run_script("state.py", "next").stdout)
        self.started(first["key"], first["run"], "ctx_a")
        self.assertEqual(self.tick(), [])  # busy
        pending = os.path.join(self.home, "state", "moody-blues", "pending.json")
        os.utime(pending, (os.path.getmtime(pending) - 16 * 60,) * 2)
        self.assertEqual(self.tick(), [1])


def diff(*files, text="+one"):
    return "".join(f"diff --git a/{f} b/{f}\nindex 1..2 100644\n--- a/{f}\n+++ b/{f}\n@@ -1 +1 @@\n{text}\n" for f in files)


class CarryOver(TurnCase):
    """PR 1 was verified at its first head, and has a second one now."""
    BASE = "base1111111"

    def setUp(self):
        super().setUp()
        self.config("publish_pr_artifact: true")

    def move(self, number=1, *, old=diff("a.py"), new=None, ancestors=None, **node):
        """The nodes and the gh answers for the next head of the PR."""
        node = pr_node(number, **{"sha": sha(number, 2), "files": ["a.py"], **node})
        node["baseRef"]["target"]["oid"] = "base2222222"
        self.gh.setdefault("ancestors", {})[sha(number, 2)] = [sha(number)] if ancestors is None else ancestors
        self.gh.setdefault("diffs", {}).update({f"{self.BASE}...{sha(number)}": old,
                                                f"base2222222...{sha(number, 2)}": old if new is None else new})
        return node

    def first_head(self, *numbers, **fields):
        self.assertEqual(self.tick(*(pr_node(n, sha=sha(n)) for n in numbers)), list(numbers))
        for number in numbers:
            self.verify(number, **fields)

    def compares(self):
        return [c for c in self.read_calls() if "/compare/" in c[-1]]

    def published(self):
        return [c for c in self.read_calls() if "PUT" in c]

    def test_a_merge_of_the_base_branch_needs_no_worker(self):
        self.first_head(1)
        self.assertEqual(self.artifact(1)["base_sha"], self.BASE)
        self.assertEqual(self.tick(self.move()), [])
        carried, previous = self.artifact(1, 2), self.artifact(1)
        self.assertEqual({k: carried[k] for k in ("review_mode", "previous_sha", "skills_run", "verdict", "findings",
                                                  "past_findings", "base_sha", "pr_title")},
                         {"review_mode": "incremental", "previous_sha": sha(1), "skills_run": [], "verdict": "pass",
                          "findings": [], "past_findings": [], "base_sha": "base2222222", "pr_title": "PR 1"})
        for field in ("spec", "production_impact", "before_release", "checked", "unchecked"):
            self.assertEqual(carried[field], previous[field])
        self.assertEqual(len(self.published()), 2)
        self.assertEqual(self.workers(), {})

    def test_the_artifact_is_the_one_a_worker_writes_for_a_clean_merge(self):
        self.first_head(1, 2)
        by_worker = make_artifact(pr_number=2, pr_title="PR 2", target_sha=sha(2, 2), review_mode="incremental",
                                  previous_sha=sha(2), skills_run=[])
        for name in ("spec", "production_impact", "before_release", "checked", "unchecked"):
            del by_worker[name]
        self.tick(self.move(1))
        r = self.run_script("state.py", "write-artifact", stdin_text=json.dumps(by_worker))
        self.assertEqual(r.returncode, 0, r.stderr)
        own = {"pr_number", "pr_title", "target_sha", "previous_sha", "created_at", "base_sha"}
        self.assertEqual({k: v for k, v in self.artifact(1, 2).items() if k not in own},
                         {k: v for k, v in self.artifact(2, 2).items() if k not in own})

    def test_it_can_be_carried_over_again(self):
        self.first_head(1)
        self.tick(self.move())
        node = pr_node(1, sha=sha(1, 3), files=["a.py"])
        self.gh["ancestors"][sha(1, 3)] = [sha(1, 2)]
        self.gh["diffs"][f"{self.BASE}...{sha(1, 3)}"] = diff("a.py")
        self.assertEqual(self.tick(node), [])
        self.assertEqual(self.artifact(1, 3)["previous_sha"], sha(1, 2))

    def test_a_whole_stack_is_carried_over_in_one_run_also_without_a_free_slot(self):
        self.config("max_parallel_workers: 1")
        for number in (1, 2, 3):
            self.first_head(number)
        self.assertEqual(self.tick(pr_node(9, sha=sha(9))), [9])
        moved = [self.move(n, base=base) for n, base in ((1, "main"), (2, "feature/1"), (3, "feature/2"))]
        self.assertEqual(self.tick(pr_node(9, sha=sha(9)), *moved), [])
        self.assertTrue(all(self.artifact(n, 2) for n in (1, 2, 3)))
        self.assertEqual(self.running(), [9])

    def test_an_upper_pr_is_not_carried_over_before_the_lower_one_is_settled(self):
        self.first_head(1, 2)
        moved = self.move(2, base="feature/1")
        self.assertEqual(self.tick(pr_node(1, sha=sha(1, 2), **CI_RUNS), moved), [])
        self.assertIsNone(self.artifact(2, 2))

    def assert_needs_a_worker(self, why, node):
        self.assertEqual(self.tick(node), [1])
        self.assertIsNone(self.artifact(1, 2))
        self.assertIn(why, self.stderr)
        calls = len(self.compares())
        self.edit_state("workers.json", lambda w: w.clear())
        self.assertEqual(self.tick(), [1])
        self.assertEqual(len(self.compares()), calls)  # one comparison is enough

    def test_a_conflict_resolution_that_changed_the_diff_needs_a_worker(self):
        self.first_head(1)
        self.assert_needs_a_worker("own diff changed", self.move(new=diff("a.py", text="+two")))

    def test_the_same_change_at_other_lines_needs_a_worker(self):
        self.first_head(1)
        self.assert_needs_a_worker("own diff changed", self.move(new=diff("a.py").replace("-1 +1", "-9 +9")))

    def test_a_rebase_needs_a_worker(self):
        self.first_head(1)
        self.assert_needs_a_worker("not an ancestor", self.move(ancestors=[]))

    def test_a_diff_github_does_not_give_needs_a_worker(self):
        self.first_head(1)
        node = self.move()
        del self.gh["diffs"][f"{self.BASE}...{sha(1)}"]
        self.assert_needs_a_worker("cannot compare", node)

    def test_a_diff_that_lacks_a_file_of_the_pr_needs_a_worker(self):
        self.first_head(1)
        self.assert_needs_a_worker("the diff has 1 files and the PR 2", self.move(files=["a.py", "b.py"]))

    def test_an_empty_diff_needs_a_worker(self):
        self.first_head(1)
        self.assert_needs_a_worker("the diff has 0 files", self.move(old="", files=[]))

    def test_an_artifact_without_a_recorded_base_needs_a_worker(self):
        self.assertEqual(self.tick(pr_node(1, sha=sha(1))), [1])
        self.edit_state("workers.json", lambda w: w.clear())
        self.assertIsNone(self.write_artifact(1)["base_sha"])  # a person ran it by hand
        self.assert_needs_a_worker("does not say which base", self.move())

    def test_a_worker_cannot_say_which_base_it_used(self):
        r = self.run_script("state.py", "write-artifact", stdin_text=json.dumps(make_artifact(base_sha="abcdef1")))
        self.assertEqual(r.returncode, 1)
        self.assertIn("unknown keys: base_sha", r.stderr)

    def test_a_finding_nobody_decided_on_needs_a_worker(self):
        for decided in (None, {key(1): {"f" * 24: "blocking"}}):
            with self.subTest(decided):
                if decided:
                    self.setUp()
                    self.crazy({1: None}, decided=decided)
                self.first_head(1, findings=[make_finding(severity="suggestion")])
                self.assert_needs_a_worker("nobody has decided on findings of earlier runs: F1", self.move())

    def test_a_decision_on_a_suggestion_does_not_cover_a_blocking_finding(self):
        self.first_head(1, findings=[make_finding()])
        self.crazy({1: None}, decided={key(1): {moody_blues.finding_fingerprint(make_finding()): "suggestion"}})
        self.assert_needs_a_worker("nobody has decided on findings of earlier runs: F1", self.move())

    def test_a_finding_an_earlier_run_only_skipped_still_needs_a_worker(self):
        self.first_head(1, findings=[make_finding()])
        self.assertEqual(self.tick(self.move()), [1])
        skipped = self.verify(1, 2, review_mode="incremental", previous_sha=sha(1), skills_run=[])
        self.assertEqual((skipped["verdict"], skipped["findings"]), ("pass", []))
        self.assertEqual(self.tick(pr_node(1, sha=sha(1, 3), files=["a.py"])), [1])
        self.assertIn("findings of earlier runs: F1", self.state_json("heads.json")["prs"][key(1)]["needs_worker"])

    def test_a_github_that_compares_slowly_keeps_no_pr_from_its_worker(self):
        self.first_head(1)
        started = time.monotonic()
        self.assertEqual(self.tick(self.move(), pr_node(7, sha=sha(7)), compare_seconds=100), [1])
        self.assertEqual(self.tick(), [7])
        self.assertLess(time.monotonic() - started, 40)

    def test_a_merge_the_time_did_not_suffice_for_is_compared_first_in_the_next_run(self):
        self.first_head(1, 2)
        self.assertEqual(self.tick(self.move(1), self.move(2), compare_seconds=4), [])
        self.assertEqual((self.artifact(1, 2) is None, self.artifact(2, 2)), (False, None))
        self.assertEqual(self.tick(), [])
        self.assertIsNotNone(self.artifact(2, 2))

    def test_a_run_that_is_no_longer_the_worker_saves_nothing(self):
        self.assertEqual(self.tick(pr_node(1, sha=sha(1))), [1])
        artifact = json.dumps(make_artifact(target_sha=sha(1)))
        r = self.run_script("state.py", "write-artifact", "--run", "another", stdin_text=artifact)
        self.assertEqual((r.returncode, self.artifact(1)), (1, None))
        self.assertIn("run another is not the worker", r.stderr)

    def test_a_finding_somebody_decided_on_is_listed_as_not_checked(self):
        self.first_head(1, findings=[make_finding()])
        node = self.move()
        self.crazy({1: None}, decided={key(1): {moody_blues.finding_fingerprint(make_finding()): "blocking"}})
        self.assertEqual(self.tick(node), [])
        [past] = self.artifact(1, 2)["past_findings"]
        self.assertEqual((past["id"], past["status"], past["checked_by"]), ("F1", "not_checked", None))

    def test_a_dry_run_carries_nothing_over(self):
        self.first_head(1)
        self.gh["prs"] = [self.move()]
        with open(self.fixture, "w", encoding="utf-8") as f:
            json.dump({"viewer": "alice", "repos": [REPO, OTHER_REPO], **self.gh}, f)
        self.assertEqual(self.run_script("precheck.py", "--dry-run").returncode, 0)
        self.assertIsNone(self.artifact(1, 2))


if __name__ == "__main__":
    unittest.main()
