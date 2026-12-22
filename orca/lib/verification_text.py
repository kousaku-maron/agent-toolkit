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
    PAST_STATUSES,
    EarlierFinding,
    artifact_findings,
    earlier_findings,
    finding_fingerprint,
    finding_label,
    finding_numbers,
    last_status,
    parse_iso_timestamp,
    said_about,
    standing_findings,
)

MAX_MONEY_LINES = 2
HAPPENS_BASES = ("fact", "guess", "not_checked")
SOURCE_KINDS = ("owner", "design", "external", "ai", "unknown")

_SOURCE = {
    "owner": "オーナーの決定",
    "design": "設計書",
    "external": "外からの制約",
    "ai": "⚠️ **AI の判断**",
    "unknown": "❓ **不明**",
}
# In the order the report lists them: what the owner may want to change comes first.
_DECIDED_BY = {
    "ai": "AI が決めた",
    "unknown": "誰が決めたか不明",
    "owner": "オーナーが決めた",
    "design": "設計書で決まっている",
    "external": "外からの制約",
}
_DECIDED_BY_HEADING = {
    "ai": "AI が決めたこと",
    "unknown": "誰が決めたか不明なこと",
    "owner": "オーナーが決めたこと",
    "design": "設計書で決まっていること",
    "external": "外からの制約",
}
_CHECKED_BY = {
    "verifier": "検証で動かして確かめた",
    "pr_test": "PR の自動テスト",
    "code_read": "コードを読んだだけ",
}
_STATUS = {"resolved": "直っている", "remains": "まだ残っている", "not_checked": "今回は確かめていない"}
_LAST_STATUS = {"resolved": "直っていた", "remains": "まだ残っていた"}
_STATUS_BY = {
    "verifier": "動かして確かめた",
    "pr_test": "PR の自動テストで確かめた",
    "code_read": "コードを読んで確かめただけ",
}
_SKILL = {
    "interrogate": "interrogate（壊れる条件を探す検証）",
    "blast-radius": "blast-radius（ほかへの影響を探す検証）",
    "thermos": "thermos（コード全体の厳しいレビュー）",
}
_EXCEPTIONS = "うまくいかないときの動き"
_HAPPENS_BASIS = {"fact": "確かめた事実", "guess": "推測", "not_checked": "確かめていない"}
_REVIEW_MODE = {"full": "PR 全体", "incremental": "前回からの差分"}
_DISPOSITION = {
    "fixed": "直した",
    "wontfix": "見送り",
    "false_positive": "誤検知",
    "not_triaged": "未確認",
}
# What a finding is now, when its latest record does not say it.
_WAITING = "オーナーの判断待ち"
_UNRECORDED = "答えた後の記録がまだない"
_MOOT = "聞く必要がなくなった"
_NO_RECORD = "扱いの記録がない"
_DECIDED = tuple(_DISPOSITION[key] for key in ("fixed", "wontfix", "false_positive"))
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


def _past_counts(past):
    by_status = {status: sum(p.entry["status"] == status for p in past) for status in PAST_STATUSES}
    by_status = {status: n for status, n in by_status.items() if n}
    if len(by_status) == 1:
        [status] = by_status
        return f"過去の指摘 {len(past)} 件は、{'どれも' if len(past) > 1 else ''}{_STATUS[status]}。"
    counts = [f"{_STATUS[status]}もの {n} 件" for status, n in by_status.items()]
    return f"過去の指摘 {len(past)} 件のうち、{'、'.join(counts)}。"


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
    return text + (_past_counts(past) if past else "")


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
    if spec["exceptions"]:
        rows = [{**row, "what": f"{row['what']}<br>（利用者のお金に損が出る）"} if row.get("money_loss") else row
                for row in spec["exceptions"]]
        lines += _details(f"{_EXCEPTIONS}（{len(rows)}件）", _step_table(rows))
    return lines


