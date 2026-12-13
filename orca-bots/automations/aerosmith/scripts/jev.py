"""Asks Jev, typesafe's judging model, which configured label fits a ticket.

The API key is read from cfg.jev.api_key_file and sent only in the Authorization header. No message
here includes it, and no message includes Jev's response body, which could echo the request.
"""
import http.client
import json
import urllib.error
import urllib.request

QUESTION = "この開発チケットはどれに当たるか？"
MAX_BODY_CHARS = 8000


class MissingKey(Exception):
    pass


class JevError(Exception):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib would resend the Authorization header to wherever a redirect points."""

    def redirect_request(self, *args):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def read_key(path):
    """The API key in `path`, or raises MissingKey naming the path (never the key)."""
    try:
        with open(path, encoding="utf-8") as f:
            key = f.read().strip()
    except OSError:
        key = ""
    if not key:
        raise MissingKey(f"jev.enabled is true but no typesafe API key is registered at {path}; save the key "
                         f"there (or set jev.api_key_file), or set jev.enabled to false")
    return key


def request_body(cfg, title, body):
    criteria = {lab.name: lab.description for lab in cfg.labels}
    return {"model": cfg.jev.model, "state": {"title": title, "body": body[:MAX_BODY_CHARS]},
            "questions": {"label": {"type": "choice", "instructions": QUESTION, "criteria": criteria}}}


def classify(cfg, key, title, body):
    """The label name Jev picks, or raises JevError on an HTTP error, a timeout, or an answer that is
    not one of the configured labels."""
    data = json.dumps(request_body(cfg, title, body), ensure_ascii=False).encode()
    req = urllib.request.Request(cfg.jev.url, data=data, method="POST",
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with _OPENER.open(req, timeout=cfg.jev.timeout) as r:
            answer = json.load(r)
    except urllib.error.HTTPError as e:  # a redirect lands here too, unfollowed
        raise JevError(f"HTTP {e.code}") from None
    except (OSError, ValueError, http.client.HTTPException) as e:  # timeouts, cut connections, not JSON
        raise JevError(type(e).__name__) from None
    try:
        choice = answer["answers"]["label"]["choice"]
    except (KeyError, TypeError):
        raise JevError("no answers.label.choice in the response") from None
    if cfg.label(choice) is None:
        raise JevError(f"answered {choice!r}, which is not a configured label")
    return choice
