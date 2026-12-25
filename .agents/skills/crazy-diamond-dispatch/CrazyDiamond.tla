---------------------------- MODULE CrazyDiamond ----------------------------
(***************************************************************************)
(* When crazy-diamond starts a worker on one PR, while people push, the    *)
(* base moves, a hold-taker holds and works, agent sessions overlap, and   *)
(* runs crash. One PR, one kind of change (a conflict).                    *)
(*                                                                         *)
(* Code map (orca/automations/crazy-diamond/):                             *)
(*   PRead          scripts/precheck.py run and plan: one gh call reads    *)
(*                  the head and mergeable and writes heads.json;          *)
(*                  holds.json is read; a conflict fires only when         *)
(*                  crazy_diamond.blocked says that the PR is not held; a  *)
(*                  record a worker left because the head moved is queued  *)
(*                  again, or goes when the conflict is gone; an expired   *)
(*                  hold becomes a hold_expired event; it                  *)
(*                  writes seen.json at once when there is nothing to do;  *)
(*                  a processing.json over 60 minutes old (precheck.busy)  *)
(*                  gives its unrouted events to the new pending.json      *)
(*                  (outlook.unrouted_events)                              *)
(*   GiveUp         precheck.check_workers and worker_runs.check: a record *)
(*                  with no dispatch after 15 minutes, or whose worker     *)
(*                  Orca says ended, is queued again; after too many of    *)
(*                  them it goes and the owner is told                     *)
(*   PWriteSeen     precheck.run: seen.json after pending.json             *)
(*   PCrash         the precheck dies between pending.json and seen.json   *)
(*   Claim          state.py claim: pending.json -> processing.json        *)
(*   Route          state.py route: a conflict queues the PR's record; a   *)
(*                  hold_expired removes its hold and goes to the owner;   *)
(*                  the event is then marked routed in processing.json     *)
(*   Next           state.py next under state.lock; a new run id           *)
(*   NextRead, NextWrite   the same without the lock (UseLock = FALSE)     *)
(*   Start          SKILL.md step 3: orca orchestration worker-start       *)
(*   Finish         state.py finish: deletes processing.json               *)
(*   Done           SKILL.md step 5: state.py done --run, with --moved     *)
(*                  when the worker stopped because the head moved, then   *)
(*                  step 3 again                                           *)
(*   SessionCrash   an agent session dies at any step                      *)
(*   WorkerCrash    a worker dies, or nobody hears its report              *)
(*   WorkerStarted  SKILL.md step 4: the worker runs state.py started with *)
(*                  its run id, and stops when that exits 1                *)
(*   WorkerCheck    SKILL.md step 4: the worker compares the branch with   *)
(*                  the record's head_sha before it starts, and stops when *)
(*                  the head moved                                         *)
(*   WorkerPush     git push (never forced): rejected unless the branch    *)
(*                  is still at the commit the worker built on; a worker   *)
(*                  whose push is rejected stops                           *)
(*   WorkerSkip     the worker finds nothing to do and reports             *)
(*   Hold, HoldWrite, HoldCheck   state.py hold <repo> <target> --for D    *)
(*   HolderPush, HolderRelease (state.py release), HolderCrash             *)
(*   BaseMoves, OtherPush   GitHub: the base moves; someone who took no    *)
(*                  hold pushes to the PR                                  *)
(*   Tick           a minute passes                                        *)
(***************************************************************************)
EXTENDS Naturals, FiniteSets

CONSTANTS
    Sessions,         \* agent sessions that may act at once
    D,                \* a hold's --for
    MaxTime,          \* the last minute in the model
    MaxMoves,         \* pushes, or moves of the base, by anyone but crazy-diamond's worker
    MaxHolds,         \* hold commands: the first hold plus renewals
    MaxCrashes,       \* agent session and worker crashes together
    MaxLost,          \* outlook.MAX_LOST_WORKERS
    MaxMoved,         \* outlook.MAX_MOVED_STOPS
    PrecheckCrash,    \* TRUE: the precheck may die once between pending.json and seen.json
    SlowRuns,         \* TRUE: minutes may pass in the middle of an agent run, also so many that the precheck gives up
                      \* a start that is still under way. FALSE: the bounded clock
                      \* waits for runs to end, so that the liveness rules see the time a real clock gives
    \* The guards in the code. Each config that sets one FALSE shows the rule it keeps.
    UseLock,          \* state.py takes state.lock for next and hold
    CheckHold,        \* precheck and next skip a held PR
    RefuseBusyHold,   \* hold exits 3 when a crazy-diamond worker runs on the PR
    StartCheck,       \* the worker stops when the branch is not at the record's head_sha
    RetryAfterReject, \* TRUE: a worker whose push is rejected pulls and pushes again
    RouteChecksUntil, \* route removes a hold only when its until matches the event's
    Reconcile,        \* the precheck queues the PR of a lost worker again
    KeepUnrouted,     \* the precheck hands on the unrouted events of a run that died
    Fence,            \* a worker whose run is no longer the record's stops before it changes anything
    FenceDone,        \* done takes away only the record of its own run
    Requeue,          \* the precheck queues the PR of a worker that stopped at a moved head again
    ReadFirst,        \* it does so only once it has read the new head. FALSE: done queues the PR at once
    CapMoved          \* the owner is told, and nothing is tried again, after MaxMoved such stops in a row

Workers == {1, 2}
Times   == 0..MaxTime
NoHold  == 0   \* holds.json has no entry; a hold's until is at least D >= 1

IdleSess == [pc |-> "idle", ev |-> {}, exp |-> 0, snap |-> FALSE, cur |-> FALSE]
IdleWorker == [st |-> "off", by |-> 0, expect |-> 0, local |-> 0, moved |-> FALSE, cur |-> FALSE]
NoRecord == [st |-> "none", disp |-> FALSE, lost |-> 0, moved |-> 0]
NoProc == [on |-> FALSE, owner |-> 0, ev |-> {}]

Held(u, t) == u # NoHold /\ t < u
MayWake(u, t) == CheckHold => ~Held(u, t)

VARIABLES
    now,       \* the minute
    gh,        \* GitHub: [head, conflict]; heads are commit numbers
    moves,     \* pushes and base moves by anyone but crazy-diamond's worker
    heads,     \* heads.json: the head
    seen,      \* seen.json: whether the conflict was reported
    pre,       \* the precheck: "idle" | "wrote" (pending.json written, seen.json not yet)
    preSeen,   \* the seen.json the precheck is about to write
    pcrashed,  \* the precheck has died once
    pending,   \* pending.json: [on, ev]
    proc,      \* processing.json: [on, owner, ev (events not marked routed)]
    sess,      \* each session: [pc, ev (events left to route), exp (head_sha from next), snap (what a
               \* lockless next read), cur (the run id it got from next is still the record's)]
    rec,       \* workers.json's record for the PR: [st: "none" | "queued" | "running" | "moved" (its worker stopped at a
               \* moved head, which no precheck has read yet), disp (its dispatch is known), lost (workers lost in a row),
               \* moved (workers in a row that stopped at a moved head)]
    cdw,       \* crazy-diamond's workers: [st, by, expect (head_sha), local (built on), moved (it stopped because the head
               \* moved), cur (its run id is still the record's)]. st is "off", "new" (not yet past state.py started),
               \* "check", "work", or "reported"
    hold,      \* holds.json: the hold's until, or NoHold
    holder,    \* the hold-taker: [st, lease (the until it was given), pend (an until written, not checked)]
    nholds,    \* hold commands run
    crashes,   \* session crashes
    notes,     \* ghost: how many times the owner was told each until expired
    badPush,   \* ghost: a worker pushed onto a commit other than the record's head_sha
    stops,     \* ghost: how many times done --moved ended a run
    ran        \* the precheck has read GitHub this minute

vars == <<now, gh, moves, heads, seen, pre, preSeen, pcrashed, pending, proc, sess, rec, cdw, hold, holder, nholds, crashes,
          notes, badPush, stops, ran>>

Events == [k : {"conflict"}, v : 0..20] \cup [k : {"expiry"}, v : Times]

Init ==
    /\ now = 0
    /\ gh \in [head : {0}, conflict : BOOLEAN]
    /\ moves = 0
    /\ heads = 0
    /\ seen = FALSE
    /\ pre = "idle"
    /\ preSeen = seen
    /\ pcrashed = FALSE
    /\ pending = [on |-> FALSE, ev |-> {}]
    /\ proc = NoProc
    /\ sess = [s \in Sessions |-> IdleSess]
    /\ rec = NoRecord
    /\ cdw = [w \in Workers |-> IdleWorker]
    /\ hold = NoHold
    /\ holder = [st |-> "idle", lease |-> 0, pend |-> 0]
    /\ nholds = 0
    /\ crashes = 0
    /\ notes = [u \in Times |-> 0]
    /\ badPush = FALSE
    /\ stops = 0
    /\ ran = FALSE

----------------------------------------------------------------------------
\* GitHub and the clock

\* The Automation runs the precheck every minute; a busy precheck is a minute it skips.
Settled == /\ ran /\ pre = "idle" /\ ~pending.on /\ ~proc.on
           /\ \A s \in Sessions : sess[s].pc = "idle"
           /\ \A w \in Workers : cdw[w].st # "reported"
Tick == /\ now < MaxTime /\ (ran \/ pending.on \/ proc.on \/ pre # "idle") /\ (SlowRuns \/ Settled)
        /\ now' = now + 1 /\ ran' = FALSE /\ UNCHANGED <<gh, moves, heads, seen, pre, preSeen,
            pcrashed, pending, proc, sess, rec, cdw, hold, holder, nholds, crashes, notes, badPush, stops>>

NewHead(c) == gh' = [head |-> gh.head + 1, conflict |-> c]

\* People and the base stop moving 3 minutes before the model's last minute, so every run can settle.
CanMove == moves < MaxMoves /\ now + 2 < MaxTime

BaseMoves == /\ CanMove /\ moves' = moves + 1 /\ \E c \in BOOLEAN : gh' = [gh EXCEPT !.conflict = c]
             /\ UNCHANGED <<now, heads, seen, pre, preSeen, pcrashed, pending, proc, sess, rec, cdw, hold, holder, nholds,
                            crashes, notes, badPush, stops, ran>>

OtherPush == /\ CanMove /\ moves' = moves + 1 /\ \E c \in BOOLEAN : NewHead(c)
             /\ UNCHANGED <<now, heads, seen, pre, preSeen, pcrashed, pending, proc, sess, rec, cdw, hold, holder, nholds,
                            crashes, notes, badPush, stops, ran>>

----------------------------------------------------------------------------
\* The precheck. It runs only when neither pending.json nor a live run's processing.json exists.

Busy == pending.on \/ (proc.on /\ sess[proc.owner].pc # "idle")

\* The record gets a new run id or none: every session and worker that has the old one is out.
NoSessCur == [s \in Sessions |-> [sess[s] EXCEPT !.cur = FALSE]]
NoWorkerCur == [w \in Workers |-> [cdw[w] EXCEPT !.cur = FALSE]]

Running(w) == cdw[w].st \in {"check", "work"}

\* What becomes of a record whose worker stopped at a moved head, now that the new head is read. One without a conflict
\* has nothing left, unless an earlier worker was lost: the next one still has to take that one's push up the stack.
\* The code reads GitHub before it takes the lock and leaves a stop that is newer than that to the next precheck, so
\* this is one step with the read.
Reread(r) == IF ~Requeue \/ r.st # "moved" THEN r
             ELSE IF gh.conflict \/ r.lost > 0 THEN [r EXCEPT !.st = "queued"] ELSE NoRecord

PRead ==
    /\ pre = "idle" /\ ~Busy
    /\ LET fire    == gh.conflict /\ ~seen /\ MayWake(hold, now)
           ns      == IF gh.conflict THEN fire \/ seen ELSE FALSE
           evs     == (IF fire THEN {[k |-> "conflict", v |-> gh.head]} ELSE {})
                      \cup (IF hold # NoHold /\ ~Held(hold, now) THEN {[k |-> "expiry", v |-> hold]} ELSE {})
                      \cup (IF KeepUnrouted THEN proc.ev ELSE {})
           wake    == Reread(rec).st = "queued" /\ MayWake(hold, now)
       IN /\ heads' = gh.head /\ rec' = Reread(rec)
          /\ IF evs = {} /\ ~wake
             THEN seen' = ns /\ UNCHANGED <<pre, preSeen, pending>>
             ELSE /\ pending' = [on |-> TRUE, ev |-> evs]
                  /\ pre' = "wrote" /\ preSeen' = ns /\ UNCHANGED seen
    /\ ran' = TRUE /\ proc' = NoProc
    /\ UNCHANGED <<now, gh, moves, pcrashed, sess, cdw, hold, holder, nholds, crashes, notes, badPush, stops>>

PWriteSeen == pre = "wrote" /\ seen' = preSeen /\ pre' = "idle" /\ preSeen' = FALSE
              /\ UNCHANGED <<heads, now, gh, moves, pcrashed, pending, proc, sess, rec, cdw,
                             hold, holder, nholds, crashes, notes, badPush, stops, ran>>

PCrash == PrecheckCrash /\ ~pcrashed /\ pre = "wrote" /\ pre' = "idle" /\ preSeen' = FALSE /\ pcrashed' = TRUE
          /\ UNCHANGED <<now, gh, moves, heads, seen, pending, proc, sess, rec, cdw, hold,
                         holder, nholds, crashes, notes, badPush, stops, ran>>

\* Nobody is behind the record any more, or, in a slow run, it looks so.
Gone == IF rec.disp THEN \A w \in Workers : cdw[w].cur => (~Running(w) /\ (SlowRuns \/ cdw[w].st = "off"))
        ELSE SlowRuns \/ (/\ \A s \in Sessions : ~sess[s].cur
                          /\ \A w \in Workers : ~cdw[w].cur)

GiveUp ==
    /\ Reconcile /\ pre = "idle" /\ ~Busy /\ rec.st = "running" /\ Gone
    /\ rec' = IF rec.lost + 1 >= MaxLost THEN NoRecord
              ELSE [rec EXCEPT !.st = "queued", !.disp = FALSE, !.lost = @ + 1]
    /\ heads' = gh.head  \* the same precheck has read GitHub
    /\ sess' = NoSessCur /\ cdw' = NoWorkerCur
    /\ UNCHANGED <<now, gh, moves, seen, pre, preSeen, pcrashed, pending, proc, hold, holder, nholds, crashes, notes,
                   badPush, stops, ran>>

----------------------------------------------------------------------------
\* Agent sessions

\* What nobody reads any more (a field of a session, a worker, or the hold-taker, and preSeen) goes back to its initial
\* value, and a new worker takes the lowest free slot, so that TLC counts fewer states.
SetPc(s, pc) == sess' = [sess EXCEPT ![s] = IF pc = "idle" THEN IdleSess ELSE [@ EXCEPT !.pc = pc]]
AfterNext(s) == IF proc.on /\ proc.owner = s THEN "finish" ELSE "idle"

Claim(s) ==
    /\ sess[s].pc = "idle" /\ pending.on
    /\ proc' = [on |-> TRUE, owner |-> s, ev |-> pending.ev]
    /\ pending' = [on |-> FALSE, ev |-> {}]
    /\ sess' = [sess EXCEPT ![s].pc = "route", ![s].ev = pending.ev]
    /\ UNCHANGED <<now, gh, moves, heads, seen, pre, preSeen, pcrashed, rec, cdw, hold, holder,
                   nholds, crashes, notes, badPush, stops, ran>>

Route(s) ==
    /\ sess[s].pc = "route"
    /\ IF sess[s].ev = {}
       THEN SetPc(s, "next") /\ UNCHANGED <<rec, hold, notes, proc>>
       ELSE \E e \in sess[s].ev :
              /\ sess' = [sess EXCEPT ![s].ev = @ \ {e}] /\ proc' = [proc EXCEPT !.ev = @ \ {e}]
              /\ IF e.k = "conflict"
                 THEN /\ rec' = (IF rec.st = "none" THEN [NoRecord EXCEPT !.st = "queued"] ELSE rec)  \* running: a handoff to its worker
                      /\ UNCHANGED <<hold, notes>>
                 ELSE IF hold # NoHold /\ (RouteChecksUntil => hold = e.v)
                      THEN hold' = NoHold /\ notes' = [notes EXCEPT ![e.v] = @ + 1] /\ UNCHANGED rec
                      ELSE UNCHANGED <<rec, hold, notes>>
    /\ UNCHANGED <<now, gh, moves, heads, seen, pre, preSeen, pcrashed, pending, cdw, holder,
                   nholds, crashes, badPush, stops, ran>>

Next(s) ==
    /\ UseLock /\ sess[s].pc = "next"
    /\ IF rec.st = "queued" /\ MayWake(hold, now)
       THEN /\ rec' = [rec EXCEPT !.st = "running", !.disp = FALSE]
            /\ sess' = [sess EXCEPT ![s].pc = "start", ![s].exp = heads, ![s].cur = TRUE]
       ELSE UNCHANGED rec /\ SetPc(s, AfterNext(s))
    /\ UNCHANGED <<now, gh, moves, heads, seen, pre, preSeen, pcrashed, pending, proc, cdw, hold,
                   holder, nholds, crashes, notes, badPush, stops, ran>>

NextRead(s) ==
    /\ ~UseLock /\ sess[s].pc = "next"
    /\ sess' = [sess EXCEPT ![s].pc = "nextW", ![s].snap = (rec.st = "queued" /\ MayWake(hold, now)),
                            ![s].exp = heads]
    /\ UNCHANGED <<now, gh, moves, heads, seen, pre, preSeen, pcrashed, pending, proc, rec, cdw, hold,
                   holder, nholds, crashes, notes, badPush, stops, ran>>

NextWrite(s) ==
    /\ sess[s].pc = "nextW"
    /\ IF sess[s].snap
       THEN /\ rec' = [rec EXCEPT !.st = "running", !.disp = FALSE] /\ cdw' = NoWorkerCur
            /\ sess' = [NoSessCur EXCEPT ![s].pc = "start", ![s].cur = TRUE]
       ELSE UNCHANGED <<rec, cdw>> /\ SetPc(s, AfterNext(s))
    /\ UNCHANGED <<now, gh, moves, heads, seen, pre, preSeen, pcrashed, pending, proc, hold,
                   holder, nholds, crashes, notes, badPush, stops, ran>>

Start(s) ==
    /\ sess[s].pc = "start"
    /\ \E w \in Workers :
         /\ cdw[w].st = "off" /\ \A v \in Workers : v < w => cdw[v].st # "off"
         /\ cdw' = [cdw EXCEPT ![w] = [st |-> "new", by |-> s, expect |-> sess[s].exp, local |-> 0,
                                       moved |-> FALSE, cur |-> sess[s].cur]]
    /\ sess' = [sess EXCEPT ![s] = [@ EXCEPT !.pc = "next", !.exp = 0, !.cur = FALSE]]
    /\ UNCHANGED <<now, gh, moves, heads, seen, pre, preSeen, pcrashed, pending, proc, rec, hold,
                   holder, nholds, crashes, notes, badPush, stops, ran>>

Finish(s) ==
    /\ sess[s].pc = "finish"
    /\ proc' = NoProc
    /\ SetPc(s, "idle")
    /\ UNCHANGED <<now, gh, moves, heads, seen, pre, preSeen, pcrashed, pending, rec, cdw, hold,
                   holder, nholds, crashes, notes, badPush, stops, ran>>

\* The record after done --moved: the third stop in a row (MaxMoved) goes to the owner.
Stopped(r) == IF CapMoved /\ r.moved + 1 >= MaxMoved THEN NoRecord
              ELSE [r EXCEPT !.st = IF ReadFirst THEN "moved" ELSE "queued", !.disp = FALSE, !.moved = @ + 1]

Done(s) ==
    /\ sess[s].pc = "idle"
    /\ \E w \in Workers :
         /\ cdw[w].st = "reported" /\ cdw[w].by = s
         /\ IF cdw[w].cur \/ ~FenceDone
            THEN /\ rec' = IF cdw[w].moved THEN Stopped(rec) ELSE NoRecord
                 /\ stops' = IF cdw[w].moved THEN stops + 1 ELSE stops
                 /\ cdw' = [NoWorkerCur EXCEPT ![w] = IdleWorker]
            ELSE UNCHANGED <<rec, stops>> /\ cdw' = [cdw EXCEPT ![w] = IdleWorker]
    /\ SetPc(s, "next")
    /\ UNCHANGED <<now, gh, moves, heads, seen, pre, preSeen, pcrashed, pending, proc, hold, holder, nholds, crashes, notes,
                   badPush, ran>>

SessionCrash(s) ==
    /\ crashes < MaxCrashes /\ sess[s].pc # "idle"
    /\ crashes' = crashes + 1
    /\ sess' = [sess EXCEPT ![s] = IdleSess]
    /\ UNCHANGED <<now, gh, moves, heads, seen, pre, preSeen, pcrashed, pending, proc, rec, cdw, hold,
                   holder, nholds, notes, badPush, stops, ran>>

----------------------------------------------------------------------------
\* crazy-diamond's workers

\* A worker that reported: whether the head had moved under it is all that done still needs.
Reported(w, moved) == [IdleWorker EXCEPT !.st = "reported", !.by = cdw[w].by, !.moved = moved, !.cur = cdw[w].cur]

\* The start of a worker is only a promise until this step: a run id that is out means that another worker has the PR.
WorkerStarted(w) ==
    /\ cdw[w].st = "new"
    /\ cdw' = [cdw EXCEPT ![w] = IF Fence /\ ~cdw[w].cur THEN Reported(w, FALSE) ELSE [@ EXCEPT !.st = "check"]]
    /\ rec' = IF cdw[w].cur THEN [rec EXCEPT !.disp = TRUE] ELSE rec
    /\ UNCHANGED <<now, gh, moves, heads, seen, pre, preSeen, pcrashed, pending, proc, sess, hold,
                   holder, nholds, crashes, notes, badPush, stops, ran>>

WorkerCrash(w) ==
    /\ crashes < MaxCrashes /\ cdw[w].st # "off" /\ crashes' = crashes + 1 /\ cdw' = [cdw EXCEPT ![w] = IdleWorker]
    /\ UNCHANGED <<now, gh, moves, heads, seen, pre, preSeen, pcrashed, pending, proc, sess, rec, hold,
                   holder, nholds, notes, badPush, stops, ran>>

WorkerCheck(w) ==
    /\ cdw[w].st = "check"
    /\ cdw' = [cdw EXCEPT ![w] = IF ~StartCheck THEN [@ EXCEPT !.st = "work", !.local = gh.head]
                                 ELSE IF gh.head = @.expect THEN [@ EXCEPT !.st = "work", !.local = gh.head]
                                 ELSE Reported(w, TRUE)]
    /\ UNCHANGED <<now, gh, moves, heads, seen, pre, preSeen, pcrashed, pending, proc, sess, rec, hold,
                   holder, nholds, crashes, notes, badPush, stops, ran>>

WorkerPush(w) ==
    /\ cdw[w].st = "work"
    /\ IF gh.head = cdw[w].local
       THEN /\ NewHead(FALSE)
            /\ badPush' = (badPush \/ cdw[w].local # cdw[w].expect)
            /\ cdw' = [cdw EXCEPT ![w] = Reported(w, FALSE)]
       ELSE /\ cdw' = [cdw EXCEPT ![w] = IF RetryAfterReject THEN [@ EXCEPT !.local = gh.head]
                                         ELSE Reported(w, TRUE)]
            /\ UNCHANGED <<gh, badPush>>
    /\ UNCHANGED <<now, moves, heads, seen, pre, preSeen, pcrashed, pending, proc, sess, rec, hold, holder, nholds,
                   crashes, notes, stops, ran>>