def _money_lines(spec):
    """What costs users money by design, so no finding says it: the first rows of the table that do, each with its
    condition, without which a reader takes the loss for what always happens."""
    rows = [row for row in spec["exceptions"] if row.get("money_loss")]
    if not rows:
        return []
    more = len(rows) - MAX_MONEY_LINES
    rest = f" ほかの {more} 件は、下の「{_EXCEPTIONS}」の表にある。" if more > 0 else ""
    return [f"**利用者のお金に損が出る動き（設計どおり）**{rest}", "",
            *(f"- **いつ**: {_line(row['when'])} → {_line(row['money_loss'])}" for row in rows[:MAX_MONEY_LINES]), ""]


def _with_note(text, note):
    return f"{_line(text).rstrip('。')}（{note}）" if note else _line(text)


def _decision_and_who(decision):
    return _with_note(decision["summary"], _DECIDED_BY[decision["source"]["kind"]])


def _own_summary(label):
    """The summary of a finding whose heading is another text."""
    title, summary = label.get("title"), " ".join(label["summary"].split())
    return [f"もとの要約: {_line(summary)}"] if title and title != summary else []


def _finding_lines(name, finding, decisions, status=(), found=(), solved=False):
    happens = "起きていたか" if solved else "起きるか"
    first, *others = [decisions[i] for i in finding["decision_ids"]] or [None]
    lines = [
        f"### {name}. {_line(finding['title'])}",
        "",
        *status,
        f"- **いつ{happens}**: {_line(finding['situation'])}",
        f"- **何が{happens}**: {_line(finding['impact'])}",
    ]
    if first:
        lines.append(f"- **もとの決めごと**: {_decision_and_who(first)}")
    lines += [f"- **直し方の案**: {_line(finding['proposed_fix'])}", *found]
    body = [f"場所: {_location(finding)}"]
    for summary in _own_summary(finding):
        body += ["", summary]
    if others:
        body += ["", "ほかに関係する決めごと:", "", *(f"- {_decision_and_who(d)}" for d in others)]
    if str(finding.get("failure_path") or "").strip():
        body += ["", *_quote(finding["failure_path"])]
    return [*lines, "", *_details("場所と再現の細部", body)]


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
            lines += _finding_lines(name, finding, decisions)
    return lines


@dataclasses.dataclass(frozen=True)
class _Past:
    """A finding of an earlier run that this one does not raise again."""
    name: str
    entry: dict  # of past_findings
    found: EarlierFinding
    last: tuple  # last_status before this run, or None


def _past_of(artifact, past):
    """The past_findings of artifact by number. past are the earlier artifacts of the PR."""
    found, said = {e.fingerprint: e for e in earlier_findings(past)}, said_about(past)
    return [_Past(f"指摘{found[e['fingerprint']].number}", e, found[e["fingerprint"]], last_status(said[e["fingerprint"]]))
            for e in artifact["past_findings"]]


def _run(artifact):
    return f"{_time(artifact['created_at']).split(' ')[0]} の検証（`{artifact['target_sha'][:12]}`）"


def _status_line(past, skills_run):
    entry, note = past.entry, past.entry["status_note"]
    by = f"（{_STATUS_BY[entry['checked_by']]}）" if entry["checked_by"] else ""
    text = f"{_bold(_STATUS[entry['status']])}{by}。"
    if not skills_run:
        text += "base ブランチの取り込みだけなので、検証を流していない。"
    elif note:
        text += f"{_line(note).rstrip('。')}。"
    if entry["status"] == "not_checked" and past.last:
        run, last = past.last
        text += f"{_run(run)}では、{_LAST_STATUS[last['status']]}（{_STATUS_BY[last['checked_by']]}）。"
    return f"- **今の状態**: {text}"


def _effect(finding):
    return "マージを止める指摘" if finding.get("severity") == "blocking" else "マージを止めない指摘"


