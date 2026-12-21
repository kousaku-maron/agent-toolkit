---------------------------- MODULE HarvestStatus ----------------------------
(***************************************************************************)
(* How harvest's status writes interleave with people, GitHub, the owner's *)
(* late answers, crashes, and a second run. One ticket.                    *)
(*                                                                         *)
(* Code map (orca/automations/harvest/scripts/):                           *)
(*   Start          precheck.main takes precheck.lock; precheck.run reads  *)
(*                  seen.json                                              *)
(*   LoadFiles      precheck.run: read decisions.json and observed.json    *)
(*   ReadNotion     precheck.run takes read_at (stamp), then               *)
(*                  precheck.list_tickets: the scope view (status)         *)
(*   ReadGitHub     precheck.read_universe, then the pure part of the run, *)
(*                  with the version history read once (History,           *)
(*                  notion_adapter.history): model.detect, settle          *)
(*                  (model.changes_since, uncertain), undone, plan_fixes,  *)
(*                  model.fix_cause (with ignored_setters), model.fix_mode *)
(*   Journal        precheck.journal_to: the pending write, beside the     *)
(*                  writes and statuses, into observed.json                *)
(*   ReRead         notion_adapter.set_status: read the page again         *)
(*   Write, WriteFails, WriteUnsure  notion_adapter.set_status:            *)
(*                  notion-update-page, as the owner: the version history  *)
(*                  names the owner. A deferred write, or one that fails   *)
(*                  with a kind in harvest.NOTHING_WRITTEN, leaves pending *)
(*                  (journal_to); any other failure may have landed        *)
(*   ReReadAndWrite ReRead and Write as one step, when Gap is FALSE        *)
(*   DropGone       precheck.run: before pending.json, seen.json without   *)
(*                  the drifts the run found gone or new                   *)
(*   CommitPending  precheck.run: write pending.json when there are events,*)
(*                  with the after_write hook_due of the run's own write   *)
(*                  (precheck.after_write_events)                          *)
(*   CommitSeen     precheck.save: write seen.json first                   *)
(*   CommitObserved precheck.save: then observed.json (next_statuses; a    *)
(*                  write's record is at the time apply_fixes saw it end)  *)
(*   Crash          the run dies before a step in CrashAt (300 s timeout)  *)
(*   PersonSetsStatus, PersonEditsProperty   a person edits the ticket;    *)
(*                  a person in Ignored is one ignored_setters names. A    *)
(*                  hook's skill edits the ticket as the owner and never   *)
(*                  its status: PersonEditsProperty("owner")               *)
(*   GitHubMoves    the linked PR lands                                    *)
(*   OwnerAnswers   ledger.py fix|keep <key>, any time after the ask       *)
(*   OwnerSetsAction  the owner sets actions.status_mismatch in the config *)
(*                  to ignore, or back to one that reports it              *)
(***************************************************************************)
EXTENDS Naturals, FiniteSets, Sequences

CONSTANTS
    Runs,             \* {1}: one run. {1, 2}: two runs started together
    Gap,              \* TRUE: an edit can land between ReRead and Write
    MaxCrashes,       \* how many times a run may die
    CrashAt,          \* the steps a run may die before (a set of pc values)
    MaxStatusEdits,   \* status edits by people
    MaxPropEdits,     \* edits by people to a property other than the status
    HistoryFails,     \* TRUE: a run may find the version history unreadable
    UnsureWrites,     \* TRUE: set_status may fail in a way that says nothing of the write (WriteUnsure)
    Ignored,          \* {}: no ignored_setters. {"ignored"}: one person every entry matches
    StatusSetters,    \* the people who may set the status
    OncePerPerson,    \* TRUE: each of them sets it at most once
    PropEditors,      \* the people who may edit another property
    ModeGithubMoved,  \* fix_status.github_moved: "auto" | "ask"
    ModeOwnerChanged, \* fix_status.owner_changed
    ModeOtherChanged, \* fix_status.other_changed
    ActionFlips       \* how many times the owner may switch actions.status_mismatch between reported and ignore

People   == {"owner", "other"} \cup Ignored
Statuses == {"InReview", "Done", "Blocked"}
Gh       == {"open", "landed"}
\* status_map: open_pr allows In review and sets it; landed allows Done and sets it.
\* Blocked is a status a person parks a ticket in; no state allows it.
Allowed(g) == IF g = "open" THEN {"InReview"} ELSE {"Done"}
SetTo(g)   == IF g = "open" THEN "InReview" ELSE "Done"
\* model.detect: status_mismatch:<ticket>:<state>:<status>
Keys   == {k \in Gh \X Statuses : k[2] \notin Allowed(k[1])}
NoKey  == <<"-", "-">>
KeyOf(g, s) == IF s \in Allowed(g) THEN NoKey ELSE <<g, s>>
\* the version history reads a run may get: readable, or unreadable when HistoryFails
HistoryOk == IF HistoryFails THEN {TRUE, FALSE} ELSE {TRUE}
Causes == {"github_moved", "owner_changed", "other_changed", "ignored_setter", "unknown"}
\* model.fix_mode: an unknown cause asks; an ignored setter is ignore: no write
\* and no event
Mode(c) == CASE c = "github_moved"   -> ModeGithubMoved
             [] c = "owner_changed"  -> ModeOwnerChanged
             [] c = "other_changed"  -> ModeOtherChanged
             [] c = "ignored_setter" -> "ignore"
             [] c = "unknown"        -> "ask"
CauseOf(p) == IF p = "owner" THEN "owner_changed" ELSE IF p \in Ignored THEN "ignored_setter" ELSE "other_changed"
PersonCauses == {"owner_changed", "other_changed", "ignored_setter"}

\* The version history: one entry per property edit, oldest first, with who
\* Notion names (harvest writes as the owner) and the status after it. A run
\* reads it from a time, here the number of entries then.
Entry(w, s) == [who |-> w, s |-> s]
StatusAt(h, n) == IF n = 0 THEN "InReview" ELSE h[n].s
Editors(h, from) == {h[i].who : i \in {j \in 1..Len(h) : j > from}}
\* model.changes_since: the status the ticket ended with, or "none" when it
\* ended as it began
EndStatus(h, from) == IF StatusAt(h, Len(h)) = StatusAt(h, from) THEN "none" ELSE StatusAt(h, Len(h))

\* model.fix_cause. An uncertain status record (settle) or an unreadable history
\* gives unknown. Otherwise the status must show as changed in the history since
\* the record's time, and everyone who edited since must be one side: all
\* ignored setters, else none of them and then all the owner or none the owner.
FixCause(s, prev, prevAt, uncertain, ok, h) ==
    IF uncertain THEN "unknown"
    ELSE IF s = prev THEN "github_moved"
    ELSE IF ~ok \/ EndStatus(h, prevAt) # s \/ Editors(h, prevAt) = {} THEN "unknown"
    ELSE IF Editors(h, prevAt) \subseteq Ignored THEN "ignored_setter"
    ELSE IF Editors(h, prevAt) \cap Ignored # {} THEN "unknown"
    ELSE IF Editors(h, prevAt) = {"owner"} THEN "owner_changed"
    ELSE IF "owner" \notin Editors(h, prevAt) THEN "other_changed"
    ELSE "unknown"

VARIABLES
    status, hist, gh,            \* Notion (hist: the version history) and GitHub
    seen, seenOcc, nextOcc,      \* seen.json drifts: cause, and occurrence
    seenIgn,                     \* seen.json drifts recorded under action ignore
    act, flips,                  \* the config's actions.status_mismatch: "report" | "ignore"
    obsStatus, obsStatusAt,      \* observed.json statuses: the status and its `at`
    obsWrites, obsPending, obsAt, \* observed.json writes, its pending writes, and each one's `at`
    fixes, fixesOcc, asked,      \* decisions.json fixes, and the occurrence each answered; open asks
    pc, r,                       \* each run's step and what it holds in memory
    crashes, statusEdits, propEdits,
    setBy,                       \* the people who set the status, when OncePerPerson
    \* ghosts: the truth the code cannot see
    ver, setter, ackVer, ackStatus, harvestVer, askVer, ansVer, lastWriteKey, toldKey,
    byPerson,                    \* the drift a person's status edit made, while GitHub has not moved since
    ansLatest,                   \* the drifts whose answer is to their latest ask
    unannounced, announced,      \* drifts whose latest write landed: not yet, or already, told to after_write
    overwroteFresh, staleAnswer, doubleWrite, selfAsPerson, wrongPerson, silencedOther,
    noticeWithoutWrite, doubleNotice

notion  == <<status, hist, gh>>
files   == <<seen, seenOcc, nextOcc, seenIgn, obsStatus, obsStatusAt, obsWrites, obsPending, obsAt, fixes, fixesOcc, asked>>
notices == <<unannounced, announced, noticeWithoutWrite, doubleNotice>>
ghosts  == <<ver, setter, ackVer, ackStatus, harvestVer, askVer, ansVer, lastWriteKey, toldKey, byPerson, ansLatest,
             overwroteFresh, staleAnswer, doubleWrite, selfAsPerson, wrongPerson, silencedOther, notices>>
config  == <<act, flips>>
vars    == <<notion, files, config, pc, r, crashes, statusEdits, propEdits, setBy, ghosts>>

Blank == [seen |-> [k \in Keys |-> "-"], seenOcc |-> [k \in Keys |-> 0], seenIgn |-> [k \in Keys |-> FALSE],
          act |-> "report",
          fixes |-> [k \in Keys |-> "-"], fixesOcc |-> [k \in Keys |-> 0],
          obsStatus |-> "InReview", obsStatusAt |-> 0, obsWrites |-> [k \in Keys |-> "-"],
          obsPending |-> {}, obsAt |-> [k \in Keys |-> 0], n |-> 0,
          s |-> "InReview", g |-> "open", ver |-> 0, setter |-> "init", byPerson |-> NoKey,
          key |-> NoKey, cause |-> "github_moved", new |-> FALSE, inSeen |-> FALSE, occ |-> 0,
          byAnswer |-> FALSE, event |-> "none", result |-> "none", wroteK |-> "-"]

Init ==
    /\ status = "InReview" /\ hist = << >> /\ gh = "open"
    /\ seen = [k \in Keys |-> "-"] /\ seenOcc = [k \in Keys |-> 0] /\ nextOcc = 1
    /\ seenIgn = [k \in Keys |-> FALSE] /\ act = "report" /\ flips = 0
    /\ obsStatus = "InReview" /\ obsStatusAt = 0
    /\ obsWrites = [k \in Keys |-> "-"] /\ obsPending = {} /\ obsAt = [k \in Keys |-> 0]
    /\ fixes = [k \in Keys |-> "-"] /\ fixesOcc = [k \in Keys |-> 0]
    /\ asked = {}
    /\ pc = [i \in Runs |-> "idle"]
    /\ r = [i \in Runs |-> Blank]
    /\ crashes = 0 /\ statusEdits = 0 /\ propEdits = 0 /\ setBy = {}
    /\ ver = 0 /\ setter = "init" /\ ackVer = 0 /\ ackStatus = "InReview" /\ harvestVer = 0
    /\ askVer = [k \in Keys |-> 0] /\ ansVer = [k \in Keys |-> 0]
    /\ lastWriteKey = NoKey /\ toldKey = NoKey /\ byPerson = NoKey /\ ansLatest = {}
    /\ overwroteFresh = FALSE /\ staleAnswer = FALSE /\ doubleWrite = FALSE
    /\ selfAsPerson = FALSE /\ wrongPerson = FALSE /\ silencedOther = FALSE
    /\ unannounced = {} /\ announced = {} /\ noticeWithoutWrite = FALSE /\ doubleNotice = FALSE

CurKey == KeyOf(gh, status)
Drift  == CurKey # NoKey

------------------------------------------------------------------------------
\* The other actors

PersonSetsStatus(p, s) ==
    /\ statusEdits < MaxStatusEdits /\ s # status /\ p \notin setBy
    \* stays empty unless OncePerPerson, so it adds no state to the other configs
    /\ setBy' = IF OncePerPerson THEN setBy \cup {p} ELSE setBy
    /\ status' = s /\ hist' = Append(hist, Entry(p, s))
    /\ statusEdits' = statusEdits + 1
    /\ ver' = ver + 1 /\ setter' = p
    /\ lastWriteKey' = NoKey
    \* a status set back where harvest last saw it, with no write of harvest's in between, is not a fresh edit
    /\ byPerson' = IF s # ackStatus \/ harvestVer > ackVer THEN KeyOf(gh, s) ELSE NoKey
    /\ UNCHANGED <<gh, files, config, pc, r, crashes, propEdits, ackVer, ackStatus, harvestVer, askVer, ansVer, toldKey,
                   ansLatest, overwroteFresh, staleAnswer, doubleWrite, selfAsPerson, wrongPerson, silencedOther, notices>>

\* an edit of another property (such as the title) is in the version history;
\* an edit of the body is not, so it changes nothing harvest reads
PersonEditsProperty(p) ==
    /\ propEdits < MaxPropEdits
    /\ hist' = Append(hist, Entry(p, status)) /\ propEdits' = propEdits + 1
    /\ UNCHANGED <<status, gh, files, config, pc, r, crashes, statusEdits, setBy, ghosts>>

GitHubMoves ==
    /\ gh = "open" /\ gh' = "landed"
    /\ lastWriteKey' = NoKey /\ byPerson' = NoKey
    /\ UNCHANGED <<status, hist, files, config, pc, r, crashes, statusEdits, propEdits,
                   ver, setter, ackVer, ackStatus, harvestVer, askVer, ansVer, toldKey, ansLatest,
                   overwroteFresh, staleAnswer, doubleWrite, selfAsPerson, wrongPerson, silencedOther, setBy, notices>>

\* ledger.answer_fix refuses a key that seen.json does not mark asked (precheck
\* marks a drift's fix context asked when its ask event goes out; a drift
\* recorded under action ignore has no such mark) or no longer holds, and
\* records the occurrence of that drift
OwnerAnswers(k, a) ==
    /\ k \in asked /\ seen[k] # "-" /\ ~seenIgn[k]
    /\ fixes' = [fixes EXCEPT ![k] = a]
    /\ fixesOcc' = [fixesOcc EXCEPT ![k] = seenOcc[k]]
    /\ asked' = asked \ {k}
    /\ ansVer' = [ansVer EXCEPT ![k] = askVer[k]]
    /\ ansLatest' = ansLatest \cup {k}
    /\ UNCHANGED <<notion, seen, seenOcc, nextOcc, seenIgn, obsStatus, obsStatusAt, obsWrites, obsPending, obsAt,
                   config, pc, r, crashes, statusEdits, propEdits, ver, setter, ackVer, ackStatus, harvestVer, askVer,
                   lastWriteKey, toldKey, byPerson,
                   overwroteFresh, staleAnswer, doubleWrite, selfAsPerson, wrongPerson, silencedOther, setBy, notices>>

\* the owner edits config/automations/harvest.yaml; a run reads it when it starts
OwnerSetsAction ==
    /\ flips < ActionFlips
    /\ act' = IF act = "report" THEN "ignore" ELSE "report"
    /\ flips' = flips + 1
    /\ UNCHANGED <<notion, files, pc, r, crashes, statusEdits, propEdits, setBy, ghosts>>

------------------------------------------------------------------------------
\* One precheck run

Others(i) == Runs \ {i}
UNCHANGEDExceptRun == UNCHANGED <<notion, files, config, crashes, statusEdits, propEdits, setBy, ghosts>>

\* precheck.state_lock: one run holds precheck.lock; another exits busy. A run
\* that dies lets the lock go.
Start(i) ==
    /\ pc[i] = "idle"
    /\ \A j \in Others(i) : pc[j] = "idle"
    /\ pc' = [pc EXCEPT ![i] = "loadFiles"]
    /\ r' = [r EXCEPT ![i] = [Blank EXCEPT !.seen = seen, !.seenOcc = seenOcc, !.seenIgn = seenIgn, !.act = act]]
    /\ UNCHANGEDExceptRun

LoadFiles(i) ==
    /\ pc[i] = "loadFiles"
    /\ pc' = [pc EXCEPT ![i] = "readNotion"]
    /\ r' = [r EXCEPT ![i].fixes = fixes, ![i].fixesOcc = fixesOcc, ![i].obsStatus = obsStatus,
                       ![i].obsStatusAt = obsStatusAt, ![i].obsWrites = obsWrites,
                       ![i].obsPending = obsPending, ![i].obsAt = obsAt]
    /\ UNCHANGEDExceptRun

ReadNotion(i) ==
    /\ pc[i] = "readNotion"
    /\ pc' = [pc EXCEPT ![i] = "readGitHub"]
    /\ r' = [r EXCEPT ![i].s = status, ![i].n = Len(hist), ![i].ver = ver, ![i].setter = setter,
                       ![i].byPerson = byPerson]
    /\ UNCHANGEDExceptRun

\* precheck.settle: a pending write is one a dead run sent. It is done when the
\* ticket shows its status, or any status but the one before it (undone then
\* takes it as set back), and the status record is then its status at its `at`.
\* Otherwise the status before it comes back, and the drift keeps the write record
\* and the ticket the status record the last run saved; when the version history
\* shows an edit since the write's `at`, or cannot be read, the write is
\* uncertain: it may never have landed, and FixCause says so whatever the record.
Landed(s, k) == s = SetTo(k[1]) \/ s # k[2]
NotLanded(p, s) == {k \in p : ~Landed(s, k)}
Uncertain(p, at, s, ok, h) == {k \in NotLanded(p, s) : ~ok \/ Editors(h, at[k]) # {}}
Settled(w, p, s) == [k \in Keys |-> IF k \in p /\ Landed(s, k) THEN "done" ELSE w[k]]
SettledStatus(p, at, s, prev, prevAt) ==
    IF NotLanded(p, s) # {} THEN <<prev, prevAt>>
    ELSE IF p # {} THEN LET k == CHOOSE k \in p : TRUE IN <<SetTo(k[1]), at[k]>>
    ELSE <<prev, prevAt>>

\* the version history is read after the scope view, so it may hold edits the
\* run's status does not show
ReadGitHub(i) ==
    /\ pc[i] = "readGitHub"
    /\ \E ok \in HistoryOk :
       LET m      == r[i]
           g      == gh
           h      == hist
           k      == KeyOf(g, m.s)
           settled == Settled(m.obsWrites, m.obsPending, m.s)
           prevRec == SettledStatus(m.obsPending, m.obsAt, m.s, m.obsStatus, m.obsStatusAt)
           unsure == Uncertain(m.obsPending, m.obsAt, m.s, ok, h)
           \* precheck.undone: a written drift that is back means a person changed the
           \* status back. It and each uncertain drift lose their write record and
           \* seen entry, so they are new again.
           undone == k # NoKey /\ settled[k] = "done"
           wrote  == [j \in Keys |-> IF (undone /\ j = k) \/ j \in unsure THEN "-" ELSE settled[j]]
           seenR  == [j \in Keys |-> IF (undone /\ j = k) \/ j \in unsure THEN "-" ELSE m.seen[j]]
           reported == m.act = "report"
           inSeen == k # NoKey /\ seenR[k] # "-"
           \* a drift is new when seen.json does not hold it, or holds it under
           \* ignore and the config reports it now
           new    == k # NoKey /\ (~inSeen \/ (m.seenIgn[k] /\ reported))
           \* plan_fixes decides the cause of a drift seen.json does not hold, under
           \* any action, and keeps the one seen.json holds, also for a drift
           \* reported again after ignore
           decided == k # NoKey /\ ~inSeen
           cause  == IF k = NoKey THEN "github_moved"
                     ELSE IF decided THEN FixCause(m.s, prevRec[1], prevRec[2], unsure # {}, ok, h) ELSE seenR[k]
           \* plan_fixes: an answer of fix for a drift that is gone
           gone   == \E j \in Keys : j # k /\ m.fixes[j] = "fix" /\ seenR[j] # "-" /\ wrote[j] = "-"
           done   == k # NoKey /\ wrote[k] # "-"
           \* an answer counts only for the drift it was given to: not for a new
           \* drift, and not when given to an earlier occurrence of it
           fix    == k # NoKey /\ reported /\ ~new /\ m.fixes[k] = "fix" /\ m.fixesOcc[k] = m.seenOcc[k]
           write  == k # NoKey /\ reported /\ ~done /\ (fix \/ (new /\ Mode(cause) = "auto"))
           outdtd == reported /\ new /\ gone /\ ~write
           \* an ignored kind's drift and an ignored setter's get no write and no
           \* event, an outdated answer included; a new drift whose write failed
           \* is told, not written
           event  == IF k = NoKey \/ ~reported \/ wrote[k] = "done" \/ write \/ Mode(cause) = "ignore" THEN "none"
                     ELSE IF new \/ outdtd
                          THEN (IF Mode(cause) = "ask" \/ outdtd THEN "ask" ELSE "notify")
                          ELSE "none"
           \* the run keeps only what its later steps use
       IN /\ r' = [r EXCEPT ![i] = [Blank EXCEPT !.s = m.s, !.ver = m.ver, !.g = g, !.key = k, !.n = m.n,
                                    !.cause = cause, !.byAnswer = (write /\ fix), !.new = new,
                                    !.inSeen = inSeen, !.act = m.act,
                                    \* the occurrence of the drift seen.json holds, kept; 0 for a new
                                    \* one, a drift reported again after ignore included
                                    !.occ = IF inSeen /\ ~new THEN m.seenOcc[k] ELSE 0,
                                    !.event = event,
                                    !.wroteK = IF k = NoKey THEN "-" ELSE wrote[k]]]
          /\ pc' = [pc EXCEPT ![i] = IF write THEN "journal" ELSE "dropGone"]
          \* only a cause that names a person: unknown names no one
          /\ selfAsPerson' = (selfAsPerson \/ (decided /\ cause \in PersonCauses /\ m.setter = "harvest"))
          \* a person's cause names that person, and GitHub moving on is no
          \* cause of a drift a person's edit made with GitHub as it is now
          /\ wrongPerson' = (wrongPerson \/ (decided /\ cause \in PersonCauses /\ m.setter \in People
                                                 /\ cause # CauseOf(m.setter))
                                         \/ (decided /\ cause = "github_moved" /\ k = m.byPerson))
          /\ silencedOther' = (silencedOther \/ (decided /\ Mode(cause) = "ignore" /\ m.setter \in People \ Ignored))
    /\ UNCHANGED <<notion, files, config, crashes, statusEdits, propEdits,
                   ver, setter, ackVer, ackStatus, harvestVer, askVer, ansVer, lastWriteKey, toldKey, byPerson, ansLatest,
                   overwroteFresh, staleAnswer, doubleWrite, setBy, notices>>

\* journal_to merges into observed.json's pending writes as they are on disk
\* now, at read_at, and leaves its writes and statuses alone
Journal(i) ==
    /\ pc[i] = "journal"
    /\ obsPending' = obsPending \cup {r[i].key}
    /\ obsAt' = [obsAt EXCEPT ![r[i].key] = r[i].n]
    /\ pc' = [pc EXCEPT ![i] = IF Gap THEN "reread" ELSE "rereadAndWrite"]
    /\ UNCHANGED <<notion, seen, seenOcc, nextOcc, seenIgn, obsStatus, obsStatusAt, obsWrites, fixes, fixesOcc, asked,
                   config, r, crashes, statusEdits, propEdits, setBy, ghosts>>

\* a write set_status did not make: journal_to drops it from the pending writes
\* in the same step, as the code does before anything else
Unsent(i) ==
    /\ obsPending' = obsPending \ {r[i].key}
    /\ UNCHANGED <<notion, seen, seenOcc, nextOcc, seenIgn, obsStatus, obsStatusAt, obsWrites, obsAt, fixes, fixesOcc,
                   asked, config, crashes, statusEdits, propEdits, setBy, ghosts>>

Deferred(i) ==
    /\ pc' = [pc EXCEPT ![i] = "dropGone"]
    /\ r' = [r EXCEPT ![i].result = "deferred", ![i].event = "none"]
    /\ Unsent(i)

ReRead(i) ==
    /\ pc[i] = "reread"
    /\ IF status = r[i].s
       THEN /\ pc' = [pc EXCEPT ![i] = "write"] /\ UNCHANGED r /\ UNCHANGEDExceptRun
       ELSE Deferred(i)

\* the write lands: harvest writes as the owner, through Codex
\* the write lands; set_status says so with result "done", or fails anyway
\* (WriteUnsure) with result "failed"
LandsAs(i, result, event) ==
    LET k == r[i].key
        \* a person set it since harvest last looked, and it is not just back
        \* where harvest saw it with no write of harvest's in between
        fresh == setter \in People /\ ver > ackVer /\ (status # ackStatus \/ harvestVer > ackVer)
    IN
    /\ status' = SetTo(r[i].g) /\ hist' = Append(hist, Entry("owner", SetTo(r[i].g)))
    /\ ver' = ver + 1 /\ setter' = "harvest" /\ harvestVer' = ver + 1
    \* a write on the owner's answer is the owner's decision; NoStaleAnswer checks it
    /\ overwroteFresh' = (overwroteFresh \/ (fresh /\ ~r[i].byAnswer /\ status # SetTo(r[i].g)
                                              /\ Mode(CauseOf(setter)) # "auto"))
    \* and an answer to an ask that a later ask of the same drift replaced is stale too
    /\ staleAnswer' = (staleAnswer \/ (r[i].byAnswer /\ (harvestVer > ansVer[k] \/ k \notin ansLatest)))
    /\ doubleWrite' = (doubleWrite \/ lastWriteKey = k)
    /\ lastWriteKey' = k /\ toldKey' = NoKey /\ byPerson' = NoKey
    /\ unannounced' = unannounced \cup {k} /\ announced' = announced \ {k}
    /\ r' = [r EXCEPT ![i].result = result, ![i].event = event]
    /\ pc' = [pc EXCEPT ![i] = "dropGone"]
    /\ UNCHANGED <<gh, files, config, crashes, statusEdits, propEdits, ackVer, ackStatus, askVer, ansVer, ansLatest,
                   selfAsPerson, wrongPerson, silencedOther, setBy, noticeWithoutWrite, doubleNotice>>

Lands(i) == LandsAs(i, "done", r[i].event)

Write(i) == pc[i] = "write" /\ Lands(i)

\* without the gap, the read again and the write are one step
ReReadAndWrite(i) ==
    /\ pc[i] = "rereadAndWrite"
    /\ IF status = r[i].s THEN Lands(i) ELSE Deferred(i)

\* a failed write is reported once as notify (not_fixed). WriteFails: the
\* adapter says it wrote nothing (refused, or the tracker rejected it).
\* WriteUnsure: any other failure, such as a timeout; it may have landed, and
\* its write stays pending
CanWrite(i) ==
    /\ pc[i] \in {"write", "rereadAndWrite"}
    /\ (pc[i] = "rereadAndWrite" => status = r[i].s)

WriteFails(i) ==
    /\ CanWrite(i)
    /\ pc' = [pc EXCEPT ![i] = "dropGone"]
    /\ r' = [r EXCEPT ![i].result = "failed", ![i].event = "notify"]
    /\ Unsent(i)

WriteUnsure(i) ==
    /\ UnsureWrites /\ CanWrite(i)
    /\ \/ LandsAs(i, "failed", "notify")
       \/ /\ pc' = [pc EXCEPT ![i] = "dropGone"]
          /\ r' = [r EXCEPT ![i].result = "failed", ![i].event = "notify"]
          /\ UNCHANGEDExceptRun

\* before pending.json, seen.json drops the drifts the run found gone and still
\* leaves out a new one: a run that dies after pending.json then finds a drift
\* that comes back new, and one that dies before it finds its new drift new again.
\* The code writes it only when pending.json has events; the model always does.
DropGone(i) ==
    /\ pc[i] = "dropGone"
    /\ LET m == r[i]
           kept(k) == k = m.key /\ m.inSeen /\ m.result # "deferred"
       IN /\ seen' = [k \in Keys |-> IF kept(k) THEN seen[k] ELSE "-"]
          /\ seenOcc' = [k \in Keys |-> IF kept(k) THEN seenOcc[k] ELSE 0]
          /\ seenIgn' = [k \in Keys |-> kept(k) /\ seenIgn[k]]
    /\ pc' = [pc EXCEPT ![i] = "commitPending"]
    /\ UNCHANGED <<notion, nextOcc, obsStatus, obsStatusAt, obsWrites, obsPending, obsAt, fixes, fixesOcc, asked, config, r,
                   crashes, statusEdits, propEdits, setBy, ghosts>>

\* pending.json also tells after_write about the run's own write, and only when
\* set_status said it landed: a write a dead run left is never told (settle)
CommitPending(i) ==
    /\ pc[i] = "commitPending"
    /\ pc' = [pc EXCEPT ![i] = "commitSeen"]
    /\ LET k == r[i].key IN
       /\ IF r[i].event = "none" THEN UNCHANGED <<asked, askVer, toldKey, ansLatest>>
          ELSE /\ asked' = IF r[i].event = "ask" THEN asked \cup {k} ELSE asked
               /\ askVer' = IF r[i].event = "ask" THEN [askVer EXCEPT ![k] = r[i].ver] ELSE askVer
               /\ ansLatest' = IF r[i].event = "ask" THEN ansLatest \ {k} ELSE ansLatest
               /\ toldKey' = k
       /\ IF r[i].result # "done" THEN UNCHANGED notices
          ELSE /\ noticeWithoutWrite' = (noticeWithoutWrite \/ k \notin unannounced \cup announced)
               /\ doubleNotice' = (doubleNotice \/ k \in announced)
               /\ unannounced' = unannounced \ {k} /\ announced' = announced \cup {k}
    /\ UNCHANGED <<notion, seen, seenOcc, nextOcc, seenIgn, obsStatus, obsStatusAt, obsWrites, obsPending, obsAt, fixes,
                   fixesOcc, config, r, crashes, statusEdits, propEdits,
                   ver, setter, ackVer, ackStatus, harvestVer, ansVer, lastWriteKey, byPerson,
                   overwroteFresh, staleAnswer, doubleWrite, selfAsPerson, wrongPerson, silencedOther, setBy>>

\* precheck.save writes seen.json first. A deferred drift is left out, so the
\* next run decides it again.
CommitSeen(i) ==
    /\ pc[i] = "commitSeen"
    /\ LET m == r[i] IN
       /\ seen' = [k \in Keys |-> IF k = m.key /\ m.result # "deferred" THEN m.cause ELSE "-"]
       /\ seenIgn' = [k \in Keys |-> k = m.key /\ m.result # "deferred" /\ m.act = "ignore"]
       \* occurrence: kept from the drift the run read, or a new one for a drift seen.json did not hold
       /\ seenOcc' = [k \in Keys |-> IF k = m.key /\ m.result # "deferred"
                                     THEN (IF m.occ = 0 THEN nextOcc ELSE m.occ) ELSE 0]
       /\ nextOcc' = IF m.key # NoKey /\ m.occ = 0 /\ m.result # "deferred" THEN (nextOcc % 3) + 1 ELSE nextOcc
    /\ pc' = [pc EXCEPT ![i] = "commitObserved"]
    /\ UNCHANGED <<notion, obsStatus, obsStatusAt, obsWrites, obsPending, obsAt, fixes, fixesOcc, asked, config, r, crashes,
                   statusEdits, propEdits, setBy, ghosts>>

\* then observed.json: next_statuses and the writes kept while their drift is,
\* the whole file, from what this run read at its start plus its own records.
\* A read status is at read_at. A write's is at the time apply_fixes saw it
\* return, which the model takes as late as it can be: now, so any edit between
\* the write and that time is missed.
CommitObserved(i) ==
    /\ pc[i] = "commitObserved"
    /\ LET m == r[i] IN
       /\ obsStatus' = IF m.result = "done" THEN SetTo(m.g) ELSE m.s
       /\ obsStatusAt' = IF m.result = "done" THEN Len(hist) ELSE m.n
       /\ obsWrites' = [k \in Keys |-> IF k # m.key THEN "-"
                                      ELSE IF m.result \in {"done", "failed"} THEN m.result
                                      ELSE m.wroteK]
       /\ obsPending' = {} /\ obsAt' = [k \in Keys |-> 0]
       /\ ackVer' = IF m.ver > ackVer THEN m.ver ELSE ackVer
       /\ ackStatus' = IF m.ver > ackVer THEN m.s ELSE ackStatus
       \* the owner was told about a drift until a run sees it gone
       /\ toldKey' = IF m.key = toldKey THEN toldKey ELSE NoKey
    /\ pc' = [pc EXCEPT ![i] = "idle"]
    /\ r' = [r EXCEPT ![i] = Blank]
    /\ UNCHANGED <<notion, seen, seenOcc, nextOcc, seenIgn, fixes, fixesOcc, asked, config, crashes, statusEdits, propEdits,
                   ver, setter, harvestVer, askVer, ansVer, lastWriteKey, byPerson, ansLatest,
                   overwroteFresh, staleAnswer, doubleWrite, selfAsPerson, wrongPerson, silencedOther, setBy, notices>>

