-------------------------- MODULE HarvestStatusTrace --------------------------
(***************************************************************************)
(* Trace validation of HarvestStatus: can the model do what the real code  *)
(* did? test_oracle.py runs precheck.py and ledger.py against the fake     *)
(* tracker, records each step it takes as a record of Trace, and TLC       *)
(* searches for a behaviour of the model that takes the same steps and     *)
(* shows the same state after each run. The trace is accepted when some    *)
(* behaviour reaches its end (l = Len(Trace) + 1); TraceNotDone then       *)
(* breaks.                                                                 *)
(*                                                                         *)
(* A step of Trace is one of:                                              *)
(*   [op |-> "set_status", who, to]    PersonSetsStatus(who, to)           *)
(*   [op |-> "edit_property", who]     PersonEditsProperty(who)            *)
(*   [op |-> "github_lands"]           GitHubMoves                         *)
(*   [op |-> "set_action", act]        OwnerSetsAction, to act             *)
(*   [op |-> "answer", key, answer, accepted]  OwnerAnswers, or a refusal  *)
(*                                     (no open ask, seen.json does not    *)
(*                                     hold the key, or holds it under     *)
(*                                     ignore)                             *)
(*   [op |-> "run", crash, moved, out] one precheck run: every RunStep(1)  *)
(*       from Start, then either CommitObserved or, when crash is not      *)
(*       "none", Crash(1) at the step the crash names. moved is <<>> or    *)
(*       <<who, to, when>>: a person sets the status while the run is on,  *)
(*       when "before_history" between its read of the scope view and of   *)
(*       the version history, when "after_reads" after both.               *)
(*       unreadable says whether the fake's version history failed for it. *)
(*       out is what the run left: the status, seen.json (a set of         *)
(*       <<key, cause>>), observed.json writes (a set of <<key, record>>), *)
(*       pending writes (a set of keys) and status, the event of the run's *)
(*       drift, and its write result.                                      *)
(***************************************************************************)
EXTENDS HarvestStatus, TLC

CONSTANT Trace

VARIABLES
    l,      \* the next step of Trace
    ev,     \* the event the current run put in pending.json: "ask" | "notify" | "none"
    res,    \* the current run's write: "done" | "failed" | "deferred" | "none"
    moved   \* TRUE once the current run's concurrent status edit happened

traceVars == <<vars, l, ev, res, moved>>

Step == Trace[l]

\* the step a run dies before, by the crash the test caused
CrashPc(c) == CASE c = "after_journal" -> {"reread", "rereadAndWrite"}
                [] c = "after_write"   -> {"dropGone"}
                [] c = "after_pending" -> {"commitSeen"}
                \* the first seen.json a run writes: DropGone's when it has events
                [] c = "after_seen"    -> {"commitPending", "commitObserved"}
                \* the second, save's, in a run with events
                [] c = "after_saved_seen" -> {"commitObserved"}

\* replaces HistoryOk (the config says so): only a run the test made unreadable
\* finds the version history unreadable
TraceHistoryOk == IF l <= Len(Trace) /\ Step.op = "run" /\ Step.unreadable THEN {FALSE} ELSE {TRUE}

\* a set of <<key, value>> pairs as a function of every key, "-" for the rest
AsMap(pairs) == [k \in Keys |-> IF \E p \in pairs : p[1] = k THEN (CHOOSE p \in pairs : p[1] = k)[2] ELSE "-"]

\* what the run left matches what the code left: the files and the ticket after
\* the run's last step, and the event and write the run made
Shows(out) ==
    /\ \A p \in out.seen \cup out.writes : p[1] \in Keys
    /\ out.pending \subseteq Keys
    /\ status' = out.status
    /\ seen' = AsMap(out.seen)
    /\ obsWrites' = AsMap(out.writes)
    /\ obsPending' = out.pending
    /\ obsStatus' = out.observed_status
    /\ ev = out.event
    /\ res = out.result

TraceInit ==
    /\ Init
    /\ l = 1 /\ ev = "none" /\ res = "none" /\ moved = FALSE

Env ==
    /\ l <= Len(Trace)
    /\ \/ Step.op = "set_status" /\ PersonSetsStatus(Step.who, Step.to)
       \/ Step.op = "edit_property" /\ PersonEditsProperty(Step.who)
       \/ Step.op = "github_lands" /\ GitHubMoves
       \/ Step.op = "set_action" /\ OwnerSetsAction /\ act' = Step.act
       \/ Step.op = "answer" /\ Step.accepted /\ OwnerAnswers(Step.key, Step.answer)
       \/ Step.op = "answer" /\ ~Step.accepted /\ (Step.key \notin asked \/ seen[Step.key] = "-" \/ seenIgn[Step.key])
          /\ UNCHANGED vars
    /\ l' = l + 1
    /\ UNCHANGED <<ev, res, moved>>

InRun == l <= Len(Trace) /\ Step.op = "run"

\* the run's own steps up to its last one. ev and res follow the run: the event
\* is the one CommitPending puts in pending.json, the result the write's.
RunMove ==
    /\ InRun
    /\ RunStep(1)
    /\ pc'[1] # "idle"
    /\ ev' = IF pc[1] = "idle" THEN "none"
             ELSE IF pc[1] = "commitPending" THEN r[1].event ELSE ev
    /\ res' = IF pc[1] = "idle" THEN "none"
              ELSE IF r'[1].result # "none" THEN r'[1].result ELSE res
    /\ moved' = IF pc[1] = "idle" THEN FALSE ELSE moved
    /\ UNCHANGED l

\* the person's edit of a run with moved, at the steps its `when` allows
EditWindow(when) ==
    IF when = "before_history" THEN {"readGitHub"}
    ELSE {"journal", "reread", "rereadAndWrite", "write", "dropGone", "commitPending", "commitSeen",
          "commitObserved"}

Concurrent ==
    /\ InRun /\ Step.moved # <<>> /\ ~moved
    /\ pc[1] \in EditWindow(Step.moved[3])
    /\ PersonSetsStatus(Step.moved[1], Step.moved[2])
    /\ moved' = TRUE
    /\ UNCHANGED <<l, ev, res>>

RunEnd ==
    /\ InRun /\ Step.crash = "none"
    /\ (Step.moved # <<>>) = moved
    /\ pc[1] = "commitObserved" /\ CommitObserved(1)
    /\ Shows(Step.out)
    /\ l' = l + 1 /\ moved' = FALSE /\ UNCHANGED <<ev, res>>

RunDies ==
    /\ InRun /\ Step.crash # "none"
    /\ (Step.moved # <<>>) = moved
    /\ pc[1] \in CrashPc(Step.crash) /\ Crash(1)
    /\ Shows(Step.out)
    /\ l' = l + 1 /\ moved' = FALSE /\ UNCHANGED <<ev, res>>

TraceNext == Env \/ RunMove \/ Concurrent \/ RunEnd \/ RunDies

\* TLC breaks this when the model can take every step of Trace
TraceNotDone == l <= Len(Trace)

\* prints how far the model followed the trace, for a trace it rejects
ASSUME TLCSet(1, 0)
Furthest == (l - 1 > TLCGet(1)) => (TLCSet(1, l - 1) /\ PrintT(<<"matched", l - 1>>))
=============================================================================
