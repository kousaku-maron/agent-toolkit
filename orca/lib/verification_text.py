"""The Japanese text the owner reads about a verified PR: moody-blues' verification-report, crazy-diamond's
verification-triage, and the comment of its Needs you item. All of it is generated from the saved JSON.

The data shapes are in the moody-blues README ("Verification artifacts") and the crazy-diamond README
("Verifier triage"). Whoever writes that JSON checks it. These functions only read it, and an artifact saved
before a field existed renders without the part that needs the field. Python standard library only.
"""
from __future__ import annotations

import dataclasses
import re

from pr_artifact import escape_md_cell
from verification_artifacts import (
    EarlierFinding,
    artifact_findings,
    earlier_findings,
    finding_decisions,
    finding_fingerprint,
    finding_label,
    finding_numbers,
    finding_texts,
    last_status,
    parse_iso_timestamp,
    past_findings,
    said_about,
)

HAPPENS_BASES = ("fact", "guess", "not_checked")
DECLINE_RETURNS = ("by_itself", "by_release")
SOURCE_KINDS = ("owner", "design", "external", "ai", "unknown")

_SOURCE = {
    "owner": "オーナーの決定",
    "design": "設計書",
    "external": "外からの制約",
    "ai": "⚠️ **AI の判断**",
    "unknown": "❓ **不明**",
}
_DECIDED_BY = {
    "ai": "AI が決めた",
    "unknown": "誰が決めたか不明",
    "owner": "オーナーが決めた",
    "design": "設計書で決まっている",
    "external": "外からの制約",
}
_STATUS = {"resolved": "直っている", "remains": "まだ残っている", "not_checked": "確かめていない"}
_LAST_STATUS = {"resolved": "直っていた", "remains": "まだ残っていた"}
_STATUS_BY = {
    "verifier": "動かして確かめた",
    "pr_test": "PR の自動テストで確かめた",
    "code_read": "コードを読んで確かめただけ",
}
_HAPPENS_BASIS = {"fact": "確かめた事実", "guess": "推測", "not_checked": "確かめていない"}
_REVIEW_MODE = {"full": "PR 全体", "incremental": "前回からの差分"}
_VERDICT = {"pass": "合格", "fail": "不合格"}
_DISPOSITION = {
    "fixed": "直した",
    "wontfix": "見送り",
    "follow_up": "別の PR で直す",
    "false_positive": "誤検知",
    "not_triaged": "未確認",
}
_RETURNS = {"by_itself": "放っておいても戻る", "by_release": "直したコードを出すだけで戻る"}
# What a finding is now, when its latest record does not say it.
_WAITING = "オーナーの判断待ち"
_UNRECORDED = "答えた後の記録がまだない"
_MOOT = "聞く必要がなくなった"
_NO_RECORD = "扱いの記録がない"
_DECIDED = tuple(_DISPOSITION[key] for key in ("fixed", "wontfix", "follow_up", "false_positive"))
_NOT_TRIAGED = _DISPOSITION["not_triaged"]
# In the order the triage counts them.
_STATES = (*_DECIDED, _WAITING, _UNRECORDED, _MOOT, _NOT_TRIAGED, _NO_RECORD)
_AI, _OWNER = "AI の判断", "オーナーの判断"

_DETAILS_RE = re.compile(r"<details>.*?</details>", re.S)
_LINK_URL_RE = re.compile(r"\]\(https?://[^)\s]*\)")
_BLOCK_START_RE = re.compile(r"(?:#{1,6}|[-+*]|[0-9]+[.)])(?=\s|$)|>|~~~|```(?!.*`)|([-*_=])(?:\s*\1)*$")
_SENTENCE_END_RE = re.compile(r"。|\.(?=\s|$)")
# A "<" that can start HTML. One before a URL in <> is a link.
_HTML_RE = re.compile(r"<(?=[A-Za-z/!?])(?!https?://[^\s<>]*>)")
# A zero-width space after "<" keeps it from starting HTML and looks the same. "&lt;" would show as it is in code, and
# text that may be broken does not say for sure where its code is.
_NO_HTML = "<\u200b"


# ---------------------------------------------------------------- Markdown parts

def _safe(text):
    """Text that cannot open or close HTML in the report, such as a fold."""
    return _HTML_RE.sub(_NO_HTML, str(text))


