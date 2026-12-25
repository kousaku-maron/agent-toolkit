------------------------- MODULE BotNetworkDelivery -------------------------
(***************************************************************************)
(* How services/bot-network delivers requests, replies, and notices.       *)
(* Each action names the function in src/ that it copies.                  *)
(*                                                                         *)
(* The Durable Object runs each call and each sweep in one synchronous     *)
(* transaction, so each is one step here. A sweep handles many messages in *)
(* one step; here each message is a step of its own, which allows every    *)
(* order the code has and more. Time is a small counter.                   *)
(***************************************************************************)
EXTENDS Integers, FiniteSets

CONSTANTS
    Reqs,           \* the request keys, {1} or {1, 2}
    Lease, NudgeDelay, MaxNudges, Expiry, Purge, MaxAttempts, \* limits.ts, wake.ts
    Day, Retry,     \* DAY_MS and RETRY_MS, ledger.ts
    MaxTime,        \* the clock stops here
    LastSend,       \* no first send after this time
    MaxSends,       \* calls of send for one key
    MaxFaults,      \* webhook calls that fail or are cut off, and runs that die before they read
    MaxLostReads,   \* read answers that never reach the bot, or whose run dies at once
    MaxThrows,      \* sweeps of one message that throw
    MaxWait,        \* the longest wait that a receiver asks for with Retry-After
    OwnRuns,        \* TRUE: a bot also reads when nothing woke it, as often as it likes
    Prompt,         \* TRUE: cron, webhooks, and runs finish before the clock moves
    \* Rules of the code. Each FALSE (or "none") removes one.
    KeyCheck,       \* send, and the index request_once
    ReplyCheck,     \* reply, and the index reply_once
    ExpiryCheck,    \* reply: "clock", "stored" (the state column only), or "none"
    ExpiryTells,    \* expire
    CronEndsLease,  \* READABLE: a lease that has ended waits for the sweep
    Caps,           \* mostDeliveries
    NudgesEnd,      \* nudgeUntil in onDue
    Receipts,       \* readInbox lends a reply until confirm. FALSE: it is read as soon as it is handed out
    ThrowKeepsOpen  \* attempt puts the message off. FALSE: it closes the message

VARIABLES
    now, msg,
    wst, att, wdue, \* bots.wake_state, bots.wake_attempts, bots.wake_due_at when the receiver asked to wait, else 0
    call,           \* the webhook call under way
    run, rcpt,      \* the bot has a run that will call read, and the receipt of its last read
    faults, lost, throws,
    sends, rows, nrep, handed, seen, late \* what happened, for the rules below

vars == <<now, msg, wst, att, wdue, call, run, rcpt, faults, lost, throws, sends, rows, nrep, handed, seen, late>>

Bots == {"a", "b"}
From(r) == IF r = 1 THEN "a" ELSE "b"
To(r) == IF r = 1 THEN "b" ELSE "a"
Kinds == {"req", "reply", "no_answer", "expired"}
Ids == Reqs \X Kinds
Rcpt(m) == IF m[2] = "req" THEN To(m[1]) ELSE From(m[1])
Never == MaxTime + 100
Absent == [st |-> "none", due |-> Never, nud |-> 0, del |-> 0, end |-> Never]
Open(m) == msg[m].st \in {"unread", "leased"}
Req(r) == msg[<<r, "req">>]
Min(x, y) == IF x < y THEN x ELSE y
Max(x, y) == IF x > y THEN x ELSE y

\* READABLE. `end` is expires_at of an open request, else purge_at.
Readable(m) ==
    /\ msg[m].st = "unread" \/ (~CronEndsLease /\ msg[m].st = "leased" /\ msg[m].due <= now)
    /\ m[2] = "req" => msg[m].end > now
HasUnread(b) == \E m \in Ids : Rcpt(m) = b /\ Readable(m)
\* stateAt
RanOut(r) == Open(<<r, "req">>) /\ Req(r).end <= now

