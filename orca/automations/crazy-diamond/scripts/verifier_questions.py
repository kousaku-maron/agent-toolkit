"""The questions a worker asks the owner about verifier findings: their shape, their log, and one worker's round.

verifier-questions.jsonl is append-only and holds two types of line. An "asked" line is a question of a PR, with an
id the script gives it (Q1, Q2, ...). An "answered" line is the owner's answer to one, or a worker saying that its
subject is gone; the latest counts. fold turns the lines into questions. What the owner reads is
orca/lib/verification_text.py's. Python standard library only.
"""
from __future__ import annotations

import re

import crazy_diamond
import verification_text
from verification_artifacts import parse_iso_timestamp
from crazy_diamond import NEEDS_HUMAN, NOT_TRIAGED, TriageError

ASKED, ANSWERED_LINE = "asked", "answered"
OPEN, ANSWERED, SETTLED = "open", "answered", "settled"
OWNER, WORKER = "owner", "worker"  # the actor of an answered line; one saved without it is the owner's

MAX_ASK = 132                # orca bot item set --ask: under 140, with the id in front ("Q12. ")
MAX_OPTION_LABEL = 150       # orca bot item set --option, with the letter
MAX_OPTIONS = 8
MAX_OPEN_QUESTIONS = 4       # one orca bot item set holds 5 --ask, and another automation may need one
MAX_COMMENT = 8000           # orca bot item set --comment-file, when it has an --ask
MAX_QUESTION_VISIBLE = 2000  # what the owner reads of one question before unfolding anything

LINE_KEYS = ("schema_version", "type", "recorded_at", "repo", "pr_number", "id")
QUESTION_KEYS = ("ask", "happens", "premise", "decision_ids", "changeable", "examples", "options", "recommend_reason")
QUESTION_OPTIONAL_KEYS = ("background", "common_spec", "details")
# Every question a reader needs has these. One asked before "happens" existed is in the log without it.
SAVED_QUESTION_KEYS = tuple(key for key in QUESTION_KEYS if key != "happens")
RECORD_DISPOSITIONS = ("fixed", "wontfix", "false_positive")
ID_RE = re.compile(r"Q[1-9][0-9]*")


# ---------------------------------------------------------------- the shape of a question

def _object(value, where, required, optional=()):
    if not isinstance(value, dict):
        raise TriageError(f"{where}: must be an object")
    unknown = sorted(set(value) - set(required) - set(optional))
    if unknown:
        raise TriageError(f"{where}: unknown key(s): {', '.join(unknown)}")
    missing = [key for key in required if key not in value]
    if missing:
        raise TriageError(f"{where}: missing key(s): {', '.join(missing)}")
    return value


def _list(value, where, least=0, most=None):
    if not isinstance(value, list):
        raise TriageError(f"{where}: must be a list")
    if len(value) < least or (most is not None and len(value) > most):
        raise TriageError(f"{where}: must have {least}{f' to {most}' if most else ' or more'} items, got {len(value)}")
    return value


def _text(value, where):
    if not isinstance(value, str) or not value.strip():
        raise TriageError(f"{where}: must be a non-empty string")
    return value.strip()


def _line(value, where):
    text = _text(value, where)
    if any(ch in text for ch in "\n\r\x00"):
        raise TriageError(f"{where}: must be one line")
    return text


def _texts(value, where, least=0, most=None):
    return [_text(item, f"{where}[{i}]") for i, item in enumerate(_list(value, where, least, most))]


def _fingerprint(value, where):
    fingerprint = _text(value, where).lower()
    if not crazy_diamond.FINGERPRINT_RE.fullmatch(fingerprint):
        raise TriageError(f"{where}: must be the fingerprint of a finding, got {value!r}")
    return fingerprint


def _example(raw, where):
    _object(raw, where, ("title", "steps", "findings"))
    steps = []
    for i, step in enumerate(_list(raw["steps"], f"{where}.steps", 1)):
        _object(step, f"{where}.steps[{i}]", ("when", "what"))
        steps.append({key: _text(step[key], f"{where}.steps[{i}].{key}") for key in ("when", "what")})
    return {
        "title": _text(raw["title"], f"{where}.title"),
        "steps": steps,
        "findings": [_fingerprint(fp, f"{where}.findings[{i}]")
                     for i, fp in enumerate(_list(raw["findings"], f"{where}.findings"))],
    }


