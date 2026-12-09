"""The generation model: the owner's locked project setting, in his own words, matched to the provider's catalogue.

The setting is free text: "GPT Image latest", "nano banana", "veo fast", "generate music V6". Before
anything is generated, the tool reads the catalogue through the provider adapter (providers/) and
matches the setting's words against each model's id and title (`match`):

- the setting's name words must begin the model's id or title, word by word, with version numbers
  and punctuation not counted ("gpt image" begins `gpt-image-2.6-flare`, not `gpt-4o-image`;
  "nano-banana" and "nano banana" are the same words); a number in the setting must be in the model;
- "latest" (or no version at all) means the newest version — the number that follows the setting's
  words — among the models that match; among those, one with no words beyond the setting's is
  preferred, and when there is none the owner chooses among them;
- no version means the newest, even when one model's id is exactly the setting's words; but a text
  equal, word for word, to one model's id or title is that model before any word in it is read as a
  resolution (`kling-3.0/4K`);
- a model that requires an input this step never gives, or an `edit` model unless the words say
  edit, is not a candidate;
- a model that takes its own version from a list and has no default (`generate-music`'s `mv`) is a
  candidate once per version; a word equal to a model id or a version narrows to it;
- a resolution word ("1080p", "4k", "2K") is set apart from the model's words; it names a value of
  whichever option of the model's own schema lists it (`resolution`, `size`, … — no
  table per model). Without one, the model's defaults apply. When no option lists it, the owner
  chooses among the model's resolution values or "default", each with its price;
- exactly one candidate: it is used. Several: the tool does not pick; the owner chooses with one
  button per candidate (`cmr.py offer --policy KIND`), each with its price per generation when the
  catalogue states it, and his choice is recorded for this release with the setting text it
  resolved, so the same text is not asked again. None: the closest catalogue entries are listed.

THE CHECK. A generated asset records the setting text and the model id it resolved to, at render
time. Approval and hand-off compare the text recorded on the asset with the current setting text,
exactly. Nothing is ever re-resolved against a later catalogue.

WHERE THE TEXT COMES FROM. The stored setting, read through the platform's run verb
`ai-integration get-project-config` with the run's own token, not from the process environment. The
setting must be locked against agents (`POLICY_NOT_LOCKED` otherwise), since a run may write an
unlocked config itself. This guards against a forgotten, inherited or per-command value: the verb's
binary and the worker's address are the run's own (proc.py). It does not stop an agent that sets out
to bypass it, with a launcher of its own or the service-role key agents still hold (board issue #176).

A REMEMBERED CHOICE (`policy:<spec>:<kind>`) is memory, which a run can write; it is used only when it
is one of the current text's matches (its option one of the model's values), and the owner's press
that made it is read again from the chat and its label is exactly the button for that model and
version (or value). Otherwise it is ignored and the owner is asked again.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from typing import Any, Callable

from . import providers
from .common import Refusal

KEYS = {"image": "AI_IMAGE_MODEL_POLICY", "music": "AI_MUSIC_MODEL_POLICY", "video": "AI_VIDEO_MODEL_POLICY"}
# The inputs each kind's step gives a model; a model that requires anything else is not a candidate.
INPUTS = {
    "image": {"prompt", "size", "aspect_ratio", "ratio", "image_urls", "reference_image_urls", "image_url"},
    "video": {"prompt", "aspect_ratio", "image_urls", "image_url", "duration", "generation_type"},
    "music": {"prompt", "style", "title", "lyrics", "custom_mode", "instrumental", "negative_tags", "mv",
              "model_version", "version"},
}
VERSION_FIELDS = ("mv", "model_version", "version")
NEWEST = {"latest", "newest", "last"}
RES_WORD = re.compile(r"^\d+(?:\.\d+)?[pk]$", re.I)
FILLER = {"model", "the", "v", "version", "ai", "use"}


@dataclass(frozen=True)
class Candidate:
    model: str
    title: str
    version_field: str | None = None
    version: str | None = None
    rank: tuple[int, ...] = ()
    words: frozenset[str] = frozenset()
    id_words: tuple[str, ...] = ()
    title_words: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        return self.model + (f" {self.version}" if self.version else "")

    def as_dict(self) -> dict[str, Any]:
        return {"model": self.model, **({"version_field": self.version_field, "version": self.version}
                                        if self.version else {})}


@dataclass(frozen=True)
class Resolved:
    kind: str
    key: str
    text: str
    model: str
    version_field: str | None = None
    version: str | None = None
    how: str = "match"              # match | chosen
    option: dict[str, Any] | None = None   # {"field", "value"} passed to the model; None: its defaults

    def as_dict(self) -> dict[str, Any]:
        return {"key": self.key, "text": self.text, "model": self.model,
                **({"version": self.version} if self.version else {}),
                **({"option": self.option} if self.option else {})}

    def payload(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.version_field:
            out[self.version_field] = self.version
        if self.option:
            out[self.option["field"]] = self.option["value"]
        return out


# ── the setting's text ──────────────────────────────────────────────────────────────────────────

_stored: dict[str, tuple[str | None, bool]] = {}


def stored_setting(key: str) -> tuple[str | None, bool]:
    """(value, locked) of the project's stored config `key`, through the platform; cached per call."""
    if key not in _stored:
        from .context import read_context
        from .proc import platform
        ctx = read_context()
        ctx.need("project_id")
        try:
            data = platform(["get-project-config", "--project-id", ctx.project_id, "--key", key])
        except Refusal as e:
            err = e.extra.get("platform_error") or {}
            # Only the worker's own refusals of this read are the setting's; anything else (outside a run,
            # another project, a worker-held key, a bad flag) is passed through as the platform said it.
            if err.get("code") == "WK_CONFIG_READ_SECRET":
                raise Refusal("POLICY_NOT_CONFIG", f"{key} is stored as a secret, not a setting: {err.get('message')}",
                              key=key) from None
            if err.get("code") == "WK_CONFIG_READ_NOT_GIVEN":
                raise Refusal("POLICY_NOT_DECLARED", f"{key} is not declared on this step, so the run may not read "
                              f"it: {err.get('message')}", key=key) from None
            raise
        if not isinstance(data, dict) or data.get("key") != key or "value" not in data \
                or not isinstance(data.get("locked_for_agents"), bool):
            raise Refusal("PLATFORM_CHANGED", f"ai-integration get-project-config answered {key} in another shape")
        _stored[key] = (data["value"], data["locked_for_agents"])
    return _stored[key]