New(end) == [st |-> "unread", due |-> now + NudgeDelay, nud |-> 0, del |-> 0, end |-> end]
\* mostDeliveries
Most(m) == IF m[2] = "req" THEN 1 + MaxNudges ELSE 2
\* nudgeUntil in onDue. The end of an open message is Expiry or Purge after its created_at.
NudgeUntil(m) == msg[m].end - (IF m[2] = "req" THEN Expiry ELSE Purge) + (1 + MaxNudges) * (NudgeDelay + Lease)
\* The order in which the relay writes the messages for one sender, as seq. TwoCrossed has two senders.
Rank(m) == CASE m[2] = "no_answer" -> 1 [] m[2] = "expired" -> 2 [] OTHER -> 3
\* A newer unread message stands in for one that was never handed out.
StoodInFor(m) == msg[m].del = 0 /\ \E n \in Ids : n[2] # "req" /\ Rcpt(n) = Rcpt(m) /\ msg[n].st = "unread" /\ Rank(n) > Rank(m)

\* requestWake: a waiting wake covers this one, a call under way does not.
Wake(b) ==
    IF wst[b] = "waiting" THEN UNCHANGED <<wst, att, wdue>>
    ELSE wst' = [wst EXCEPT ![b] = "waiting"] /\ att' = [att EXCEPT ![b] = 0] /\ UNCHANGED wdue

Init ==
    /\ now = 0
    /\ msg = [m \in Ids |-> Absent]
    /\ wst = [b \in Bots |-> "none"] /\ att = [b \in Bots |-> 0] /\ wdue = [b \in Bots |-> 0]
    /\ call = [b \in Bots |-> "none"] /\ run = [b \in Bots |-> FALSE] /\ rcpt = [b \in Bots |-> {}]
    /\ faults = 0 /\ lost = 0 /\ throws = 0
    /\ sends = [r \in Reqs |-> 0] /\ rows = [r \in Reqs |-> 0]
    /\ nrep = [r \in Reqs |-> 0] /\ handed = [r \in Reqs |-> FALSE]
    /\ seen = [r \in Reqs |-> {}] /\ late = FALSE

\* send. A second call is a retry by a sender that did not get the first answer.
Send(r) ==
    /\ sends[r] < MaxSends
    /\ sends[r] = 0 => now <= LastSend
    /\ sends' = [sends EXCEPT ![r] = @ + 1]
    /\ IF rows[r] > 0 /\ KeyCheck
       THEN UNCHANGED <<msg, rows, wst, att, wdue>>
       ELSE /\ msg' = [msg EXCEPT ![<<r, "req">>] = New(now + Expiry)]
            /\ rows' = [rows EXCEPT ![r] = @ + 1]
            /\ Wake(To(r))
    /\ UNCHANGED <<now, call, run, faults, lost, throws, nrep, handed, seen, late, rcpt>>

\* readInbox: confirm, then hand out. When the answer is lost, the relay has still written its marks.
Read(b, arrives) ==
    LET got == {m \in Ids \ rcpt[b] : Rcpt(m) = b /\ Readable(m)} IN
    /\ run[b] /\ (got # {} \/ (arrives /\ rcpt[b] # {}))
    /\ arrives \/ lost < MaxLostReads
    /\ lost' = IF arrives THEN lost ELSE lost + 1
    /\ msg' = [m \in Ids |->
                 IF m \in rcpt[b] /\ Open(m) THEN [msg[m] EXCEPT !.st = "read", !.due = Never]
                 ELSE IF m \notin got THEN msg[m]
                 ELSE IF m[2] = "req" \/ Receipts
                      THEN [msg[m] EXCEPT !.st = "leased", !.del = @ + 1,
                                          !.due = IF m[2] = "req" THEN Min(now + Lease, msg[m].end) ELSE now + Lease]
                      ELSE [msg[m] EXCEPT !.st = "read", !.del = @ + 1, !.due = Never]]
    /\ IF arrives
       THEN /\ handed' = [r \in Reqs |-> handed[r] \/ <<r, "req">> \in got]
            /\ seen' = [r \in Reqs |-> seen[r] \cup {k \in Kinds \ {"req"} : <<r, k>> \in got}]
            /\ rcpt' = [rcpt EXCEPT ![b] = IF Receipts THEN {m \in got : m[2] # "req"} ELSE {}]
            /\ run' = run
       ELSE run' = [run EXCEPT ![b] = FALSE] /\ rcpt' = [rcpt EXCEPT ![b] = {}] /\ UNCHANGED <<handed, seen>>
    /\ UNCHANGED <<now, wst, att, wdue, call, faults, throws, sends, rows, nrep, late>>

