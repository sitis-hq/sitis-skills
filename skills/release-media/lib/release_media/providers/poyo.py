"""The PoYo adapter: every provider specific of release-media lives here, behind `providers.current()`.

The rest of the tool speaks in neutral terms (a catalogue entry's `id`, `title`, `medium`, `schema`;
a price; an image, video or music request; a finished task's file URLs). Another provider is another
module with the same functions, chosen in `providers/__init__.py`; no recipe text names a provider.

It follows PoYo's own skill (PoyoAPI/poyo-devtools `skills/poyo-ai-models`, read at 31c3c39):

- the production Capability Catalog is the source of truth: entries, schemas and prices come from
  `poyo models` / `poyo describe`, never from a table of ours;
- the schema and the price are read before anything is submitted (`describe`, `price`);
- only fields chosen by the step or the owner are submitted: the prompt, the references, the aspect
  ratio, the recipe's clip length and silence, and what the owner's setting text names; no default
  is injected;
- every call is marked `--request-source skill`;
- a paid request is never resubmitted blindly: the task id is kept in the step's task journal the
  moment it exists, a timed-out wait is resumed from it, and a submission whose outcome is unknown
  is refused until someone checks (`--resubmit`);
- the account's credits are checked before a paid submission when the price is known.

What the tool relies on, read from `@poyoapi/cli` 0.1.24's source: `models [--q Q] --service-type
generate`, `describe MODEL`, `submit MODEL --input-file F`, `task get|wait ID`, `account` (GET
/api/user/balance); `--format json`; a failed task exits 5, a timed-out wait 6, an API 402 its own
code. The account's answer shape is not documented; `balance` reads the field named `credits` or
`balance` (or else the one credits figure that is not a used, total or pending one).

Every answer is checked for the fields this adapter reads before it is used (`_item`, `_task`,
`balance`): an answer without one is `PROVIDER_CLI_CHANGED`, naming the CLI's version and the field,
and nothing more is sent. A changed CLI is caught at the first answer it changed, not by a paid
request built from a guess. The version (`poyo --version`) is read before the first call and every
generated asset records it.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Callable

from ..common import EXIT_PROVIDER, Refusal
from ..proc import call

NAME = "poyo"
CREDENTIAL = "POYO_API_KEY"
# What a price is counted in, as the catalogue's billing names it; offers show it, never a unit of their own.
CURRENCY = "credits"
SOURCE = ["--request-source", "skill"]
# The input fields through which a model is told an aspect ratio, in the order they are tried. A
# field is used only when its own schema accepts the ratio (an enum or a pattern).
RATIO_FIELDS = ("aspect_ratio", "size", "ratio")
REFS_FIELDS = ("image_urls", "reference_image_urls", "image_url")
SOUND_FIELDS = ("generate_audio", "audio", "sound")


CHANGED = "PROVIDER_CLI_CHANGED"
_version: str | None | bool = False  # not read yet


def cli_version() -> str | None:
    """The attached CLI's version, as `poyo --version` prints it; None when it prints none."""
    global _version
    if _version is False:
        res = call(["poyo", "--version"], timeout=30)
        m = re.search(r"\d+\.\d+\.\d+[\w.+-]*", res.stdout or "") if res.code == 0 else None
        _version = m.group(0) if m else None
    return _version  # type: ignore[return-value]


def changed(what: str, missing: str, *, sent: str = "nothing was sent", **extra: Any) -> Refusal:
    v = cli_version()
    return Refusal(CHANGED, f"the provider's CLI ({NAME} {v or 'of unknown version'}) answered `{what}` "
                   f"without `{missing}`, which this adapter reads; {sent}. The adapter has to be brought "
                   "up to this CLI version, or the CLI it was written for attached", EXIT_PROVIDER,
                   cli_version=v, missing=f"{what}: {missing}", **extra)


def version() -> str:
    """The CLI and its version, as an asset records it; a CLI without a readable version is not used."""
    v = cli_version()
    if v is None:
        raise changed(f"{NAME} --version", "a version")
    return f"{NAME} {v}"