def _line(text):
    """Text for a heading, a paragraph, or a list item, which a newline would end. It cannot start another block."""
    line = " ".join(_safe(text).split())
    start = _BLOCK_START_RE.match(line)
    if not start:
        return line
    # A number needs the escape at its period.
    at = start.end() - 1 if line[0].isdigit() else 0
    return f"{line[:at]}\\{line[at:]}"


def _bold(text):
    """Bold text. Put a space or the end of the line after it, or Markdown may not close it after a 。."""
    return f"**{_line(str(text).replace('**', ''))}**"


def _link_text(text):
    """Text for a link. Outside its code spans, a bracket or a lone backtick would break the link."""
    parts = re.split(r"(`[^`]+`)", " ".join(str(text).split()))
    return "".join(part if i % 2 else re.sub(r"([\\\[\]`])", r"\\\1", part).replace("<", "&lt;")
                   for i, part in enumerate(parts))


def _quote(text):
    """Markdown the verifier wrote, in a quote, which ends whatever block the text leaves open."""
    return [f"> {line}".rstrip() for line in _safe(text).splitlines()]


def _table(head, rows):
    return [
        "| " + " | ".join(head) + " |",
        "| " + " | ".join("---" for _ in head) + " |",
        *("| " + " | ".join(escape_md_cell(_safe(cell).replace(f"{_NO_HTML}br>", "<br>")) for cell in row) + " |" for row in rows),
        "",
    ]


def _details(title, body):
    return ["<details>", f"<summary>{title}</summary>", "", *body, "", "</details>", ""]


def _bullets(items):
    return [*(f"- {_line(item)}" for item in items), ""] if items else []


def _pr_link(repo, pr_number, title=""):
    text = f"#{pr_number} {_link_text(title)}".rstrip()
    return f"[{text}](https://github.com/{repo}/pull/{pr_number})"


def _location(finding):
    path, line = " ".join(_safe(finding.get("file") or "").split()), finding.get("line")
    return f"`{path}:{line}`" if line is not None else f"`{path}`"


def _time(value):
    """A recorded time, short when it is in UTC."""
    text = str(value).strip()
    at = parse_iso_timestamp(text)
    if at is None or not text.endswith(("Z", "z", "+00:00")):
        return _line(text)
    return at.strftime("%Y-%m-%d %H:%M UTC")


def _count_and_names(names):
    return f"{len(names)} 件" + (f"（{'、'.join(names)}）" if names else "")


def _source_ref(source):
    return f"[{_link_text(source['ref'])}]({source['url']})" if source.get("url") else source["ref"]


def _source(decision):
    source = decision["source"]
    date = f"（{source['date']}）" if source.get("date") else ""
    return f"{_SOURCE[source['kind']]}{date}<br>{_source_ref(source)}"


def _decision_table(decisions):
    return _table(
        ["決めごと", "値や条件", "理由", "出どころ"],
        [(d["topic"], d["value"], d["reason"], _source(d)) for d in decisions],
    )


def _step_table(steps):
    return _table(["いつ", "何が起きるか"], [(s["when"], s["what"]) for s in steps])


def visible_length(markdown):
    """The characters a reader meets before unfolding anything, without the URLs of links."""
    return len(_LINK_URL_RE.sub("]", _DETAILS_RE.sub("", markdown)).strip())


# ---------------------------------------------------------------- verification-report

def _severity_counts(artifact):
    severities = [f.get("severity") for f in artifact_findings(artifact)]
    return severities.count("blocking"), severities.count("suggestion")


def _numbered(artifact, numbers):
    """[(name, finding)] of the artifact in the order of the numbers."""
    findings = sorted(artifact_findings(artifact), key=lambda f: numbers[finding_fingerprint(f)])
    return [(f"指摘{numbers[finding_fingerprint(f)]}", f) for f in findings]


def _open_blocking(past):
    """What the verdict does not say: the blocking findings of earlier runs nobody has seen solved in this run."""
    blocking = [p for p in past if p.found.finding.get("severity") == "blocking"]
    remains = [p.name for p in blocking if p.entry["status"] == "remains"]
    unknown = [p for p in blocking if p.entry["status"] == "not_checked"]
    text = f"マージを止める過去の指摘 {_count_and_names(remains)}が残っている。" if remains else ""
    if unknown:
        solved = all(p.last and p.last[1]["status"] == "resolved" for p in unknown)
        text += (f"マージを止める過去の指摘 {_count_and_names([p.name for p in unknown])}を、今回は確かめていない"
                 + ("（前に確かめたときは直っていた）。" if solved else "。"))
    return text


