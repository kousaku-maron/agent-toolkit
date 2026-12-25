// Plain-English chart labels for CrazyDiamond.tla, for the /statechart skill.
export const title = "crazy-diamond starting a worker on one PR";

const running = (v) => Object.values(v.cdw).filter((w) => w.st === "check" || w.st === "work").length;
const holdText = (v) => {
  if (v.hold === 0) return "no hold";
  return v.now < v.hold ? `held until minute ${v.hold}` : `hold expired at minute ${v.hold}`;
};
const holderText = (v) => ({ idle: "", waiting: ", hold-taker waiting", working: ", hold-taker working",
  checking: ", hold-taker checking", crashed: ", hold-taker gone", done: ", hold-taker done" })[v.holder.st];

export const state = (v) => {
  const n = running(v);
  return `minute ${v.now}: PR ${v.gh.conflict ? "conflicts" : "merges"}, record ${v.rec.st}, `
    + `${n} worker${n === 1 ? "" : "s"}, ${holdText(v)}${holderText(v)}`;
};

export const step = (action, from, to) => {
  const name = action.split("(")[0];
  switch (name) {
    case "Tick": return "a minute passes";
    case "BaseMoves": return "the base branch moves";
    case "OtherPush": return "someone without a hold pushes to the PR";
    case "PRead": return from.rec.st === "moved" && to.rec.st !== "moved"
      ? `the precheck reads the new head and ${to.rec.st === "queued" ? "queues the PR again" : "drops its record"}`
      : "the precheck reads GitHub and writes heads.json";
    case "PWriteSeen": return "the precheck writes seen.json";
    case "PCrash": return "the precheck dies before seen.json";
    case "Claim": return "an agent run claims pending.json";
    case "Route": return "the agent routes an event";
    case "Next": case "NextWrite": return to.rec.st === "running" && from.rec.st !== "running"
      ? "state.py next marks the PR running" : "state.py next starts nothing";
    case "NextRead": return "state.py next reads the state (no lock)";
    case "Start": return "the agent starts a worker";
    case "Finish": return "the agent run finishes";
    case "Done": return to.rec.st === "moved" ? "a worker reports that the head moved, and its record waits for the precheck"
      : "a worker reports and its record is deleted";
    case "SessionCrash": return "an agent session dies";
    case "GiveUp": return to.rec.st === "queued" ? "the precheck queues the PR of a lost worker again"
      : "the precheck gives up after too many lost workers";
    case "WorkerStarted": return "the worker runs state.py started";
    case "WorkerCrash": return "the worker dies";
    case "WorkerCheck": return "the worker compares the branch with head_sha";
    case "WorkerPush": return to.gh.head === from.gh.head ? "the worker's push is rejected" : "the worker pushes";
    case "WorkerSkip": return "the worker finds nothing to do";
    case "Hold": case "HoldCheck": return to.holder.st === "waiting" ? "hold exits 3: a worker is running" : "hold succeeds";
    case "HoldWrite": return "hold writes holds.json (no lock)";
    case "HolderPush": return "the hold-taker pushes";
    case "HolderRelease": return "the hold-taker releases";
    case "HolderCrash": return "the hold-taker dies";
    default: return name;
  }
};