def _option(raw, where):
    _object(raw, where, ("label", "recommended", "spec_after", "loses"))
    label = _line(raw["label"], f"{where}.label")
    if "|" in label:
        raise TriageError(f"{where}.label: must not contain '|', which Orca reads as the start of a hint")
    if not isinstance(raw["recommended"], bool):
        raise TriageError(f"{where}.recommended: must be true or false")
    return {"label": label, "recommended": raw["recommended"],
            **{key: _text(raw[key], f"{where}.{key}") for key in ("spec_after", "loses")}}


def _happens(raw, where):
    _object(raw, where, ("basis", "text"))
    if raw["basis"] not in verification_text.HAPPENS_BASES:
        raise TriageError(f"{where}.basis: must be one of {', '.join(verification_text.HAPPENS_BASES)}, "
                          f"got {raw['basis']!r}")
    text = _line(raw["text"], f"{where}.text")
    if len(text) > MAX_ASK:
        raise TriageError(f"{where}.text: must be under {MAX_ASK + 1} characters, got {len(text)}; put the rest in "
                          "background")
    return {"basis": raw["basis"], "text": text}


def parse_question(raw, where):
    """Checks one question on its own and returns it normalized, or raises TriageError."""
    _object(raw, where, QUESTION_KEYS, QUESTION_OPTIONAL_KEYS)
    return {**_parse_saved_question({k: v for k, v in raw.items() if k != "happens"}, where),
            "happens": _happens(raw["happens"], f"{where}.happens")}


def _parse_saved_question(raw, where):
    _object(raw, where, SAVED_QUESTION_KEYS, QUESTION_OPTIONAL_KEYS)
    ask = _line(raw["ask"], f"{where}.ask")
    if not ask.endswith(("?", "\uff1f")):
        raise TriageError(f"{where}.ask: must end in a question mark")
    if len(ask) > MAX_ASK:
        raise TriageError(f"{where}.ask: must be under {MAX_ASK + 1} characters, got {len(ask)}")

    examples = [_example(e, f"{where}.examples[{i}]")
                for i, e in enumerate(_list(raw["examples"], f"{where}.examples", 2))]
    if examples[0]["findings"]:
        raise TriageError(f"{where}.examples[0].findings: must be empty; the first example is the normal behavior")
    if not any(e["findings"] for e in examples):
        raise TriageError(f"{where}.examples: at least one example after the first must name its findings")

    options = [_option(o, f"{where}.options[{i}]")
               for i, o in enumerate(_list(raw["options"], f"{where}.options", 2, MAX_OPTIONS))]
    if sum(o["recommended"] for o in options) != 1:
        raise TriageError(f"{where}.options: exactly one must be recommended")
    if len({o["label"] for o in options}) != len(options):
        raise TriageError(f"{where}.options: labels must be unique")

    common_spec = raw.get("common_spec", "")
    question = {
        "ask": ask,
        "premise": _texts(raw["premise"], f"{where}.premise", 1, 2),
        "background": _texts(raw.get("background", []), f"{where}.background"),
        "decision_ids": _texts(raw["decision_ids"], f"{where}.decision_ids"),
        "changeable": _text(raw["changeable"], f"{where}.changeable"),
        "examples": examples,
        "common_spec": common_spec if common_spec == "" else _text(common_spec, f"{where}.common_spec"),
        "options": options,
        "recommend_reason": _text(raw["recommend_reason"], f"{where}.recommend_reason"),
        "details": _texts(raw.get("details", []), f"{where}.details"),
    }
    for i in range(len(options)):
        length = len(verification_text.option_label(question, i))
        if length > MAX_OPTION_LABEL:
            raise TriageError(f"{where}.options[{i}].label: must be within {MAX_OPTION_LABEL} characters with its "
                              f"letter, got {length}")
    return question