def _result_line(artifact, findings, past):
    blocking = [name for name, f in findings if f["severity"] == "blocking"]
    unsolved = _open_blocking(past)
    also = ("また、" if blocking else "ただし、") if unsolved else ""
    text = _bold(f"結果: {'不合格' if blocking else '合格'}。{also}{unsolved}")
    text += f" 今回の指摘は、マージを止めるもの {_count_and_names(blocking)}、止めないもの {len(findings) - len(blocking)} 件。"
    if not artifact["skills_run"]:
        text += "今回のコミットは base ブランチの取り込みだけなので、検証は何も流していない。"
    elif artifact.get("review_mode") == "incremental":
        text += "今回は、前回の検証からの変更分だけを検証した。"
    return text + (f"過去の指摘は {len(past)} 件。" if past else "")


def _impact_line(text):
    """production_impact with its first sentence in bold. A period inside a code span ends no sentence."""
    text = _line(text)
    end = next((m.end() for m in _SENTENCE_END_RE.finditer(text) if text.count("`", 0, m.end()) % 2 == 0), len(text))
    return f"{_bold(f'今の本番への影響: {text[:end]}')} {text[end:].strip()}".rstrip()


def _behavior_lines(spec):
    lines = ["## この PR でできるようになること", "", _line(spec["purpose"]), ""]
    if spec["example"]:
        lines += [f"例: {_line(spec['example']['situation'])}", ""]
        lines += [*(f"{i}. {_line(step)}" for i, step in enumerate(spec["example"]["steps"], 1)), ""]
    if spec["note"]:
        lines += [_line(spec["note"]), ""]
    return lines


def _money_lines(spec):
    """What costs users money by design, so no finding says it. Each comes with its condition, without which a reader
    takes the loss for what always happens."""
    rows = [row for row in spec["exceptions"] if row.get("money_loss")]
    if not rows:
        return []
    return ["**利用者のお金に損が出る動き（設計どおり）**", "",
            *(f"- **いつ**: {_line(row['when'])} → {_line(row['money_loss'])}" for row in rows), ""]


def _decision_and_who(decision):
    text = decision.get("summary") or f"{decision['topic']}: {decision['value']}"
    return f"{_line(text).rstrip('。')}（{_DECIDED_BY[decision['source']['kind']]}）"


def _own_summary(label):
    """The summary of a finding whose heading is another text."""
    title, summary = label.get("title"), " ".join(label["summary"].split())
    return [f"もとの要約: {_line(summary)}"] if title and title != summary else []


def _run(artifact):
    return f"{_time(artifact['created_at']).split(' ')[0]} の検証（`{artifact['target_sha'][:12]}`）"


def _effect(finding):
    return "マージを止める指摘" if finding.get("severity") == "blocking" else "マージを止めない指摘"


def _finding_lines(name, finding, decisions, found_in=None):
    """A finding as the run that raised it saw it. found_in is the artifact of that run when it is an earlier one."""
    lines, at = [f"### {name}. {_line(finding['title'] or finding['summary'])}", ""], ""
    if found_in:
        lines.append(f"- **見つけた検証**: {_run(found_in)}。そのときは、{_effect(finding)}だった。")
        at = f"（`{found_in['target_sha'][:12]}` の時点）"
    lines += [f"- **いつ起きるか**: {_line(finding['situation'])}", f"- **何が起きるか**: {_line(finding['impact'])}"]
    if finding.get("cause"):
        lines.append(f"- **原因**: {_line(finding['cause'])}")
    if decisions:
        lines.append(f"- **もとの決めごと**: {_decision_and_who(decisions[0])}")
    lines.append(f"- **直し方の案**: {_line(finding['proposed_fix'])}")
    body = [f"場所: {_location(finding)}"]
    for summary in _own_summary(finding):
        body += ["", summary]
    if decisions[1:]:
        body += ["", "ほかに関係する決めごと:", "", *(f"- {_decision_and_who(d)}" for d in decisions[1:])]
    if str(finding.get("failure_path") or "").strip():
        body += ["", *_quote(finding["failure_path"])]
    return [*lines, "", *_details(f"場所と再現の細部{at}", body)]


