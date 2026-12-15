---------------------------- MODULE HarvestStatus ----------------------------
(***************************************************************************)
(* How harvest's status writes interleave with people, GitHub, the owner's *)
(* late answers, crashes, and a second run. One ticket.                    *)
(*                                                                         *)
(* Code map (orca/automations/harvest/scripts/):                           *)
(*   Start          precheck.run: read seen.json                           *)
(*   LoadFiles      precheck.run: read decisions.json and observed.json    *)
(*   ReadNotion     precheck.list_tickets: the scope view (status, editor) *)
(*   ReadGitHub     precheck.read_universe, then the pure part of the run: *)
(*                  model.detect, settle, plan_fixes, model.fix_cause,     *)
(*                  model.fix_mode                                         *)
(*   Journal        precheck.journal_to: pending write into observed.json  *)
(*   ReRead         notion_adapter.set_status: read the page again         *)
(*   Write, WriteFails  notion_adapter.set_status: notion-update-page      *)
(*   ReReadAndWrite ReRead and Write as one step, when Gap is FALSE        *)
(*   CommitPending  precheck.run: write pending.json when there are events *)
(*   CommitObserved precheck.run: write observed.json (next_statuses)      *)
(*   CommitSeen     precheck.run: write seen.json                          *)
(*   Crash          the run dies before a step in CrashAt (300 s timeout)  *)
(*   PersonSetsStatus, PersonEditsBody   a person edits the Notion page    *)
(*   GitHubMoves    the linked PR lands                                    *)
(*   OwnerAnswers   ledger.py fix|keep <key>, any time after the ask       *)
(***************************************************************************)
EXTENDS Naturals, FiniteSets

CONSTANTS
    Runs,             \* {1}: runs never overlap. {1, 2}: two runs may overlap
    Gap,              \* TRUE: an edit can land between ReRead and Write
    MaxCrashes,       \* how many times a run may die
    CrashAt,          \* the steps a run may die before (a set of pc values)
    MaxStatusEdits,   \* status edits by people
    MaxBodyEdits,     \* edits by people to anything but the status
    ModeGithubMoved,  \* fix_status.github_moved: "auto" | "ask" | "notify"
    ModeOwnerChanged, \* fix_status.owner_changed
    ModeOtherChanged  \* fix_status.other_changed

People   == {"owner", "other"}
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
Causes == {"github_moved", "owner_changed", "other_changed"}
Mode(c) == CASE c = "github_moved"  -> ModeGithubMoved
             [] c = "owner_changed" -> ModeOwnerChanged
             [] c = "other_changed" -> ModeOtherChanged
CauseOf(p) == IF p = "owner" THEN "owner_changed" ELSE "other_changed"

\* model.fix_cause. The "last edit may be harvest's own write" branch is left
\* out: a status that differs from one harvest recorded was edited after it.
FixCause(s, prev, editor) ==
    IF s = prev THEN "github_moved" ELSE CauseOf(editor)

VARIABLES
    status, editor, gh,          \* Notion and GitHub
    seen, seenOcc, nextOcc,      \* seen.json drifts: cause, and first_seen as a token
    obsStatus, obsWrites,        \* observed.json statuses and writes
    fixes, fixesOcc, asked,      \* decisions.json fixes, and the first_seen each answered; open asks
    pc, r,                       \* each run's step and what it holds in memory
    crashes, statusEdits, bodyEdits,
    \* ghosts: the truth the code cannot see
    ver, setter, ackVer, ackStatus, harvestVer, askVer, ansVer, lastWriteKey, toldKey,
    overwroteFresh, staleAnswer, doubleWrite, selfAsPerson, wrongPerson

notion  == <<status, editor, gh>>
files   == <<seen, seenOcc, nextOcc, obsStatus, obsWrites, fixes, fixesOcc, asked>>
ghosts  == <<ver, setter, ackVer, ackStatus, harvestVer, askVer, ansVer, lastWriteKey, toldKey,
             overwroteFresh, staleAnswer, doubleWrite, selfAsPerson, wrongPerson>>
vars    == <<notion, files, pc, r, crashes, statusEdits, bodyEdits, ghosts>>

