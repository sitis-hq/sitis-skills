#!/usr/bin/env python3
"""release-media: generate, fit, offer, approve and hand off a music release's media (SKILL.md).

Run as `python3 <skill>/scripts/cmr.py <command> …` from the step's working directory, WITHOUT `-I`:
the step's attached Python libraries are reached through the user site, which `-I` hides.

Every answer is one JSON document on stdout; a refusal carries `code` and its exit code
(CONTRACT.md, "Exit codes"). The run's ids come from `current-task.md`, the model from the owner's
locked setting, and every measured field from the tool's own measurement: none is a flag.
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
import re
import secrets
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lib"))

from release_media import (  # noqa: E402
    chat, covers, distrokid, engines, exposure, measure, memory, policy, provenance, providers, records, storage,
)
from release_media.common import EXIT_SHORT, Refusal, note, run, ts  # noqa: E402
from release_media.context import RunContext, read_context  # noqa: E402
from release_media.destinations import DESTINATIONS, destination, failures  # noqa: E402
from release_media.roles import (  # noqa: E402
    CLIPS, MIN_SONG_SECONDS, RATIO_TOLERANCE, ROLES, Role, ratio_off, role,
)

OVERLAY_SCRIPT = HERE / "overlay-cover-text.py"
FONT = HERE.parent / "assets" / "BebasNeue.ttf"
# The step-3 pins these replace, byte for byte (tests/fixtures/legacy-overlay/SOURCE.json); checked
# before every overlay, so an edited copy is refused rather than drawing a different cover.
PINNED = {OVERLAY_SCRIPT: "6bdc3b0ce1883b783addcc1d0ba0f1d7111f13ed62c8212f6a46abf32383445d",
          FONT: "1551a5e5f8c3288fcb62dd7438525748e3e541d58683911392da95883bcbfa4e"}
COVER_STEP = "Create cover images"
SONG_ROLES = ("audio-final-1", "audio-final-2")
COVER_ROLES = ("cover-1x1-clean", "cover-1x1-text", "cover-16x9", "cover-9x16", "cover-9x16-preview")
# What the recipe may name although the provider lists it too: the tool's own commands (`cmr.py
# generate-music` shares its name with a model).
NOT_DRIFT = re.compile(r"cmr\.py\s+[a-z-]+")
CLIP_SECONDS = 8  # the recipe's clip length
SIZE_FLAGS = re.compile(r'"(?:size|resolution|width|height|aspect_ratio)"\s*:|--(?:size|resolution)\b', re.I)


# ── helpers ────────────────────────────────────────────────────────────────────────────────────────

def work_dir() -> Path:
    base = Path(os.environ.get("WORK_DIR") or Path.cwd() / "work")
    out = base / "release-media"
    out.mkdir(parents=True, exist_ok=True)
    return out


def scratch(name: str) -> Path:
    return work_dir() / f"{int(time.time() * 1000)}-{secrets.token_hex(3)}-{name}"


def libraries() -> dict[str, str]:
    import importlib.metadata as md
    out = {}
    for dist in (engines.PILLOW_LIBRARY[0], engines.ENGINE_LIBRARY[0]):
        try:
            out[dist] = md.version(dist)
        except md.PackageNotFoundError:
            pass
    return out


def need_pillow() -> None:
    engines.require_library(*engines.PILLOW_LIBRARY)


def read_asset(ctx: RunContext, key: str) -> dict[str, Any]:
    entry = memory.get(ctx, key)
    if entry is None:
        raise Refusal("ASSET_MISSING", f"no record {key}")
    data, why = records.validated(entry)
    if data is None:
        raise Refusal("RECORD_REFUSED", f"{key} is not a record this tool wrote: {why}")
    return {**data, "_key": key, "_updated_at": entry.get("updatedAt")}


def strip(rec: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in rec.items() if not k.startswith("_")}


def write(ctx: RunContext, key: str, rec: dict[str, Any], *, replace: dict[str, Any] | None = None) -> None:
    """A conditional write: absent, or exactly the version `replace` was read at."""
    if replace is None:
        memory.upsert(ctx, key, rec, if_absent=True)
    else:
        memory.upsert(ctx, key, rec, if_updated_at=replace["_updated_at"])


def next_candidate(ctx: RunContext, role_name: str, rec: dict[str, Any]) -> str:
    """Take the next free candidate number with --if-absent, so two runs never share one."""
    taken = len(memory.query(ctx, records.asset_key(ctx.spec_id, role_name) + ":"))
    for n in range(taken + 1, taken + 20):
        key = records.asset_key(ctx.spec_id, role_name, n)
        try:
            memory.upsert(ctx, key, rec, if_absent=True)
            return key
        except memory.Conflict:
            continue
    raise Refusal("RECORD_CONFLICT", f"no free candidate number for {role_name}")


def local_file(ctx: RunContext, ref: str, name: str) -> Path:
    """A path, an asset key or a storage key → a local file."""
    if Path(ref).exists():
        return Path(ref)
    if ref.startswith("asset:"):
        ref = read_asset(ctx, ref)["s3_key"]
    return storage.download(ref, scratch(name + Path(ref).suffix))


def measured_record(path: Path, medium: str) -> dict[str, Any]:
    m = measure.image(path) if medium == "image" else measure.media(path)
    keep = ("width", "height", "bytes", "sha256", "format", "mode", "fps", "duration_s", "codec",
            "sample_rate", "audio_codec")
    return {k: m[k] for k in keep if m.get(k) is not None}


def started_by_person(ctx: RunContext) -> None:
    if ctx.started_by != "person":
        raise Refusal("SCHEDULED_RUN", "a scheduled run asks nothing: notify the owner once and stop"
                      if ctx.started_by == "schedule" else
                      "current-task.md does not say a person started this run; the tool asks nobody")


def read_offer(ctx: RunContext, offer_id: str) -> dict[str, Any]:
    key = f"offer:{ctx.spec_id}:{offer_id}"
    entry = memory.get(ctx, key)
    if entry is None:
        raise Refusal("OFFER_MISSING", f"no offer {offer_id} in this release")
    data, why = records.validated(entry)
    if data is None:
        raise Refusal("RECORD_REFUSED", f"{key}: {why}")
    return {**data, "_key": key, "_updated_at": entry.get("updatedAt")}


def verified(ctx: RunContext, offer_id: str, action: str | tuple[str, ...]) -> dict[str, Any]:
    ctx.need("spec_id", "chat_id")
    offer = read_offer(ctx, offer_id)
    return {**chat.verified_choice(ctx, offer, action), "offer": offer}


def target_of(rl: Role | None, dest_name: str | None) -> tuple[int, int]:
    if dest_name:
        d = destination(dest_name)
        if d.target is None:
            raise Refusal("NO_TARGET", f"{dest_name} has no target to fit to")
        return d.target
    if rl is None or rl.target is None:
        raise Refusal("NO_TARGET", f"{rl.name if rl else '?'} has no target to fit to")
    return rl.target


def fit_file(src: Path, target: tuple[int, int], *, engine_allowed: bool = True,
             matte: str = "white") -> tuple[Path, dict[str, Any]]:
    need_pillow()
    from PIL import Image
    with Image.open(src) as im:
        im.load()
        fitted, report = engines.fit(im, target, engine_allowed=engine_allowed, matte=matte)
    out = scratch(f"fit-{target[0]}x{target[1]}.png")
    engines.save_png(fitted, out)
    return out, report.as_dict()


def kind_of(rl: Role) -> str:
    return "music" if rl.medium == "audio" else rl.medium


def policy_record_key(ctx: RunContext, kind: str) -> str:
    return f"policy:{ctx.spec_id}:{kind}"


def remembered_policy(ctx: RunContext, kind: str) -> dict[str, Any] | None:
    entry = memory.get(ctx, policy_record_key(ctx, kind)) if ctx.spec_id else None
    if entry is None:
        return None
    data, _ = records.validated(entry)
    return {**data, "_updated_at": entry.get("updatedAt")} if data else None


def confirm_choice(ctx: RunContext, kind: str, text: str) -> Any:
    """Whether the owner's press that made a remembered choice is still the chat's answer to its offer.

    The record is memory, which a run can write; the chat's first person reply to the offer is not. The
    offer must have been asked for this kind and this text, and the pressed label must name what the
    record says was chosen.
    """
    def confirm(rec: dict[str, Any], part: str) -> bool:
        offer_id = rec.get(f"{part}_offer")
        try:
            offer = read_offer(ctx, offer_id) if offer_id else None
            if offer is None or offer.get("subject") != f"policy:{kind}" or offer.get("text") != text:
                return False
            choice = chat.verified_choice(ctx, offer, "use-model" if part == "model" else "use-option")["choice"]
        except Refusal:
            return False
        if part == "model":
            return (choice.get("model"), choice.get("version")) == (rec.get("model"), rec.get("version")) \
                and label_is(choice.get("label", ""), model_label(rec), offer_id)
        opt = rec.get("option") or {}
        return (choice.get("field"), choice.get("value")) == (opt.get("field"), opt.get("value")) \
            and label_is(choice.get("label", ""), option_label(opt), offer_id)
    return confirm


def model_label(choice: dict[str, Any]) -> str:
    """The start of a model button's label, as `offer --policy` writes it: the model and its version."""
    return f"Use {choice.get('model')}" + (f" {choice['version']}" if choice.get("version") else "") + " · "


def option_label(choice: dict[str, Any]) -> str:
    return f"{choice.get('value')} · "


def label_is(label: str, start: str, offer_id: str) -> bool:
    """Whether a pressed label is exactly the button `start … · <price> · <offer>`; only the price may differ.

    The label is what the owner read and pressed; the rest of the choice is memory, which a run can
    rewrite. So the choice counts only when its label is the one the tool writes for it.
    """
    end = f" · {offer_id}"
    if not (label.startswith(start) and label.endswith(end)) or len(label) < len(start) + len(end):
        return False
    return " · " not in label[len(start):len(label) - len(end)]


def resolve_policy(ctx: RunContext, kind: str) -> policy.Resolved:
    key, text = policy.current_text(kind)
    pv = providers.current()
    return policy.resolve(kind, key, text, lambda: pv.catalogue(pv.search_word(text)), pv.describe,
                          remembered_policy(ctx, kind), confirm_choice(ctx, kind, text))


def policy_fields(r: policy.Resolved) -> dict[str, Any]:
    """What a generated asset records of the setting it was made under, and the provider CLI it was made with."""
    return {"model": r.model, "version": r.version, "option": r.option,
            "provider_cli": providers.current().version(),
            "policy": {"key": r.key, "text": r.text, "model": r.model,
                       **({"version": r.version} if r.version else {}),
                       **({"option": r.option} if r.option else {})}}


def check_policy(rec: dict[str, Any]) -> None:
    """A generated asset is used only under the setting text it was made under (policy.check_record)."""
    if rec.get("origin") == "generated":
        kind = kind_of(ROLES[rec["role"]])
        policy.check_record(kind, rec, policy.current_text(kind)[1])


def check_chain(ctx: RunContext, rec: dict[str, Any]) -> None:
    """The asset and every asset it was made from were made under the setting in force (check_policy).

    An upscaled, resampled, overlaid or rendered file carries its generated ancestor's model, so the
    ancestor's setting text decides it too.
    """
    seen: set[str] = set()
    todo = [rec]
    while todo:
        cur = todo.pop()
        check_policy(cur)
        for src in [cur.get("source_asset"), *(cur.get("sources") or [])]:
            if isinstance(src, str) and src.startswith("asset:") and src not in seen and src != cur.get("_key"):
                seen.add(src)
                todo.append(read_asset(ctx, src))


def floor_failures(rl: Role, m: dict[str, Any]) -> list[str]:
    if rl.floor is None:
        return []
    w, h = m.get("width") or 0, m.get("height") or 0
    return [f"{w}×{h} is below the floor {rl.floor[0]}×{rl.floor[1]} of {rl.name}"] \
        if w < rl.floor[0] or h < rl.floor[1] else []


# ── commands ───────────────────────────────────────────────────────────────────────────────────────

def cmd_policy(a: argparse.Namespace) -> dict[str, Any]:
    ctx = read_context()
    if a.offer:
        record_policy_choice(ctx, a.kind, a.offer)
    r = resolve_policy(ctx, a.kind)
    prompt = ((providers.current().describe(r.model).get("schema") or {}).get("properties") or {}).get("prompt") or {}
    pv = providers.current()
    fields = {"song_fields": pv.music_fields(pv.describe(r.model))} if a.kind == "music" else {}
    return {"kind": a.kind, "policy": r.as_dict(), "how": r.how, **fields,
            **({"prompt_max_length": prompt["maxLength"]} if isinstance(prompt.get("maxLength"), int) else {})}


def record_policy_choice(ctx: RunContext, kind: str, offer_id: str) -> None:
    """The owner's pressed choice of a model or an option, kept for this release with the text it resolved."""
    ctx.need("spec_id", "chat_id")
    offer = read_offer(ctx, offer_id)
    if offer.get("subject") != f"policy:{kind}":
        raise Refusal("OFFER_SUBJECT", f"offer {offer_id} is not the choice of the {kind} model")
    choice = chat.verified_choice(ctx, offer, ("use-model", "use-option"))["choice"]
    start = model_label(choice) if choice["action"] == "use-model" else option_label(choice)
    if not label_is(choice.get("label", ""), start, offer_id):
        raise Refusal("OFFER_LABEL", f"the button the owner pressed in offer {offer_id} reads "
                      f"{choice.get('label')!r}, which is not the choice its record names; nothing is recorded")
    _, text = policy.current_text(kind)
    if offer.get("text") != text:
        raise Refusal("POLICY_MISMATCH", f"offer {offer_id} was asked for the setting {offer.get('text')!r}; it is "
                      f"now {text!r}")
    old = remembered_policy(ctx, kind)
    data = {k: v for k, v in (old or {}).items() if not k.startswith("_")} if old and old.get("text") == text else {}
    data.pop("v", None)
    if choice["action"] == "use-model":
        data.update(model=choice["model"], version_field=choice.get("version_field"), version=choice.get("version"),
                    model_offer=offer_id)
        data.pop("option", None)
        data.pop("option_offer", None)
    else:
        data.update(option={"field": choice.get("field"), "value": choice["value"]}, option_offer=offer_id)
    rec = records.build("policy", **{**data, "medium": kind, "text": text, "offer": offer_id,
                                     "chosen_at": records.now_iso()})
    write(ctx, policy_record_key(ctx, kind), rec, replace=old)


def cmd_generate_image(a: argparse.Namespace) -> dict[str, Any]:
    ctx = read_context()
    ctx.need("spec_id", "process_id", "project_id")
    need_pillow()
    rl = role(a.role)
    if rl.medium != "image" or rl.ratio is None:
        raise Refusal("ROLE_NOT_GENERATED", f"{rl.name} is not generated as an image")
    refuse_approved(ctx, (rl.name,), a.offer, "generate-image")
    if rl.name in COVER_ROLES:
        legacy_gate(ctx, rl.name)
    prompt = Path(a.prompt_file).read_text(encoding="utf-8").strip()
    if not prompt:
        raise Refusal("PROMPT_EMPTY", f"{a.prompt_file} is empty")
    resolved = resolve_policy(ctx, "image")
    pv = providers.current()
    cap = pv.describe(resolved.model)
    refs = [storage.presign(read_asset(ctx, r)["s3_key"] if r.startswith("asset:") else r) for r in a.ref]
    payload = pv.image_request(cap, prompt, rl.ratio, refs, resolved.payload())
    spend = authorise_redo(ctx, a.offer, (rl.name,), resolved.model, payload)
    task = pv.submit_and_wait(resolved.model, payload, a.timeout, work_dir(), resubmit=a.resubmit,
                              cost=pv.price(cap, payload), tag=a.offer, on_submitted=spend)
    task_id = pv.task_id(task)
    urls = [f["url"] for f in pv.result_files(task)]
    if not urls:
        raise Refusal("PROVIDER_EMPTY", f"task {task_id} returned no file", 6)
    render = storage.fetch_url(urls[0], scratch("render"))
    m_render = measured_record(render, "image")
    # The render is paid for: it is stored before the fit, so a refused fit loses nothing.
    prompt_key = storage.upload(Path(a.prompt_file), name=f"prompt-{rl.name}.txt")
    render_key = storage.upload(render, name=f"render-{rl.name}{render.suffix or '.png'}")
    try:
        fitted, method = fit_file(render, rl.target)
    except Refusal as e:
        e.extra.update(render_s3_key=render_key, prompt_s3_key=prompt_key, provider_task_id=task_id,
                       render=m_render, policy=resolved.as_dict())
        raise
    m_fit = measured_record(fitted, "image")
    fit_key = storage.upload(fitted, name=f"{rl.name}-{m_fit['width']}x{m_fit['height']}.png")
    rec = records.build(
        "asset", role=rl.name, origin="generated", state="candidate", made_in=made_in(ctx), **policy_fields(resolved),
        provider_task_id=task_id, s3_key=fit_key, **m_fit, prompt_s3_key=prompt_key, refs=a.ref or None,
        render={"s3_key": render_key, **m_render}, method=method, libraries=libraries(),
        regenerate_offer=a.offer, made_at=records.now_iso())
    key = next_candidate(ctx, rl.name, rec)
    pv.recorded(resolved.model, payload, work_dir(), [key], tag=a.offer)
    return {"asset": key, "policy": resolved.as_dict(), "render": m_render, "fitted": m_fit, "fit": method,
            "s3_key": fit_key, "local_file": str(fitted)}


def regenerate_offer(ctx: RunContext, offer_id: str, roles: tuple[str, ...]) -> dict[str, Any]:
    """The owner's Regenerate press in `offer_id`, for one of `roles` (a song's variants are one request)."""
    v = verified(ctx, offer_id, "regenerate")
    subject = v["choice"].get("asset") or v["offer"].get("subject")
    pressed = records.parse_key(subject)[2] if str(subject).startswith("asset:") else None
    if pressed not in roles:
        raise Refusal("OFFER_ROLE", f"the owner's Regenerate in offer {offer_id} was for {pressed}, not "
                      f"{' or '.join(roles)}")
    return v


def unused_regenerate(ctx: RunContext, offer_id: str, roles: tuple[str, ...]) -> dict[str, Any]:
    """The owner's Regenerate press for these roles, not yet spent."""
    offer = regenerate_offer(ctx, offer_id, roles)["offer"]
    if offer.get("used_at"):
        raise Refusal("OFFER_USED", f"offer {offer_id}'s Regenerate was used at {offer['used_at']}; one press "
                      "makes one file")
    return offer


def authorise_redo(ctx: RunContext, offer_id: str | None, roles: tuple[str, ...], model: str,
                   payload: dict[str, Any]) -> Callable[[str], None] | None:
    """Check a Redo press before its request is sent or resumed; the callback that spends it, if still due.

    The press is read again on every run, resumed or not. Its request is journalled under the press, so
    unfinished work of another press (or of none) is never taken for this one. A press spent on this
    request's task resumes it; one whose spending failed after the submit is spent by the resume, with
    that task, so it never makes a second file.
    """
    if not offer_id:
        return None
    offer = regenerate_offer(ctx, offer_id, roles)["offer"]
    entry = providers.current().unfinished(model, payload, work_dir(), tag=offer_id) or {}
    if entry.get("task_id"):
        if offer.get("used_at") and offer.get("task_id") != entry["task_id"]:
            raise Refusal("OFFER_USED", f"offer {offer_id}'s Regenerate made task {offer.get('task_id')}, not "
                          f"{entry['task_id']}")
        if not offer.get("used_at"):
            consume_regenerate(ctx, offer_id, roles, entry["task_id"])
        return None
    if offer.get("used_at"):
        raise Refusal("OFFER_USED", f"offer {offer_id}'s Regenerate was used at {offer['used_at']}; one press "
                      "makes one file")
    return lambda task_id: consume_regenerate(ctx, offer_id, roles, task_id)


def refuse_approved(ctx: RunContext, roles: tuple[str, ...], offer_id: str | None, how: str) -> None:
    """A role already approved is made again only after the owner's Redo; every generation is paid."""
    done = [r for r in roles if memory.get(ctx, records.asset_key(ctx.spec_id, r)) is not None]
    if done and not offer_id:
        raise Refusal("ALREADY_APPROVED", f"{', '.join(done)} is approved; it is made again only after the owner "
                      f"chose Redo in an offer (`offer` → `await` → `{how} --offer`)")


def consume_regenerate(ctx: RunContext, offer_id: str, roles: tuple[str, ...], task_id: str) -> None:
    """One Regenerate press makes one file: spent, with the task it made, by a conditional write."""
    offer = unused_regenerate(ctx, offer_id, roles)
    try:
        write(ctx, offer["_key"], records.build("offer", **{**strip(offer), "used_at": records.now_iso(),
                                                            "task_id": task_id}),
              replace=offer)
    except memory.Conflict:
        raise Refusal("OFFER_USED", f"offer {offer_id} changed while it was being used; it is not used twice") from None


def cmd_generate_video(a: argparse.Namespace) -> dict[str, Any]:
    """A clip of an approved scene, at the model's defaults (or the setting's own resolution word).

    No floor: the video template scales the clip into its composition, and only the rendered video is
    checked against its destination.
    """
    ctx = read_context()
    ctx.need("spec_id", "process_id", "project_id")
    if a.scene not in CLIPS:
        raise Refusal("ROLE_UNKNOWN", f"--scene is one of {', '.join(CLIPS)}")
    rl = role(CLIPS[a.scene])
    refuse_approved(ctx, (rl.name,), a.offer, "generate-video")
    base = read_asset(ctx, records.asset_key(ctx.spec_id, a.scene))
    if base.get("state") != "approved":
        raise Refusal("NOT_APPROVED", f"{a.scene} is not approved; a clip animates the approved image")
    resolved = resolve_policy(ctx, "video")
    pv = providers.current()
    cap = pv.describe(resolved.model)
    prompt = Path(a.prompt_file).read_text(encoding="utf-8").strip()
    payload = pv.video_request(cap, prompt, rl.ratio, storage.presign(base["s3_key"]), CLIP_SECONDS,
                               resolved.payload())
    spend = authorise_redo(ctx, a.offer, (rl.name,), resolved.model, payload)
    task = pv.submit_and_wait(resolved.model, payload, a.timeout, work_dir(), resubmit=a.resubmit,
                              cost=pv.price(cap, payload), tag=a.offer, on_submitted=spend)
    task_id = pv.task_id(task)
    urls = [f["url"] for f in pv.result_files(task)]
    if not urls:
        raise Refusal("PROVIDER_EMPTY", f"task {task_id} returned no file", 6)
    clip = storage.fetch_url(urls[0], scratch(f"{rl.name}.mp4"))
    m = measured_record(clip, "video")
    key_s3 = storage.upload(clip, name=f"{rl.name}.mp4")
    rec = records.build("asset", role=rl.name, origin="generated", state="candidate", made_in=made_in(ctx), **policy_fields(resolved),
                        provider_task_id=task_id, s3_key=key_s3, source_asset=base["_key"], **m,
                        regenerate_offer=a.offer, made_at=records.now_iso())
    key = next_candidate(ctx, rl.name, rec)
    pv.recorded(resolved.model, payload, work_dir(), [key], tag=a.offer)
    return {"asset": key, "policy": resolved.as_dict(), "measured": m, "local_file": str(clip)}


def cmd_generate_music(a: argparse.Namespace) -> dict[str, Any]:
    """Two variants of the step's song: `--input-file` describes it (title, style, lyrics, instrumental, avoid)."""
    ctx = read_context()
    ctx.need("spec_id", "process_id", "project_id")
    song = json.loads(Path(a.input_file).read_text(encoding="utf-8"))
    if not isinstance(song, dict):
        raise Refusal("INPUT_INVALID", f"{a.input_file} is not a JSON object")
    refuse_approved(ctx, SONG_ROLES, a.offer, "generate-music")
    resolved = resolve_policy(ctx, "music")
    pv = providers.current()
    cap = pv.describe(resolved.model)
    payload = pv.music_request(cap, song, resolved.payload())
    spend = authorise_redo(ctx, a.offer, SONG_ROLES, resolved.model, payload)
    task = pv.submit_and_wait(resolved.model, payload, a.timeout, work_dir(), resubmit=a.resubmit,
                              cost=pv.price(cap, payload), tag=a.offer, on_submitted=spend)
    task_id = pv.task_id(task)
    files = pv.result_files(task)
    if not files:
        raise Refusal("PROVIDER_EMPTY", f"task {task_id} returned no file", 6)
    # Every variant is measured before any is recorded: a short one fails the whole request, which is a
    # known outcome, so the same song may be asked again rather than resumed into the same refusal.
    fetched = []
    for n, f in enumerate(files[:2], start=1):
        clip = storage.fetch_url(f["url"], scratch(f"{task_id}_{n}.mp3"))
        fetched.append((n, f, clip, measured_record(clip, "audio")))
    short = [(n, m) for n, _, _, m in fetched if (m.get("duration_s") or 0) <= MIN_SONG_SECONDS]
    if short:
        pv.failed(resolved.model, payload, work_dir(), "a variant is too short", tag=a.offer)
        raise Refusal("SONG_TOO_SHORT", "; ".join(f"variant {n} is {m.get('duration_s')} s" for n, m in short)
                      + f", not over {MIN_SONG_SECONDS:.0f} s; nothing is recorded, and the same song may be "
                      "made again", EXIT_SHORT, measured=[m for _, m in short], provider_task_id=task_id)
    out = []
    for n, f, clip, m in fetched:
        rl = role(f"audio-final-{n}")
        key_s3 = storage.upload(clip, name=f"{task_id}_{n}.mp3")
        rec = records.build("asset", role=rl.name, origin="generated", state="candidate", made_in=made_in(ctx), **policy_fields(resolved),
                            provider_task_id=task_id, audio_id=f.get("audio_id"), s3_key=key_s3, **m,
                            regenerate_offer=a.offer, made_at=records.now_iso())
        out.append({"asset": next_candidate(ctx, rl.name, rec), "audio_id": f.get("audio_id"), "measured": m,
                    "local_file": str(clip)})
    pv.recorded(resolved.model, payload, work_dir(), [v["asset"] for v in out], tag=a.offer)
    return {"policy": resolved.as_dict(), "provider_task_id": task_id, "variants": out}