WorkerSkip(w) ==
    /\ cdw[w].st = "work" /\ ~gh.conflict
    /\ cdw' = [cdw EXCEPT ![w] = Reported(w, FALSE)]
    /\ UNCHANGED <<now, gh, moves, heads, seen, pre, preSeen, pcrashed, pending, proc, sess, rec, hold,
                   holder, nholds, crashes, notes, badPush, stops, ran>>

----------------------------------------------------------------------------
\* The hold-taker: a person or another worker whose spec says "hold first, release when done".
\* It works only while the until it was given has not passed.

HoldResult(u) == IF RefuseBusyHold /\ rec.st = "running" THEN [st |-> "waiting", lease |-> 0, pend |-> 0]
                 ELSE [st |-> "working", lease |-> u, pend |-> 0]

CanHold == holder.st \in {"idle", "waiting", "working"} /\ nholds < MaxHolds /\ now + D <= MaxTime

Hold ==
    /\ UseLock /\ CanHold
    /\ nholds' = nholds + 1 /\ hold' = now + D /\ holder' = HoldResult(now + D)
    /\ UNCHANGED <<now, gh, moves, heads, seen, pre, preSeen, pcrashed, pending, proc, sess, rec, cdw,
                   crashes, notes, badPush, stops, ran>>

HoldWrite ==
    /\ ~UseLock /\ CanHold
    /\ nholds' = nholds + 1 /\ hold' = now + D /\ holder' = [st |-> "checking", lease |-> holder.lease, pend |-> now + D]
    /\ UNCHANGED <<now, gh, moves, heads, seen, pre, preSeen, pcrashed, pending, proc, sess, rec, cdw,
                   crashes, notes, badPush, stops, ran>>