Blank == [seen |-> [k \in Keys |-> "-"], seenOcc |-> [k \in Keys |-> 0],
          fixes |-> [k \in Keys |-> "-"], fixesOcc |-> [k \in Keys |-> 0],
          obsStatus |-> "InReview", obsWrites |-> [k \in Keys |-> "-"],
          s |-> "InReview", e |-> "owner", g |-> "open", ver |-> 0, setter |-> "init",
          key |-> NoKey, cause |-> "github_moved", new |-> FALSE, occ |-> 0,
          byAnswer |-> FALSE, event |-> "none", result |-> "none", wroteK |-> "-"]

Init ==
    /\ status = "InReview" /\ editor = "owner" /\ gh = "open"
    /\ seen = [k \in Keys |-> "-"] /\ seenOcc = [k \in Keys |-> 0] /\ nextOcc = 1
    /\ obsStatus = "InReview"
    /\ obsWrites = [k \in Keys |-> "-"]
    /\ fixes = [k \in Keys |-> "-"] /\ fixesOcc = [k \in Keys |-> 0]
    /\ asked = {}
    /\ pc = [i \in Runs |-> "idle"]
    /\ r = [i \in Runs |-> Blank]
    /\ crashes = 0 /\ statusEdits = 0 /\ bodyEdits = 0
    /\ ver = 0 /\ setter = "init" /\ ackVer = 0 /\ ackStatus = "InReview" /\ harvestVer = 0
    /\ askVer = [k \in Keys |-> 0] /\ ansVer = [k \in Keys |-> 0]
    /\ lastWriteKey = NoKey /\ toldKey = NoKey
    /\ overwroteFresh = FALSE /\ staleAnswer = FALSE /\ doubleWrite = FALSE
    /\ selfAsPerson = FALSE /\ wrongPerson = FALSE

CurKey == KeyOf(gh, status)
Drift  == CurKey # NoKey

------------------------------------------------------------------------------
\* The other actors

PersonSetsStatus(p, s) ==
    /\ statusEdits < MaxStatusEdits /\ s # status
    /\ status' = s /\ editor' = p
    /\ statusEdits' = statusEdits + 1
    /\ ver' = ver + 1 /\ setter' = p
    /\ lastWriteKey' = NoKey /\ toldKey' = NoKey
    /\ UNCHANGED <<gh, files, pc, r, crashes, bodyEdits, ackVer, ackStatus, harvestVer, askVer, ansVer,
                   overwroteFresh, staleAnswer, doubleWrite, selfAsPerson, wrongPerson>>

\* last_edited_by is the last person to edit anything on the page
PersonEditsBody(p) ==
    /\ bodyEdits < MaxBodyEdits /\ editor # p
    /\ editor' = p /\ bodyEdits' = bodyEdits + 1
    /\ UNCHANGED <<status, gh, files, pc, r, crashes, statusEdits, ghosts>>

GitHubMoves ==
    /\ gh = "open" /\ gh' = "landed"
    /\ lastWriteKey' = NoKey /\ toldKey' = NoKey
    /\ UNCHANGED <<status, editor, files, pc, r, crashes, statusEdits, bodyEdits,
                   ver, setter, ackVer, ackStatus, harvestVer, askVer, ansVer,
                   overwroteFresh, staleAnswer, doubleWrite, selfAsPerson, wrongPerson>>

\* ledger.answer_fix refuses a key that seen.json no longer holds; the answer's
\* `at` is after that drift's first_seen
OwnerAnswers(k, a) ==
    /\ k \in asked /\ seen[k] # "-"
    /\ fixes' = [fixes EXCEPT ![k] = a]
    /\ fixesOcc' = [fixesOcc EXCEPT ![k] = seenOcc[k]]
    /\ asked' = asked \ {k}
    /\ ansVer' = [ansVer EXCEPT ![k] = askVer[k]]
    /\ UNCHANGED <<notion, seen, seenOcc, nextOcc, obsStatus, obsWrites, pc, r, crashes, statusEdits, bodyEdits,
                   ver, setter, ackVer, ackStatus, harvestVer, askVer, lastWriteKey, toldKey,
                   overwroteFresh, staleAnswer, doubleWrite, selfAsPerson, wrongPerson>>

------------------------------------------------------------------------------
\* One precheck run

Others(i) == Runs \ {i}
UNCHANGEDExceptRun == UNCHANGED <<notion, files, crashes, statusEdits, bodyEdits, ghosts>>

Start(i) ==
    /\ pc[i] = "idle"
    /\ pc' = [pc EXCEPT ![i] = "loadFiles"]
    /\ r' = [r EXCEPT ![i] = [Blank EXCEPT !.seen = seen, !.seenOcc = seenOcc]]
    /\ UNCHANGEDExceptRun

