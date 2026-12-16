---
name: add-formal-verification-oracle
description: pstack の /create-formal-verification-skill が作った TLA+ のモデルを判定役（テストオラクル）にして、実際のコードを動かした記録がモデルでも起こりうるかを TLC に判定させるテストを書き、コードとモデルの差分を分類し、反例を回帰テストに落とす。
argument-hint: "[.claude/skills/<name>/]"
disable-model-invocation: true
---

# TLA+ model as a test oracle

User request: $ARGUMENTS

`<skill>` is the absolute path of the folder that holds this SKILL.md.

A formal verification skill that `/create-formal-verification-skill` writes proves its properties for the model. Nothing runs the code against that model: a person or an agent compares them by reading. This skill closes that gap. It runs the real code, records what the code did in the model's words, and lets TLC decide whether the model can do the same. Then it turns the model's counterexamples into tests of the real code.

The input is one such skill: a folder such as `.claude/skills/<name>/` with a `.tla` model, its `configs/`, `expected.tsv`, the command that runs TLC, and the record of which code each action stands for. When the request names none, list the skills that run TLC and ask which.

Everything you add lives in the repository's own tests, next to the code the model covers, and runs with them. This skill gives the steps. It ships no code the tests call.

## Rules

- Do not change product code. A difference that is a bug in the code goes in the report, for its own change.
- Do not change the model, its configs, or `expected.tsv` to make a trace pass. A stale model goes in the report too, for `/maintain-formal-verification-skill`.
- The recorder and the fakes are test code: change them as you need.
- Run every test in a temporary folder with its own `HOME`, with fakes in place of real services and accounts.

## Steps

1. **Read the skill.** Note each action and the code it stands for, each constant and what it bounds, and which variables the code makes visible: state files, a fake service's data, a log, an exit code, a message. The rest of the variables, such as ghosts that record a property, stay hidden. Read the existing tests and fakes of the covered code: the recorder will drive the code through them.

2. **Pick the method.** Use trace validation unless step 2 of [`references/method.md`](references/method.md) says otherwise. Trace validation runs the code in random scenarios, records each step, and asks TLC whether some behavior of the model takes the same steps and ends each one in the state the code left. TLC resolves the choices the recorder cannot see, such as which branch a step took. Model-based testing, where the model picks the steps and the code replays them, suits code whose every model step the test can trigger on its own.

3. **Write the trace module.** Put `<Model>Trace.tla` beside the repository's tests. It extends the model, takes the trace as a constant, and adds a counter of the steps taken. Map each step the test takes on the outside to the model's action for it, and each run of the code to the run of model steps it covers, with the visible state compared at the end of the run. The module needs no other change to the model. Start from [`references/trace-module.md`](references/trace-module.md), which also says how to run TLC on it.

4. **Write the recorder in the tests.** It is the hook that maps the code to the model, and it belongs to the repository's tests, not to the code. First set the code up in the model's `Init`, with a config inside the model's constants: the same states and values, and the same rules where the model fixes them (the tests' usual config may allow more). Then, for each step:
   - take it through the existing fakes, or add what the fakes lack to play an interleaving that the model has, such as an edit between two reads;
   - read what the code left, and write it in the model's names and values; clear what the code keeps only until someone takes it, such as a queue of messages, as the real reader would;
   - record what happened, not what you asked for. A crash you injected that never fired is a whole run.

   Play only the steps the model's outside actors may take. When the code accepts a step the model forbids (an answer to a question nobody asked), play it once by hand: a rejection there is a stale model, and the oracle test leaves the step out and says so.

   Draw scenarios from a seed, so a failure reruns. Give each trace its own constants, bounded by what the trace holds (edits, crashes, people), and let a choice such as "the read may fail" go either way only in the run the test made fail: replace the model's set of choices with one that reads the current step of the trace (a definition the config overrides with `<-`). Set a constant the trace does not use to its narrowest value, such as no crashes and nobody ignored. A constant wider than the trace lets the model explain away a step the code got wrong.

5. **Prove the oracle can fail.** List broken copies of the code in the test, each one change that a property guards, such as a removed check or a reordered write. The test copies the code where its imports still resolve (keep the folder depth, or link what it imports), applies each change, and passes only when some scenario's trace is one the model rejects. A broken copy that no scenario catches is a blind spot: add the step or the fake that reaches it, or report it.

6. **Sweep and sort the differences.** Run many more scenarios than the default, from other seeds. For each trace the model rejects, start at the step it could not take, and decide which of these it is, in this order:
   - **Recording error**: the recorder wrote the step or the state wrong, or the fake does what the real service cannot. Fix the test, and say so.
   - **Stale model**: the code does something the model lacks, and the commits or tests show it is intended. Report it with the action and the code.
   - **Bug in the code**: the model's behavior is the promise, and the code breaks it. Report it, with the seed, the steps, and the harm in one sentence. Keep the scenario: once the code is fixed, the oracle test guards it.

   A minimal reproduction from the seed, as a plain test, is the evidence for the last two.

7. **Turn counterexamples into tests of the code.** Collect the model's counterexamples: each `breaks` row of `expected.tsv`, and each path the skill lists for a guard taken out of the model. For each, find the test of the real code that takes the same steps. Where none does, write one with the repository's fakes. A path the code still takes (a `breaks` row) gets a test that asserts the property and is marked as an expected failure, so it fails loudly once the code is fixed. Check that each new test fails when you take its guard out of the code.

8. **Wire it in.** The oracle test runs in the repository's test command and CI, through the same command that fetches TLC for the skill. Keep the default number of scenarios small enough for every run, and give the sweep a knob, such as an environment variable for the count and the first seed. Without `java`, skip the test locally and fail it in CI.

9. **Use it once as a stranger would.** Have another agent, with only this skill and the repository, run the oracle test and one broken copy. It must find the files and read the result without help.

## Report

- The oracle test: its path, the command, how many scenarios run by default and how long they take, and the knob for more.
- Each broken copy and the seed that caught it, or the ones nothing caught.
- The differences, one per line: recording error, stale model, or bug in the code, with the file and line, the seed, and how you checked it.
- Each counterexample and the test of the code that takes its steps, new or existing.
- What the oracle does not see: variables it leaves hidden, interleavings the fakes cannot play, and the constants each trace narrows.
- What the test checks, in a short story with no words from the domain, for someone who has never seen the code. For example: "A referee holds a rulebook of every move that is allowed. We played a few dozen games with the real player, wrote down every move and the board after it, and asked the referee whether each game could have happened under the rules. Then we taught the player four bad habits, one at a time, and the referee caught each one."

## Example

The harvest bot in this repository: the model is `.claude/skills/harvest-status-writes/HarvestStatus.tla`, the trace module is `orca/automations/harvest/tests/oracle/HarvestStatusTrace.tla`, and the recorder, the scenarios, and the broken copies are in `orca/automations/harvest/tests/test_oracle.py`. Read [`references/method.md`](references/method.md) for how it maps each step.