def _poyo(argv: list[str], timeout: float) -> Any:
    version()
    res = call(["poyo", *argv, "--format", "json", *SOURCE], timeout=timeout)
    if res.code != 0:
        # The answer printed with a failing exit (a failed task's own JSON) is kept: only it tells a
        # failed task from a failed call, which exit 5 alone does not.
        raise Refusal("PROVIDER_ERROR", f"poyo {argv[0]} {argv[1] if len(argv) > 1 else ''} failed "
                      f"(exit {res.code}): {(res.stderr or res.stdout).strip()[:500]}", EXIT_PROVIDER,
                      provider_exit=res.code, provider_answer=res.json())
    doc = res.json()
    if doc is None:
        raise Refusal("PROVIDER_ERROR", f"poyo {argv[0]} printed something that is not JSON", EXIT_PROVIDER)
    return doc


# ── the catalogue ───────────────────────────────────────────────────────────────────────────────

def medium_of(category: str) -> str | None:
    cat = category.lower()
    if "vid" in cat:
        return "video"
    if "img" in cat or "image" in cat:
        return "image"
    if "audio" in cat or "music" in cat:
        return "music"
    return None


def _item(what: str, item: Any, at: str = "") -> dict[str, Any]:
    """A catalogue or describe item with every field this adapter reads, in the shape it reads it."""
    if not isinstance(item, dict):
        raise changed(what, at.rstrip(".") or "an object")
    for k, typ in (("model_id", str), ("category", str), ("input_schema", dict), ("billing", dict)):
        if not isinstance(item.get(k), typ):
            raise changed(what, at + k)
    schema = item["input_schema"]
    if not isinstance(schema.get("properties"), dict):
        raise changed(what, at + "input_schema.properties")
    if "required" in schema and not isinstance(schema["required"], list):
        raise changed(what, at + "input_schema.required")
    for name, prop in schema["properties"].items():
        here = f"{at}input_schema.properties.{name}"
        if not isinstance(prop, dict):
            raise changed(what, here)
        if "enum" in prop and not isinstance(prop["enum"], list):
            raise changed(what, here + ".enum")
    bill = item["billing"]
    if not isinstance(bill.get("type"), str):
        raise changed(what, at + "billing.type")
    if bill["type"] == "fixed" and not isinstance(bill.get("credits"), (int, float)):
        raise changed(what, at + "billing.credits")
    return item


def entry(item: dict[str, Any]) -> dict[str, Any]:
    """A catalogue item in the tool's neutral terms; `raw` stays for this adapter's own reading."""
    return {"id": item["model_id"], "title": str(item.get("title") or ""),
            "medium": medium_of(str(item.get("category") or "")), "schema": item.get("input_schema") or {},
            "raw": item}


PAGE = 100
MAX_PAGES = 50


def catalogue(query: str) -> list[dict[str, Any]]:
    """Every catalogue entry the query finds, page by page until an empty page.

    The CLI prints a page's items without its cursor; the API's cursor is, as observed, the base64 of
    the offset, so the next page is asked by the number of entries read. A short page is not the end
    (the API may answer fewer than asked); only an empty one is. A page that repeats an entry already
    read means the cursor is no longer that, and is refused rather than read as the end.
    """
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for _ in range(MAX_PAGES):
        argv = ["models", "--service-type", "generate", "--q", query, "--limit", str(PAGE)]
        if out:
            argv += ["--cursor", base64.b64encode(str(len(out)).encode()).decode()]
        doc = _poyo(argv, timeout=120)
        items = doc if isinstance(doc, list) else doc.get("items") if isinstance(doc, dict) else None
        if not isinstance(items, list):
            raise changed("models", "items")
        if not items:
            return out
        entries = [entry(_item("models", m, f"[{len(out) + i}].")) for i, m in enumerate(items)]
        if any(e["id"] in seen for e in entries):
            raise changed("models --cursor", "a next page (a page repeated the previous one)")
        seen.update(e["id"] for e in entries)
        out += entries
    raise changed("models", f"an end of the catalogue within {MAX_PAGES * PAGE} entries")


def describe(model: str) -> dict[str, Any]:
    doc = _item(f"describe {model}", _poyo(["describe", model], timeout=120))
    if doc["model_id"] != model:
        raise Refusal("PROVIDER_ERROR", f"poyo describe {model} did not describe that model", EXIT_PROVIDER)
    return entry(doc)


def properties(e: dict[str, Any]) -> dict[str, Any]:
    return (e.get("schema") or {}).get("properties") or {}


