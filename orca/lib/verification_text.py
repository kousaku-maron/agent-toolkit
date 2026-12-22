"""The Japanese text the owner reads about a verified PR: moody-blues' verification-report, crazy-diamond's
verification-triage, and the comment of its Needs you item. All of it is generated from the saved JSON.

The data shapes are in the moody-blues README ("Verification artifacts") and the crazy-diamond README
("Verifier triage"). Whoever writes that JSON checks it. These functions only read it, and an artifact saved
before a field existed renders without the part that needs the field. Python standard library only.
"""
from __future__ import annotations

import re

from pr_artifact import escape_md_cell

SOURCE_KINDS = ("owner", "design", "external", "ai", "unknown")
UNDECIDED_KINDS = ("ai", "unknown")
CHECKED_BY = ("verifier", "pr_test")

_SOURCE = {
    "owner": "オーナーの決定",
    "design": "設計書",
    "external": "外からの制約",
    "ai": "⚠️ **AI の判断**",
    "unknown": "❓ **不明**",
}
_CHECKED_BY = {"verifier": "検証で確かめた", "pr_test": "PR の自動テスト"}
_SEVERITY = {"blocking": "マージ前に対応を決める", "suggestion": "提案"}
_SKILL = {
    "interrogate": "interrogate（壊れる条件を探す検証）",
    "blast-radius": "blast-radius（ほかへの影響を探す検証）",
    "thermos": "thermos（コード全体の厳しいレビュー）",
}
_REVIEW_MODE = {"full": "PR 全体", "incremental": "前回からの差分"}
_DISPOSITION = {
    "fixed": "直した",
    "needs_human": "オーナーの判断待ち",
    "wontfix": "見送り",
    "false_positive": "誤検知",
    "not_triaged": "未確認",
}
_ACTOR = {"worker": "worker", "owner": "オーナー", "precheck": "precheck"}

_DETAILS_RE = re.compile(r"<details>.*?</details>", re.S)
_LINK_URL_RE = re.compile(r"\]\(https?://[^)\s]*\)")
_BLOCK_TAG_RE = re.compile(r"<(?=!--|/?(?:details|summary|pre|script|style|textarea)\b)", re.I)


# ---------------------------------------------------------------- Markdown parts

def _safe(text):
    """Text that cannot open or close an HTML block of the report, such as a fold."""
    return _BLOCK_TAG_RE.sub("&lt;", str(text))


def _line(text):
    """Text for a heading or a list item, which a newline would end."""
    return " ".join(_safe(text).split())


def _quote(text):
    """Markdown the verifier wrote, in a quote, which ends whatever block the text leaves open."""
    return [f"> {line}".rstrip() for line in _safe(text).splitlines()]


def _table(head, rows):
    return [
        "| " + " | ".join(head) + " |",
        "| " + " | ".join("---" for _ in head) + " |",
        *("| " + " | ".join(escape_md_cell(_safe(cell)) for cell in row) + " |" for row in rows),
        "",
    ]


def _details(title, body):
    return ["<details>", f"<summary>{title}</summary>", "", *body, "", "</details>", ""]


def _bullets(items):
    return [*(f"- {_line(item)}" for item in items), ""] if items else []


def _pr_link(repo, pr_number):
    return f"[#{pr_number}](https://github.com/{repo}/pull/{pr_number})"


def _location(finding):
    path, line = finding.get("file") or "", finding.get("line")
    return f"`{path}:{line}`" if line is not None else f"`{path}`"


def _source(decision):
    source = decision["source"]
    ref = f"[{source['ref']}]({source['url']})" if source.get("url") else source["ref"]
    date = f"（{source['date']}）" if source.get("date") else ""
    return f"{_SOURCE[source['kind']]}{date}<br>{ref}"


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
    severities = [f.get("severity") for f in artifact.get("findings") or [] if isinstance(f, dict)]
    return severities.count("blocking"), severities.count("suggestion")


def _result_line(artifact, has_past):
    blocking, suggestions = _severity_counts(artifact)
    incremental = artifact.get("review_mode") == "incremental"
    if blocking:
        result = f"マージ前に対応を決める指摘が {blocking} 件"
    elif incremental:
        result = "前回からの差分に、マージ前に対応を決める指摘はない"
    else:
        result = "マージ前に対応を決める指摘はない"
    text = f"**結果: {result}**（提案 {suggestions} 件）。"
    if has_past:
        text += "前回までの指摘は、下の「過去のコミットの検証」にある。"
    return text


