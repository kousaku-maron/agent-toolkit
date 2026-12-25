------------------------- MODULE CrazyDiamondStack -------------------------
(***************************************************************************)
(* Which of several queued PRs gets a worker, when some are stacked on     *)
(* others, a fix goes up from a lower PR into the ones above it, workers   *)
(* die or hang, and a person holds a PR. CrazyDiamond.tla has the start of *)
(* one worker in full; here it is one step.                                *)
(*                                                                         *)
(* Code map (orca/automations/crazy-diamond/ and orca/lib/):               *)
(*   Under, Circle   pr_stack.below                                        *)
(*   Work            outlook.Outlook.coming_work                           *)
(*   MayStart        outlook.Outlook.start_blocker                         *)
(*   Arrive          precheck.run, then state.py route: the PR is queued   *)
(*   Start           state.py next: the oldest queued PR that may start,   *)
(*                   if a slot is free                                     *)
(*   Push, Skip      SKILL.md step 4: the worker on its own PR             *)
(*   GoUp, Merge     SKILL.md "Propagating to stacked PRs": hold the PR    *)
(*                   above (state.py hold exits 3 when a worker runs on    *)
(*                   it), merge, push, release, and go to the next         *)
(*   Done            state.py done                                         *)
(*   Dies, GiveUp    a worker ends without a report; worker_runs.check and *)
(*                   precheck.check_workers queue its PR again             *)
(*   HeadMoves       someone pushes to the PR of a worker: it stops,       *)
(*                   state.py done --moved, and the next precheck queues   *)
(*                   the PR again when some of its work still stands       *)
(*   Hangs, Expires  a worker that never ends; pr_stack.WAIT_LIMIT         *)
(*   Hold, Release   a person's state.py hold and release                  *)
(***************************************************************************)
EXTENDS Naturals, Sequences, FiniteSets

CONSTANTS
    PRs,            \* 1..n
    Base,           \* Base[p]: the PR that p is stacked on, or 0
    Slots,          \* max_parallel_workers
    Changes,        \* how many times a PR gets work
    Endless,        \* PRs that get work again and again, with no end
    MaxDeaths, MaxHangs, MaxHolds, MaxStops,
    \* The guards in the code. Each config that sets one FALSE shows the rule it keeps.
    LowerFirst,     \* a PR waits while a PR under it has work coming
    UpperWait,      \* a PR waits while a worker runs on a PR above it
    CircleRule,     \* PRs stacked in a circle are not under each other
    WaitLimit,      \* nobody waits for one PR longer than WAIT_LIMIT
    OldestFirst,    \* next takes the oldest PR that may start
    Reconcile,      \* the precheck queues the PR of a lost worker again
    RetryGoesUp,    \* a worker after a lost one goes up even when it pushed nothing
    HoldAbove,      \* the worker holds the PR above, and stops when a worker runs on it
    KeepLost        \* a PR whose worker stopped at a moved head stays queued after a lost worker, also with no work left

Chain    == [p \in PRs |-> p - 1]
Siblings == [p \in PRs |-> IF p \in {2, 3} THEN 1 ELSE 0]
Pair     == [p \in PRs |-> IF p = 2 THEN 1 ELSE 0]
Loop     == [p \in PRs |-> IF p = 1 THEN 2 ELSE IF p = 2 THEN 1 ELSE 2]

VARIABLES
    rec,       \* workers.json: "none" | "queued" | "running"
    queue,     \* the queued PRs, oldest first (seq)
    wk,        \* the worker of each PR: [st, at (the PR whose branch it works on or last worked on)]. st is "off",
               \* "own" (its own PR), "up" (between two PRs), "merge" (a PR above), "end" (to report), or "hung"
    held,      \* "no" | "person" | "worker"
    old,       \* the record has been the same for WAIT_LIMIT
    lost,      \* an earlier worker on the PR ended without a report
    behind,    \* the PR lacks a fix that was pushed under it
    told,      \* the owner knows that a fix did not go up to this PR
    left,      \* changes still to come
    deaths, hangs, holds, stops,
    badStart,  \* ghost: a worker started on a PR while a PR under it still had work coming
    metWorker  \* ghost: a fix could not go up because a worker ran on the PR above

vars == <<rec, queue, wk, held, old, lost, behind, told, left, deaths, hangs, holds, stops, badStart, metWorker>>

Off == [st |-> "off", at |-> 0]

RECURSIVE Reach(_, _)
Reach(p, seen) == IF Base[p] = 0 \/ Base[p] \in seen THEN seen ELSE Reach(Base[p], seen \cup {Base[p]})
Under(p)   == Reach(p, {})
Circle(p)  == {q \in Under(p) : p \in Under(q)}
Below(p)   == IF CircleRule THEN Under(p) \ Circle(p) ELSE Under(p)
Above(p)   == {q \in PRs : Base[q] = p}

Init ==
    /\ rec = [p \in PRs |-> "none"] /\ queue = <<>> /\ wk = [p \in PRs |-> Off]
    /\ held = [p \in PRs |-> "no"] /\ old = [p \in PRs |-> FALSE] /\ lost = [p \in PRs |-> FALSE]
    /\ behind = [p \in PRs |-> FALSE] /\ told = [p \in PRs |-> FALSE]
    /\ left = [p \in PRs |-> Changes]
    /\ deaths = 0 /\ hangs = 0 /\ holds = 0 /\ stops = 0 /\ badStart = FALSE /\ metWorker = FALSE

----------------------------------------------------------------------------

\* A person's hold and a running worker's hold look the same to coming_work.
WorkOf(p, limit) == \/ rec[p] = "running" /\ ~(limit /\ old[p])
                    \/ rec[p] = "queued" /\ held[p] = "no" /\ ~(limit /\ old[p])
Work(p) == WorkOf(p, WaitLimit)

MayStart(p) ==
    /\ held[p] = "no"
    /\ LowerFirst => \A q \in Below(p) : ~Work(q)
    /\ UpperWait => \A q \in PRs : p \in Below(q) => ~(rec[q] = "running" /\ ~(WaitLimit /\ old[q]))

Ready == SelectSeq(queue, MayStart)

Arrive(p) ==
    /\ rec[p] = "none" /\ (left[p] > 0 \/ p \in Endless)
    /\ rec' = [rec EXCEPT ![p] = "queued"] /\ queue' = Append(queue, p)
    /\ left' = IF p \in Endless THEN left ELSE [left EXCEPT ![p] = @ - 1]
    /\ UNCHANGED <<wk, held, old, lost, behind, told, deaths, hangs, holds, stops, badStart, metWorker>>

Start ==
    /\ Ready # <<>> /\ Cardinality({p \in PRs : rec[p] = "running"}) < Slots
    /\ LET p == IF OldestFirst THEN Ready[1] ELSE Ready[Len(Ready)]
       IN /\ rec' = [rec EXCEPT ![p] = "running"] /\ old' = [old EXCEPT ![p] = FALSE]
          /\ queue' = SelectSeq(queue, LAMBDA q : q # p)
          /\ wk' = [wk EXCEPT ![p] = [st |-> "own", at |-> p]]
          /\ badStart' = (badStart \/ \E q \in Under(p) \ Circle(p) : WorkOf(q, TRUE))
    /\ UNCHANGED <<held, lost, behind, told, left, deaths, hangs, holds, stops, metWorker>>

\* A new commit on p, which has merged what was under it: the PRs right above lack it until it goes up.
NewFix(p) == /\ behind' = [q \in PRs |-> q \in Above(p) \/ (q # p /\ behind[q])]
             /\ told' = [q \in PRs |-> q \notin Above(p) /\ told[q]]

Push(p) ==
    /\ wk[p].st = "own" /\ wk' = [wk EXCEPT ![p].st = "up"]
    /\ behind' = [q \in PRs |-> q \in Above(p) \/ behind[q]] /\ told' = [q \in PRs |-> q \notin Above(p) /\ told[q]]
    /\ UNCHANGED <<rec, queue, held, old, lost, left, deaths, hangs, holds, stops, badStart, metWorker>>

Skip(p) ==
    /\ wk[p].st = "own" /\ wk' = [wk EXCEPT ![p].st = IF RetryGoesUp /\ lost[p] THEN "up" ELSE "end"]
    /\ UNCHANGED <<rec, queue, held, old, lost, behind, told, left, deaths, hangs, holds, stops, badStart, metWorker>>

\* The worker of p goes from the branch it is on to the PR above, or stops there and reports.
GoUp(p) ==
    /\ wk[p].st = "up"
    /\ LET next == Above(wk[p].at)
           one  == CHOOSE q \in next : TRUE
           busy == rec[one] = "running"
           go   == Cardinality(next) = 1 /\ one # p /\ (HoldAbove => ~busy /\ held[one] = "no")
       IN IF go
          THEN /\ wk' = [wk EXCEPT ![p] = [st |-> "merge", at |-> one]]
               /\ held' = IF HoldAbove THEN [held EXCEPT ![one] = "worker"] ELSE held
               /\ UNCHANGED <<told, metWorker>>
          ELSE /\ wk' = [wk EXCEPT ![p].st = "end"]
               /\ told' = [q \in PRs |-> told[q] \/ wk[p].at \in Under(q)]  \* the report names the whole stack
               /\ metWorker' = (metWorker \/ (Cardinality(next) = 1 /\ one # p /\ busy))
               /\ UNCHANGED held
    /\ UNCHANGED <<rec, queue, old, lost, behind, left, deaths, hangs, holds, stops, badStart>>

Merge(p) ==
    /\ wk[p].st = "merge" /\ wk' = [wk EXCEPT ![p].st = "up"]
    /\ IF behind[wk[p].at] THEN NewFix(wk[p].at) ELSE UNCHANGED <<behind, told>>
    /\ held' = IF HoldAbove THEN [held EXCEPT ![wk[p].at] = "no"] ELSE held
    /\ UNCHANGED <<rec, queue, old, lost, left, deaths, hangs, holds, stops, badStart, metWorker>>

Done(p) ==
    /\ wk[p].st = "end" /\ wk' = [wk EXCEPT ![p] = Off] /\ rec' = [rec EXCEPT ![p] = "none"]
    /\ old' = [old EXCEPT ![p] = FALSE] /\ lost' = [lost EXCEPT ![p] = FALSE]
    /\ UNCHANGED <<queue, held, behind, told, left, deaths, hangs, holds, stops, badStart, metWorker>>

Dies(p) ==
    /\ deaths < MaxDeaths /\ wk[p].st \in {"own", "up", "merge", "end"} /\ deaths' = deaths + 1
    /\ wk' = [wk EXCEPT ![p] = Off]
    /\ held' = [q \in PRs |-> IF wk[p].st = "merge" /\ q = wk[p].at /\ HoldAbove THEN "no" ELSE held[q]]  \* its hold runs out
    /\ UNCHANGED <<rec, queue, old, lost, behind, told, left, hangs, holds, stops, badStart, metWorker>>

\* seq stays, so the PR comes before every PR that was queued after it.
GiveUp(p) ==
    /\ Reconcile /\ rec[p] = "running" /\ wk[p] = Off
    /\ rec' = [rec EXCEPT ![p] = "queued"] /\ queue' = <<p>> \o queue
    /\ old' = [old EXCEPT ![p] = FALSE] /\ lost' = [lost EXCEPT ![p] = TRUE]
    /\ UNCHANGED <<wk, held, behind, told, left, deaths, hangs, holds, stops, badStart, metWorker>>

\* A comment or a conflict still stands on the new head. A CI failure of the old one does not.
HeadMoves(p) ==
    /\ stops < MaxStops /\ wk[p].st = "own" /\ stops' = stops + 1 /\ wk' = [wk EXCEPT ![p] = Off]
    /\ \E stands \in BOOLEAN :
         IF stands \/ (KeepLost /\ lost[p])
         THEN rec' = [rec EXCEPT ![p] = "queued"] /\ queue' = <<p>> \o queue /\ UNCHANGED lost
         ELSE rec' = [rec EXCEPT ![p] = "none"] /\ lost' = [lost EXCEPT ![p] = FALSE] /\ UNCHANGED queue
    /\ old' = [old EXCEPT ![p] = FALSE]
    /\ UNCHANGED <<held, behind, told, left, deaths, hangs, holds, badStart, metWorker>>

Hangs(p) ==
    /\ hangs < MaxHangs /\ wk[p].st = "own" /\ hangs' = hangs + 1 /\ wk' = [wk EXCEPT ![p].st = "hung"]
    /\ UNCHANGED <<rec, queue, held, old, lost, behind, told, left, deaths, holds, stops, badStart, metWorker>>

\* Six hours are longer than any run that ends by itself, so only a hung worker, or what waits for one, gets old.
Expires(p) ==
    /\ rec[p] # "none" /\ ~old[p] /\ \E q \in PRs : wk[q].st = "hung"
    /\ wk[p].st \in {"off", "hung"} /\ old' = [old EXCEPT ![p] = TRUE]
    /\ UNCHANGED <<rec, queue, wk, held, lost, behind, told, left, deaths, hangs, holds, stops, badStart, metWorker>>

Hold(p) ==
    /\ holds < MaxHolds /\ held[p] = "no" /\ rec[p] # "running"  \* or hold exits 3, and the person waits
    /\ holds' = holds + 1 /\ held' = [held EXCEPT ![p] = "person"]
    /\ UNCHANGED <<rec, queue, wk, old, lost, behind, told, left, deaths, hangs, stops, badStart, metWorker>>

Release(p) ==
    /\ held[p] = "person" /\ held' = [held EXCEPT ![p] = "no"]
    /\ UNCHANGED <<rec, queue, wk, old, lost, behind, told, left, deaths, hangs, holds, stops, badStart, metWorker>>

----------------------------------------------------------------------------

Works(p) == Push(p) \/ Skip(p) \/ GoUp(p) \/ Merge(p) \/ Done(p)

NextStep == Start \/ \E p \in PRs : \/ Arrive(p) \/ Works(p) \/ Dies(p) \/ GiveUp(p) \/ HeadMoves(p) \/ Hangs(p)
                                    \/ Expires(p) \/ Hold(p) \/ Release(p)

\* A person's hold may last, a change may not come, and nobody has to die.
Spec == Init /\ [][NextStep]_vars /\ WF_vars(Start)
        /\ \A p \in PRs : WF_vars(Works(p)) /\ WF_vars(GiveUp(p)) /\ WF_vars(Expires(p))

----------------------------------------------------------------------------
\* Rules

TypeOK ==
    /\ rec \in [PRs -> {"none", "queued", "running"}] /\ held \in [PRs -> {"no", "person", "worker"}]
    /\ {queue[i] : i \in 1..Len(queue)} = {p \in PRs : rec[p] = "queued"}
    /\ Len(queue) = Cardinality({p \in PRs : rec[p] = "queued"})

InLimit == Cardinality({p \in PRs : rec[p] = "running"}) <= Slots

\* No two workers are on one branch, also while a fix goes up.
OnABranch(p) == wk[p].st \in {"own", "merge", "hung"}
OneWorkerOnABranch == \A p, q \in PRs : p # q /\ OnABranch(p) /\ OnABranch(q) => wk[p].at # wk[q].at

\* A worker starts on a PR only when no PR under it has work coming.
BottomFirst == ~badStart

\* A fix that goes up never meets a worker on the PR above.
WayUpIsFree == ~metWorker

\* Breaks on purpose: two PRs that are not in one stack do have workers at the same time.
OneAtATime == Cardinality({p \in PRs : wk[p].st = "own"}) <= 1

\* A queued PR gets a worker, unless a person holds it.
QueuedStarts == \A p \in PRs : rec[p] = "queued" ~> rec[p] = "running" \/ held[p] = "person"

\* A fix reaches the PR above, or the owner is told that it did not, unless a person holds a PR under it.
FixGoesUp == \A p \in PRs : behind[p] ~> ~behind[p] \/ told[p] \/ \E q \in Under(p) : held[q] = "person"

=============================================================================
