"""Which PR of a stack gets a worker first, what the PRs above it wait for, and what becomes of a worker that died.

Runs the real scripts against tests/fake_gh.py and tests/fake_orca.py, as test_crazy_diamond.py does.
"""
import json
import os
import pathlib
import unittest

from test_crazy_diamond import OTHER_REPO, REPO, BotHome, base_config, check, comment, minutes_ago, pr_node, running
from test_verifier_questions import question

LIVE = {"state": "ready", "stage": "input_accepted", "liveness": "live"}
SETTLED = {"state": "succeeded", "stage": "settled", "liveness": "exited"}


def key(number, repo=REPO):
    return f"{repo}#{number}"


def stack(*numbers, repo=REPO, **nodes):
    """PRs stacked in this order, the first on main. nodes gives more fields of one, as pr3={...}."""
    bases = ["main", *(f"feature/{n}" for n in numbers)]
    return [pr_node(n, repo=repo, base=base, **nodes.get(f"pr{n}", {})) for n, base in zip(numbers, bases)]


CONFLICT = {"mergeable": "CONFLICTING"}


class StackCase(BotHome):
    def setUp(self):
        super().setUp()
        self.config()

    def config(self, **extra):
        self.write_config(dict(base_config(), max_parallel_workers="4", repositories=[REPO, OTHER_REPO], **extra))

    def baseline(self, *nodes):
        """Records these PRs as they are, so that only later changes fire."""
        self.set_prs(*nodes)
        for name in os.listdir(self.state):
            os.remove(os.path.join(self.state, name))
        self.assertIn("baseline", self.precheck().stdout)

    def tick(self, *nodes):
        """One minute: the precheck, and an agent that routes everything and starts what it may. Returns the keys that
        started, and the owner's events."""
        if nodes:
            self.set_prs(*nodes)
        if self.precheck().returncode != 0:
            return [], []
        owner = [r["event"] for r in self.route_all() if r["to"] == "owner"]
        return [r["key"] for r in self.start_all()], owner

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

    def workers(self):
        return self.state_file("workers.json") or {}

    def state_of(self, number):
        return (self.workers().get(key(number)) or {}).get("state")

    def done(self, number, sha="sha1", *flags):
        r = self.run_script("state.py", "done", key(number), "--run", self.workers()[key(number)]["run"],
                            "--head-sha", sha, *flags)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def show(self):
        return json.loads(self.run_script("state.py", "show").stdout)

    def outlook(self):
        r = self.run_script("state.py", "outlook")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def orca(self, **fx):
        with open(os.path.join(self.home, "orca.json"), "w") as f:
            json.dump(fx, f)

    def orca_calls(self):
        path = os.path.join(self.home, "orca.json.log")
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return [json.loads(line) for line in f]

    def verifier_finds_a_defect(self, sha="sha1"):
        os.makedirs(os.path.join(self.home, "state", "verifications"))
        finding = {"skill": "interrogate", "severity": "blocking", "file": "a.py", "line": 1, "summary": "It breaks",
                   "failure_path": "call it twice"}
        self.write_json(f"state/verifications/{REPO.replace('/', '__')}__1__{sha}.json", {
            "schema_version": 1, "repo": REPO, "pr_number": 1, "target_sha": sha, "verdict": "fail",
            "created_at": "2026-12-21T10:00:00Z", "findings": [finding]})

    def age(self, number, field, minutes):
        self.edit_state("workers.json", lambda w: w[key(number)].update({field: minutes_ago(minutes)}))