def question_findings(question):
    return [fingerprint for example in question["examples"] for fingerprint in example["findings"]]


# ---------------------------------------------------------------- the log

def _parse_line(raw):
    if not isinstance(raw, dict) or raw.get("type") not in (ASKED, ANSWERED_LINE):
        raise TriageError(f"line must be an object with type {ASKED!r} or {ANSWERED_LINE!r}")
    asked = raw["type"] == ASKED
    keys = LINE_KEYS + (("target_sha", "artifact") if asked else ("option", "text"))
    missing = [key for key in keys if key not in raw]
    if missing:
        raise TriageError(f"missing required key(s): {', '.join(missing)}")
    crazy_diamond.check_log_head(raw)
    if not isinstance(raw["id"], str) or not ID_RE.fullmatch(raw["id"]):
        raise TriageError(f"id must be Q and a number, got {raw['id']!r}")
    line = {key: raw[key] for key in keys}
    if asked:
        crazy_diamond.check_log_source(raw)
        fields = {key: raw[key] for key in SAVED_QUESTION_KEYS + QUESTION_OPTIONAL_KEYS if key in raw}
        happens = {"happens": _happens(raw["happens"], "question.happens")} if "happens" in raw else {}
        return {**line, **_parse_saved_question(fields, "question"), **happens}
    option, text = raw["option"], raw["text"]
    if option is None and text is None:
        raise TriageError("an answer needs an option or a text")
    if option is not None and (isinstance(option, bool) or not isinstance(option, int) or option < 0):
        raise TriageError(f"option must be null or the index of an option, got {option!r}")
    if text is not None:
        _text(text, "text")
    actor = raw.get("actor", OWNER)
    if actor not in (OWNER, WORKER):
        raise TriageError(f"actor must be {OWNER} or {WORKER}, got {actor!r}")
    if actor == WORKER and (option is not None or text is None):
        raise TriageError("a worker closes a question with a text and no option")
    return {**line, "actor": actor}


def read_log(path):
    """The valid lines of verifier-questions.jsonl. Warns about and skips any other line."""
    option_counts = {}

    def parse(raw):
        line = _parse_line(raw)
        key = (line["repo"], line["pr_number"], line["id"])
        if line["type"] == ASKED:
            if key in option_counts:
                raise TriageError(f"{line['id']} is already asked on this PR")
            option_counts[key] = len(line["options"])
        elif key not in option_counts:
            raise TriageError(f"{line['id']} is not asked on this PR")
        elif line["option"] is not None and line["option"] >= option_counts[key]:
            raise TriageError(f"{line['id']} has no option {line['option']}")
        return line

    return crazy_diamond.read_jsonl(path, "verifier question line", parse)


def _decided_after(question, entries):
    """Whether a triage record later than the question decides the finding that entries, in log order, are about.

    recorded_at has one-second resolution, so it cannot order a record against a question of the same second. The
    question's own needs_human record can: it has the question's recorded_at, and every line after it is later. A
    run that died before writing that record leaves only the clock, and then a tie keeps the question open."""
    own = [i for i, e in enumerate(entries)
           if e["disposition"] == NEEDS_HUMAN and e["recorded_at"] == question["recorded_at"]]
    if own:
        later = entries[own[-1] + 1:]
    else:
        asked_at = parse_iso_timestamp(question["recorded_at"])
        later = [e for e in entries if parse_iso_timestamp(e["recorded_at"]) > asked_at]
    return any(e["disposition"] not in (NEEDS_HUMAN, NOT_TRIAGED) for e in later)