def price(e: dict[str, Any], options: dict[str, Any] | None = None) -> dict[str, Any]:
    """Credits for one generation with `options` — the request's own fields, the model's defaults for the rest.

    Read from the catalogue's billing: a fixed price; a table indexed by fields (`price_table[resolution]`,
    or a `<field>_credits` table without a formula); a multiplier field (`duration * …`); and a charge per
    reference (`+ len(image_urls) * input_image_credits`). Anything else is "not stated".
    """
    bill = (e.get("raw") or {}).get("billing") or {}
    unit = bill.get("unit")
    if isinstance(bill.get("credits"), (int, float)):
        return {"credits": bill["credits"], "unit": unit}
    props, opts = properties(e), options or {}

    def val(field: str) -> Any:
        name = field if field in props or field in opts else re.sub(r"^(?:billing|billable)_", "", field)
        return opts.get(name, (props.get(name) or {}).get("default"))

    def pick(table: Any, keys: list[str]) -> Any:
        for name in keys:
            v = val(name)
            if not isinstance(table, dict) or v is None:
                return None
            table = next((x for k, x in table.items() if str(k).lower() == str(v).lower()), None)
        return table

    formula = str(bill.get("formula") or "")
    total: Any = None
    m = re.match(r"^\s*(?:(\w+)\s*\*\s*)?(\w+)((?:\[\w+\])+)", formula)
    if m:
        total = pick(bill.get(m.group(2)), re.findall(r"\[(\w+)\]", m.group(3)))
        if isinstance(total, (int, float)) and m.group(1):
            n = val(m.group(1))
            total = total * n if isinstance(n, (int, float)) and not isinstance(n, bool) else None
    elif not formula:
        table = next(((k[:-len("_credits")], v) for k, v in bill.items()
                      if k.endswith("_credits") and isinstance(v, dict) and k[:-len("_credits")] in props), None)
        if table:
            total = pick(table[1], [table[0]])
    if isinstance(total, (int, float)):
        for field, per in re.findall(r"\+\s*len\((\w+)\)\s*\*\s*(\w+)", formula):
            refs = val(field)
            n = len(refs) if isinstance(refs, list) else (1 if refs else 0)
            if n and not isinstance(bill.get(per), (int, float)):
                total = None
                break
            total += n * (bill.get(per) or 0)
    if isinstance(total, (int, float)):
        return {"credits": round(total, 4), "unit": unit}
    return {"credits": None, "unit": unit, "note": "the catalogue states no price for this request"
            + (f" ({formula})" if formula else "")}


# ── requests: the step's choices in this provider's fields ─────────────────────────────────────

def _accepts(schema: dict[str, Any], value: str) -> bool:
    if isinstance(schema.get("enum"), list):
        return value in schema["enum"]
    pattern = schema.get("pattern")
    if isinstance(pattern, str):
        try:
            return re.fullmatch(pattern, value) is not None
        except re.error:
            return False
    return False


def _ratio(e: dict[str, Any], ratio: str | None, payload: dict[str, Any]) -> None:
    props = properties(e)
    for name in RATIO_FIELDS:
        if ratio and name in props and name not in payload and _accepts(props[name], ratio):
            payload[name] = ratio
            return


def _refs(e: dict[str, Any], urls: list[str], payload: dict[str, Any], why: str) -> None:
    if not urls:
        return
    props = properties(e)
    name = next((n for n in REFS_FIELDS if n in props), None)
    if name is None:
        raise Refusal("REFS_UNSUPPORTED", f"{e['id']} takes no {why}; the owner's setting decides the model, so "
                      "the step goes on without them or stops")
    payload[name] = urls if props[name].get("type") == "array" else urls[0]


def image_request(e: dict[str, Any], prompt: str, ratio: str | None, refs: list[str],
                  chosen: dict[str, Any]) -> dict[str, Any]:
    payload = {"prompt": prompt, **chosen}
    _ratio(e, ratio, payload)
    _refs(e, refs, payload, "reference images")
    return payload


def video_request(e: dict[str, Any], prompt: str, ratio: str | None, image_url: str, seconds: int,
                  chosen: dict[str, Any]) -> dict[str, Any]:
    props = properties(e)
    payload = {"prompt": prompt, **chosen}
    _ratio(e, ratio, payload)
    if seconds in ((props.get("duration") or {}).get("enum") or []):
        payload["duration"] = seconds
    _refs(e, [image_url], payload, "image to animate")
    if "frame" in ((props.get("generation_type") or {}).get("enum") or []):
        payload["generation_type"] = "frame"  # the image is the first frame, not a style reference
    for sound in SOUND_FIELDS:
        if (props.get(sound) or {}).get("type") == "boolean":
            payload[sound] = False
    return payload