\* The bot reads until nothing is left. It may end without answering a request, and without giving its last receipt.
EndRun(b) ==
    /\ run[b] /\ ~HasUnread(b)
    /\ run' = [run EXCEPT ![b] = FALSE] /\ rcpt' = [rcpt EXCEPT ![b] = {}]
    /\ UNCHANGED <<now, msg, wst, att, wdue, call, faults, lost, throws, sends, rows, nrep, handed, seen, late>>

\* A bot that its owner or a schedule started looks whether something waits.
OwnRun(b) ==
    /\ OwnRuns /\ ~run[b] /\ HasUnread(b)
    /\ run' = [run EXCEPT ![b] = TRUE]
    /\ UNCHANGED <<now, msg, wst, att, wdue, call, rcpt, faults, lost, throws, sends, rows, nrep, handed, seen, late>>

\* reply. Any run that ever got the request may answer, at any time, and again.
Reply(r) ==
    /\ handed[r]
    /\ nrep[r] < 2
    /\ ReplyCheck => nrep[r] = 0
    /\ CASE ExpiryCheck = "clock" -> Req(r).st # "expired" /\ ~RanOut(r)
         [] ExpiryCheck = "stored" -> Req(r).st # "expired"
         [] OTHER -> TRUE
    /\ late' = (late \/ RanOut(r) \/ Req(r).st = "expired")
    /\ nrep' = [nrep EXCEPT ![r] = @ + 1]
    /\ msg' = [msg EXCEPT ![<<r, "reply">>] = New(now + Purge),
                          ![<<r, "req">>] = [@ EXCEPT !.st = "answered", !.due = Never, !.end = Never]]
    /\ Wake(From(r))
    /\ UNCHANGED <<now, call, run, faults, lost, throws, sends, rows, handed, seen, rcpt>>

\* expire. A request that a run could not close, and put off, waits for its due_at.
CanExpire(r) == RanOut(r) /\ Req(r).due \notin (now + 1)..(now + Retry)
SweepExpire(r) ==
    /\ CanExpire(r)
    /\ LET closed == [msg EXCEPT ![<<r, "req">>] = [@ EXCEPT !.st = "expired", !.due = Never, !.end = Never]]
       IN IF ExpiryTells
          THEN msg' = [closed EXCEPT ![<<r, "expired">>] = New(now + Purge)] /\ Wake(From(r))
          ELSE msg' = closed /\ UNCHANGED <<wst, att, wdue>>
    /\ UNCHANGED <<now, call, run, rcpt, faults, lost, throws, sends, rows, nrep, handed, seen, late>>

\* onDue
Due(m) == Open(m) /\ msg[m].due <= now /\ (m[2] = "req" => msg[m].end > now)
SweepDue(m) ==
    LET req == m[2] = "req"
        waits == IF wst[Rcpt(m)] = "waiting" THEN Max(now, wdue[Rcpt(m)]) ELSE now
        free == waits > now + NudgeDelay
        spent == Caps /\ msg[m].del >= Most(m)
        until == IF NudgesEnd THEN NudgeUntil(m) ELSE Never
        next == Min(waits + NudgeDelay, Min(until, IF req THEN msg[m].end ELSE Never))
    IN
    /\ Due(m)
    /\ IF spent /\ ~req
       THEN msg' = [msg EXCEPT ![m] = [@ EXCEPT !.st = "read", !.due = Never]] /\ UNCHANGED <<wst, att, wdue>>
       ELSE IF ~spent /\ now < until /\ (free \/ msg[m].nud < MaxNudges)
       THEN /\ msg' = [msg EXCEPT ![m] = [@ EXCEPT !.st = "unread", !.nud = IF free THEN @ ELSE @ + 1, !.due = next]]
            /\ Wake(Rcpt(m))
       ELSE IF ~req
       THEN /\ msg' = [msg EXCEPT ![m] = [@ EXCEPT !.st = "unread", !.due = IF StoodInFor(m) THEN Never ELSE now + Day]]
            /\ IF StoodInFor(m) THEN UNCHANGED <<wst, att, wdue>> ELSE Wake(Rcpt(m))
       ELSE LET quiet == [msg EXCEPT ![m] = [@ EXCEPT !.st = IF spent THEN "leased" ELSE "unread", !.due = Never]]
                n == <<m[1], "no_answer">>
            IN IF msg[n].st = "none"
               THEN msg' = [quiet EXCEPT ![n] = New(now + Purge)] /\ Wake(From(m[1]))
               ELSE msg' = quiet /\ UNCHANGED <<wst, att, wdue>>
    /\ UNCHANGED <<now, call, run, rcpt, faults, lost, throws, sends, rows, nrep, handed, seen, late>>