class BottomFirst(StackCase):
    def test_the_upper_pr_waits_while_github_works_out_whether_the_lower_one_has_a_conflict(self):
        self.baseline(*stack(1, 2))
        unknown = dict(sha="sha2", mergeable="UNKNOWN")
        self.assertEqual(self.tick(*stack(1, 2, pr1=unknown, pr2=CONFLICT))[0], [])
        self.assertIn(f"waits for {key(1)} below it: GitHub", self.show()["waiting"][key(2)])
        self.assertEqual(self.tick(*stack(1, 2, pr1=dict(CONFLICT, sha="sha2"), pr2=CONFLICT))[0], [key(1)])

    def test_the_upper_pr_waits_for_an_unknown_conflict_for_six_hours_at_most(self):
        self.baseline(*stack(1, 2))
        both = stack(1, 2, pr1=dict(mergeable="UNKNOWN"), pr2=CONFLICT)
        self.assertEqual(self.tick(*both)[0], [])
        self.edit_state("heads.json", lambda h: h["prs"][key(1)].update(unknown_since=minutes_ago(6 * 60)))
        self.assertEqual(self.tick(*both)[0], [key(2)])

    def test_nothing_waits_for_an_unknown_conflict_that_would_start_no_worker(self):
        for cfg in ({"exclude": {"labels": ["skip"]}}, {"actions": {"conflict": "notify"}}):
            with self.subTest(cfg):
                self.baseline(*stack(1, 2))
                self.config(**cfg)
                self.assertEqual(self.tick(*stack(1, 2, pr1=dict(mergeable="UNKNOWN", labels=["skip"]),
                                                  pr2=dict(checks=[check("lint")])))[0], [key(2)])
                self.setUp()

    def test_the_upper_pr_waits_for_a_failure_on_the_push_of_the_worker_below(self):
        self.baseline(*stack(1, 2))
        self.assertEqual(self.tick(*stack(1, 2, pr1=CONFLICT))[0], [key(1)])
        fixed = stack(1, 2, pr1=dict(sha="sha2", checks=[check("lint")]), pr2=CONFLICT)
        self.assertEqual(self.tick(*fixed)[0], [])
        self.done(1, "sha2")
        self.assertEqual(self.start_all(), [])
        self.assertEqual(self.tick(*fixed)[0], [key(1)])

    def test_a_stack_of_three_starts_from_the_bottom(self):
        self.baseline(*stack(1, 2, 3))
        nodes = stack(1, 2, 3, pr1=CONFLICT, pr2=CONFLICT, pr3=CONFLICT)
        self.assertEqual(self.tick(*reversed(nodes)), ([key(1)], []))
        self.assertEqual(self.tick(), ([], []))
        self.done(1)
        self.assertEqual(self.tick()[0], [key(2)])
        self.done(2)
        self.assertEqual(self.tick()[0], [key(3)])

    def test_show_tells_a_pr_that_waits_for_a_lower_one_from_one_that_waits_for_a_slot(self):
        self.write_config(dict(base_config(), max_parallel_workers="1"))
        self.baseline(*stack(1, 2), pr_node(7))
        self.tick(*stack(1, 2, pr1=CONFLICT, pr2=CONFLICT), pr_node(7, **CONFLICT))
        waiting = self.show()["waiting"]
        self.assertEqual(sorted(waiting), [key(2), key(7)])
        self.assertIn(f"waits for {key(1)} below it: a worker runs on it", waiting[key(2)])
        self.assertIn("free slot, 1 of 1 workers run", waiting[key(7)])

    def test_two_stacks_and_a_single_pr_run_side_by_side(self):
        other = [pr_node(n, repo=OTHER_REPO, base=base) for n, base in ((1, "main"), (2, "feature/1"))]
        self.baseline(*stack(1, 2), *stack(4, 5), pr_node(7), *other)
        both = dict(pr1=CONFLICT, pr2=CONFLICT, pr4=CONFLICT, pr5=CONFLICT)
        started, _ = self.tick(*stack(1, 2, **both), *stack(4, 5, **both), pr_node(7, **CONFLICT),
                               pr_node(1, repo=OTHER_REPO), pr_node(2, repo=OTHER_REPO, base="feature/1", **CONFLICT))
        self.assertEqual(sorted(started), sorted([key(1), key(4), key(7), key(2, OTHER_REPO)]))

    def test_branches_on_one_pr_do_not_wait_for_each_other(self):
        def fork(**fields):
            return [pr_node(1), pr_node(2, base="feature/1", **fields), pr_node(3, base="feature/1", **fields)]

        self.baseline(*fork())
        self.assertEqual(sorted(self.tick(*fork(**CONFLICT))[0]), [key(2), key(3)])

    def test_prs_stacked_in_a_circle_do_not_wait_for_each_other(self):
        def circle(**fields):
            return [pr_node(1, base="feature/2", **fields), pr_node(2, base="feature/1", **fields),
                    pr_node(3, base="feature/2", **fields)]

        self.baseline(*circle())
        self.assertEqual(sorted(self.tick(*circle(**CONFLICT))[0]), [key(1), key(2)])
        self.done(1)
        self.done(2)
        self.assertEqual(self.tick()[0], [key(3)])

    def test_a_fork_branch_with_the_name_of_the_base_is_not_below(self):
        def nodes(**fields):
            return [pr_node(1, head="main", fork=True, **fields), pr_node(2, **fields)]

        self.baseline(*nodes())
        self.assertEqual(sorted(self.tick(*nodes(**CONFLICT))[0]), [key(1), key(2)])

    def test_an_upper_pr_waits_for_a_lower_failure_that_waits_for_the_other_checks(self):
        self.baseline(*stack(1, 2))
        failed = {"checks": [check("lint"), running("test")]}
        self.assertEqual(self.tick(*stack(1, 2, pr1=failed, pr2=CONFLICT)), ([], []))
        self.assertIn(f"waits for {key(1)} below it: a check failed", self.show()["waiting"][key(2)])
        self.assertEqual(self.tick(*stack(1, 2, pr1={"checks": [check("lint"), check("test")]}, pr2=CONFLICT))[0], [key(1)])
        self.done(1)
        self.assertEqual(self.tick()[0], [key(2)])

    def test_two_prs_from_one_branch_do_not_get_two_workers(self):
        def nodes(**fields):
            return [pr_node(1, **fields), pr_node(2, head="feature/1", base="release", **fields)]
        self.baseline(*nodes())
        self.assertEqual(self.tick(*nodes(**CONFLICT))[0], [key(1)])
        self.age(1, "started_at", 7 * 60)
        self.assertIn(f"same branch: waits for the worker on {key(1)}", self.show()["waiting"][key(2)])
        self.done(1)
        self.assertEqual(self.tick()[0], [key(2)])