def current_text(kind: str) -> tuple[str, str]:
    """(key, text) of the owner's stored, locked setting for this kind."""
    key = KEYS[kind]
    value, locked = stored_setting(key)
    if not isinstance(value, str) or not value.strip():
        raise Refusal("POLICY_NOT_SET", f"{key} is not set — the owner sets it on the credentials page, locked "
                      "for agents", key=key)
    if not locked:
        raise Refusal("POLICY_NOT_LOCKED", f"{key} is not locked for agents, so a run could change it; the owner "
                      "locks it on the credentials page", key=key)
    return key, value.strip()


# ── matching ────────────────────────────────────────────────────────────────────────────────────

def words(text: str) -> list[str]:
    """Lower-case words and version numbers: "veo3.1-fast" → veo, 3.1, fast; "V4_5" → v, 4.5."""
    text = re.sub(r"(?<=\d)_(?=\d)", ".", text.lower())
    return re.findall(r"[a-z]+|\d+(?:\.\d+)*", text)


def _rank(tokens: list[str]) -> tuple[int, ...]:
    num = next((t for t in tokens if t[0].isdigit()), None)
    return tuple(int(p) for p in num.split(".")) if num else ()


def _own_version(schema: dict[str, Any]) -> tuple[str, list[str]] | None:
    props, required = schema.get("properties") or {}, schema.get("required") or []
    for name in VERSION_FIELDS:
        p = props.get(name) or {}
        enum = p.get("enum")
        if name in required and "default" not in p and isinstance(enum, list) and enum:
            return name, [str(e) for e in enum]
    return None


def candidates_of(kind: str, catalogue: list[dict[str, Any]]) -> list[Candidate]:
    out = []
    for item in catalogue:
        schema = item.get("schema") or {}
        if item.get("medium") != kind or set(schema.get("required") or []) - INPUTS[kind]:
            continue
        model, title = item["id"], item.get("title") or ""
        iw, tw = tuple(words(model)), tuple(words(title))
        base = list(iw + tw)
        own = _own_version(schema)
        if own:
            for v in own[1]:
                vw = words(v)
                out.append(Candidate(model, title, own[0], v, _rank(vw), frozenset(base + vw), iw, tw))
        else:
            out.append(Candidate(model, title, None, None, (), frozenset(base), iw, tw))
    return out


