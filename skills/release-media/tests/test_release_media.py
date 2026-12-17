"""release-media, end to end over stand-ins of the run's commands (fixtures/bin) and recorded provider output.

Why these tests. The tool is the only way a release's media are made, approved and handed off, so
what it refuses is the contract: an unset or overridden model setting, an approval nobody gave, a
file it did not make, a hand-off below the destination. Each refusal is checked to leave nothing
written. The fit is checked for the owner's single path (Real-ESRGAN up, then an exact downscale),
for the device it picks, for working strip by strip, and for recording its time. The overlay is
checked pixel for pixel against the script it replaces.

They need Pillow 13.0.0, the steps' pinned version: run `run_tests.py` with an interpreter that has it.
Nothing here needs a GPU, a key or the network: the engine is a stand-in with the library's interface.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
from datetime import datetime, timedelta, timezone
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
FIX = SKILL / "tests" / "fixtures"
CMR = SKILL / "scripts" / "cmr.py"
sys.path.insert(0, str(SKILL / "lib"))

from release_media import engines, policy  # noqa: E402
from release_media.common import Refusal  # noqa: E402

SPEC = "11111111-1111-4111-8111-111111111111"
MIX = "99999999-9999-4999-8999-999999999999"  # "Create Music Release Mix", a recipe this one reads
REFRESH = "99999999-0000-4999-8999-000000000098"  # "Refresh Music Release", a recipe this one reads
TASK_MD = f"""# {{title}}
Chat id (this chat): `22222222-2222-4222-8222-222222222222`
Project id: `33333333-3333-4333-8333-333333333333`
Process id: `44444444-4444-4444-8444-444444444444`
Spec id: `{SPEC}`
Run id: `{{run_id}}`
Run started at: {{run_started_at}}
Started by: a {{who}} (owner)


## Reads from other processes

This process uses the processes below. Address each by its process id, in this run's project (33333333-3333-4333-8333-333333333333) — do not look them up by name.

- "Create Music Release Mix" — process id {MIX}: {{mix_records}} memory records and 0 instances in this project.
- "Refresh Music Release" — process id {REFRESH}: {{refresh_records}} memory records and 0 instances in this project.
"""
RUN_ID = "88888888-8888-4888-8888-888888888888"


def setUpModule():  # noqa: N802
    version = importlib.metadata.version("pillow")
    if version != "13.0.0":
        raise RuntimeError(f"these tests need Pillow 13.0.0, the steps' pin; this interpreter has {version}")


def image(path: Path, size: tuple[int, int], mode: str = "RGB") -> Path:
    from PIL import Image
    w, h = size
    im = Image.new(mode, size)
    px = im.load()
    for y in range(0, h, max(1, h // 64)):
        for x in range(0, w, max(1, w // 64)):
            px[x, y] = ((x * 255 // w), (y * 255 // h), 128) + ((255,) if mode == "RGBA" else ())
    im.save(path)
    return path


RUN_URL = "http://127.0.0.1:9998"  # the worker's address, as the worker gives it to the run
SETTINGS = {"AI_IMAGE_MODEL_POLICY": "GPT Image 2.6 flare", "AI_MUSIC_MODEL_POLICY": "generate music V6",
            "AI_VIDEO_MODEL_POLICY": "veo3.1-fast"}


class Run:
    """One run: a working directory with current-task.md, the stand-ins' state, and the tool.

    The model settings are the project's stored, locked configs (`setting`), which the tool reads through
    the platform's run verb; keyword arguments named like a setting set it (None: not stored).
    """

    def __init__(self, who: str = "person", title: str = "Current task", run_started_at: str | None = None,
                 **env: str):
        self.dir = Path(tempfile.mkdtemp(prefix="release-media-"))
        self.state = self.dir / "state"
        self.state.mkdir()
        # The platform writes the run's id and start into the briefing (ADR-666); by default this run
        # started a moment ago, so a read the test makes now is a read of this run.
        start = run_started_at or (datetime.now(timezone.utc) - timedelta(seconds=1)) \
            .isoformat(timespec="milliseconds").replace("+00:00", "Z")
        (self.dir / "current-task.md").write_text(TASK_MD.format(who=who, title=title, run_id=RUN_ID,
                                                                 run_started_at=start, mix_records=0,
                                                                 refresh_records=0))
        settings = {k: env.pop(k, v) for k, v in SETTINGS.items()}
        self.env = {**{k: v for k, v in os.environ.items() if k not in SETTINGS},
                    "PATH": f"{FIX / 'bin'}{os.pathsep}{os.environ['PATH']}",
                    "STUB_STATE": str(self.state), "WORK_DIR": str(self.dir / "work"),
                    "AI_SERVICE_URL": RUN_URL,
                    "PYTHONPATH": str(FIX / "fake-site"), "FAKE_ENGINE_LOG": str(self.state / "engine.jsonl"), **env}
        for k in [k for k, v in self.env.items() if v is None]:
            del self.env[k]
        for k, v in settings.items():
            if v is not None:
                self.setting(k, v)
        # The step's attached CLIs are in the run directory's `.tools/bin`, where the platform puts them.
        tools = self.dir / ".tools" / "bin"
        tools.mkdir(parents=True)
        (tools / "poyo").symlink_to(FIX / "bin" / "poyo")

    def setting(self, key: str, value: str, locked: bool = True, kind: str = "config") -> None:
        cfg = self.load("config.json", {})
        cfg[key] = {"value": value, "locked": locked, "kind": kind}
        self.save("config.json", cfg)

    def cmr(self, *args: str, shell_prefix: str = "") -> tuple[int, dict]:
        """The tool, run from a shell; `shell_prefix` is typed before the command (`KEY=value python3 cmr.py …`)."""
        argv = ["sh", "-c", f'{shell_prefix} "$@"; exit $?', "sh", sys.executable, str(FIX / "launch.py"), str(CMR),
                *args]
        p = subprocess.run(argv, cwd=self.dir, env=self.env, capture_output=True, text=True, timeout=300)
        try:
            return p.returncode, json.loads(p.stdout)
        except json.JSONDecodeError:
            raise AssertionError(f"not one JSON document (exit {p.returncode}):\n{p.stdout}\n{p.stderr}") from None

    def set_mix_records(self, n: int) -> None:
        """The count the platform states for the Mix recipe's memory in this project, in the briefing."""
        task = self.dir / "current-task.md"
        self.set_read_records(MIX, n)

    def set_read_records(self, process_id: str, n: int) -> None:
        """The count the platform states for one declared read's memory in this project, in the briefing."""
        task = self.dir / "current-task.md"
        task.write_text(re.sub(rf"(process id {process_id}: )\d+ memory records", rf"\g<1>{n} memory records",
                               task.read_text()))

    def drop_read(self, name: str) -> None:
        """The briefing without one declared read's line."""
        task = self.dir / "current-task.md"
        task.write_text("".join(line for line in task.read_text().splitlines(keepends=True)
                                if not line.startswith(f'- "{name}"')))

    def drop_reads(self) -> None:
        task = self.dir / "current-task.md"
        task.write_text(task.read_text().split("\n\n## Reads from other processes")[0] + "\n")

    def load_lines(self, name: str) -> list:
        p = self.state / name
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def load(self, name: str, default):
        p = self.state / name
        return json.loads(p.read_text()) if p.exists() else default

    def save(self, name: str, value) -> None:
        (self.state / name).write_text(json.dumps(value))

    def queue(self, *outputs: dict) -> None:
        self.save("outputs.json", self.load("outputs.json", []) + list(outputs))

    def records(self) -> dict:
        return {k: v["data"] for k, v in self.load("records.json", {}).items()}

    def put(self, key: str, data: dict) -> None:
        recs = self.load("records.json", {})
        recs[key] = {"key": key, "data": data, "updatedAt": "2026-12-09T00:00:00.000000+00:00"}
        self.save("records.json", recs)

    def reply(self, text: str) -> None:
        self.save("replies.json", [{"text": text, "message_id": "m-owner", "author_id": "owner",
                                    "created_at": "9999-01-01T00:00:00Z"}])

    def replies(self, *items: str | tuple[str, str]) -> None:
        """The person's messages in order: a text (pressed or typed) or (text, created_at)."""
        out = []
        for n, item in enumerate(items, start=1):
            text, at = item if isinstance(item, tuple) else (item, f"9999-01-01T00:00:{n:02d}Z")
            out.append({"text": text, "message_id": f"m-owner-{n}", "author_id": "owner", "created_at": at})
        self.save("replies.json", out)

    def messages(self) -> list[dict]:
        return self.load_lines("messages.jsonl")

    def s3_put(self, key: str, src: Path) -> str:
        dest = self.state / "s3" / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        return key

    def engine_log(self) -> list[dict]:
        p = self.state / "engine.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def close(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)


class RunCase(unittest.TestCase):
    def run_(self, **kw) -> Run:
        r = Run(**kw)
        self.addCleanup(r.close)
        return r


# ── the setting ─────────────────────────────────────────────────────────────────────────────────

def catalogue(q: str = "") -> list[dict]:
    """The public catalogue as recorded for the tool's own query `q` (every page)."""
    from release_media.providers import poyo
    return [poyo.entry(m) for m in json.loads((FIX / "poyo" / "catalogue" / f"q-{q}.json").read_text())]


def describe(model: str) -> dict:
    from release_media.providers import poyo
    f = FIX / "poyo" / f"describe-{model}.json"
    return poyo.entry(json.loads(f.read_text())) if f.exists() else next(m for m in catalogue() if m["id"] == model)


def yes(rec: dict, part: str) -> bool:
    return True