class NobodyWaitsForever(StackCase):
    """The PR above starts although the one below still has a change nobody handled."""

    def assert_the_upper_starts(self, *nodes):
        self.assertIn(key(2), self.tick(*nodes)[0])

    def both(self, **lower):
        return stack(1, 2, pr1={**CONFLICT, **lower}, pr2=CONFLICT)

    def test_the_lower_pr_is_held(self):
        self.baseline(*stack(1, 2))
        self.run_script("state.py", "hold", REPO, "1", "--for", "1d")
        self.assert_the_upper_starts(*self.both())

    def test_the_lower_pr_is_held_after_it_was_queued(self):
        self.write_config(dict(base_config(), max_parallel_workers="1"))
        self.baseline(*stack(1, 2), pr_node(7))
        self.assertEqual(self.tick(pr_node(7, **CONFLICT), *stack(1, 2))[0], [key(7)])
        self.tick(pr_node(7, **CONFLICT), *self.both())
        self.assertEqual((self.state_of(1), self.state_of(2)), ("queued", "queued"))
        self.run_script("state.py", "hold", REPO, "1", "--for", "1d")
        self.done(7)
        self.assertEqual(self.tick()[0], [key(2)])

    def test_the_lower_pr_is_at_its_round_limit(self):
        self.config(round_limits={"total": 1})
        self.baseline(*stack(1, 2))
        self.tick(*stack(1, 2, pr1=dict(checks=[check("lint")])))
        self.done(1, sha="sha2")
        nodes = stack(1, 2, pr1=dict(sha="sha2", **CONFLICT), pr2=CONFLICT)
        started, owner = self.tick(*nodes)
        self.assertEqual((started, [e["kind"] for e in owner]), ([key(2)], ["limit_reached"]))

    def test_the_lower_pr_is_at_its_round_limit_after_it_was_queued(self):
        self.write_config(dict(base_config(), max_parallel_workers="1"))
        self.baseline(*stack(1, 2), pr_node(7))
        self.tick(*stack(1, 2, pr1=dict(checks=[check("lint")])), pr_node(7))
        self.done(1, sha="sha2")
        self.assertEqual(self.tick(*stack(1, 2, pr1=dict(sha="sha2")), pr_node(7, **CONFLICT))[0], [key(7)])
        self.tick(*stack(1, 2, pr1=dict(sha="sha2", **CONFLICT), pr2=CONFLICT), pr_node(7, **CONFLICT))
        self.assertEqual((self.state_of(1), self.state_of(2)), ("queued", "queued"))
        self.write_config(dict(base_config(), max_parallel_workers="1", round_limits={"total": 1}))
        self.done(7)
        self.assertEqual(self.tick()[0], [key(2)])

    def test_the_lower_pr_is_excluded(self):
        self.config(exclude={"labels": ["no-crazy-diamond"], "drafts": "true"})
        self.baseline(*stack(1, 2))
        self.assert_the_upper_starts(*self.both(labels=["no-crazy-diamond"]))

    def test_the_lower_pr_is_an_excluded_draft(self):
        self.config(exclude={"labels": ["no-crazy-diamond"], "drafts": "true"})
        self.baseline(*stack(1, 2))
        self.assert_the_upper_starts(*self.both(draft=True))

    def test_the_lower_change_only_goes_to_the_owner(self):
        self.config(actions={"ci_failed": "notify"})
        self.baseline(*stack(1, 2))
        self.assert_the_upper_starts(*stack(1, 2, pr1=dict(checks=[check("lint")]), pr2=CONFLICT))

    def test_a_worker_left_the_lower_change_to_the_owner(self):
        self.baseline(*stack(1, 2))
        self.assertEqual(self.tick(*stack(1, 2, pr1=CONFLICT))[0], [key(1)])
        self.done(1)
        self.assert_the_upper_starts(*self.both())

    def test_a_failure_of_the_lower_pr_waits_for_the_other_checks_and_starts_nothing(self):
        def nodes(**lower):
            return stack(1, 2, pr1={"checks": [check("lint"), running("test")], **lower}, pr2=CONFLICT)

        self.config(exclude={"labels": ["skip"]})
        self.baseline(*stack(1, 2))
        self.run_script("state.py", "hold", REPO, "1", "--for", "1d")
        with self.subTest("held"):
            self.assert_the_upper_starts(*nodes())
        for name, cfg, lower in (("excluded", {"exclude": {"labels": ["skip"]}}, {"labels": ["skip"]}),
                                 ("ignored", {"actions": {"ci_failed": "ignore"}}, {})):
            self.setUp()
            self.config(**cfg)
            self.baseline(*stack(1, 2))
            with self.subTest(name):
                self.assert_the_upper_starts(*nodes(**lower))

    def test_the_lower_pr_is_held_while_its_failure_waits_for_the_other_checks(self):
        self.baseline(*stack(1, 2))
        nodes = stack(1, 2, pr1={"checks": [check("lint"), running("test")]}, pr2=CONFLICT)
        self.assertEqual(self.tick(*nodes), ([], []))
        self.run_script("state.py", "hold", REPO, "1", "--for", "1d")
        self.assertEqual([r["key"] for r in self.start_all()], [key(2)])

    def test_the_search_no_longer_returns_a_lower_pr_with_verifier_findings(self):
        self.config(verifier_artifacts_dir="state/verifications")
        self.baseline(*stack(1, 2))
        self.verifier_finds_a_defect()
        self.set_prs(*stack(1, 2, pr2=CONFLICT), omit=[key(1)], issue_count=30, states={key(1): "OPEN"})
        self.assertEqual(self.tick()[0], [key(2)])

    def test_a_worker_on_the_lower_pr_runs_for_hours_on_end(self):
        self.baseline(*stack(1, 2))
        self.tick(*self.both())
        dispatch = self.workers()[key(1)]["dispatch"]
        self.orca(workers={dispatch: LIVE})
        self.age(1, "started_at", 6 * 60 + 1)
        self.assertEqual(self.tick()[0], [key(2)])
        self.assertEqual(self.state_of(1), "running")