LoadFiles(i) ==
    /\ pc[i] = "loadFiles"
    /\ pc' = [pc EXCEPT ![i] = "readNotion"]
    /\ r' = [r EXCEPT ![i].fixes = fixes, ![i].fixesOcc = fixesOcc, ![i].obsStatus = obsStatus,
                       ![i].obsWrites = obsWrites]
    /\ UNCHANGEDExceptRun

ReadNotion(i) ==
    /\ pc[i] = "readNotion"
    /\ pc' = [pc EXCEPT ![i] = "readGitHub"]
    /\ r' = [r EXCEPT ![i].s = status, ![i].e = editor, ![i].ver = ver, ![i].setter = setter]
    /\ UNCHANGEDExceptRun

\* precheck.settle: a pending write is done when the ticket shows its status,
\* else it never happened and the status before it comes back
Settled(w, s) == [k \in Keys |-> IF w[k] = "pending" THEN (IF s = SetTo(k[1]) THEN "done" ELSE "-")
                                 ELSE w[k]]
SettledStatus(w, s, prev) ==
    IF \E k \in Keys : w[k] = "pending" /\ s # SetTo(k[1])
    THEN (CHOOSE k \in Keys : w[k] = "pending" /\ s # SetTo(k[1]))[2]
    ELSE prev

ReadGitHub(i) ==
    /\ pc[i] = "readGitHub"
    /\ LET m      == r[i]
           g      == gh
           k      == KeyOf(g, m.s)
           wrote  == Settled(m.obsWrites, m.s)
           prev   == SettledStatus(m.obsWrites, m.s, m.obsStatus)
           new    == k # NoKey /\ m.seen[k] = "-"
           cause  == IF k = NoKey THEN "github_moved"
                     ELSE IF new THEN FixCause(m.s, prev, m.e) ELSE m.seen[k]
           \* plan_fixes: an answer of fix for a drift that is gone
           gone   == \E j \in Keys : j # k /\ m.fixes[j] = "fix" /\ m.seen[j] # "-" /\ wrote[j] = "-"
           done   == k # NoKey /\ wrote[k] # "-"
           \* an answer counts only for the drift it was given to: not for a new
           \* drift, and not when given before the drift's first_seen
           fix    == k # NoKey /\ ~new /\ m.fixes[k] = "fix" /\ m.fixesOcc[k] = m.seenOcc[k]
           write  == k # NoKey /\ ~done /\ (fix \/ (new /\ Mode(cause) = "auto"))
           outdtd == new /\ gone /\ ~write
           event  == IF k = NoKey \/ done \/ write THEN "none"
                     ELSE IF new \/ outdtd
                          THEN (IF Mode(cause) = "ask" \/ outdtd THEN "ask" ELSE "notify")
                          ELSE "none"
           \* the run keeps only what its later steps use
       IN /\ r' = [r EXCEPT ![i] = [Blank EXCEPT !.s = m.s, !.ver = m.ver, !.g = g, !.key = k,
                                    !.cause = cause, !.byAnswer = (write /\ fix), !.new = new,
                                    !.occ = IF k = NoKey THEN 0 ELSE m.seenOcc[k],
                                    !.event = event,
                                    !.wroteK = IF k = NoKey THEN "-" ELSE wrote[k]]]
          /\ pc' = [pc EXCEPT ![i] = IF write THEN "journal" ELSE "commitPending"]
          /\ selfAsPerson' = (selfAsPerson \/ (new /\ cause # "github_moved" /\ m.setter = "harvest"))
          /\ wrongPerson' = (wrongPerson \/ (new /\ cause # "github_moved" /\ m.setter \in People
                                                 /\ cause # CauseOf(m.setter)))
    /\ UNCHANGED <<notion, files, crashes, statusEdits, bodyEdits,
                   ver, setter, ackVer, ackStatus, harvestVer, askVer, ansVer, lastWriteKey, toldKey,
                   overwroteFresh, staleAnswer, doubleWrite>>

\* journal_to merges into observed.json as it is on disk now
Journal(i) ==
    /\ pc[i] = "journal"
    /\ obsWrites' = [obsWrites EXCEPT ![r[i].key] = "pending"]
    /\ obsStatus' = SetTo(r[i].g)
    /\ pc' = [pc EXCEPT ![i] = IF Gap THEN "reread" ELSE "rereadAndWrite"]
    /\ UNCHANGED <<notion, seen, seenOcc, nextOcc, fixes, fixesOcc, asked, r, crashes, statusEdits, bodyEdits, ghosts>>