\* attempt: the work on a message threw and was undone. The message waits for a later run.
SweepThrows(m) ==
    /\ (m[2] = "req" /\ CanExpire(m[1])) \/ Due(m)
    /\ throws < MaxThrows
    /\ throws' = throws + 1
    /\ msg' = [msg EXCEPT ![m] =
                 IF ThrowKeepsOpen
                 THEN [@ EXCEPT !.due = IF m[2] = "req" /\ msg[m].end > now THEN Min(now + Retry, msg[m].end) ELSE now + Retry]
                 ELSE [@ EXCEPT !.due = Never, !.st = IF m[2] = "req" THEN "expired" ELSE @]]
    /\ UNCHANGED <<now, wst, att, wdue, call, run, rcpt, faults, lost, sends, rows, nrep, handed, seen, late>>

\* The deletion of texts in sweep. For a request it changes nothing the rules look at.
PurgeDue(m) == m[2] # "req" /\ Open(m) /\ msg[m].end <= now
SweepPurge(m) ==
    /\ PurgeDue(m)
    /\ msg' = [msg EXCEPT ![m] = [@ EXCEPT !.st = "expired", !.due = Never]]
    /\ UNCHANGED <<now, wst, att, call, run, faults, lost, throws, sends, rows, nrep, handed, seen, late, wdue, rcpt>>

\* claimWake, without the hourly limit
CanClaim(b) == wst[b] = "waiting" /\ call[b] = "none" /\ wdue[b] <= now
Claim(b) ==
    /\ CanClaim(b)
    /\ wdue' = [wdue EXCEPT ![b] = 0]
    /\ IF ~HasUnread(b) \/ att[b] >= MaxAttempts
       THEN wst' = [wst EXCEPT ![b] = "none"] /\ att' = [att EXCEPT ![b] = 0] /\ UNCHANGED call
       ELSE /\ wst' = [wst EXCEPT ![b] = "calling"] /\ att' = [att EXCEPT ![b] = @ + 1]
            /\ call' = [call EXCEPT ![b] = "out"]
    /\ UNCHANGED <<now, msg, run, faults, lost, throws, sends, rows, nrep, handed, seen, late, rcpt>>

\* The webhook starts a run; its 200 comes back in a later step, so the run can read in between.
CallLands(b) ==
    /\ call[b] = "out"
    /\ call' = [call EXCEPT ![b] = "landed"] /\ run' = [run EXCEPT ![b] = TRUE]
    /\ UNCHANGED <<now, msg, wst, att, faults, lost, throws, sends, rows, nrep, handed, seen, late, wdue, rcpt>>

\* recordWake. "accepted" ends the wake unless a newer one took its place.
CallAccepted(b) ==
    /\ call[b] = "landed"
    /\ call' = [call EXCEPT ![b] = "none"]
    /\ IF wst[b] = "calling"
       THEN wst' = [wst EXCEPT ![b] = "none"] /\ att' = [att EXCEPT ![b] = 0]
       ELSE UNCHANGED <<wst, att>>
    /\ UNCHANGED <<now, msg, run, faults, lost, throws, sends, rows, nrep, handed, seen, late, wdue, rcpt>>

\* A failed call, or one that a relay restart cuts off, before or after it landed. Both are tried again, a failed
\* call at the time its receiver asked for. A newer wake that has taken the place of this one does not wait.
CallFails(b) ==
    /\ call[b] # "none" /\ faults < MaxFaults
    /\ faults' = faults + 1
    /\ call' = [call EXCEPT ![b] = "none"]
    /\ wst' = [wst EXCEPT ![b] = "waiting"]
    /\ \E w \in 0..(IF wst[b] = "calling" /\ att[b] < MaxAttempts THEN MaxWait ELSE 0) :
          wdue' = [wdue EXCEPT ![b] = IF w = 0 THEN 0 ELSE now + w]
    /\ UNCHANGED <<now, msg, att, run, rcpt, lost, throws, sends, rows, nrep, handed, seen, late>>