def _spec_lines(spec):
    lines = ["## この PR の仕様", "", _line(spec["purpose"]), ""]
    if spec["flow"]:
        lines += ["### 全体の流れ", "", *_step_table(spec["flow"])]
    undecided = [d for d in spec["decisions"] if d["source"]["kind"] in UNDECIDED_KINDS]
    decided = [d for d in spec["decisions"] if d["source"]["kind"] not in UNDECIDED_KINDS]
    if undecided:
        lines += [
            "### オーナーがまだ決めていないこと（AI の判断・不明）",
            "",
            "オーナーが決めた記録がないもの。問題が見つかったものは下の指摘に載せた。残りは、違うと思ったら言ってほしい。",
            "",
            *_decision_table(undecided),
        ]
    if decided:
        lines += ["### 決定済みのこと", "", *_decision_table(decided)]
    return lines


def _finding_lines(finding, decisions):
    lines = [
        f"### {_line(finding['id'])}. {_line(finding['summary'])}",
        "",
        f"**{_SEVERITY[finding['severity']]}**",
        "",
        f"- **いつ起きるか**: {_line(finding['situation'])}",
        f"- **何が起きるか**: {_line(finding['impact'])}",
    ]
    related = [decisions[i] for i in finding["decision_ids"]]
    if related:
        lines.append("- **関係する決めごと**: "
                     + "、".join(f"{_line(d['topic'])}（{_SOURCE[d['source']['kind']]}）" for d in related))
    body = [f"場所: {_location(finding)}"]
    if finding["failure_path"].strip():
        body += ["", *_quote(finding["failure_path"])]
    return [*lines, "", *_details("場所と再現の細部", body)]


def _history_lines(artifact, history):
    current = artifact["target_sha"].lower()
    rows, past, has_past = [], [], False
    for item in history:
        sha = str(item.get("target_sha", ""))
        is_current = sha.lower() == current
        blocking, suggestions = _severity_counts(item)
        rows.append((
            item.get("created_at", ""),
            f"`{sha[:12]}`" + ("（今回）" if is_current else ""),
            _REVIEW_MODE.get(item.get("review_mode"), "-"),
            blocking,
            suggestions,
            ", ".join(item.get("skills_run") or []) or "なし",
        ))
        if is_current:
            continue
        has_past = True
        for finding in item.get("findings") or []:
            if isinstance(finding, dict):
                past.append((
                    f"`{sha[:12]}`",
                    finding.get("id", ""),
                    _SEVERITY.get(finding.get("severity"), "-"),
                    _location(finding),
                    finding.get("summary", ""),
                    (finding.get("failure_path") or "").strip() or "-",
                ))
    if not has_past:
        return []
    lines = ["## 過去のコミットの検証", "",
             *_table(["検証した日時", "コミット", "範囲", "マージ前に対応", "提案", "使った検証"], rows)]
    if past:
        lines += _details("過去の指摘", _table(["コミット", "ID", "重さ", "場所", "内容", "再現の細部"], past))
    return lines


def render_verification_report(artifact, history=()):
    """The verification-report of a normalized artifact. history is every artifact of the PR, newest first."""
    past_lines = _history_lines(artifact, history)
    checked = [f"{c['text']}（{_CHECKED_BY[c['by']]}）" for c in artifact["checked"]]
    lines = [
        "# 検証レポート",
        "",
        f"対象: {_pr_link(artifact['repo'], artifact['pr_number'])}",
        "",
        _result_line(artifact, bool(past_lines)),
        "",
        f"**今の本番への影響**: {_line(artifact['production_impact'])}",
        "",
        *_spec_lines(artifact["spec"]),
        "## 確かめたこと",
        "",
    ]
    if not artifact["skills_run"]:
        lines += ["今回のコミットは base ブランチの取り込みだけなので、検証を流していない。下は、前回までの検証で確かめたこと。", ""]
    lines += _bullets(checked) or ["なし。", ""]
    lines += ["## 確かめていないこと", "", *(_bullets(artifact["unchecked"]) or ["なし。", ""]), "## 指摘", ""]
    if artifact["findings"]:
        lines += [
            "「マージ前に対応を決める」は、壊れることを確かめたもの。「提案」は、マージを止めるほどではないか、起きるかがはっきりしないもの。",
            "",
        ]
        decisions = {d["id"]: d for d in artifact["spec"]["decisions"]}
        for finding in artifact["findings"]:
            lines += _finding_lines(finding, decisions)
    else:
        lines += ["なし。", ""]
    lines += past_lines
    scope = _REVIEW_MODE.get(artifact.get("review_mode"), "-")
    if artifact.get("previous_sha"):
        scope += f"（前回: `{artifact['previous_sha']}`）"
    lines += _details("検証の記録", [
        f"- 対象のコミット: `{artifact['target_sha']}`",
        f"- 検証した日時: {artifact['created_at']}",
        f"- 範囲: {scope}",
        f"- 使った検証: {'、'.join(_SKILL[s] for s in artifact['skills_run']) or 'なし'}",
    ])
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
    lines += _bullets([*question["details"], *(f"{f['summary']}（{_location(f)}）" for f in findings)])
    return lines