def _past_lines(past, decisions, skills_run, triaged):
    if not past:
        return []
    where = "どう扱ったかと誰の判断かは「指摘の仕分け」にある。" if triaged else ""
    lines = [f"## 過去の指摘（{len(past)}件）", "", f"前の検証で見つけて、今回の指摘には載っていないもの。{where}", ""]
    for p in past:
        first, newest = _effect(p.found.first), _effect(p.found.finding)
        later = f"その後の検証では、{newest}になった。" if newest != first else ""
        lines += _finding_lines(p.name, {**p.found.finding, **finding_label(p.found.finding), **p.entry}, decisions,
                                status=[_status_line(p, skills_run)], solved=p.entry["status"] == "resolved",
                                found=[f"- **見つけた検証**: {_run(p.found.found_in)}。{first}だった。{later}"])
    return lines


def _decisions_lines(decisions, findings):
    by_kind = {kind: [d for d in decisions if d["source"]["kind"] == kind] for kind in _DECIDED_BY}
    by_kind = {kind: members for kind, members in by_kind.items() if members}
    if not by_kind:
        return []
    body = []
    for kind, members in by_kind.items():
        asks = " 違うと思うものがあれば教えてください。" if kind == "ai" else ""
        body += [f"**{_DECIDED_BY_HEADING[kind]}（{len(members)}件）**{asks}", ""]
        for decision in members:
            named = "、".join(name for name, f in findings if decision["id"] in f["decision_ids"])
            body.append(f"- {_with_note(decision['summary'], named)}")
        body.append("")
    body += ["**理由と出どころ**", ""]
    for decision in (d for members in by_kind.values() for d in members):
        source = decision["source"]
        date = f"（{source['date']}）" if source.get("date") else ""
        body += [f"- {_bold(decision['topic'])}: {_line(decision['value'])}",
                 f"  - 理由: {_line(decision['reason'])}",
                 f"  - 出どころ: {_line(_source_ref(source))}{date}"]
    counts = "、".join(f"{_DECIDED_BY[kind]} {len(members)}件" for kind, members in by_kind.items())
    return _details(f"この PR の決めごと（{counts}）", body)


def _checked_lines(artifact):
    checked, unchecked = artifact["checked"], artifact["unchecked"]
    body = ["**確かめたこと**", ""]
    if not artifact["skills_run"]:
        body += ["今回は検証を流していない。下は、前回までの検証で確かめたこと。", ""]
    body += _bullets([f"{c['text']}（{_CHECKED_BY[c['by']]}）" for c in checked]) or ["なし。", ""]
    body += ["**確かめていないこと**", "", *(_bullets(unchecked) or ["なし。", ""])]
    return _details(f"確かめたこと（{len(checked)}件）と、確かめていないこと（{len(unchecked)}件）", body)


def _run_lines(artifacts):
    lines = []
    for artifact in artifacts:
        blocking, suggestions = _severity_counts(artifact)
        scope = _REVIEW_MODE.get(artifact.get("review_mode"))
        lines.append("- " + "、".join([
            _time(artifact["created_at"]), f"`{artifact['target_sha'][:12]}`", *([scope] if scope else []),
            f"マージを止める指摘 {blocking} 件", f"止めない指摘 {suggestions} 件"]))
    return lines