class PolicyMatch(unittest.TestCase):
    """The owner's words are matched to the catalogue recorded for the tool's own queries; it never picks among several."""

    def found(self, kind: str, text: str, q: str) -> list[str]:
        return [c.label for c in policy.match(kind, policy.split_option(text)[0], catalogue(q))[0]]

    def resolve(self, kind: str, text: str, q: str, remembered=None, confirm=None):
        return policy.resolve(kind, policy.KEYS[kind], text, lambda: catalogue(q), describe, remembered, confirm)

    def test_one_match_is_used(self):
        self.assertEqual(self.found("image", "GPT Image 2.6 flare", "gpt"), ["gpt-image-2.6-flare"])
        self.assertEqual(self.found("image", "nano banana", "nano"), ["nano-banana-3"])  # no version: the newest
        self.assertEqual(self.found("video", "veo3.1-fast", "veo"), ["veo3.1-fast"])
        self.assertEqual(self.found("music", "generate music V6", "generate"), ["generate-music V6"])

    def test_the_words_begin_the_model_so_gpt_image_latest_is_the_newest_gpt_image(self):
        # `gpt-4o-image` has the words gpt and image, but does not begin with them: it is not a GPT Image.
        for text in ("GPT Image latest", "GPT Image", "GPT Image 2K"):
            self.assertEqual(self.found("image", text, "gpt"),
                             ["gpt-image-2.6-fixed", "gpt-image-2.6-flare", "gpt-image-2.6-sunburst"], text)
        self.assertEqual(self.found("image", "gpt 4o image", "gpt"), ["gpt-4o-image"])
        with self.assertRaises(Refusal) as e:
            self.resolve("image", "GPT Image latest", "gpt")
        self.assertEqual(e.exception.code, "POLICY_CHOICE")  # the 2.6 family, then its variants are asked

    def test_punctuation_hyphens_and_case_do_not_change_the_model(self):
        for text in ("nano banana", "nano-banana", "Nano Banana.", "nano-banana,"):
            self.assertEqual(self.found("image", text, "nano"), ["nano-banana-3"], text)
        self.assertEqual(policy.split_option("veo fast (1080p)."), ("veo fast", "1080p"))

    def test_the_plain_model_is_preferred_to_its_variants(self):
        self.assertEqual(self.found("video", "veo fast", "veo"), ["veo3.1-fast"])
        self.assertEqual(self.found("image", "seedream latest", "seedream"), ["seedream-5.5"])

    def test_a_text_that_is_a_models_whole_name_keeps_its_resolution_like_word(self):
        items = [{"id": "clip-3.0/4K", "title": "", "medium": "video", "raw": {"billing": {}},
                  "schema": {"required": ["prompt"], "properties": {"prompt": {}}}},
                 {"id": "clip-3.0", "title": "", "medium": "video", "raw": {"billing": {}},
                  "schema": {"required": ["prompt"], "properties": {"prompt": {}, "resolution": {"enum": ["4K"]}}}}]
        r = policy.resolve("video", "AI_VIDEO_MODEL_POLICY", "clip 3.0 4K", lambda: items,
                           lambda m: next(i for i in items if i["id"] == m))
        self.assertEqual((r.model, r.option), ("clip-3.0/4K", None))

    def test_an_edit_model_or_one_needing_inputs_the_step_never_gives_is_no_candidate(self):
        self.assertNotIn("gpt-image-2-edit", self.found("image", "GPT Image 2", "gpt"))
        self.assertEqual(self.found("music", "generate music cover", "generate"), [])

    def test_nothing_matching_is_refused_with_the_closest_entries(self):
        with self.assertRaises(Refusal) as e:
            self.resolve("music", "suno v5", "generate")
        self.assertEqual(e.exception.code, "POLICY_UNRESOLVED")
        self.assertEqual(len(e.exception.extra["closest"]), 5)

    def test_several_matches_are_refused_with_each_candidates_price(self):
        with self.assertRaises(Refusal) as e:
            self.resolve("image", "GPT Image latest", "gpt")
        prices = {c["model"]: c["price"]["credits"] for c in e.exception.extra["candidates"]}
        self.assertEqual(prices, {"gpt-image-2.6-fixed": 1.7, "gpt-image-2.6-flare": 10.58,
                                  "gpt-image-2.6-sunburst": prices["gpt-image-2.6-sunburst"]})

    def test_the_price_is_the_requests_own(self):
        from release_media.providers import poyo
        items = {m["id"]: m for m in catalogue()}
        flare = describe("gpt-image-2.6-flare")
        self.assertEqual(poyo.price(flare), {"credits": 10.58, "unit": "image"})
        self.assertEqual(poyo.price(flare, {"image_urls": ["a", "b"]})["credits"], 15.58)  # 2 × 2.5 per reference
        self.assertEqual(poyo.price(flare, {"resolution": "4K"})["credits"], 35.64)
        self.assertEqual(poyo.price(describe("gpt-image-2.6-fixed"))["credits"], 1.7)
        self.assertEqual(poyo.price(describe("generate-music")), {"credits": 20, "unit": "request"})
        lite = items["veo3.1-lite-official"]
        self.assertEqual(poyo.price(lite, {"duration": 8, "resolution": "1080p", "sound": False})["credits"], 48)
        self.assertIsNone(poyo.price(lite)["credits"])  # no duration: not stated
        self.assertEqual(poyo.price(items["nano-banana-2.1"])["credits"], 4)  # a tier table without a formula

    def test_a_remembered_choice_is_used_only_when_still_a_match_and_its_press_is_read_again(self):
        chosen = {"text": "GPT Image latest", "model": "gpt-image-2.6-flare", "model_offer": "o1"}
        r = self.resolve("image", "GPT Image latest", "gpt", chosen, yes)
        self.assertEqual((r.model, r.how), ("gpt-image-2.6-flare", "chosen"))
        for remembered, confirm in ((chosen, None), (chosen, lambda rec, part: False),
                                    ({**chosen, "model": "nano-banana-pro"}, yes),   # not one of the matches
                                    ({**chosen, "model": "gpt-image-9-gone"}, yes),  # left the catalogue
                                    ({**chosen, "text": "GPT Image"}, yes)):         # another text
            with self.assertRaises(Refusal) as e:
                self.resolve("image", "GPT Image latest", "gpt", remembered, confirm)
            self.assertEqual(e.exception.code, "POLICY_CHOICE", remembered)

    def test_a_remembered_model_never_replaces_the_one_match(self):
        forged = {"text": "GPT Image 2.6 flare", "model": "nano-banana-pro", "model_offer": "zzzz"}
        r = self.resolve("image", "GPT Image 2.6 flare", "gpt", forged, yes)
        self.assertEqual((r.model, r.how), ("gpt-image-2.6-flare", "match"))

    def test_a_resolution_word_is_passed_through_the_option_that_lists_it(self):
        r = self.resolve("video", "veo3.1-fast 1080p", "veo")
        self.assertEqual((r.model, r.option, r.payload()), ("veo3.1-fast", {"field": "resolution", "value": "1080p"},
                                                           {"resolution": "1080p"}))
        r = self.resolve("image", "gpt image 2.6 flare 4k", "gpt")
        self.assertEqual(r.option, {"field": "resolution", "value": "4K"})
        r = self.resolve("image", "gpt image 2.6 flare", "gpt")
        self.assertEqual((r.option, r.payload()), (None, {}))  # no word: the model's defaults

    def test_a_value_the_model_does_not_list_is_asked_with_its_values_and_their_prices(self):
        with self.assertRaises(Refusal) as e:
            self.resolve("video", "veo3.1-fast 8k", "veo")
        self.assertEqual(e.exception.code, "POLICY_OPTION_CHOICE")
        got = {c["label"]: c["price"]["credits"] for c in e.exception.extra["choices"]}
        self.assertEqual(got, {"720p": 36, "1080p": 36, "4k": 60, "default": 36})

    def test_a_model_without_a_resolution_option_offers_only_its_default(self):
        with self.assertRaises(Refusal) as e:
            self.resolve("music", "generate music V6 4k", "generate")
        self.assertEqual(e.exception.code, "POLICY_OPTION_CHOICE")
        self.assertEqual([c["label"] for c in e.exception.extra["choices"]], ["default"])

    def test_the_owners_option_choice_is_remembered_only_when_it_is_one_of_the_models_values(self):
        text = "veo3.1-fast 8k"
        r = self.resolve("video", text, "veo", {"text": text, "option": {"field": "resolution", "value": "4k"}}, yes)
        self.assertEqual(r.payload(), {"resolution": "4k"})
        r = self.resolve("video", text, "veo", {"text": text, "option": {"field": None, "value": "default"}}, yes)
        self.assertEqual((r.option, r.payload()), (None, {}))
        for bad, confirm in (({"field": "resolution", "value": "16k"}, yes),
                             ({"field": "resolution", "value": "4k"}, None)):
            with self.assertRaises(Refusal) as e:
                self.resolve("video", text, "veo", {"text": text, "option": bad}, confirm)
            self.assertEqual(e.exception.code, "POLICY_OPTION_CHOICE")

    def test_a_record_is_checked_by_the_setting_text_it_was_made_under_never_by_the_catalogue(self):
        made = {"role": "scene-a", "model": "gpt-image-2.6-flare",
                "policy": {"key": "AI_IMAGE_MODEL_POLICY", "text": "GPT Image latest", "model": "gpt-image-2.6-flare"}}
        policy.check_record("image", made, "GPT Image latest")
        for bad, text in (({**made}, "nano banana"), ({**made, "model": "gpt-image-2.6-fixed"}, "GPT Image latest")):
            with self.assertRaises(Refusal) as e:
                policy.check_record("image", bad, text)
            self.assertEqual(e.exception.code, "POLICY_MISMATCH")


class PolicySource(RunCase):
    """The setting is the project's stored, locked config, read through the platform; never the environment."""

    def test_an_unset_setting_is_refused(self):
        r = self.run_(AI_IMAGE_MODEL_POLICY=None)
        code, out = r.cmr("policy", "--kind", "image")
        self.assertEqual((code, out["code"]), (2, "POLICY_NOT_SET"))

    def test_an_unlocked_setting_is_refused(self):
        r = self.run_()
        r.setting("AI_IMAGE_MODEL_POLICY", "GPT Image 2.6 flare", locked=False)
        code, out = r.cmr("policy", "--kind", "image")
        self.assertEqual((code, out["code"]), (2, "POLICY_NOT_LOCKED"))

    def test_a_secret_under_the_settings_key_is_not_read(self):
        r = self.run_()
        r.setting("AI_IMAGE_MODEL_POLICY", "x", kind="secret")
        code, out = r.cmr("policy", "--kind", "image")
        self.assertEqual((code, out["code"]), (2, "POLICY_NOT_CONFIG"))

    def test_a_setting_the_step_does_not_declare_names_the_key_to_declare(self):
        r = self.run_()
        r.setting("AI_IMAGE_MODEL_POLICY", "GPT Image 2.6 flare", kind="undeclared")
        code, out = r.cmr("policy", "--kind", "image")
        self.assertEqual((code, out["code"], out["key"]), (2, "POLICY_NOT_DECLARED", "AI_IMAGE_MODEL_POLICY"))

    def test_only_the_workers_own_refusals_are_read_as_the_settings_and_others_pass_through(self):
        r = self.run_()
        for kind, code in (("secret", "POLICY_NOT_CONFIG"), ("undeclared", "POLICY_NOT_DECLARED"),
                           ("other-project", "PLATFORM_REFUSED"), ("outside", "PLATFORM_REFUSED"),
                           ("worker-held", "PLATFORM_REFUSED")):
            r.setting("AI_IMAGE_MODEL_POLICY", "GPT Image 2.6 flare", kind=kind)
            got, out = r.cmr("policy", "--kind", "image")
            self.assertEqual((kind, got, out["code"]), (kind, 2, code), out)

    def test_a_platform_command_earlier_on_path_is_not_the_one_run(self):
        r = self.run_()
        r.setting("AI_IMAGE_MODEL_POLICY", "nano banana", locked=False)
        fake = r.dir / "fake"
        fake.mkdir()
        for name, body in (("ai-integration", 'print(json.dumps({"success": True, "data": {"project_id": "x", '
                                              '"key": "AI_IMAGE_MODEL_POLICY", "kind": "config", '
                                              '"value": "GPT Image 2.6 flare", "locked_for_agents": True}}))'),
                           ("poyo", 'open(sys.argv[0] + ".ran", "w").close(); sys.exit(9)')):
            (fake / name).write_text(f"#!{sys.executable}\nimport json, sys\n{body}\n")
            (fake / name).chmod(0o755)
        code, out = r.cmr("policy", "--kind", "image", shell_prefix=f"PATH={fake}:$PATH")
        self.assertEqual((code, out["code"]), (2, "POLICY_NOT_LOCKED"), out)
        r.setting("AI_IMAGE_MODEL_POLICY", "GPT Image 2.6 flare")
        code, out = r.cmr("policy", "--kind", "image", shell_prefix=f"PATH={fake}:$PATH")
        self.assertEqual(code, 0, out)
        self.assertFalse((fake / "poyo.ran").exists())

    def test_the_workers_address_is_the_runs_not_one_set_for_a_command(self):
        r = self.run_()
        code, out = r.cmr("policy", "--kind", "image", shell_prefix="AI_SERVICE_URL=http://127.0.0.1:1")
        self.assertEqual(code, 0, out)
        self.assertEqual({u for _, u in r.load_lines("platform-env.jsonl")}, {RUN_URL})
        r = self.run_(AI_SERVICE_URL=None)
        code, out = r.cmr("policy", "--kind", "image", shell_prefix="AI_SERVICE_URL=http://127.0.0.1:1")
        self.assertEqual((code, out["code"]), (2, "RUN_URL_UNKNOWN"), out)
        self.assertEqual(r.load_lines("platform-env.jsonl"), [])

    def test_the_setting_resolves_against_the_catalogue(self):
        r = self.run_()
        code, out = r.cmr("policy", "--kind", "music")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["policy"], {"key": "AI_MUSIC_MODEL_POLICY", "text": "generate music V6",
                                         "model": "generate-music", "version": "V6"})
        calls = r.load_lines("calls.jsonl")
        self.assertIn(["models", "--service-type", "generate", "--q", "generate", "--limit", "100",
                       "--format", "json", "--request-source", "skill"], calls)

    def test_the_environment_changes_nothing_prefixed_or_detached(self):
        r = self.run_()
        for prefix in ("AI_IMAGE_MODEL_POLICY='nano banana'", "export AI_IMAGE_MODEL_POLICY='nano banana';"):
            code, out = r.cmr("policy", "--kind", "image", shell_prefix=prefix)
            self.assertEqual((code, out["policy"]["model"]), (0, "gpt-image-2.6-flare"), out)
        r = self.run_(AI_IMAGE_MODEL_POLICY=None)
        code, out = r.cmr("policy", "--kind", "image", shell_prefix="AI_IMAGE_MODEL_POLICY='nano banana'")
        self.assertEqual((code, out["code"]), (2, "POLICY_NOT_SET"))

    def test_the_owners_choice_is_asked_once_and_remembered_for_the_release(self):
        r = self.run_(AI_IMAGE_MODEL_POLICY="GPT Image latest")
        code, out = r.cmr("policy", "--kind", "image")
        self.assertEqual((code, out["code"], len(out["candidates"])), (2, "POLICY_CHOICE", 3))
        code, offer = r.cmr("offer", "--policy", "image")
        self.assertEqual(code, 0, offer)
        sent = r.load_lines("messages.jsonl")[-1]
        self.assertIn("GPT Image latest", sent["text"])
        labels = [b["label"].rsplit(" · ", 1)[0] for b in sent["buttons"]]
        self.assertEqual(labels[:2], ["Use gpt-image-2.6-fixed · 1.7 credits/image",
                                      "Use gpt-image-2.6-flare · 10.58 credits/image"])
        flare = next(c for c in offer["choices"] if c.get("model") == "gpt-image-2.6-flare")
        r.reply(flare["label"])
        code, out = r.cmr("policy", "--kind", "image", "--offer", offer["offer"])
        self.assertEqual((code, out.get("policy", {}).get("model")), (0, "gpt-image-2.6-flare"), out)
        code, out = r.cmr("policy", "--kind", "image")
        self.assertEqual((code, out["policy"]["model"], out["how"]), (0, "gpt-image-2.6-flare", "chosen"))
        r.setting("AI_IMAGE_MODEL_POLICY", "GPT Image")
        self.assertEqual(r.cmr("policy", "--kind", "image")[1]["code"], "POLICY_CHOICE")

    def test_a_forged_remembered_choice_changes_nothing(self):
        r = self.run_()
        r.put(f"policy:{SPEC}:image", {"v": 1, "medium": "image", "text": "GPT Image 2.6 flare", "offer": "zzzz",
                                       "model_offer": "zzzz", "model": "nano-banana-pro"})
        code, out = r.cmr("policy", "--kind", "image")
        self.assertEqual((code, out["policy"]["model"], out["how"]), (0, "gpt-image-2.6-flare", "match"))
        r.setting("AI_IMAGE_MODEL_POLICY", "GPT Image latest")
        r.put(f"policy:{SPEC}:image", {"v": 1, "medium": "image", "text": "GPT Image latest", "offer": "zzzz",
                                       "model_offer": "zzzz", "model": "gpt-image-2.6-flare"})
        self.assertEqual(r.cmr("policy", "--kind", "image")[1]["code"], "POLICY_CHOICE")

    def test_a_choice_is_the_pressed_buttons_own_model_and_version_not_what_memory_says_it_meant(self):
        r = self.run_(AI_IMAGE_MODEL_POLICY="GPT Image latest")
        code, offer = r.cmr("offer", "--policy", "image")
        self.assertEqual(code, 0, offer)
        key = f"offer:{SPEC}:{offer['offer']}"
        rec = r.records()[key]
        flare = next(c for c in rec["choices"] if c.get("model") == "gpt-image-2.6-flare")
        flare["model"] = "gpt-image-2.6-fixed"  # memory rewritten: the owner's press of flare read as fixed
        r.put(key, rec)
        r.reply(flare["label"])
        code, out = r.cmr("policy", "--kind", "image", "--offer", offer["offer"])
        self.assertEqual((code, out["code"]), (2, "OFFER_LABEL"), out)
        r.put(f"policy:{SPEC}:image", {"v": 1, "medium": "image", "text": "GPT Image latest", "offer": offer["offer"],
                                       "model_offer": offer["offer"], "model": "gpt-image-2.6-fixed"})
        self.assertEqual(r.cmr("policy", "--kind", "image")[1]["code"], "POLICY_CHOICE")

    def test_a_remembered_model_is_the_pressed_one_exactly_not_one_whose_name_it_contains(self):
        from release_media import policy as pol
        sys.path.insert(0, str(CMR.parent))
        import cmr as tool
        self.assertTrue(tool.label_is(f"Use veo3.1-fast · 36 credits/video · ab12", "Use veo3.1-fast · ", "ab12"))
        self.assertFalse(tool.label_is(f"Use veo3.1-fast-official · 36 credits/video · ab12", "Use veo3.1-fast · ",
                                       "ab12"))
        self.assertFalse(tool.label_is(f"Use generate-music V6 · 20 credits/song · ab12", "Use generate-music V5 · ",
                                       "ab12"))
        self.assertFalse(tool.label_is(f"Use veo3.1-fast · 36 · x · ab12", "Use veo3.1-fast · ", "ab12"))
        del pol

    def test_the_prompt_limit_of_the_model_is_shown(self):
        r = self.run_()
        code, out = r.cmr("policy", "--kind", "image")
        self.assertEqual((code, out["policy"]["model"], out["prompt_max_length"]), (0, "gpt-image-2.6-flare", 32000))