HoldCheck ==
    /\ holder.st = "checking" /\ holder' = HoldResult(holder.pend)
    /\ UNCHANGED <<now, gh, moves, heads, seen, pre, preSeen, pcrashed, pending, proc, sess, rec, cdw,
                   hold, nholds, crashes, notes, badPush, stops, ran>>

HolderPush ==
    /\ holder.st = "working" /\ now < holder.lease /\ CanMove
    /\ moves' = moves + 1 /\ \E c \in BOOLEAN : NewHead(c)
    /\ UNCHANGED <<now, heads, seen, pre, preSeen, pcrashed, pending, proc, sess, rec, cdw, hold, holder, nholds, crashes,
                   notes, badPush, stops, ran>>

HolderRelease ==
    /\ holder.st = "working" /\ hold' = NoHold /\ holder' = [holder EXCEPT !.st = "done", !.lease = 0]
    /\ UNCHANGED <<now, gh, moves, heads, seen, pre, preSeen, pcrashed, pending, proc, sess, rec, cdw,
                   nholds, crashes, notes, badPush, stops, ran>>

HolderCrash ==
    /\ holder.st \in {"working", "waiting"} /\ holder' = [holder EXCEPT !.st = "crashed", !.lease = 0]
    /\ UNCHANGED <<now, gh, moves, heads, seen, pre, preSeen, pcrashed, pending, proc, sess, rec, cdw,
                   hold, nholds, crashes, notes, badPush, stops, ran>>