def render_verification_report(artifact, history=()):
    """The verification-report of a normalized artifact. history is every artifact of the PR, newest first."""
    # write-artifact dates each artifact after every saved one. A copy of the same commit can be among those.
    earlier = [a for a in history if (a["target_sha"].lower(), a["created_at"]) !=
               (artifact["target_sha"].lower(), artifact["created_at"])]
    findings = _numbered(artifact, finding_numbers([*earlier, artifact]))
    past = _past_of(artifact, earlier)
    decisions = artifact["spec"]["decisions"]
    by_id = {d["id"]: d for d in decisions}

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
    lines += _findings_lines(findings, by_id)
    lines += _past_lines(past, by_id, artifact["skills_run"], bool(standing_findings(artifact, earlier)))
    by_number = sorted([*((p.name, p.entry) for p in past), *findings], key=lambda named: (len(named[0]), named[0]))
    lines += _decisions_lines(decisions, by_number)
    lines += _checked_lines(artifact)
    scope = _REVIEW_MODE.get(artifact.get("review_mode"), "-")
    if artifact.get("previous_sha"):
        scope += f"（前回: `{artifact['previous_sha']}`）"
    record = [
        f"- 対象のコミット: `{artifact['target_sha']}`",
        f"- 検証した日時: {_time(artifact['created_at'])}",
        f"- 範囲: {scope}",
        f"- 使った検証: {'、'.join(_SKILL[s] for s in artifact['skills_run']) or 'なし'}",
    ]
    if earlier:
        record += ["", f"**過去の検証（{len(earlier)}回）**", "", *_run_lines(earlier)]
    lines += _details("検証の記録", record)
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
    """(who decided a fixed, wontfix, or false_positive record, the same with the answer it follows)."""
    if entry["actor"] == "owner":
        return _OWNER, _OWNER
    question = _answered_question(entry, questions)
    return (_OWNER, f"{_OWNER}: {question['id']} の答え") if question else (_AI, _AI)


def _commit(entry):
    return f"、`{entry['commit_sha'][:12]}`" if entry["commit_sha"] else ""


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
        return tuple(entry[key] for key in ("disposition", "actor", "reason", "commit_sha"))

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
        lines += [f"- {_time(entry['recorded_at'])}、{name(entry['fingerprint'])}: {what}。{_line(entry['reason'])}",
                  *_detail_lines(entry)]
    return lines


def render_verification_triage(repo, pr_number, title, entries, questions, label_of, past=()):
    """The verification-triage of one PR.

    entries are its triage records, newest first. questions is [(question, context)], newest first, each question as
    verifier_questions.fold returns it. label_of(fingerprint, target_sha) gives {"number", "file", "line", "summary", "title"}
    of the finding, as the artifact of target_sha has it if that is saved, or None when no artifact has the finding.
    past are the fingerprints of the past findings of the newest artifact, which may have no record.
    """
    latest = {}
    for entry in entries:
        latest.setdefault(entry["fingerprint"], entry)
    contexts, questions = questions, [q for q, _ in questions]
    asked_sha = {fp: q["target_sha"] for q in reversed(questions) for fp in _question_findings(q)}

    def label_now(fingerprint):
        return label_of(fingerprint, latest[fingerprint]["target_sha"] if fingerprint in latest
                        else asked_sha.get(fingerprint, ""))

    states = {**dict.fromkeys(past, _NO_RECORD), **_finding_states(latest, questions)}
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
    if answered:
        lines += ["## 決まったこと", ""]
        for question in answered:
            lines += _answer_lines(question, states, name)
    for fingerprint in order:
        entry, state = latest.get(fingerprint), states[fingerprint]
        if fingerprint in decided:
            lines += [f"## {headings[fingerprint]}", "",
                      f"**{state}**（{_decider(entry, questions)[1]}{_commit(entry)}）", "", _line(entry["reason"]), ""]
        elif state == _NOT_TRIAGED:
            lines += [f"## {headings[fingerprint]}", "", f"**{state}**", "",
                      "AI が指摘に対応できる回数の上限に先に達したので、AI はこの指摘をまだ見ていない。", ""]
        elif state == _NO_RECORD:
            lines += [f"## {headings[fingerprint]}", "", f"**{state}**", "",
                      "直すか見送るかを、誰かが決めた記録がない。今どうなっているかは、検証レポートにある。", ""]
    places = _place_lines(names, latest, labels)
    if places:
        lines += _details("場所", places)
    earlier = _earlier_lines(entries, latest, questions, name)
    if earlier:
        lines += _details("前の記録", earlier)
    return "\n".join(lines)
