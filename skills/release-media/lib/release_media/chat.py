"""Asking the owner and hearing the answer, through the chat verbs of `ai-integration`.

A pressed button posts its label as the person's own message, and an agent cannot post as the person
(`await-reply` counts only human messages). So a reply whose text equals a label the tool posted, and
that is the first person message after the question, is the owner's choice; nothing else is.
"""

from __future__ import annotations

import json
import os
import tempfile
from typing import Any

from .common import Refusal, ts
from .context import RunContext
from .proc import platform


def send_buttons(ctx: RunContext, text: str, buttons: list[dict[str, str]]) -> Any:
    ctx.need("chat_id")
    # The platform refuses a message without files or buttons (plain text is the agent's reply) and buttons
    # without a text: refused here first, so no command depends on a call the platform turns down.
    if not buttons or not text.strip():
        raise Refusal("MESSAGE_SHAPE", "send-message needs buttons and a text: a plain note is the agent's reply")
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as fh:
        json.dump(buttons, fh, ensure_ascii=False)
        path = fh.name
    try:
        return platform(["send-message", "--chat-id", ctx.chat_id, "--text", text, "--buttons-file", path])
    finally:
        os.unlink(path)


def first_reply(ctx: RunContext, since_iso: str, timeout_s: int) -> dict[str, Any] | None:
    """The first person message after `since_iso`, or None when nobody answered in time."""
    ctx.need("chat_id")
    data = platform(["await-reply", "--chat-id", ctx.chat_id, "--since", since_iso,
                     "--timeout", str(max(1, min(int(timeout_s), 600)))], timeout=timeout_s + 60)
    if not isinstance(data, dict) or not data.get("answered"):
        return None
    return {"message_id": data.get("message_id"), "author_id": data.get("author_id"),
            "text": (data.get("text") or "").strip(), "at": data.get("created_at")}


def verified_choice(ctx: RunContext, offer: dict[str, Any], action: str | tuple[str, ...]) -> dict[str, Any]:
    """The owner's reply to an offer, asked again now, required to be the label of `action` (or one of them).

    Asked again rather than read from the offer record: the record is memory, which a run can write;
    the chat's first person reply after the question is not.
    """
    reply = first_reply(ctx, offer["offered_at"], 1)
    actions = (action,) if isinstance(action, str) else action
    choices = [c for c in offer.get("choices", []) if c.get("action") in actions]
    if reply is None:
        raise Refusal("OFFER_UNANSWERED", f"the owner has not answered offer {offer.get('id')} yet")
    for c in choices:
        if reply["text"] == c["label"]:
            return {"choice": c, "reply": reply}
    raise Refusal("OFFER_NOT_VERIFIED",
                  f"the owner's first reply to offer {offer.get('id')} was {reply['text']!r}, not "
                  f"{' or '.join(repr(c['label']) for c in choices) or 'a ' + '/'.join(actions) + ' button'}")


def messages_after(ctx: RunContext, since_iso: str, timeout_s: float = 1,
                   done: Any = None) -> list[dict[str, Any]]:
    """The person's messages after `since_iso`, in order, each read with `await-reply --since` the last.

    `timeout_s` bounds the whole read; `done(messages)` ends it early (every subject answered).
    """
    import time
    out: list[dict[str, Any]] = []
    since = since_iso
    deadline = time.monotonic() + max(timeout_s, 1)
    while True:
        left = max(1, int(deadline - time.monotonic()))
        reply = first_reply(ctx, since, left)
        if reply is None or not reply.get("at") or (ts(reply["at"]) or ts(since)) <= ts(since):
            return out
        out.append(reply)
        since = str(reply["at"])
        if done and done(out):
            return out


def first_presses(offer: dict[str, Any], messages: list[dict[str, Any]],
                  older: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Several presses on one offer, one answer per subject (CONTRACT.md, "Several presses").

    A message counts only when its text is a label of this offer, which carries the offer's id; typed
    text in between is neither an answer nor a stop; the first press per subject wins. Once a newer
    offer superseded this one, its presses no longer count. A press of an older, superseded offer is
    reported, never counted.
    """
    labels = {c["label"]: c for c in offer.get("choices") or []}
    old_labels = {c["label"]: (o.get("id"), c) for o in older or [] for c in o.get("choices") or []}
    cut = offer.get("superseded_at")
    answers: dict[str, dict[str, Any]] = {}
    ignored: list[dict[str, Any]] = []
    late: list[dict[str, Any]] = []
    offered = ts(offer.get("offered_at"))
    for msg in messages:
        at = str(msg.get("at") or "")
        if ts(at) is None or (offered is not None and ts(at) <= offered):
            continue
        choice = labels.get(msg["text"])
        if choice is None:
            if msg["text"] in old_labels:
                oid, c = old_labels[msg["text"]]
                late.append({"offer": oid, "subject": c.get("subject"), "label": msg["text"], "at": at})
            else:
                ignored.append({"text": msg["text"][:120], "at": at, "why": "not a label of this offer"})
            continue
        if cut and ts(cut) is not None and ts(at) > ts(cut):
            late.append({"offer": offer.get("id"), "subject": choice.get("subject"), "label": msg["text"], "at": at})
            continue
        subject = choice.get("subject") or "*"
        if subject in answers:
            ignored.append({"text": msg["text"], "at": at, "why": f"{subject} was answered already"})
            continue
        answers[subject] = {"action": choice["action"], "label": msg["text"], "message_id": msg.get("message_id"),
                            "at": at}
    return {"answers": answers, "ignored": ignored, "late": late}