----------------------------------------------------------------------------

Progress ==
    \/ Tick \/ PRead \/ PWriteSeen \/ GiveUp
    \/ \E s \in Sessions : Claim(s) \/ Route(s) \/ Next(s) \/ NextRead(s) \/ NextWrite(s) \/ Start(s)
                           \/ Finish(s) \/ Done(s)
    \/ \E w \in Workers : WorkerStarted(w) \/ WorkerCheck(w) \/ WorkerPush(w)

NextStep ==
    \/ Progress
    \/ BaseMoves \/ OtherPush \/ PCrash
    \/ \E s \in Sessions : SessionCrash(s)
    \/ \E w \in Workers : WorkerSkip(w) \/ WorkerCrash(w)
    \/ Hold \/ HoldWrite \/ HoldCheck \/ HolderPush \/ HolderRelease \/ HolderCrash

Spec == Init /\ [][NextStep]_vars
        /\ WF_vars(Tick) /\ WF_vars(PRead) /\ WF_vars(PWriteSeen) /\ WF_vars(GiveUp) /\ WF_vars(HoldCheck)
        /\ \A s \in Sessions : WF_vars(Claim(s) \/ Route(s) \/ Next(s) \/ NextRead(s) \/ NextWrite(s) \/ Start(s)
                                       \/ Finish(s) \/ Done(s))
        /\ \A w \in Workers : WF_vars(WorkerStarted(w) \/ WorkerCheck(w) \/ WorkerPush(w))

