"""Covers made before the records: adopted only when they pass, and otherwise put to the owner.

Why these tests. Adoption used to approve every old file it found, below its floor too, by a name rule
that mislabelled squares and previews, and it broke once a scene had been recorded. Now a file is
adopted only when it passes its role's check and the image setting's model made it; for a release that
is not out, every other cover is put to the owner once, per release, with what each choice costs, and
nothing is generated, upscaled or kept before every cover has an answer found in the chat. Outside
"Create cover images" such a cover waits and its use is refused. A release that is out gets no choice.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_release_media import CMR, SPEC, Run, RunCase, image  # noqa: E402

COVER_STEP = "Create cover images"
VIDEO_STEP = "Create music videos"
THIS_CHAT = "22222222-2222-4222-8222-222222222222"
COVER_CHAT = "77777777-7777-4777-8777-777777777777"
COVER_RUN = "66666666-6666-4666-8666-666666666666"
FAR = "9999-12-31T23:59:59.000Z"
SCAN_KEY = f"publish-scan:{SPEC}"
# Shapes and sizes found on the box: three covers below their floor beside two passing squares, and a
# set that passes everywhere. The models are the old ones; the setting resolves to another.
UNDERSIZED = {"cover-1x1-clean.png": (3000, 3000), "cover-1x1-text.png": (3000, 3000),
              "cover-16x9.png": (1376, 768), "cover-9x16.png": (768, 1376), "cover-9x16-preview.png": (768, 1376)}
PASSING = {"cover-1x1-clean.png": (3000, 3000), "cover-1x1-text.png": (3000, 3000),
           "cover-16x9.png": (2752, 1536), "cover-9x16.png": (1536, 2752), "cover-9x16-preview.png": (1536, 2752)}
SETTING_MODEL = "gpt-image-2.6-flare"  # what "GPT Image 2.6 flare" resolves to in the recorded catalogue


def legacy(r: Run, files: dict[str, tuple[int, int]], *, model: str | None = "nano-banana-pro",
           chat: str = THIS_CHAT, latest: dict | None = None, found: int | None = None,
           spec: str = SPEC) -> None:
    arts = []
    for name, size in files.items():
        path = image(r.dir / name, size)
        arts.append({"type": "file", "filename": name, "s3Key": r.s3_put(f"projects/p/old/{name}", path),
                     "size": path.stat().st_size})
    inst = {"specId": spec, "chatId": chat, "run": {"id": COVER_RUN, "status": "completed",
                                                    "specTemplateRevisionId": "rev-old"},
            "latestRun": latest or {"id": COVER_RUN, "status": "completed"}, "artifacts": arts}
    r.save("artifacts.json", {"instances": [inst], "instancesFound": found or 1, "instancesReturned": 1})
    if model:
        r.put(f"covers:{spec}", {"model": model})


def scanned(r: Run, *, public: list | None = None, scheduled: list | None = None, dk: str = "absent",
            youtube: bool = True, as_of: str = FAR) -> None:
    yt = {"verified": True, "as_of": as_of, "public": public or [], "scheduled": scheduled or [], "private": [],
          "publications": [], "title_tokens": ["night", "bus"]}  # read under the release's bound title
    r.put(SCAN_KEY, {"v": 1, "generation": 1, **({"youtube": yt} if youtube else {}),
                     "distrokid": {"state": dk, "as_of": as_of, "title_tokens": ["night", "bus"],
                                   **({"albumuuid": "A1A1A1A1", "release_date": "2026-02-27"}
                                      if dk not in ("absent", "not verified") else {})}})


def report(r: Run) -> dict[str, dict]:
    return {e["role"] or e["filename"]: e for e in r.records()[f"progress:{SPEC}:covers"]["legacy_report"]}


class LegacyCase(RunCase):
    def cover_run(self, files=UNDERSIZED, **kw) -> Run:
        r = self.run_(title=COVER_STEP)
        legacy(r, files, **kw)
        scanned(r)
        return r

    def offered(self, r: Run) -> dict:
        code, out = r.cmr("offer", "--legacy-covers")
        self.assertEqual(code, 0, out)
        return out

    def label(self, offer: dict, role: str, action: str) -> str:
        return next(c["label"] for c in offer["choices"] if c["subject"] == role and c["action"] == action)


class Adoption(LegacyCase):
    def test_an_out_release_adopts_what_passes_and_reports_the_rest(self):
        r = self.run_(title=COVER_STEP)
        legacy(r, UNDERSIZED)
        scanned(r, public=[{"video_id": "aaaaaaaaaa1", "format": "long", "published_at": "2026-02-28T00:00:00Z"}])
        code, out = r.cmr("adopt")
        self.assertEqual(code, 0, out)
        recs = r.records()
        for role in ("cover-1x1-clean", "cover-1x1-text"):
            rec = recs[f"asset:{SPEC}:{role}"]
            self.assertEqual((rec["origin"], rec["state"], rec["legacy"]["model"], rec["legacy"]["run_id"]),
                             ("legacy", "approved", "nano-banana-pro", COVER_RUN))
        for role in ("cover-16x9", "cover-9x16", "cover-9x16-preview"):
            self.assertNotIn(f"asset:{SPEC}:{role}", recs)
            self.assertEqual(report(r)[role]["status"], "failed")
            self.assertIn("below the floor", report(r)[role]["reason"])
        self.assertFalse(any("below_floor" in v for v in recs.values()))
        self.assertEqual(r.messages(), [])

    def test_a_release_not_yet_read_on_both_platforms_adopts_nothing(self):
        r = self.run_(title=COVER_STEP)
        legacy(r, UNDERSIZED)
        scanned(r, youtube=False)
        code, out = r.cmr("adopt")
        self.assertEqual((code, out["code"]), (2, "EXPOSURE_NOT_VERIFIED"))
        self.assertFalse(any(k.startswith(f"asset:{SPEC}:cover-") for k in r.records()))

    def test_covers_made_by_the_settings_model_are_adopted_without_asking(self):
        r = self.cover_run(PASSING, model=SETTING_MODEL)
        code, out = r.cmr("adopt")
        self.assertEqual(code, 0, out)
        recs = r.records()
        self.assertEqual(sorted(k for k in recs if k.startswith(f"asset:{SPEC}:cover-")),
                         sorted(f"asset:{SPEC}:{x}" for x in ("cover-1x1-clean", "cover-1x1-text", "cover-16x9",
                                                               "cover-9x16", "cover-9x16-preview")))
        self.assertEqual(recs[f"progress:{SPEC}:covers"]["stage"], "done")

    def test_adoption_after_a_scene_merges_the_progress_record(self):
        r = self.cover_run(PASSING, model=SETTING_MODEL)
        r.put(f"progress:{SPEC}:covers", {"v": 1, "stage": "concept", "approved": {"scene-a": f"asset:{SPEC}:scene-a"}})
        r.put(f"asset:{SPEC}:scene-a", {"v": 1, "role": "scene-a", "origin": "rendered", "state": "approved",
                                        "source_asset": "x", "s3_key": "k", "sha256": "s", "bytes": 1, "width": 1080,
                                        "height": 1920, "approved_at": "2026-12-01"})
        code, out = r.cmr("adopt")
        self.assertEqual(code, 0, out)
        progress = r.records()[f"progress:{SPEC}:covers"]
        self.assertEqual(progress["approved"]["scene-a"], f"asset:{SPEC}:scene-a")
        self.assertEqual(progress["approved"]["cover-16x9"], f"asset:{SPEC}:cover-16x9")
        self.assertEqual(progress["stage"], "done")

    def test_adoption_runs_once_and_a_second_need_writes_nothing(self):
        r = self.cover_run(PASSING, model=SETTING_MODEL)
        self.assertEqual(r.cmr("query", f"asset:{SPEC}:cover-")[0], 0)
        before = r.load("records.json", {})
        code, out = r.cmr("query", f"asset:{SPEC}:cover-")
        self.assertEqual((code, len(out["records"])), (0, 5))
        self.assertEqual(r.load("records.json", {}), before)
        code, out = r.cmr("adopt")
        self.assertEqual((code, out["code"]), (2, "ALREADY_ADOPTED"))

    def test_two_adopters_end_with_one_set_of_records(self):
        r = self.cover_run(PASSING, model=SETTING_MODEL)
        code, first = r.cmr("adopt", "--dry-run")
        self.assertEqual(code, 0, first)
        other = {"v": 1, "role": "cover-16x9", "origin": "legacy", "state": "approved", "s3_key": "other",
                 "sha256": "other", "bytes": 1, "width": 2752, "height": 1536, "legacy_note": "another adopter",
                 "approved_at": "2026-12-09"}
        r.save("race.json", {f"asset:{SPEC}:cover-16x9": other})
        code, out = r.cmr("adopt")
        self.assertEqual(code, 0, out)
        self.assertEqual(r.records()[f"asset:{SPEC}:cover-16x9"]["s3_key"], "other")  # the first writer's stands

    def test_scenes_no_longer_block_adoption(self):
        r = self.cover_run(PASSING, model=SETTING_MODEL)
        r.put(f"asset:{SPEC}:scene-a", {"v": 1, "role": "scene-a", "origin": "rendered", "state": "approved",
                                        "source_asset": "x", "s3_key": "k", "sha256": "s", "bytes": 1, "width": 1080,
                                        "height": 1920, "approved_at": "2026-12-01"})
        self.assertEqual(r.cmr("adopt")[0], 0)

    def test_the_whole_window_of_instances_is_read(self):
        r = self.cover_run(PASSING, model=SETTING_MODEL)
        r.cmr("adopt", "--dry-run")
        self.assertIn("100", r.load_lines("list-step-artifacts.jsonl")[0])

    def test_a_window_that_misses_this_release_is_refused(self):
        r = self.run_(title=COVER_STEP)
        legacy(r, PASSING, spec="99999999-9999-4999-8999-999999999999", found=140)
        scanned(r)
        code, out = r.cmr("adopt")
        self.assertEqual((code, out["code"]), (2, "ADOPT_SCAN_INCOMPLETE"))

    def test_a_newer_cover_run_in_flight_is_refused(self):
        r = self.run_(title=VIDEO_STEP)
        legacy(r, PASSING, chat=COVER_CHAT, latest={"id": "88888888-8888-4888-8888-888888888888", "status": "running"})
        scanned(r)
        code, out = r.cmr("adopt")
        self.assertEqual((code, out["code"]), (2, "COVER_RUN_ACTIVE"))

    def test_the_cover_steps_own_run_is_not_a_run_in_flight(self):
        r = self.cover_run(PASSING, model=SETTING_MODEL,
                           latest={"id": "88888888-8888-4888-8888-888888888888", "status": "running"})
        self.assertEqual(r.cmr("adopt")[0], 0)

    def test_a_file_whose_size_is_not_the_platforms_is_not_adopted(self):
        r = self.cover_run(PASSING, model=SETTING_MODEL)
        listed = r.load("artifacts.json", {})
        listed["instances"][0]["artifacts"][2]["size"] += 1
        r.save("artifacts.json", listed)
        code, out = r.cmr("adopt")
        self.assertEqual(code, 0, out)
        self.assertNotIn(f"asset:{SPEC}:cover-16x9", r.records())
        self.assertIn("size", report(r)["cover-16x9"]["reason"])

    def test_an_unresolved_name_is_reported_never_guessed(self):
        r = self.cover_run({**PASSING, "cover-16x9-v2.png": (2752, 1536)}, model=SETTING_MODEL)
        code, out = r.cmr("adopt")
        self.assertEqual(code, 0, out)
        self.assertNotIn(f"asset:{SPEC}:cover-16x9", r.records())
        self.assertEqual(report(r)["cover-16x9-v2.png"]["status"], "unresolved")

    def test_a_scene_approval_does_not_make_a_covers_progress_record(self):
        r = self.run_()
        r.queue({"files": [str(image(r.dir / "render.png", (540, 960)))]})
        (r.dir / "prompt.txt").write_text("p")
        code, out = r.cmr("generate-image", "--role", "scene-a", "--prompt-file", "prompt.txt")
        self.assertEqual(code, 0, out)
        code, offer = r.cmr("offer", "--subject", out["asset"], "--choices", "approve,stop")
        r.reply(offer["choices"][0]["label"])
        self.assertEqual(r.cmr("record", "approve", "--asset", out["asset"], "--offer", offer["offer"])[0], 0)
        self.assertNotIn(f"progress:{SPEC}:covers", r.records())


class Classes(LegacyCase):
    def test_each_cover_gets_the_choices_its_class_allows(self):
        r = self.cover_run(UNDERSIZED)
        offer = self.offered(r)
        by_role = {}
        for c in offer["choices"]:
            by_role.setdefault(c["subject"], []).append(c["action"])
        self.assertEqual(by_role, {"cover-1x1-clean": ["regenerate", "keep"],
                                   "cover-16x9": ["upscale", "regenerate"],
                                   "cover-9x16": ["upscale", "regenerate"],
                                   "cover-9x16-preview": ["upscale", "regenerate"]})
        text = r.messages()[-1]["text"]
        self.assertIn("re-made from the clean square", text)  # the text square: no buttons of its own
        self.assertIn("1376×768", text)
        self.assertIn("nano-banana-pro", text)
        self.assertIn(SETTING_MODEL, text)
        up = next(c for c in offer["choices"] if c["action"] == "upscale")
        self.assertIn("×2.81", up["label"])
        self.assertGreater(up["gpu_s"], 0)
        self.assertTrue(all(c["label"].endswith(" · " + offer["offer"]) for c in offer["choices"]))

    def test_a_right_sized_cover_by_another_model_gets_regenerate_or_keep(self):
        r = self.cover_run(PASSING)
        offer = self.offered(r)
        self.assertEqual({(c["subject"], c["action"]) for c in offer["choices"]},
                         {(role, act) for role in ("cover-1x1-clean", "cover-16x9", "cover-9x16", "cover-9x16-preview")
                          for act in ("regenerate", "keep")})

    def test_a_wrong_shape_gets_regenerate_only(self):
        r = self.cover_run({**PASSING, "cover-16x9.png": (2000, 2000)})
        offer = self.offered(r)
        self.assertEqual([c["action"] for c in offer["choices"] if c["subject"] == "cover-16x9"], ["regenerate"])

    def test_the_price_is_the_providers_and_the_totals_add_up(self):
        r = self.cover_run(UNDERSIZED)
        offer = self.offered(r)
        regen = {c["subject"]: c["price"] for c in offer["choices"] if c["action"] == "regenerate"}
        self.assertTrue(all(p > 0 for p in regen.values()))
        self.assertEqual(offer["totals"]["full"]["price"], round(sum(regen.values()), 2))
        self.assertEqual(offer["totals"]["cheapest"]["price"], 0)
        self.assertEqual(offer["totals"]["cheapest"]["gpu_s"],
                         round(sum(c["gpu_s"] for c in offer["choices"] if c["action"] == "upscale"), 1))
        self.assertIn("credits", r.messages()[-1]["text"])  # the provider's own unit
        self.assertNotIn(" cr ", r.messages()[-1]["text"])

    def test_the_message_names_what_a_regenerate_also_remakes(self):
        r = self.cover_run(UNDERSIZED)
        self.offered(r)
        text = r.messages()[-1]["text"]
        self.assertIn("also re-makes the 16:9 cover, the 9:16 cover and the preview", text)


class Exposure(LegacyCase):
    def test_no_offer_for_a_release_that_is_out_or_not_verified(self):
        for kw in ({"public": [{"video_id": "aaaaaaaaaa1", "format": "long", "published_at": "x"}]},
                   {"scheduled": [{"video_id": "aaaaaaaaaa2", "publish_at": "2027-01-15T15:00:00Z"}]},
                   {"dk": "live"}, {"dk": "in_review"}, {"youtube": False}, {"dk": "not verified"}):
            r = self.run_(title=COVER_STEP)
            legacy(r, UNDERSIZED)
            scanned(r, **kw)
            code, out = r.cmr("offer", "--legacy-covers")
            self.assertEqual(code, 2, kw)
            self.assertIn(out["code"], ("RELEASE_OUT", "EXPOSURE_NOT_VERIFIED"), kw)
            self.assertEqual(r.messages(), [], kw)

    def test_a_scheduled_video_is_named_with_remove_it_first(self):
        r = self.run_(title=COVER_STEP)
        legacy(r, UNDERSIZED)
        scanned(r, scheduled=[{"video_id": "aaaaaaaaaa2", "publish_at": "2027-01-15T15:00:00Z"}])
        code, out = r.cmr("offer", "--legacy-covers")
        self.assertEqual((code, out["code"]), (2, "RELEASE_OUT"))
        self.assertIn("remove it on YouTube by hand first", out["error"])

    def test_only_the_cover_step_sends_the_offer_and_a_schedule_sends_nothing(self):
        r = self.run_(title=VIDEO_STEP)
        legacy(r, UNDERSIZED, chat=COVER_CHAT)
        scanned(r)
        self.assertEqual(r.cmr("offer", "--legacy-covers")[1]["code"], "LEGACY_OFFER_STEP")
        r = self.run_(title=COVER_STEP, who="schedule")
        legacy(r, UNDERSIZED)
        scanned(r)
        code, out = r.cmr("offer", "--legacy-covers")
        self.assertEqual((code, out["code"]), (2, "SCHEDULED_RUN"))
        self.assertEqual(r.messages(), [])


class Presses(LegacyCase):
    def test_one_press_per_cover_and_a_regenerate_fills_the_covers_below(self):
        r = self.cover_run(UNDERSIZED)
        offer = self.offered(r)
        r.replies(self.label(offer, "cover-16x9", "regenerate"), "hmm let me think",
                  self.label(offer, "cover-1x1-clean", "keep"),
                  self.label(offer, "cover-1x1-clean", "regenerate"))  # a second press for one cover: ignored
        code, out = r.cmr("await", "--offer", offer["offer"], "--per-subject", "--timeout", "1")
        self.assertEqual(code, 0, out)
        self.assertEqual({k: (v["action"], v["by"]) for k, v in out["answered"].items()},
                         {"cover-1x1-clean": ("keep", "press"), "cover-16x9": ("regenerate", "press"),
                          "cover-9x16": ("regenerate", "chain"), "cover-9x16-preview": ("regenerate", "chain")})
        self.assertEqual(out["open"], [])
        self.assertEqual(r.records()[f"legacy-covers:{SPEC}"]["roles"]["cover-1x1-clean"]["action"], "keep")

    def test_a_label_of_another_offer_or_typed_text_is_no_answer(self):
        r = self.cover_run(UNDERSIZED)
        offer = self.offered(r)
        forged = self.label(offer, "cover-1x1-clean", "keep").replace(offer["offer"], "zzzz")
        r.replies(forged, "keep the square please")
        code, out = r.cmr("await", "--offer", offer["offer"], "--per-subject", "--timeout", "1")
        self.assertEqual((code, out["answered"]), (0, {}))
        self.assertEqual(sorted(out["open"]), ["cover-16x9", "cover-1x1-clean", "cover-9x16", "cover-9x16-preview"])

    def test_silence_keeps_the_answers_and_the_next_offer_asks_only_the_open_covers(self):
        r = self.cover_run(UNDERSIZED)
        first = self.offered(r)
        r.replies(self.label(first, "cover-9x16-preview", "upscale"))
        code, out = r.cmr("await", "--offer", first["offer"], "--per-subject", "--timeout", "1")
        self.assertEqual((code, sorted(out["open"])), (0, ["cover-16x9", "cover-1x1-clean", "cover-9x16"]))
        code, applied = r.cmr("legacy-covers", "apply")
        self.assertEqual((code, applied["code"]), (2, "LEGACY_COVERS_OPEN"))  # nothing before every answer
        self.assertNotIn(f"asset:{SPEC}:cover-9x16-preview", r.records())
        second = self.offered(r)
        self.assertEqual(sorted({c["subject"] for c in second["choices"]}),
                         ["cover-16x9", "cover-1x1-clean", "cover-9x16"])

    def test_a_press_of_a_superseded_offer_after_the_new_one_does_not_count(self):
        r = self.cover_run(UNDERSIZED)
        first = self.offered(r)
        recs = r.load("records.json", {})
        recs[f"offer:{SPEC}:{first['offer']}"]["data"]["offered_at"] = "2026-01-01T00:00:00.000Z"
        r.save("records.json", recs)
        r.replies((self.label(first, "cover-9x16-preview", "upscale"), "2026-06-01T00:00:00.000Z"))
        self.assertEqual(r.cmr("await", "--offer", first["offer"], "--per-subject", "--timeout", "1")[0], 0)
        second = self.offered(r)  # supersedes the first
        r.replies((self.label(first, "cover-9x16-preview", "upscale"), "2026-06-01T00:00:00.000Z"),
                  self.label(first, "cover-16x9", "upscale"))  # pressed on the old message, after the new one
        code, out = r.cmr("await", "--offer", second["offer"], "--per-subject", "--timeout", "1")
        self.assertEqual(code, 0, out)
        self.assertNotIn("cover-16x9", out["answered"])
        self.assertEqual([x["subject"] for x in out["late"]], ["cover-16x9"])
        code, status = r.cmr("legacy-covers", "status")
        self.assertEqual(status["roles"]["cover-9x16-preview"]["action"], "upscale")  # pressed in time: counts


    def test_an_offer_whose_message_failed_supersedes_nothing_and_is_not_recorded(self):
        # Review 3, M2: the record and the supersede come after the send, as for the scan's questions.
        r = self.cover_run(UNDERSIZED)
        first = self.offered(r)
        r.save("send-fails.json", 1)
        code, _ = r.cmr("offer", "--legacy-covers")
        self.assertNotEqual(code, 0)
        offers = [k for k in r.records() if k.startswith("offer:")]
        self.assertEqual(offers, [f"offer:{SPEC}:{first['offer']}"])
        self.assertNotIn("superseded_at", r.records()[offers[0]])
        self.assertEqual(r.records()[f"legacy-covers:{SPEC}"]["offers"], [first["offer"]])

    def test_no_offer_on_a_read_older_than_this_run(self):
        # Review 3, M6: Regenerate is offered only on reads made in this run, never on an earlier "nothing found".
        r = self.run_(title=COVER_STEP)
        legacy(r, UNDERSIZED)
        scanned(r, as_of="2026-01-01T00:00:00.000Z")
        code, out = r.cmr("offer", "--legacy-covers")
        self.assertEqual((code, out["code"]), (2, "SCAN_STALE"), out)
        self.assertEqual(r.messages(), [])


class NoButtonForAFailedCover(unittest.TestCase):
    def test_a_cover_of_the_failed_class_gets_no_regenerate_button(self):
        # Review 3, L4: unreachable today (a failed cover is never open), guarded all the same.
        sys.path.insert(0, str(CMR.parent))
        import cmr as tool
        price = {"model": "m", "price": 0.1}
        measured = {"width": 768, "height": 1376}
        self.assertEqual(tool.cover_choices("cover-9x16", "failed", measured, price), [])
        self.assertEqual([c["action"] for c in tool.cover_choices("cover-9x16", "regenerate-only", measured, price)],
                         ["regenerate"])


class Remembered(LegacyCase):
    def answered(self, r: Run, choice: dict[str, str]) -> dict:
        offer = self.offered(r)
        r.replies(*[self.label(offer, role, act) for role, act in choice.items()])
        code, out = r.cmr("await", "--offer", offer["offer"], "--per-subject", "--timeout", "1")
        self.assertEqual((code, out["open"]), (0, []), out)
        return offer

    def test_a_confirmed_answer_is_not_asked_again(self):
        r = self.cover_run(PASSING)
        self.answered(r, {"cover-1x1-clean": "keep", "cover-16x9": "keep", "cover-9x16": "keep",
                          "cover-9x16-preview": "keep"})
        code, out = r.cmr("offer", "--legacy-covers")
        self.assertEqual((code, out["code"]), (2, "NOTHING_TO_CHOOSE"))

    def test_an_answer_the_chat_does_not_hold_is_not_trusted(self):
        r = self.cover_run(PASSING)
        self.answered(r, {"cover-1x1-clean": "keep", "cover-16x9": "keep", "cover-9x16": "keep",
                          "cover-9x16-preview": "keep"})
        r.replies()  # the presses are gone from the chat
        code, status = r.cmr("legacy-covers", "status")
        self.assertEqual(sorted(status["open"]), ["cover-16x9", "cover-1x1-clean", "cover-9x16", "cover-9x16-preview"])

    def test_a_changed_legacy_file_is_asked_again(self):
        r = self.cover_run(PASSING)
        self.answered(r, {"cover-1x1-clean": "keep", "cover-16x9": "keep", "cover-9x16": "keep",
                          "cover-9x16-preview": "keep"})
        listed = r.load("artifacts.json", {})
        listed["instances"][0]["run"]["id"] = "99999999-0000-4000-8000-000000000000"  # another passed cover run
        art = listed["instances"][0]["artifacts"][2]
        path = image(r.dir / "new-16x9.png", (2752, 1540))
        art.update(s3Key=r.s3_put("projects/p/old/new-16x9.png", path), size=path.stat().st_size)
        r.save("artifacts.json", listed)
        code, status = r.cmr("legacy-covers", "status")
        self.assertEqual(status["open"], ["cover-16x9"])

    def test_a_changed_setting_asks_an_unexecuted_regenerate_again(self):
        r = self.cover_run(PASSING)
        self.answered(r, {"cover-1x1-clean": "keep", "cover-16x9": "regenerate"})
        r.setting("AI_IMAGE_MODEL_POLICY", "GPT Image 2.6 fixed")
        code, status = r.cmr("legacy-covers", "status")
        self.assertEqual(sorted(status["open"]), ["cover-16x9", "cover-9x16", "cover-9x16-preview"])


class Apply(LegacyCase):
    def test_keep_upscale_and_regenerate_are_carried_out_after_a_fresh_read(self):
        r = self.cover_run(UNDERSIZED)
        offer = self.offered(r)
        r.replies(self.label(offer, "cover-1x1-clean", "keep"), self.label(offer, "cover-16x9", "upscale"),
                  self.label(offer, "cover-9x16", "regenerate"))
        self.assertEqual(r.cmr("await", "--offer", offer["offer"], "--per-subject", "--timeout", "1")[1]["open"], [])
        code, out = r.cmr("legacy-covers", "apply")
        self.assertEqual(code, 0, out)
        recs = r.records()
        kept = recs[f"asset:{SPEC}:cover-1x1-clean"]
        self.assertEqual((kept["origin"], kept["state"], kept["legacy"]["decision"]["action"]),
                         ("legacy", "approved", "keep"))
        up = recs[f"asset:{SPEC}:cover-16x9"]
        self.assertEqual((up["origin"], up["width"], up["height"], up["method"]["engine"]),
                         ("upscaled", 3840, 2160, "realesrgan-x4plus+lanczos"))
        source = recs[up["source_asset"]]
        self.assertEqual((source["origin"], source["legacy"]["model"], source["width"]), ("legacy", "nano-banana-pro", 1376))
        self.assertNotIn(f"asset:{SPEC}:cover-9x16", recs)
        self.assertNotIn(f"asset:{SPEC}:cover-1x1-text", recs)  # re-made from the kept clean square by overlay
        self.assertEqual(recs[f"progress:{SPEC}:covers"]["stage"], "9x16")
        self.assertEqual(sorted(out["regenerate"]), ["cover-9x16", "cover-9x16-preview"])

    def test_uploads_near_the_release_that_did_not_match_are_checked_with_the_owner_first(self):
        # A story Short titled without the song's words never matches; "not out" must not rest on titles alone.
        r = self.cover_run(UNDERSIZED)
        rec = r.records()[SCAN_KEY]
        rec["youtube"]["nearby_unmatched"] = [{"video_id": "eeeeeeeeee1", "title": "Midnight Drive",
                                               "published_at": "2026-03-01T15:00:00Z", "duration_s": 40}]
        r.put(SCAN_KEY, rec)
        offer = self.offered(r)
        self.assertIn("eeeeeeeeee1", offer["text"])
        self.assertIn("nearby", offer["choices"][-1]["subject"])
        r.replies(self.label(offer, "cover-1x1-clean", "keep"), self.label(offer, "cover-16x9", "upscale"),
                  self.label(offer, "cover-9x16", "regenerate"))
        r.cmr("await", "--offer", offer["offer"], "--per-subject", "--timeout", "1")
        code, out = r.cmr("legacy-covers", "apply")
        self.assertEqual((code, out["code"]), (2, "NEARBY_UNCHECKED"), out)
        r.replies(self.label(offer, "cover-1x1-clean", "keep"), self.label(offer, "cover-16x9", "upscale"),
                  self.label(offer, "cover-9x16", "regenerate"), self.label(offer, "nearby", "is-song"))
        r.cmr("await", "--offer", offer["offer"], "--per-subject", "--timeout", "1")
        code, out = r.cmr("legacy-covers", "apply")
        self.assertEqual((code, out["code"]), (2, "RELEASE_OUT"), out)
        # The owner's word is the one answer for every act, not for the covers only.
        code, out = r.cmr("exposure")
        self.assertEqual((code, out["out"]), (0, True), out)
        self.assertEqual([v["video_id"] for v in out["owner_says_out"]], ["eeeeeeeeee1"])

    def test_none_of_the_nearby_uploads_lets_the_answers_be_carried_out(self):
        r = self.cover_run(UNDERSIZED)
        rec = r.records()[SCAN_KEY]
        rec["youtube"]["nearby_unmatched"] = [{"video_id": "eeeeeeeeee1", "title": "Midnight Drive",
                                               "published_at": "2026-03-01T15:00:00Z", "duration_s": 40}]
        r.put(SCAN_KEY, rec)
        offer = self.offered(r)
        r.replies(self.label(offer, "cover-1x1-clean", "keep"), self.label(offer, "cover-16x9", "regenerate"),
                  self.label(offer, "nearby", "none-of-these"))
        self.assertEqual(r.cmr("await", "--offer", offer["offer"], "--per-subject", "--timeout", "1")[1]["open"], [])
        code, out = r.cmr("legacy-covers", "apply")
        self.assertEqual(code, 0, out)

    def test_an_upscale_that_cannot_pass_is_not_approved(self):
        r = self.run_(title=COVER_STEP, FAKE_ENGINE_BROKEN="1")
        legacy(r, UNDERSIZED)
        scanned(r)
        offer = self.offered(r)
        r.replies(self.label(offer, "cover-1x1-clean", "keep"), self.label(offer, "cover-16x9", "upscale"),
                  self.label(offer, "cover-9x16", "upscale"), self.label(offer, "cover-9x16-preview", "upscale"))
        r.cmr("await", "--offer", offer["offer"], "--per-subject", "--timeout", "1")
        code, out = r.cmr("legacy-covers", "apply")
        self.assertEqual(code, 0, out)
        self.assertNotIn(f"asset:{SPEC}:cover-16x9", r.records())
        self.assertIn("cover-16x9", out["upscale_failed"])
        second = self.offered(r)  # the failed cover is asked again, Regenerate only
        self.assertEqual([c["action"] for c in second["choices"] if c["subject"] == "cover-16x9"], ["regenerate"])

    def test_a_read_older_than_the_answers_carries_out_nothing(self):
        r = self.cover_run(UNDERSIZED)
        offer = self.offered(r)
        r.replies(*[self.label(offer, role, "regenerate") for role in ("cover-1x1-clean",)])
        r.cmr("await", "--offer", offer["offer"], "--per-subject", "--timeout", "1")
        scanned(r, as_of="2026-12-09T00:00:00.000Z")
        code, out = r.cmr("legacy-covers", "apply")
        self.assertEqual((code, out["code"]), (2, "SCAN_STALE"))

    def test_a_release_found_out_after_the_answers_carries_out_nothing(self):
        r = self.cover_run(UNDERSIZED)
        offer = self.offered(r)
        r.replies(self.label(offer, "cover-1x1-clean", "regenerate"))
        r.cmr("await", "--offer", offer["offer"], "--per-subject", "--timeout", "1")
        scanned(r, dk="scheduled")
        code, out = r.cmr("legacy-covers", "apply")
        self.assertEqual((code, out["code"]), (2, "RELEASE_OUT"))
        self.assertFalse(any(k.startswith(f"asset:{SPEC}:cover-") for k in r.records()))

    def test_a_cover_is_generated_only_after_its_regenerate_was_carried_out(self):
        r = self.cover_run(UNDERSIZED)
        (r.dir / "prompt.txt").write_text("p")
        code, out = r.cmr("generate-image", "--role", "cover-16x9", "--prompt-file", "prompt.txt")
        self.assertEqual((code, out["code"]), (2, "LEGACY_COVER_UNDECIDED"))
        self.assertEqual(r.load("outputs.json", []), [])


class OutsideTheCoverStep(LegacyCase):
    def test_a_cover_awaiting_the_owner_is_recorded_and_its_use_refused(self):
        r = self.run_(title=VIDEO_STEP)
        legacy(r, UNDERSIZED, chat=COVER_CHAT)
        scanned(r)
        code, out = r.cmr("stage", "--dest", "template-cover-16x9", "--asset", f"asset:{SPEC}:cover-16x9",
                          "--out", "out/c.png")
        self.assertEqual((code, out["code"]), (2, "LEGACY_COVER_AWAITING"))
        self.assertIn("Create cover images", out["error"])
        self.assertEqual(report(r)["cover-16x9"]["status"], "awaiting-owner")
        self.assertNotIn(f"asset:{SPEC}:cover-16x9", r.records())
        self.assertEqual(r.messages(), [])

    def test_a_cover_by_the_settings_model_is_adopted_there_too(self):
        r = self.run_(title=VIDEO_STEP)
        legacy(r, PASSING, model=SETTING_MODEL, chat=COVER_CHAT)
        scanned(r)
        code, out = r.cmr("stage", "--dest", "template-cover-16x9", "--asset", f"asset:{SPEC}:cover-16x9",
                          "--out", "out/c.png")
        self.assertEqual(code, 0, out)

    def test_covers_left_to_the_owner_are_adopted_once_the_release_is_out(self):
        r = self.run_(title=VIDEO_STEP)
        legacy(r, PASSING, chat=COVER_CHAT)  # the old model: each cover awaits the owner while not out
        scanned(r)
        code, out = r.cmr("stage", "--dest", "template-cover-16x9", "--asset", f"asset:{SPEC}:cover-16x9",
                          "--out", "out/c.png")
        self.assertEqual((code, out["code"]), (2, "LEGACY_COVER_AWAITING"))
        r.put(f"asset:{SPEC}:cover-1x1-clean", {"v": 1, "role": "cover-1x1-clean", "state": "candidate"})
        scanned(r, public=[{"video_id": "aaaaaaaaaa1", "format": "long", "published_at": "2026-02-28T00:00:00Z"}])
        code, out = r.cmr("stage", "--dest", "template-cover-16x9", "--asset", f"asset:{SPEC}:cover-16x9",
                          "--out", "out/c.png")
        self.assertEqual(code, 0, out)
        self.assertEqual(report(r)["cover-16x9"]["status"], "adopted")

    def test_covers_whose_answer_was_not_carried_out_are_adopted_once_the_release_is_out(self):
        r = self.cover_run(PASSING)
        offer = self.offered(r)
        r.replies(self.label(offer, "cover-16x9", "regenerate"))
        r.cmr("await", "--offer", offer["offer"], "--per-subject", "--timeout", "1")
        r.put(f"asset:{SPEC}:cover-1x1-clean", {"v": 1, "role": "cover-1x1-clean", "state": "candidate"})
        scanned(r, dk="scheduled")
        code, out = r.cmr("stage", "--dest", "template-cover-16x9", "--asset", f"asset:{SPEC}:cover-16x9",
                          "--out", "out/c.png")
        self.assertEqual(code, 0, out)
        self.assertEqual(report(r)["cover-16x9"]["status"], "adopted")

    def test_a_failed_cover_of_an_out_release_names_its_report_entry(self):
        r = self.run_(title="Distribute single to DistroKid")
        legacy(r, {**UNDERSIZED, "cover-1x1-clean.png": (2048, 2048), "cover-1x1-text.png": (2048, 2048)},
               chat=COVER_CHAT)
        scanned(r, dk="live")
        code, out = r.cmr("stage", "--dest", "distrokid-cover", "--asset", f"asset:{SPEC}:cover-1x1-text",
                          "--out", "chat/cover.png")
        self.assertEqual((code, out["code"]), (5, "LEGACY_COVER_FAILED"))
        self.assertIn("2048×2048", out["error"])


if __name__ == "__main__":
    unittest.main()
