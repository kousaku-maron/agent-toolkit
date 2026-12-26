"""Checks that the person who raised a finding wrote themselves that it need not be fixed in this PR.

A worker answers such a finding with wont_fix_allowed, and the reply may then be posted without asking the owner. The
sorting is the worker's judgment. refusal() checks what can be read off GitHub and Orca, every time right before a post.
Python standard library only, no I/O: the caller brings what is on GitHub now and the way to look an item up.
"""
from __future__ import annotations

import bisect
import dataclasses
import hashlib
import json
import re

from crazy_diamond import TriageError

REASON, QUOTE, CHANGED, ITEM = "reason", "quote", "changed", "item"
WAIT = "wait"


@dataclasses.dataclass(frozen=True)
class Said:
    """A submitted comment."""
    id: str
    by: tuple | None  # (account kind, login), None for a deleted account
    author: str
    body: str
    url: str


@dataclasses.dataclass(frozen=True)
class Place:
    """Everything written where a comment is, oldest first: its thread, or only itself when it is in no thread."""
    comment: str  # its id
    said: tuple   # Said

    @property
    def commenter(self):
        return next((s.by for s in self.said if s.id == self.comment), None)

    @property
    def own(self):
        """What the author of the comment wrote here."""
        return tuple(s for s in self.said if s.by and s.by == self.commenter)


def read_mark(place):
    """Changes when the commenter writes, edits, or deletes something here, and not when anybody else does."""
    said = json.dumps([(s.id, s.body) for s in place.own])
    return hashlib.sha256(said.encode()).hexdigest()[:16]


# ---------------------------------------------------------------- the quote

_CLOSERS = re.escape("」』）)】〉》］]”’\"'*_~`")
_SENTENCE_END = re.compile(rf"(?:[。．！？!?]|\.(?=[{_CLOSERS}]*(?:\s|$)))+(?:(?![{_CLOSERS}。．！？!?])|[{_CLOSERS}]+(?=\s|$))")
_LIST_MARKER = re.compile(r"^\s*(?:(?:[-*+]|\d+[.)])\s+|・\s*)")
_QUOTES = (">", "＞")
_GOES_ON = ("、", "､", ",", "，")
_CARRIES_ON = tuple("（(［[〔【※—–―")
_FULL_STOPS = "。．."
_UNSEEN = "\ufffc"
_TAG = r"</?[a-zA-Z][^<>]*>"
_MARKUP = re.compile(rf"(?:[\s*_~`\\{_UNSEEN}-]|{_TAG})*")
# What GitHub hides, shows as code, or strikes out: whole fences and HTML comments first, because the others may be in them
_NOT_SAID = (
    re.compile(r"^[ \t]*(?:(?:[-*+]|\d+[.)])[ \t]+)?(?P<fence>```+|~~~+)[^\n`]*\n.*?(?:^[ \t]*(?P=fence)[`~]*[ \t]*$|\Z)"
               r"|<!--.*?-->|^ {0,3}<!--.*\Z", re.S | re.M),
    re.compile(r"<(?P<tag>blockquote|pre|del|strike|s)\b[^<>]*>(?:(?!<(?P=tag)\b).)*?</(?P=tag)\s*>", re.S | re.I),
    re.compile(r"^[ \t]*<(?:blockquote|pre)\b.*\Z", re.S | re.M | re.I),
    re.compile(r"(?<!~)(?P<mark>~~?)(?![~\s])(?:(?!\n\s*\n).){1,2000}?(?<![~\s])(?P=mark)(?!~)", re.S))


def _said_only(text):
    """The text with the words that do not count in lines that start with >. Words between others of the same line leave a
    character that no quote has, so that what is around them stays one sentence and nobody can quote a part of it."""
    def unsaid(match):
        before = _LIST_MARKER.sub("", text[text.rfind("\n", 0, match.start()) + 1:match.start()])
        if before.strip() and text[match.end():].split("\n", 1)[0].strip():
            return _UNSEEN
        return "".join(f"\n> {line}" for line in re.sub("[<>`~]", "", match[0]).split("\n")) + "\n"
    text = text.replace("\r\n", "\n")
    for pattern in _NOT_SAID:
        found = 1
        while found:  # a tag may be in another one of its kind
            text, found = pattern.subn(unsaid, text)
    return text


def _lines(text):
    """[(line without its list marker, whether it repeats somebody else's words)]"""
    lines = [_LIST_MARKER.sub("", line).strip() for line in text.splitlines()]
    lines = ["" if _MARKUP.fullmatch(line) else line for line in lines]
    return [(line, line.startswith(_QUOTES)) for line in lines]