----------------------------------------------------------------------------
\* Rules

TypeOK ==
    /\ now \in Times /\ rec.st \in {"none", "queued", "running", "moved"} /\ rec.lost < MaxLost /\ hold \in {NoHold} \cup Times
    /\ pending.ev \subseteq Events /\ proc.ev \subseteq Events

\* One crazy-diamond worker at most on the PR at any moment.
OneWorker == Cardinality({w \in Workers : Running(w)}) <= 1

\* No crazy-diamond worker runs while a hold-taker works under an until that has not passed.
NoOverlapWithHold == (holder.st = "working" /\ now < holder.lease) => \A w \in Workers : ~Running(w)

\* A worker pushes only onto the head commit the record gave it, never onto a later commit.
NoPushAfterMove == ~badPush

\* Each worker that stops at a moved head has met a push of its own: none starts on a head already known to be old.
\* The push can be one of crazy-diamond's own: a change routed right after a worker reported starts the next one on
\* the head from before that worker's push, since no precheck has read the PR in between.
OneStopPerPush == stops <= gh.head

\* The head cannot move under one PR's workers again and again without the owner hearing of it.
RetriesEnd == rec.moved < MaxMoved

\* The owner is told at most once that a hold expired.
OneNoticePerExpiry == \A u \in Times : notes[u] <= 1

\* A crashed hold-taker's hold leaves holds.json, and the owner is told.
HoldLeavesAndIsTold == holder.st = "crashed" ~> (hold = NoHold /\ \E u \in Times : notes[u] = 1)

\* A conflict that stays gets a worker (or a worker that saw someone else working and told the owner).
ConflictNotLeft == <>[](gh.conflict) => <>(\E w \in Workers : Running(w))

\* A conflict whose worker stopped at a moved head gets another worker, unless it is gone.
MovedIsDoneAgain == (rec.st = "moved" /\ gh.conflict) ~> (rec.st = "running" \/ ~gh.conflict)

\* A record does not say "running" forever once its worker or the session that started it is gone.
SlotComesBack == rec.st = "running" ~> rec.st # "running"

=============================================================================