class WorkBelowARunningWorker(StackCase):
    """Work comes to a lower PR while a worker already runs on one above it."""

    def test_the_lower_pr_waits_so_that_its_fix_can_go_up_and_is_next(self):
        self.baseline(*stack(1, 2, 3))
        self.assertEqual(self.tick(*stack(1, 2, 3, pr2=CONFLICT))[0], [key(2)])
        self.assertEqual(self.tick(*stack(1, 2, 3, pr1=CONFLICT, pr2=CONFLICT, pr3=CONFLICT))[0], [])
        self.assertIn(f"waits for the worker on {key(2)} above it", self.show()["waiting"][key(1)])
        self.done(2)
        self.assertEqual(self.tick()[0], [key(1)])

    def test_a_worker_above_that_never_ends_does_not_hold_the_lower_pr_forever(self):
        self.baseline(*stack(1, 2))
        self.tick(*stack(1, 2, pr2=CONFLICT))
        self.orca(workers={self.workers()[key(2)]["dispatch"]: LIVE})
        self.age(2, "started_at", 6 * 60 + 1)
        self.assertEqual(self.tick(*stack(1, 2, pr1=CONFLICT, pr2=CONFLICT))[0], [key(1)])


class Limit(StackCase):
    def test_every_pr_gets_its_turn_at_the_limit_in_the_order_they_came(self):
        self.write_config(dict(base_config(), max_parallel_workers="1"))
        numbers = [4, 1, 3, 2]
        self.baseline(*(pr_node(n) for n in numbers))
        nodes = {n: pr_node(n) for n in numbers}
        order = []
        for n in numbers:
            nodes[n] = pr_node(n, **CONFLICT)
            order += self.tick(*nodes.values())[0]
        self.assertEqual(order, [key(4)])
        for _ in range(8):
            running = int(order[-1].rsplit("#", 1)[1])
            self.done(running)
            # The PR that just ran asks for a worker again every time, and must not push in.
            nodes[running] = pr_node(running, comments=[comment(f"C{len(order)}", at=f"2026-12-14T01:00:{len(order):02}Z")])
            order += self.tick(*nodes.values())[0]
            order += self.tick()[0] if len(order) % 2 else []
        self.assertEqual(order[:4], [key(n) for n in numbers])
        self.assertEqual(order[4:8], [key(n) for n in numbers])

    def test_the_default_limit_is_four(self):
        cfg = base_config()
        del cfg["max_parallel_workers"]
        self.write_config(cfg)
        self.baseline(*(pr_node(n) for n in range(1, 7)))
        self.assertEqual(len(self.tick(*(pr_node(n, **CONFLICT) for n in range(1, 7)))[0]), 4)
        self.assertEqual(sum("4 of 4 workers run" in why for why in self.show()["waiting"].values()), 2)