def fold(lines, entries):
    """Every question of the lines, oldest first. entries are the triage records.

    Each has its latest answer or None, owner_answered_at (when the owner first answered it, or None), undecided (its
    findings with no later question or decision), and its state."""
    questions, last_asked, records = {}, {}, {}
    for line in lines:
        repo, pr_number, qid = line["repo"], line["pr_number"], line["id"]
        if line["type"] == ASKED:
            question = {key: value for key, value in line.items() if key not in ("schema_version", "type")}
            questions[repo, pr_number, qid] = {**question, "answer": None, "owner_answered_at": None}
            for fingerprint in question_findings(line):
                last_asked[repo, pr_number, fingerprint] = qid
        else:
            question = questions[repo, pr_number, qid]
            question["answer"] = {key: line[key] for key in ("recorded_at", "option", "text", "actor")}
            if line["actor"] == OWNER and question["owner_answered_at"] is None:
                question["owner_answered_at"] = line["recorded_at"]
    for entry in entries:
        records.setdefault((entry["repo"], entry["pr_number"], entry["fingerprint"]), []).append(entry)

    def closed(question, fingerprint):
        key = (question["repo"], question["pr_number"], fingerprint)
        return last_asked[key] != question["id"] or _decided_after(question, records.get(key, []))

    for question in questions.values():
        question["undecided"] = [fp for fp in question_findings(question) if not closed(question, fp)]
        if question["answer"]:
            question["state"] = ANSWERED
        else:
            question["state"] = OPEN if question["undecided"] else SETTLED
    return list(questions.values())


def open_questions(questions, repo, pr_number):
    return [q for q in questions if (q["repo"], q["pr_number"], q["state"]) == (repo, pr_number, OPEN)]


def render_needs_you(artifacts_dir, repo, pr_number, questions):
    """The comment for these questions. It leaves out the folded background when Orca would refuse the length."""
    verified = crazy_diamond.read_verified_pr(artifacts_dir, repo, pr_number)
    with_context = [(q, crazy_diamond.question_context(artifacts_dir, q, verified.numbers)) for q in questions]
    comment = verification_text.render_needs_you(repo, pr_number, with_context, verified.title)
    if len(comment) > MAX_COMMENT:
        comment = verification_text.render_needs_you(repo, pr_number, with_context, verified.title, background=False)
    return comment


# ---------------------------------------------------------------- one worker's round

def _record(raw, where):
    _object(raw, where, ("fingerprint", "disposition", "reason"), ("commit_sha", "detail"))
    disposition = raw["disposition"]
    if disposition not in RECORD_DISPOSITIONS:
        raise TriageError(f"{where}.disposition: must be one of {', '.join(RECORD_DISPOSITIONS)}, got {disposition!r}; "
                          "a finding the owner must decide goes in a question")
    if disposition != "fixed" and raw.get("commit_sha") is not None:
        raise TriageError(f"{where}.commit_sha: only for fixed")
    return {"fingerprint": _fingerprint(raw["fingerprint"], f"{where}.fingerprint"), "disposition": disposition,
            "reason": raw["reason"], "commit_sha": raw.get("commit_sha"), "detail": raw.get("detail")}


def _check_coverage(used, labels, left):
    """used are the fingerprints of the input, labels every finding of the artifact, left the ones a round must cover."""
    def named(fingerprints):
        return "".join(f"\n  {fp} {labels[fp]['file']}: {labels[fp]['summary']}" if fp in labels else f"\n  {fp}"
                       for fp in fingerprints)

    foreign = [fp for fp in dict.fromkeys(used) if fp not in labels]
    if foreign:
        raise TriageError(f"not a finding of the artifact:{named(foreign)}")
    repeated = [fp for fp in dict.fromkeys(used) if used.count(fp) > 1]
    if repeated:
        raise TriageError(f"in the input more than once:{named(repeated)}")
    missing = [fp for fp in left if fp not in used]
    if missing:
        raise TriageError("not in the input; put each in a question, in records, or, when its fix did not land, in "
                          f"not_landed:{named(missing)}")


