# The trace module

A trace module extends the model and accepts exactly the behaviors that take the recorded steps. Copy this shape and fill in the model's own actions. `<Model>` is the model's module name; `PersonEdits`, `OwnerAnswers`, `RunStep(1)`, `pc`, and the fields of `out` stand for whatever the model calls them, and `NotOpen(k)` for the model's form of the reason the code gives when it refuses (in harvest, `seen[k] = "-"`). A run ends where the model's run goes back to idle.

```tla
------------------------------ MODULE <Model>Trace ------------------------------
EXTENDS <Model>, TLC

CONSTANT Trace          \* a sequence of steps, written by the recorder

VARIABLES l             \* the next step of Trace; add one variable per thing a run
                        \* reports that the model does not keep, such as the event it sent

traceVars == <<vars, l>>
Step == Trace[l]

\* the visible state after a run, primed: one line per variable the code shows
Shows(out) ==
    /\ x' = out.x
    /\ y' = out.y

TraceInit == Init /\ l = 1

\* a step the test takes on the outside: one model action each
Env ==
    /\ l <= Len(Trace)
    /\ \/ Step.op = "edit" /\ PersonEdits(Step.who, Step.to)
       \/ Step.op = "answer" /\ Step.accepted /\ OwnerAnswers(Step.key)
       \* the code refused the step: the model's state must hold the code's reason, and nothing changes
       \/ Step.op = "answer" /\ ~Step.accepted /\ NotOpen(Step.key) /\ UNCHANGED vars
    /\ l' = l + 1

InRun == l <= Len(Trace) /\ Step.op = "run"

\* the steps inside one run of the code: free, except that they end where the code ended
RunMove == InRun /\ RunStep(1) /\ pc'[1] # "idle" /\ UNCHANGED l
RunEnd  == InRun /\ RunStep(1) /\ pc'[1] = "idle" /\ Shows(Step.out) /\ l' = l + 1

TraceNext == Env \/ RunMove \/ RunEnd

\* TLC breaks this when some behavior takes every step: the trace is accepted
TraceNotDone == l <= Len(Trace)

\* prints how far the model got, for a trace it rejects (TLC registers need -workers 1)
ASSUME TLCSet(1, 0)
Furthest == (l - 1 > TLCGet(1)) => (TLCSet(1, l - 1) /\ PrintT(<<"matched", l - 1>>))
=============================================================================
```

The recorder writes the trace as its own module and config:

```tla
---- MODULE TraceRun ----
EXTENDS <Model>Trace
TraceDef == << [op |-> "edit", who |-> "a", to |-> "Done"], [op |-> "run", out |-> [x |-> 1, y |-> {}]] >>
====
```

```
INIT TraceInit
NEXT TraceNext
CONSTANTS
    Trace <- TraceDef
    <each model constant, bounded by what this trace holds>
INVARIANT TraceNotDone
CONSTRAINT Furthest
```

TLC reads modules from the folder of the root module. Copy the model, the trace module, and the generated `TraceRun.tla` and `.cfg` into a temporary folder, and run TLC there with `-metadir` inside it. Run it with `-workers 1 -deadlock` (a branch that stops matching has no next state, which is not an error here), and with `-Djava.io.tmpdir=<a folder of this run's own>` when several run at once, because TLC unpacks its standard modules into that folder. Read the result:

- `Invariant TraceNotDone is violated`: accepted.
- `No error has been found`: rejected. The largest `<<"matched", n>>` is the number of steps the model took; step n + 1 is where it stopped.
- anything else: the module or the config is wrong.

More that the module may need:

- **A choice the run makes that the test controls**, such as whether a read fails. If the model draws it from an expression inline, give that expression a name in the model (a change that alters nothing else), and replace it in the config with one that reads the trace: `HistoryOk <- TraceHistoryOk`.
- **Keys outside the model.** When `out` maps keys to values, check in `Shows` that every key is one the model has, or a key it lacks disappears from the comparison.
- **A crash.** A run step with `crash` ends with the model's crash action at the step where the code died, instead of the run's last step.
- **An edit while the code runs.** Allow the edit once, only at the model steps between the two code steps it fell between, and require that it happened by the end of the run.
- **A value the run reports but the model drops**, such as the message it sent or the result of a write: keep it in a variable of the trace module, and give it a value in every action of `TraceNext`. Clear it when the run starts, set it on the model step that hands the value to the outside (the commit of a message, not the step that first plans it, since later steps may change the plan), keep it otherwise, and compare it in `Shows`.