class LostWorkers(StackCase):
    def setUp(self):
        super().setUp()
        self.baseline(pr_node(1), pr_node(2))
        self.assertEqual(self.tick(pr_node(1, **CONFLICT), pr_node(2))[0], [key(1)])
        self.run_of_1 = self.workers()[key(1)]["run"]
        self.dispatch = self.workers()[key(1)]["dispatch"]

    def settle(self, worker):
        """Orca gives this answer about the worker, twice as far apart as the agent has for the report."""
        self.orca(workers={self.dispatch: worker} if worker else {})
        self.age(1, "started_at", 6)
        self.assertEqual(self.tick()[0], [])
        self.assertEqual(self.state_of(1), "running")
        self.age(1, "ended_at", 11)

    def test_a_worker_that_ended_without_its_report_handled_frees_the_slot_and_the_pr_starts_again(self):
        for name, answer in (("settled", SETTLED), ("exited", dict(LIVE, liveness="exited")), ("unknown", None)):
            with self.subTest(name):
                self.settle(answer)
                self.assertEqual(self.tick()[0], [key(1)])
                self.assertNotEqual(self.workers()[key(1)]["run"], self.run_of_1)
                self.assertEqual([e["kind"] for e in self.workers()[key(1)]["events"]], ["conflict"])
                self.done(1)
                self.setUp()

    def test_a_failure_on_the_push_of_the_last_lost_worker_gives_its_work_new_tries(self):
        self.settle(SETTLED)
        self.edit_state("workers.json", lambda w: w[key(1)].update(
            lost=[{"dispatch": d, "at": minutes_ago(9), "why": "x"} for d in "ab"]))
        started, owner = self.tick(pr_node(1, sha="sha2", mergeable="CONFLICTING", checks=[check("lint")]), pr_node(2))
        self.assertEqual((started, owner), ([key(1)], []))
        self.assertEqual([e["kind"] for e in self.workers()[key(1)]["events"]], ["conflict", "ci_failed"])

    def test_checks_that_ended_do_not_run_for_moody_blues_while_a_failure_waits_for_a_worker(self):
        self.orca(workers={self.dispatch: LIVE})
        self.age(1, "started_at", 7 * 60)
        self.tick(pr_node(1, sha="sha2", checks=[check("lint")]), pr_node(2))
        self.assertEqual(self.outlook()["prs"][key(1)], {"head_sha": "sha2", "work": None, "ci": False})

    def test_the_agent_still_has_time_to_handle_the_report(self):
        self.settle(SETTLED)
        self.age(1, "ended_at", 9)
        self.assertEqual(self.tick()[0], [])
        self.done(1)
        self.assertEqual(self.workers(), {})

    def test_a_live_worker_is_left_alone_and_asked_about_every_five_minutes(self):
        self.orca(workers={self.dispatch: LIVE})
        self.tick()
        self.assertEqual(self.orca_calls(), [])
        self.age(1, "started_at", 6)
        self.tick()
        self.tick()
        self.assertEqual(self.orca_calls(), [["orchestration", "worker-show", "--dispatch", self.dispatch, "--json"]])
        self.age(1, "started_at", 5 * 60)
        self.age(1, "asked_at", 6)
        self.tick()
        self.assertEqual((len(self.orca_calls()), self.state_of(1)), (2, "running"))

    def test_no_running_worker_no_question(self):
        self.done(1)
        self.tick()
        self.assertEqual(self.orca_calls(), [])

    def test_when_orca_cannot_be_asked_time_decides(self):
        self.orca(fail={"exit": 1, "stderr": "Orca is not running"})
        self.age(1, "started_at", 9 * 60)
        self.assertEqual(self.tick()[0], [])
        self.age(1, "silent_since", 6 * 60 + 1)
        self.age(1, "asked_at", 6)
        self.assertEqual(self.tick()[0], [key(1)])

    def test_one_missed_answer_about_a_worker_that_just_lived_starts_no_second_one(self):
        self.orca(workers={self.dispatch: LIVE})
        self.age(1, "started_at", 7 * 60)
        self.assertEqual(self.tick()[0], [])
        self.orca(fail={"exit": 1, "stderr": "Orca is not running"})
        self.age(1, "asked_at", 6)
        self.assertEqual((self.tick()[0], self.state_of(1)), ([], "running"))
        self.age(1, "silent_since", 6 * 60 + 1)
        self.age(1, "asked_at", 6)
        self.assertEqual(self.tick()[0], [key(1)])

    def test_done_for_a_worker_that_ended_without_a_report_queues_its_pr_again(self):
        r = self.run_script("state.py", "done", key(1), "--run", self.run_of_1)
        self.assertEqual((r.returncode, json.loads(r.stdout)["lost"]), (0, True))
        self.assertEqual(self.start_all(), [])  # not before a precheck has read the head the worker pushed
        self.set_prs(pr_node(1, sha="sha2"), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        record = self.workers()[key(1)]
        self.assertEqual((record["state"], len(record["lost"]), [e["kind"] for e in record["events"]]),
                         ("queued", 1, ["conflict"]))
        [record] = self.start_all()
        self.assertEqual((record["key"], record["head_sha"]), (key(1), "sha2"))  # what it pushed still goes up
        self.assertEqual(self.state_file("rounds.json")["prs"][key(1)]["rounds"]["conflict"], 1)

    def test_done_without_a_report_for_a_worker_that_never_got_its_dispatch(self):
        self.edit_state("workers.json", lambda w: w[key(1)].update(dispatch=None))
        self.assertEqual(self.run_script("state.py", "done", key(1), "--run", self.run_of_1).returncode, 0)
        self.assertEqual(self.tick()[0], [key(1)])

    def test_a_change_queued_as_the_round_limit_is_reached_goes_to_the_owner_once(self):
        self.config(round_limits={"total": 1})
        self.set_prs(pr_node(1, comments=[comment("c1", "Please rename it")], **CONFLICT), pr_node(2))
        self.assertEqual(self.precheck().returncode, 0)
        self.done(1, sha="sha2")
        self.route_all()
        nodes = [pr_node(1, sha="sha2", comments=[comment("c1", "Please rename it")]), pr_node(2)]
        started, [event] = self.tick(*nodes)
        self.assertEqual((started, event["kind"], event["detail"]["blocked_kinds"]), ([], "limit_reached", ["comment"]))
        self.assertEqual(self.tick(), ([], []))
        self.run_script("state.py", "reset-rounds", key(1))
        self.assertEqual(self.tick()[0], [key(1)])

    def test_a_worker_lost_at_the_round_limit_goes_to_the_owner(self):
        self.config(round_limits={"total": 1})
        self.settle(SETTLED)
        started, [event] = self.tick(pr_node(1, sha="sha2"), pr_node(2))
        self.assertEqual((started, event["kind"], event["pr"]["key"]), ([], "worker_lost", key(1)))
        self.assertEqual((self.workers(), self.tick()), ({}, ([], [])))

    def test_a_new_change_after_the_third_lost_worker_keeps_the_old_one(self):
        self.edit_state("workers.json", lambda w: w[key(1)].update(lost=[{"dispatch": "a", "at": minutes_ago(9), "why": "x"}] * 2))
        self.settle(None)
        remark = comment("c1", "Please rename it")
        started, owner = self.tick(pr_node(1, comments=[remark], **CONFLICT), pr_node(2))
        self.assertEqual((started, owner), ([key(1)], []))
        record = self.workers()[key(1)]
        self.assertEqual(([e["kind"] for e in record["events"]], len(record["lost"])), (["conflict", "comment"], 1))

    def test_an_agent_that_died_before_it_recorded_a_dispatch(self):
        self.edit_state("workers.json", lambda w: w[key(1)].update(dispatch=None, started_at=minutes_ago(14)))
        self.assertEqual(self.tick()[0], [])
        self.age(1, "started_at", 16)
        self.assertEqual(self.tick()[0], [key(1)])
        self.assertEqual(self.orca_calls(), [])
        # The worker of the dead agent may have started all the same. It asks first, and must change nothing.
        self.started(key(1), self.run_of_1, "ctx_late", code=1)
        late = self.run_script("state.py", "done", key(1), "--run", self.run_of_1, "--head-sha", "sha9")
        self.assertEqual((late.returncode, self.state_of(1)), (1, "running"))

    def test_a_late_worker_changes_nothing_before_the_next_one_recorded_its_dispatch(self):
        self.edit_state("workers.json", lambda w: w[key(1)].update(dispatch=None, started_at=minutes_ago(16)))
        self.assertEqual(self.precheck().returncode, 0)
        self.started(key(1), self.run_of_1, "ctx_late", code=1)  # the PR is queued again
        self.route_all()
        record = json.loads(self.run_script("state.py", "next").stdout)
        self.assertEqual(record["key"], key(1))
        self.started(key(1), self.run_of_1, "ctx_late", code=1)
        self.assertIsNone(self.workers()[key(1)]["dispatch"])
        self.started(key(1), record["run"], "ctx_new")

    def test_a_second_worker_of_the_same_run_changes_nothing(self):
        self.started(key(1), self.run_of_1, self.dispatch)
        self.started(key(1), self.run_of_1, "ctx_twin", code=1)
        self.assertEqual(self.workers()[key(1)]["dispatch"], self.dispatch)

    def test_a_push_of_a_lost_worker_counts_as_a_round(self):
        self.settle(SETTLED)
        self.tick(pr_node(1, sha="sha2"), pr_node(2))
        self.assertEqual(self.state_file("rounds.json")["prs"][key(1)]["rounds"]["conflict"], 1)

    def test_after_three_lost_workers_the_owner_is_told_once(self):
        for n in range(3):
            self.dispatch = self.workers()[key(1)]["dispatch"]
            self.settle(None)
            started, owner = self.tick()
            self.assertEqual(started, [key(1)] if n < 2 else [])
        [event] = owner
        self.assertEqual((event["kind"], event["pr"]["key"], event["detail"]["kinds"]),
                         ("worker_lost", key(1), ["conflict"]))
        self.assertEqual(len(event["detail"]["lost"]), 3)
        self.assertEqual(self.workers(), {})
        self.assertEqual(self.tick(), ([], []))

    def test_events_of_a_run_that_died_after_its_claim_go_to_the_next_run(self):
        self.set_prs(pr_node(1, **CONFLICT), pr_node(2, **CONFLICT), pr_node(3, **CONFLICT))
        self.assertEqual(self.precheck().returncode, 0)
        self.run_script("state.py", "claim")
        first, second = self.state_file("processing.json")["events"]
        self.run_script("state.py", "route", first["key"])
        path = os.path.join(self.state, "processing.json")
        os.utime(path, (os.path.getmtime(path) - 3700,) * 2)
        self.assertEqual(self.precheck().returncode, 0)
        self.assertEqual([e["key"] for e in self.state_file("pending.json")["events"]], [second["key"]])
        self.assertIsNone(self.state_file("processing.json"))


class OutlookForMoodyBlues(StackCase):
    def work(self, number=1):
        return self.outlook()["prs"][key(number)]["work"]

    def test_it_says_what_is_coming(self):
        self.baseline(*stack(1, 2))
        self.assertEqual(self.outlook()["prs"][key(1)], {"head_sha": "sha1", "work": None, "ci": False})
        self.set_prs(*stack(1, 2, pr1=CONFLICT))
        self.precheck()
        self.assertIn("no agent has taken up", self.work())
        self.run_script("state.py", "claim")
        self.assertIn("no agent has taken up", self.work())
        [event] = self.state_file("processing.json")["events"]
        self.run_script("state.py", "route", event["key"])
        self.assertIn("queued", self.work())
        self.start_all()
        self.assertIn("a worker runs", self.work())
        self.done(1)
        self.assertIsNone(self.work())

    def test_running_checks_count_only_when_a_failure_starts_a_worker(self):
        nodes = [pr_node(1, checks=[running("test")]), pr_node(2, checks=[running("test")], labels=["skip"]), pr_node(3)]
        self.config(exclude={"labels": ["skip"]})
        self.baseline(*nodes)
        self.tick()
        self.assertEqual([self.outlook()["prs"][key(n)]["ci"] for n in (1, 2, 3)], [True, False, False])
        self.config(actions={"ci_failed": "notify"})
        self.tick()
        self.assertFalse(self.outlook()["prs"][key(1)]["ci"])

    def test_a_failure_that_waits_for_the_other_checks_is_work_and_the_checks_count_until_none_runs(self):
        def outlook(*checks):
            self.set_prs(pr_node(1, checks=checks))
            self.precheck()
            entry = self.outlook()["prs"][key(1)]
            return entry["work"], entry["ci"]

        self.baseline(pr_node(1))
        self.assertEqual(outlook(running("test"), running("build")), (None, True))
        self.assertEqual(outlook(check("lint"), running("test")), ("a check failed, and no agent has taken it up yet", True))
        self.assertEqual(outlook(running("lint"), running("test")), (None, True))
        self.assertEqual(outlook(check("lint", "SUCCESS"), check("test", "SUCCESS")), (None, False))

    def test_verifier_findings_count_until_a_worker_had_them(self):
        self.config(verifier_artifacts_dir="state/verifications")
        self.baseline(*stack(1, 2))
        self.assertIsNone(self.work())
        self.verifier_finds_a_defect()
        self.assertIn("verifier has findings", self.work())
        self.assertEqual(self.outlook()["decided"], {})
        self.assertEqual(self.tick()[0], [key(1)])
        [event] = self.workers()[key(1)]["events"]
        [blocking] = event["detail"]["blocking"]
        self.triage(blocking["fingerprint"], "blocking", "needs_human")
        self.done(1)
        self.assertIsNone(self.work())
        self.assertEqual(self.outlook()["decided"], {key(1): {blocking["fingerprint"]: "blocking"}})

    def triage(self, fingerprint, severity, *dispositions):
        with open(os.path.join(self.state, "verifier-triage.jsonl"), "a") as f:
            for disposition in dispositions:
                f.write(json.dumps({
                    "schema_version": 1, "recorded_at": "2026-12-21T11:00:00+00:00", "repo": REPO, "pr_number": 1,
                    "target_sha": "sha1", "artifact": "a.json", "fingerprint": fingerprint, "severity": severity,
                    "disposition": disposition, "actor": "precheck" if disposition == "not_triaged" else "worker",
                    "reason": "Q1", "commit_sha": "f" * 40 if disposition == "fixed" else None}) + "\n")

    def test_only_the_newest_decision_that_leaves_a_finding_open_counts(self):
        self.baseline(pr_node(1))
        self.triage("a" * 24, "suggestion", "not_triaged")
        self.triage("b" * 24, "suggestion", "wontfix")
        self.triage("c" * 24, "blocking", "needs_human", "fixed")  # only a verification can say that it is
        self.assertEqual(self.outlook()["decided"], {key(1): {"b" * 24: "suggestion"}})

    def test_a_finding_the_owner_wants_changed_is_not_decided(self):
        self.baseline(pr_node(1))
        self.triage("a" * 24, "blocking", "needs_human")
        line = {"schema_version": 1, "recorded_at": "2026-12-21T11:00:00+00:00", "repo": REPO, "pr_number": 1, "id": "Q1"}
        asked = {**line, "type": "asked", "target_sha": "sha1", "artifact": "a.json", **question("It breaks")}
        asked["examples"][1]["findings"] = ["a" * 24]
        for lines, decided in (([asked], {key(1): {"a" * 24: "blocking"}}),
                               ([asked, {**line, "type": "answered", "option": 0, "text": None}], {})):
            with open(os.path.join(self.state, "verifier-questions.jsonl"), "w") as f:
                f.writelines(json.dumps(line) + "\n" for line in lines)
            self.assertEqual(self.outlook()["decided"], decided)

    def test_a_crazy_diamond_that_stopped_running_says_nothing(self):
        self.baseline(*stack(1, 2))
        self.set_prs(*stack(1, 2, pr1=CONFLICT))
        self.precheck()
        for name in ("heads.json", "pending.json"):
            path = os.path.join(self.state, name)
            os.utime(path, (os.path.getmtime(path) - 91 * 60,) * 2)
        self.assertEqual(self.outlook()["prs"], {})

    def test_outlook_changes_no_state(self):
        self.baseline(*stack(1, 2))
        self.tick(*stack(1, 2, pr1=CONFLICT))

        def files():
            return {path.name: path.read_bytes() for path in pathlib.Path(self.state).iterdir()}

        before = files()
        self.outlook()
        self.assertEqual(files(), before)


if __name__ == "__main__":
    unittest.main()
