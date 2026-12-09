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
import json
import os
import re
import secrets
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lib"))

from release_media import chat, engines, measure, memory, policy, providers, records, storage  # noqa: E402
from release_media.common import EXIT_SHORT, Refusal, note, run  # noqa: E402
from release_media.context import RunContext, read_context  # noqa: E402
from release_media.destinations import DESTINATIONS, destination, failures  # noqa: E402
from release_media.roles import (  # noqa: E402
    CLIPS, MIN_SONG_SECONDS, ROLES, Role, ratio_off, role, role_of_filename,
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
        refuse_unadopted(ctx)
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
        "asset", role=rl.name, origin="generated", state="candidate", **policy_fields(resolved),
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


def refuse_unadopted(ctx: RunContext) -> None:
    if memory.query(ctx, f"asset:{ctx.spec_id}:cover-", limit=1):
        return
    data = memory_platform_artifacts(ctx)
    for inst in data:
        if inst.get("specId") != ctx.spec_id:
            continue
        if any(role_of_filename(x.get("filename") or "") for x in inst.get("artifacts") or []):
            raise Refusal("COVERS_NOT_ADOPTED", "this release has cover files from before the records; the "
                          "owner runs `cmr.py adopt` first")


def memory_platform_artifacts(ctx: RunContext) -> list[dict[str, Any]]:
    from release_media.proc import platform
    data = platform(["list-step-artifacts", "--spec-template-id", ctx.process_id, "--project-id",
                     ctx.project_id, "--step-name", COVER_STEP])
    return (data or {}).get("instances", []) if isinstance(data, dict) else []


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
    rec = records.build("asset", role=rl.name, origin="generated", state="candidate", **policy_fields(resolved),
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
        rec = records.build("asset", role=rl.name, origin="generated", state="candidate", **policy_fields(resolved),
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
    fails = floor_failures(rl, m)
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
    return f"{p['credits']:g} credits/{p.get('unit') or 'generation'}" + (" + references" if p.get("note") else "")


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
        rec = records.build("asset", role=rl.name, origin=origin, state="candidate", source_asset=src["_key"],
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
    src = read_asset(ctx, offer["subject"])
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
                        state="approved", source_asset=source, method=method, s3_key=key_s3, **m,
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
    src = read_asset(ctx, a.asset)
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
    rec = records.build("asset", role="cover-1x1-text", origin="overlaid", state="approved",
                        source_asset=src["_key"], s3_key=key_s3, **m, overlay_text=text,
                        approved_at=records.now_iso(), approval={"derived_from": src["_key"]},
                        libraries=libraries())
    key = records.asset_key(ctx.spec_id, "cover-1x1-text")
    existing = memory.get(ctx, key)
    write(ctx, key, rec, replace={"_updated_at": existing.get("updatedAt")} if existing else None)
    mark_approved(ctx, "cover-1x1-text", key)
    return {"asset": key, "measured": m, "s3_key": key_s3, "local_file": str(out)}


def mark_approved(ctx: RunContext, role_name: str, key: str) -> None:
    if role_name not in COVER_ROLES and not role_name.startswith("scene-"):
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
    rec = records.build("asset", role=rl.name, origin="rendered", state="approved", source_asset=a.source[0],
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
    rec = read_asset(ctx, a.asset)
    if rec.get("origin") == "legacy" and rec.get("below_floor"):
        raise Refusal("LEGACY_BELOW_FLOOR", f"{a.asset} was adopted below its floor; it is upscaled before any "
                      "hand-off", EXIT_SHORT, offer_hint=d.remedy)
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
    ctx = read_context()
    ctx.need("spec_id", "process_id", "project_id")
    need_pillow()
    if memory.query(ctx, f"asset:{ctx.spec_id}:", limit=1):
        raise Refusal("ALREADY_ADOPTED", "this release has asset records already")
    found: dict[str, dict[str, Any]] = {}
    for inst in memory_platform_artifacts(ctx):
        if inst.get("specId") != ctx.spec_id:
            continue
        for art in inst.get("artifacts") or []:
            r = role_of_filename(art.get("filename") or "")
            if r and art.get("s3Key") and r not in found:
                found[r] = art
    if not found:
        raise Refusal("NOTHING_TO_ADOPT", "the cover step has no cover files for this release")
    adopted = {}
    note_text = f"adopted {records.now_iso()[:10]}; made before the records"
    for r, art in sorted(found.items()):
        path = storage.download(art["s3Key"], scratch(art.get("filename") or r))
        m = measured_record(path, "image")
        rl = ROLES[r]
        rec = records.build("asset", role=r, origin="legacy", state="approved", s3_key=art["s3Key"], **m,
                            below_floor=bool(floor_failures(rl, m)) or None, legacy_note=note_text,
                            approved_at=records.now_iso(), approval={"legacy": True})
        key = records.asset_key(ctx.spec_id, r)
        write(ctx, key, rec)
        adopted[r] = {"asset": key, "width": m["width"], "height": m["height"],
                      "below_floor": rec.get("below_floor", False)}
    pkey = f"progress:{ctx.spec_id}:covers"
    write(ctx, pkey, records.build("progress", stage="done", approved={r: v["asset"] for r, v in adopted.items()}))
    return {"adopted": adopted, "progress": pkey}


def cmd_get(a: argparse.Namespace) -> dict[str, Any]:
    ctx = read_context()
    entry = memory.get(ctx, a.key)
    if entry is None:
        return {"key": a.key, "found": False}
    data, why = records.validated(entry)
    if data is None:
        return {"key": a.key, "found": True, "refused": why}
    return {"key": a.key, "found": True, "data": data, "updatedAt": entry.get("updatedAt")}


def cmd_query(a: argparse.Namespace) -> dict[str, Any]:
    ctx = read_context()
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
    s.add_argument("--choices"); s.add_argument("--text")
    s.set_defaults(fn=cmd_offer)
    s = sub.add_parser("await"); s.add_argument("--offer", required=True)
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
    s = sub.add_parser("adopt"); s.set_defaults(fn=cmd_adopt)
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
