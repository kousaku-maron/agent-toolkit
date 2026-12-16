// Plain-English chart labels for HarvestStatus.tla, for the /statechart skill.
const STATUS = { InReview: "In review", Done: "Done", Blocked: "Blocked" };
const PHASE = {
  idle: "", loadFiles: "harvest reading", readNotion: "harvest reading", readGitHub: "harvest reading",
  journal: "harvest about to write", reread: "harvest read again, about to write",
  rereadAndWrite: "harvest about to write", write: "harvest read again, about to write",
  commitPending: "harvest saving", commitObserved: "harvest saving", commitSeen: "harvest saving",
};
const phase = (v) => Object.values(v.pc).map((p) => PHASE[p]).filter(Boolean).join(" + ");

export const title = "harvest and a ticket's status";

const ALLOWED = { open: "InReview", landed: "Done" };
const key = (g, s) => JSON.stringify({ 1: g, 2: s });

// For a drift: whether the owner was told, harvest keeps silent, or harvest counts it as written already
const drift = (v) => {
  if (ALLOWED[v.gh] === v.status) return "";
  const k = key(v.gh, v.status);
  if (v.toldKey["1"] === v.gh && v.toldKey["2"] === v.status) return ", owner told";
  if (v.seen[k] === "ignored_setter") return ", silent: an ignored setter";
  if (v.act === "ignore") return ", silent: actions ignore";
  if (v.obsWrites[k] === "done" && v.seen[k] !== "-") return ", harvest counts it written";
  return ", not told";
};

export const state = (v) => {
  const p = phase(v);
  return `PR ${v.gh}, ticket ${STATUS[v.status]}${drift(v)}${p ? ` (${p})` : ""}`;
};

const who = (p) => ({ owner: "the owner", ignored: "an ignored setter" })[p] ?? "someone else";
const last = (v) => v.hist[v.hist.length - 1].who;

export const step = (action, from, to) => {
  const name = action.split("(")[0];
  switch (name) {
    case "PersonSetsStatus": return `${who(last(to))} sets ${STATUS[to.status]}`;
    case "PersonEditsProperty": return `${who(last(to))} edits another property`;
    case "GitHubMoves": return "the PR lands";
    case "OwnerAnswers": return "the owner answers the ask";
    case "OwnerSetsAction": return to.act === "ignore" ? "the owner sets status drifts to ignore" : "the owner reports status drifts again";
    case "Start": case "LoadFiles": case "ReadNotion": return "harvest reads";
    case "ReadGitHub": return "harvest decides";
    case "Journal": return "harvest notes the write it will make";
    case "ReRead": return "harvest reads the ticket again";
    case "Write": case "ReReadAndWrite":
      return Object.values(to.r).some((x) => x.result === "deferred") && !Object.values(from.r).some((x) => x.result === "deferred")
        ? "the ticket moved; harvest writes nothing"
        : `harvest writes ${STATUS[to.status]}`;
    case "WriteFails": return "the write fails";
    case "CommitPending": case "CommitObserved": case "CommitSeen": return "harvest saves what it saw";
    case "Crash": return "the run dies";
    default: return name;
  }
};