def _question_lines(question, context, level, intro=(), background=True):
    """One question: what the owner needs to choose, then the background, folded."""
    lines = [f"{'#' * level} {ask_line(question)}", "", *intro, *_bullets(question["premise"]),
             "**起きること**", ""]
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


def render_needs_you(repo, pr_number, questions, background=True):
    """The comment of the Needs you item. questions is [(question, context)], the open ones of one PR. Without
    background, it leaves out the folded parts."""
    lines = []
    for index, (question, context) in enumerate(questions):
        intro = [f"対象: {_pr_link(repo, pr_number)}。{_line(context['purpose'])}", ""] if index == 0 else []
        lines += _question_lines(question, context, 2, intro, background)
    return "\n".join(lines).rstrip("\n") + "\n"


# ---------------------------------------------------------------- verification-triage

def _finding_label(fingerprint, label):
    if not label:
        return f"`{fingerprint}`"
    return "<br>".join(part for part in (label.get("summary"), _location(label) if label.get("file") else "") if part)


def _answer_text(question):
    answer = question["answer"]
    parts = []
    if answer["option"] is not None:
        parts += [f"**{option_label(question, answer['option'])}**", question["options"][answer["option"]]["spec_after"]]
    if answer["text"]:
        parts.append(answer["text"])
    return "<br>".join(parts)


def _record_row(entry, label):
    commit = f"<br>`{entry['commit_sha'][:12]}`" if entry["commit_sha"] else ""
    return (_finding_label(entry["fingerprint"], label), _SEVERITY.get(entry["severity"], "-"),
            _DISPOSITION[entry["disposition"]] + commit, _ACTOR[entry["actor"]], entry["reason"])


def render_verification_triage(repo, pr_number, entries, questions, label_of):
    """The verification-triage of one PR.

    entries are its triage records, newest first. questions is [(question, context)], newest first, each question
    with its state ("open", "answered" or "settled"). label_of(entry) gives {"file", "line", "summary"} or None.
    """
    latest = {}
    for entry in entries:
        latest.setdefault(entry["fingerprint"], entry)
    opened = [(q, c) for q, c in questions if q["state"] == "open"]
    answered = [q for q, _ in questions if q["state"] == "answered"]
    asked = {fp for q, _ in questions for fp in _question_findings(q)}
    waiting = [e for e in latest.values() if e["disposition"] == "needs_human" and e["fingerprint"] not in asked]
    decided = [e for e in latest.values() if e["disposition"] != "needs_human"]

    lines = [
        "# 指摘の仕分け",
        "",
        f"対象: {_pr_link(repo, pr_number)}。決めてほしいことが {len(opened) + len(waiting)} 件、"
        f"ほかの指摘が {len(decided)} 件。",
        "",
    ]
    if opened or waiting:
        lines += ["## 決めてほしいこと", ""]
    for index, (question, context) in enumerate(opened):
        intro = [_line(context["purpose"]), ""] if index == 0 and context["purpose"] else []
        lines += _question_lines(question, context, 3, intro)
    if waiting:
        lines += _table(["指摘", "決めてほしい理由"],
                        [(_finding_label(e["fingerprint"], label_of(e)), e["reason"]) for e in waiting])
    if answered:
        asking = {fp for q, _ in opened for fp in _question_findings(q)}
        lines += ["## 決まったこと", "", *_table(
            ["質問", "答え", "答えた日時", "指摘の今"],
            [(ask_line(q), _answer_text(q), q["answer"]["recorded_at"], _progress(q, latest, asking))
             for q in answered],
        )]
    lines += ["## ほかの指摘の扱い", ""]
    if decided:
        lines += _table(["指摘", "重さ", "扱い", "決めた人", "理由"], [_record_row(e, label_of(e)) for e in decided])
    else:
        lines += ["なし。", ""]
    if entries:
        lines += _details("これまでの記録（新しい順）", _table(
            ["日時", "指摘", "重さ", "扱い", "決めた人", "理由", "検証したコミット"],
            [(e["recorded_at"], *_record_row(e, label_of(e)), f"`{e['target_sha'][:12]}`") for e in entries],
        ))
    return "\n".join(lines)


def _progress(question, latest, asking):
    """What became of the findings of an answered question. asking are the findings of the open questions."""
    states = []
    for fingerprint in _question_findings(question):
        entry = latest.get(fingerprint)
        if fingerprint in asking:
            state = "聞き直し中"
        elif entry is None or entry["disposition"] == "needs_human":
            state = "結果の記録はまだない"
        else:
            state = _DISPOSITION[entry["disposition"]]
        if state not in states:
            states.append(state)
    return "、".join(states)