def _unmarked(line):
    return line.lstrip("".join(_QUOTES) + " ")


def _follows_on(rest, letters=True):
    """True when the text belongs to the sentence before it: it starts with a bracket, a dash, or a lower-case letter."""
    first = rest[_MARKUP.match(rest).end():][:1]
    return first in _CARRIES_ON or (letters and first.islower())


def _goes_on(line):
    """True when the line ends with a comma, whatever markup is after it."""
    return re.sub(_TAG, "", line).rstrip(f" \t\u3000*_~`\\{_UNSEEN}").endswith(_GOES_ON)


def _sentences(lines):
    """The sentences of the lines. A line ends one, unless it ends with a comma or the next one follows on."""
    out, open_ = [], ""
    for line in filter(None, lines):
        if out and not open_ and _follows_on(line):
            open_ = out.pop()
        at = 0
        for end in _SENTENCE_END.finditer(line):
            if _follows_on(line[end.end():], letters=bool(set(".!?") & set(end[0]))):
                continue
            out.append(f"{open_} {line[at:end.end()]}".strip())
            open_, at = "", end.end()
        open_ = f"{open_} {line[at:]}".strip()
        if open_ and not _goes_on(line):
            out.append(open_)
            open_ = ""
    return [s for s in [*out, open_] if s]


def _own_words(text):
    """The sentences of the text in runs. A line that quotes somebody ends a run; after a comma it stays in the sentence
    instead, so that what follows it does not pass for a whole one."""
    runs, lines, before = [], [], ""
    for line, quotes in _lines(_said_only(text)):
        if quotes and not _goes_on(before):
            runs.append(lines)
            lines, before = [], ""
        elif line:
            before = line + _GOES_ON[0] if quotes else line
            lines.append(before)
    return [_sentences(run) for run in [*runs, lines]]


def _plain(text):
    return "".join(text.split())


def _find(quote, sentences):
    """(the sentences the quote is in, whether it is all of them), or None"""
    plain, ends = "", []
    for sentence in sentences:
        plain += _plain(sentence)
        ends.append(len(plain))
    found, at = None, plain.find(quote)
    while at >= 0:
        stop = at + len(quote)
        first, last = bisect.bisect_right(ends, at), bisect.bisect_left(ends, stop)
        whole = at == (ends[first - 1] if first else 0) and not plain[stop:ends[last]].strip(_FULL_STOPS)
        if whole or not found:
            found = sentences[first:last + 1], whole
        at = -1 if whole else plain.find(quote, at + 1)
    return found


def _look_for(quote, place):
    """(the comment that has the quote as whole sentences or None, what is wrong or None)"""
    if not place.commenter:
        return None, "the comment or the account that wrote it is gone, so nobody can be taken at their word"
    if place.said[0].by != place.commenter:
        return None, "the comment is not by the person who raised the finding, and only they can say so"
    if not quote:
        return None, "give in `quote` the sentences where they say that it need not be fixed in this PR"
    wanted = _plain(" ".join(_unmarked(line) for line, _ in _lines(quote))).rstrip(_FULL_STOPS)
    cut = None
    for said in place.own:
        for sentences in _own_words(said.body):
            found = _find(wanted, sentences) if wanted else None
            if found and found[1]:
                return said, None
            cut = cut or (found and " ".join(found[0]))
    if cut:
        return None, f"quote the whole sentence: {cut}"
    if wanted and any(wanted in _plain("".join(
            _unmarked(line) for line, quotes in _lines(_said_only(said.body)) if quotes)) for said in place.own):
        return None, ("the quote is only in a line that starts with >, a code block, an HTML comment, or words struck out, "
                      "and none of those is what they say")
    return None, "the quote is not in what they wrote there; copy it as it is"


def quoted_in(finding, place):
    """The comment that holds the finding's quote as whole sentences, or None."""
    return _look_for(finding.get("allowed", {}).get("quote"), place)[0]


# ---------------------------------------------------------------- the work that goes elsewhere

# Most of these words also name what is there already ("the other PR has the same style"), so what follows the noun decides.
_WORK_JA = (r"(?:pr|プルリク|issue|イシュー|チケット|タスク|todo|バックログ|ブランチ|コミット|対応|機会|リリース|バージョン"
            r"|スプリント|フェーズ)")