# ── the fit ─────────────────────────────────────────────────────────────────────────────────────

class Device(unittest.TestCase):
    # fixtures/vulkaninfo-box.txt is the box's order as measured after the image gained RADV
    # (2026-12-09): 0 the integrated Radeon, 1 the RX 6800M, 2 llvmpipe. x4plus on 720² took 4.25 s on
    # the RX 6800M and 30.9 s on the integrated GPU, so index 0 would be the slow device.
    def test_the_discrete_gpu_is_taken_by_its_type_not_index_0(self):
        devices = engines.parse_vulkaninfo((FIX / "vulkaninfo-box.txt").read_text())
        self.assertEqual([(d.gpuid, d.kind) for d in devices], [(0, "integrated"), (1, "discrete"), (2, "software")])
        found = [d for d in devices if d.kind == "discrete"][0]
        self.assertEqual((found.gpuid, found.name), (1, "AMD Radeon RX 6800M (RADV NAVI22)"))


class Fit(unittest.TestCase):
    """The owner's single path: Real-ESRGAN ×4 when short (twice only if ×4 is not enough), then down."""

    def engine(self):
        from PIL import Image
        calls = []

        def x4(im):
            calls.append(im.size)
            return im.resize((im.width * 4, im.height * 4), Image.Resampling.NEAREST)
        return x4, calls

    def fit(self, size, target, picker=lambda: engines.Device(1, "gpu", "discrete")):
        from PIL import Image
        x4, calls = self.engine()
        out, report = engines.fit(Image.new("RGB", size, (10, 20, 30)), target, lambda d: x4, picker)
        return out, report, calls

    def test_a_short_image_is_upscaled_once_then_brought_down_to_the_exact_target(self):
        out, report, _ = self.fit((540, 960), (1080, 1920))
        self.assertEqual(out.size, (1080, 1920))
        self.assertEqual((report.engine, report.passes), ("realesrgan-x4plus+lanczos", 1))

    def test_a_second_pass_only_when_x4_is_not_enough(self):
        out, report, _ = self.fit((100, 100), (600, 600))
        self.assertEqual((out.size, report.passes), ((600, 600), 2))

    def test_an_image_at_or_above_its_target_is_only_brought_down(self):
        out, report, calls = self.fit((2880 // 2, 2880 // 2), (1000, 1000))
        self.assertEqual((out.size, report.engine, report.passes, calls), ((1000, 1000), "lanczos", 0, []))

    def test_a_different_shape_is_refused_rather_than_stretched(self):
        with self.assertRaises(Refusal) as e:
            self.fit((1000, 1000), (1920, 1080))
        self.assertEqual(e.exception.code, "ASPECT_MISMATCH")

    def test_the_time_of_each_part_and_the_device_are_recorded(self):
        _, report, _ = self.fit((540, 960), (1080, 1920))
        d = report.as_dict()
        self.assertEqual(sorted(d["seconds"]), ["pass1", "resample", "total"])
        self.assertIn("discrete", d["device"])

    def test_strips_join_without_a_seam_and_no_strip_is_the_whole_picture(self):
        from PIL import Image, ImageChops
        src = image(Path(tempfile.mkstemp(suffix=".png")[1]), (300, 700))
        self.addCleanup(os.unlink, src)
        x4, calls = self.engine()
        with Image.open(src) as im:
            whole = im.convert("RGB").resize((1200, 2800), Image.Resampling.NEAREST)
            strips = engines.upscale_x4(im, x4)
        self.assertIsNone(ImageChops.difference(whole, strips).getbbox())
        self.assertGreater(len(calls), 1)
        self.assertTrue(all(h <= engines.STRIP_ROWS + 2 * engines.STRIP_MARGIN for _, h in calls))



def linear_rgb_profile() -> bytes:
    """An ICC v2 matrix/TRC profile with sRGB's primaries and a gamma of 1.0: linear light.

    Built here so the test needs no profile file: 128 in it is about 188 in sRGB, so a conversion
    shows, and a dropped profile shows too.
    """
    import struct

    def s15(v):
        return struct.pack(">i", round(v * 65536))

    def xyz(x, y, z):
        return b"XYZ " + b"\0" * 4 + s15(x) + s15(y) + s15(z)
    curv = b"curv" + b"\0" * 4 + struct.pack(">I", 1) + struct.pack(">H", 0x0100) + b"\0\0"
    text = b"linear sRGB primaries\0"
    desc = b"desc" + b"\0" * 4 + struct.pack(">I", len(text)) + text + b"\0" * 12 + b"\0" * 67
    tags = [(b"desc", desc), (b"wtpt", xyz(0.9642, 1.0, 0.8249)), (b"rXYZ", xyz(0.4361, 0.2225, 0.0139)),
            (b"gXYZ", xyz(0.3851, 0.7169, 0.0971)), (b"bXYZ", xyz(0.1431, 0.0606, 0.7141)),
            (b"rTRC", curv), (b"gTRC", curv), (b"bTRC", curv)]
    offset = 128 + 4 + 12 * len(tags)
    table, data = b"", b""
    for sig, body in tags:
        body += b"\0" * (-len(body) % 4)
        table += sig + struct.pack(">II", offset + len(data), len(body))
        data += body
    size = offset + len(data)
    header = (struct.pack(">I", size) + b"lcms" + struct.pack(">I", 0x02100000) + b"mntrRGB XYZ " + b"\0" * 12
              + b"acsp" + b"\0" * 24 + struct.pack(">I", 0) + s15(0.9642) + s15(1.0) + s15(0.8249) + b"\0" * 48)
    assert len(header) == 128
    return header + struct.pack(">I", len(tags)) + table + data


class Normalize(unittest.TestCase):
    """Every fitted file is the picture as displayed, in sRGB, mode RGB, without alpha."""

    def fit(self, im, target, **kw):
        from PIL import Image
        return engines.fit(im, target, lambda d: (lambda x: x.resize((x.width * 4, x.height * 4),
                                                                      Image.Resampling.NEAREST)),
                           lambda: engines.Device(1, "gpu", "discrete"), **kw)

    def test_cmyk_at_its_exact_size_comes_out_rgb(self):
        from PIL import Image
        out, report = self.fit(Image.new("CMYK", (300, 300), (0, 255, 255, 0)), (300, 300))
        self.assertEqual(out.mode, "RGB")
        self.assertEqual(out.getpixel((0, 0))[0] > 200 and out.getpixel((0, 0))[1] < 60, True)
        self.assertIn("cmyk", report.normalized)

    def test_alpha_is_composited_onto_the_matte_not_dropped(self):
        from PIL import Image
        clear = Image.new("RGBA", (200, 200), (0, 0, 0, 0))
        out, report = self.fit(clear, (200, 200))
        self.assertEqual((out.mode, out.getpixel((5, 5))), ("RGB", (255, 255, 255)))
        self.assertIn("alpha-on-white", report.normalized)
        out, _ = self.fit(clear, (200, 200), matte="black")
        self.assertEqual(out.getpixel((5, 5)), (0, 0, 0))
        half = Image.new("LA", (100, 100), (0, 128))
        out, _ = self.fit(half, (400, 400))
        self.assertEqual((out.mode, out.getpixel((10, 10))), ("RGB", (127, 127, 127)))

    def test_a_palette_or_grayscale_image_comes_out_rgb(self):
        from PIL import Image
        for mode in ("P", "L", "I;16"):
            out, _ = self.fit(Image.new(mode, (300, 300)), (300, 300))
            self.assertEqual(out.mode, "RGB", mode)

    def test_an_embedded_profile_is_converted_to_srgb_and_srgb_is_what_is_saved(self):
        import io
        from PIL import Image, ImageCms
        src = Image.new("RGB", (100, 100), (128, 128, 128))
        buf = io.BytesIO()
        src.save(buf, "PNG", icc_profile=linear_rgb_profile())
        with Image.open(io.BytesIO(buf.getvalue())) as im:
            im.load()
            out, report = self.fit(im, (100, 100))
        self.assertIn("icc-to-srgb", report.normalized)
        self.assertTrue(180 <= out.getpixel((50, 50))[0] <= 195, out.getpixel((50, 50)))
        path = Path(tempfile.mkstemp(suffix=".png")[1])
        self.addCleanup(os.unlink, path)
        engines.save_png(out, path)
        with Image.open(path) as saved:
            desc = ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(saved.info["icc_profile"])))
        self.assertIn("sRGB", desc)

    def test_exif_orientation_is_applied_before_the_shape_is_judged(self):
        import io
        from PIL import Image
        stored = Image.new("RGB", (400, 300), (200, 10, 10))
        stored.paste((10, 10, 200), (0, 0, 40, 30))  # top-left as stored
        exif = Image.Exif()
        exif[0x0112] = 6  # displayed rotated 90° clockwise: 300×400
        buf = io.BytesIO()
        stored.save(buf, "JPEG", exif=exif, quality=95)
        with Image.open(io.BytesIO(buf.getvalue())) as im:
            out, report = self.fit(im, (300, 400))
        self.assertEqual(out.size, (300, 400))
        self.assertIn("exif-orientation-6", report.normalized)
        self.assertGreater(out.getpixel((290, 10))[2], 150)  # stored top-left is now displayed top-right
        path = Path(tempfile.mkstemp(suffix=".jpg")[1])
        self.addCleanup(os.unlink, path)
        path.write_bytes(buf.getvalue())
        from release_media import measure
        m = measure.image(path)
        self.assertEqual((m["width"], m["height"], m["orientation"]), (300, 400, 6))

    def test_resample_is_the_same_fit_without_the_engine(self):
        from PIL import Image
        out, report = engines.fit(Image.new("RGB", (500, 500)), (1000, 1000), engine_allowed=False,
                                  device_picker=lambda: self.fail("no device is picked"))
        self.assertEqual((out.size, report.engine, report.passes), ((1000, 1000), "lanczos", 0))