def _findings_lines(findings, decisions):
    blocking = [(name, f) for name, f in findings if f["severity"] == "blocking"]
    others = [(name, f) for name, f in findings if f["severity"] != "blocking"]
    if blocking and others:
        sections = [(f"マージを止める指摘（{len(blocking)}件）", blocking), (f"マージを止めない指摘（{len(others)}件）", others)]
    elif findings:
        every = "どれも" if len(findings) > 1 else ""
        effect = "マージを止める" if blocking else "マージは止めない"
        sections = [(f"指摘（{len(findings)}件、{every}{effect}）", findings)]
    else:
        sections = []
    lines = []
    for heading, members in sections:
        lines += [f"## {heading}", ""]
        for name, finding in members:
            lines += _finding_lines(name, finding, [decisions[i] for i in finding["decision_ids"]])
    return lines


@dataclasses.dataclass(frozen=True)
class _Past:
    """A finding of an earlier run that this one does not raise again."""
    name: str
    entry: dict  # of past_findings
    found: EarlierFinding
    last: tuple  # last_status before this run, or None
    said: list   # said_about, with this run


def _past_of(artifact, earlier):
    """The past_findings of artifact by number. earlier are the older artifacts of the PR."""
    found = {e.fingerprint: e for e in earlier_findings(earlier)}
    before, said = said_about(earlier), said_about([*earlier, artifact])
    return [_Past(f"指摘{found[fp].number}", e, found[fp], last_status(before[fp]), said[fp])
            for e in artifact["past_findings"] for fp in [e["fingerprint"]]]


def _past_lines(past):
    """The past findings as they were when they were raised. This part leaves what became of them to the triage, so
    that it stays the same whatever a later run or a fix does."""
    if not past:
        return []
    lines = [f"## 過去の指摘（{len(past)}件）", "",
             "前の検証で見つけて、今回の指摘には載っていないもの。どれも見つけた時点の内容で、"
             "その後どうなったかは「指摘の仕分け」にある。", ""]
    for p in past:
        first = {**p.found.first, **finding_label(p.found.first), **finding_texts(p.said)}
        lines += _finding_lines(p.name, first, finding_decisions(p.said) or [], p.found.found_in)
    return lines


def _run_lines(artifact, earlier):
    """Every run of the PR, newest first."""
    rows = []
    for run in (artifact, *earlier):
        scope = ("なし（base の取り込みだけ）" if run.get("skills_run") == [] else
                 _REVIEW_MODE.get(str(run.get("review_mode")), "-"))
        rows.append([_time(run["created_at"]) + ("（今回）" if run is artifact else ""), f"`{run['target_sha'][:12]}`",
                     scope, _VERDICT.get(str(run.get("verdict")), "-"), *map(str, _severity_counts(run))])
    return [f"## 検証の記録（{len(rows)}回）", "",
            *_table(["日時", "コミット", "範囲", "結果", "マージを止める指摘", "止めない指摘"], rows)]


def render_verification_report(artifact, history=()):
    """The verification-report of a normalized artifact. history is every artifact of the PR, newest first."""
    # write-artifact dates each artifact after every saved one. A copy of the same commit can be among those.
    earlier = [a for a in history if (a["target_sha"].lower(), a["created_at"]) !=
               (artifact["target_sha"].lower(), artifact["created_at"])]
    findings = _numbered(artifact, finding_numbers([*earlier, artifact]))
    past = _past_of(artifact, earlier)

    lines = [
        "# 検証レポート",
        "",
        f"対象: {_pr_link(artifact['repo'], artifact['pr_number'], artifact['pr_title'])}",
        "",
        _result_line(artifact, findings, past),
        "",
        _impact_line(artifact["production_impact"]),
        "",
    ]
    if artifact["before_release"]:
        lines += [f"**リリース前に人が確かめること**: {_line(artifact['before_release'])}", ""]
    lines += _money_lines(artifact["spec"])
    lines += _behavior_lines(artifact["spec"])
    lines += _findings_lines(findings, {d["id"]: d for d in artifact["spec"]["decisions"]})
    lines += _past_lines(past)
    lines += _run_lines(artifact, earlier)
    return "\n".join(lines)