def _has(cand: Candidate, word: str) -> bool:
    if word in cand.words:
        return True
    return word[0].isdigit() and any(w.startswith(word + ".") for w in cand.words if w[0].isdigit())


PUNCT = ".,;:!?()[]{}\"'"


def split_option(text: str) -> tuple[str, str | None]:
    """The model's words, and the resolution word when the text carries one (punctuation around it aside)."""
    parts = [w.strip(PUNCT) for w in text.split() if w.strip(PUNCT)]
    res = [w for w in parts if RES_WORD.match(w)]
    return " ".join(w for w in parts if not RES_WORD.match(w)), (res[-1] if res else None)


def _enums(cap: dict[str, Any]) -> list[tuple[str, list[str]]]:
    props = ((cap.get("schema") or {}).get("properties") or {})
    return [(name, p["enum"]) for name, p in props.items()
            if isinstance(p, dict) and isinstance(p.get("enum"), list) and p["enum"]
            and all(isinstance(e, str) for e in p["enum"])]


def option_for(word: str | None, cap: dict[str, Any]) -> dict[str, Any] | None:
    """The option value the word names in the model's own schema; refused with the choices when none does."""
    if word is None:
        return None
    for name, enum in _enums(cap):
        hit = next((e for e in enum if e.lower() == word.lower()), None)
        if hit is not None:
            return {"field": name, "value": hit}
    price = providers.current().price
    choices = [{"field": name, "value": v, "label": v, "price": price(cap, {name: v})}
               for name, enum in _enums(cap) if any(RES_WORD.match(e) for e in enum) for v in enum]
    choices.append({"field": None, "value": "default", "label": "default", "price": price(cap)})
    raise Refusal("POLICY_OPTION_CHOICE", f"{cap.get('id')} has no option with the value {word!r}; the "
                  "tool does not guess: ask the owner (`cmr.py offer --policy KIND`)", word=word,
                  model=cap.get("id"), choices=choices)


def _names(tokens: tuple[str, ...] | list[str]) -> list[str]:
    return [t for t in tokens if not t[0].isdigit()]


def _begins(asked: list[str], c: Candidate) -> tuple[str, ...] | None:
    """The id's or the title's words when the asked name words begin them (numbers not counted)."""
    for tokens in (c.id_words, c.title_words):
        if tokens and _names(tokens)[:len(asked)] == asked:
            return tokens
    return None


def exact(kind: str, text: str, catalogue: list[dict[str, Any]]) -> list[Candidate]:
    """The models whose id or title is the text, word for word."""
    said = words(text)
    return [c for c in candidates_of(kind, catalogue) if said and (list(c.id_words) == said
                                                                   or list(c.title_words) == said)]


def match(kind: str, text: str, catalogue: list[dict[str, Any]]) -> tuple[list[Candidate], list[str]]:
    """The candidates the text names, and, when none, the closest catalogue entries."""
    pool = candidates_of(kind, catalogue)
    raw = [t.strip(PUNCT).lower() for t in text.split()]
    asked = [w for w in words(text) if w not in NEWEST and w not in FILLER]
    names, numbers = _names(asked), [w for w in asked if w[0].isdigit()]
    found: list[Candidate] = []
    ranked: dict[Candidate, tuple[int, ...]] = {}
    if names:
        for c in pool:
            tokens = _begins(names, c)
            if tokens is None or not all(_has(c, n) for n in numbers):
                continue
            # The version is the first number after the family's first word (`veo3.1-fast` → 3.1,
            # `gpt-image-2.6-flare` → 2.6), or a version enum's own when the model has one.
            ranked[c] = c.rank or _rank(list(tokens[1:]))
            found.append(c)
    if "edit" not in asked:
        found = [c for c in found if "edit" not in words(c.model)]
    found = [c for c in found if c.version and c.version.lower() in raw] or found
    if len(found) > 1 and not numbers and ranked:
        top = max(ranked[c] for c in found)
        found = [c for c in found if ranked[c] == top]
    if len(found) > 1 and ranked:
        # Prefer the plain model over its variants; with no plain one, the owner chooses among them.
        plain = [c for c in found if len(_names(_begins(names, c) or ())) == len(names)]
        found = plain or found
    if found:
        return found, []
    by_name = {c.model: c for c in pool}
    scored = sorted(by_name, key=lambda n: (-sum(_has(by_name[n], w) for w in asked),
                                            -difflib.SequenceMatcher(None, text.lower(), n).ratio(), n))
    return [], scored[:5]