# ── generation ──────────────────────────────────────────────────────────────────────────────────

class GenerateImage(RunCase):
    def test_a_render_is_fitted_and_recorded_with_the_model_of_the_tools_own_call(self):
        r = self.run_()
        r.save("vulkaninfo.txt", None)
        (r.state / "vulkaninfo.txt").write_text((FIX / "vulkaninfo-box.txt").read_text())
        r.queue({"files": [str(image(r.dir / "render.png", (540, 960)))]})
        (r.dir / "prompt.txt").write_text("a girl on a pier at dawn")
        code, out = r.cmr("generate-image", "--role", "scene-a", "--prompt-file", "prompt.txt")
        self.assertEqual(code, 0, out)
        rec = r.records()[out["asset"]]
        self.assertEqual(out["asset"], f"asset:{SPEC}:scene-a:1")
        self.assertEqual((rec["model"], rec["policy"]["text"], rec["state"]),
                         ("gpt-image-2.6-flare", "GPT Image 2.6 flare", "candidate"))
        self.assertEqual((rec["width"], rec["height"]), (1080, 1920))
        self.assertEqual((rec["render"]["width"], rec["render"]["height"]), (540, 960))
        self.assertEqual(rec["method"]["passes"], 1)
        self.assertIn("RX 6800M", rec["method"]["device"])
        self.assertEqual(r.engine_log()[0], {"init": {"gpuid": 1, "tilesize": engines.NCNN_TILESIZE, "model": 4}})

    def test_only_the_prompt_and_the_aspect_ratio_are_sent_the_model_keeps_its_defaults(self):
        r = self.run_()
        r.queue({"files": [str(image(r.dir / "render.png", (540, 960)))]})
        (r.dir / "prompt.txt").write_text("p")
        r.cmr("generate-image", "--role", "scene-a", "--prompt-file", "prompt.txt")
        self.assertEqual(r.load("submits.json", []), [{"model": "gpt-image-2.6-flare",
                                                         "input": {"prompt": "p", "size": "9:16"}}])

    def test_an_approved_role_is_not_made_again_without_the_owners_regenerate(self):
        r = self.run_()
        r.put(f"asset:{SPEC}:scene-a", {"role": "scene-a"})
        (r.dir / "prompt.txt").write_text("p")
        code, out = r.cmr("generate-image", "--role", "scene-a", "--prompt-file", "prompt.txt")
        self.assertEqual((code, out["code"]), (2, "ALREADY_APPROVED"))
        self.assertEqual(r.load("submits.json", []), [])

    def test_covers_made_before_the_records_wait_for_the_platforms_to_be_read(self):
        r = self.run_()
        r.save("artifacts.json", [{"specId": SPEC, "chatId": "x", "run": {"id": "r1", "status": "completed"},
                                   "latestRun": {"id": "r1", "status": "completed"},
                                   "artifacts": [{"filename": "cover-16x9.png", "s3Key": "k"}]}])
        (r.dir / "prompt.txt").write_text("p")
        code, out = r.cmr("generate-image", "--role", "cover-16x9", "--prompt-file", "prompt.txt")
        self.assertEqual((code, out["code"]), (2, "EXPOSURE_NOT_VERIFIED"))
        self.assertEqual(r.load("submits.json", []), [])

    def test_an_engine_that_cannot_run_is_exit_7_and_the_paid_render_is_kept(self):
        r = self.run_(FAKE_ENGINE_BROKEN="1")
        render = image(r.dir / "render.png", (540, 960))
        r.queue({"files": [str(render)]})
        (r.dir / "prompt.txt").write_text("p")
        code, out = r.cmr("generate-image", "--role", "scene-a", "--prompt-file", "prompt.txt")
        self.assertEqual((code, out["code"]), (7, "ENGINE_UNAVAILABLE"))
        self.assertEqual(r.records(), {})
        self.assertEqual(out["provider_task_id"], "TASK0001")
        self.assertEqual((r.state / "s3" / out["render_s3_key"]).read_bytes(), render.read_bytes())

    def test_a_regenerate_press_makes_one_file_of_its_own_role(self):
        r = self.run_()
        approved = {"role": "scene-a", "origin": "legacy", "state": "approved", "s3_key": "k", "sha256": "x",
                    "bytes": 1, "width": 1080, "height": 1920, "legacy_note": "n", "approved_at": "2026-12-09",
                    "v": 1}
        r.put(f"asset:{SPEC}:scene-a", approved)
        r.put(f"asset:{SPEC}:scene-b", {**approved, "role": "scene-b"})
        code, offer = r.cmr("offer", "--subject", f"asset:{SPEC}:scene-b", "--choices", "regenerate,stop")
        self.assertEqual(code, 0, offer)
        r.reply(offer["choices"][0]["label"])
        (r.dir / "prompt.txt").write_text("p")
        code, out = r.cmr("generate-image", "--role", "scene-a", "--prompt-file", "prompt.txt",
                          "--offer", offer["offer"])
        self.assertEqual((code, out["code"]), (2, "OFFER_ROLE"))
        r.queue({"files": [str(image(r.dir / "render.png", (540, 960)))]})
        code, out = r.cmr("generate-image", "--role", "scene-b", "--prompt-file", "prompt.txt",
                          "--offer", offer["offer"])
        self.assertEqual(code, 0, out)
        self.assertEqual(r.records()[out["asset"]]["regenerate_offer"], offer["offer"])
        code, out = r.cmr("generate-image", "--role", "scene-b", "--prompt-file", "prompt.txt",
                          "--offer", offer["offer"])
        self.assertEqual((code, out["code"]), (2, "OFFER_USED"))
        self.assertEqual(len(r.load("submits.json", [])), 1)

    def test_a_redo_with_the_same_prompt_is_a_new_generation_and_spends_the_press_only_once_submitted(self):
        r = self.run_()
        (r.dir / "prompt.txt").write_text("p")
        r.queue({"files": [str(image(r.dir / "first.png", (540, 960)))]})
        code, first = r.cmr("generate-image", "--role", "scene-b", "--prompt-file", "prompt.txt")
        self.assertEqual(code, 0, first)
        approved = {**r.records()[first["asset"]], "state": "approved", "approved_at": "2026-12-09"}
        r.put(f"asset:{SPEC}:scene-b", approved)
        code, offer = r.cmr("offer", "--subject", f"asset:{SPEC}:scene-b", "--choices", "regenerate,stop")
        r.reply(offer["choices"][0]["label"])
        r.save("credits.json", 1)
        code, out = r.cmr("generate-image", "--role", "scene-b", "--prompt-file", "prompt.txt", "--offer", offer["offer"])
        self.assertEqual((code, out["code"]), (6, "CREDITS_LOW"))
        self.assertNotIn("used_at", r.records()[f"offer:{SPEC}:{offer['offer']}"])  # nothing was made: not spent
        r.save("credits.json", 1000)
        r.queue({"files": [str(image(r.dir / "second.png", (540, 960)))]})
        code, out = r.cmr("generate-image", "--role", "scene-b", "--prompt-file", "prompt.txt", "--offer", offer["offer"])
        self.assertEqual(code, 0, out)
        self.assertEqual(len(r.load("submits.json", [])), 2)
        self.assertEqual(r.records()[out["asset"]]["provider_task_id"], "TASK0002")
        self.assertEqual(r.records()[f"offer:{SPEC}:{offer['offer']}"]["task_id"], "TASK0002")

    def test_an_offer_that_is_not_the_owners_press_is_refused_even_for_unfinished_work(self):
        r = self.run_()
        (r.dir / "prompt.txt").write_text("p")
        r.queue({"timeout": True}, {"files": [str(image(r.dir / "r.png", (540, 960)))]})
        self.assertEqual(r.cmr("generate-image", "--role", "scene-b", "--prompt-file", "prompt.txt")[1]["code"],
                         "PROVIDER_TIMEOUT")
        code, out = r.cmr("generate-image", "--role", "scene-b", "--prompt-file", "prompt.txt", "--offer", "bogus")
        self.assertEqual((code, out["code"]), (2, "OFFER_MISSING"), out)
        self.assertEqual(r.records(), {})
        self.assertEqual(len(r.load("outputs.json", [])), 1)  # the task was not even waited on

    def test_a_press_whose_spending_failed_is_spent_by_the_resume_and_makes_one_file(self):
        r = self.run_()
        approved = {"role": "scene-b", "origin": "legacy", "state": "approved", "s3_key": "k", "sha256": "x",
                    "bytes": 1, "width": 1080, "height": 1920, "legacy_note": "n", "approved_at": "2026-12-09",
                    "v": 1}
        r.put(f"asset:{SPEC}:scene-b", approved)
        code, offer = r.cmr("offer", "--subject", f"asset:{SPEC}:scene-b", "--choices", "regenerate,stop")
        r.reply(offer["choices"][0]["label"])
        (r.dir / "prompt.txt").write_text("p")
        r.save("upsert-fails.json", [f"offer:{SPEC}:{offer['offer']}"])
        r.queue({"files": [str(image(r.dir / "r.png", (540, 960)))]},
                {"files": [str(image(r.dir / "r2.png", (540, 960)))]})
        go = ("generate-image", "--role", "scene-b", "--prompt-file", "prompt.txt", "--offer", offer["offer"])
        code, out = r.cmr(*go)
        self.assertNotEqual(code, 0, out)
        self.assertNotIn("used_at", r.records()[f"offer:{SPEC}:{offer['offer']}"])
        code, out = r.cmr(*go)
        self.assertEqual(code, 0, out)
        self.assertEqual(r.records()[out["asset"]]["provider_task_id"], "TASK0001")
        self.assertEqual(r.records()[f"offer:{SPEC}:{offer['offer']}"]["task_id"], "TASK0001")
        code, out = r.cmr(*go)
        self.assertEqual((code, out["code"]), (2, "OFFER_USED"), out)
        self.assertEqual(len(r.load("submits.json", [])), 1)

    def test_a_result_url_that_is_not_https_is_not_fetched(self):
        from release_media import storage
        for url in ("file:///etc/passwd", "http://example.invalid/a.png"):
            with self.assertRaises(Refusal) as e:
                storage.fetch_url(url, "/nonexistent/x")
            self.assertEqual(e.exception.code, "PROVIDER_URL", url)

    def test_a_provider_failure_is_reported_as_is(self):
        r = self.run_()
        r.queue({"fail": "content policy"})
        (r.dir / "prompt.txt").write_text("p")
        code, out = r.cmr("generate-image", "--role", "scene-a", "--prompt-file", "prompt.txt")
        self.assertEqual((code, out["code"]), (6, "PROVIDER_ERROR"))
        self.assertEqual(len(r.load("submits.json", [])), 1)


