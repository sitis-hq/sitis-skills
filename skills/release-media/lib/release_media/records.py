"""The record kinds of CONTRACT.md, "Records": built on write, validated on read, `v = 1`.

Only the tool writes them, and every measured field is the tool's own measurement. A record that
fails validation is listed with its reason and never returned as data, so nothing downstream reads
a model, a size or a key out of a record the tool would not have written.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from .common import Refusal
from .roles import ROLES

V = 1
ORIGINS = ("generated", "upscaled", "resampled", "overlaid", "rendered", "legacy")
STATES = ("candidate", "approved", "replaced")  # replaced: an approved file kept when an upscale took its place
STAGES = ("concept", "select-1x1", "16x9", "9x16", "preview", "finalize", "done")
HANDOFF_RESULTS = ("ok", "upscaled", "re-rendered", "refused")
ACTIONS = ("upscale", "regenerate", "approve", "keep", "stop", "resample", "use-model", "use-option",
           # The scan's questions: is this distributor entry the song, none of them is; is this Short a
           # story Short, and the story Shorts' slots, confirmed or not.
           "none-of-these", "is-story", "not-story", "is-entry", "confirm-slots", "other-dates",
           # The links question: the owner pasted the links of what is out, and what he did not link never was.
           "links-done",
           # Which title is the song's, when the instance's name, Task 1's and the record's disagree.
           "is-title",
           # A release's recorded album the distributor no longer lists: read it as it is now.
           "album-gone")
DISTRIBUTOR = ("live", "scheduled", "in_review", "processing", "needs_fix", "rejected", "taken_down", "unknown",
               "absent", "not verified")
LEGACY_ANSWERS = ("keep", "upscale", "regenerate")
POLICY_KINDS = ("image", "music", "video")
# Roles a model generates and the owner approves; every other role is made from approved assets.
GENERATED_ROLES = ("cover-1x1-clean", "cover-16x9", "cover-9x16", "cover-9x16-preview", "scene-a", "scene-b",
                   "clip-scene-a", "clip-scene-b", "audio-final-1", "audio-final-2")
KEY = re.compile(r"^(asset|progress|offer|handoff|policy):([^:]+):([^:]+)(?::(\d+))?$")
# One record per release: what the platforms showed, and the owner's answers about old covers.
RELEASE_KEY = re.compile(r"^(publish-scan|legacy-covers):([0-9a-f-]{36})$")
# One record per account, across every release: when its owner was last asked to sign in again.
ACCOUNT_KEY = re.compile(r"^(session-request):([A-Z0-9_]+)$")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def asset_key(spec: str, role: str, n: int | None = None) -> str:
    return f"asset:{spec}:{role}" + (f":{n}" if n is not None else "")


def parse_key(key: str) -> tuple[str, str, str, int | None]:
    if m := RELEASE_KEY.match(key) or ACCOUNT_KEY.match(key):
        return m.group(1), m.group(2), "", None
    m = KEY.match(key)
    if not m:
        raise Refusal("RECORD_KEY", f"{key!r} is not a key of this contract")
    return m.group(1), m.group(2), m.group(3), int(m.group(4)) if m.group(4) else None


def _need(rec: dict[str, Any], *fields: str) -> list[str]:
    return [f"missing {f}" for f in fields if rec.get(f) in (None, "", [])]


def problems(kind: str, rec: dict[str, Any]) -> list[str]:
    """Why a record is not of its kind; empty when it is."""
    if not isinstance(rec, dict):
        return ["not an object"]
    out: list[str] = []
    if rec.get("v") != V:
        out.append(f"v is {rec.get('v')!r}, not {V}")
    if kind == "asset":
        out += _need(rec, "role", "origin", "state", "s3_key", "sha256", "bytes")
        role, origin = rec.get("role"), rec.get("origin")
        if role not in ROLES:
            out.append(f"unknown role {role!r}")
        if origin not in ORIGINS:
            out.append(f"unknown origin {origin!r}")
        if rec.get("state") not in STATES:
            out.append(f"unknown state {rec.get('state')!r}")
        if role in ROLES and ROLES[role].medium != "audio":
            out += _need(rec, "width", "height")
        if origin == "generated":
            out += _need(rec, "model", "policy", "provider_task_id", "provider_cli")
            pol = rec.get("policy")
            if not isinstance(pol, dict) or not pol.get("text") or not pol.get("model") or not pol.get("key"):
                out.append("a generated asset carries the setting text and the model it resolved to")
        elif rec.get("model") is not None:
            out.append("only a generated asset names a model")
        if origin in ("upscaled", "resampled", "overlaid", "rendered"):
            out += _need(rec, "source_asset")
        if origin in ("upscaled", "resampled"):
            out += _need(rec, "method")
        if origin == "legacy":
            out += _need(rec, "legacy_note")
        # A legacy file is recorded approved only when it passes its role's check, so no record is
        # below its floor any more (this replaces the `below_floor` mark and its hand-off refusal).
        if rec.get("below_floor"):
            out.append("no asset is recorded below its floor")
        if rec.get("state") == "approved":
            out += _need(rec, "approved_at")
    elif kind == "progress":
        if rec.get("stage") not in STAGES:
            out.append(f"unknown stage {rec.get('stage')!r}")
        if not isinstance(rec.get("approved", {}), dict):
            out.append("approved is not a map")
        if not isinstance(rec.get("legacy_report", []), list):
            out.append("legacy_report is not a list")
    elif kind == "publish-scan":
        if not isinstance(rec.get("generation"), int) or rec["generation"] < 0:
            out.append("generation is not a count")
        yt = rec.get("youtube")
        if yt is not None and (not isinstance(yt, dict) or not isinstance(yt.get("verified"), bool)
                               or not yt.get("as_of")):
            out.append("youtube is not {verified, as_of, …}")
        re_of = rec.get("reissue")
        if re_of is not None and (not isinstance(re_of, dict) or not (re_of.get("of") is None or (
                isinstance(re_of.get("of"), str) and re_of["of"].strip())) or not re_of.get("said_at")
                or not (re_of.get("set") is None or re.match(r"^release:[0-9a-f-]{36}$", str(re_of["set"])))):
            out.append("reissue is not {of: <the old song> | null, set?: release:<spec>, said_at}")
        dk = rec.get("distrokid")
        if dk is not None and (not isinstance(dk, dict) or dk.get("state") not in DISTRIBUTOR or not dk.get("as_of")):
            out.append(f"distrokid is not {{state, as_of, …}} with a state of {', '.join(DISTRIBUTOR)}")
    elif kind == "legacy-covers":
        roles = rec.get("roles")
        if not isinstance(roles, dict):
            out.append("roles is not a map")
        for name, ans in (roles or {}).items():
            if name not in ROLES or not isinstance(ans, dict) or ans.get("action") not in LEGACY_ANSWERS \
                    or not ans.get("offer"):
                out.append(f"the answer for {name} is not {{action, offer, …}}")
        if not isinstance(rec.get("offers", []), list):
            out.append("offers is not a list")
    elif kind == "offer":
        out += _need(rec, "subject", "choices", "offered_at", "id")
        for c in rec.get("choices") or []:
            if not isinstance(c, dict) or not c.get("label") or c.get("action") not in ACTIONS:
                out.append(f"a choice is not {{label, action}}: {c!r}")
    elif kind == "session-request":
        out += _need(rec, "requested_at", "domain")
    elif kind == "policy":
        out += _need(rec, "medium", "text", "offer")
        if rec.get("medium") not in POLICY_KINDS:
            out.append(f"unknown medium {rec.get('medium')!r}")
        if not rec.get("model") and "option" not in rec:
            out.append("a recorded choice names a model or an option")
    elif kind == "handoff":
        out += _need(rec, "dest", "asset", "measured", "at")
        if rec.get("result") not in HANDOFF_RESULTS:
            out.append(f"unknown result {rec.get('result')!r}")
    else:
        out.append(f"unknown kind {kind!r}")
    return out


def build(kind: str, **fields: Any) -> dict[str, Any]:
    """A record of `kind`, refused before it is written if it is not one."""
    rec = {k: v for k, v in fields.items() if v is not None}
    rec["v"] = V
    errs = problems(kind, rec)
    if errs:
        raise Refusal("RECORD_INVALID", f"the tool built an invalid {kind} record: {'; '.join(errs)}")
    return rec


def validated(entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """A platform record entry (`{key, data, updated_at}`) → its data, or the reason it is refused."""
    key = entry.get("key") or ""
    try:
        kind = parse_key(key)[0]
    except Refusal as e:
        return None, str(e)
    data = entry.get("data")
    errs = problems(kind, data if isinstance(data, dict) else {})
    return (None, "; ".join(errs)) if errs else (data, None)