Deferred(i) ==
    /\ pc' = [pc EXCEPT ![i] = "commitPending"]
    /\ r' = [r EXCEPT ![i].result = "deferred", ![i].event = "none"]
    /\ UNCHANGEDExceptRun

ReRead(i) ==
    /\ pc[i] = "reread"
    /\ IF status = r[i].s
       THEN /\ pc' = [pc EXCEPT ![i] = "write"] /\ UNCHANGED r /\ UNCHANGEDExceptRun
       ELSE Deferred(i)

\* the write lands: harvest writes as the owner, through Codex
Lands(i) ==
    LET k == r[i].key
        \* a person set it since harvest last looked, and it is not just back
        \* where harvest saw it with no write of harvest's in between
        fresh == setter \in People /\ ver > ackVer /\ (status # ackStatus \/ harvestVer > ackVer)
    IN
    /\ status' = SetTo(r[i].g) /\ editor' = "owner"
    /\ ver' = ver + 1 /\ setter' = "harvest" /\ harvestVer' = ver + 1
    /\ overwroteFresh' = (overwroteFresh \/ (fresh /\ status # SetTo(r[i].g) /\ Mode(CauseOf(setter)) # "auto"))
    /\ staleAnswer' = (staleAnswer \/ (r[i].byAnswer /\ harvestVer > ansVer[k]))
    /\ doubleWrite' = (doubleWrite \/ lastWriteKey = k)
    /\ lastWriteKey' = k /\ toldKey' = NoKey
    /\ r' = [r EXCEPT ![i].result = "done"]
    /\ pc' = [pc EXCEPT ![i] = "commitPending"]
    /\ UNCHANGED <<gh, files, crashes, statusEdits, bodyEdits, ackVer, ackStatus, askVer, ansVer,
                   selfAsPerson, wrongPerson>>

Write(i) == pc[i] = "write" /\ Lands(i)

\* without the gap, the read again and the write are one step
ReReadAndWrite(i) ==
    /\ pc[i] = "rereadAndWrite"
    /\ IF status = r[i].s THEN Lands(i) ELSE Deferred(i)

\* a failed write is reported once as notify (not_fixed)
WriteFails(i) ==
    /\ pc[i] \in {"write", "rereadAndWrite"}
    /\ (pc[i] = "rereadAndWrite" => status = r[i].s)
    /\ pc' = [pc EXCEPT ![i] = "commitPending"]
    /\ r' = [r EXCEPT ![i].result = "failed", ![i].event = "notify"]
    /\ UNCHANGEDExceptRun

CommitPending(i) ==
    /\ pc[i] = "commitPending"
    /\ pc' = [pc EXCEPT ![i] = "commitObserved"]
    /\ LET k == r[i].key IN
       IF r[i].event = "none" THEN UNCHANGED <<asked, askVer, toldKey>>
       ELSE /\ asked' = IF r[i].event = "ask" THEN asked \cup {k} ELSE asked
            /\ askVer' = IF r[i].event = "ask" THEN [askVer EXCEPT ![k] = r[i].ver] ELSE askVer
            /\ toldKey' = k
    /\ UNCHANGED <<notion, seen, seenOcc, nextOcc, obsStatus, obsWrites, fixes, fixesOcc, r, crashes, statusEdits, bodyEdits,
                   ver, setter, ackVer, ackStatus, harvestVer, ansVer, lastWriteKey,
                   overwroteFresh, staleAnswer, doubleWrite, selfAsPerson, wrongPerson>>

\* next_statuses and the writes kept while their drift is: the whole file,
\* from what this run read at its start plus its own records
CommitObserved(i) ==
    /\ pc[i] = "commitObserved"
    /\ LET m == r[i] IN
       /\ obsStatus' = IF m.result = "done" THEN SetTo(m.g) ELSE m.s
       /\ obsWrites' = [k \in Keys |-> IF k # m.key THEN "-"
                                      ELSE IF m.result \in {"done", "failed"} THEN m.result
                                      ELSE m.wroteK]
    /\ pc' = [pc EXCEPT ![i] = "commitSeen"]
    /\ UNCHANGED <<notion, seen, seenOcc, nextOcc, fixes, fixesOcc, asked, r, crashes, statusEdits, bodyEdits, ghosts>>