_ELSEWHERE_JA = re.compile(
    rf"(?:別|後続|次|他|ほか|違う|後|今後|将来|新しい|新規)の?(?:(?!{_WORK_JA})[^、。]){{0,10}}{_WORK_JA}"
    r"(?!と(?!し)|は|も|や|から|の(?!ほう|方))"
    r"|(?<![種区識差性特個])別(?:で(?!す)|へ|に(?:し(?!な)|や|対応|切|分|作|立|出|回))"
    r"|(?:後続|次|(?<![前最直])後|他|ほか)(?:で(?!す)|へ|に(?:し(?!な)|や|対応|直|送|回|まわ))"
    r"|今後(?![はもと])|将来(?!(?:的に)?も)"
    r"|(?:issue|イシュー|チケット|タスク|todo|バックログ)(?:化|を?(?:作|切|立|起|登録|追加|お願い|残)"
    r"|に(?:し|お願い|積|残|まとめ|回|切|入|追加|登録|起)|で(?:お願い|管理|対応|大丈夫|ok|いい|良い|よい))"
    r"|prを?(?:分け(?!な|る必要|るほど)|分割(?!しな|は|する必要|するほど)|切り)|起票|切り出し(?!は)"
    r"|別途|別件|別出し|フォローアップ|あとで|後から|あとから|後ほど|のちほど|後日|後々|のちのち|追って|先送り|後回し"
    r"|いずれ(?![にもかの])|そのうち|次回|今度|(?:改めて|あらためて)(?!見|読|考|確認)|来週|来月|来期|明日")
_ELSEWHERE_EN = re.compile(
    r"\bfollow(?:ing)?[- ]?ups?\b"
    r"|\b(?:another|separate|later|next|different|future|subsequent)\W+(?:\w+\W+)?"
    r"(?:prs?|pull requests?|issues?|tickets?|changesets?|branch|release|version|sprint|milestone)\b"
    r"|\bnew\W+(?:\w+\W+)?(?:prs?|pull requests?|changesets?)\b"
    r"|\b(?:in|to|for|into|as|with|until)\W+(?:(?:an?|the|some)\W+)?(?:other|new)\W+(?:\w+\W+)?"
    r"(?:prs?|pull requests?|issues?|tickets?|branch|release|version|change|commit|task)\b"
    r"|\b(?:another|separate|later|next|future|subsequent) (?:change|commit|task|day|time)\b"
    r"|\b(?:file|open|create|raise|log|add|cut|make|track)(?: (?:it|this|that))?(?: (?:as|in|with))? (?:an?|another)"
    r" (?:\w+ )?(?:issue|ticket|task|todo)\b"
    r"|\b(?:defer(?:red|ring)?|postpone[sd]?|punt(?:ed)?|revisit|backlog)\b|\bafter (?:the |this |we )?(?:release|merg|launch)"
    r"|\b(?:later|afterwards?|separately|eventually|someday|some day|tomorrow|next (?:time|week|month))\b"
    r"|\bin (?:the )?future\b")


def speaks_of_elsewhere(text):
    """True when the text sends the work to another PR, issue, or time."""
    return bool(_ELSEWHERE_JA.search(_plain(text).lower()) or _ELSEWHERE_EN.search(" ".join(text.lower().split())))


# ---------------------------------------------------------------- all of it

def refusal(finding, place, read_item):
    """None when the reply about this finding may be posted by itself, or {"code", "why"}: what kept it back, and what the
    worker can do. read_item(number) raises TriageError unless that item can hold the work."""
    allowed = finding.get("allowed", {})
    if allowed.get("sorted") != WAIT or not allowed.get("why_not_act"):
        return _no(REASON, 'sort the finding first, and give in `allowed` `"sorted": "wait"` and `why_not_act`')
    said, wrong = _look_for(allowed.get("quote"), place)
    if wrong:
        return _no(QUOTE, wrong)
    if allowed.get("read") != read_mark(place):
        return _no(CHANGED, "the person wrote, edited, or deleted something there since you read it, or `read` is missing: "
                            "read the thread again with `replies.py thread`, sort the finding again, and write again")
    if "follow_up" not in allowed:
        return _no(ITEM, "give in `follow_up` the number of the Orca item that holds the work, or null when they do not send "
                         "it to another PR")
    if allowed["follow_up"] is None:
        if speaks_of_elsewhere(" ".join(s for sentences in _own_words(said.body) for s in sentences)):
            return _no(ITEM, "their comment seems to send the work to another PR, issue, or time, so give in `follow_up` the "
                             "number of an open Orca item that names the comment's URL. When they do not send it "
                             "elsewhere, leave the reply as it is, and the owner is asked")
        return None
    try:
        read_item(allowed["follow_up"])
    except TriageError as e:
        return _no(ITEM, str(e))
    return None


def _no(code, why):
    return {"code": code, "why": why}