def _valid_option(option: Any, cap: dict[str, Any]) -> bool:
    if not isinstance(option, dict):
        return False
    if option.get("field") is None:
        return True
    return any(name == option["field"] and option.get("value") in enum for name, enum in _enums(cap))


def resolve(kind: str, key: str, text: str, catalogue: Callable[[], list[dict[str, Any]]],
            describe: Callable[[str], dict[str, Any]], remembered: dict[str, Any] | None = None,
            confirm: Callable[[dict[str, Any], str], bool] | None = None) -> Resolved:
    """The model and option for this text: the one match, or the owner's choice among the matches.

    `remembered` is the release's recorded choice for this text; it is used only when it is still one of
    the text's matches and `confirm(record, part)` reads again the owner's press that made it ("model"
    or "option"). Without `confirm` a remembered choice is never used.
    """
    mine = remembered if remembered and remembered.get("text") == text else {}
    items = catalogue()
    # Only a text that would lose a word to the resolution is read as a model's whole name first;
    # otherwise "no version" stays the newest even when one model's name is exactly the text.
    whole = exact(kind, text, items) if split_option(text)[1] else []
    if len(whole) == 1:
        found, word = whole, None  # the text is a model's own name: nothing in it is a resolution
    else:
        model_text, word = split_option(text)
        found, closest = match(kind, model_text, items)
        if not found:
            raise Refusal("POLICY_UNRESOLVED", f"{key} is {text!r}: no {kind} model in the provider's catalogue "
                          f"matches it; closest: {', '.join(closest) or 'none'}. The owner changes the setting",
                          key=key, text=text, closest=closest)
    c, how = (found[0], "match") if len(found) == 1 else (None, "chosen")
    if c is None and mine.get("model") and confirm is not None:
        hit = next((f for f in found if (f.model, f.version) == (mine["model"], mine.get("version"))), None)
        if hit is not None and confirm(mine, "model"):
            c = hit
    if c is None:
        by_id = {i["id"]: i for i in items}
        price = providers.current().price
        raise Refusal("POLICY_CHOICE", f"{key} is {text!r}, which matches {len(found)} models; the tool does "
                      f"not pick: ask the owner (`cmr.py offer --policy {kind}`)", key=key, text=text,
                      candidates=[{**f.as_dict(), "label": f.label,
                                   "price": price(by_id[f.model], {f.version_field: f.version} if f.version_field else None)}
                                  for f in found])
    cap = describe(c.model)
    if word is None:
        option = None
    elif "option" in mine and confirm is not None and _valid_option(mine["option"], cap) \
            and confirm(mine, "option"):
        option = mine["option"]
    else:
        try:
            option = option_for(word, cap)
        except Refusal as e:
            e.extra.update(key=key, text=text)
            raise
    if option and option.get("field") is None:  # the owner chose the model's default
        option = None
    return Resolved(kind, key, text, c.model, c.version_field, c.version, how, option)


def check_record(kind: str, record: dict[str, Any], text: str) -> None:
    """A generated asset was made under the setting text in force now, and names the model it resolved.

    Text against text, never against a catalogue: what the text resolved to was fixed when the asset
    was made.
    """
    pol = record.get("policy") or {}
    if pol.get("key") != KEYS[kind] or pol.get("text") != text:
        raise Refusal("POLICY_MISMATCH",
                      f"{record.get('role')} was made under {pol.get('key')} = {pol.get('text')!r}; the setting "
                      f"is now {text!r}, so it is not used")
    if (pol.get("model"), pol.get("version"), pol.get("option")) != \
            (record.get("model"), record.get("version"), record.get("option")):
        raise Refusal("POLICY_MISMATCH", f"{record.get('role')} names model {record.get('model')!r} but its "
                      f"setting resolved to {pol.get('model')!r}; it is not used")