# ---------------------------------------------------------------- questions to the owner

def ask_line(question):
    """The question with its id, which also keeps two questions in the same words apart."""
    return f"{question['id']}. {question['ask']}"


def option_label(question, index):
    """The label of an option with its letter. It is also the text of its quick-reply button."""
    return f"{chr(ord('A') + index)}. {question['options'][index]['label']}"


def _question_findings(question):
    return [fingerprint for example in question["examples"] for fingerprint in example["findings"]]


def recommended_index(question):
    return next(i for i, option in enumerate(question["options"]) if option["recommended"])


def _question_finding(finding):
    name = f"指摘{finding['number']}. " if finding["number"] else ""
    return f"{name}{finding['summary']}（{_location(finding)}）"


def _question_background(question, context):
    normal, *_ = question["examples"]
    rules = [context["decisions"][i] for i in question["decision_ids"] if i in context["decisions"]]
    findings = [context["findings"][fp] for fp in _question_findings(question) if fp in context["findings"]]
    lines = [f"**ふだんの動き: {_line(normal['title'])}**", "", *_step_table(normal["steps"])]
    if question["background"]:
        lines += ["**背景**", "", *_bullets(question["background"])]
    lines += ["**関係するルールと、変えられるか**", "", _line(question["changeable"]), ""]
    if rules:
        lines += _decision_table(rules)
    lines += ["**技術の細部**", ""]
    lines += _bullets([*question["details"], *(_question_finding(f) for f in findings)])
    return lines


def _question_lines(question, context, level, intro=(), background=True):
    """One question: what the owner needs to choose, then the background, folded."""
    lines = [f"{'#' * level} {_safe(ask_line(question))}", "", *intro, *_bullets(question["premise"])]
    happens = question.get("happens")
    if happens:
        lines += [f"**実際に起きるか（{_HAPPENS_BASIS[happens['basis']]}）**: {_line(happens['text'])}", ""]
    lines += ["**起きること**", ""]
    for example in question["examples"][1:]:
        lines += [_line(example["title"]), "", *_bullets([f"{s['when']}: {s['what']}" for s in example["steps"]])]
    if context["production_impact"]:
        lines += [f"**今の影響**: {_line(context['production_impact'])}", ""]
    lines += ["**選択肢**", ""]
    if question["common_spec"]:
        lines += [_line(question["common_spec"]), ""]
    best = recommended_index(question)
    lines += _table(
        ["選択肢", "選んだ後の仕様", "失うもの"],
        [(f"**{option_label(question, i)}**" + ("（おすすめ）" if i == best else ""), o["spec_after"], o["loses"])
         for i, o in enumerate(question["options"])],
    )
    lines += [f"**おすすめは {chr(ord('A') + best)}**: {_line(question['recommend_reason'])}", ""]
    if not background:
        return lines
    return lines + _details("ふだんの動き、関係するルール、技術の細部", _question_background(question, context))


def render_needs_you(repo, pr_number, questions, title="", background=True):
    """The comment of the Needs you item. questions is [(question, context)], the open ones of one PR. Without
    background, it leaves out the folded parts."""
    lines = []
    for index, (question, context) in enumerate(questions):
        intro = [f"対象: {_pr_link(repo, pr_number, title)}。{_line(context['purpose'])}", ""] if index == 0 else []
        lines += _question_lines(question, context, 2, intro, background)
    return "\n".join(lines).rstrip("\n") + "\n"


# ---------------------------------------------------------------- verification-triage

def _answered_question(entry, questions):
    """The question the owner answered before entry decided its finding, or None. The newest answer counts.

    Times have one-second resolution. A worker acts on an answer after it has read it, so a tie is after."""
    at = parse_iso_timestamp(entry["recorded_at"])
    asked = [q for q in questions if q["owner_answered_at"] and entry["fingerprint"] in _question_findings(q)
             and parse_iso_timestamp(q["owner_answered_at"]) <= at]
    return max(asked, key=lambda q: parse_iso_timestamp(q["owner_answered_at"]), default=None)


