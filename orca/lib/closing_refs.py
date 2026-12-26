"""The issues a pull request body says it closes, as GitHub reads the closing keywords. Python standard library only."""
from __future__ import annotations

import re

_CLOSING_REF = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b:?\s+"
    r"(?:https?://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/issues/(\d+)|([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)?#(\d+))",
    re.I)
# HTML comments, fenced code, and inline code (which ends with its paragraph): GitHub reads no keyword in them.
_NOT_READ = re.compile(
    r"<!--.*?(?:-->|\Z)"
    r"|^[ ]{0,3}(`{3,}|~{3,}).*?(?:^[ ]{0,3}\1[`~]*[ \t]*$|\Z)"
    r"|(?<!`)(`+)(?!`)(?:(?!\n[ \t]*\n).)*?(?<!`)\2(?!`)",
    re.S | re.M)


def closing_refs(repository, body):
    """["OWNER/REPO#N", ...] of the issues `body` closes (Closes #12, Fixes owner/repo#3, Resolves <issue URL>), as
    spelled there; #N alone is an issue of `repository`."""
    text = _NOT_READ.sub("`", (body or "").replace("\r\n", "\n"))
    return [f"{url_repo or ref_repo or repository}#{int(url_n or ref_n)}"
            for url_repo, url_n, ref_repo, ref_n in _CLOSING_REF.findall(text)]