\* A run that the webhook started dies before it reads anything.
RunDies(b) ==
    /\ run[b] /\ faults < MaxFaults
    /\ faults' = faults + 1
    /\ run' = [run EXCEPT ![b] = FALSE] /\ rcpt' = [rcpt EXCEPT ![b] = {}]
    /\ UNCHANGED <<now, msg, wst, att, call, lost, throws, sends, rows, nrep, handed, seen, late, wdue>>

Busy == \/ \E r \in Reqs : CanExpire(r)
        \/ \E m \in Ids : Due(m) \/ PurgeDue(m)
        \/ \E b \in Bots : CanClaim(b) \/ call[b] # "none" \/ run[b]
Tick ==
    /\ now < MaxTime /\ (Prompt => ~Busy)
    /\ now' = now + 1
    /\ UNCHANGED <<msg, wst, att, call, run, faults, lost, throws, sends, rows, nrep, handed, seen, late, wdue, rcpt>>

\* The clock's end is the end of the model, not a deadlock.
Stop == now = MaxTime /\ UNCHANGED vars

Next ==
    \/ Tick \/ Stop
    \/ \E r \in Reqs : Send(r) \/ Reply(r) \/ SweepExpire(r)
    \/ \E m \in Ids : SweepDue(m) \/ SweepPurge(m) \/ SweepThrows(m)
    \/ \E b \in Bots : \/ Read(b, TRUE) \/ Read(b, FALSE) \/ EndRun(b)
                       \/ Claim(b) \/ CallLands(b) \/ CallAccepted(b) \/ CallFails(b)
                       \/ RunDies(b) \/ OwnRun(b)

\* The clock, cron, webhooks, and a started run go on. Sending, answering, and faults never have to happen.
Fair ==
    /\ WF_vars(Tick)
    /\ \A r \in Reqs : WF_vars(SweepExpire(r))
    /\ \A m \in Ids : WF_vars(SweepDue(m)) /\ WF_vars(SweepPurge(m))
    /\ \A b \in Bots : /\ WF_vars(Read(b, TRUE)) /\ WF_vars(EndRun(b)) /\ WF_vars(Claim(b))
                       /\ WF_vars(CallLands(b)) /\ WF_vars(CallAccepted(b))
Spec == Init /\ [][Next]_vars /\ Fair

-----------------------------------------------------------------------------
TypeOK ==
    /\ now \in 0..MaxTime
    /\ \A m \in Ids : msg[m].st \in {"none", "unread", "leased", "answered", "read", "expired"}
    /\ \A b \in Bots : wst[b] \in {"none", "waiting", "calling"} /\ att[b] \in 0..MaxAttempts
                       /\ call[b] \in {"none", "out", "landed"}

\* A retried send makes no second request.
OneRequest == \A r \in Reqs : rows[r] <= 1
\* A request never gets two replies.
OneReply == \A r \in Reqs : nrep[r] <= 1
\* A request is never both answered and expired.
NotBoth == \A r \in Reqs : ~(nrep[r] > 0 /\ msg[<<r, "expired">>].st # "none")
\* No answer is taken once the request has run out, also before cron has written that down.
NoLateAnswer == ~late
\* The relay never closes a request without a reply or an expired notice for its sender.
ClosedIsTold == \A r \in Reqs :
    /\ Req(r).st = "answered" => msg[<<r, "reply">>].st # "none"
    /\ Req(r).st = "expired" => msg[<<r, "expired">>].st # "none"

\* No message is handed out more often than mostDeliveries allows.
HandedAtMost == \A m \in Ids : msg[m].del <= Most(m)
\* The sender of a request that stays open hears of no answer by NudgeUntil, or at the end of a lease that began before it.
ToldInTime == \A r \in Reqs :
    Prompt /\ Open(<<r, "req">>) /\ now > NudgeUntil(<<r, "req">>) + Lease => msg[<<r, "no_answer">>].st # "none"

\* Every request ends, answered or expired.
RequestEnds == \A r \in Reqs : rows[r] > 0 ~> Req(r).st \in {"answered", "expired"}
\* The sender's bot in fact receives how each request ended.
SenderLearns == \A r \in Reqs : rows[r] > 0 ~> seen[r] \cap {"reply", "expired"} # {}
=============================================================================