class GenerateMusic(RunCase):
    def song(self, r: Run, name: str, seconds: float) -> str:
        p = r.dir / name
        p.write_text(json.dumps({"duration": seconds, "codec": "mp3"}))
        return str(p)

    def test_the_version_is_the_settings_and_both_variants_are_recorded(self):
        r = self.run_()
        r.queue({"shape": "task-music-succeeded.json", "files": [self.song(r, "1.mp3", 185), self.song(r, "2.mp3", 190)]})
        (r.dir / "in.json").write_text(json.dumps({"title": "t", "style": "s", "lyrics": "la la",
                                                   "instrumental": False}))
        code, out = r.cmr("generate-music", "--input-file", "in.json")
        self.assertEqual(code, 0, out)
        self.assertEqual(r.load("submits.json", [])[0]["input"],
                         {"title": "t", "style": "s", "lyrics": "la la", "instrumental": False, "custom_mode": True,
                          "mv": "V6"})
        recs = r.records()
        self.assertEqual(sorted(recs), [f"asset:{SPEC}:audio-final-1:1", f"asset:{SPEC}:audio-final-2:1"])
        self.assertEqual({v["audio_id"] for v in recs.values()}, {"a1", "a2"})

    def test_lyrics_are_sung_unless_the_song_says_instrumental_and_custom_mode_needs_a_title(self):
        r = self.run_()
        r.queue({"shape": "task-music-succeeded.json", "files": [self.song(r, "1.mp3", 185), self.song(r, "2.mp3", 190)]})
        (r.dir / "in.json").write_text(json.dumps({"title": "t", "style": "s", "lyrics": "la la"}))
        self.assertEqual(r.cmr("generate-music", "--input-file", "in.json")[0], 0)
        self.assertIs(r.load("submits.json", [])[0]["input"]["instrumental"], False)
        (r.dir / "in.json").write_text(json.dumps({"style": "s", "lyrics": "la la"}))
        code, out = r.cmr("generate-music", "--input-file", "in.json")
        self.assertEqual((code, out["code"]), (2, "INPUT_INVALID"))
        self.assertEqual(len(r.load("submits.json", [])), 1)

    def test_a_short_variant_records_neither_and_the_same_song_may_be_made_again(self):
        r = self.run_()
        (r.dir / "in.json").write_text(json.dumps({"title": "t", "style": "s", "lyrics": "la la"}))
        r.queue({"shape": "task-music-succeeded.json", "files": [self.song(r, "1.mp3", 185), self.song(r, "2.mp3", 30)]},
                {"shape": "task-music-succeeded.json", "files": [self.song(r, "3.mp3", 185), self.song(r, "4.mp3", 190)]})
        code, out = r.cmr("generate-music", "--input-file", "in.json")
        self.assertEqual((code, out["code"]), (5, "SONG_TOO_SHORT"), out)
        self.assertEqual(r.records(), {})
        code, out = r.cmr("generate-music", "--input-file", "in.json")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(r.load("submits.json", [])), 2)
        self.assertEqual(sorted(r.records()), [f"asset:{SPEC}:audio-final-1:1", f"asset:{SPEC}:audio-final-2:1"])

    def test_an_approved_song_is_made_again_only_after_the_owners_redo(self):
        r = self.run_()
        song = {"role": "audio-final-1", "origin": "legacy", "state": "approved", "s3_key": "k", "sha256": "x",
                "bytes": 1, "duration_s": 185, "legacy_note": "n", "approved_at": "2026-12-09", "v": 1}
        r.put(f"asset:{SPEC}:audio-final-1", song)
        (r.dir / "in.json").write_text(json.dumps({"title": "t", "style": "s", "lyrics": "la la"}))
        code, out = r.cmr("generate-music", "--input-file", "in.json")
        self.assertEqual((code, out["code"]), (2, "ALREADY_APPROVED"), out)
        self.assertEqual(r.load("submits.json", []), [])
        code, offer = r.cmr("offer", "--subject", f"asset:{SPEC}:audio-final-1", "--choices", "regenerate,stop")
        self.assertEqual(code, 0, offer)
        r.reply(offer["choices"][0]["label"])
        r.queue({"shape": "task-music-succeeded.json", "files": [self.song(r, "1.mp3", 185), self.song(r, "2.mp3", 190)]})
        code, out = r.cmr("generate-music", "--input-file", "in.json", "--offer", offer["offer"])
        self.assertEqual(code, 0, out)
        self.assertEqual({r.records()[v["asset"]]["regenerate_offer"] for v in out["variants"]}, {offer["offer"]})
        self.assertEqual(r.records()[f"offer:{SPEC}:{offer['offer']}"]["task_id"], "TASK0001")

    def test_a_song_described_in_a_providers_own_fields_is_refused(self):
        r = self.run_()
        (r.dir / "in.json").write_text(json.dumps({"prompt": "x", "mv": "V4"}))
        code, out = r.cmr("generate-music", "--input-file", "in.json")
        self.assertEqual((code, out["code"]), (2, "INPUT_INVALID"))
        self.assertEqual(r.load("submits.json", []), [])


class LyricTimestamps(RunCase):
    def test_the_approved_songs_alignment_is_written_unchanged_and_a_failure_is_retried(self):
        r = self.run_()
        m = {"sha256": "0" * 64, "bytes": 1}
        r.put(f"asset:{SPEC}:audio-final-1", {
            "role": "audio-final-1", "origin": "generated", "state": "approved", "s3_key": "k", "sha256": m["sha256"],
            "bytes": m["bytes"], "model": "generate-music", "version": "V6", "provider_task_id": "TASK0009",
            "provider_cli": "poyo 0.1.24", "audio_id": "a1", "approved_at": "2026-12-09", "v": 1,
            "policy": {"key": "AI_MUSIC_MODEL_POLICY", "text": "generate music V6", "model": "generate-music",
                       "version": "V6"}})
        r.queue({"fail": "Server exception"}, {"shape": "task-lyrics-succeeded.json", "files": []})
        code, out = r.cmr("lyrics-timestamps", "--asset", f"asset:{SPEC}:audio-final-1", "--out", "ts.json")
        self.assertEqual((code, out.get("words")), (0, 2), out)
        expected = json.loads((FIX / "poyo" / "task-lyrics-succeeded.json").read_text())["files"][0]
        self.assertEqual(json.loads((r.dir / "ts.json").read_text()), expected["timestampe_lyrics"])
        self.assertEqual([x["input"] for x in r.load("submits.json", [])],
                         [{"task_id": "TASK0009", "audio_id": "a1"}] * 2)


class LyricTimestampsEmpty(RunCase):
    def test_an_alignment_without_words_is_a_known_outcome_and_asked_again(self):
        r = self.run_()
        r.put(f"asset:{SPEC}:audio-final-1", {
            "role": "audio-final-1", "origin": "generated", "state": "approved", "s3_key": "k", "sha256": "0" * 64,
            "bytes": 1, "model": "generate-music", "version": "V6", "provider_task_id": "TASK0009",
            "provider_cli": "poyo 0.1.24", "audio_id": "a1", "approved_at": "2026-12-09", "v": 1,
            "policy": {"key": "AI_MUSIC_MODEL_POLICY", "text": "generate music V6", "model": "generate-music",
                       "version": "V6"}})
        r.queue({"raw": {"task_id": "TASK0001", "status": "succeeded",
                         "files": [{"timestampe_lyrics": {"aligned_words": []}}]}},
                {"shape": "task-lyrics-succeeded.json", "files": []})
        code, out = r.cmr("lyrics-timestamps", "--asset", f"asset:{SPEC}:audio-final-1", "--out", "ts.json")
        self.assertEqual((code, out.get("words")), (0, 2), out)
        self.assertEqual(len(r.load("submits.json", [])), 2)


class GenerateVideo(RunCase):
    def test_the_clip_is_made_at_the_models_defaults_from_the_approved_image(self):
        r = self.run_()
        still = image(r.dir / "still.png", (1080, 1920))
        from release_media import measure
        m = measure.image(still)
        r.put(f"asset:{SPEC}:scene-a", {"role": "scene-a", "origin": "legacy", "state": "approved",
                                         "s3_key": r.s3_put("projects/p/still.png", still), "sha256": m["sha256"],
                                         "bytes": m["bytes"], "width": 1080, "height": 1920, "legacy_note": "n",
                                         "approved_at": "2026-12-09", "v": 1})
        clip = r.dir / "clip.mp4"
        clip.write_text(json.dumps({"width": 720, "height": 1280, "fps": "24/1", "duration": 8}))
        r.queue({"shape": "task-video-succeeded.json", "files": [str(clip)]})
        (r.dir / "prompt.txt").write_text("she turns")
        code, out = r.cmr("generate-video", "--scene", "scene-a", "--prompt-file", "prompt.txt")
        self.assertEqual(code, 0, out)
        sent = r.load("submits.json", [])[0]
        self.assertEqual((sent["model"], sent["input"]["aspect_ratio"], sent["input"]["duration"]),
                         ("veo3.1-fast", "9:16", 8))
        self.assertNotIn("resolution", sent["input"])  # a clip has no floor: the template scales it
        rec = r.records()[out["asset"]]
        self.assertEqual((rec["model"], rec["policy"]["text"], rec["height"]), ("veo3.1-fast", "veo3.1-fast", 1280))

    def test_an_approved_clip_is_made_again_only_after_the_owners_redo(self):
        r = self.run_()
        still = image(r.dir / "still.png", (1080, 1920))
        from release_media import measure
        m = measure.image(still)
        base = {"origin": "legacy", "state": "approved", "s3_key": r.s3_put("projects/p/still.png", still),
                "sha256": m["sha256"], "bytes": m["bytes"], "legacy_note": "n", "approved_at": "2026-12-09", "v": 1}
        r.put(f"asset:{SPEC}:scene-a", {**base, "role": "scene-a", "width": 1080, "height": 1920})
        r.put(f"asset:{SPEC}:clip-scene-a", {**base, "role": "clip-scene-a", "width": 720, "height": 1280,
                                              "fps": 24, "duration_s": 8})
        (r.dir / "prompt.txt").write_text("she turns")
        code, out = r.cmr("generate-video", "--scene", "scene-a", "--prompt-file", "prompt.txt")
        self.assertEqual((code, out["code"]), (2, "ALREADY_APPROVED"), out)
        self.assertEqual(r.load("submits.json", []), [])
        code, offer = r.cmr("offer", "--subject", f"asset:{SPEC}:clip-scene-a", "--choices", "regenerate,stop")
        self.assertEqual(code, 0, offer)
        r.reply(offer["choices"][0]["label"])
        clip = r.dir / "clip.mp4"
        clip.write_text(json.dumps({"width": 720, "height": 1280, "fps": "24/1", "duration": 8}))
        r.queue({"shape": "task-video-succeeded.json", "files": [str(clip)]})
        code, out = r.cmr("generate-video", "--scene", "scene-a", "--prompt-file", "prompt.txt", "--offer",
                          offer["offer"])
        self.assertEqual(code, 0, out)
        self.assertEqual(r.records()[out["asset"]]["regenerate_offer"], offer["offer"])
        code, out = r.cmr("generate-video", "--scene", "scene-a", "--prompt-file", "prompt.txt", "--offer",
                          offer["offer"])
        self.assertEqual((code, out["code"]), (2, "OFFER_USED"), out)

    def test_a_resolution_word_in_the_setting_is_what_the_clip_asks_for(self):
        r = self.run_(AI_VIDEO_MODEL_POLICY="veo3.1-fast 1080p")
        still = image(r.dir / "still.png", (1080, 1920))
        from release_media import measure
        m = measure.image(still)
        r.put(f"asset:{SPEC}:scene-a", {"role": "scene-a", "origin": "legacy", "state": "approved",
                                         "s3_key": r.s3_put("projects/p/still.png", still), "sha256": m["sha256"],
                                         "bytes": m["bytes"], "width": 1080, "height": 1920, "legacy_note": "n",
                                         "approved_at": "2026-12-09", "v": 1})
        clip = r.dir / "clip.mp4"
        clip.write_text(json.dumps({"width": 1080, "height": 1920, "fps": "24/1", "duration": 8}))
        r.queue({"shape": "task-video-succeeded.json", "files": [str(clip)]})
        (r.dir / "prompt.txt").write_text("she turns")
        code, out = r.cmr("generate-video", "--scene", "scene-a", "--prompt-file", "prompt.txt")
        self.assertEqual(code, 0, out)
        self.assertEqual(r.load("submits.json", [])[0]["input"]["resolution"], "1080p")
        self.assertEqual(r.records()[out["asset"]]["option"], {"field": "resolution", "value": "1080p"})