def _decider(entry, questions):
    """(who decided a record of one of _DECIDED, the same with the answer it follows)."""
    if entry["actor"] == "owner":
        return _OWNER, _OWNER
    question = _answered_question(entry, questions)
    return (_OWNER, f"{_OWNER}: {question['id']} の答え") if question else (_AI, _AI)


def _commit(entry):
    return f"、`{entry['commit_sha'][:12]}`" if entry["commit_sha"] else ""


def _item(item):
    return f"{item['number']}「{_line(item['title'])}」"


def _finding_states(latest, questions):
    """{fingerprint: one of _STATES} for every finding with a record or a question."""
    states = {fp: _DISPOSITION.get(entry["disposition"], _WAITING) for fp, entry in latest.items()}
    for question in questions:
        if question["state"] == "open":
            state = _WAITING
        else:
            state = _MOOT if question["answer"] and question["answer"]["actor"] == "worker" else _UNRECORDED
        states.update(dict.fromkeys(question["undecided"], state))
    return states


def _triage_summary(states, deciders, asks, name, numbered):
    """The line that tells the owner whether to read on. deciders is {fingerprint: _AI or _OWNER} of what is decided."""
    def names(members):
        return f"（{'、'.join(map(name, members))}）"

    counts = []
    for state in _STATES:
        members = [fp for fp in states if states[fp] == state]
        if members:
            counts.append(f"{state} {len(members)} 件" + (names(members) if state != _DISPOSITION["fixed"] else ""))
    text = _bold(f"決めてほしいこと: {f'{asks} 件' if asks else 'なし'}。") + f" 指摘 {len(states)} 件のうち、{'、'.join(counts)}。"
    by_owner = [fp for fp in deciders if deciders[fp] == _OWNER]
    by_ai = [fp for fp in deciders if deciders[fp] == _AI]
    if len(deciders) == len(states) and not (by_owner and by_ai):
        every = "どれも" if len(states) > 1 else ""
        text += f"{every}{_OWNER}。" if by_owner else f"{every} {_AI}。".lstrip()
    elif deciders:
        text += "、".join([*([f"{_AI} {len(by_ai)} 件"] if by_ai else []),
                          *([f"{_OWNER} {len(by_owner)} 件{names(by_owner)}"] if by_owner else [])]) + "。"
    return text + ("番号は検証レポートと同じ。" if numbered else "")


def _answer_lines(question, states, name):
    answer = question["answer"]
    at = _time(answer["recorded_at"])
    if answer["actor"] == "worker":
        lines = [f"- **{_MOOT}**（{_AI}、{at}）: {_line(answer['text'])}"]
    else:
        option = answer["option"]
        if option is None:
            lines = [f"- **答え**（{at}）: {_line(answer['text'])}"]
        else:
            lines = [f"- **答え**（{at}）: {_bold(option_label(question, option))}",
                     f"  - 選んだ後の仕様: {_line(question['options'][option]['spec_after'])}"]
            if answer["text"]:
                lines.append(f"  - オーナーのことば: {_line(answer['text'])}")
    now = "、".join(f"{name(fp)} {'聞き直し中' if states[fp] == _WAITING else states[fp]}"
                   for fp in _question_findings(question))
    return [f"### {_line(ask_line(question))}", "", *lines, f"- **指摘の今**: {now}", ""]


def _detail_lines(entry):
    """The folded detail of a record, as a quote inside its list item."""
    return ["", *(f"  {line}" for line in _quote(entry["detail"])), ""] if entry.get("detail") else []


def _code_lines(label, text):
    """A list item with text as a code block, whose fence is longer than any in the text."""
    fence = "`" * max(3, 1 + max(map(len, re.findall(r"`+", text)), default=0))
    return [f"- **{label}**:", "", *(f"  {line}" for line in (fence, *_safe(text).splitlines(), fence)), ""]