MUSIC_FIELDS = {"title": "title", "style": "style", "lyrics": "lyrics", "instrumental": "instrumental",
                "avoid": "negative_tags", "style_strictness": "style_weight",
                "adventurousness": "weirdness_constraint"}


def music_fields(e: dict[str, Any]) -> list[str]:
    """The song's neutral fields this model takes, so a step offers only the knobs it has."""
    props = properties(e)
    return [k for k, f in MUSIC_FIELDS.items() if f in props]


def music_request(e: dict[str, Any], song: dict[str, Any], chosen: dict[str, Any]) -> dict[str, Any]:
    """The step's song (title, style, lyrics, instrumental, avoid) in the model's own fields."""
    unknown = set(song) - set(MUSIC_FIELDS)
    if unknown:
        raise Refusal("INPUT_INVALID", f"a song is described by {', '.join(MUSIC_FIELDS)}; not by "
                      f"{', '.join(sorted(unknown))}")
    props = properties(e)
    payload: dict[str, Any] = {MUSIC_FIELDS[k]: v for k, v in song.items() if v not in (None, "")}
    missing = [k for k in payload if k not in props]
    if missing:
        raise Refusal("INPUT_UNSUPPORTED", f"{e['id']} takes no {', '.join(missing)}")
    if song.get("lyrics") and "instrumental" not in song and "instrumental" in props:
        payload["instrumental"] = False  # words to sing are a song with vocals, whatever the model's default
    if (props.get("custom_mode") or {}).get("type") == "boolean":
        if not song.get("title"):
            raise Refusal("INPUT_INVALID", f"{e['id']} is run in its custom mode (title, style and lyrics "
                          "given), which needs a title; the song file has none")
        payload["custom_mode"] = True  # title, style and lyrics are given: the model's custom mode
    payload.update(chosen)
    return payload


# ── tasks ───────────────────────────────────────────────────────────────────────────────────────

def balance() -> float:
    """The account's credits: its own figure by name, never a used, total or pending one."""
    doc = _poyo(["account"], timeout=60)
    found: list[tuple[int, float]] = []
    stack = [doc]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            for k, v in cur.items():
                if isinstance(v, (int, float)) and not isinstance(v, bool) and re.search(r"credit|balance", k, re.I) \
                        and not re.search(r"used|spent|consumed|total|frozen|pending", k, re.I):
                    # The account's own figure by name first; a used or total figure is never the balance.
                    found.append((0 if k.lower() in ("credits", "balance", "credit_balance") else 1, float(v)))
                stack.append(v)
    if not found:
        raise changed("account", "credits")
    return min(found)[1]


def _journal(work: Path) -> Path:
    return work / "provider-tasks.json"


def _load(work: Path) -> dict[str, Any]:
    p = _journal(work)
    return json.loads(p.read_text()) if p.exists() else {}


def _save(work: Path, data: dict[str, Any]) -> None:
    tmp = _journal(work).with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    tmp.replace(_journal(work))


def _request(model: str, payload: dict[str, Any], tag: str | None = None) -> str:
    """The request's identity; a presigned URL counts without its signature, which changes per call.

    `tag` is what authorised it (a Redo press): the same request under another press is another request.
    """
    def stable(v: Any) -> Any:
        if isinstance(v, str) and v.startswith("https://"):
            return v.split("?", 1)[0]
        if isinstance(v, list):
            return [stable(x) for x in v]
        if isinstance(v, dict):
            return {k: stable(x) for k, x in v.items()}
        return v
    parts = [model, stable(payload)] + ([tag] if tag else [])
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:16]


# The journal holds unfinished work only. States: `submitting` (sent, no task id yet: the outcome is
# unknown), `submitted` (a task id, not finished or not read), `done` (finished, its outputs not yet
# recorded by the tool), `recorded` and `failed` (finished with a known outcome). Only the first three
# are resumed; an identical request after `recorded` or `failed` is a new submission, so a Redo with the
# same prompt is a new generation, not the old file again.
RESUMED = ("submitting", "submitted", "done")


def unfinished(model: str, payload: dict[str, Any], work: Path, tag: str | None = None) -> dict[str, Any] | None:
    """This exact request's journal entry while it is unfinished work (it is resumed), else None."""
    known = _load(work).get(_request(model, payload, tag)) or {}
    return known if known.get("state") in RESUMED else None