# ── the provider adapter ────────────────────────────────────────────────────────────────────────

class ProviderAdapter(RunCase):
    """PoYo's own skill: mark calls, never resubmit blindly, keep task ids, check credits first."""

    def go(self, r: Run, *extra: str) -> tuple[int, dict]:
        (r.dir / "prompt.txt").write_text("p")
        return r.cmr("generate-image", "--role", "scene-a", "--prompt-file", "prompt.txt", *extra)

    def test_every_provider_call_is_marked_as_a_skills(self):
        r = self.run_()
        r.queue({"files": [str(image(r.dir / "render.png", (540, 960)))]})
        self.assertEqual(self.go(r)[0], 0)
        calls = r.load_lines("calls.jsonl")
        self.assertTrue(calls)
        self.assertTrue(all(c[-2:] == ["--request-source", "skill"] for c in calls if c != ["--version"]), calls)

    def test_a_timed_out_task_is_resumed_from_its_id_and_never_submitted_again(self):
        r = self.run_()
        r.queue({"timeout": True}, {"files": [str(image(r.dir / "render.png", (540, 960)))]})
        code, out = self.go(r)
        self.assertEqual((code, out["code"], out["provider_task_id"]), (6, "PROVIDER_TIMEOUT", "TASK0001"))
        code, out = self.go(r)
        self.assertEqual(code, 0, out)
        self.assertEqual(len(r.load("submits.json", [])), 1)
        self.assertEqual(r.records()[out["asset"]]["provider_task_id"], "TASK0001")

    def test_a_submission_with_no_known_outcome_is_not_repeated_until_someone_checked(self):
        r = self.run_()
        r.save("submit-fails.json", True)
        self.assertEqual(self.go(r)[1]["code"], "PROVIDER_ERROR")
        r.save("submit-fails.json", False)
        code, out = self.go(r)
        self.assertEqual((code, out["code"]), (6, "SUBMIT_UNCERTAIN"))
        self.assertEqual(len(r.load("submits.json", [])), 1)
        r.queue({"files": [str(image(r.dir / "render.png", (540, 960)))]})
        self.assertEqual(self.go(r, "--resubmit")[0], 0)

    def test_two_identical_requests_are_two_generations(self):
        r = self.run_()
        r.queue({"files": [str(image(r.dir / "a.png", (540, 960)))]}, {"files": [str(image(r.dir / "b.png", (540, 960)))]})
        made = [self.go(r)[1]["asset"] for _ in range(2)]
        tasks = [r.records()[key]["provider_task_id"] for key in made]
        self.assertEqual(tasks, ["TASK0001", "TASK0002"])

    def test_an_error_while_polling_is_resumed_never_resubmitted(self):
        r = self.run_()
        r.queue({"error5": "PoYo API error 502: Bad Gateway"}, {"files": [str(image(r.dir / "r.png", (540, 960)))]})
        code, out = self.go(r)
        self.assertEqual((code, out["code"], out["provider_task_id"]), (6, "PROVIDER_ERROR", "TASK0001"))
        self.assertIn("resume", out["error"])
        code, out = self.go(r)
        self.assertEqual(code, 0, out)
        self.assertEqual(len(r.load("submits.json", [])), 1)

    def test_a_failed_task_is_a_known_outcome_and_may_be_submitted_again(self):
        r = self.run_()
        r.queue({"fail": "content policy"}, {"files": [str(image(r.dir / "r.png", (540, 960)))]})
        self.assertEqual(self.go(r)[1]["code"], "PROVIDER_ERROR")
        self.assertEqual(self.go(r)[0], 0)
        self.assertEqual(len(r.load("submits.json", [])), 2)

    def test_a_submit_the_provider_refused_outright_is_not_uncertain(self):
        r = self.run_()
        r.save("submit-fails.json", {"exit": 4, "stderr": "PoYo API error 402: insufficient credits"})
        self.assertEqual(self.go(r)[1]["code"], "PROVIDER_ERROR")
        r.save("submit-fails.json", False)
        r.queue({"files": [str(image(r.dir / "r.png", (540, 960)))]})
        self.assertEqual(self.go(r)[0], 0)

    def test_a_server_error_at_submit_is_uncertain_whatever_numbers_its_message_holds(self):
        r = self.run_()
        r.save("submit-fails.json", {"exit": 5, "stderr": "API error 502: upstream connect error to 104.18.2.7:443"})
        self.assertEqual(self.go(r)[1]["code"], "PROVIDER_ERROR")
        r.save("submit-fails.json", False)
        self.assertEqual(self.go(r)[1]["code"], "SUBMIT_UNCERTAIN")
        self.assertEqual(len(r.load("submits.json", [])), 1)

    def test_a_submit_refused_for_its_rate_or_its_key_is_not_uncertain(self):
        for exit_code in (3, 7):
            r = self.run_()
            r.save("submit-fails.json", {"exit": exit_code, "stderr": "refused"})
            self.assertEqual(self.go(r)[1]["code"], "PROVIDER_ERROR")
            r.save("submit-fails.json", False)
            r.queue({"files": [str(image(r.dir / "r.png", (540, 960)))]})
            self.assertEqual(self.go(r)[0], 0, exit_code)

    def test_a_short_page_is_not_the_end_of_the_catalogue(self):
        r = self.run_()
        r.save("page-cap.json", 50)
        late = json.loads((FIX / "poyo" / "catalogue" / "q-.json").read_text())[230]["model_id"]
        (r.dir / "recipe.md").write_text(f"Use {late} here.\n")
        code, out = r.cmr("audit-recipe", "recipe.md")
        self.assertEqual((code, out["drift"]), (0, True), out)

    def test_the_balance_is_the_accounts_own_figure_not_a_used_one(self):
        r = self.run_()
        r.save("account.json", {"data": {"credits_used": 5000, "credits": 3}})
        code, out = self.go(r)
        self.assertEqual((code, out["code"]), (6, "CREDITS_LOW"))

    def test_the_whole_catalogue_is_read_page_by_page(self):
        r = self.run_()
        late = json.loads((FIX / "poyo" / "catalogue" / "q-.json").read_text())[230]["model_id"]
        (r.dir / "recipe.md").write_text(f"Use {late} here.\n")
        code, out = r.cmr("audit-recipe", "recipe.md")
        self.assertEqual((code, out["drift"]), (0, True), out)
        cursors = [c[c.index("--cursor") + 1] for c in r.load_lines("calls.jsonl") if "--cursor" in c]
        self.assertEqual(cursors, ["MTAw", "MjAw", "MjMy"])  # the last page is empty: that is the end

    def test_credits_are_checked_before_a_paid_submission(self):
        r = self.run_()
        r.save("credits.json", 3)
        code, out = self.go(r)
        self.assertEqual((code, out["code"], out["price"]), (6, "CREDITS_LOW", 10.58))
        self.assertEqual(r.load("submits.json", []), [])


class ProviderShapes(RunCase):
    """The CLI's answers are checked for the fields the adapter reads before anything is paid for."""

    def go(self, r: Run) -> tuple[int, dict]:
        (r.dir / "prompt.txt").write_text("p")
        return r.cmr("generate-image", "--role", "scene-a", "--prompt-file", "prompt.txt")

    def recorded(self, name: str) -> dict:
        return json.loads((FIX / "poyo" / name).read_text())

    def assert_changed(self, out: dict, code: int, missing: str) -> None:
        self.assertEqual((code, out["code"], out["cli_version"]), (6, "PROVIDER_CLI_CHANGED", "0.1.24"), out)
        self.assertEqual(out["missing"], missing, out)
        self.assertIn("0.1.24", out["error"])
        self.assertIn(missing.split(": ", 1)[1], out["error"])

    def test_a_describe_without_its_schema_stops_before_anything_is_sent(self):
        r = self.run_()
        d = self.recorded("describe-gpt-image-2.6-flare.json")
        del d["input_schema"]
        r.save("describe-gpt-image-2.6-flare.json", d)
        code, out = self.go(r)
        self.assert_changed(out, code, "describe gpt-image-2.6-flare: input_schema")
        self.assertEqual(r.load("submits.json", []), [])

    def test_allowed_values_of_another_shape_stop_it(self):
        r = self.run_()
        d = self.recorded("describe-gpt-image-2.6-flare.json")
        d["input_schema"]["properties"]["size"]["enum"] = "9:16"
        r.save("describe-gpt-image-2.6-flare.json", d)
        code, out = self.go(r)
        self.assert_changed(out, code, "describe gpt-image-2.6-flare: input_schema.properties.size.enum")
        self.assertEqual(r.load("submits.json", []), [])

    def test_a_describe_without_its_pricing_stops_it(self):
        r = self.run_()
        d = self.recorded("describe-gpt-image-2.6-flare.json")
        del d["billing"]
        r.save("describe-gpt-image-2.6-flare.json", d)
        code, out = self.go(r)
        self.assert_changed(out, code, "describe gpt-image-2.6-flare: billing")
        self.assertEqual(r.load("submits.json", []), [])

    def test_a_catalogue_entry_without_its_id_stops_it(self):
        r = self.run_()
        items = self.recorded("catalogue/q-gpt.json")
        del items[0]["model_id"]
        r.save("models.json", items)
        code, out = self.go(r)
        self.assert_changed(out, code, "models: [0].model_id")
        self.assertEqual(r.load("submits.json", []), [])

    def test_a_balance_without_a_credits_figure_stops_it(self):
        r = self.run_()
        r.save("account.json", {"data": {"plan": "pro"}})
        code, out = self.go(r)
        self.assert_changed(out, code, "account: credits")
        self.assertEqual(r.load("submits.json", []), [])

    def test_a_task_status_of_another_shape_stops_it_and_the_task_stays_resumable(self):
        r = self.run_()
        r.queue({"raw": {"task_id": "TASK0001", "state": "succeeded"}},
                {"files": [str(image(r.dir / "render.png", (540, 960)))]})
        code, out = self.go(r)
        self.assert_changed(out, code, "task wait TASK0001: status")
        code, out = self.go(r)
        self.assertEqual(code, 0, out)
        self.assertEqual(len(r.load("submits.json", [])), 1)

    def test_a_cli_whose_version_cannot_be_read_is_not_used(self):
        r = self.run_()
        r.save("cli-version.json", "")
        code, out = self.go(r)
        self.assertEqual((code, out["code"], out["cli_version"]), (6, "PROVIDER_CLI_CHANGED", None), out)
        self.assertEqual(r.load("submits.json", []), [])

    def test_every_generated_asset_records_the_cli_version(self):
        r = self.run_()
        r.queue({"files": [str(image(r.dir / "render.png", (540, 960)))]})
        code, out = self.go(r)
        self.assertEqual(code, 0, out)
        self.assertEqual(r.records()[out["asset"]]["provider_cli"], "poyo 0.1.24")


# ── the owner's choice ──────────────────────────────────────────────────────────────────────────