def cmd_lyrics_timestamps(a: argparse.Namespace) -> dict[str, Any]:
    """The approved song's word-level lyric timestamps, written unchanged to --out for the video tool."""
    ctx = read_context()
    ctx.need("spec_id", "process_id", "project_id")
    rec = read_asset(ctx, a.asset)
    if rec.get("state") != "approved" or not rec["role"].startswith("audio-final-"):
        raise Refusal("NOT_APPROVED", f"{a.asset} is not an approved song")
    check_policy(rec)
    found = providers.current().lyric_timestamps(rec, work_dir())
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(found, ensure_ascii=False), encoding="utf-8")
    return {"asset": a.asset, "out": str(out), "words": len(found.get("aligned_words") or [])}


def cmd_measure(a: argparse.Namespace) -> dict[str, Any]:
    ctx = read_context()
    path = local_file(ctx, a.target, "measure")
    if path.suffix.lower() in measure.IMAGE_SUFFIXES:
        need_pillow()
        return {"measured": measure.image(path)}
    return {"measured": measure.media(path)}


def check_against(rl: Role | None, dest_name: str | None, m: dict[str, Any]) -> tuple[list[str], str | None]:
    if dest_name:
        d = destination(dest_name)
        return failures(d, m), d.remedy
    assert rl is not None
    fails = check_role(rl, m)
    return fails, "offer an upscale" if fails and rl.medium == "image" else ("re-render" if fails else None)


def cmd_check(a: argparse.Namespace) -> dict[str, Any]:
    ctx = read_context()
    if not (a.role or a.dest):
        raise Refusal("USAGE", "check needs --role or --dest")
    rl = role(a.role) if a.role else None
    path = local_file(ctx, a.target, "check")
    medium = (rl.medium if rl else destination(a.dest).medium)
    if medium == "image":
        need_pillow()
    m = measured_record(path, medium)
    fails, remedy = check_against(rl, a.dest, m)
    out = {"ok": not fails, "measured": m, "failures": fails}
    if fails:
        target = (destination(a.dest).target if a.dest else (rl.target if rl else None))
        if target and m.get("width"):
            out["factor"] = round(max(target[0] / m["width"], target[1] / m["height"]), 3)
        raise Refusal("CHECK_FAILED", "; ".join(fails), EXIT_SHORT, measured=m, failures=fails, remedy=remedy,
                      **({"factor": out["factor"]} if "factor" in out else {}))
    return out


LABELS = {
    "upscale": "Upscale {subject} ×{factor} (Real-ESRGAN)",
    "resample": "Resample {subject} ×{factor} (Lanczos)",
    "regenerate": "Redo {subject}",
    "approve": "Approve {subject}",
    "approve-all": "OK — approve all",
    "keep": "Keep as is",
    "stop": "Stop",
}
ASSET_ACTIONS = ("approve", "approve-all", "regenerate", "upscale", "resample", "keep", "stop")


def price_text(p: dict[str, Any]) -> str:
    if p.get("credits") is None:
        return "price not stated"
    return f"{p['credits']:g} {providers.current().CURRENCY}/{p.get('unit') or 'generation'}" + (" + references" if p.get("note") else "")


def subject_name(subj: str) -> str:
    if not subj.startswith("asset:"):
        return subj
    _, _, role_name, n = records.parse_key(subj)
    return role_name + (f" #{n}" if n else "")


def offer_policy(ctx: RunContext, kind: str, oid: str) -> tuple[str, list[dict[str, Any]], str]:
    """The owner's choice the setting text leaves open: the model, or the option its resolution word names."""
    try:
        r = resolve_policy(ctx, kind)
    except Refusal as e:
        if e.code == "POLICY_CHOICE":
            choices = [{"label": f"Use {c['label']} · {price_text(c['price'])} · {oid}", "action": "use-model",
                        "model": c["model"], **({"version_field": c["version_field"], "version": c["version"]}
                                                if c.get("version") else {})} for c in e.extra["candidates"]]
            text = (f"The {kind} model setting “{e.extra['text']}” matches {len(choices)} models. Which one? "
                    "Prices are per generation at the model's defaults, from the provider's catalogue.")
            return e.extra["text"], choices, text
        if e.code == "POLICY_OPTION_CHOICE":
            choices = [{"label": f"{c['label']} · {price_text(c['price'])} · {oid}", "action": "use-option",
                        "field": c["field"], "value": c["value"]} for c in e.extra["choices"]]
            text = (f"The {kind} model setting “{e.extra['text']}” asks for {e.extra['word']}, which "
                    f"{e.extra['model']} does not offer. Which value? Prices are per generation, from the "
                    "provider's catalogue.")
            return e.extra["text"], choices, text
        raise
    raise Refusal("NOTHING_TO_CHOOSE", f"the {kind} setting resolves to {r.model} without a choice")


def cmd_offer(a: argparse.Namespace) -> dict[str, Any]:
    ctx = read_context()
    ctx.need("spec_id", "chat_id", "process_id")
    started_by_person(ctx)
    if a.legacy_covers:
        return offer_legacy_covers(ctx)
    oid = secrets.token_hex(2)
    if a.policy:
        setting, choices, text = offer_policy(ctx, a.policy, oid)
        offered_at = records.now_iso()
        write(ctx, f"offer:{ctx.spec_id}:{oid}", records.build(
            "offer", id=oid, subject=f"policy:{a.policy}", text=setting, choices=choices, offered_at=offered_at))
        chat.send_buttons(ctx, text, [{"label": c["label"], "command": c["label"]} for c in choices])
        return {"offer": oid, "choices": choices, "offered_at": offered_at}
    if not a.subject or not a.choices:
        raise Refusal("USAGE", "offer needs --subject and --choices, or --policy KIND")
    actions = [x.strip() for x in a.choices.split(",") if x.strip()]
    bad = [x for x in actions if x not in ASSET_ACTIONS]
    if bad or not actions:
        raise Refusal("USAGE", f"--choices takes {', '.join(ASSET_ACTIONS)}")
    subjects = a.subject
    if len(subjects) > 1 and ({"upscale", "resample", "keep"} & set(actions)):
        raise Refusal("USAGE", "upscale, resample and keep are offered for one --subject")
    factor = None
    detail = []
    for subj in subjects:
        if not subj.startswith("asset:"):
            continue
        rec = read_asset(ctx, subj)
        rl = role(rec["role"])
        if rec.get("origin") == "generated":
            # The approval names the model the owner's setting resolved to when the file was made.
            detail.append(f"{subject_name(subj)}: made with {rec['model']}"
                          + (f" {rec['version']}" if rec.get("version") else "")
                          + (f" at {rec['option']['value']}" if rec.get("option") else ""))
        if len(subjects) == 1 and rl.medium == "image" and rec.get("width") and (a.dest or rl.target):
            target = target_of(rl, a.dest)
            factor = round(max(target[0] / rec["width"], target[1] / rec["height"]), 2)
            detail.append(f"{rec['width']}×{rec['height']} → {target[0]}×{target[1]} (×{factor}). Cost 0; "
                          "the approved look is kept.")
    choices = []
    for act in actions:
        if act == "approve-all":
            choices.append({"label": LABELS[act] + f" · {oid}", "action": "approve", "assets": subjects})
        elif act in ("approve", "regenerate"):
            for subj in subjects:
                choices.append({"label": LABELS[act].format(subject=subject_name(subj)) + f" · {oid}",
                                "action": act, "asset": subj})
        else:
            if act in ("upscale", "resample") and factor is None:
                raise Refusal("USAGE", f"{act} needs an image asset with a target")
            label = LABELS[act].format(subject=subject_name(subjects[0]), factor=factor) + f" · {oid}"
            choices.append({"label": label, "action": act, **({"factor": factor} if factor else {}),
                            **({"engine": "realesrgan-x4plus+lanczos"} if act == "upscale" else {}),
                            **({"engine": "lanczos"} if act == "resample" else {})})
    offered_at = records.now_iso()
    rec = records.build("offer", id=oid, subject=subjects[0], subjects=subjects if len(subjects) > 1 else None,
                        dest=a.dest, choices=choices, offered_at=offered_at)
    write(ctx, f"offer:{ctx.spec_id}:{oid}", rec)
    text = "\n".join(x for x in [(a.text or "").strip(), *detail] if x)
    chat.send_buttons(ctx, text or f"{subject_name(subjects[0])}: choose",
                      [{"label": c["label"], "command": c["label"]} for c in choices])
    return {"offer": oid, "choices": choices, "offered_at": offered_at}


def cmd_await(a: argparse.Namespace) -> dict[str, Any]:
    ctx = read_context()
    ctx.need("spec_id", "chat_id", "process_id")
    if a.per_subject:
        return await_per_subject(ctx, a)
    offer = read_offer(ctx, a.offer)
    reply = chat.first_reply(ctx, offer["offered_at"], a.timeout)
    if reply is None:
        return {"offer": a.offer, "answered": False, "choice": None}
    choice = next((c for c in offer["choices"] if c["label"] == reply["text"]), None)
    if "answer" not in offer:
        updated = {**strip(offer), "answer": reply, **({"choice": choice["action"]} if choice else {})}
        write(ctx, offer["_key"], records.build("offer", **updated), replace=offer)
    return {"offer": a.offer, "answered": True, "reply": reply, "choice": choice}


def cmd_fit(a: argparse.Namespace) -> dict[str, Any]:
    ctx = read_context()
    need_pillow()
    if a.asset:
        ctx.need("spec_id", "process_id", "project_id")
        src = read_asset(ctx, a.asset)
        check_chain(ctx, src)
        rl = role(src["role"])
        path = storage.download(src["s3_key"], scratch("fit-source"))
    else:
        src, rl = None, role(a.role) if a.role else None
        path = Path(a.file)
    target = target_of(rl, a.dest)
    fitted, method = fit_file(path, target)
    m = measured_record(fitted, "image")
    out: dict[str, Any] = {"fit": method, "measured": m, "local_file": str(fitted)}
    if src is not None:
        key_s3 = storage.upload(fitted, name=f"{rl.name}-{m['width']}x{m['height']}.png")
        origin = "upscaled" if method["passes"] else "resampled"
        rec = records.build("asset", role=rl.name, origin=origin, state="candidate", made_in=made_in(ctx), source_asset=src["_key"],
                            method=method, s3_key=key_s3, **m, libraries=libraries(), made_at=records.now_iso())
        out["asset"] = next_candidate(ctx, rl.name, rec)
        out["s3_key"] = key_s3
    return out


def cmd_upscale(a: argparse.Namespace) -> dict[str, Any]:
    ctx = read_context()
    ctx.need("spec_id", "process_id", "project_id", "chat_id")
    need_pillow()
    v = verified(ctx, a.offer, ("upscale", "resample"))
    offer = v["offer"]
    engine_allowed = v["choice"]["action"] == "upscale"  # Resample: the same fit without the engine
    src = read_cover(ctx, offer["subject"])
    check_chain(ctx, src)
    rl = role(src["role"])
    if rl.name == "cover-1x1-text":
        raise Refusal("TEXT_NOT_UPSCALED", "a file with text is re-made from its clean source and `overlay`")
    target = target_of(rl, offer.get("dest"))
    matte = destination(offer["dest"]).matte if offer.get("dest") else "white"
    path = storage.download(src["s3_key"], scratch("upscale-source"))
    fitted, method = fit_file(path, target, engine_allowed=engine_allowed, matte=matte)
    m = measured_record(fitted, "image")
    key_s3 = storage.upload(fitted, name=f"{rl.name}-{m['width']}x{m['height']}.png")
    method["offer"] = offer["id"]
    approval = {"message_id": v["reply"]["message_id"], "label": v["choice"]["label"]}
    source = src["_key"]
    if source == records.asset_key(ctx.spec_id, rl.name):
        # The approved record is about to be replaced: it is kept under a number of its own first, so the
        # upscaled file still names the file it was made from and that file's provenance.
        source = next_candidate(ctx, rl.name, records.build("asset", **{**strip(src), "state": "replaced",
                                                                        "replaced_at": records.now_iso()}))
    rec = records.build("asset", role=rl.name, origin="upscaled" if method["passes"] else "resampled",
                        state="approved", made_in=made_in(ctx), source_asset=source, method=method, s3_key=key_s3, **m,
                        approved_at=records.now_iso(), approval=approval, libraries=libraries())
    key = records.asset_key(ctx.spec_id, rl.name)
    existing = memory.get(ctx, key)
    write(ctx, key, rec, replace={"_updated_at": existing.get("updatedAt")} if existing else None)
    mark_approved(ctx, rl.name, key)
    return {"asset": key, "fit": method, "measured": m, "s3_key": key_s3, "local_file": str(fitted)}


def cmd_overlay(a: argparse.Namespace) -> dict[str, Any]:
    ctx = read_context()
    ctx.need("spec_id", "process_id", "project_id")
    need_pillow()
    src = read_cover(ctx, a.asset)
    if src.get("role") != "cover-1x1-clean" or (src.get("state") != "approved" and not a.preview):
        raise Refusal("OVERLAY_SOURCE", "overlay takes the approved clean square (cover-1x1-clean) only; a "
                      "candidate gets a transient preview with --preview")
    check_chain(ctx, src)
    if a.text_env:
        text = os.environ.get(a.text_env, "")
    else:
        text = Path(a.text_file).read_text(encoding="utf-8")
    text = text.strip()
    if not text:
        raise Refusal("OVERLAY_TEXT", "the overlay text is empty")
    for pinned, digest in PINNED.items():
        if measure.sha256(pinned) != digest:
            raise Refusal("OVERLAY_CHANGED", f"{pinned.name} is not the pinned file it replaces; the skill is broken")
    path = storage.download(src["s3_key"], scratch("clean.png"))
    out = scratch("cover-1x1-text.png")
    res = __import__("subprocess").run([sys.executable, str(OVERLAY_SCRIPT), str(path), str(out), text, str(FONT)],
                                       capture_output=True, text=True, timeout=300)
    if res.returncode != 0 or not out.exists():
        raise Refusal("OVERLAY_FAILED", f"the overlay script failed: {res.stderr.strip()[:300]}")
    m = measured_record(out, "image")
    if a.preview:
        # A helper for the owner's choice between candidates: shown, never recorded or handed off.
        return {"preview_of": src["_key"], "measured": m, "local_file": str(out)}
    key_s3 = storage.upload(out, name=f"cover-1x1-text-{m['width']}x{m['height']}.png")
    rec = records.build("asset", role="cover-1x1-text", origin="overlaid", state="approved", made_in=made_in(ctx),
                        source_asset=src["_key"], s3_key=key_s3, **m, overlay_text=text,
                        approved_at=records.now_iso(), approval={"derived_from": src["_key"]},
                        libraries=libraries())
    key = records.asset_key(ctx.spec_id, "cover-1x1-text")
    existing = memory.get(ctx, key)
    write(ctx, key, rec, replace={"_updated_at": existing.get("updatedAt")} if existing else None)
    mark_approved(ctx, "cover-1x1-text", key)
    return {"asset": key, "measured": m, "s3_key": key_s3, "local_file": str(out)}


def mark_approved(ctx: RunContext, role_name: str, key: str) -> None:
    # Covers only: a scene needs no progress record, the story Shorts step resumes from the scene records.
    if role_name not in COVER_ROLES:
        return
    pkey = f"progress:{ctx.spec_id}:covers"
    for _ in range(3):
        entry = memory.get(ctx, pkey)
        data = (entry or {}).get("data") or {"stage": "concept", "approved": {}, "v": records.V}
        data = {**data, "approved": {**(data.get("approved") or {}), role_name: key}}
        try:
            write(ctx, pkey, records.build("progress", **{k: v for k, v in data.items() if k != "v"}),
                  replace={"_updated_at": entry.get("updatedAt")} if entry else None)
            return
        except memory.Conflict:
            continue
    raise Refusal("RECORD_CONFLICT", f"{pkey} kept changing; run the command again")


def cmd_record(a: argparse.Namespace) -> dict[str, Any]:
    ctx = read_context()
    ctx.need("spec_id", "process_id", "project_id")
    if a.what == "approve":
        return record_approve(ctx, a)
    if a.what == "rendered":
        return record_rendered(ctx, a)
    if a.what == "progress":
        pkey = f"progress:{ctx.spec_id}:covers"
        entry = memory.get(ctx, pkey)
        data = dict((entry or {}).get("data") or {"approved": {}})
        data.pop("v", None)
        if a.stage:
            data["stage"] = a.stage
        if a.data_file:
            extra = json.loads(Path(a.data_file).read_text(encoding="utf-8"))
            if "approved" in extra:
                raise Refusal("PROGRESS_APPROVED", "approvals are written by `record approve`, not by hand")
            data.update(extra)
        rec = records.build("progress", **data)
        write(ctx, pkey, rec, replace={"_updated_at": entry.get("updatedAt")} if entry else None)
        return {"progress": pkey, "data": rec}
    raise Refusal("USAGE", "record approve | progress | rendered (offers and hand-offs are written by `offer`, "
                  "`await` and `stage`)")


def record_approve(ctx: RunContext, a: argparse.Namespace) -> dict[str, Any]:
    if not a.asset or not a.offer:
        raise Refusal("USAGE", "record approve needs --asset <candidate key> and --offer <id>")
    cand = read_asset(ctx, a.asset)
    kind, _, role_name, n = records.parse_key(a.asset)
    if n is None or cand.get("state") != "candidate":
        raise Refusal("NOT_A_CANDIDATE", f"{a.asset} is not a candidate")
    rl = role(role_name)
    v = verified(ctx, a.offer, "approve")
    chosen = v["choice"].get("assets") or [v["choice"].get("asset") or v["offer"].get("subject")]
    if a.asset not in chosen:
        raise Refusal("OFFER_SUBJECT", f"the owner approved {', '.join(chosen)} in offer {a.offer}, not {a.asset}")
    s3_key = a.s3_key or cand["s3_key"]
    path = storage.download(s3_key, scratch("approve"))
    if rl.medium == "image":
        need_pillow()
    m = measured_record(path, rl.medium)
    if m["sha256"] != cand["sha256"]:
        raise Refusal("NOT_THE_TOOLS_FILE", f"{s3_key} is not the file the tool made for {a.asset} "
                      "(its sha256 differs); only a file the tool produced is approved")
    short = floor_failures(rl, m)
    if short:
        raise Refusal("BELOW_FLOOR", "; ".join(short), EXIT_SHORT)
    check_chain(ctx, cand)
    approval = {"message_id": v["reply"]["message_id"], "label": v["choice"]["label"]}
    rec = records.build("asset", **{**strip(cand), "state": "approved", "s3_key": s3_key, **m,
                                    "approved_at": records.now_iso(), "approval": approval, "candidate": a.asset})
    key = records.asset_key(ctx.spec_id, rl.name)
    existing = memory.get(ctx, key)
    if existing is not None and not a.replace_offer:
        raise Refusal("ALREADY_APPROVED", f"{rl.name} is approved already; replacing it follows a Regenerate offer "
                      "(`--replace-offer <id>`)")
    if existing is not None:
        replace_by_regenerated(ctx, a.replace_offer, rl.name, cand, a.asset)
    write(ctx, key, rec, replace={"_updated_at": existing.get("updatedAt")} if existing else None)
    mark_approved(ctx, rl.name, key)
    return {"asset": key, "measured": m,
            **({"model": cand["model"], "policy": cand["policy"]} if cand.get("origin") == "generated" else {})}


def replace_by_regenerated(ctx: RunContext, offer_id: str, role_name: str, cand: dict[str, Any], key: str) -> None:
    """An approved file is replaced once, by a candidate the owner's Regenerate press for its role made."""
    offer = regenerate_offer(ctx, offer_id, SONG_ROLES if role_name in SONG_ROLES else (role_name,))["offer"]
    if cand.get("regenerate_offer") != offer_id:
        raise Refusal("NOT_REGENERATED", f"{key} was not made by the Regenerate press of offer {offer_id}")
    if offer.get("replaced_at"):
        raise Refusal("OFFER_USED", f"offer {offer_id} already replaced the approved {role_name}")
    try:
        write(ctx, offer["_key"], records.build("offer", **{**strip(offer), "replaced_at": records.now_iso()}),
              replace=offer)
    except memory.Conflict:
        raise Refusal("OFFER_USED", f"offer {offer_id} changed while it was being used") from None


def record_rendered(ctx: RunContext, a: argparse.Namespace) -> dict[str, Any]:
    """A file a step rendered from approved assets (the video template's outputs), measured and recorded.

    Its approval is derived from its sources, as the text square's is from the clean square: the step
    renders only from approved assets, and the owner's review of the render is the step's own.
    """
    if not a.role or not a.file or not a.source:
        raise Refusal("USAGE", "record rendered needs --role, --file and at least one --source asset key")
    rl = role(a.role)
    if rl.name in records.GENERATED_ROLES:
        raise Refusal("ROLE_GENERATED", f"{rl.name} is generated and approved by the owner, not rendered")
    for key in a.source:
        if read_asset(ctx, key).get("state") != "approved":
            raise Refusal("NOT_APPROVED", f"{key} is not approved; a render uses approved assets only")
    path = Path(a.file)
    if rl.medium == "image":
        need_pillow()
    m = measured_record(path, rl.medium)
    short = floor_failures(rl, m)
    if short:
        raise Refusal("BELOW_FLOOR", "; ".join(short) + " — re-render it from its sources", EXIT_SHORT, measured=m)
    key_s3 = storage.upload(path, name=path.name)
    rec = records.build("asset", role=rl.name, origin="rendered", state="approved", made_in=made_in(ctx), source_asset=a.source[0],
                        sources=a.source, s3_key=key_s3, **m, approved_at=records.now_iso(),
                        approval={"derived_from": a.source})
    key = records.asset_key(ctx.spec_id, rl.name)
    existing = memory.get(ctx, key)
    write(ctx, key, rec, replace={"_updated_at": existing.get("updatedAt")} if existing else None)
    return {"asset": key, "measured": m, "s3_key": key_s3}


def cmd_stage(a: argparse.Namespace) -> dict[str, Any]:
    ctx = read_context()
    ctx.need("spec_id", "process_id", "project_id")
    d = destination(a.dest)
    rec = read_cover(ctx, a.asset)
    if rec.get("state") != "approved":
        raise Refusal("NOT_APPROVED", f"{a.asset} is not approved")
    if rec.get("role") not in d.roles:
        raise Refusal("STAGE_ROLE", f"{a.asset} is a {rec.get('role')}; {d.name} takes {', '.join(d.roles)} only")
    check_chain(ctx, rec)
    path = storage.download(rec["s3_key"], scratch("stage-source"))
    if d.medium == "image":
        need_pillow()
    m = measure.image(path) if d.medium == "image" else measure.media(path)
    if m["sha256"] != rec["sha256"]:
        raise Refusal("NOT_THE_TOOLS_FILE", f"the stored file of {a.asset} is not the one the tool recorded")
    fails = failures(d, m, bytes_checked=False)
    if fails:
        raise Refusal("STAGE_REFUSED", "; ".join(fails), EXIT_SHORT, measured=m, offer_hint=d.remedy)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    staged = path
    if d.max_bytes and m["bytes"] > d.max_bytes:
        staged = reencode_under(path, d.max_bytes, d.matte)
    elif d.formats and out.suffix.lower() in (".jpg", ".jpeg") and m.get("format") != "JPEG":
        staged = reencode_under(path, d.max_bytes or 1 << 40, d.matte)
    final = measure.image(staged) if d.medium == "image" else measure.media(staged)
    fails = failures(d, final)
    if fails:
        raise Refusal("STAGE_REFUSED", "; ".join(fails), EXIT_SHORT, measured=final, offer_hint=d.remedy)
    suffix = {"JPEG": ".jpg", "PNG": ".png"}.get(final.get("format") or "", out.suffix)
    if out.suffix.lower() != suffix and d.medium == "image":
        out = out.with_suffix(suffix)
    shutil.copyfile(staged, out)
    hrec = records.build("handoff", dest=d.name, asset=a.asset, measured=final,
                         minimum={"w": d.minimum[0], "h": d.minimum[1]}, result="ok", at=records.now_iso(),
                         out=str(out))
    hkey = f"handoff:{ctx.spec_id}:{d.name}"
    existing = memory.get(ctx, hkey)
    write(ctx, hkey, hrec, replace={"_updated_at": existing.get("updatedAt")} if existing else None)
    return {"handoff": hkey, "out": str(out), "measured": final}


def reencode_under(path: Path, max_bytes: int, matte: str = "white") -> Path:
    """JPEG with falling quality until the file is under `max_bytes`; the pixels' size never changes.

    Normalised first (engines.normalize: orientation, sRGB, alpha on the matte), saved 4:4:4 so red
    text keeps its edges, and tagged sRGB.
    """
    from PIL import Image
    with Image.open(path) as im:
        im.load()
        rgb, _ = engines.normalize(im, matte)
    icc = engines.srgb_bytes()
    for q in (95, 92, 90, 87, 85, 82, 80, 75, 70):
        out = scratch(f"staged-q{q}.jpg")
        rgb.save(out, "JPEG", quality=q, optimize=True, subsampling=0, icc_profile=icc)
        if out.stat().st_size <= max_bytes:
            return out
    raise Refusal("STAGE_TOO_LARGE", f"no JPEG quality down to 70 brings the file under {max_bytes} bytes",
                  EXIT_SHORT)


def cmd_adopt(a: argparse.Namespace) -> dict[str, Any]:
    """Adoption on demand, for audit and tests; every command that reads a cover adopts on first need."""
    ctx = read_context()
    ctx.need("spec_id", "process_id", "project_id")
    need_pillow()
    if memory.query(ctx, f"asset:{ctx.spec_id}:cover-", limit=1) and not a.dry_run:
        raise Refusal("ALREADY_ADOPTED", "this release has cover records already")
    out = adopt_legacy(ctx, dry_run=a.dry_run)
    if out is None:
        raise Refusal("NOTHING_TO_ADOPT", "the cover step has no passed run with cover files for this release")
    return out