def _grounds_lines(grounds):
    """(what the owner reads of why a worker could decline, the evidence, folded)."""
    if grounds["step"] == "not_wrong":
        why, places = "動きに間違いはない", grounds["fix_places"]
        evidence = [
            f"- **利用者**: {_line(grounds['users'])}",
            f"- **運営**: {_line(grounds['operators'])}",
            f"- **ほかのコード**: {_line(grounds['other_code'])}",
            f"- **確かめたチームの決まり**: {'、'.join(map(_line, grounds['team_rules']))}",
            f"- **直す場所**: 今 {places['now']} か所、後で直すと {places['later']} か所。{_line(places['why'])}",
        ]
    else:
        why, run = f"間違いの跡が残らない（{_RETURNS[grounds['returns']]}）", grounds["run"]
        evidence = [*_code_lines("動かしたもの", run["command"]), *_code_lines("間違っていたときの出力", run["wrong"]),
                    *_code_lines("戻ったときの出力", run["right"])]
    return [f"- **見送った理由**: {why}。{_line(grounds['seen'])}"], _details("見送りの証拠", evidence)


def _place_lines(names, latest, labels):
    lines = []
    for fingerprint, name in names.items():
        label, entry = labels[fingerprint], latest.get(fingerprint, {})
        notes = _detail_lines(entry)
        if entry.get("disposition") == "not_triaged":
            notes = [f"  - 記録: {_line(entry['reason'])}", *notes]
        if label:
            notes = [*(f"  - {summary}" for summary in _own_summary(label)), *notes]
        if label or notes:
            lines += [f"- {name}: {_location(label) if label and label['file'] else '場所の記録がない'}", *notes]
    return lines


def _earlier_lines(entries, latest, questions, name):
    """The records a later one of the same finding replaced, without those that say the same as the latest."""
    def says(entry):
        return *(entry[key] for key in ("disposition", "actor", "reason", "commit_sha")), entry.get("item")

    lines = []
    for entry in entries:
        if says(entry) == says(latest[entry["fingerprint"]]):
            continue
        if entry["disposition"] == "needs_human":
            what = "オーナーに聞いた"
        elif entry["disposition"] == "not_triaged":
            what = _NOT_TRIAGED
        else:
            what = f"{_DISPOSITION[entry['disposition']]}（{_decider(entry, questions)[1]}{_commit(entry)}）"
            what += f"。{_item(entry['item'])}" if entry.get("item") else ""
        lines += [f"- {_time(entry['recorded_at'])}、{name(entry['fingerprint'])}: {what}。{_line(entry['reason'])}",
                  *_detail_lines(entry)]
    return lines


def _checked_text(said, newest):
    """What the runs saw of a finding since it was raised. said is what said_about has for it, and newest the newest
    artifact of the PR. It may read any artifact, so a status of another shape is one nobody checked."""
    (run, entry), *before = said
    raised = [_effect(e) for _, e in said if "status" not in e]
    changed = f"最初は{raised[-1]}で、その後の検証で{raised[0]}になった。" if raised and raised[0] != raised[-1] else ""
    if "status" not in entry:
        later = "その後の検証はまだない" if run is newest else "その後の検証に、確かめた記録がない"
        return f"{_run(run)}が{'もう一度' if before else ''}指摘した。{later}。{changed}"
    at, note = f"`{run['target_sha'][:12]}`", entry.get("status_note")
    seen = last_status(said[:1])
    text = (f"{_bold(_STATUS[entry['status']])}（{_STATUS_BY[entry['checked_by']]}、{at}）。" if seen else
            f"{_bold(_STATUS['not_checked'])}（{at}）。")
    if run.get("skills_run") == []:
        text += "base ブランチの取り込みだけなので、検証を流していない。"
    elif isinstance(note, str) and note.strip():
        text += f"{_line(note).rstrip('。')}。"
    last = None if seen else last_status(before)
    if last:
        text += f"{_run(last[0])}では、{_LAST_STATUS[last[1]['status']]}（{_STATUS_BY[last[1]['checked_by']]}）。"
    return text + changed