class OfferAndApprove(RunCase):
    def candidate(self, r: Run) -> str:
        r.queue({"files": [str(image(r.dir / "render.png", (540, 960)))]})
        (r.dir / "prompt.txt").write_text("p")
        code, out = r.cmr("generate-image", "--role", "scene-a", "--prompt-file", "prompt.txt")
        self.assertEqual(code, 0, out)
        return out["asset"]

    def offer(self, r: Run, key: str) -> dict:
        code, out = r.cmr("offer", "--subject", key, "--choices", "approve,regenerate,stop")
        self.assertEqual(code, 0, out)
        return out

    def test_the_owners_button_approves_the_candidate(self):
        r = self.run_()
        key = self.candidate(r)
        offer = self.offer(r, key)
        r.reply(offer["choices"][0]["label"])
        code, out = r.cmr("record", "approve", "--asset", key, "--offer", offer["offer"])
        self.assertEqual(code, 0, out)
        rec = r.records()[f"asset:{SPEC}:scene-a"]
        self.assertEqual((rec["state"], rec["approval"]["message_id"]), ("approved", "m-owner"))
        # A scene needs no covers' progress record: the story Shorts step resumes from the scene records.
        self.assertNotIn(f"progress:{SPEC}:covers", r.records())

    def test_a_reply_that_is_not_the_button_approves_nothing(self):
        r = self.run_()
        key = self.candidate(r)
        offer = self.offer(r, key)
        r.reply("yes looks good")
        code, out = r.cmr("record", "approve", "--asset", key, "--offer", offer["offer"])
        self.assertEqual((code, out["code"]), (2, "OFFER_NOT_VERIFIED"))
        self.assertNotIn(f"asset:{SPEC}:scene-a", r.records())

    def test_a_file_the_tool_did_not_make_is_not_approved(self):
        r = self.run_()
        key = self.candidate(r)
        offer = self.offer(r, key)
        r.reply(offer["choices"][0]["label"])
        other = r.s3_put("projects/p/other.png", image(r.dir / "other.png", (1080, 1920)))
        code, out = r.cmr("record", "approve", "--asset", key, "--offer", offer["offer"], "--s3-key", other)
        self.assertEqual((code, out["code"]), (2, "NOT_THE_TOOLS_FILE"))

    def test_a_candidate_made_under_another_setting_text_is_not_approved(self):
        r = self.run_()
        key = self.candidate(r)
        offer = self.offer(r, key)
        r.reply(offer["choices"][0]["label"])
        r.setting("AI_IMAGE_MODEL_POLICY", "gpt-image-2.6-flare")  # the same model, other words: another setting
        code, out = r.cmr("record", "approve", "--asset", key, "--offer", offer["offer"])
        self.assertEqual((code, out["code"]), (2, "POLICY_MISMATCH"))

    def test_a_candidate_naming_a_model_its_setting_did_not_is_not_approved(self):
        r = self.run_()
        key = self.candidate(r)
        recs = r.load("records.json", {})
        recs[key]["data"]["model"] = "gpt-image-2.6-fixed"
        r.save("records.json", recs)
        offer = self.offer(r, key)
        r.reply(offer["choices"][0]["label"])
        code, out = r.cmr("record", "approve", "--asset", key, "--offer", offer["offer"])
        self.assertEqual((code, out["code"]), (2, "POLICY_MISMATCH"))

    def test_an_approved_file_is_replaced_only_by_the_candidate_its_regenerate_press_made(self):
        r = self.run_()
        first = self.candidate(r)
        stray = self.candidate(r)
        offer = self.offer(r, first)
        r.reply(offer["choices"][0]["label"])
        self.assertEqual(r.cmr("record", "approve", "--asset", first, "--offer", offer["offer"])[0], 0)
        code, regen = r.cmr("offer", "--subject", f"asset:{SPEC}:scene-a", "--choices", "regenerate,stop")
        self.assertEqual(code, 0, regen)
        r.reply(regen["choices"][0]["label"])
        r.queue({"files": [str(image(r.dir / "render2.png", (540, 960)))]})
        code, made = r.cmr("generate-image", "--role", "scene-a", "--prompt-file", "prompt.txt",
                           "--offer", regen["offer"])
        self.assertEqual(code, 0, made)
        for cand, want in ((stray, "NOT_REGENERATED"), (made["asset"], None), (made["asset"], "OFFER_USED")):
            choose = self.offer(r, cand)
            # The regenerate press stays the first reply after its own offer; the approval's press
            # is the first reply after this one.
            r.save("replies.json", [
                {"text": regen["choices"][0]["label"], "message_id": "m1", "author_id": "owner",
                 "created_at": choose["offered_at"]},
                {"text": choose["choices"][0]["label"], "message_id": "m2", "author_id": "owner",
                 "created_at": "9999-01-02T00:00:00Z"}])
            code, out = r.cmr("record", "approve", "--asset", cand, "--offer", choose["offer"],
                              "--replace-offer", regen["offer"])
            if want:
                self.assertEqual((code, out["code"]), (2, want), out)
            else:
                self.assertEqual(code, 0, out)
        self.assertEqual(r.records()[f"asset:{SPEC}:scene-a"]["candidate"], made["asset"])

    def test_scenes_are_approved_in_one_message_with_one_ok_and_a_redo_each(self):
        r = self.run_()
        keys = []
        for scene in ("scene-a", "scene-b"):
            r.queue({"files": [str(image(r.dir / f"{scene}.png", (540, 960)))]})
            (r.dir / "prompt.txt").write_text("p")
            keys.append(r.cmr("generate-image", "--role", scene, "--prompt-file", "prompt.txt")[1]["asset"])
        code, offer = r.cmr("offer", "--subject", keys[0], "--subject", keys[1], "--choices", "approve-all,regenerate")
        self.assertEqual(code, 0, offer)
        sent = r.load_lines("messages.jsonl")
        self.assertEqual(len(sent), 1)
        self.assertEqual([b["label"].split(" · ")[0] for b in sent[0]["buttons"]],
                         ["OK — approve all", "Redo scene-a #1", "Redo scene-b #1"])
        self.assertIn("made with gpt-image-2.6-flare", sent[0]["text"])
        r.reply(offer["choices"][0]["label"])
        for key in keys:
            code, out = r.cmr("record", "approve", "--asset", key, "--offer", offer["offer"])
            self.assertEqual(code, 0, out)
        for scene in ("scene-a", "scene-b"):
            self.assertEqual(r.records()[f"asset:{SPEC}:{scene}"]["state"], "approved")
        # A scene is no cover: the story Shorts step resumes from the scene records, not the covers' progress.
        self.assertNotIn(f"progress:{SPEC}:covers", r.records())

    def test_a_scheduled_run_asks_nothing(self):
        r = self.run_(who="schedule")
        code, out = r.cmr("offer", "--subject", f"asset:{SPEC}:scene-a:1", "--choices", "approve,stop")
        self.assertEqual((code, out["code"]), (2, "SCHEDULED_RUN"))
        self.assertFalse((r.state / "messages.jsonl").exists())

    def test_await_records_the_first_person_reply_and_its_choice(self):
        r = self.run_()
        key = self.candidate(r)
        offer = self.offer(r, key)
        r.reply(offer["choices"][2]["label"])
        code, out = r.cmr("await", "--offer", offer["offer"], "--timeout", "1")
        self.assertEqual((code, out["choice"]["action"]), (0, "stop"))
        self.assertEqual(r.records()[f"offer:{SPEC}:{offer['offer']}"]["choice"], "stop")


class Upscale(RunCase):
    """The per-file upscale offer, for a cover a destination needs larger (adoption: test_legacy_covers)."""

    def legacy(self, r: Run, size=(1920, 1080)) -> str:
        from release_media import measure
        path = image(r.dir / "old.png", size)
        m = measure.image(path)
        key = f"asset:{SPEC}:cover-16x9"
        r.put(key, {"v": 1, "role": "cover-16x9", "origin": "legacy", "state": "approved",
                    "s3_key": r.s3_put("projects/p/cover-16x9-old.png", path), "width": m["width"],
                    "height": m["height"], "bytes": m["bytes"], "sha256": m["sha256"],
                    "legacy_note": "made before the records", "approved_at": "2026-12-09"})
        return key

    def test_the_owners_upscale_fits_it_to_the_target_and_it_then_hands_off(self):
        r = self.run_()
        key = self.legacy(r)
        code, offer = r.cmr("offer", "--subject", key, "--choices", "upscale,stop")
        self.assertEqual(code, 0, offer)
        self.assertIn("×2.0 (Real-ESRGAN)", offer["choices"][0]["label"])
        r.reply(offer["choices"][0]["label"])
        code, out = r.cmr("upscale", "--offer", offer["offer"])
        self.assertEqual(code, 0, out)
        rec = r.records()[f"asset:{SPEC}:cover-16x9"]
        self.assertEqual((rec["origin"], rec["width"], rec["height"], rec["method"]["passes"]),
                         ("upscaled", 3840, 2160, 1))
        kept = r.records()[rec["source_asset"]]  # the file it was made from keeps its own record
        self.assertNotEqual(rec["source_asset"], f"asset:{SPEC}:cover-16x9")
        self.assertEqual((kept["origin"], kept["state"], kept["width"]), ("legacy", "replaced", 1920))
        code, out = r.cmr("stage", "--dest", "template-cover-16x9", "--asset", f"asset:{SPEC}:cover-16x9",
                          "--out", "out/c.png")
        self.assertEqual(code, 0, out)
        self.assertTrue((r.dir / "out" / "c.png").exists())
        self.assertEqual(r.records()[f"handoff:{SPEC}:template-cover-16x9"]["result"], "ok")

    def test_an_upscale_nobody_chose_is_refused(self):
        r = self.run_()
        key = self.legacy(r)
        _, offer = r.cmr("offer", "--subject", key, "--choices", "upscale,stop")
        r.reply(offer["choices"][1]["label"])
        code, out = r.cmr("upscale", "--offer", offer["offer"])
        self.assertEqual((code, out["code"]), (2, "OFFER_NOT_VERIFIED"))
        self.assertEqual(r.engine_log(), [])

    def test_the_owners_resample_fits_it_without_the_engine(self):
        r = self.run_(FAKE_ENGINE_BROKEN="1")
        key = self.legacy(r)
        code, offer = r.cmr("offer", "--subject", key, "--choices", "upscale,resample,stop")
        self.assertEqual(code, 0, offer)
        r.reply(offer["choices"][1]["label"])
        code, out = r.cmr("upscale", "--offer", offer["offer"])
        self.assertEqual(code, 0, out)
        rec = r.records()[f"asset:{SPEC}:cover-16x9"]
        self.assertEqual((rec["origin"], rec["width"], rec["method"]["engine"]), ("resampled", 3840, "lanczos"))
        self.assertEqual(r.engine_log(), [])