def read_cover(ctx: RunContext, key: str) -> dict[str, Any]:
    """An asset record, after adopting this release's old covers on first need; a missing old one says why."""
    if key.startswith(f"asset:{ctx.spec_id}:cover-"):
        ensure_adopted(ctx)
        if memory.get(ctx, key) is None:
            why = legacy_refusal(ctx, records.parse_key(key)[2])
            if why is not None:
                raise why
    return read_asset(ctx, key)


def cmd_get(a: argparse.Namespace) -> dict[str, Any]:
    ctx = read_context()
    if ctx.spec_id and a.key.startswith(f"asset:{ctx.spec_id}:cover-"):
        ensure_adopted(ctx)
    entry = memory.get(ctx, a.key)
    if entry is None:
        return {"key": a.key, "found": False}
    data, why = records.validated(entry)
    if data is None:
        return {"key": a.key, "found": True, "refused": why}
    return {"key": a.key, "found": True, "data": data, "updatedAt": entry.get("updatedAt")}


def cmd_query(a: argparse.Namespace) -> dict[str, Any]:
    ctx = read_context()
    if ctx.spec_id and (f"asset:{ctx.spec_id}:cover-".startswith(a.prefix) or
                        a.prefix.startswith(f"asset:{ctx.spec_id}:cover-")) and a.prefix.startswith("asset:"):
        ensure_adopted(ctx)
    ok, refused = [], []
    for entry in memory.query(ctx, a.prefix):
        data, why = records.validated(entry)
        (ok.append({"key": entry.get("key"), "data": data}) if data is not None
         else refused.append({"key": entry.get("key"), "reason": why}))
    return {"records": ok, "refused": refused}


def cmd_schema(a: argparse.Namespace) -> dict[str, Any]:
    return {"roles": {r.name: {"medium": r.medium, "ratio": r.ratio, "target": r.target, "floor": r.floor}
                      for r in ROLES.values()},
            "destinations": {d.name: {"minimum": d.minimum, "target": d.target, "formats": d.formats,
                                      "max_bytes": d.max_bytes, "remedy": d.remedy} for d in DESTINATIONS.values()},
            "origins": records.ORIGINS, "actions": records.ACTIONS, "stages": records.STAGES,
            "policy_keys": policy.KEYS, "exit_codes": {"ok": 0, "refused": 2, "internal": 3, "short": 5,
                                                       "provider": 6, "engine": 7}, "v": records.V}


def cmd_audit_memory(a: argparse.Namespace) -> dict[str, Any]:
    """Generated assets whose recorded setting text is not the setting in force now."""
    ctx = read_context()
    findings, texts = [], {}
    for kind in ("image", "music", "video"):
        try:
            texts[kind] = policy.current_text(kind)[1]
        except Refusal as e:
            texts[kind] = e
    for entry in memory.query(ctx, "asset:"):
        data, why = records.validated(entry)
        if data is None:
            findings.append({"key": entry.get("key"), "refused": why})
            continue
        if data.get("origin") != "generated":
            continue
        t = texts[kind_of(ROLES[data["role"]])]
        if isinstance(t, Refusal):
            findings.append({"key": entry.get("key"), "setting": t.code})
        elif data["policy"].get("text") != t:
            findings.append({"key": entry.get("key"), "made_under": data["policy"].get("text"), "setting": t,
                             "model": data.get("model")})
    legacy = [e.get("key") for p in ("covers:", "cover:") for e in memory.query(ctx, p)]
    return {"findings": findings, "legacy_keys": legacy}


def cmd_audit_recipe(a: argparse.Namespace) -> dict[str, Any]:
    """Recipe lines that name a model, a provider, or a size or resolution of their own (CONTRACT.md)."""
    pv = providers.current()
    ids = sorted({m["id"] for m in pv.catalogue("")}, key=len, reverse=True)
    families = sorted({re.split(r"[-_]?\d", i, maxsplit=1)[0] for i in ids if re.split(r"[-_]?\d", i, maxsplit=1)[0]},
                      key=len, reverse=True)
    findings = []
    for f in a.files:
        for no, raw in enumerate(Path(f).read_text(encoding="utf-8").splitlines(), start=1):
            line = NOT_DRIFT.sub(" ", raw)
            hits = [i for i in ids if re.search(rf"(?<![\w-]){re.escape(i)}(?![\w-])", line)]
            hits += [fam for fam in families if len(fam) > 3 and fam not in hits
                     and re.search(rf"(?<![\w-]){re.escape(fam)}[-\d]", line)]
            if SIZE_FLAGS.search(line):
                hits.append("size-or-resolution-flag")
            # The recipe names no provider: it names the skill, the owner's settings and the destinations.
            if re.search(rf"\b(?:{re.escape(pv.NAME)}|{re.escape(pv.CREDENTIAL)})\b", line, re.I):
                hits.append("provider-name")
            if hits:
                findings.append({"file": f, "line": no, "found": sorted(set(hits)), "text": raw.strip()[:200]})
    return {"drift": bool(findings), "findings": findings}


# ── what is out: exposure, the scan, and the release date ─────────────────────────────────────────

SCAN_SOURCE_DISTROKID = "Create Music Release (from the distributor)"
SESSION_KEY = "DISTROKID_COM_SESSION"
DISTRIBUTOR_DOMAIN = "distrokid.com"
AUDIO_STEP = "Generate audio"


def made_in(ctx: RunContext) -> dict[str, Any]:
    """Which chat and which run of it made a record; "this run" against "an earlier run" is told by it."""
    return {"chat_id": ctx.chat_id, "run_id": ctx.run_id, "run_started_at": ctx.started()}


def config_value(key: str, *, required: bool = True) -> str | None:
    """A project setting read through the platform, never the environment (a run's env can be set by hand)."""
    value, _ = policy.stored_setting(key)
    value = value.strip() if isinstance(value, str) else None
    if required and not value:
        raise Refusal("SETTING_MISSING", f"{key} is not set for this project; the owner sets it on the credentials "
                      "page", key=key)
    return value


