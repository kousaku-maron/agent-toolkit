# Method and the harvest example

## 1. Trace validation or model-based testing

| | Trace validation | Model-based testing |
|---|---|---|
| Who picks the steps | the test, at random from a seed | the model: TLC's paths, or a random walk of the model |
| What the test compares | the state the code leaves, against every state the model may be in | the state the code leaves, against the one state the model is in |
| Choices the test cannot see (which branch, whether a read failed) | TLC finds a choice that fits | the test must force each one |
| Fits | code you drive from outside, in runs, through fakes | code whose every model step a test can trigger alone |
| Misses | what the test's scenarios never do | what the model never does |

## 2. Pick model-based testing only when

- each model action has a single call or fake setting that triggers it, and
- the model's internal steps (the ones inside one run of the code) can each be stopped at.

Otherwise, as for a program that runs from start to end in one process, use trace validation. Both can share the recorder.

## 3. How the harvest oracle maps each step

`HarvestStatus.tla` models one ticket while harvest's precheck fixes its status. The recorder in `orca/automations/harvest/tests/test_oracle.py` drives the real `precheck.py` and `ledger.py` through the fake tracker and the fake `gh`, from a bot home that already has its baseline (the model's `Init`).

| Test step | How the test takes it | Model |
|---|---|---|
| A person sets the status | an entry in the fake's version history, and the listed status | `PersonSetsStatus(who, to)` |
| A person edits another property | an entry with no status | `PersonEditsProperty(who)` |
| The PR lands | the fake `gh` shows it merged | `GitHubMoves` |
| The owner answers an ask | `ledger.py fix|keep <key>`; a refusal is recorded too | `OwnerAnswers`, or no change when `seen.json` lacks the key |
| A run | `precheck.py`, then the fake shows what harvest wrote | `Start` ... `CommitObserved` |
| A run that dies | the crash hook after a state file, or the fake killing the run after its write | `Crash` at the step after it |
| An edit while the run is on | the fake's `late_edit`, added for the oracle (before the run's first history read), or `moved` (what the read again sees) | `PersonSetsStatus` between the run's steps |

The bot home's config narrows the tests' usual one to the model: `open_pr` allows only In review, and the statuses include Blocked. After each run the recorder writes: the ticket's status, each drift in `seen.json` with its cause, each write in `observed.json` with its state, the status `observed.json` keeps, the event `pending.json` holds, and what the write did. It deletes `pending.json` after each run, as the agent that reads it would. The time of each record, the answers' times, and the ghost variables stay hidden.

In this example the default run is 24 scenarios and four broken copies, each change one guard of `model.py` or `precheck.py`. `HARVEST_ORACLE_SCENARIOS` and `HARVEST_ORACLE_SEED` set the count and the first seed of a sweep.

## 4. Pitfalls

- TLC processes run in parallel shared `/tmp/TLC.tla` and failed to parse at random. Give each its own `java.io.tmpdir`.
- A crash the test asks for may not happen: a run that writes nothing is never killed after its write. Record where the run died, from its exit code and the files it left.
- A fake that never applies a write leaves the next run reading the old status. The recorder makes the fake show what the real service would.
- A choice left open (any run's read of the history may fail) lets the model explain a wrong cause away. The model names the choice (`HistoryOk`), and the trace module replaces it with one that is "unreadable" only in the run the test made fail.
- A broken copy that no scenario caught showed an interleaving the fake could not play: an edit between the run's two reads. The fake gained `late_edit`.