\* a deferred drift is left out, so the next run decides it again
CommitSeen(i) ==
    /\ pc[i] = "commitSeen"
    /\ LET m == r[i] IN
       /\ seen' = [k \in Keys |-> IF k = m.key /\ m.result # "deferred" THEN m.cause ELSE "-"]
       \* first_seen: kept from the drift the run read, or now for a new one
       /\ seenOcc' = [k \in Keys |-> IF k = m.key /\ m.result # "deferred"
                                     THEN (IF m.new THEN nextOcc ELSE m.occ) ELSE 0]
       /\ nextOcc' = IF m.key # NoKey /\ m.new /\ m.result # "deferred" THEN (nextOcc % 3) + 1 ELSE nextOcc
       /\ ackVer' = IF m.ver > ackVer THEN m.ver ELSE ackVer
       /\ ackStatus' = IF m.ver > ackVer THEN m.s ELSE ackStatus
    /\ pc' = [pc EXCEPT ![i] = "idle"]
    /\ r' = [r EXCEPT ![i] = Blank]
    /\ UNCHANGED <<notion, obsStatus, obsWrites, fixes, fixesOcc, asked, crashes, statusEdits, bodyEdits,
                   ver, setter, harvestVer, askVer, ansVer, lastWriteKey, toldKey,
                   overwroteFresh, staleAnswer, doubleWrite, selfAsPerson, wrongPerson>>

Crash(i) ==
    /\ pc[i] \in CrashAt /\ crashes < MaxCrashes
    /\ pc' = [pc EXCEPT ![i] = "idle"]
    /\ crashes' = crashes + 1
    /\ r' = [r EXCEPT ![i] = Blank]
    /\ UNCHANGED <<notion, files, statusEdits, bodyEdits, ghosts>>

RunStep(i) ==
    \/ Start(i) \/ LoadFiles(i) \/ ReadNotion(i) \/ ReadGitHub(i) \/ Journal(i)
    \/ ReRead(i) \/ Write(i) \/ ReReadAndWrite(i) \/ WriteFails(i)
    \/ CommitPending(i) \/ CommitObserved(i) \/ CommitSeen(i)

Next ==
    \/ \E i \in Runs : RunStep(i) \/ Crash(i)
    \/ \E p \in People, s \in Statuses : PersonSetsStatus(p, s)
    \/ \E p \in People : PersonEditsBody(p)
    \/ GitHubMoves
    \/ \E k \in Keys, a \in {"fix", "keep"} : OwnerAnswers(k, a)

\* Every run keeps going; WriteFails needs no fairness. People, GitHub, the
\* owner, and crashes need none: they may never act.
Progress(i) ==
    Start(i) \/ LoadFiles(i) \/ ReadNotion(i) \/ ReadGitHub(i) \/ Journal(i)
    \/ ReRead(i) \/ Write(i) \/ ReReadAndWrite(i)
    \/ CommitPending(i) \/ CommitObserved(i) \/ CommitSeen(i)

Spec == Init /\ [][Next]_vars /\ \A i \in Runs : WF_vars(Progress(i))

------------------------------------------------------------------------------
\* Properties

\* 1. harvest never overwrites a status a person set since harvest last looked,
\*    unless fix_status says auto for that person's cause
NoOverwriteOfFreshEdit == ~overwroteFresh
\* 2. a write on the owner's answer lands only on the status that was asked about,
\*    unchanged since then
NoStaleAnswer == ~staleAnswer
\* 3a. one drift is written once
NoDoubleWrite == ~doubleWrite
\* 3b. harvest never takes its own write for a person's edit
NoSelfAsPerson == ~selfAsPerson
\* 3c. a person's cause names the person who changed the status
RightPerson == ~wrongPerson
\* 4. a drift is fixed, or the owner is told about it
DriftNotLeft == \A k \in Keys : [](CurKey = k => <>(CurKey # k \/ toldKey = k))

TypeOK ==
    /\ status \in Statuses /\ editor \in People /\ gh \in Gh
    /\ \A i \in Runs : pc[i] \in {"idle", "loadFiles", "readNotion", "readGitHub", "journal",
                                  "reread", "rereadAndWrite", "write", "commitPending",
                                  "commitObserved", "commitSeen"}
=============================================================================