Crash(i) ==
    /\ pc[i] \in CrashAt /\ crashes < MaxCrashes
    /\ pc' = [pc EXCEPT ![i] = "idle"]
    /\ crashes' = crashes + 1
    /\ r' = [r EXCEPT ![i] = Blank]
    /\ UNCHANGED <<notion, files, config, statusEdits, propEdits, setBy, ghosts>>

RunStep(i) ==
    \/ Start(i) \/ LoadFiles(i) \/ ReadNotion(i) \/ ReadGitHub(i) \/ Journal(i)
    \/ ReRead(i) \/ Write(i) \/ ReReadAndWrite(i) \/ WriteFails(i) \/ WriteUnsure(i)
    \/ DropGone(i) \/ CommitPending(i) \/ CommitObserved(i) \/ CommitSeen(i)

Next ==
    \/ \E i \in Runs : RunStep(i) \/ Crash(i)
    \/ \E p \in StatusSetters, s \in Statuses : PersonSetsStatus(p, s)
    \/ \E p \in PropEditors : PersonEditsProperty(p)
    \/ GitHubMoves
    \/ \E k \in Keys, a \in {"fix", "keep"} : OwnerAnswers(k, a)
    \/ OwnerSetsAction

\* Every run keeps going; WriteFails and WriteUnsure need no fairness. People, GitHub, the
\* owner, and crashes need none: they may never act.
Progress(i) ==
    Start(i) \/ LoadFiles(i) \/ ReadNotion(i) \/ ReadGitHub(i) \/ Journal(i)
    \/ ReRead(i) \/ Write(i) \/ ReReadAndWrite(i)
    \/ DropGone(i) \/ CommitPending(i) \/ CommitObserved(i) \/ CommitSeen(i)