def _finish(model: str, payload: dict[str, Any], work: Path, tag: str | None, state: str, **extra: Any) -> None:
    journal = _load(work)
    request = _request(model, payload, tag)
    journal[request] = {**(journal.get(request) or {}), "model": model, "state": state, **extra}
    _save(work, journal)


def recorded(model: str, payload: dict[str, Any], work: Path, assets: list[str], tag: str | None = None) -> None:
    """The request's outputs are recorded: the same request again is a new generation."""
    _finish(model, payload, work, tag, "recorded", assets=assets)


def failed(model: str, payload: dict[str, Any], work: Path, why: str, tag: str | None = None) -> None:
    """The request finished with outputs the tool refuses (a short song): a known outcome, made again if asked."""
    _finish(model, payload, work, tag, "failed", why=why)


# The CLI's exit code is its only structured answer to a failed call (`exitCodeFor` in @poyoapi/cli: the
# message is free text): 3 is 401/403, 4 is 402, 7 is 429, each a request the API refused, so no task
# exists. 5 is every other API status, a 400 and a 502 alike, and 2 a failure outside the API (a
# dropped connection among them): both may have created a task, so they stay uncertain.
CERTAIN_REFUSALS = (3, 4, 7)


def _certain_refusal(e: Refusal) -> bool:
    """A submit the provider refused outright (its key, its credits, its rate): no task exists."""
    return e.extra.get("provider_exit") in CERTAIN_REFUSALS


def submit_and_wait(model: str, payload: dict[str, Any], timeout_s: int, work: Path, *,
                    cost: dict[str, Any] | None = None, resubmit: bool = False, tag: str | None = None,
                    on_submitted: Callable[[str], None] | None = None) -> dict[str, Any]:
    """The finished task of this request: resumed from the journal while it is unfinished.

    `on_submitted` runs once a new submission has its task id (a Redo press is spent there, not before);
    `tag` names what authorised the request and is kept in its entry.
    """
    request = _request(model, payload, tag)
    journal = _load(work)
    known = journal.get(request) or {}
    task_id = known.get("task_id") if known.get("state") in RESUMED else None
    if not task_id:
        if known.get("state") == "submitting" and not resubmit:
            raise Refusal("SUBMIT_UNCERTAIN", f"an earlier submission of this request to {model} ended without a "
                          "task id; it may have been created and paid. Check the provider's task history, then "
                          "run again with --resubmit only if no task exists", EXIT_PROVIDER, request=request)
        credits = (cost or {}).get("credits")
        if isinstance(credits, (int, float)):
            have = balance()
            if have < credits:
                raise Refusal("CREDITS_LOW", f"{model} costs {credits} credits and the account has {have}",
                              EXIT_PROVIDER, credits=have, price=credits)
        journal[request] = {"model": model, "state": "submitting", **({"tag": tag} if tag else {})}
        _save(work, journal)
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)
            path = fh.name
        try:
            task = _poyo(["submit", model, "--input-file", path], timeout=180)
        except Refusal as e:
            if _certain_refusal(e):
                journal.pop(request, None)
                _save(work, journal)
            raise
        finally:
            os.unlink(path)
        task_id = task.get("task_id") if isinstance(task, dict) else None
        if not isinstance(task_id, str) or not task_id:
            # The journal keeps `submitting`: the request may exist and be paid, so it is not sent again blindly.
            raise changed(f"submit {model}", "task_id", sent="the request was sent and may have been paid; check "
                          "the provider's task history before running it again with --resubmit", request=request)
        journal[request] = {"model": model, "state": "submitted", "task_id": task_id, **({"tag": tag} if tag else {})}
        _save(work, journal)
        if on_submitted is not None:
            on_submitted(task_id)
    try:
        done = _poyo(["task", "wait", task_id, "--timeout", str(timeout_s)], timeout=timeout_s + 60)
    except Refusal as e:
        e.extra.update(provider_task_id=task_id)
        answer = e.extra.get("provider_answer")
        if isinstance(answer, dict) and answer.get("status") == "failed":
            # Only the task's own answer says it failed; any other error leaves it to be resumed.
            journal[request] = {**(journal.get(request) or {"model": model}), "state": "failed", "task_id": task_id}
            _save(work, journal)
            e.extra.update(task_failed=True)
            e.args = (f"task {task_id} of {model} failed: {answer.get('error_message') or ''}",)
        elif e.extra.get("provider_exit") == 6 or e.code == "TOOL_TIMEOUT":
            e.code = "PROVIDER_TIMEOUT"
            e.exit_code = EXIT_PROVIDER
            e.args = (f"task {task_id} of {model} is not finished; run the same command again to resume it "
                      "(it is not submitted again)",)
        else:
            e.args = (f"{e.args[0] if e.args else ''}; task {task_id} is kept: run the same command again to "
                      "resume it (it is not submitted again)",)
        raise
    # A task of another shape keeps its journal entry `submitted`: the next run resumes it, never resubmits.
    resumable = f"task {task_id} is kept and is resumed by the next run, not submitted again"
    if not isinstance(done, dict) or not isinstance(done.get("status"), str):
        raise changed(f"task wait {task_id}", "status", sent=resumable, provider_task_id=task_id)
    if done["status"] == "succeeded" and not (isinstance(done.get("files"), list)
                                              and all(isinstance(f, dict) for f in done["files"])):
        raise changed(f"task wait {task_id}", "files", sent=resumable, provider_task_id=task_id)
    if done["status"] != "succeeded":
        if done["status"] == "failed":
            journal[request] = {**(journal.get(request) or {"model": model}), "state": "failed", "task_id": task_id}
            _save(work, journal)
        raise Refusal("PROVIDER_ERROR", f"task {task_id} of {model} ended {done['status']}: "
                      f"{done.get('error_message') or ''}", EXIT_PROVIDER, provider_task_id=task_id,
                      task_failed=done["status"] == "failed")
    journal[request] = {**(journal.get(request) or {"model": model}), "state": "done", "task_id": task_id}
    _save(work, journal)
    return done