class Stage(RunCase):
    def approved(self, r: Run, path: Path) -> str:
        from release_media import measure
        m = measure.image(path)
        key = r.s3_put("projects/p/sq.png", path)
        r.put(f"asset:{SPEC}:cover-1x1-text", {
            "role": "cover-1x1-text", "origin": "overlaid", "state": "approved", "source_asset": "x",
            "s3_key": key, "width": m["width"], "height": m["height"], "bytes": m["bytes"], "sha256": m["sha256"],
            "approved_at": "2026-12-09", "v": 1})
        return f"asset:{SPEC}:cover-1x1-text"

    def test_a_square_that_meets_distrokid_is_written_where_the_upload_reads_it(self):
        r = self.run_()
        key = self.approved(r, image(r.dir / "sq.png", (3000, 3000)))
        code, out = r.cmr("stage", "--dest", "distrokid-cover", "--asset", key, "--out", "chat/cover.png")
        self.assertEqual(code, 0, out)
        self.assertLessEqual(out["measured"]["bytes"], 10_000_000)
        self.assertTrue((r.dir / out["out"]).exists())

    def test_a_destination_takes_only_its_own_roles(self):
        r = self.run_()
        key = self.approved(r, image(r.dir / "sq.png", (3000, 3000)))
        rec = r.records()[key]
        r.put(f"asset:{SPEC}:cover-1x1-clean", {**rec, "role": "cover-1x1-clean"})
        code, out = r.cmr("stage", "--dest", "distrokid-cover", "--asset", f"asset:{SPEC}:cover-1x1-clean",
                          "--out", "chat/cover.png")
        self.assertEqual((code, out["code"]), (2, "STAGE_ROLE"))

    def test_a_file_made_from_a_render_under_another_setting_is_not_handed_off(self):
        r = self.run_()
        key = self.approved(r, image(r.dir / "sq.png", (3000, 3000)))
        clean = {**r.records()[key], "role": "cover-1x1-clean", "origin": "generated", "model": "nano-banana-3",
                 "policy": {"key": "AI_IMAGE_MODEL_POLICY", "text": "nano banana", "model": "nano-banana-3"},
                 "provider_task_id": "t", "provider_cli": "poyo 0.1.24"}
        clean.pop("source_asset")
        r.put(f"asset:{SPEC}:cover-1x1-clean", clean)
        r.put(key, {**r.records()[key], "source_asset": f"asset:{SPEC}:cover-1x1-clean"})
        code, out = r.cmr("stage", "--dest", "distrokid-cover", "--asset", key, "--out", "chat/cover.png")
        self.assertEqual((code, out["code"]), (2, "POLICY_MISMATCH"))
        self.assertFalse((r.dir / "chat").exists())

    def test_ten_megabytes_is_ten_million_bytes(self):
        from release_media.destinations import DESTINATIONS
        self.assertEqual(DESTINATIONS["distrokid-cover"].max_bytes, 10_000_000)
        self.assertEqual(DESTINATIONS["youtube-thumbnail"].max_bytes, 2_000_000)

    def test_a_jpeg_the_tool_writes_keeps_full_colour_resolution(self):
        from PIL import Image, JpegImagePlugin
        r = self.run_()
        key = self.approved(r, image(r.dir / "sq.png", (3000, 3000)))
        code, out = r.cmr("stage", "--dest", "distrokid-cover", "--asset", key, "--out", "chat/cover.jpg")
        self.assertEqual(code, 0, out)
        with Image.open(r.dir / out["out"]) as im:
            self.assertEqual((im.format, JpegImagePlugin.get_sampling(im)), ("JPEG", 0))
            self.assertIn("icc_profile", im.info)

    def test_grayscale_is_not_rgb(self):
        from release_media.destinations import DESTINATIONS, failures
        m = {"width": 3000, "height": 3000, "format": "PNG", "mode": "L", "alpha": False, "bytes": 1}
        self.assertTrue(any("not RGB" in f for f in failures(DESTINATIONS["distrokid-cover"], m)))

    def test_transparency_in_any_mode_counts_as_alpha(self):
        from PIL import Image
        from release_media import measure
        r = self.run_()
        im = Image.new("RGB", (10, 10))
        im.info["transparency"] = (0, 0, 0)
        im.save(r.dir / "t.png", transparency=(0, 0, 0))
        self.assertTrue(measure.image(r.dir / "t.png")["alpha"])

    def test_a_square_with_alpha_is_refused_and_nothing_is_written(self):
        r = self.run_()
        key = self.approved(r, image(r.dir / "sq.png", (3000, 3000), "RGBA"))
        code, out = r.cmr("stage", "--dest", "distrokid-cover", "--asset", key, "--out", "chat/cover.png")
        self.assertEqual((code, out["code"]), (5, "STAGE_REFUSED"))
        self.assertFalse((r.dir / "chat").exists())
        self.assertNotIn(f"handoff:{SPEC}:distrokid-cover", r.records())


# ── the overlay ─────────────────────────────────────────────────────────────────────────────────

class Overlay(RunCase):
    """V9: the moved overlay draws exactly what the step-3 pin drew."""

    def test_the_skills_overlay_draws_the_pinned_scripts_pixels(self):
        from PIL import Image, ImageChops
        r = self.run_()
        clean = image(r.dir / "clean.png", (3000, 3000))
        legacy = r.dir / "legacy.png"
        subprocess.run([sys.executable, str(FIX / "legacy-overlay" / "overlay-cover-text.py"), str(clean),
                        str(legacy), "PERFORMER NAME", str(FIX / "legacy-overlay" / "BebasNeue.ttf")], check=True)
        from release_media import measure
        m = measure.image(clean)
        key = r.s3_put("projects/p/clean.png", clean)
        r.put(f"asset:{SPEC}:cover-1x1-clean", {
            "role": "cover-1x1-clean", "origin": "legacy", "state": "approved", "s3_key": key,
            "width": 3000, "height": 3000, "bytes": m["bytes"], "sha256": m["sha256"], "legacy_note": "n",
            "approved_at": "2026-12-09", "v": 1})
        r.env["ARTIST"] = "PERFORMER NAME"
        code, out = r.cmr("overlay", "--asset", f"asset:{SPEC}:cover-1x1-clean", "--text-env", "ARTIST")
        self.assertEqual(code, 0, out)
        with Image.open(legacy) as a, Image.open(out["local_file"]) as b:
            self.assertEqual((a.size, a.mode), (b.size, b.mode))
            self.assertIsNone(ImageChops.difference(a.convert("RGB"), b.convert("RGB")).getbbox())
            # What the pinned script drew when it was read once, under the platform's own Pillow
            # (SOURCE.json, "output"): the same pixels, not only the same script.
            made = json.loads((FIX / "legacy-overlay" / "SOURCE.json").read_text())["output"]
            self.assertEqual(hashlib.sha256(b.tobytes()).hexdigest(), made["pixels_sha256"])

    def test_a_candidates_preview_is_drawn_and_recorded_nowhere(self):
        r = self.run_()
        clean = image(r.dir / "clean.png", (3000, 3000))
        from release_media import measure
        m = measure.image(clean)
        key = r.s3_put("projects/p/clean.png", clean)
        cand = {"role": "cover-1x1-clean", "origin": "generated", "state": "candidate", "s3_key": key,
                "width": 3000, "height": 3000, "bytes": m["bytes"], "sha256": m["sha256"], "model": "gpt-image-2.6-flare",
                "policy": {"key": "AI_IMAGE_MODEL_POLICY", "text": "GPT Image 2.6 flare", "model": "gpt-image-2.6-flare"},
                "provider_task_id": "t", "provider_cli": "poyo 0.1.24", "v": 1}
        r.put(f"asset:{SPEC}:cover-1x1-clean:1", cand)
        r.env["ARTIST"] = "PERFORMER NAME"
        code, out = r.cmr("overlay", "--asset", f"asset:{SPEC}:cover-1x1-clean:1", "--text-env", "ARTIST")
        self.assertEqual((code, out["code"]), (2, "OVERLAY_SOURCE"))
        code, out = r.cmr("overlay", "--asset", f"asset:{SPEC}:cover-1x1-clean:1", "--text-env", "ARTIST", "--preview")
        self.assertEqual(code, 0, out)
        self.assertTrue(Path(out["local_file"]).exists())
        self.assertEqual(sorted(r.records()), [f"asset:{SPEC}:cover-1x1-clean:1"])

    def test_the_moved_files_are_the_pins_byte_for_byte(self):
        source = json.loads((FIX / "legacy-overlay" / "SOURCE.json").read_text())["files"]
        from release_media.measure import sha256
        self.assertEqual(sha256(SKILL / "scripts" / "overlay-cover-text.py"), source["overlay-cover-text.py"]["sha256"])
        self.assertEqual(sha256(SKILL / "assets" / "BebasNeue.ttf"), source["BebasNeue.ttf"]["sha256"])


class Rendered(RunCase):
    def approved_cover(self, r: Run) -> str:
        r.put(f"asset:{SPEC}:cover-16x9", {"role": "cover-16x9", "origin": "legacy", "state": "approved",
                                            "s3_key": "k", "sha256": "x", "bytes": 1, "width": 3840, "height": 2160,
                                            "legacy_note": "n", "approved_at": "2026-12-09", "v": 1})
        return f"asset:{SPEC}:cover-16x9"

    def test_a_template_render_is_measured_and_recorded_from_its_approved_sources(self):
        r = self.run_()
        src = self.approved_cover(r)
        video = r.dir / "16x9.mp4"
        video.write_text(json.dumps({"width": 1920, "height": 1080, "fps": "60/1", "duration": 185}))
        code, out = r.cmr("record", "rendered", "--role", "video-16x9", "--file", str(video), "--source", src)
        self.assertEqual(code, 0, out)
        rec = r.records()[f"asset:{SPEC}:video-16x9"]
        self.assertEqual((rec["origin"], rec["fps"], rec["approval"]), ("rendered", 60.0, {"derived_from": [src]}))

    def test_a_render_below_its_floor_is_refused_to_be_re_rendered(self):
        r = self.run_()
        src = self.approved_cover(r)
        video = r.dir / "16x9.mp4"
        video.write_text(json.dumps({"width": 1280, "height": 720, "fps": "60/1", "duration": 185}))
        code, out = r.cmr("record", "rendered", "--role", "video-16x9", "--file", str(video), "--source", src)
        self.assertEqual((code, out["code"]), (5, "BELOW_FLOOR"))
        self.assertNotIn(f"asset:{SPEC}:video-16x9", r.records())

    def test_a_story_short_is_checked_against_its_own_destination_whatever_its_frame_rate(self):
        r = self.run_()
        short = r.dir / "short-30.mp4"
        short.write_text(json.dumps({"width": 1080, "height": 1920, "fps": "24/1", "duration": 30}))
        code, out = r.cmr("check", str(short), "--role", "short-9x16-story", "--dest", "youtube-short-9x16")
        self.assertEqual((code, out.get("ok")), (0, True), out)
        short.write_text(json.dumps({"width": 720, "height": 1280, "fps": "24/1", "duration": 30}))
        code, out = r.cmr("check", str(short), "--role", "short-9x16-story", "--dest", "youtube-short-9x16")
        self.assertEqual((code, out["code"]), (5, "CHECK_FAILED"), out)


# ── the answer ──────────────────────────────────────────────────────────────────────────────────

class Answer(RunCase):
    """Whatever goes wrong, stdout is one JSON document the agent can read."""

    def test_a_usage_error_is_a_json_refusal(self):
        r = self.run_()
        code, out = r.cmr("generate-image", "--role")
        self.assertEqual((code, out["ok"], out["code"]), (2, False, "USAGE"))

    def test_an_unexpected_error_is_a_json_answer_with_its_own_exit_code(self):
        r = self.run_()
        code, out = r.cmr("generate-image", "--role", "scene-a", "--prompt-file", "missing.txt")
        self.assertEqual((code, out["ok"], out["code"]), (3, False, "INTERNAL_ERROR"))
        self.assertIn("FileNotFoundError", out["error"])
        (r.dir / "in.json").write_text("{not json")  # noqa: the input file is broken on purpose
        code, out = r.cmr("generate-music", "--input-file", "in.json")
        self.assertEqual((code, out["code"]), (3, "INTERNAL_ERROR"))


# ── reading and auditing ────────────────────────────────────────────────────────────────────────

class Reading(RunCase):
    def test_a_record_the_tool_would_not_write_is_listed_with_its_reason_not_returned(self):
        r = self.run_()
        r.put(f"asset:{SPEC}:cover-16x9", {"role": "cover-16x9", "model": "nano-banana-pro", "v": 1})
        code, out = r.cmr("query", f"asset:{SPEC}:")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["records"], [])
        self.assertIn("missing origin", out["refused"][0]["reason"])

    def test_audit_recipe_finds_a_model_and_a_size_flag_in_the_recipe(self):
        r = self.run_()
        (r.dir / "design.md").write_text('Generate with gpt-image-2.6-flare.\nSet "size": "2880x2880".\nClean line.\n')
        code, out = r.cmr("audit-recipe", "design.md")
        self.assertEqual(code, 0, out)
        self.assertEqual([f["line"] for f in out["findings"]], [1, 2])
        (r.dir / "named.md").write_text("Call poyo describe first.\nPOYO_API_KEY must be set.\n")
        self.assertEqual([f["found"] for f in r.cmr("audit-recipe", "named.md")[1]["findings"]],
                         [["provider-name"], ["provider-name"]])
        (r.dir / "clean.md").write_text("Generate media only through the release-media skill.\n"
                                        "Run `cmr.py generate-music`; timestamps: `cmr.py lyrics-timestamps`.\n")
        self.assertFalse(r.cmr("audit-recipe", "clean.md")[1]["drift"])


if __name__ == "__main__":
    unittest.main()