def plan_round(raw, artifacts_dir, repo, pr_number, target_sha, lines, entries):
    """Checks a worker's whole round against the artifact and the logs, and returns the lines to append to each,
    (questions, triage entries), or raises TriageError."""
    _object(raw, "input", ("questions", "records"), ("not_landed",))
    questions = [parse_question(q, f"questions[{i}]") for i, q in enumerate(_list(raw["questions"], "questions"))]
    records = [_record(r, f"records[{i}]") for i, r in enumerate(_list(raw["records"], "records"))]
    too_long = [problem for i, r in enumerate(records)
                if (problem := crazy_diamond.reason_too_long(r["reason"], f"records[{i}].reason", "detail"))]
    if too_long:
        raise TriageError("\n".join(too_long))
    not_landed = [_fingerprint(fp, f"not_landed[{i}]")
                  for i, fp in enumerate(_list(raw.get("not_landed", []), "not_landed"))]

    found = crazy_diamond.read_verifier_artifact(artifacts_dir, repo, pr_number, target_sha) if artifacts_dir else None
    if found is None:
        raise TriageError(f"no valid verifier artifact for {repo}#{pr_number} at {target_sha}")
    artifact, _, blocking, suggestions = found
    source = {"repo": repo, "pr_number": pr_number, "target_sha": target_sha, "artifact": artifact}
    context = crazy_diamond.question_context(artifacts_dir, source, {})

    recorded = {e["fingerprint"] for e in entries if e["disposition"] != NOT_TRIAGED
                and (e["repo"], e["pr_number"], e["target_sha"]) == (repo, pr_number, target_sha)}
    left = [f["fingerprint"] for found_left in
            crazy_diamond.left_to_handle(repo, pr_number, blocking, suggestions, entries)
            for f in found_left if f["fingerprint"] not in recorded]
    used = [fp for q in questions for fp in question_findings(q)] + [r["fingerprint"] for r in records] + not_landed
    _check_coverage(used, context["findings"], left)

    head = {"schema_version": crazy_diamond.TRIAGE_SCHEMA_VERSION, "recorded_at": crazy_diamond.now_iso(), **source}
    last_id = max((int(line["id"][1:]) for line in lines if (line["repo"], line["pr_number"]) == (repo, pr_number)),
                  default=0)
    asked, waiting = [], []
    for i, question in enumerate(questions):
        unknown = [d for d in question["decision_ids"] if d not in context["decisions"]]
        if unknown:
            raise TriageError(f"questions[{i}].decision_ids: not in spec.decisions of the artifact: {', '.join(unknown)}")
        line = {**head, "type": ASKED, "id": f"Q{last_id + 1 + i}", **question}
        # The title, the purpose, and the impact come from the artifact, so the worker cannot shorten them.
        own = {**context, "purpose": "", "production_impact": ""}
        length = verification_text.visible_length(verification_text.render_needs_you(repo, pr_number, [(line, own)]))
        if length > MAX_QUESTION_VISIBLE:
            raise TriageError(f"questions[{i}]: the owner would read {length} characters before unfolding anything, and "
                              f"the limit is {MAX_QUESTION_VISIBLE}; move text to background or details")
        asked.append(line)
        waiting += [{"fingerprint": fp, "disposition": NEEDS_HUMAN, "reason": f"{line['id']}: {line['ask']}",
                     "commit_sha": None} for fp in question_findings(line)]

    severity = {f["fingerprint"]: name for name, findings in
                ((crazy_diamond.SUGGESTION, suggestions), (crazy_diamond.BLOCKING, blocking)) for f in findings}
    new_entries = []
    for record in waiting + records:
        try:
            new_entries.append(crazy_diamond.validate_triage_entry(
                {**head, **record, "severity": severity.get(record["fingerprint"]), "actor": "worker"}))
        except TriageError as e:
            raise TriageError(f"record of {record['fingerprint']}: {e}") from None

    still_open = open_questions(fold(lines + asked, entries + new_entries), repo, pr_number)
    length = len(render_needs_you(artifacts_dir, repo, pr_number, still_open))
    if asked and (len(still_open) > MAX_OPEN_QUESTIONS or length > MAX_COMMENT):
        raise TriageError(f"{repo}#{pr_number} would have {len(still_open)} open questions in {length} characters, and "
                          f"the limits are {MAX_OPEN_QUESTIONS} and {MAX_COMMENT}; close each one whose subject is gone "
                          "with answer-question --actor worker --answer, or merge the new ones: "
                          f"{', '.join(q['id'] for q in still_open)}")
    return asked, new_entries