LYRICS_MODEL = "get-timestamped-lyrics"


def lyric_timestamps(made: dict[str, Any], work: Path, attempts: int = 3) -> dict[str, Any]:
    """The word-level alignment of one generated song, as the provider returns it.

    Keyed by the song's own task id and audio id, which its asset record keeps. Kept verbatim: the
    video tool reads exactly this shape. A failed alignment is a known outcome, retried a few times.
    """
    if not made.get("provider_task_id") or not made.get("audio_id"):
        raise Refusal("NOT_A_GENERATED_SONG", "only a song the tool generated has the ids its timestamps need")
    e = describe(LYRICS_MODEL)
    payload = {"task_id": made["provider_task_id"], "audio_id": made["audio_id"]}
    last: Refusal | None = None
    for _ in range(attempts):
        try:
            done = submit_and_wait(LYRICS_MODEL, payload, 300, work, cost=price(e))
        except Refusal as err:
            if not err.extra.get("task_failed"):  # only a task that failed is a known outcome to retry
                raise
            last = err
            continue
        files = done["files"]
        if not files or not isinstance(files[0].get("timestampe_lyrics"), dict):
            raise changed(f"task wait {done['task_id'] if isinstance(done.get('task_id'), str) else '?'}",
                          "files[0].timestampe_lyrics", sent="the alignment was paid and its task is kept")
        found = files[0]["timestampe_lyrics"]
        if found.get("aligned_words"):
            recorded(LYRICS_MODEL, payload, work, [])
            return found
        # An alignment without words is a known outcome, like a failed one: asked again, not resumed.
        failed(LYRICS_MODEL, payload, work, "no aligned words")
        last = Refusal("TIMESTAMPS_EMPTY", f"task {done.get('task_id')} returned no aligned words", EXIT_PROVIDER)
    assert last is not None
    raise last


def task_id(task: dict[str, Any]) -> str | None:
    return task.get("task_id")


def result_files(task: dict[str, Any]) -> list[dict[str, Any]]:
    """Each output: its URL, and the provider's id for a song (`audio_id`), which later steps quote."""
    out = []
    for i, f in enumerate(task.get("files") or []):
        url = f.get("audio_url") or f.get("file_url") or f.get("url")
        if not isinstance(url, str):
            raise changed(f"task wait {task.get('task_id')}", f"files[{i}].file_url",
                          sent="the result was paid and its task is kept")
        out.append({"url": url, **({"audio_id": f["audio_id"]} if f.get("audio_id") else {})})
    return out


def search_word(text: str) -> str:
    """The catalogue query for a setting's words: its first model word."""
    from ..policy import FILLER, NEWEST, split_option, words
    model_words = split_option(text)[0]
    return next((w for w in words(model_words) if w.isalpha() and w not in NEWEST and w not in FILLER), "")
