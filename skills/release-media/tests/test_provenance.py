"""`cmr.py artifacts` and `verify-artifacts`: every file a run hands over says how it was made.

Why these tests. A run's details showed files and nothing of their making, so the owner could not tell
a file this run generated from one an earlier run made, one adopted from before the records, or one
upscaled. The tool builds two more files from its own validated records, `provenance.md` for the owner
and `provenance.json` for any reader; the run's summary is left exactly as the step writes it. The
validator rebuilds both and compares, so an edited, dropped or added row is caught.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_release_media import RUN_ID, SPEC, Run, RunCase, image  # noqa: E402

THIS_CHAT = "22222222-2222-4222-8222-222222222222"
RUN_START = "2026-12-09T10:00:00.000Z"
POLICY = {"key": "AI_IMAGE_MODEL_POLICY", "text": "GPT Image 2.6 flare", "model": "gpt-image-2.6-flare"}


class ProvRun(Run):
    def __init__(self, **kw):
        super().__init__(run_started_at=RUN_START, **kw)

    def asset(self, role: str, size: tuple[int, int], key: str | None = None, **fields) -> str:
        from release_media import measure
        path = image(self.dir / f"{role}-{len(fields)}.png", size)
        m = measure.image(path)
        s3 = self.s3_put(f"projects/p/{role}-{size[0]}.png", path)
        key = key or f"asset:{SPEC}:{role}"
        self.put(key, {"v": 1, "role": role, "state": "approved", "s3_key": s3, "width": m["width"],
                       "height": m["height"], "bytes": m["bytes"], "sha256": m["sha256"],
                       "approved_at": "2026-12-09T10:30:00.000Z", **fields})
        return key


GENERATED = dict(origin="generated", model="gpt-image-2.6-flare", policy=POLICY, provider_task_id="t1",
                 provider_cli="cli 1.0")


class ProvCase(RunCase):
    def prov_run(self) -> ProvRun:
        r = ProvRun()
        self.addCleanup(r.close)
        return r

    def every_origin(self, r: ProvRun) -> list[str]:
        legacy = r.asset("cover-16x9", (1376, 768), key=f"asset:{SPEC}:cover-16x9:1", origin="legacy",
                         state="candidate", legacy_note="made before the records",
                         legacy={"model": "nano-banana-pro", "run_id": "run-old", "filename": "cover-16x9.png"})
        return [
            r.asset("scene-a", (1080, 1920), **GENERATED, made_in={"chat_id": THIS_CHAT, "run_id": RUN_ID, "run_started_at": RUN_START}),
            r.asset("scene-b", (1080, 1920), **GENERATED,
                    made_in={"chat_id": THIS_CHAT, "run_id": "66666666-0000-4000-8000-000000000066", "run_started_at": "2026-12-01T09:00:00.000Z"}),
            r.asset("cover-1x1-clean", (3000, 3000), origin="legacy", legacy_note="made before the records",
                    legacy={"model": "nano-banana-pro", "run_id": "run-old", "filename": "cover-1x1.png"}),
            r.asset("cover-16x9", (3840, 2160), origin="upscaled", source_asset=legacy,
                    method={"engine": "realesrgan-x4plus+lanczos", "factor": 2.81, "passes": 1}),
            r.asset("cover-9x16", (2160, 3840), origin="resampled", source_asset=legacy,
                    method={"engine": "lanczos", "factor": 2.81, "passes": 0}),
            r.asset("cover-1x1-text", (3000, 3000), origin="overlaid", source_asset=f"asset:{SPEC}:cover-1x1-clean"),
            r.asset("video-16x9", (1920, 1080), origin="rendered", source_asset=f"asset:{SPEC}:cover-16x9",
                    sources=[f"asset:{SPEC}:cover-16x9"]),
        ]

    def built(self, r: ProvRun, keys: list[str], *extra: str) -> dict:
        args = [x for k in keys for x in ("--asset", k)]
        code, out = r.cmr("artifacts", *args, *extra, "--out", "artifacts.json")
        self.assertEqual(code, 0, out)
        return json.loads((r.dir / "artifacts.json").read_text())


class Build(ProvCase):
    def test_each_origin_gets_its_row(self):
        r = self.prov_run()
        doc = self.built(r, self.every_origin(r))
        names = [f["filename"] for f in doc["created_files"]]
        self.assertIn("provenance.md", names)
        self.assertIn("provenance.json", names)
        prov = json.loads(Path(next(f["localPath"] for f in doc["created_files"]
                                    if f["filename"] == "provenance.json")).read_text())
        rows = {row["role"]: row for row in prov["rows"]}
        self.assertEqual(rows["scene-a"]["origin"], "generated in this run")
        self.assertEqual((rows["scene-a"]["model"], rows["scene-a"]["option"], rows["scene-a"]["setting_key"],
                          rows["scene-a"]["setting_text"]),
                         ("gpt-image-2.6-flare", "default", "AI_IMAGE_MODEL_POLICY", "GPT Image 2.6 flare"))
        self.assertEqual(rows["scene-b"]["origin"], "generated in an earlier run")
        self.assertEqual(rows["cover-1x1-clean"]["origin"], "adopted (made before the records)")
        self.assertIn("nano-banana-pro", rows["cover-1x1-clean"]["made_from"])
        self.assertEqual(rows["cover-16x9"]["origin"], "upscaled")
        self.assertEqual(rows["cover-16x9"]["engine"], "Real-ESRGAN x4plus + Lanczos, ×2.81")
        self.assertIn("nano-banana-pro", rows["cover-16x9"]["made_from"])
        self.assertEqual((rows["cover-9x16"]["origin"], rows["cover-9x16"]["engine"]), ("resampled", "Lanczos, ×2.81"))
        self.assertEqual(rows["cover-1x1-text"]["origin"], "overlaid")
        self.assertEqual(rows["video-16x9"]["origin"], "rendered locally")
        md = Path(next(f["localPath"] for f in doc["created_files"] if f["filename"] == "provenance.md")).read_text()
        self.assertIn("| scene-a", md)
        self.assertIn("generated in this run", md)

    def test_the_summary_is_passed_through_untouched(self):
        r = self.prov_run()
        summary = "## Covers\n\nApproved: 16:9, 9:16.\n\n| a | b |\n"
        (r.dir / "summary.md").write_text(summary)
        doc = self.built(r, self.every_origin(r)[:1], "--summary-file", "summary.md")
        self.assertEqual(doc["summary"], summary)
        doc = self.built(r, self.every_origin(r)[:1])
        self.assertNotIn("summary", doc)

    def test_a_file_the_agent_wrote_is_named_as_such(self):
        r = self.prov_run()
        (r.dir / "lyrics.txt").write_text("la la")
        doc = self.built(r, [], "--file", "lyrics.txt")
        prov = json.loads(Path(next(f["localPath"] for f in doc["created_files"]
                                    if f["filename"] == "provenance.json")).read_text())
        self.assertEqual(prov["rows"][0]["origin"], "written by the agent; not generated media")

    def test_a_record_the_tool_would_not_write_is_refused(self):
        r = self.prov_run()
        key = r.asset("scene-a", (1080, 1920), origin="generated", model="x")  # no policy, no task
        code, out = r.cmr("artifacts", "--asset", key, "--out", "artifacts.json")
        self.assertEqual((code, out["code"]), (2, "RECORD_REFUSED"))
        self.assertFalse((r.dir / "artifacts.json").exists())

    def test_a_stored_file_that_is_not_the_records_is_refused(self):
        r = self.prov_run()
        key = self.every_origin(r)[0]
        recs = r.load("records.json", {})
        (r.state / "s3" / recs[key]["data"]["s3_key"]).write_bytes(b"not the file")
        code, out = r.cmr("artifacts", "--asset", key, "--out", "artifacts.json")
        self.assertEqual((code, out["code"]), (2, "NOT_THE_TOOLS_FILE"))

    def test_a_file_made_under_another_setting_text_is_refused(self):
        r = self.prov_run()
        key = self.every_origin(r)[0]
        r.setting("AI_IMAGE_MODEL_POLICY", "gpt-image-2.6-flare")
        code, out = r.cmr("artifacts", "--asset", key, "--out", "artifacts.json")
        self.assertEqual((code, out["code"]), (2, "POLICY_MISMATCH"))


class Verify(ProvCase):
    def test_the_tools_own_output_passes(self):
        r = self.prov_run()
        self.built(r, self.every_origin(r))
        code, out = r.cmr("verify-artifacts", "artifacts.json")
        self.assertEqual((code, out["verified"]), (0, True))

    def test_an_edited_removed_or_added_row_or_a_missing_file_fails(self):
        def tamper_md(path: Path) -> None:
            path.write_text(path.read_text().replace("generated in this run", "generated in an earlier run"))

        def drop_row(path: Path) -> None:
            doc = json.loads(path.read_text())
            doc["rows"] = doc["rows"][1:]
            path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n")

        def add_row(path: Path) -> None:
            path.write_text(path.read_text() + "| extra | row |\n")

        for name, change in (("provenance.md", tamper_md), ("provenance.json", drop_row), ("provenance.md", add_row),
                             ("provenance.json", lambda p: p.unlink())):
            r = self.prov_run()
            doc = self.built(r, self.every_origin(r))
            change(Path(next(f["localPath"] for f in doc["created_files"] if f["filename"] == name)))
            code, out = r.cmr("verify-artifacts", "artifacts.json")
            self.assertEqual((code, out["code"]), (2, "PROVENANCE_DIFFERS"), name)

    def test_files_built_in_another_run_fail_whatever_they_say_of_themselves(self):
        r = self.prov_run()
        self.built(r, self.every_origin(r))
        task = r.dir / "current-task.md"
        task.write_text(task.read_text().replace(RUN_ID, "77777777-0000-4000-8000-000000000077"))  # another run
        code, out = r.cmr("verify-artifacts", "artifacts.json")
        self.assertEqual((code, out["code"]), (2, "PROVENANCE_DIFFERS"), out)
        self.assertIn("not in this run", out["error"])

    def test_artifacts_without_the_provenance_files_fail(self):
        r = self.prov_run()
        doc = self.built(r, self.every_origin(r)[:1])
        doc["created_files"] = [f for f in doc["created_files"] if not f["filename"].startswith("provenance.")]
        (r.dir / "artifacts.json").write_text(json.dumps(doc))
        code, out = r.cmr("verify-artifacts", "artifacts.json")
        self.assertEqual((code, out["code"]), (2, "PROVENANCE_DIFFERS"))


class MadeIn(ProvCase):
    def test_every_recorded_asset_names_the_chat_and_run_that_made_it(self):
        r = self.prov_run()
        r.queue({"files": [str(image(r.dir / "render.png", (540, 960)))]})
        (r.dir / "prompt.txt").write_text("p")
        code, out = r.cmr("generate-image", "--role", "scene-a", "--prompt-file", "prompt.txt")
        self.assertEqual(code, 0, out)
        self.assertEqual(r.records()[out["asset"]]["made_in"], {"chat_id": THIS_CHAT, "run_id": RUN_ID, "run_started_at": RUN_START})


if __name__ == "__main__":
    unittest.main()