def raw_record(ctx: RunContext, key: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """A record of another skill's kind (youtube-records' release): its data and its entry."""
    entry = memory.get(ctx, key)
    data = (entry or {}).get("data")
    return (data if isinstance(data, dict) else None), entry


def scan_record(ctx: RunContext) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    key = f"publish-scan:{ctx.spec_id}"
    entry = memory.get(ctx, key)
    if entry is None:
        return None, None
    data, why = records.validated(entry)
    if data is None:
        raise Refusal("RECORD_REFUSED", f"{key} is not a record this tool wrote: {why}")
    return data, entry


def exposure_now(ctx: RunContext, fresh_for: str | None = None, since: str | None = None) -> dict[str, Any]:
    ctx.need("spec_id", "process_id", "project_id")
    scan, _ = scan_record(ctx)
    release, _ = raw_record(ctx, f"release:{ctx.spec_id}")
    # What went out is the publications' (ADR-689), as `scan publications` read this release's set; no
    # `publish:` record decides it. A YouTube part an older scan wrote from the channel's uploads is no read
    # of the queue, so it is not verified until a step reads the queue (no fallback for older data), and
    # what its matcher found public or scheduled counts for nothing (`exposure.compute`).
    yt = (scan or {}).get("youtube")
    if isinstance(yt, dict) and yt.get("source") != "publications":
        scan = {**scan, "youtube": {**yt, "verified": False}}
    publications = ((scan or {}).get("youtube") or {}).get("publications") or []
    answer = exposure.compute(scan, publications, release, run_started=ctx.started(),
                              title=release_title(ctx, release))
    if fresh_for is not None:
        exposure.check_fresh(answer, fresh_for, ctx.started(), since)
    return answer


def out_refusal(exp: dict[str, Any], what: str) -> Refusal:
    """Why nothing is offered or carried out for an out release, naming what is out."""
    def named(p: dict[str, Any]) -> str:
        where = PLATFORM_NAMES.get(str(p.get("platform") or "youtube"), str(p.get("platform")))
        return f"{p.get('video_id') or p.get('role') or '?'} ({where})"

    parts = []
    if exp["public"]:
        parts.append("public: " + ", ".join(named(p) for p in exp["public"]))
    if exp["scheduled"]:
        parts.append("scheduled: " + ", ".join(named(s) for s in exp["scheduled"])
                     + " (remove it on the platform by hand first if the covers must change)")
    if exposure._listed(exp["distrokid"].get("state")):
        parts.append(f"listed on the distributor ({exp['distrokid']['state']})")
    return Refusal("RELEASE_OUT", f"this release is out — {'; '.join(parts)}: {what}", exposure=exp)


def cmd_exposure(a: argparse.Namespace) -> dict[str, Any]:
    ctx = read_context()
    return exposure_now(ctx, a.fresh_for)


def foreign_record(ctx: RunContext, template_id: str, key: str) -> dict[str, Any] | None:
    from release_media.proc import platform
    ctx.need("project_id")
    data = platform(["get-template-record", "--spec-template-id", template_id, "--project-id", ctx.project_id,
                     "--key", key])
    data = (data or {}).get("data") if isinstance(data, dict) and "data" in data else data
    return data if isinstance(data, dict) and data else None


def channel_profile(ctx: RunContext, template_id: str) -> dict[str, Any]:
    prof = foreign_record(ctx, template_id, "profile:channel")
    if not prof or not prof.get("channel_id"):
        raise Refusal("PROFILE_MISSING", "profile:channel is missing in YouTube Onboarding's memory: the owner re-runs "
                      "its \"Create the channel\"; nothing is read without the channel it names")
    return prof


TEXT_STEP = "Create text content"
# Task 1's summary row holding the approved song's title (design, "Task Artifacts", Task 1).
TITLE_ROW = re.compile(r"^\|\s*Title\s*\|\s*(.+?)\s*\|\s*$", re.M)


def task_one_title(data: dict[str, Any]) -> str | None:
    """The Title row of Task 1's latest passed summary, as `get-spec-context` returns it."""
    for t in data.get("tasks") or []:
        if isinstance(t, dict) and t.get("name") == TEXT_STEP:
            m = TITLE_ROW.search(str(((t.get("artifacts") or {}).get("summary")) or ""))
            if m:
                return m.group(1)
    return None


_SPEC_CONTEXT: dict[str, dict[str, Any]] = {}


def spec_context(ctx: RunContext) -> dict[str, Any]:
    """This chat's `get-spec-context`, read once per command."""
    from release_media.proc import platform
    ctx.need("chat_id")
    if ctx.chat_id not in _SPEC_CONTEXT:
        data = platform(["get-spec-context", "--chat-id", ctx.chat_id]) or {}
        if data.get("spec_id") and data["spec_id"] != ctx.spec_id:
            raise Refusal("RUN_CONTEXT_MISSING", f"this chat's instance is {data['spec_id']}, not {ctx.spec_id}")
        _SPEC_CONTEXT[ctx.chat_id] = data
    return _SPEC_CONTEXT[ctx.chat_id]


def title_answer(ctx: RunContext, candidates: list[str]) -> str | None:
    """The title the owner pressed, if it is still one of the titles in disagreement."""
    got = scan_answers(ctx, None, "title").get("title")
    if not got or got.get("action") != "is-title":
        return None
    offer = read_offer(ctx, got["offer"])
    chosen = next((c.get("title") for c in offer.get("choices") or [] if c.get("label") == got.get("label")), None)
    return next((c for c in candidates if chosen and distrokid.tokens(c) == distrokid.tokens(chosen)), None)


# What the platform names an instance until someone renames it: a manual start takes the recipe's name as
# it is (createSpecFromTemplateWorkflow: `command.name ?? template.name`); a schedule's fire renders its
# pattern, by default the recipe's name and the fire's date ("{{template.name}} · {{date.short}}", M/D/YYYY;
# the database's older default "{{template.name}} {{date}}", YYYY-MM-DD; or the ISO time, {{ts}}). A
# dialog-made schedule holds the recipe's name as it was then, an unknown token stays literal ("{date}"),
# and a person may name an instance anything. No list of shapes is complete, so this only asks early: a
# name it lets through is still a candidate, never a title that can read "absent" (review 6, R6-1).
PLATFORM_SHAPED = re.compile(r"[{}]|\d{4}-\d{1,2}-\d{1,2}|\d{1,2}/\d{1,2}/\d{2,4}|\(\d+\)|\bcopy\b", re.I)
GENERIC_NAME_WORDS = {"new", "release", "releases", "untitled", "instance", "draft", "create", "music", "spec",
                      "copy", "single", "song", "test"}


def _has_run(words: list[str], run: list[str]) -> bool:
    return bool(run) and any(words[i:i + len(run)] == run for i in range(len(words) - len(run) + 1))


def default_instance_name(name: str, recipe_name: str, recipe_id: str | None = None) -> bool:
    """Whether `name` looks like one the platform gave, so it is asked at once. `recipe_name` is the
    recipe's name, or "" when it is not known."""
    words = distrokid.tokens(name)
    if not words or PLATFORM_SHAPED.search(name) or (recipe_id and recipe_id.lower() in name.lower()):
        return True
    if all(w in GENERIC_NAME_WORDS for w in words):
        return True
    return _has_run(words, distrokid.tokens(recipe_name or ""))


def recipe_name(ctx: RunContext, name: str) -> str | None:
    """This recipe's own name, "" when no search finds it, None when the recipes cannot be read. A step has
    no read of its template by id, so it is searched by the name's words (each a substring a template name
    holds), keeping only this process's own template: a renamed recipe is found by what they share."""
    from release_media.proc import platform
    needles = [w for w in dict.fromkeys(distrokid.tokens(name)) if len(w) >= 3][:4]
    for needle in needles:
        try:
            found = (platform(["find-spec-template", "--name", needle, "--project-id", ctx.project_id,
                               "--limit", "50"]) or {}).get("templates") or []
        except Refusal:
            return None
        own = [t.get("name") for t in found if t.get("specTemplateId") == ctx.process_id]
        if own:
            return own[0]
    return ""


def release_title(ctx: RunContext, release: dict[str, Any] | None) -> str:
    return bound_title(ctx, release)[0]


def bound_title(ctx: RunContext, release: dict[str, Any] | None) -> tuple[str, dict[str, Any] | None]:
    """The title a release is read under, bound to the song: never a name nothing checked; and, when it is
    only a candidate (the instance's name, with no Title row and no recorded title), what the owner is
    asked if nothing is found under it.

    Task 1 approves the song's title with the owner and names the instance after it before anything is
    read (1.7a), so in Task 1 the instance's name is the title. Every later step reads it only when the
    instance's name, Task 1's Title row and the release record's title agree; otherwise the owner says
    which is the song's (a press, remembered), and until then nothing is read: the owner may rename an
    instance in the list, and a name read as the title gave "absent" for a song that was out.
    """
    data = spec_context(ctx)
    name = data.get("spec_name")
    candidate = None
    if ctx.step_title == TEXT_STEP:
        title, source = name, "the instance's name"
    else:
        first, recorded = task_one_title(data), (release or {}).get("title")
        named = [t for t in (first, name, recorded) if t and distrokid.tokens(t)]
        candidates = [t for i, t in enumerate(named) if distrokid.tokens(t) not in
                      [distrokid.tokens(u) for u in named[:i]]]
        if not candidates:
            title, source = first or name, f"{TEXT_STEP}'s Title row and the instance's name"
        elif first and len(candidates) == 1:
            title, source = first, f"{TEXT_STEP}'s Title row"
        elif (not first and len(candidates) == 1 and name and distrokid.tokens(name) == distrokid.tokens(candidates[0])
              and title_answer(ctx, candidates) is None
              and (known := recipe_name(ctx, name)) is not None
              and not default_instance_name(name, known, ctx.process_id)):
            # No Title row, and no record says otherwise: Task 1 names the instance after the song once
            # its title is known (1.7a), so the name is the song's title as a candidate. It binds only
            # when the song is found under it; a scan that finds nothing asks the owner instead of
            # reading "absent" (review 6, R6-1). A name that looks like the platform's is asked at once.
            title, source = name, "the instance's name (no Title row; a candidate until the song is found)"
            candidate = {"first": None, "name": name, "recorded": recorded, "candidates": candidates}
        else:
            title = title_answer(ctx, candidates)
            if title is None:
                raise title_question(ctx, first, name, recorded, candidates)
            source = "the owner's answer"
    if not distrokid.tokens(title or ""):
        raise Refusal("TITLE_MISSING", f"{source} gives no title with words ({title!r}): Task 1 names the instance "
                      "after the approved song before the platforms are read")
    return title, candidate


def found_under(part: dict[str, Any] | None, title: str) -> bool:
    """Whether a part read under this title found the song: a listing, or a video of it."""
    part = part or {}
    if part.get("title_tokens") != distrokid.tokens(title):
        return False
    # The queue's part found it when this release's set holds any item: the set is keyed by the instance.
    return exposure._listed(part.get("state")) or bool(part.get("publications"))


def unconfirmed_candidate(ctx: RunContext, candidate: dict[str, Any], title: str, where: str) -> Refusal:
    return title_question(ctx, **candidate, note=f"nothing on {where} or elsewhere was found under {title!r}, and a "
                          "name nothing was found under is never read as \"not out\"")


def title_question(ctx: RunContext, first: str | None, name: str | None, recorded: str | None,
                   candidates: list[str], note: str | None = None) -> Refusal:
    """Ask the owner which title is the song's (once per set of titles), and refuse until he has said."""
    said = [f"{TEXT_STEP} approved {first!r}" if first else f"{TEXT_STEP} has no passed summary with a Title row",
            f"the instance is named {name!r}"] + ([f"the release record says {recorded!r}"] if recorded else []) \
        + ([note] if note else [])
    asked = None
    shown = [[distrokid.tokens(c.get("title") or "") for c in o.get("choices") or []] for o in open_offers(ctx, "title")]
    if candidates and ctx.started_by == "person" and [distrokid.tokens(c) for c in candidates] not in shown:
        choices = [{"label": f"The song is {c}", "action": "is-title", "subject": "title", "title": c}
                   for c in candidates]
        asked = offer_questions(ctx, "title", "The release's title is not certain: " + "; ".join(said) + ". Which "
                                "is the song's title? Nothing is read on YouTube or DistroKid until you say.", choices)
    return Refusal("TITLE_UNCONFIRMED", "the title this release is read under is not certain: " + "; ".join(said)
                   + (f". The owner is asked (offer {asked['offer']}): `cmr.py await --offer {asked['offer']}`, then "
                      "the read again" if asked else ". A person starts the step to be asked which is the song's"),
                   **({"offer": asked["offer"]} if asked else {}))


def read_json_file(path: str, what: str) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise Refusal("USAGE", f"{what} {path} is not readable JSON: {e}") from None


def own_claim(ctx: RunContext, claim: dict[str, Any]) -> bool:
    return (claim.get("chat_id") == ctx.chat_id and claim.get("run_id") == ctx.run_id
            and claim.get("run_started_at") == ctx.started())


def scan_claim_holds(ctx: RunContext, rec: dict[str, Any] | None) -> None:
    claim = (rec or {}).get("claim") or {}
    if not own_claim(ctx, claim) or claim.get("ended"):
        raise Refusal("SCAN_NOT_CLAIMED", "this run has not claimed the scan of this release, or its claim has ended: "
                      "`cmr.py scan begin` first (one scanner at a time), or `--dry-run` to read without writing")


def write_part(ctx: RunContext, part: str, value: dict[str, Any]) -> None:
    """One part of the scan record, written on the version read; a lost race merges it into the newer one."""
    key = f"publish-scan:{ctx.spec_id}"
    for attempt in (1, 2):
        data, entry = scan_record(ctx)
        scan_claim_holds(ctx, data)
        merged = {k: v for k, v in (data or {}).items() if k != "v"}
        merged[part] = value
        # Each write renews the claim's lease: a scanner still writing is alive.
        merged["claim"] = {**merged["claim"], "renewed_at": records.now_iso()}
        try:
            write(ctx, key, records.build("publish-scan", **merged),
                  replace={"_updated_at": entry.get("updatedAt")} if entry else None)
            return
        except memory.Conflict:
            if attempt == 2:
                raise


def audio_seconds(ctx: RunContext) -> float | None:
    """The song's length: the approved audio's record, or the latest passed audio run's file."""
    for role_name in SONG_ROLES:
        entry = memory.get(ctx, records.asset_key(ctx.spec_id, role_name))
        data = (entry or {}).get("data") or {}
        if isinstance(data.get("duration_s"), (int, float)):
            return float(data["duration_s"])
    for inst in step_instances(ctx, AUDIO_STEP)["instances"]:
        if inst.get("specId") != ctx.spec_id or not inst.get("run"):
            continue
        for art in inst.get("artifacts") or []:
            if art.get("s3Key") and str(art.get("filename") or "").lower().endswith((".mp3", ".wav", ".m4a", ".flac")):
                m = measure.media(storage.download(art["s3Key"], scratch("audio" + Path(art["filename"]).suffix)))
                if m.get("duration_s"):
                    return float(m["duration_s"])
    return None


def offer_questions(ctx: RunContext, subject: str, text: str, choices: list[dict[str, Any]],
                    supersedes: tuple[str, ...] = (), **extra: Any) -> dict[str, Any]:
    """Send a question as buttons; each label carries the offer id, as every offer's does.

    A newer question supersedes every earlier open one of the same subject, so an older press (an
    earlier "None of these") never settles it (the multi-press rule), and of each subject in `supersedes`:
    questions that read the same chat up to their Done must never be open at once.
    """
    oid = secrets.token_hex(2)
    for c in choices:
        c["label"] = f"{c['label']} · {oid}"
    offered_at = records.now_iso()
    older = [o for sub in (subject, *supersedes) for o in open_offers(ctx, sub)]
    rec = records.build("offer", id=oid, subject=subject, subjects=sorted({c["subject"] for c in choices}),
                        choices=choices, offered_at=offered_at, **extra)
    chat.send_buttons(ctx, text, [{"label": c["label"], "command": c["label"]} for c in choices])
    # Recorded only once the owner can see it: an unsent question would be the newest for its items and
    # shadow the presses on the one he has. A failed record write after the send leaves a question
    # nobody reads, which is asked again; never the other way round.
    write(ctx, f"offer:{ctx.spec_id}:{oid}", rec)
    # Only a question the owner can see supersedes the older one: a failed send leaves that one open.
    for old in older:
        write(ctx, old["_key"], records.build("offer", **{**strip(old), "superseded_at": offered_at}), replace=old)
    return {"offer": oid, "choices": choices, "offered_at": offered_at}


def open_offers(ctx: RunContext, subject: str) -> list[dict[str, Any]]:
    out = []
    for e in memory.query(ctx, f"offer:{ctx.spec_id}:"):
        data, _ = records.validated(e)
        if data and data.get("subject") == subject and not data.get("superseded_at"):
            out.append({**data, "_key": e["key"], "_updated_at": e.get("updatedAt")})
    return out


def pressed(ctx: RunContext, offer_id: str | None, subject: str) -> dict[str, dict[str, Any]]:
    """The owner's presses on a question, as the chat holds them; memory's copy is never read.

    Only the open offer of that subject is read: a superseded one is refused, never counted.
    """
    if not offer_id:
        return {}
    offer = read_offer(ctx, offer_id)
    if offer.get("subject") != subject:
        raise Refusal("OFFER_SUBJECT", f"offer {offer_id} is not a {subject} question")
    if offer.get("superseded_at"):
        newer = [o["id"] for o in open_offers(ctx, subject)]
        raise Refusal("OFFER_SUPERSEDED", f"offer {offer_id} was superseded at {offer['superseded_at']}"
                      + (f" by {', '.join(newer)}: read that one's answers" if newer else ""), open=newer)
    return chat.first_presses(offer, chat.messages_after(ctx, offer["offered_at"], 1))["answers"]


def scan_answers(ctx: RunContext, offer_id: str | None, subject: str) -> dict[str, dict[str, Any]]:
    """The owner's answer for each upload or entry, from the newest question that listed it.

    Every question of the subject is read, with or without `offer_id`: an answer is remembered by the
    chat, so a later scan (another step's, or a run a dependency started, which asks nothing) reads it
    and never puts the same upload to the owner again. `offer_id`, when given, must be the open question
    of the subject (an older one is refused). A "None of these" answers only the items its own question
    listed, never one it did not show (a recorded entry, or one the list gained since); and an item
    asked again is answered only by the newer question, so an older press never settles it.
    """
    if offer_id:
        pressed(ctx, offer_id, subject)  # refuses a superseded or foreign offer
    offers = sorted((o for o in subject_offers(ctx, subject)), key=lambda o: o["offered_at"])
    newest: dict[str, dict[str, Any]] = {}
    for o in offers:
        for item in o.get("subjects") or []:
            if item != "*":
                newest[item] = o
    out: dict[str, dict[str, Any]] = {}
    for o in offers:
        mine = [i for i, at in newest.items() if at["id"] == o["id"]]
        if not mine:
            continue
        # A press still counts after a newer question was sent: that question lists other items, and an
        # item both list is answered by the newer one only (above), so the cut would lose answers, not guard them.
        live = {k: v for k, v in o.items() if k != "superseded_at"}
        got = chat.first_presses(live, chat.messages_after(ctx, o["offered_at"], 1))["answers"]
        for item in mine:
            if item in got:
                out[item] = {**got[item], "offer": o["id"]}
            elif "*" in got and got["*"].get("action") == "none-of-these":
                out[item] = {**got["*"], "offer": o["id"]}
    return out


def subject_offers(ctx: RunContext, subject: str) -> list[dict[str, Any]]:
    out = []
    for e in memory.query_all(ctx, f"offer:{ctx.spec_id}:"):
        data, _ = records.validated(e)
        if data and data.get("subject") == subject:
            out.append(data)
    return out


def listed_items(ctx: RunContext, subject: str) -> set[str]:
    return {i for o in subject_offers(ctx, subject) for i in o.get("subjects") or [] if i != "*"}


def pending_items(ctx: RunContext, subject: str) -> dict[str, str]:
    """Each item an open (not superseded) question lists, with that question's offer id."""
    return {i: o["id"] for o in open_offers(ctx, subject) for i in o.get("subjects") or [] if i != "*"}


# Which parts of the scan each step reads (the recipe's step access); a step that finds another step's
# scan reads again the part it holds and that scan did not give it.
# `youtube` is the queue's part (`scan publications`): YouTube's, and Instagram's and Facebook's with it.
STEP_PARTS = {"Create text content": ("distrokid",), "Create cover images": ("youtube", "distrokid"),
              "Create music story shorts": ("youtube", "distrokid"),
              "Propose the release's posts": ("youtube", "distrokid"),
              "Distribute single to DistroKid": ("distrokid",), "Propose story shorts": ("distrokid",)}


# Refusals of what the agent passed, not of the read: the agent corrects them and goes on in the same claim.
INPUT_ERRORS = ("USAGE", "SCAN_NOT_CLAIMED", "OFFER_SUPERSEDED", "OFFER_SUBJECT", "OFFER_MISSING")


def cmd_scan(a: argparse.Namespace) -> dict[str, Any]:
    ctx = read_context()
    ctx.need("spec_id", "process_id", "project_id", "chat_id")
    if a.part != "publications" and (a.reissue_of is not None or a.not_a_reissue or a.reissue_set is not None):
        raise Refusal("USAGE", "--reissue-of and --not-a-reissue are the owner's word to `scan publications`")
    try:
        return {"begin": scan_begin, "end": scan_end, "publications": scan_publications,
                "distrokid": scan_distrokid, "links": scan_links}[a.part](ctx, a)
    except Refusal as e:
        # A read the tool refuses ends the scan: the step stops on it, and a claim left behind would lock
        # the release (a claim never expires). A typo is not a stop, and a read without the claim has none.
        if a.part in ("publications", "distrokid", "links") and not a.dry_run and e.code not in INPUT_ERRORS:
            data, _ = scan_record(ctx)
            claim = (data or {}).get("claim") or {}
            if own_claim(ctx, claim) and not claim.get("ended"):
                end_claim(ctx, f"{e.code}: {str(e)[:300]}")
                e.extra["scan"] = "failed"
        raise


def parts_missing(ctx: RunContext) -> tuple[list[str], dict[str, str]]:
    """The parts this step holds that the scan record lacks, or that were read before this run or under
    another title; and the parts read in this run that wait for the owner's answers, with their question.

    A part that waits for answers is not read again: a new read would send a new question, superseding
    the one the owner may be pressing; the step reads the answers (`--answers <offer>`) instead.
    """
    data, _ = scan_record(ctx)
    start = ts(ctx.started())
    release, _ = raw_record(ctx, f"release:{ctx.spec_id}")
    missing, awaiting = [], {}
    for part in STEP_PARTS.get(ctx.step_title or "", ("youtube", "distrokid")):
        got = (data or {}).get(part) or {}
        at = ts(got.get("as_of"))
        fresh = at is not None and (start is None or at >= start)
        question = got.get("question") or {}
        if fresh and question.get("open") and question.get("offer"):
            awaiting[part] = question["offer"]
            continue
        read = got.get("verified") and got.get("source") == "publications" if part == "youtube" \
            else got.get("state") not in (None, "not verified")
        if read:
            read = got.get("title_tokens") == distrokid.tokens(release_title(ctx, release))
        if not read or not fresh:
            missing.append(part)
    return missing, awaiting


# A scan holds its claim for minutes: it reads two lists and writes two parts, and the owner's answers are
# awaited after `scan end`, never inside the claim. A claim not renewed for this long is taken as abandoned
# even when the platform cannot say that its step stopped (the review's stale claim: a claim never expires).
LEASE_MINUTES = 30


def claim_free(ctx: RunContext, claim: dict[str, Any], status: dict[str, Any]) -> str | None:
    """Why another run's live claim no longer holds the scan, or None while it does.

    The same chat is the same step, and this run is that step's live run, so the earlier run has ended (a
    retry). Another step without an active run ended without `scan end` (a crash, a stop). A lapsed lease
    is the last resort, for a step the platform still calls active.
    """
    if claim.get("chat_id") == ctx.chat_id:
        return "retry"
    if status.get("claimingTaskActive") is False:
        return "ended"
    at = ts(claim.get("renewed_at") or claim.get("claimed_at"))
    if at is not None and (datetime.now(timezone.utc) - at).total_seconds() > LEASE_MINUTES * 60:
        return "lease"
    return None


def intent_free(status: dict[str, Any]) -> str | None:
    """Why a claimed intent that no record names (a next generation whose record write never happened) no
    longer holds the scan, or None while it may: the same rules as `claim_free`, from the intent alone.

    Its step has no active run; or that step's latest run ended after the intent was last changed, so the
    run that claimed it is over even when the step runs again (a retry, this run); or it was not changed
    for the lease. A claim whose step and times are unknown is waited on.
    """
    if status.get("claimingTaskActive") is False:
        return "ended"
    at, ended = ts(status.get("updatedAt")), ts(status.get("claimingTaskLastRunEndedAt"))
    if at is not None and ended is not None and ended > at:
        return "retry"
    if at is not None and (datetime.now(timezone.utc) - at).total_seconds() > LEASE_MINUTES * 60:
        return "lease"
    return None


def settle_stale(intent: str, why: str) -> None:
    """Fail a claim whose scanner ended without ending it: a scan is a read, so nothing is lost by failing it.

    The platform lets only the claiming step settle a claim its live run holds; a lapsed lease is taken over
    without settling (the old scanner's writes are refused, as the record's claim is no longer its).
    """
    from release_media.proc import platform
    if why == "lease":
        return
    reason = {"retry": "an earlier run of this step ended without ending its scan",
              "ended": "the scanner's run ended without ending its scan"}[why]
    try:
        platform(["fail-intent", "--intent-key", intent, "--reason", reason])
    except Refusal as e:
        note(f"the stale claim {intent} was not failed ({e.code}); the next generation is claimed over it")


def scan_begin(ctx: RunContext, a: argparse.Namespace) -> dict[str, Any]:
    """Claim the scan of this release: one scanner at a time, a second one waits and reads the first's result.

    A claim whose scanner ended without `scan end` is taken over (`claim_free`), so no stop, crash or retry
    ever locks a release.
    """
    from release_media.proc import platform
    deadline = time.monotonic() + a.wait
    intent = None
    skip = 0  # generations passed over: claimed by a live step that let its lease lapse
    for _ in range(4):
        data, entry = scan_record(ctx)
        claim = (data or {}).get("claim") or {}
        if own_claim(ctx, claim) and claim.get("intent") and not claim.get("ended"):
            return {"scan": "claimed", "intent": claim["intent"], "generation": data.get("generation")}
        got = None
        if claim.get("intent") and not claim.get("ended"):
            # Another scanner's claim on the record: wait on it while it lives, take it over once it does not.
            intent = claim["intent"]
            st = platform(["intent-status", "--intent-key", intent]) or {}
            while st.get("status") == "claimed":
                why = claim_free(ctx, claim, st)
                if why:
                    settle_stale(intent, why)
                    break
                if time.monotonic() >= deadline:
                    raise Refusal("SCAN_IN_FLIGHT", f"another step is scanning this release ({intent}) and did not "
                                  f"finish in {a.wait} s: read `cmr.py exposure` once it has, never scan it at the "
                                  "same time")
                time.sleep(a.poll)
                st = platform(["intent-status", "--intent-key", intent]) or {}
            else:
                if st.get("status") == "committed":
                    return done_by_another(ctx, intent)
        gen = int((data or {}).get("generation") or 0) + 1 + skip
        intent = f"scan:{ctx.spec_id}:{gen}"
        got = platform(["claim-intent", "--intent-key", intent, "--subject", f"what is out of release {ctx.spec_id}"])
        if (got or {}).get("outcome") == "fresh":
            merged = {k: v for k, v in (data or {}).items() if k != "v"}
            merged.update(generation=gen, claim={"intent": intent, **made_in(ctx), "claimed_at": records.now_iso()})
            try:
                write(ctx, f"publish-scan:{ctx.spec_id}", records.build("publish-scan", **merged),
                      replace={"_updated_at": entry.get("updatedAt")} if entry else None)
            except BaseException:
                # A claim no record names would be waited on by every later scan: it is failed before the
                # refusal goes up, so the next scan claims this generation again (review 4, H2).
                try:
                    platform(["fail-intent", "--intent-key", intent, "--reason",
                              "the scan record could not be written after the claim"])
                except Refusal as e:
                    note(f"the claim {intent} was not failed ({e.code}); a later scan takes it over")
                raise
            return {"scan": "claimed", "intent": intent, "generation": gen}
        # The next generation is another scanner's, claimed before it wrote the record: wait on it while it
        # lives, by the same rules as a claim on the record, for its record write may never come.
        # claim-intent's "exists" names the status, not whether the claimer still runs: intent-status does.
        st = platform(["intent-status", "--intent-key", intent]) or {}
        while st.get("status") == "claimed":
            why = intent_free(st)
            if why:
                settle_stale(intent, why)
                if why == "lease":
                    skip += 1  # a live step's claim is left to it; the next generation is claimed over it
                break
            if time.monotonic() >= deadline:
                raise Refusal("SCAN_IN_FLIGHT", f"another step is scanning this release ({intent}) and did not "
                              f"finish in {a.wait} s: read `cmr.py exposure` once it has, never scan it at the "
                              "same time")
            time.sleep(a.poll)
            st = platform(["intent-status", "--intent-key", intent]) or {}
        else:
            if st.get("status") == "committed":
                return done_by_another(ctx, intent)
        # A failed claim is claimed again as fresh.
    raise Refusal("SCAN_IN_FLIGHT", f"the scan of this release could not be claimed ({intent})")


def done_by_another(ctx: RunContext, intent: str) -> dict[str, Any]:
    missing, awaiting = parts_missing(ctx)
    nxt = []
    if missing:
        nxt.append(f"{', '.join(missing)} is missing, older than this run or read under another title: "
                   "`cmr.py scan begin` again (the next generation) and read it")
    if awaiting:
        nxt.append("; ".join(f"{p} waits for the owner's answers to offer {o}: `cmr.py await --offer {o}`, "
                             f"then `scan begin` and `scan {p} --answers {o}`" for p, o in awaiting.items()))
    return {"scan": "done-by-another", "intent": intent, "exposure": exposure_now(ctx),
            "parts_missing": missing, "awaiting_answers": awaiting, **({"next": "; ".join(nxt)} if nxt else {})}


def end_claim(ctx: RunContext, failed: str | None) -> dict[str, Any]:
    """Commit this run's claim, or fail it with the reason the scan stopped; ending it twice changes nothing."""
    from release_media.proc import platform
    data, entry = scan_record(ctx)
    claim = (data or {}).get("claim") or {}
    if not own_claim(ctx, claim):
        scan_claim_holds(ctx, data)
    if claim.get("ended"):
        return {"scan": claim["ended"], "intent": claim["intent"]}
    if failed:
        platform(["fail-intent", "--intent-key", claim["intent"], "--reason", failed])
    else:
        platform(["commit-intent", "--intent-key", claim["intent"]])
    ended = "failed" if failed else "committed"
    merged = {k: v for k, v in data.items() if k != "v"}
    merged["claim"] = {**claim, "ended": ended, "ended_at": records.now_iso(), **({"reason": failed} if failed else {})}
    try:
        write(ctx, f"publish-scan:{ctx.spec_id}", records.build("publish-scan", **merged),
              replace={"_updated_at": entry.get("updatedAt")})
    except memory.Conflict:
        pass  # the platform's claim is settled; the record's note of it is only a convenience for the next reader
    return {"scan": ended, "intent": claim["intent"]}


def scan_end(ctx: RunContext, a: argparse.Namespace) -> dict[str, Any]:
    out = end_claim(ctx, a.failed)
    return {**out, "exposure": exposure_now(ctx)} if out["scan"] == "committed" else out


# Where the queue holds a post on the platform (youtube-records' ON_PLATFORM).
ON_PLATFORM = ("scheduled", "public", "unlisted", "private", "on_platform")


# The recipe's 9:16 preview runs 30 s and its Short 60 s (design, Task 4): a Short the owner names that
# runs this long or less is taken for the preview.
PREVIEW_MAX_SECONDS = 45


def record_roles(to_record: list[dict[str, Any]], own_set: list[dict[str, Any]]
                 ) -> tuple[list[tuple[dict[str, Any], str]], list[dict[str, Any]]]:
    """Each post to record with the role it takes in this release's set at one destination, and the ones
    no role can take yet (pure).

    A role no live item holds (rejected and cancelled ones free it: the queue's one live item per
    destination and role) is taken as it is. One an item already out holds, or an earlier post here
    took, goes to its next number, `<role>-2` (ADR-814): a second old Short never collides with the first.
    One an item not yet out holds (proposed, approved, being acted on, or unknown) is a conflict, never a
    number: recording beside it would leave that item to go out as a second copy of the post. The owner
    settles it in Publishing (reject or cancel the item), and a later run records the post."""
    holders = {str(f.get("role")): f for f in own_set if f.get("state") not in ("rejected", "cancelled")}
    # An item recorded from the owner's link (a platform id, no texts) holds its role out, its outcome
    # unknown or not: it is a post he linked, never one to reject or cancel.
    out_roles = {r for r, f in holders.items() if f.get("out") in ON_PLATFORM or imported(f)}
    found, conflicts = [], []
    for c in to_record:
        if c.get("format") == "long":
            bases: tuple[str, ...] = ("full-16x9",)
        elif c.get("story"):
            bases = ("story-a", "story-b")
        elif c.get("duration_s") is not None and c["duration_s"] <= PREVIEW_MAX_SECONDS:
            bases = ("preview-9x16",)
        else:
            bases = ("short-9x16",)
        free = [r for r in bases if r not in holders]
        waiting = [r for r in bases if r in holders and r not in out_roles]
        if free:
            role = free[0]
        elif waiting:
            f = holders[waiting[0]]
            conflicts.append({"video_id": c["video_id"], "role": waiting[0], "item": f.get("id"),
                              "state": f.get("state")})
            continue
        else:
            role = next(name for n in itertools.count(2) for r in bases if (name := f"{r}-{n}") not in holders)
        holders[role] = {"role": role, "out": "on_platform"}
        out_roles.add(role)
        found.append((c, role))
    return found, conflicts


def imported(f: dict[str, Any]) -> bool:
    """An item recorded from the owner's link: a platform id, and no texts (`record-publication` gives none)."""
    return bool(f.get("video_id")) and not f.get("title") and f.get("state") not in ("rejected", "cancelled")


def publication_argv(c: dict[str, Any], role: str, set_key: str, label: str, destination: str,
                     idea: str | None) -> list[str]:
    """The flags of one `ai-integration record-publication`: a post already out, which the owner linked and
    the queue does not hold. Its origin is `imported`: the owner's own account of what is out, the census
    ADR-814 and ADR-689 (point 5) record so; the scan itself attributes nothing. A YouTube video the
    platform verified is `verified`; an Instagram or Facebook post, which no read of the run can verify
    (Meta's reads of a post are the worker's, not a run's), is `outcome_unknown`: the verb's word for "the
    run cannot tell", which the owner resolves in Publishing."""
    return ["--set-key", set_key, "--label", label, "--origin", "imported",
            "--outcome", c.get("outcome", "verified"),
            "--destination-id", destination, "--role", role, "--format", c["format"],
            *(["--idea", idea] if idea else []),
            "--platform-id", c["video_id"],
            "--platform-url", c.get("url") or f"https://www.youtube.com/watch?v={c['video_id']}"]


def destinations_read() -> dict[str, Any]:
    """The project's destinations, from the queue's own list: never an id the agent types."""
    from release_media.proc import platform
    return platform(["list-destinations"]) or {}


PLATFORM_NAMES = {"youtube": "YouTube", "instagram": "Instagram", "facebook_page": "Facebook"}


def platforms_of(data: dict[str, Any]) -> dict[str, str]:
    """Each destination's platform, by id (pure)."""
    return {str(d["id"]): str(d.get("platform")) for d in data.get("destinations") or []
            if isinstance(d, dict) and d.get("id")}


def pick_destination(data: dict[str, Any], own_set: list[dict[str, Any]], platform_name: str = "youtube") -> str:
    """The project's one destination of a platform over a `list-destinations` answer already read (pure).
    With several, the one this release's set already uses (a paused one still takes a record: it acts on
    nothing)."""
    found = [d for d in data.get("destinations") or [] if isinstance(d, dict) and d.get("platform") == platform_name]
    name = PLATFORM_NAMES.get(platform_name, platform_name)
    if not found:
        raise Refusal("DESTINATION_MISSING", f"the project has no {name} destination, so a post already out there "
                      f"cannot be recorded: the owner adds the {name} account in Publishing, then the step runs again")
    used = {f.get("destination_id") for f in own_set} & {d.get("id") for d in found}
    if len(found) > 1 and len(used) != 1:
        raise Refusal("DESTINATION_AMBIGUOUS", f"the project has several {name} destinations ("
                      + ", ".join(f"{d.get('label')} {d.get('id')}" for d in found) + "): which one holds this "
                      "post is the owner's to say")
    return str(found[0]["id"] if len(found) == 1 else used.pop())


def same_title_releases(releases: list[dict[str, Any]], spec: str, title: str) -> list[dict[str, Any]]:
    """Other releases whose title is this song's: their entries look like this one's (pure)."""
    want = distrokid.tokens(title)
    return [r for r in releases if r.get("spec") and r.get("spec") != spec and distrokid.tokens(r.get("title") or "") == want]


YOUTUBE_RECORDS = ("youtube-records", "scripts", "records.py")


def records_py(path: str | None, command: str) -> str:
    """youtube-records' `records.py`, the one reader of the queue's answer, or a usage refusal."""
    found = Path(path or "").resolve()
    if not path or found.parts[-3:] != YOUTUBE_RECORDS or not found.is_file():
        raise Refusal("USAGE", f"{command} needs --records-py, youtube-records' {'/'.join(YOUTUBE_RECORDS)}"
                      + (f", not {path}" if path else ""))
    return str(found)


def run_records(records_py_path: str, command: str, argv: list[str], code: str) -> dict[str, Any]:
    """One youtube-records command over files, its answer or a refusal with `code`."""
    import subprocess
    p = subprocess.run([sys.executable, records_py_path, command, *argv], capture_output=True, text=True,
                       timeout=300)
    try:
        doc = json.loads(p.stdout)
    except json.JSONDecodeError:
        doc = None
    if p.returncode != 0 or not isinstance(doc, dict) or doc.get("ok") is not True:
        raise Refusal(code, f"youtube-records {command} failed (exit {p.returncode}): "
                      f"{(p.stdout or p.stderr).strip()[:400]}")
    return doc


def publication_facts(records_py_path: str, path: str) -> list[dict[str, Any]]:
    """The run's `list-publications` answer read by youtube-records' own reader (`records.py publications`):
    where each item is (`out`) is the contract's reading, never this tool's."""
    facts = run_records(records_py_path, "publications", ["--file", path], "PUBLICATIONS_UNREADABLE").get("facts")
    if not isinstance(facts, list) or not all(isinstance(f, dict) for f in facts):
        raise Refusal("PUBLICATIONS_UNREADABLE", "youtube-records' publications gave no list of facts: the recipe's "
                      "youtube-records is older than its release-media, pin both together")
    return facts


# --- The owner's links: what of an old release is out, recorded from his own links ------------------------
#
# An old release's posts are recorded from the owner's links, never from a match: the step asks him, once
# per run a person started, for the link of each kind the publishing queue holds nothing of on YouTube, and
# of every Instagram and Facebook post, and records each link with `record-publication --origin imported`.
# What he did not link when he pressed Done was never published, and is not asked again: his press is read
# from the chat, and the question it answers is this recipe's `offer:` record, which says nothing of what
# went out (youtube-records' rule 4).

# Each kind of post a release has on YouTube: its format and the roles of its set (youtube-records' rule 19).
LINK_KINDS: dict[str, tuple[str, tuple[str, ...], str]] = {
    "full": ("long", ("full-16x9",), "the full video"),
    "preview": ("short", ("preview-9x16",), "the 30-second preview"),
    "short": ("short", ("short-9x16",), "the Short"),
    "story": ("short", ("story-a", "story-b"), "the story Shorts"),
}
LINKS_SUBJECT = "links:youtube"
LINKS_DONE = "Done: what I did not link was never published"
# A new version's question: the old song's posts, which belong to the old song and never to this release.
VERSION_SUBJECT = "links:old-version"
VERSION_DONE = "Done: these are all the old song's posts"
RELEASE_SET = re.compile(r"^release:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
# A checked link of the old song with no set to record it in: settled, never refused (asking again would
# not give it a set).
NO_SET = "no-set"
NO_VERSION_SET = ("not recorded: there is no set of the old song to record it in. A post goes only into a "
                  "release, mix or refresh set (`record-publication --set-key`), and no field of a publication "
                  "says it is an earlier version's post, so it cannot go into this release's set without counting "
                  "as this version's: pass `--reissue-set release:<the old song's Spec id>` when the old song had "
                  "a run of its own")
YOUTUBE_LINK = re.compile(r"(?:https?://)?(?:www\.|m\.|music\.)?(?:youtube\.com/(?:watch\?(?:[^\s#]*?&)?v=|shorts/"
                          r"|live/|embed/)|youtu\.be/)([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])", re.I)
META_LINK = re.compile(r"(?:https?://)?(?:[a-z0-9-]+\.)?(facebook\.com|fb\.watch|instagram\.com)/\S+", re.I)
# One post's address on each Meta platform. Publishing names a Facebook Reel by its video id, the number
# in its own address (`list-publication-stats`: "platformId"), so that link is recorded as it is. An
# Instagram post's address holds its shortcode, while the worker records the Graph media id: it is recorded
# only by the id publishing resolves the link to (`ai-integration resolve-post-link`, once the platform has
# it), and reported for the owner until then. A share link or fb.watch holds a redirect token, and a
# /videos/ or /posts/ address does not say whether it is a Reel: each is reported and recorded nowhere.
FACEBOOK_REEL = re.compile(r"facebook\.com/reels?/([0-9]+)", re.I)
INSTAGRAM_POST = re.compile(r"instagram\.com/(?:[A-Za-z0-9_.]+/)?(?:p|reels?|tv)/([A-Za-z0-9_-]+)", re.I)
# A short or share link holds a redirect token neither this tool nor the resolver follows. A /videos/,
# watch?v= or /posts/ address is not resolved either: the resolver's kind for it is the address's own, so it
# cannot tell a Reel from a long video.
FACEBOOK_POST = re.compile(r"facebook\.com/(?:share/[a-z]/|[A-Za-z0-9_.-]+/(?:videos|posts)/|watch/?\?(?:[^\s#]*?&)?v=)"
                           r"|fb\.watch/[A-Za-z0-9_-]+", re.I)
FACEBOOK_SHORT_LINK = re.compile(r"facebook\.com/share/|fb\.watch/", re.I)
FACEBOOK_REDIRECT = ("not recorded: a short or share link names no post by itself; open it and paste the address "
                     "it opens")
META_NOT_A_POST = "it names no one post (a profile's or a page's address): paste the post's own link"
INSTAGRAM_UNREAD = ("not recorded: an Instagram link holds the post's shortcode, and the id publishing records "
                    "an Instagram post by (its Graph media id) is resolved by no command a run has yet "
                    "(`ai-integration resolve-post-link`)")
# Commander answers `--help` after a command it does not know with the CLI's own help and exit 0, so an exit
# code cannot tell the command is there: only its own usage line can.
RESOLVER_USAGE = re.compile(r"^Usage:\s*ai-integration\s+resolve-post-link\b", re.M)
FACEBOOK_UNREAD = ("not recorded: this Facebook address does not say whether the post is a Reel or a long video; "
                   "paste the Reel's own address, facebook.com/reel/<number>")
SHORT_MAX_SECONDS = 180  # YouTube's longest Short
FULL_SHARE, FULL_MAX_SHARE = 0.8, 1.25  # a full video's length against the song's
UPLOAD_FAILED = ("failed", "rejected", "deleted")


def base_role(role: str | None) -> str:
    return re.sub(r"-[0-9]+$", "", str(role or ""))


def kind_of_role(role: str | None) -> str | None:
    return next((k for k, (_, roles, _) in LINK_KINDS.items() if base_role(role) in roles), None)


META_PLATFORMS = ("instagram", "facebook_page")


def live_or_dealt(f: dict[str, Any]) -> bool:
    """An item that holds its role or platform for the links question: live, or one the queue was given
    texts for (enqueued, in any state: the queue has dealt with it)."""
    return f.get("state") not in ("rejected", "cancelled") or bool(f.get("title"))


def kinds_held(youtube_set: list[dict[str, Any]]) -> set[str]:
    """The kinds this release's set holds on YouTube: a live item of a kind's roles, or any item the queue was
    given texts for (enqueued, in any state, a rejected or cancelled one too: the queue has dealt with that
    kind). `record-publication` gives an item no texts, which youtube-records' `where_out` relies on as well.
    A Reel on Instagram or Facebook holds no YouTube kind: its own destination is another post."""
    return {k for f in youtube_set if (k := kind_of_role(f.get("role"))) and live_or_dealt(f)}


def meta_held(own_set: list[dict[str, Any]], platforms: dict[str, str]) -> set[str]:
    """The Meta platforms this release's set holds a post on: one out there, or recorded from his link. The
    question asks for every post of the song on a platform, so a Reel the queue only proposed, or one
    rejected or cancelled, holds nothing there: what went out before is still asked."""
    return {p for f in own_set if (p := platforms.get(str(f.get("destination_id")))) in META_PLATFORMS
            and (f.get("out") in ON_PLATFORM or imported(f))}


def queue_owns(youtube_set: list[dict[str, Any]]) -> bool:
    """A release whose full video the queue was given on YouTube is new: the worker records what it
    publishes, and nothing of it is asked. Shorts the queue proposes for an old song do not make it new, and
    neither does a full video the owner rejected or cancelled (proposed for a song whose video was out
    already)."""
    return any(base_role(f.get("role")) == "full-16x9" and f.get("title")
               and f.get("state") not in ("rejected", "cancelled") for f in youtube_set)


def release_is_old(own_set: list[dict[str, Any]], release: dict[str, Any] | None,
                   distributor: dict[str, Any] | None, today: str) -> bool:
    """Out before the queue knew it (pure), from nothing of the channel: the distributor lists it (in any
    state) or dates it on a day past, the release record is committed with its date passed or keeps a
    listing, or its set holds a post recorded from the owner's link (an item with no texts)."""
    rel, dk = release or {}, distributor or {}
    if exposure._listed(dk.get("state")) or exposure._listed(rel.get("distributor_state")):
        return True
    if isinstance(dk.get("release_date"), str) and dk["release_date"][:10] < today:
        return True
    if rel.get("status") == "committed" and bool(rel.get("date")) and str(rel["date"])[:10] < today:
        return True
    return any(imported(f) for f in own_set)


def meta_post(url: str) -> dict[str, Any]:
    """What an Instagram or Facebook link names (pure): its platform, and either the key and address it is
    checked under (`record`; `resolve`: its id is publishing's to resolve), or why it is recorded nowhere
    (`why`)."""
    m = FACEBOOK_REEL.search(url)
    if m:
        # Its number is the id publishing records it by; the resolver, when the run has it, still names its
        # destination and that the post is there (`resolvable`).
        return {"platform": "facebook_page", "id": m.group(1), "url": f"https://www.facebook.com/reel/{m.group(1)}/",
                "record": True, "resolvable": True}
    m = INSTAGRAM_POST.search(url)
    if m:
        # Keyed by its shortcode until `scan links` resolves it to the id publishing records it by.
        path = "reel" if m.group(0).lower().split("/")[-2].startswith("reel") else "p"
        return {"platform": "instagram", "id": m.group(1), "url": f"https://www.instagram.com/{path}/{m.group(1)}/",
                "record": True, "resolve": True}
    if FACEBOOK_SHORT_LINK.search(url):
        return {"platform": "facebook_page", "id": None, "record": False, "why": FACEBOOK_REDIRECT}
    if FACEBOOK_POST.search(url):
        return {"platform": "facebook_page", "id": None, "record": False, "why": FACEBOOK_UNREAD}
    return {"platform": None, "id": None, "record": False, "why": META_NOT_A_POST}


def links_in(text: str) -> tuple[list[str], list[str]]:
    """The YouTube video ids and the Meta links in one message (pure)."""
    return ([m.group(1) for m in YOUTUBE_LINK.finditer(text)],
            [m.group(0) for m in META_LINK.finditer(text)])


def links_window(offer: dict[str, Any], messages: list[dict[str, Any]]) -> dict[str, Any]:
    """The owner's answer to a links question (pure): his messages after it, up to his Done press.

    Only the person posts in the chat (`await-reply` counts human messages only), so a link here is his.
    Nothing after Done is read: a link he posts later in the step's chat (a reference, a change he asks
    for) is no answer. Without Done nothing is answered, and a press after the question was superseded
    is no Done.
    """
    done_labels = {c["label"] for c in offer.get("choices") or [] if c.get("action") == "links-done"}
    offered, cut = ts(offer.get("offered_at")), ts(offer.get("superseded_at"))
    youtube: list[str] = []
    meta: list[str] = []

    def answer(done: str | None) -> dict[str, Any]:
        urls = list(dict.fromkeys(meta))
        return {"done": done, "youtube": list(dict.fromkeys(youtube)), "meta": urls,
                "meta_ids": list(dict.fromkeys(p["id"] for u in urls if (p := meta_post(u))["record"]))}

    for msg in messages:
        at = ts(msg.get("at"))
        if at is None or (offered is not None and at <= offered):
            continue
        if cut is not None and at > cut:
            break
        if msg.get("text") in done_labels:
            return answer(str(msg["at"]))
        ids, others = links_in(msg.get("text") or "")
        youtube += ids
        meta += others
    return answer(None)


def answer_state(offer: dict[str, Any], window: dict[str, Any], own_ids: set[str]) -> dict[str, Any]:
    """What one answered links question settles (pure). Every YouTube link must be in the set (recorded)
    first: a link not yet checked leaves it `pending` (the step runs `scan links`), one no role or
    destination can take yet `blocked` (the owner clears it in Publishing; a later `scan links` records it),
    a refused one `refused` (asked again in a later run a person starts, naming it). A Facebook Reel's link
    waits only until `scan links` has checked it once: whatever became of it there (recorded, no Facebook
    destination, a conflict, a link no command could resolve), a Meta post keeps no kind unsettled. Clean,
    each YouTube kind and each Meta platform it asked of he did not link was never published there."""
    if not window["done"]:
        return {"state": "open"}
    checked = (offer.get("links") or {}).get("checked") or {}
    unheld = [v for v in window["youtube"] if v not in own_ids]
    unchecked_meta = [v for v in window.get("meta_ids", []) if v not in own_ids and v not in checked]
    later_meta = [v for v in window.get("meta_ids", []) if v not in own_ids and checked.get(v) == "later"]
    if unheld:
        waiting = ("conflict", "destination", "later")
        refused = {v: checked[v] for v in unheld if checked.get(v) not in (None, "verified", NO_SET, *waiting)}
        unheld = [v for v in unheld if checked.get(v) != NO_SET]
        if not unheld and not unchecked_meta and not later_meta:
            return {"state": "answered",
                    "settled": {k: "not-published" for k in [*(offer.get("kinds") or []), *(offer.get("meta") or [])]}}
        if len(refused) == len(unheld) and not unchecked_meta and not later_meta:
            return {"state": "refused", "refused": {link_address(v, window): why for v, why in refused.items()}}
        todo = [v for v in unheld if v not in refused] + unchecked_meta + later_meta
        if all(checked.get(v) in waiting for v in todo):
            return {"state": "blocked", "ids": todo}
        return {"state": "pending", "ids": todo}
    if unchecked_meta:
        return {"state": "pending", "ids": unchecked_meta}
    if later_meta:
        return {"state": "blocked", "ids": later_meta}
    return {"state": "answered",
            "settled": {k: "not-published" for k in [*(offer.get("kinds") or []), *(offer.get("meta") or [])]}}


def link_address(key: str, window: dict[str, Any]) -> str:
    """The address a checked YouTube link is named by to the owner (pure)."""
    return f"https://youtu.be/{key}" if key in window["youtube"] else key


def links_status(ctx: RunContext, own_set: list[dict[str, Any]], held_kinds: set[str],
                 subject: str = LINKS_SUBJECT, counts: Any = None) -> dict[str, Any]:
    """Every links question of this release and what its answers settle, read from the chat up to each one's
    Done (a Done after its question was superseded is no answer: `links_window`). A link is held once any
    item of the set, on any destination, carries its post. `held_kinds` are the YouTube kinds and the Meta
    platforms the set holds: an answer settles only what the set does not hold."""
    own_ids = {str(f["video_id"]) for f in own_set if f.get("video_id")
               and f.get("state") not in ("rejected", "cancelled")}
    offers = sorted((o for o in subject_offers(ctx, subject) if counts is None or counts(o)),
                    key=lambda o: o["offered_at"])
    settled: dict[str, str] = {}
    out: dict[str, Any] = {"open": None, "pending": None, "blocked": None, "refused": {}, "this_run": None,
                           "answered": None}
    for o in offers:
        if o.get("run") == ctx.run_id:
            out["this_run"] = o
        done_labels = {c["label"] for c in o.get("choices") or [] if c.get("action") == "links-done"}
        # Read up to his Done only: the chat behind an answered question is never read again in full.
        msgs = chat.messages_after(ctx, o["offered_at"], 1, lambda m: any(x["text"] in done_labels for x in m))
        st = answer_state(o, links_window(o, msgs), own_ids)
        if st["state"] == "open":
            if not o.get("superseded_at"):
                out["open"] = o
        elif st["state"] in ("pending", "blocked"):
            out[st["state"]] = {"offer": o["id"], "ids": st["ids"]}
        elif st["state"] == "refused":
            out["refused"] = st["refused"]
        else:
            out["refused"] = {}
            out["answered"] = o["id"]
            for k, how in st["settled"].items():
                if k not in held_kinds:
                    settled[k] = how
    return {**out, "settled": settled}


NO_LINKS = {"settled": {}, "open": None, "pending": None, "blocked": None, "refused": {}, "this_run": None,
            "answered": None}


def links_question(title: str, kinds: list[str], meta: list[str], refused: dict[str, str]) -> str:
    """The links question's text (pure): the kinds the queue holds nothing of on YouTube, the Meta platforms
    it holds nothing of the song on, and the links refused last time. No upload of the channel is named: no
    step reads the channel."""
    names = ", ".join(LINK_KINDS[k][2] for k in kinds)
    where = " and ".join(PLATFORM_NAMES[p] for p in meta)
    nothing = [*([f"nothing of {names} on YouTube"] if kinds else []),
               *([f"nothing of what went out on {where}"] if meta else [])]
    ask = (" If any of them was published, paste its link here" if kinds
           else f" If any post of this song went out on {where}, paste the link of every one here")
    text = [f"{title}: the publishing queue holds " + ", and ".join(nothing) + "." + ask
            + (f", and the link of every {where} post of this song" if kinds and meta else "")
            + ", in one message or several, then press Done. What you do not link counts as never published, "
              "and you will not be asked about it again."]
    return "\n".join(text + refused_lines(refused))


def refused_lines(refused: dict[str, str]) -> list[str]:
    return (["Last time these links could not be recorded:", *(f"• {link}: {why}" for link, why in refused.items())]
            if refused else [])


def version_question(title: str, version_of: str, meta: list[str], refused: dict[str, str]) -> str:
    """The question of a new version (pure): every post of the old song, which stays the old song's."""
    where = ", ".join(["YouTube", *(PLATFORM_NAMES[p] for p in meta)])
    text = (f"{title} is a new version of {version_of}. Paste the link of every post of {version_of} that went out "
            f"({where}: the full video, Shorts, Reels), in one message or several, then press Done. They are kept "
            f"as {version_of}'s, never as this version's: this version gets its own posts.")
    return "\n".join([text, *refused_lines(refused)])


def link_role_shape(row: dict[str, Any], song_seconds: float | None) -> tuple[dict[str, Any] | None, str | None]:
    """A linked video's format, from its length and its frame as viewers see it (pure). A Short runs at
    most 180 s and is vertical or square; the full video is landscape (or square) and runs about the song's
    length. Anything else fits no role of the set, and a frame YouTube does not state leaves a Short
    unproven."""
    secs, frame = row.get("duration_s"), row.get("orientation")
    if secs is None:
        return None, "YouTube states no length yet (still processing): paste it again once it is processed"
    # An old version's length is not this song's (`song_seconds` None): its frame alone tells its full video.
    fits_full = song_seconds is None or FULL_SHARE * song_seconds <= secs <= FULL_MAX_SHARE * song_seconds
    if secs <= SHORT_MAX_SECONDS and frame in ("vertical", "square"):
        return {"format": "short", "story": "(story)" in str(row.get("title") or "").lower()}, None
    if frame in ("horizontal", "square") and fits_full or frame is None and fits_full and secs > SHORT_MAX_SECONDS:
        return {"format": "long", "story": False}, None
    if frame is None:
        return None, "YouTube states neither its frame nor a length a full video of the song has"
    return None, (f"a {frame} video of {round(secs)} s fits no role: a Short runs at most {SHORT_MAX_SECONDS} s "
                  "and is vertical; the full video "
                  + (f"runs about the song's {round(song_seconds)} s" if song_seconds else "is landscape"))


def link_problem(vid: str, row: dict[str, Any] | None, channel: str, song_seconds: float | None,
                 others: dict[str, str]) -> tuple[dict[str, Any] | None, str | None]:
    """One linked video, checked against the platform's read of it (pure): what is recorded, or why not."""
    if row is None:
        return None, "YouTube has no such video (deleted, or the link is mistyped)"
    if row.get("channel_id") != channel:
        return None, f"it is on another channel ({row.get('channel_title') or row.get('channel_id')})"
    if row.get("upload_status") in UPLOAD_FAILED:
        return None, f"its upload {row['upload_status']}"
    if vid in others:
        return None, f"the publishing queue holds it in {others[vid]}"
    shape, why = link_role_shape(row, song_seconds)
    if why:
        return None, why
    return {"video_id": vid, "title": row.get("title"), "duration_s": row.get("duration_s"), **shape}, None


def post_resolver() -> bool:
    """Whether this run's `ai-integration` has `resolve-post-link`: its own usage line, not an exit code."""
    from release_media.proc import call
    try:
        res = call(["ai-integration", "resolve-post-link", "--help"], timeout=60)
    except Refusal:
        return False
    return res.code == 0 and bool(RESOLVER_USAGE.search(res.stdout or ""))


# What each `kind` of a resolved Meta post is in a release's set: its format. Only a Reel's is known; a
# photo post, a live stream, a video whose address alone names its kind, or a kind nothing says is
# reported and recorded nowhere.
KIND_FORMAT = {"reel": "short", "short": "short"}
RESOLVER_LATER = "PUBLICATION_POST_LINK_UNAVAILABLE"
LATER = "later"  # a checked Meta link the platform could not be read for: the answer waits, never settles


def resolve_post(url: str, platform_name: str) -> dict[str, Any]:
    """What publishing resolves a Meta link to (`resolve-post-link`): `{id, url, destination, format}`, or
    `why` it is recorded nowhere, with `later` when the platform could not be read now (the link is checked
    again by a later `scan links`). The answer is `{destinationId, platform, postId, url, inventoryPostId,
    kind, inInventory}`: `postId` is recorded, never `inventoryPostId`, the statistics' own id."""
    from release_media.proc import platform
    try:
        got = platform(["resolve-post-link", "--url", url]) or {}
    except Refusal as e:
        err = e.extra.get("platform_error") or {}
        code = err.get("code")
        # A refusal with no code (the command crashed or timed out) is no answer about the post: later.
        return {"why": f"not recorded: {code or 'publishing'} ({err.get('message') or e})",
                "later": code in (None, RESOLVER_LATER), "code": code}
    pid = got.get("postId") if isinstance(got, dict) else None
    if not isinstance(pid, (str, int)) or str(pid) == "" or got.get("platform") != platform_name \
            or not isinstance(got.get("destinationId"), str):
        return {"why": "not recorded: publishing resolved the link to no post of " + PLATFORM_NAMES[platform_name]}
    fmt = KIND_FORMAT.get(got.get("kind"))
    if fmt is None:
        return {"why": f"not recorded: publishing resolves it to a {got.get('kind') or 'post of no stated'} kind, "
                       "which is no media of a release (a photo, a live stream, or nothing says)"}
    return {"id": str(pid), "url": got["url"] if isinstance(got.get("url"), str) else None,
            "destination": got["destinationId"], "format": fmt}


def record_at(posts: list[dict[str, Any]], platform_name: str, data: dict[str, Any], own_set: list[dict[str, Any]]
              ) -> tuple[list[tuple[dict[str, Any], str, str]], list[dict[str, Any]], dict[str, Any] | None]:
    """The posts of one platform with their role at its destination, the conflicts, and the destination's
    problem when there is none to record to (pure)."""
    if not posts:
        return [], [], None
    # A resolved post carries the destination publishing found it on; the rest take the platform's one. Roles
    # are counted once per destination, over every post going to it.
    problem, picked = None, None
    if any(c.get("destination") is None for c in posts):
        try:
            picked = pick_destination(data, own_set, platform_name)
        except Refusal as e:
            problem = {"code": e.code, "error": str(e), "platform": platform_name,
                       "posts": [c["video_id"] for c in posts if c.get("destination") is None]}
    named: dict[str, list[dict[str, Any]]] = {}
    for c in posts:
        if (dest := c.get("destination") or picked) is not None:
            named.setdefault(dest, []).append(c)
    found, conflicts = [], []
    for destination, group in named.items():
        got, clash = record_roles(group, [f for f in own_set if f.get("destination_id") == destination])
        found += [(c, role, destination) for c, role in got]
        conflicts += clash
    return found, conflicts, problem


def no_set_answer(ctx: RunContext, a: argparse.Namespace, offer: dict[str, Any],
                  window: dict[str, Any]) -> dict[str, Any]:
    """The old song's links when it has no set of its own: each is settled and reported, read nowhere and
    recorded nowhere: the publication has no field for "an earlier version's post" (`NO_VERSION_SET`)."""
    keys = [*window["youtube"], *(p["id"] for u in window["meta"] if (p := meta_post(u))["id"])]
    rec = {**strip(offer), "links": {"done_at": window["done"], "checked": {k: NO_SET for k in keys}}}
    write(ctx, offer["_key"], records.build("offer", **rec), replace=offer)
    links = [{"url": f"https://youtu.be/{v}", "platform": "youtube", "post_id": v, "recorded": False,
              "why": NO_VERSION_SET} for v in window["youtube"]]
    links += [{"url": u, "platform": p["platform"], "post_id": p["id"], "recorded": False,
               "why": p.get("why") or NO_VERSION_SET} for u in window["meta"] if (p := meta_post(u))]
    return {"offer": a.offer, "state": "answered", "publication_records": [], "old_version_links": links,
            "next": "tell the owner that the old song's links are kept nowhere (`old_version_links`): name them in "
                    "the step's summary" if links else None}


def scan_links(ctx: RunContext, a: argparse.Namespace) -> dict[str, Any]:
    """The owner's answer to a links question, checked and handed back as `record-publication` entries.

    Run inside the scan's claim. Nothing is recorded before his Done press. Each YouTube link is read with
    youtube-data's `videos --with-files` and recorded only when it is this project's channel's, its upload
    did not fail, no other set the run reaches holds it, and its length and frame fit a role. An Instagram
    or Facebook link that names one post is recorded on the project's destination of its platform, as the
    owner's word (`outcome_unknown`), unless another set holds it. A link the set holds already is not
    recorded again.
    """
    for flag in ("offer", "profile_template_id", "publications_file"):
        if not getattr(a, flag):
            raise Refusal("USAGE", f"scan links needs --{flag.replace('_', '-')}")
    if a.dry_run:
        raise Refusal("USAGE", "scan links has no dry run: it records the check of each link on the question")
    reader = records_py(a.records_py, "scan links")
    scan_data = scan_record(ctx)[0]
    scan_claim_holds(ctx, scan_data)
    offer = read_offer(ctx, a.offer)
    if offer.get("subject") not in (LINKS_SUBJECT, VERSION_SUBJECT):
        raise Refusal("OFFER_SUBJECT", f"offer {a.offer} is not a links question")
    old_song = offer["subject"] == VERSION_SUBJECT
    reissue = (scan_data or {}).get("reissue") or {}
    if old_song and not reissue.get("of"):
        raise Refusal("OFFER_SUBJECT", f"offer {a.offer} asks for an old song's posts, and the release is no longer "
                      "a new version of one (`scan publications --reissue-of`)")
    if old_song and (offer.get("version_of"), offer.get("version_set")) != (reissue["of"], reissue.get("set")):
        raise Refusal("OFFER_SUPERSEDED", f"offer {a.offer} asked about {offer.get('version_of')}, and the owner has "
                      f"named {reissue['of']} (or its set) since: `scan publications` asks him again")
    # The old song's posts go to its own set; this release's to its own.
    target = (reissue.get("set") if old_song else f"release:{ctx.spec_id}")
    window = links_window(offer, chat.messages_after(ctx, offer["offered_at"], 1))
    if not window["done"]:
        return {"offer": a.offer, "state": "open", "publication_records": [],
                "meta_links": [{"url": u} for u in window["meta"]],
                "next": "nothing is recorded before the owner presses Done"}
    if old_song and target is None:
        return no_set_answer(ctx, a, offer, window)
    facts = publication_facts(reader, a.publications_file)
    own_set = [f for f in facts if f.get("set_key") == target]
    own_ids = {str(f["video_id"]) for f in own_set if f.get("video_id")
               and f.get("state") not in ("rejected", "cancelled")}
    others = {str(f["video_id"]): f["set_key"] for f in facts if f.get("video_id") and f not in own_set
              and f.get("state") not in ("rejected", "cancelled")}
    todo = [v for v in window["youtube"] if v not in own_ids]
    already = [v for v in window["youtube"] if v in own_ids]
    if todo and not a.videos_file:
        return {"offer": a.offer, "state": "need_videos", "need_videos": todo, "publication_records": [],
                "meta_links": [{"url": u} for u in window["meta"]],
                "next": f"youtube-data: scripts/data_api.py videos --id {','.join(todo)} --with-files > <file>, "
                        "then scan links again with --videos-file <file>"}
    rows = {}
    if todo:
        doc = read_json_file(a.videos_file, "--videos-file")
        if not isinstance(doc, dict):
            raise Refusal("USAGE", "--videos-file is not youtube-data's `videos` answer")
        rows = {v.get("video_id"): v for v in doc.get("videos") or [] if isinstance(v, dict)}
        if not set(todo) <= set(rows) | set(doc.get("missing") or []):
            raise Refusal("USAGE", "--videos-file does not answer for " + ", ".join(
                sorted(set(todo) - set(rows) - set(doc.get("missing") or []))) + ": read those ids with "
                "`data_api.py videos --with-files`")
        if any("orientation" not in rows[v] for v in todo if v in rows):
            raise Refusal("USAGE", "--videos-file was read without --with-files: a Short is told by its frame")
    ok, refused = [], {}
    if todo:
        channel = channel_profile(ctx, a.profile_template_id)["channel_id"]
        seconds = None if old_song else audio_seconds(ctx)
        if seconds is None and not old_song:
            raise Refusal("AUDIO_LENGTH_MISSING", "the song's own length is unknown (no audio record and no audio "
                          f"file of {AUDIO_STEP}): a linked video's role is told by it")
        for v in todo:
            # A new version's links may be the old song's, whose length is not this one's.
            got, why = link_problem(v, rows.get(v), channel, None if old_song else seconds, others)
            if why:
                refused[v] = why
            else:
                ok.append(got)
    # A Reel's length and frame are not read (no read of the run reaches it), but its address says it is a
    # Reel: the recipe's vertical cut, so it takes the Short's role, numbered after the first. An Instagram
    # link is recorded by the id publishing resolves it to, while the run has the command. A Meta link that
    # cannot be recorded is reported (`meta_links`) and keeps nothing unsettled. Each is checked under the
    # key its link names (`meta_post`), which is what the answer waits on.
    meta_ok: dict[str, list[dict[str, Any]]] = {}
    meta_checked: dict[str, str] = {}
    meta_id: dict[str, str] = {}  # a link's key -> the post id it is recorded by
    meta_later: dict[str, str] = {}  # a link's key -> why the platform could not be read now
    resolver: bool | None = None
    for url in window["meta"]:
        post = meta_post(url)
        key = post["id"]
        if not post["record"] or key in meta_id or key in meta_checked or key in meta_later:
            continue
        pid, address, destination, fmt = key, post["url"], None, "short"
        if post.get("resolve") or post.get("resolvable"):
            if resolver is None:
                resolver = post_resolver()
            if not resolver and post.get("resolve"):
                meta_checked[key] = INSTAGRAM_UNREAD if post["platform"] == "instagram" else FACEBOOK_UNREAD
                continue
            if resolver:
                # Its clean address: the resolver reads a post's own forms, not the owner's punctuation.
                got = resolve_post(post["url"], post["platform"])
                if "why" in got and not post.get("resolve") and got.get("code") != "PUBLICATION_POST_LINK_FOREIGN_ACCOUNT":
                    # A Reel's number is its id: one the resolver cannot find or read (a paused Page the
                    # statistics do not list yet) is recorded by its address, as without the resolver.
                    got = {"id": key, "url": None, "destination": None, "format": "short"}
                if got.get("later"):
                    meta_later[key] = got["why"]  # the answer waits for a later `scan links` (`blocked`)
                    continue
                if "why" in got:
                    meta_checked[key] = got["why"]
                    continue
                pid, address, destination, fmt = got["id"], got["url"] or address, got["destination"], got["format"]
        meta_id[key] = pid
        if pid in own_ids:
            meta_checked[key] = "recorded"
            continue
        if pid in others:
            meta_checked[key] = f"the publishing queue holds it in {others[pid]}"
            continue
        if any(c["video_id"] == pid for posts in meta_ok.values() for c in posts):
            continue  # another link of the same post: checked with it (`checked` below)
        meta_ok.setdefault(post["platform"], []).append(
            {"video_id": pid, "key": key, "url": address, "format": fmt, "story": False,
             "outcome": "outcome_unknown", "platform": post["platform"], "link": url,
             **({"destination": destination} if destination else {})})
    release, _ = raw_record(ctx, f"release:{ctx.spec_id}")
    title = reissue["of"] if old_song else release_title(ctx, release)
    data = destinations_read() if ok or meta_ok else {}
    found, conflicts, problems = [], [], []
    for platform_name, posts in [("youtube", ok), *meta_ok.items()]:
        got, clash, problem = record_at(posts, platform_name, data, own_set)
        found += got
        conflicts += clash
        if problem:
            problems.append(problem)
    idea = None if old_song else (release or {}).get("idea")
    entries = [publication_argv(c, role, target, title, destination, idea if isinstance(idea, str) else None)
               for c, role, destination in found]
    outcome = {**{v: "destination" for p in problems for v in p["posts"]},
               **{c["video_id"]: "recorded" if c.get("platform") else "verified" for c, _, _ in found},
               **{c["video_id"]: "conflict" for c in conflicts}}
    # Each link's key gets its post's outcome, two links of one post both.
    checked = {**refused, **{v: outcome[v] for v in outcome if v not in meta_id.values()},
               **{k: outcome[pid] for k, pid in meta_id.items() if k not in meta_checked and pid in outcome},
               **meta_checked, **{k: LATER for k in meta_later}}
    rec = {**strip(offer), "links": {"done_at": window["done"], "checked": checked}}
    write(ctx, offer["_key"], records.build("offer", **rec), replace=offer)
    said = []
    if entries:
        said.append("run each publication_records entry as `ai-integration record-publication <entry>`, exactly "
                    "as given; PUBLICATION_ITEM_KEY_TAKEN means the set changed meanwhile: stop, and never retry "
                    "with another role")
    if refused:
        said.append("tell the owner which links could not be recorded and why (`refused`): a later run he starts "
                    "asks him again")
    if conflicts:
        said.append("role_conflicts: the set holds that role in an item not yet out; tell the owner to reject or "
                    "cancel it in Publishing, then run this step again")
    for problem in problems:
        said.append(f"{problem['code']}: nothing is recorded on {PLATFORM_NAMES.get(problem['platform'])}; "
                    f"{problem['error']}")
    if any(c.get("platform") for c, _, _ in found):
        said.append("tell the owner that each Instagram or Facebook post is recorded as his word: he confirms it "
                    "on the Publishing page, where it waits for him")
    by_post = {c["video_id"]: (role, destination) for c, role, destination in found}
    clash = {c["video_id"]: c for c in conflicts}
    meta_links = []
    for url in window["meta"]:
        post = meta_post(url)
        pid = meta_id.get(post["id"], post["id"])
        entry: dict[str, Any] = {"url": url, "platform": post["platform"], "post_id": pid,
                                 "recorded": pid in by_post}
        if pid in by_post:
            entry["role"] = by_post[pid][0]
        elif pid in own_ids:
            entry["already_recorded"] = True
        elif not post["record"]:
            entry["why"] = post["why"]
        elif post["id"] in meta_checked:
            entry["why"] = meta_checked[post["id"]]
        elif post["id"] in meta_later:
            entry["why"] = meta_later[post["id"]]
        elif pid in clash:
            entry["why"] = f"the set holds {clash[pid]['role']} in an item not yet out (role_conflicts)"
        elif any(pid in pr["posts"] for pr in problems):
            entry["why"] = (f"no {PLATFORM_NAMES.get(post['platform'])} destination to record it to "
                            "(destination_problem)")
        meta_links.append(entry)
    if meta_later:
        said.append("the platform could not be read now for some Instagram or Facebook links (`meta_links`): run "
                    "`cmr.py scan links` again later; when the message says the connection was refused, the owner "
                    "reconnects it first")
    if any("why" in m and meta_post(m["url"])["id"] not in meta_later for m in meta_links):
        said.append("tell the owner which Instagram or Facebook links were not recorded and why (`meta_links`): "
                    "name them in the step's summary; nothing asks for them again")
    problem = problems[0] if len(problems) == 1 else ({"code": problems[0]["code"], "error": "; ".join(
        p["error"] for p in problems), "problems": problems} if problems else None)
    return {"offer": a.offer, "state": "answered", "publication_records": entries,
            "recorded": [{"video_id": c["video_id"], "title": c.get("title"), "role": role,
                          "platform": c.get("platform", "youtube")} for c, role, _ in found],
            "already_recorded": [*already, *dict.fromkeys(pid for pid in meta_id.values() if pid in own_ids)],
            "refused": [{"video_id": v, "why": w} for v, w in refused.items()],
            "role_conflicts": conflicts, "meta_links": meta_links,
            **({"destination_problem": problem} if problem else {}),
            "next": "; ".join(said) or None}


def version_links(ctx: RunContext, a: argparse.Namespace, facts: list[dict[str, Any]], reissue: dict[str, Any],
                  title: str, platforms: dict[str, str], own_open: bool) -> dict[str, Any] | None:
    """The new version's question about the old song's posts: asked once per run a person started until his
    Done settles it, apart from this release's own kinds. What he links goes to the old song's set
    (`reissue.set`), never to this one's, so it closes none of this version's kinds. Only a question asked
    of the same old song and set counts: once he names another, it is asked again."""
    old_set = [f for f in facts if reissue.get("set") and f.get("set_key") == reissue["set"]]
    st = links_status(ctx, old_set, set(), VERSION_SUBJECT,
                      lambda o: o.get("version_of") == reissue["of"] and o.get("version_set") == reissue.get("set"))
    for state in ("pending", "blocked"):
        if st[state]:
            return {"offer": st[state]["offer"], "state": state, "of": reissue["of"], "ids": st[state]["ids"]}
    if st["answered"] and not st["refused"]:
        return {"offer": st["answered"], "state": "answered", "of": reissue["of"]}
    mine_open = st["open"] if st["open"] and st["open"].get("run") == ctx.run_id else None
    if mine_open or st["this_run"] or a.dry_run or ctx.started_by != "person":
        return {"offer": st["open"]["id"], "state": "open", "of": reissue["of"]} if st["open"] else None
    if own_open:
        return {"state": "waiting", "of": reissue["of"]}
    scan_claim_holds(ctx, scan_record(ctx)[0])
    meta = sorted({p for p in platforms.values() if p in META_PLATFORMS}, reverse=True)
    sent = offer_questions(ctx, VERSION_SUBJECT, version_question(title, reissue["of"], meta, st["refused"]),
                           [{"label": VERSION_DONE, "action": "links-done", "subject": "*"}],
                           supersedes=(LINKS_SUBJECT,), kinds=[], meta=[], run=ctx.run_id,
                           version_of=reissue["of"], version_set=reissue.get("set"))
    return {"offer": sent["offer"], "state": "asked", "of": reissue["of"], "choices": sent["choices"]}


def reissue_said(a: argparse.Namespace) -> dict[str, Any] | None:
    """The owner's word on whether this release is a new version of a song already out, as the step passed
    it: `{of: <the old song, as he named it> | None, said_at}`, or None when this call passes none."""
    if a.reissue_of is not None and a.not_a_reissue:
        raise Refusal("USAGE", "--reissue-of and --not-a-reissue say opposite things: pass the one the owner said")
    if a.reissue_set is not None and a.reissue_of is None:
        raise Refusal("USAGE", "--reissue-set names the old song's set: pass it with --reissue-of")
    if a.reissue_set is not None and (not RELEASE_SET.match(a.reissue_set) or a.reissue_set == f"release:{a._spec}"):
        raise Refusal("USAGE", "--reissue-set is the old song's own set, release:<its Spec id>, never this release's")
    if a.reissue_of is not None:
        of = " ".join(a.reissue_of.split())
        if not of or len(of) > 200:
            raise Refusal("USAGE", "--reissue-of names the old song, as the owner named it (its title, at most 200 "
                          "characters)")
        return {"of": of, **({"set": a.reissue_set} if a.reissue_set else {}), "said_at": records.now_iso()}
    return {"of": None, "said_at": records.now_iso()} if a.not_a_reissue else None


def scan_publications(ctx: RunContext, a: argparse.Namespace) -> dict[str, Any]:
    """YouTube's part, and Instagram's and Facebook's, from the publishing queue alone (read-only).

    What this release has out is what its own set (`release:<Spec id>`) holds in the run's unfiltered
    `list-publications` answer, read by youtube-records' reader: an item the worker settled carries its
    platform id and its state, and one recorded from the owner's link is out as he linked it. An item
    another set this run reaches holds (the Mix's, a refresh's) is never this release's. The channel is
    never listed or matched (the owner, 2026-12-24): a title and a length only guess the song. For an old
    release, the owner is asked for his links (`links`) of each YouTube kind and each Instagram or Facebook
    destination of the project the set holds nothing of, which `scan links` records, and the part stays not
    verified until his answer settles them. A new version of a song already out is told by the owner alone
    (`--reissue-of`, `--not-a-reissue`, kept on the scan record as `reissue`): its old version's posts are
    asked for as an old release's are, and a release nothing makes old or the queue's is not verified
    until he said.
    """
    if not a.publications_file:
        raise Refusal("USAGE", "scan publications needs --publications-file: the step's unfiltered "
                      "`ai-integration list-publications` answer, saved whole")
    reader = records_py(a.records_py, "scan publications")
    a._spec = ctx.spec_id
    said_reissue = reissue_said(a)
    if not a.dry_run:
        scan_claim_holds(ctx, scan_record(ctx)[0])
    facts = publication_facts(reader, a.publications_file)
    own_set = [f for f in facts if f.get("set_kind") == "release" and f.get("spec") == ctx.spec_id]
    platforms = platforms_of(destinations_read())
    youtube_set = [f for f in own_set if platforms.get(str(f.get("destination_id"))) == "youtube"]
    release, _ = raw_record(ctx, f"release:{ctx.spec_id}")
    title, candidate = bound_title(ctx, release)
    data, _ = scan_record(ctx)
    if candidate and not own_set and not found_under((data or {}).get("distrokid"), title):
        raise unconfirmed_candidate(ctx, candidate, title, "the publishing queue")
    distributor = (data or {}).get("distrokid") or {}
    reissue = said_reissue or (data or {}).get("reissue")
    if said_reissue and not a.dry_run:
        write_part(ctx, "reissue", said_reissue)
    version_of = (reissue or {}).get("of")
    old = release_is_old(own_set, release, distributor, datetime.now(timezone.utc).date().isoformat())
    # "New" rests on the distributor too: one not read in this run may since list the song, so a release
    # nothing else makes old is not verified until it is read (the step reads it first).
    read_at, start = ts(distributor.get("as_of")), ts(ctx.started())
    distributor_fresh = read_at is not None and (start is None or read_at >= start) \
        and distributor.get("state") not in (None, "not verified")
    owned = queue_owns(youtube_set)
    # A new version's own media is asked about as any release's: the old song's posts are not its own.
    asking = old and not owned
    held = kinds_held(youtube_set) | meta_held(own_set, platforms)
    links = links_status(ctx, own_set, held) if asking else NO_LINKS
    # The owner's links (an old release, or a new version, only): asked once per run a person started, for
    # each YouTube kind and each Meta destination's platform the set holds nothing of and no answer settled;
    # never while an answer waits to be recorded. Instagram and Facebook are asked on their own, also when
    # every YouTube kind is held: a post there is no YouTube kind.
    due = [k for k in LINK_KINDS if k not in held and k not in links["settled"]] if asking else []
    meta = [p for p in sorted({p for p in platforms.values() if p in META_PLATFORMS}, reverse=True)
            if p not in held and p not in links["settled"]] if asking else []
    links_out = None
    if links["pending"]:
        links_out = {"offer": links["pending"]["offer"], "state": "pending", "kinds": due, "meta": meta}
    elif links["blocked"]:
        # A link no role or destination can take yet: the owner clears it in Publishing, and a later run
        # records it; nothing more is asked meanwhile.
        links_out = {"offer": links["blocked"]["offer"], "state": "blocked", "kinds": due, "meta": meta,
                     "ids": links["blocked"]["ids"]}
    elif due or meta:
        mine_open = links["open"] if links["open"] and links["open"].get("run") == ctx.run_id else None
        if mine_open or links["this_run"] or a.dry_run or ctx.started_by != "person":
            if links["open"]:
                links_out = {"offer": links["open"]["id"], "state": "open", "kinds": due, "meta": meta}
        else:
            # A scanner whose claim was taken over while it read asks nothing: its question would supersede
            # the new scanner's.
            scan_claim_holds(ctx, scan_record(ctx)[0])
            sent = offer_questions(ctx, LINKS_SUBJECT, links_question(title, due, meta, links["refused"]),
                                   [{"label": LINKS_DONE, "action": "links-done", "subject": "*"}],
                                   supersedes=(VERSION_SUBJECT,),
                                   kinds=due, run=ctx.run_id, meta=meta)
            links_out = {"offer": sent["offer"], "state": "asked", "kinds": due, "meta": meta,
                         "choices": sent["choices"]}
    # One links question open at a time: each reads the owner's messages up to its own Done, so the old
    # song's waits while the release's own is open, and a link he posts answers one question only.
    own_open = bool(links_out and links_out["state"] in ("asked", "open"))
    old_version = version_links(ctx, a, facts, reissue, title, platforms, own_open) if version_of else None
    unsure = not old and not owned and not distributor_fresh
    # Whether it is a new version of a song already out is his word alone: a release nothing makes old or
    # the queue's waits for it. One whose full video the queue holds was proposed already, and a scheduled
    # run, which cannot ask him, reads it as the queue holds it.
    unasked = not old and not owned and reissue is None and ctx.started_by == "person"
    part = {"verified": not due and not meta and not unsure and not unasked, "as_of": records.now_iso(), "title_tokens": distrokid.tokens(title),
            "read_in": made_in(ctx), "source": "publications",
            # This release's own set as the queue answered it in this read: `exposure` reads what went out
            # from it alone.
            "publications": [{**{k: f.get(k) for k in ("id", "role", "state", "out", "video_id", "format", "title",
                                                       "destination_id")},
                              "platform": platforms.get(str(f.get("destination_id")))} for f in own_set],
            "links": links_out,
            "old_version": {k: v for k, v in (old_version or {}).items() if k != "choices"} or None}
    part = {k: v for k, v in part.items() if v is not None}
    if not a.dry_run:
        write_part(ctx, "youtube", part)
    said = []
    if links_out and links_out["state"] == "blocked":
        said.append(f"links {', '.join(links_out['ids'])} of question {links_out['offer']} wait for the owner "
                    "(a role an item not yet out holds, no destination to record to, or a platform that could not be "
                    "read now): `cmr.py scan links "
                    f"--offer {links_out['offer']}` says which; tell him, and go on")
    elif links_out and links_out["state"] == "pending":
        said.append(f"the owner answered links question {links_out['offer']}: record his links with `cmr.py scan "
                    f"links --offer {links_out['offer']}` in this claim, then scan publications again")
    elif links_out:
        said.append(f"links question {links_out['offer']} waits for the owner: in a run a person started, `cmr.py "
                    f"scan end`, `cmr.py await --offer {links_out['offer']} --per-subject`, then `cmr.py scan "
                    f"begin` and `cmr.py scan links --offer {links_out['offer']}`")
    elif due or meta:
        said.append("this release is old and its links question is unanswered: what is out of it stays not "
                    "verified until a run a person starts asks the owner")
    elif unsure:
        said.append("the distributor was not read in this run: run `cmr.py scan distrokid` first, then scan "
                    "publications again, so a release already out there is asked for its links")
    if old_version and old_version["state"] in ("asked", "open"):
        said.append(f"the old song's links question {old_version['offer']} waits for the owner: `cmr.py await "
                    f"--offer {old_version['offer']} --per-subject` outside the claim, then `cmr.py scan links "
                    f"--offer {old_version['offer']}` in one; it holds nothing of this release back")
    elif old_version and old_version["state"] == "blocked":
        said.append(f"the old song's links {', '.join(old_version['ids'])} of question {old_version['offer']} wait for "
                    "the owner (a role an item not yet out holds in the old song's set, or no destination): `cmr.py "
                    f"scan links --offer {old_version['offer']}` says which; tell him, and go on")
    elif old_version and old_version["state"] == "pending":
        said.append(f"record the old song's links with `cmr.py scan links --offer {old_version['offer']}` in this "
                    "claim")
    if unasked and not links_out:
        said.append("ask the owner whether this release is a new version of a song already out, and which, then "
                    "scan publications again with `--reissue-of <the old song's title>` or `--not-a-reissue`")
    result = {"youtube": part, "links": links_out, "reissue": reissue, "old_version": old_version, "next": "; ".join(said) or None}
    return {"dry_run": True, **result} if a.dry_run else result


LOGIN_AGAIN_HOURS = 12  # one sign-in request to the owner per account per half day, across every release
SESSION_REQUEST_KEY = f"session-request:{SESSION_KEY}"


def ask_session(ctx: RunContext) -> list[str]:
    """Ask for the distributor's session again: the worker signs in itself, or the owner is asked to,
    unless he was asked for this account within the last hours (one record for the account, so neither a
    retried step nor the next release asks him again).

    The record is written before the request, on the version read: of two steps asking at the same moment,
    only the one whose write lands sends it.
    """
    from release_media.proc import platform
    try:
        platform(["ensure-session", "--key", SESSION_KEY])
        return ["ensure-session"]
    except Refusal:
        entry = memory.get(ctx, SESSION_REQUEST_KEY)
        data, _ = records.validated(entry) if entry else (None, None)
        last = ts((data or {}).get("requested_at"))
        if last is not None and (datetime.now(timezone.utc) - last).total_seconds() < LOGIN_AGAIN_HOURS * 3600:
            return ["ensure-session", "held-back"]
        try:
            write(ctx, SESSION_REQUEST_KEY, records.build("session-request", requested_at=records.now_iso(),
                                                          domain=DISTRIBUTOR_DOMAIN),
                  replace={"_updated_at": entry.get("updatedAt")} if entry else None)
        except memory.Conflict:
            return ["ensure-session", "held-back"]  # another step asked at the same moment: its request stands
        platform(["request-browser-login", "--domain", DISTRIBUTOR_DOMAIN, "--key", SESSION_KEY])
        return ["ensure-session", "request-browser-login"]


def not_verified(ctx: RunContext, a: argparse.Namespace, reason: str, title_tokens: list[str], *,
                 session: bool) -> Refusal:
    """Record "not verified"; ask for the session only when the page was signed out.

    A list that is not whole, an error page, a release page of another album or wording not yet confirmed
    is no sign-in problem: a request then would not fix it, and would use up the account's one request of
    the half day.
    """
    asked: list[str] = []
    if not a.dry_run:
        # A scanner whose claim was taken over asks for no sign-in: the record write below would be refused
        # anyway, and the account's one request of the half day would be spent (review 4, L1).
        scan_claim_holds(ctx, scan_record(ctx)[0])
        if session:
            asked = ask_session(ctx)
        write_part(ctx, "distrokid", {"state": "not verified", "reason": reason, "as_of": records.now_iso(),
                                      "read_in": made_in(ctx), "title_tokens": title_tokens})
    if "request-browser-login" in asked:
        said = "; the owner was asked to sign in again, and the step stops"
    elif "held-back" in asked:
        said = (f"; the owner was asked to sign in within the last {LOGIN_AGAIN_HOURS} hours, so he is not asked "
                "again, and the step stops")
    elif asked:
        said = "; the worker was asked for the session again, and the step stops"
    else:
        said = "; the step stops"
    return Refusal("DISTROKID_NOT_VERIFIED", f"the distributor was not read: {reason}. Not verified is never "
                   "\"not listed\"" + said, asked=asked)


def held_elsewhere(found: dict[str, Any], releases: list[dict[str, Any]], spec: str, title: str) -> dict[str, Any]:
    """An entry another release holds, or any entry when another release has this title, is asked (pure).

    Two songs of one title, or one album recorded for another release, look like this song's entry; the
    owner tells them apart, shown each release's date.
    """
    if found["result"] == "absent":
        return found
    others = [r for r in releases if r.get("spec") and r.get("spec") != spec]
    holder = {str(r.get("albumuuid")).lower(): r for r in others if r.get("albumuuid")}
    twins = same_title_releases(others, spec, title)
    cands = []
    for r in found["candidates"] or ([found["entry"]] if found.get("entry") else []):
        h = holder.get(r["albumuuid"].lower())
        cands.append({**r, **({"held_by": {"spec": h["spec"], "date": h.get("date")}} if h else {})})
    reasons = list(found.get("reasons") or [])
    if any("held_by" in c for c in cands):
        reasons.append("an entry is recorded for another release already")
    if twins:
        reasons.append("another release is also called this: " + ", ".join(f"{t['spec']} ({t.get('date')})"
                                                                           for t in twins))
    if found["result"] == "listed" and not reasons:
        return found
    return {"result": "ask", "entry": None, "candidates": cands, "reasons": reasons}


def held_note(r: dict[str, Any]) -> str:
    h = r.get("held_by")
    return f", recorded for the release of {h.get('date')}" if h else ""


def song_key_words(title: str) -> list[str]:
    """A title's words as the older `publish:distrokid:<song>` keys spell them: apostrophes dropped, so
    "Don't Stop" is `dont-stop`, not "don t stop"."""
    return distrokid.tokens(re.sub(r"['\u2019]", "", title or ""))


def recorded_albums(recs: list[dict[str, Any]], spec: str, title: str) -> list[str]:
    """The DistroKid album ids the records give this release: its `release:` record's, and an older
    `publish:distrokid:<song>` record's whose song is this title (pure)."""
    found = []
    for e in recs:
        key, data = str(e.get("key") or ""), e.get("data") if isinstance(e.get("data"), dict) else {}
        if not data.get("albumuuid"):
            continue
        if key == f"release:{spec}" or (key.startswith("publish:distrokid:") and distrokid.tokens(
                key.split(":", 2)[2].replace("-", " ")) == song_key_words(title)):
            found.append(str(data["albumuuid"]))
    return list(dict.fromkeys(found))


def scan_distrokid(ctx: RunContext, a: argparse.Namespace) -> dict[str, Any]:
    """The distributor's part: My Music, and the matching release's page (navigation, the one press of
    "Show all releases", and paging)."""
    if not a.list_file:
        raise Refusal("USAGE", "scan distrokid needs --list-file (every My Music page read, in order)")
    if not a.dry_run:
        scan_claim_holds(ctx, scan_record(ctx)[0])
    artist = config_value("MUSIC_PERFORMER_NAME")
    release, _ = raw_record(ctx, f"release:{ctx.spec_id}")
    title, candidate = bound_title(ctx, release)
    title_tokens = distrokid.tokens(title)
    pages = [read_json_file(f, "--list-file") for f in a.list_file]
    release_recs = memory.query_all(ctx, "release:")
    listing = distrokid.read_list(pages, artist)
    signed_out = any(distrokid.signed_out(p) for p in pages)
    if not listing["readable"]:
        raise not_verified(ctx, a, listing["reason"], title_tokens, session=signed_out)
    found = distrokid.match(title, artist, listing["rows"])
    found = held_elsewhere(found, [e["data"] for e in release_recs if isinstance(e.get("data"), dict)],
                           ctx.spec_id, title)
    # Only "absent" needs the whole list: a lone clean entry of the song is its listing whatever the rest of
    # the list holds, and its own release page confirms it below. Anything else on a list not proven
    # whole (no entry, several, one held elsewhere) proves nothing.
    if not listing["verified"] and found["result"] != "listed":
        raise not_verified(ctx, a, listing["reason"], title_tokens, session=False)
    answers = scan_answers(ctx, a.answers or None, "scan:distrokid")
    if found["result"] == "ask":
        chosen = [r for r in found["candidates"] if answers.get(r["albumuuid"], {}).get("action") == "is-entry"]
        # "None of these" settles the entries its question listed, and only when no other is a candidate now.
        unanswered = [r for r in found["candidates"] if answers.get(r["albumuuid"], {}).get("action") != "none-of-these"]
        if len(chosen) == 1:
            found = {"result": "listed", "entry": chosen[0], "candidates": found["candidates"], "reasons": []}
        elif not unanswered and found["candidates"]:
            found = {"result": "absent", "entry": None, "candidates": found["candidates"], "reasons": []}
        else:
            found = {**found, "unanswered": unanswered}
    base = {"as_of": records.now_iso(), "read_in": made_in(ctx), "rows_read": len(listing["rows"]),
            "title_tokens": title_tokens, "list_whole": listing["verified"],
            **({"stated": listing["stated"]} if listing["stated"] is not None else {})}
    # The records give this release an album My Music no longer lists (taken down, or a wrong record): its
    # state is the owner's to say, for this release only. The list stays whole by its button, every other
    # release is read as usual, and this one is not verified until he answers.
    have = {r["albumuuid"].lower() for r in listing["rows"]}
    gone = [x for x in recorded_albums(release_recs + memory.query_all(ctx, "publish:distrokid:"), ctx.spec_id, title)
            if x.lower() not in have and answers.get(x, {}).get("action") != "album-gone"] \
        if listing["verified"] else []
    if gone:
        pending = pending_items(ctx, "scan:distrokid")
        listed = listed_items(ctx, "scan:distrokid") if a.answers else set(pending)
        to_ask = gone if any(x not in listed for x in gone) else []
        waiting_on = next((pending[x] for x in gone if x in pending), None)
        asked = None
        if to_ask and not a.dry_run and ctx.started_by == "person":
            scan_claim_holds(ctx, scan_record(ctx)[0])
            choices = [{"label": f"Album {x[:8]} is no longer {title}'s: read {title} from My Music as it is now",
                        "action": "album-gone", "subject": x} for x in to_ask]
            text = (f"{title}: the records place it on the distributor as album {', '.join(x[:8] for x in to_ask)}, "
                    "which My Music no longer lists (taken down, or a wrong record). Until you answer, this release "
                    "stays not verified; the others are read as usual.")
            asked = offer_questions(ctx, "scan:distrokid", text, choices)
        part = {"state": "not verified", "reason": f"the records give {title} album {', '.join(gone)}, which My "
                "Music does not list: the owner is asked about this release", **base,
                "question": {k: v for k, v in {"offer": (asked or {}).get("offer") or a.answers or waiting_on,
                                               "open": gone}.items() if v}}
        if a.dry_run:
            return {"dry_run": True, "distrokid": part}
        write_part(ctx, "distrokid", part)
        return {"distrokid": part, **(asked or {})}
    if found["result"] == "absent" and candidate and not found_under((scan_record(ctx)[0] or {}).get("youtube"), title):
        raise unconfirmed_candidate(ctx, candidate, title, "My Music")
    if found["result"] == "absent":
        part = {"state": "absent", **base}
    elif found["result"] == "ask":
        asked = None
        pending = pending_items(ctx, "scan:distrokid")
        listed = listed_items(ctx, "scan:distrokid") if a.answers else set(pending)
        still_open = found.get("unanswered", found["candidates"])
        # A new entry is asked together with every entry still open (review 5, R5-1).
        to_ask = still_open if any(r["albumuuid"] not in listed for r in still_open) else []
        waiting_on = next((pending[r["albumuuid"]] for r in found.get("unanswered", found["candidates"])
                           if r["albumuuid"] in pending), None)
        if to_ask and not a.dry_run and ctx.started_by == "person":
            scan_claim_holds(ctx, scan_record(ctx)[0])  # as for the links question (review 4, L1)
            choices = [{"label": f"{r['title']} ({r['albumuuid'][:8]}){held_note(r)} is {title}", "action": "is-entry",
                        "subject": r["albumuuid"]} for r in to_ask]
            choices.append({"label": f"None of these is {title}", "action": "none-of-these", "subject": "*"})
            text = (f"{title}: these entries on the distributor could be this song ({'; '.join(found['reasons'])}). "
                    "Which one is it?")
            asked = offer_questions(ctx, "scan:distrokid", text, choices)
        part = {"state": "not verified", "reason": "the owner is asked which entry is the song: "
                + "; ".join(found["reasons"]), **base,
                "question": {"offer": (asked or {}).get("offer") or a.answers or waiting_on,
                             "open": [r["albumuuid"] for r in found.get("unanswered", found["candidates"])]}}
        part["question"] = {k: v for k, v in part["question"].items() if v}
        if a.dry_run:
            return {"dry_run": True, "distrokid": part}
        write_part(ctx, "distrokid", part)
        return {"distrokid": part, **(asked or {})}
    else:
        entry = found["entry"]
        if not a.release_file:
            return {"next": "release-page", "albumuuid": entry["albumuuid"],
                    "url": f"https://{DISTRIBUTOR_DOMAIN}/dashboard/album/?albumuuid={entry['albumuuid']}"}
        page = read_json_file(a.release_file, "--release-file")
        today = datetime.now(timezone.utc).date().isoformat()
        rel = distrokid.read_release(page, artist, today)
        if not rel["verified"]:
            raise not_verified(ctx, a, rel["reason"], title_tokens, session=distrokid.signed_out(page))
        if (rel.get("albumuuid") or "").lower() != entry["albumuuid"].lower():
            raise Refusal("DISTROKID_PAGE", f"the release page read is album {rel.get('albumuuid')}, not the entry's "
                          f"{entry['albumuuid']}")
        evidence = scratch("distrokid-evidence.txt")
        evidence.write_text(f"My Music, the entry of {title}:\n{entry['text']}\n\nIts release page "
                            f"({page.get('url')}):\n{page.get('text')}\n", encoding="utf-8")
        part = {**base, **{k: v for k, v in rel.items() if k not in ("verified", "reason") and v is not None},
                "entry_title": entry["title"], "title": title, "evidence_file": str(evidence)}
        if not a.dry_run:
            part["evidence_s3_key"] = storage.upload(evidence, name="distrokid-evidence.txt")
    if a.dry_run:
        return {"dry_run": True, "distrokid": part,
                "release_write": release_change(ctx, part, release, publish_time=None).get("argv")}
    write_part(ctx, "distrokid", part)
    change = release_change(ctx, part, release)
    return {"distrokid": part, **change, "release_write": change.get("argv")}


def release_change(ctx: RunContext, dk: dict[str, Any], release: dict[str, Any] | None,
                   publish_time: str | None | bool = True) -> dict[str, Any]:
    """What `release:<Spec id>` needs from the distributor's read, as youtube-records' records.py arguments.

    The release kind is youtube-records' (rule 17), so its writer writes it; this says exactly what. The
    distributor's date wins over a held or a committed one, and the earlier date goes to `moves`.
    `publish_time`: True reads YOUTUBE_PUBLISH_TIME; a string is used as it is; None leaves a placeholder
    (a dry scan shows the arguments without reading settings).
    """
    return release_argv(ctx.spec_id, dk, release,
                        config_value("YOUTUBE_PUBLISH_TIME") if publish_time is True else publish_time)


def release_argv(spec: str, dk: dict[str, Any], release: dict[str, Any] | None,
                 publish_time: str | None) -> dict[str, Any]:
    state = dk.get("state")
    if not exposure._listed(state):
        return {"action": "keep" if release else "propose"}
    if dk.get("list_whole") is False:
        # Listed on a list not proven whole: out, but another entry of the song further down could carry
        # another date, so none is written from this one (review 4, L3).
        return {"action": "keep" if release else "wait",
                "note": "listed on a list not proven whole: the date is taken once the whole list is read"}
    if not dk.get("release_date"):
        raise Refusal("DISTROKID_PAGE", "the distributor lists the song but its release date was not read")
    no_pitch = state in distrokid.NO_PITCH
    submitted = f"{dk['upload_date']}T00:00:00Z" if dk.get("upload_date") else None
    if release is None:
        argv = ["write", "release", "--spec", spec, "--date", dk["release_date"],
                "--time", publish_time or "<YOUTUBE_PUBLISH_TIME>", "--title", dk.get("title") or dk.get("entry_title") or "",
                "--pitch-ok", "false", "--status", "committed", "--held-at", records.now_iso(),
                "--source", SCAN_SOURCE_DISTROKID, "--distributor-state", state, "--albumuuid", dk["albumuuid"],
                "--note", f"from the distributor, albumuuid {dk['albumuuid']}"]
        if submitted:
            argv += ["--submitted-at", submitted]
        if dk.get("store_release"):
            argv += ["--store-release", dk["store_release"]]
        return {"action": "write", "argv": argv + ["--if-absent"]}
    sets, unsets, appends = [], [], []
    moved = None
    note = None
    if release.get("date") != dk["release_date"]:
        sets.append(f"date={dk['release_date']}")
        moved = {"from": release.get("date"), "to": dk["release_date"]}
        appends.append("moves=" + json.dumps({**moved, "at": records.now_iso()}))
    if release.get("status") != "committed":
        sets.append("status=committed")
        if release.get("status") == "dropped":
            # The platform wins, and the owner hears it: he dropped it, and the distributor still lists it.
            note = (f"the owner dropped this release, and the distributor still lists it ({state}): it is "
                    "recorded committed with the distributor's date; remove it on the distributor by hand if it "
                    "must not come out")
            sets.append("note=" + note)
    for field, value in (("distributor_state", state), ("albumuuid", dk.get("albumuuid"))):
        if value and release.get(field) != value:
            sets.append(f"{field}={value}")
    if submitted and not release.get("submitted_at"):
        sets.append(f"submitted_at={submitted}")
    if no_pitch:
        if release.get("pitch_ok") not in (False, "false"):
            sets.append("pitch_ok=false")
        unsets += [f for f in ("pitch", "pitch_ok_at") if f in release]
    if not sets and not unsets and not appends:
        return {"action": "keep"}
    argv = ["update", "--key", f"release:{spec}"]
    for s in sets:
        argv += ["--set", s]
    for u in unsets:
        argv += ["--unset", u]
    for x in appends:
        argv += ["--append", x]
    return {"action": "update", "argv": argv, **({"date_changed": moved} if moved else {}),
            **({"note": note} if note else {})}


def cmd_ensure_release(a: argparse.Namespace) -> dict[str, Any]:
    """The first line of "Ensure the release": the distributor's date wins, and nothing is proposed unread.

    A date is proposed only on a read of the distributor made in this run, under this release's title:
    a read from an earlier run, or one matched under a working title since changed, is no read.
    """
    ctx = read_context()
    ctx.need("spec_id", "process_id", "project_id")
    scan, _ = scan_record(ctx)
    dk = (scan or {}).get("distrokid") or {}
    release, _ = raw_record(ctx, f"release:{ctx.spec_id}")
    if dk.get("state") in (None, "not verified"):
        raise Refusal("DISTROKID_NOT_VERIFIED", "the distributor has not been read for this release"
                      + (f" ({dk.get('reason')})" if dk.get("reason") else "") + ": read it in this step, which holds "
                      f"{SESSION_KEY} (`cmr.py scan distrokid`); no date is proposed while it is unread")
    title = release_title(ctx, release)
    if not isinstance(dk.get("title_tokens"), list) or dk["title_tokens"] != distrokid.tokens(title):
        raise Refusal("DISTROKID_NOT_VERIFIED", f"the distributor was read for {dk.get('title_tokens')}, not for this "
                      f"release's title {title!r}: read it again under the release's title")
    start = ts(ctx.started())
    stale = start is not None and (ts(dk.get("as_of")) is None or ts(dk["as_of"]) < start)
    if stale and not exposure._listed(dk.get("state")):
        raise Refusal("DISTROKID_NOT_VERIFIED", f"the distributor's \"{dk.get('state')}\" is from {dk.get('as_of')}, "
                      "before this run: read it again in this run before a date is proposed")
    change = release_change(ctx, dk, release)
    if change["action"] == "wait":
        raise Refusal("DISTROKID_LIST_PARTIAL", "the song is listed on the distributor, but on a list not proven "
                      "whole: no date is written or proposed until the whole list is read")
    return change


def cmd_distrokid_page(a: argparse.Namespace) -> dict[str, Any]:
    pages = [read_json_file(f, "--file") for f in a.file]
    if a.kind == "list":
        return distrokid.read_list(pages, a.artist)
    return distrokid.read_release(pages[0], a.artist, a.today or datetime.now(timezone.utc).date().isoformat())


def cmd_match_distrokid(a: argparse.Namespace) -> dict[str, Any]:
    listing = distrokid.read_list([read_json_file(f, "--list-file") for f in a.list_file], a.artist)
    if not listing["verified"]:
        return {"result": "not verified", "reason": listing["reason"]}
    return distrokid.match(a.title, a.artist, listing["rows"])


# ── covers made before the records: adoption and the owner's choice (D1) ──────────────────────────

CHAIN = ("cover-1x1-clean", "cover-16x9", "cover-9x16", "cover-9x16-preview")
CHAIN_STAGE = {"cover-1x1-clean": "select-1x1", "cover-16x9": "16x9", "cover-9x16": "9x16",
               "cover-9x16-preview": "preview"}
# Renders and references one link of the chain costs: the square is chosen from two candidates; every
# link below is made from the approved one above it.
CHAIN_COST = {"cover-1x1-clean": (2, 0), "cover-16x9": (1, 1), "cover-9x16": (1, 1), "cover-9x16-preview": (1, 1)}
COVER_NAMES = {"cover-1x1-clean": "the clean square", "cover-1x1-text": "the square with text",
               "cover-16x9": "the 16:9 cover", "cover-9x16": "the 9:16 cover", "cover-9x16-preview": "the preview"}
# Real-ESRGAN x4plus on the box's GPU: 4.25 s for one pass over 720×720 (engines.py), by pixels.
ENGINE_SECONDS_720 = 4.25
ACTIVE_RUN = ("pending", "queued", "running", "in_progress", "claimed", "waiting", "started")


def check_role(rl: Role, m: dict[str, Any]) -> list[str]:
    """Why a file does not pass its role: its floor and its shape. New files and adopted ones alike."""
    fails = floor_failures(rl, m)
    shape = rl.target or rl.floor
    if shape and m.get("width") and m.get("height") and ratio_off((m["width"], m["height"]), shape) > RATIO_TOLERANCE:
        fails.append(f"{m['width']}×{m['height']} is not the shape of {rl.name} ({shape[0]}:{shape[1]})")
    return fails


def step_instances(ctx: RunContext, step: str) -> dict[str, Any]:
    from release_media.proc import platform
    data = platform(["list-step-artifacts", "--spec-template-id", ctx.process_id, "--project-id", ctx.project_id,
                     "--step-name", step, "--limit", "100"])
    return data if isinstance(data, dict) else {"instances": []}


def cover_run(ctx: RunContext) -> dict[str, Any] | None:
    """This release's latest passed cover run, or None for a release whose covers were never made."""
    data = step_instances(ctx, COVER_STEP)
    mine = [i for i in data.get("instances") or [] if i.get("specId") == ctx.spec_id]
    found, returned = data.get("instancesFound"), data.get("instancesReturned")
    if not mine and isinstance(found, int) and isinstance(returned, int) and found > returned:
        raise Refusal("ADOPT_SCAN_INCOMPLETE", f"the cover step has {found} instances and {returned} were read; this "
                      "release is not among them, so its old covers cannot be told from none")
    inst = next((i for i in mine if i.get("run")), None)
    if inst is None or not any(a.get("s3Key") for a in inst.get("artifacts") or []):
        return None
    latest = inst.get("latestRun") or {}
    if latest.get("id") and latest["id"] != inst["run"].get("id") and latest.get("status") in ACTIVE_RUN \
            and inst.get("chatId") != ctx.chat_id:
        raise Refusal("COVER_RUN_ACTIVE", f"a newer run of {COVER_STEP} ({latest['id']}) is still {latest['status']}: "
                      "its covers may replace these; adopt after it ends")
    return inst


def legacy_model(ctx: RunContext) -> str | None:
    for prefix in (f"covers:{ctx.spec_id}", f"cover:{ctx.spec_id}"):
        for e in memory.query(ctx, prefix):
            model = (e.get("data") or {}).get("model") if isinstance(e.get("data"), dict) else None
            if isinstance(model, str) and re.fullmatch(r"[A-Za-z0-9._/-]{2,80}", model):
                return model
    return None


def setting_model(ctx: RunContext) -> tuple[str | None, str | None]:
    """(model, setting text) today's image setting resolves to; (None, text) when it cannot be resolved here."""
    try:
        text = policy.current_text("image")[1]
    except Refusal:
        return None, None
    try:
        return resolve_policy(ctx, "image").model, text
    except Refusal:
        return None, text


def legacy_view(ctx: RunContext) -> dict[str, Any] | None:
    """Every old cover of this release, measured and classed; None when there are none."""
    inst = cover_run(ctx)
    if inst is None:
        return None
    need_pillow()
    roles_found, unresolved = covers.resolve_cover_files([a for a in inst.get("artifacts") or [] if a.get("s3Key")])
    model = legacy_model(ctx)
    run = inst["run"]
    entries: dict[str, dict[str, Any]] = {}
    report = [{"role": None, "filename": f.get("filename"), "status": "unresolved", "reason": why,
               "run_id": run.get("id")} for f, why in unresolved]
    for role_name, art in roles_found.items():
        rl = ROLES[role_name]
        path = storage.download(art["s3Key"], scratch(Path(art.get("filename") or role_name).name))
        m = measured_record(path, "image")
        fails = check_role(rl, m)
        if isinstance(art.get("size"), int) and art["size"] != m["bytes"]:
            fails = [f"its size {m['bytes']} is not the platform's {art['size']}"] + fails
        entries[role_name] = {"role": role_name, "filename": art.get("filename"), "s3_key": art["s3Key"],
                              "run_id": run.get("id"), "run_revision_id": run.get("specTemplateRevisionId"),
                              "measured": m, "fails": fails, "model": model or "unknown",
                              "shape_ok": not any("shape" in f for f in fails),
                              "size_ok": not any("platform's" in f for f in fails)}
    return {"instance": inst, "entries": entries, "unresolved": report}


def legacy_class(e: dict[str, Any], model: str | None, failed_upscale: bool) -> str:
    if e["role"] == "cover-1x1-text":
        return "follows-clean"
    if not e["size_ok"]:
        return "failed"
    if not e["shape_ok"] or failed_upscale:
        return "regenerate-only"
    if e["fails"]:
        return "upscale-or-regenerate"
    return "silent" if model and e["model"] == model else "regenerate-or-keep"


def legacy_record(ctx: RunContext) -> tuple[dict[str, Any], dict[str, Any] | None]:
    key = f"legacy-covers:{ctx.spec_id}"
    entry = memory.get(ctx, key)
    if entry is None:
        return {"roles": {}, "offers": []}, None
    data, why = records.validated(entry)
    if data is None:
        raise Refusal("RECORD_REFUSED", f"{key} is not a record this tool wrote: {why}")
    return {k: v for k, v in data.items() if k != "v"}, entry


def verified_decisions(ctx: RunContext, rec: dict[str, Any], view: dict[str, Any], text: str | None
                       ) -> dict[str, dict[str, Any]]:
    """The remembered answers the chat still holds and that are not stale, per role.

    Memory can be written by a run; the press cannot. An answer counts only when the chat's first press
    for that cover on its offer (or, for a cover a Regenerate above it filled, that Regenerate's press)
    is the same label, made before the offer was superseded. It goes stale when the old file changed, or,
    for a Regenerate not yet carried out, when the image setting's text changed.
    """
    cache: dict[str, dict[str, Any]] = {}

    def presses(oid: str) -> dict[str, Any]:
        if oid not in cache:
            try:
                offer = read_offer(ctx, oid)
                cache[oid] = chat.first_presses(offer, chat.messages_after(ctx, offer["offered_at"], 1))["answers"]
            except Refusal:
                cache[oid] = {}
        return cache[oid]

    out = {}
    for role_name, ans in (rec.get("roles") or {}).items():
        source = ans.get("filled_by") or role_name
        got = presses(ans["offer"]).get(source)
        expected = "regenerate" if ans.get("filled_by") else ans["action"]
        if not got or got["label"] != ans.get("label") or got["action"] != expected:
            continue
        cur = view["entries"].get(role_name)
        if cur is None or (ans.get("legacy") or {}).get("sha256") != cur["measured"]["sha256"]:
            continue
        if ans["action"] == "regenerate" and not ans.get("done_at") and ans.get("setting_text") != text:
            continue
        out[role_name] = ans
    return out


def legacy_status(ctx: RunContext, *, view: dict[str, Any] | None = None) -> dict[str, Any] | None:
    view = view if view is not None else legacy_view(ctx)
    if view is None:
        return None
    model, text = setting_model(ctx)
    rec, entry = legacy_record(ctx)
    failed = rec.get("upscale_failed") or {}
    decided = verified_decisions(ctx, rec, view, text)
    classes, open_roles = {}, []
    for role_name, e in view["entries"].items():
        f = failed.get(role_name)
        cls = legacy_class(e, model, bool(f and f.get("sha256") == e["measured"]["sha256"]))
        classes[role_name] = cls
        has_asset = memory.get(ctx, records.asset_key(ctx.spec_id, role_name)) is not None
        if cls in ("regenerate-only", "upscale-or-regenerate", "regenerate-or-keep") and not has_asset:
            ans = decided.get(role_name)
            if ans is None or (cls == "regenerate-only" and ans["action"] != "regenerate"):
                open_roles.append(role_name)
    return {"view": view, "model": model, "text": text, "record": rec, "entry": entry, "classes": classes,
            "decided": decided, "open": sorted(open_roles)}


def report_entries(st: dict[str, Any], out: Any) -> list[dict[str, Any]]:
    rows = list(st["view"]["unresolved"])
    for role_name, e in sorted(st["view"]["entries"].items()):
        cls = st["classes"][role_name]
        row = {"role": role_name, "filename": e["filename"], "run_id": e["run_id"],
               "measured": {"width": e["measured"]["width"], "height": e["measured"]["height"]},
               "model": e["model"], "class": cls}
        if out is True or cls == "failed":
            row.update(status="adopted" if not e["fails"] else "failed",
                       reason="; ".join(e["fails"]) or None)
        elif cls == "silent":
            row.update(status="adopted")
        elif cls == "follows-clean":
            clean = st["classes"].get("cover-1x1-clean")
            row.update(status="adopted" if clean == "silent" and not e["fails"] else "awaiting-owner",
                       reason=None if clean == "silent" else "re-made from the clean square once it is settled")
        else:
            ans = st["decided"].get(role_name)
            row.update(status=f"decided: {ans['action']}" if ans else "awaiting-owner",
                       reason="; ".join(e["fails"]) or (f"made by {e['model']}, not by the setting's model "
                                                       f"{st['model'] or '(not resolved here)'}"))
        rows.append({k: v for k, v in row.items() if v is not None})
    return rows


def adopt_legacy(ctx: RunContext, *, dry_run: bool = False) -> dict[str, Any] | None:
    """Adopt what passes and needs no decision; record the rest in the progress record's legacy_report."""
    if cover_run(ctx) is None:
        return None
    exp = exposure_now(ctx)
    if exp["out"] == "not verified" and not dry_run:
        # Before any old file is read: whether it may be adopted at all depends on what is out.
        raise Refusal("EXPOSURE_NOT_VERIFIED", "whether this release is out is not verified, so its old covers are "
                      "neither adopted nor offered: Create cover images reads both platforms first (`cmr.py scan`)",
                      exposure=exp)
    st = legacy_status(ctx)
    if st is None:
        return None
    rows = report_entries(st, exp["out"])
    result = {"exposure": {"out": exp["out"], "verified": exp["verified"]}, "legacy_report": rows,
              "open": st["open"], "classes": st["classes"]}
    if dry_run:
        return {**result, "dry_run": True}
    adopted = {}
    for row in rows:
        if row.get("status") != "adopted" or not row.get("role"):
            continue
        e = st["view"]["entries"][row["role"]]
        key = records.asset_key(ctx.spec_id, row["role"])
        rec = records.build("asset", role=row["role"], origin="legacy", state="approved", s3_key=e["s3_key"],
                            **{k: e["measured"][k] for k in ("width", "height", "bytes", "sha256", "format", "mode")
                               if e["measured"].get(k) is not None},
                            legacy_note=f"adopted {records.now_iso()[:10]}; made before the records",
                            legacy={k: e[k] for k in ("run_id", "run_revision_id", "filename", "model") if e.get(k)},
                            approved_at=records.now_iso(), approval={"legacy": True, "run_id": e["run_id"]},
                            made_in=made_in(ctx))
        try:
            memory.upsert(ctx, key, rec, if_absent=True)
        except memory.Conflict:
            pass  # another adopter wrote it first; its record stands
        adopted[row["role"]] = key
    merge_progress(ctx, approved=adopted, legacy_report=rows,
                   stage="done" if len(adopted) == len(COVER_ROLES) else None)
    return {**result, "adopted": adopted}


def merge_progress(ctx: RunContext, *, approved: dict[str, str] | None = None,
                   legacy_report: list[dict[str, Any]] | None = None, stage: str | None = None) -> None:
    """Merge into `progress:<spec>:covers` by a conditional replace; a lost race re-reads and merges again."""
    pkey = f"progress:{ctx.spec_id}:covers"
    for _ in range(3):
        entry = memory.get(ctx, pkey)
        data = dict((entry or {}).get("data") or {"stage": "concept", "approved": {}})
        data.pop("v", None)
        new = {**data, "approved": {**(data.get("approved") or {}), **(approved or {})}}
        if legacy_report is not None:
            new["legacy_report"] = legacy_report
        if stage:
            new["stage"] = stage
        if entry is not None and new == data:
            return  # nothing changed: a second adoption writes nothing
        try:
            write(ctx, pkey, records.build("progress", **new),
                  replace={"_updated_at": entry.get("updatedAt")} if entry else None)
            return
        except memory.Conflict:
            continue
    raise Refusal("RECORD_CONFLICT", f"{pkey} kept changing; run the command again")


def ensure_adopted(ctx: RunContext) -> dict[str, Any] | None:
    """Adopt a release's old covers on first need (replaces the refusal "the owner adopts them first").

    A no-op for a release whose covers were never made, and once any cover record exists, unless the
    release went out while covers still awaited the owner.
    """
    if not (ctx.spec_id and ctx.process_id and ctx.project_id):
        return None
    if memory.query(ctx, f"asset:{ctx.spec_id}:cover-", limit=1):
        # Covers left to the owner while the release was not out get no choice once it is: adopt what passes.
        rows = ((memory.get(ctx, f"progress:{ctx.spec_id}:covers") or {}).get("data") or {}).get("legacy_report")
        # Any row not yet settled (awaiting the owner, or decided and not carried out) has no way forward
        # once the release is out; adoption turns each into adopted or failed.
        undone = [r for r, ans in (legacy_record(ctx)[0].get("roles") or {}).items() if not ans.get("done_at")]
        if not undone and not any(r.get("status") not in ("adopted", "failed") for r in rows or []):
            return None
        if exposure_now(ctx)["out"] is not True:
            return None
    return adopt_legacy(ctx)


def legacy_refusal(ctx: RunContext, role_name: str) -> Refusal | None:
    """Why a cover the step needs has no record: its old file awaits the owner, or failed its check."""
    entry = memory.get(ctx, f"progress:{ctx.spec_id}:covers")
    for row in ((entry or {}).get("data") or {}).get("legacy_report") or []:
        if row.get("role") != role_name:
            continue
        size = row.get("measured") or {}
        what = f"{row.get('filename')} ({size.get('width')}×{size.get('height')})"
        if row.get("status") == "failed":
            return Refusal("LEGACY_COVER_FAILED", f"{role_name}: the old file {what} failed its check: "
                           f"{row.get('reason')}; the destination's upscale offer is the way", EXIT_SHORT, report=row)
        if row.get("status") != "adopted":
            return Refusal("LEGACY_COVER_AWAITING", f"{role_name}: this cover awaits the owner's choice: run Create "
                           f"cover images ({what}, {row.get('reason') or row.get('class')})", report=row)
    return None


def cover_price(ctx: RunContext, role_name: str) -> dict[str, Any]:
    pv = providers.current()
    resolved = resolve_policy(ctx, "image")
    cap = pv.describe(resolved.model)
    renders, refs = CHAIN_COST[role_name]
    try:
        payload = pv.image_request(cap, "a cover", ROLES[role_name].ratio, ["https://ref.invalid/x"] * refs,
                                   resolved.payload())
    except Refusal:
        payload = pv.image_request(cap, "a cover", ROLES[role_name].ratio, [], resolved.payload())
    p = pv.price(cap, payload)
    credits = p.get("credits")
    return {"price": round(credits * renders, 2) if isinstance(credits, (int, float)) else None,
            "model": resolved.model}


def upscale_estimate(m: dict[str, Any], rl: Role) -> tuple[float, float]:
    """(factor, GPU seconds) of fitting a measured file to its role's target by the engine, then Lanczos."""
    w, h = m["width"], m["height"]
    tw, th = rl.target
    factor = round(max(tw / w, th / h), 2)
    seconds, px = 0.0, w * h
    while w < tw or h < th:
        seconds += ENGINE_SECONDS_720 * px / (720 * 720)
        w, h, px = w * 4, h * 4, px * 16
    return factor, round(seconds, 1)


def money(value: float | None) -> str:
    return "price not stated" if value is None else f"≈{value:g} {providers.current().CURRENCY}"


def cover_choices(role_name: str, cls: str, measured: dict[str, Any], price: dict[str, Any]) -> list[dict[str, Any]]:
    """The buttons a class of old cover allows; none for a class that is reported, never offered.

    "failed" (its size not the platform's) is never open today; were it ever open, a Regenerate for it
    would be offered on a file nobody measured right, so it gets no button (review 3, L4).
    """
    if cls not in ("upscale-or-regenerate", "regenerate-only", "regenerate-or-keep"):
        return []
    name = COVER_NAMES[role_name]
    out = []
    if cls == "upscale-or-regenerate":
        factor, gpu = upscale_estimate(measured, ROLES[role_name])
        out.append({"label": f"Upscale {name} ×{factor} · ≈{gpu:g} s GPU", "action": "upscale",
                    "subject": role_name, "factor": factor, "gpu_s": gpu, "engine": "realesrgan-x4plus+lanczos"})
    out.append({"label": f"Regenerate {name} with {price['model']} · {money(price['price'])}",
                "action": "regenerate", "subject": role_name, "price": price["price"] or 0})
    if cls == "regenerate-or-keep":
        out.append({"label": f"Keep {name}", "action": "keep", "subject": role_name})
    return out


def offer_legacy_covers(ctx: RunContext) -> dict[str, Any]:
    """One message per release: every old cover that needs the owner's choice, with its price (D1)."""
    if ctx.step_title != COVER_STEP:
        raise Refusal("LEGACY_OFFER_STEP", f"only {COVER_STEP} asks about old covers; this step records them as "
                      "awaiting and refuses their use")
    st = legacy_status(ctx)
    if st is None:
        raise Refusal("NOTHING_TO_CHOOSE", "this release has no covers from before the records")
    exp = exposure_now(ctx)
    if exp["out"] == "not verified":
        raise Refusal("EXPOSURE_NOT_VERIFIED", "whether this release is out is not verified: read both platforms "
                      "first (`cmr.py scan`); nothing is offered until then", exposure=exp)
    if exp["out"] is True:
        raise out_refusal(exp, "its old covers are reported, and no choice is offered")
    # Regenerate is offered on reads of this run only: an earlier run's "nothing found", made under a title
    # since changed or before an upload, would put a paid choice to the owner on a stale read.
    exposure.check_fresh(exp, "regenerate", ctx.started())
    if not st["open"]:
        raise Refusal("NOTHING_TO_CHOOSE", "every old cover of this release has an answer, or needs none",
                      decided=sorted(st["decided"]))
    oid = secrets.token_hex(2)
    choices, lines = [], []
    model = st["model"]
    entries = st["view"]["entries"]
    head = (f"{entries[next(iter(entries))]['model']}" if entries else "an unknown model")
    lines.append(f"Covers made before the records, by {head}. Your image setting is “{st['text']}” → "
                 f"{model or 'not resolved here'}. Press one button per cover.")
    prices: dict[str, float | None] = {}
    for role_name in CHAIN:
        if role_name not in st["open"]:
            continue
        e = entries[role_name]
        name = COVER_NAMES[role_name]
        cls = st["classes"][role_name]
        price = cover_price(ctx, role_name)
        prices[role_name] = price["price"]
        size = f"{e['measured']['width']}×{e['measured']['height']}"
        verdict = "; ".join(e["fails"]) or f"passes; made by {e['model']}"
        lines.append(f"• {name[0].upper() + name[1:]} — {size}: {verdict}.")
        choices += cover_choices(role_name, cls, e["measured"], price)
        below = [r for r in CHAIN[CHAIN.index(role_name) + 1:] if r in entries]
        if below:
            names = [COVER_NAMES[r] for r in below]
            joined = ", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else names[0]
            lines.append(f"    Regenerate also re-makes {joined}.")
    if "cover-1x1-text" in entries:
        lines.append("• The square with text — re-made from the clean square (free).")
    for c in choices:
        c["label"] = f"{c['label']} · {oid}"
    cheap_price = sum((prices[c["subject"]] or 0) for c in choices
                      if c["action"] == "regenerate" and st["classes"][c["subject"]] == "regenerate-only")
    cheap_gpu = round(sum(c["gpu_s"] for c in choices if c["action"] == "upscale"), 1)
    full = round(sum(p or 0 for p in prices.values()), 2)
    totals = {"cheapest": {"price": round(cheap_price, 2), "gpu_s": cheap_gpu}, "full": {"price": full}}
    lines.append(f"Cheapest: keep or upscale what allows it — {money(totals['cheapest']['price'])}, "
                 f"≈{cheap_gpu:g} s GPU. Everything new: {money(full)}.")
    lines.append("After any change, the music videos are re-rendered.")
    rec, entry = legacy_record(ctx)
    offered_at = records.now_iso()
    offer_rec = records.build(
        "offer", id=oid, subject="legacy-covers", subjects=[r for r in CHAIN if r in st["open"]], choices=choices,
        offered_at=offered_at, text=st["text"])
    chat.send_buttons(ctx, "\n".join(lines), [{"label": c["label"], "command": c["label"]} for c in choices])
    # Recorded, and the older offers superseded, only once the owner can see this one (as offer_questions).
    write(ctx, f"offer:{ctx.spec_id}:{oid}", offer_rec)
    for old in rec.get("offers") or []:
        try:
            o = read_offer(ctx, old)
        except Refusal:
            continue
        if not o.get("superseded_at"):
            write(ctx, o["_key"], records.build("offer", **{**strip(o), "superseded_at": offered_at}), replace=o)
    rec["offers"] = [*(rec.get("offers") or []), oid]
    write(ctx, f"legacy-covers:{ctx.spec_id}", records.build("legacy-covers", **rec),
          replace={"_updated_at": entry.get("updatedAt")} if entry else None)
    return {"offer": oid, "choices": choices, "offered_at": offered_at, "totals": totals, "text": "\n".join(lines),
            "covers": {r: st["classes"][r] for r in st["view"]["entries"]}}


def await_per_subject(ctx: RunContext, a: argparse.Namespace) -> dict[str, Any]:
    """Several presses on one offer, one answer per subject, until all are answered or the wait ends."""
    offer = read_offer(ctx, a.offer)
    subjects = set(offer.get("subjects") or [])
    older = []
    if offer.get("subject") == "legacy-covers":
        rec, _ = legacy_record(ctx)
        for oid in rec.get("offers") or []:
            if oid != a.offer:
                try:
                    older.append(read_offer(ctx, oid))
                except Refusal:
                    pass

    def filled(answers: dict[str, Any]) -> set[str]:
        got = set(answers)
        for r, ans in answers.items():
            if ans["action"] == "regenerate" and r in CHAIN:
                got |= set(CHAIN[CHAIN.index(r):])
        return got

    def done(msgs: list[dict[str, Any]]) -> bool:
        ans = chat.first_presses(offer, msgs, older)["answers"]
        return "*" in ans or subjects <= filled(ans)

    msgs = chat.messages_after(ctx, offer["offered_at"], a.timeout, done)
    got = chat.first_presses(offer, msgs, older)
    answers = {s: {**v, "by": "press"} for s, v in got["answers"].items()}
    if offer.get("subject") == "legacy-covers":
        answers = record_legacy_answers(ctx, offer, answers)
    open_subjects = sorted(subjects - set(answers) - ({"*"} if "*" in answers else set())) \
        if "*" not in answers else []
    return {"offer": a.offer, "answered": answers, "open": open_subjects, "ignored": got["ignored"],
            "late": got["late"]}


def record_legacy_answers(ctx: RunContext, offer: dict[str, Any], answers: dict[str, Any]) -> dict[str, Any]:
    """Remember the owner's answers per release; a Regenerate fills every cover below it in the chain."""
    view = legacy_view(ctx)
    _, text = setting_model(ctx)
    for r in CHAIN:
        ans = answers.get(r)
        if ans and ans["action"] == "regenerate":
            for below in CHAIN[CHAIN.index(r) + 1:]:
                if below in (offer.get("subjects") or []) or below in (view or {}).get("entries", {}):
                    answers[below] = {**ans, "by": "chain", "filled_by": r}
            break
    rec, entry = legacy_record(ctx)
    for role_name, ans in answers.items():
        e = (view or {}).get("entries", {}).get(role_name)
        if e is None or role_name not in ROLES:
            continue
        rec.setdefault("roles", {})[role_name] = {
            "action": ans["action"], "offer": offer["id"], "label": ans["label"], "at": ans["at"],
            "message_id": ans.get("message_id"), **({"filled_by": ans["filled_by"]} if ans.get("filled_by") else {}),
            "legacy": {"run_id": e["run_id"], "filename": e["filename"], "sha256": e["measured"]["sha256"],
                       "width": e["measured"]["width"], "height": e["measured"]["height"], "model": e["model"]},
            "setting_text": text}
    write(ctx, f"legacy-covers:{ctx.spec_id}", records.build("legacy-covers", **rec),
          replace={"_updated_at": entry.get("updatedAt")} if entry else None)
    return answers


def cmd_legacy_covers(a: argparse.Namespace) -> dict[str, Any]:
    ctx = read_context()
    ctx.need("spec_id", "process_id", "project_id", "chat_id")
    st = legacy_status(ctx)
    if st is None:
        raise Refusal("NOTHING_TO_CHOOSE", "this release has no covers from before the records")
    if a.action == "status":
        return {"classes": st["classes"], "open": st["open"],
                "roles": {r: {k: v for k, v in ans.items() if k != "legacy"} for r, ans in st["decided"].items()},
                "setting": {"text": st["text"], "model": st["model"]}}
    return legacy_apply(ctx, st)


def legacy_apply(ctx: RunContext, st: dict[str, Any]) -> dict[str, Any]:
    """Carry out the owner's answers, in chain order, after both platforms were read again (C2)."""
    if ctx.step_title != COVER_STEP:
        raise Refusal("LEGACY_OFFER_STEP", f"the owner's answers about old covers are carried out in {COVER_STEP}")
    if st["open"]:
        raise Refusal("LEGACY_COVERS_OPEN", f"{', '.join(st['open'])} still await the owner's answer; nothing is "
                      "generated, upscaled or kept before every cover has one", open=st["open"])
    todo = {r: ans for r, ans in st["decided"].items() if not ans.get("done_at")
            and memory.get(ctx, records.asset_key(ctx.spec_id, r)) is None}
    if not todo:
        raise Refusal("NOTHING_TO_DO", "every answer is carried out already")
    since = max(ans["at"] for ans in todo.values())
    acts = {ans["action"] for ans in todo.values()}
    exp = exposure_now(ctx)
    if exp["out"] is True:
        raise out_refusal(exp, "nothing the owner chose is carried out")
    for act in ("regenerate", "upscale") if acts & {"regenerate", "upscale"} else ("regenerate",):
        exposure.check_fresh(exp, act, ctx.started(), since)
    rec, entry = legacy_record(ctx)
    view = st["view"]
    kept, upscaled, failed, regen = [], {}, {}, []
    approved: dict[str, str] = {}
    for role_name in CHAIN:
        ans = todo.get(role_name)
        if ans is None:
            continue
        e = view["entries"][role_name]
        rl = ROLES[role_name]
        legacy = {k: e[k] for k in ("run_id", "run_revision_id", "filename", "model") if e.get(k)}
        decision = {"action": ans["action"], "offer": ans["offer"], "label": ans["label"]}
        base = dict(role=role_name, origin="legacy", s3_key=e["s3_key"],
                    **{k: e["measured"][k] for k in ("width", "height", "bytes", "sha256", "format", "mode")
                       if e["measured"].get(k) is not None},
                    legacy_note=f"made before the records; the owner chose {ans['action']}", made_in=made_in(ctx))
        if ans["action"] == "keep":
            key = records.asset_key(ctx.spec_id, role_name)
            write(ctx, key, records.build("asset", **base, state="approved", legacy={**legacy, "decision": decision},
                                          approved_at=records.now_iso(),
                                          approval={"message_id": ans.get("message_id"), "label": ans["label"]}))
            approved[role_name] = key
            kept.append(role_name)
        elif ans["action"] == "upscale":
            source = next_candidate(ctx, role_name, records.build("asset", **base, state="candidate",
                                                                  legacy={**legacy, "decision": decision}))
            try:
                path = storage.download(e["s3_key"], scratch("legacy-upscale"))
                fitted, method = fit_file(path, rl.target)
                m = measured_record(fitted, "image")
                fails = check_role(rl, m) + ([] if method.get("passes") else ["the engine did not run (Lanczos only)"])
            except Refusal as err:
                fails, method, m, fitted = [f"{err.code}: {err}"], None, None, None
            if fails:
                failed[role_name] = "; ".join(fails)
                continue
            method["offer"] = ans["offer"]
            key_s3 = storage.upload(fitted, name=f"{role_name}-{m['width']}x{m['height']}.png")
            key = records.asset_key(ctx.spec_id, role_name)
            write(ctx, key, records.build("asset", role=role_name, origin="upscaled", state="approved",
                                          made_in=made_in(ctx), source_asset=source, method=method, s3_key=key_s3,
                                          **m, approved_at=records.now_iso(), libraries=libraries(),
                                          approval={"message_id": ans.get("message_id"), "label": ans["label"]}))
            approved[role_name] = key
            upscaled[role_name] = key
        else:
            regen.append(role_name)
    now = records.now_iso()
    for role_name in [*kept, *upscaled, *regen]:
        rec["roles"][role_name] = {**rec["roles"][role_name], "done_at": now}
    if failed:
        rec["upscale_failed"] = {**(rec.get("upscale_failed") or {}),
                                 **{r: {"sha256": view["entries"][r]["measured"]["sha256"], "reason": why}
                                    for r, why in failed.items()}}
        for r in failed:
            rec["roles"].pop(r, None)
    write(ctx, f"legacy-covers:{ctx.spec_id}", records.build("legacy-covers", **rec),
          replace={"_updated_at": entry.get("updatedAt")} if entry else None)
    stage = CHAIN_STAGE[regen[0]] if regen else ("finalize" if not failed else None)
    merge_progress(ctx, approved=approved, stage=stage)
    return {"kept": kept, "upscaled": upscaled, "regenerate": regen, "upscale_failed": failed, "stage": stage,
            "next": ("the failed covers are offered again, Regenerate only" if failed else
                     "re-make the square with text from the clean square (`overlay`)" if "cover-1x1-clean" in kept
                     else None)}


def legacy_gate(ctx: RunContext, role_name: str) -> None:
    """A cover with an old file is generated only after the owner's Regenerate for it was carried out."""
    view = ensure_adopted(ctx)
    entry = memory.get(ctx, f"progress:{ctx.spec_id}:covers")
    rows = [r for r in ((entry or {}).get("data") or {}).get("legacy_report") or [] if r.get("role") == role_name]
    if view is None and not rows:
        return
    if not rows or rows[0].get("status") == "adopted":
        return
    rec, _ = legacy_record(ctx)
    ans = (rec.get("roles") or {}).get(role_name) or {}
    if ans.get("action") == "regenerate" and ans.get("done_at"):
        st = legacy_status(ctx)
        if st and role_name in st["decided"]:
            return
    raise Refusal("LEGACY_COVER_UNDECIDED", f"{role_name} has a cover from before the records: it is generated only "
                  "after the owner chose Regenerate for it and `cmr.py legacy-covers apply` carried it out")


# ── run artifacts and their provenance ────────────────────────────────────────────────────────────

def provenance_rows(ctx: RunContext, items: list[tuple[str, str | None]], this_run: dict[str, Any],
                    files: dict[str, Path] | None = None) -> list[dict[str, Any]]:
    def read(key: str) -> dict[str, Any] | None:
        try:
            return read_asset(ctx, key)
        except Refusal:
            return None
    rows = []
    for filename, key in items:
        rec = read_asset(ctx, key) if key else None
        rows.append(provenance.row(filename, key, rec, this_run, read))
    return rows


def cmd_artifacts(a: argparse.Namespace) -> dict[str, Any]:
    """The `update-task` file: each asset's file checked against its record, and the two provenance files."""
    ctx = read_context()
    ctx.need("spec_id", "process_id", "project_id")
    out_dir = work_dir() / f"artifacts-{int(time.time() * 1000)}"
    out_dir.mkdir(parents=True)
    created, items = [], []
    for key in a.asset:
        rec = read_asset(ctx, key)
        check_chain(ctx, rec)
        suffix = Path(rec["s3_key"]).suffix or ".bin"
        name = f"{rec['role']}" + (f"-{rec['width']}x{rec['height']}" if rec.get("width") else "") + suffix
        path = storage.download(rec["s3_key"], out_dir / name)
        if measure.sha256(path) != rec["sha256"]:
            raise Refusal("NOT_THE_TOOLS_FILE", f"the stored file of {key} is not the one its record names (its "
                          "sha256 differs); it is not handed over")
        created.append({"localPath": str(path), "filename": name})
        items.append((name, key))
    for f in a.file:
        p = Path(f)
        if not p.is_file():
            raise Refusal("USAGE", f"--file {f} is not a file")
        created.append({"localPath": str(p.resolve()), "filename": p.name})
        items.append((p.name, None))
    this_run = made_in(ctx)
    rows = provenance_rows(ctx, items, this_run)
    (out_dir / "provenance.json").write_text(provenance.render_json(rows, this_run), encoding="utf-8")
    (out_dir / "provenance.md").write_text(provenance.render_md(rows), encoding="utf-8")
    created += [{"localPath": str(out_dir / "provenance.md"), "filename": "provenance.md"},
                {"localPath": str(out_dir / "provenance.json"), "filename": "provenance.json"}]
    doc: dict[str, Any] = {"created_files": created}
    if a.summary_file:
        # The summary is the step's own, in the format its design prescribes: passed through unchanged.
        doc["summary"] = Path(a.summary_file).read_text(encoding="utf-8")
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"out": a.out, "files": [c["filename"] for c in created], "rows": rows}


def cmd_verify_artifacts(a: argparse.Namespace) -> dict[str, Any]:
    """Rebuild both provenance files from the records and compare them byte for byte."""
    ctx = read_context()
    doc = read_json_file(a.file, "the artifacts file")
    files = {f.get("filename"): Path(f.get("localPath") or "") for f in doc.get("created_files") or []}
    for name in ("provenance.json", "provenance.md"):
        if name not in files or not files[name].is_file():
            raise Refusal("PROVENANCE_DIFFERS", f"{name} is not attached")
    try:
        stored = json.loads(files["provenance.json"].read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        raise Refusal("PROVENANCE_DIFFERS", "provenance.json is not JSON") from None
    # "This run" is the run checking the files, never what the file says of itself.
    this_run = made_in(ctx)
    if stored.get("this_run") != this_run:
        raise Refusal("PROVENANCE_DIFFERS", f"provenance.json was made in {stored.get('this_run')}, not in this run "
                      f"{this_run}: build the artifacts again in this run")
    others = [n for n in files if n not in ("provenance.json", "provenance.md")]
    listed = [r.get("file") for r in stored.get("rows") or []]
    if sorted(listed) != sorted(others):
        raise Refusal("PROVENANCE_DIFFERS", f"the rows name {sorted(listed)}, the files are {sorted(others)}")
    items = [(r["file"], r.get("asset")) for r in stored.get("rows") or []]
    rows = provenance_rows(ctx, items, this_run)
    for r in rows:
        if r.get("sha256") and measure.sha256(files[r["file"]]) != r["sha256"]:
            raise Refusal("PROVENANCE_DIFFERS", f"{r['file']} is not the file its record names")
    if files["provenance.json"].read_text(encoding="utf-8") != provenance.render_json(rows, this_run):
        raise Refusal("PROVENANCE_DIFFERS", "provenance.json is not what the records give")
    if files["provenance.md"].read_text(encoding="utf-8") != provenance.render_md(rows):
        raise Refusal("PROVENANCE_DIFFERS", "provenance.md is not what the records give")
    return {"verified": True, "rows": len(rows)}


# ── entry ──────────────────────────────────────────────────────────────────────────────────────────

class Parser(argparse.ArgumentParser):
    """A usage error is a refusal document like any other, not argparse's text and exit 2."""

    def error(self, message: str):  # type: ignore[override]
        raise Refusal("USAGE", f"{self.prog}: {message}")


def parser() -> argparse.ArgumentParser:
    p = Parser(prog="cmr.py", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("policy"); s.add_argument("--kind", choices=sorted(policy.KEYS), required=True)
    s.add_argument("--offer"); s.set_defaults(fn=cmd_policy)
    s = sub.add_parser("generate-image"); s.add_argument("--role", required=True)
    s.add_argument("--prompt-file", required=True); s.add_argument("--ref", action="append", default=[])
    s.add_argument("--offer"); s.add_argument("--timeout", type=int, default=600)
    s.add_argument("--resubmit", action="store_true"); s.set_defaults(fn=cmd_generate_image)
    s = sub.add_parser("generate-video"); s.add_argument("--scene", required=True)
    s.add_argument("--prompt-file", required=True); s.add_argument("--offer")
    s.add_argument("--timeout", type=int, default=900)
    s.add_argument("--resubmit", action="store_true"); s.set_defaults(fn=cmd_generate_video)
    s = sub.add_parser("generate-music"); s.add_argument("--input-file", required=True); s.add_argument("--offer")
    s.add_argument("--timeout", type=int, default=900); s.add_argument("--resubmit", action="store_true")
    s.set_defaults(fn=cmd_generate_music)
    s = sub.add_parser("lyrics-timestamps"); s.add_argument("--asset", required=True)
    s.add_argument("--out", required=True); s.set_defaults(fn=cmd_lyrics_timestamps)
    s = sub.add_parser("measure"); s.add_argument("target"); s.set_defaults(fn=cmd_measure)
    s = sub.add_parser("check"); s.add_argument("target"); s.add_argument("--role"); s.add_argument("--dest")
    s.set_defaults(fn=cmd_check)
    s = sub.add_parser("offer"); s.add_argument("--subject", action="append", default=[])
    s.add_argument("--dest"); s.add_argument("--policy", choices=sorted(policy.KEYS))
    s.add_argument("--choices"); s.add_argument("--text"); s.add_argument("--legacy-covers", action="store_true")
    s.set_defaults(fn=cmd_offer)
    s = sub.add_parser("await"); s.add_argument("--offer", required=True)
    s.add_argument("--per-subject", action="store_true")
    s.add_argument("--timeout", type=int, default=600); s.set_defaults(fn=cmd_await)
    s = sub.add_parser("fit"); g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--asset"); g.add_argument("--file"); s.add_argument("--role"); s.add_argument("--dest")
    s.set_defaults(fn=cmd_fit)
    s = sub.add_parser("upscale"); s.add_argument("--offer", required=True); s.set_defaults(fn=cmd_upscale)
    s = sub.add_parser("overlay"); s.add_argument("--asset", required=True); s.add_argument("--preview", action="store_true")
    g = s.add_mutually_exclusive_group(required=True); g.add_argument("--text-env"); g.add_argument("--text-file")
    s.set_defaults(fn=cmd_overlay)
    s = sub.add_parser("record"); s.add_argument("what", choices=["approve", "progress", "rendered"])
    s.add_argument("--asset"); s.add_argument("--s3-key"); s.add_argument("--offer"); s.add_argument("--replace-offer")
    s.add_argument("--role"); s.add_argument("--file"); s.add_argument("--source", action="append", default=[])
    s.add_argument("--stage", choices=records.STAGES); s.add_argument("--data-file"); s.set_defaults(fn=cmd_record)
    s = sub.add_parser("stage"); s.add_argument("--dest", required=True); s.add_argument("--asset", required=True)
    s.add_argument("--out", required=True); s.set_defaults(fn=cmd_stage)
    s = sub.add_parser("adopt"); s.add_argument("--dry-run", action="store_true"); s.set_defaults(fn=cmd_adopt)
    s = sub.add_parser("legacy-covers"); s.add_argument("action", choices=["status", "apply"])
    s.set_defaults(fn=cmd_legacy_covers)
    s = sub.add_parser("exposure"); s.add_argument("--fresh-for", choices=sorted(exposure.ACTS))
    s.set_defaults(fn=cmd_exposure)
    s = sub.add_parser("scan"); s.add_argument("part", choices=["begin", "end", "publications", "distrokid", "links"])
    s.add_argument("--dry-run", action="store_true"); s.add_argument("--answers")
    s.add_argument("--offer"); s.add_argument("--videos-file")
    s.add_argument("--wait", type=float, default=300); s.add_argument("--poll", type=float, default=5)
    s.add_argument("--profile-template-id")
    s.add_argument("--publications-file"); s.add_argument("--records-py"); s.add_argument("--failed", metavar="REASON")
    s.add_argument("--list-file", action="append", default=[]); s.add_argument("--release-file")
    s.add_argument("--reissue-of", metavar="OLD_SONG"); s.add_argument("--not-a-reissue", action="store_true")
    s.add_argument("--reissue-set", metavar="release:<SPEC>")
    s.set_defaults(fn=cmd_scan)
    s = sub.add_parser("ensure-release"); s.set_defaults(fn=cmd_ensure_release)
    s = sub.add_parser("distrokid-page"); s.add_argument("--kind", choices=["list", "release"], required=True)
    s.add_argument("--file", action="append", required=True); s.add_argument("--artist", required=True)
    s.add_argument("--today"); s.set_defaults(fn=cmd_distrokid_page)
    s = sub.add_parser("match-distrokid"); s.add_argument("--list-file", action="append", required=True)
    s.add_argument("--title", required=True); s.add_argument("--artist", required=True)
    s.set_defaults(fn=cmd_match_distrokid)
    s = sub.add_parser("artifacts"); s.add_argument("--asset", action="append", default=[])
    s.add_argument("--file", action="append", default=[]); s.add_argument("--summary-file")
    s.add_argument("--out", required=True); s.set_defaults(fn=cmd_artifacts)
    s = sub.add_parser("verify-artifacts"); s.add_argument("file"); s.set_defaults(fn=cmd_verify_artifacts)
    s = sub.add_parser("get"); s.add_argument("key"); s.set_defaults(fn=cmd_get)
    s = sub.add_parser("query"); s.add_argument("prefix"); s.set_defaults(fn=cmd_query)
    s = sub.add_parser("validate"); s.add_argument("key"); s.set_defaults(fn=cmd_get)
    s = sub.add_parser("schema"); s.set_defaults(fn=cmd_schema)
    s = sub.add_parser("audit-memory"); s.set_defaults(fn=cmd_audit_memory)
    s = sub.add_parser("audit-recipe"); s.add_argument("files", nargs="+"); s.set_defaults(fn=cmd_audit_recipe)
    return p


def main(argv: list[str] | None = None) -> Any:
    args = parser().parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(run(main))