Spec == Init /\ [][Next]_vars /\ \A i \in Runs : WF_vars(Progress(i))

------------------------------------------------------------------------------
\* Properties

\* 1. harvest never overwrites a status a person set since harvest last looked,
\*    unless fix_status says auto for that person's cause
NoOverwriteOfFreshEdit == ~overwroteFresh
\* 2. a write on the owner's answer lands only on the status that was asked about,
\*    unchanged since then, and answers the latest ask about the drift
NoStaleAnswer == ~staleAnswer
\* 3a. one drift is written once
NoDoubleWrite == ~doubleWrite
\* 3b. harvest never takes its own write for a person's edit
NoSelfAsPerson == ~selfAsPerson
\* 3c. a person's cause names the person who changed the status, and a drift a
\*     person made is not taken for GitHub moving on
RightPerson == ~wrongPerson
\* 3d. a drift whose status the owner or someone not ignored set is never silenced
NoSilenceOfOthers == ~silencedOther
\* 5a. after_write is told only about a write of harvest's that landed
NoNoticeWithoutWrite == ~noticeWithoutWrite
\* 5b. after_write is told about each landed write at most once
NoDoubleNotice == ~doubleNotice
\* 4. a drift is fixed, or the owner is told about it, or harvest keeps silent
\*    about it because only an ignored setter changed it (its seen.json cause)
\*    or the config ignores its kind
Silenced(k) == seen[k] = "ignored_setter" \/ act = "ignore"
DriftNotLeft == \A k \in Keys : [](CurKey = k => <>(CurKey # k \/ toldKey = k \/ Silenced(k)))

TypeOK ==
    /\ status \in Statuses /\ gh \in Gh /\ \A j \in 1..Len(hist) : hist[j].who \in People
    /\ \A i \in Runs : pc[i] \in {"idle", "loadFiles", "readNotion", "readGitHub", "journal",
                                  "reread", "rereadAndWrite", "write", "dropGone", "commitPending",
                                  "commitObserved", "commitSeen"}
=============================================================================