def render_verification_triage(repo, pr_number, title, entries, questions, label_of, artifacts=()):
    """The verification-triage of one PR.

    entries are its triage records, newest first. questions is [(question, context)], newest first, each question as
    verifier_questions.fold returns it. label_of(fingerprint, target_sha) gives {"number", "file", "line", "summary", "title"}
    of the finding, as the artifact of target_sha has it if that is saved, or None when no artifact has the finding.
    artifacts are the verifier artifacts of the PR, newest first. They give what the runs saw of each finding, and the
    findings of the newest one, new and past, which may have no record.
    """
    latest = {}
    for entry in entries:
        latest.setdefault(entry["fingerprint"], entry)
    contexts, questions = questions, [q for q, _ in questions]
    asked_sha = {fp: q["target_sha"] for q in reversed(questions) for fp in _question_findings(q)}

    def label_now(fingerprint):
        return label_of(fingerprint, latest[fingerprint]["target_sha"] if fingerprint in latest
                        else asked_sha.get(fingerprint, ""))

    said = said_about(artifacts)
    past = [e["fingerprint"] for a in artifacts[:1] for e in past_findings(a) if isinstance(e.get("fingerprint"), str)]
    raised = [finding_fingerprint(f) for a in artifacts[:1] for f in artifact_findings(a)]
    states = {**dict.fromkeys([*past, *raised], _NO_RECORD), **_finding_states(latest, questions)}
    labels = {fp: label_now(fp) for fp in states}
    order = sorted(states, key=lambda fp: (labels[fp] is None, labels[fp]["number"] if labels[fp] else 0))
    states = {fp: states[fp] for fp in order}
    names = {fp: f"指摘{labels[fp]['number']}" if labels[fp] else f"`{fp}`" for fp in order}
    headings = {fp: f"{names[fp]}. {_line(labels[fp].get('title') or labels[fp]['summary'])}" if labels[fp] else names[fp] for fp in order}
    name = names.__getitem__

    opened = [(q, c) for q, c in contexts if q["state"] == "open"]
    answered = [q for q in questions if q["state"] == "answered"]
    in_open = {fp for q, _ in opened for fp in _question_findings(q)}
    unasked = [fp for fp in order if states[fp] == _WAITING and fp not in in_open]
    decided = [fp for fp in order if states[fp] in _DECIDED]
    deciders = {fp: _decider(latest[fp], questions)[0] for fp in decided}
    deciders.update({fp: _AI for fp in order if states[fp] == _MOOT})

    def checked(fingerprint):
        return ([f"- **検証で確かめた結果**: {_checked_text(said[fingerprint], artifacts[0])}"] if fingerprint in said
                else [])

    lines = [
        "# 指摘の仕分け",
        "",
        f"対象: {_pr_link(repo, pr_number, title)}",
        "",
        _triage_summary(states, deciders, len(opened) + len(unasked), name, any(labels.values())),
        "",
    ]
    if opened or unasked:
        lines += ["## 決めてほしいこと", ""]
    for index, (question, context) in enumerate(opened):
        intro = [_line(context["purpose"]), ""] if index == 0 and context["purpose"] else []
        intro += [f"対象の指摘: {'、'.join(map(name, _question_findings(question)))}", ""]
        lines += _question_lines(question, context, 3, intro)
    for fingerprint in unasked:
        lines += [f"### {headings[fingerprint]}", "", _line(latest[fingerprint]["reason"]), ""]
        lines += [*checked(fingerprint), ""] if fingerprint in said else []
    if answered:
        lines += ["## 決まったこと", ""]
        for question in answered:
            lines += _answer_lines(question, states, name)
    for fingerprint in order:
        entry, state = latest.get(fingerprint), states[fingerprint]
        why, evidence = [], []
        if fingerprint in decided:
            if entry.get("grounds"):
                why, evidence = _grounds_lines(entry["grounds"])
            if entry.get("item"):
                why = [f"- **登録したアイテム**: {_item(entry['item'])}"]
            what = f"{_bold(state)}（{_decider(entry, questions)[1]}{_commit(entry)}）。{_line(entry['reason'])}"
        elif state == _NOT_TRIAGED:
            what = f"{_bold(state)}。AI が指摘に対応できる回数の上限に先に達したので、AI はこの指摘をまだ見ていない。"
        elif state == _NO_RECORD:
            what = f"{_bold(state)}。直すか見送るかを、誰かが決めた記録がない。"
        elif fingerprint in past and fingerprint not in unasked:
            what = f"{_bold(state)}。上の「{'決めてほしいこと' if state == _WAITING else '決まったこと'}」にある。"
        else:
            continue
        lines += [f"## {headings[fingerprint]}", "", f"- **対応**: {what}", *why, *checked(fingerprint), "", *evidence]
    places = _place_lines(names, latest, labels)
    if places:
        lines += _details("場所", places)
    earlier = _earlier_lines(entries, latest, questions, name)
    if earlier:
        lines += _details("前の記録", earlier)
    return "\n".join(lines)
