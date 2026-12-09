"""A cover file's role from its name, for releases made before the records.

Why these tests. The plain `cover-1x1` name means the clean square in one release and the text square
in another, and some releases have bare id names or two files for one role. The earlier rule (the
first matching prefix wins) labelled a text square clean and a preview as the cover. So a name alone
never decides: the files of one run are resolved together, and anything that is not certain is left
unresolved with its reason. The names below have the shapes found on the box; the song slugs are made up.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

from release_media.covers import parse_cover_name, resolve_cover_files  # noqa: E402

U1 = "0b6f3c1e-5d2a-4f7b-9c1d-2e3f4a5b6c7d"
U2 = "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d"


def resolve(*names: str) -> tuple[dict[str, str], dict[str, str]]:
    roles, unresolved = resolve_cover_files([{"filename": n} for n in names])
    return ({r: f["filename"] for r, f in roles.items()}, {f["filename"]: why for f, why in unresolved})


class Names(unittest.TestCase):
    def test_the_grammar_reads_shape_and_marker_and_nothing_else(self):
        cases = {
            "cover-1x1.png": ("1x1", None),
            "cover-1x1-text.jpg": ("1x1", "text"),
            "cover-1x1-clean.png": ("1x1", "clean"),
            "cover-9x16-preview.png": ("9x16", "preview"),
            "cover-16x9.PNG": ("16x9", None),
            f"cover-1x1-{U1}.png": ("1x1", None),
            f"cover-1x1-text-{U1}.png": ("1x1", "text"),
            "night-bus-cover-1x1.jpg": ("1x1", None),
            "night_bus_cover_1x1_clean.webp": ("1x1", "clean"),
            "cover_1x1_spring.jpg": ("1x1", None),  # a word is not a marker
            f"{U1}.png": None,
            "cover-2x3.png": None,
            "cover-1x1.gif": None,
            "back-1x1.png": None,
        }
        for name, want in cases.items():
            self.assertEqual(parse_cover_name(name), want, name)


class Resolve(unittest.TestCase):
    def test_a_full_set_with_markers_resolves_every_role(self):
        roles, unresolved = resolve("cover-1x1-clean.png", "cover-1x1-text.png", "cover-16x9.png",
                                    "cover-9x16.png", "cover-9x16-preview.png")
        self.assertEqual(roles, {"cover-1x1-clean": "cover-1x1-clean.png", "cover-1x1-text": "cover-1x1-text.png",
                                 "cover-16x9": "cover-16x9.png", "cover-9x16": "cover-9x16.png",
                                 "cover-9x16-preview": "cover-9x16-preview.png"})
        self.assertEqual(unresolved, {})

    def test_an_unmarked_square_beside_a_text_square_is_the_clean_one(self):
        roles, _ = resolve(f"cover-1x1-{U1}.png", f"cover-1x1-text-{U2}.png")
        self.assertEqual(roles, {"cover-1x1-clean": f"cover-1x1-{U1}.png", "cover-1x1-text": f"cover-1x1-text-{U2}.png"})

    def test_an_unmarked_square_beside_a_clean_square_is_the_text_one(self):
        roles, _ = resolve("night-bus-cover-1x1.jpg", "night-bus-cover-1x1-clean.png")
        self.assertEqual(roles, {"cover-1x1-clean": "night-bus-cover-1x1-clean.png",
                                 "cover-1x1-text": "night-bus-cover-1x1.jpg"})

    def test_a_lone_unmarked_square_is_not_guessed(self):
        roles, unresolved = resolve("cover_1x1_spring.jpg", "cover-16x9.png")
        self.assertEqual(roles, {"cover-16x9": "cover-16x9.png"})
        self.assertIn("cover_1x1_spring.jpg", unresolved)

    def test_two_unmarked_squares_or_more_squares_than_roles_are_not_guessed(self):
        _, unresolved = resolve("cover-1x1.png", "cover-1x1-old.png")
        self.assertEqual(set(unresolved), {"cover-1x1.png", "cover-1x1-old.png"})
        roles, unresolved = resolve("cover-1x1-clean.png", "cover-1x1-text.png", "cover-1x1.png")
        self.assertEqual(roles, {})
        self.assertEqual(len(unresolved), 3)

    def test_a_duplicate_is_never_first_wins(self):
        roles, unresolved = resolve("cover-16x9.png", "cover-16x9-v2.png", "cover-9x16.png")
        self.assertEqual(roles, {"cover-9x16": "cover-9x16.png"})
        self.assertEqual(set(unresolved), {"cover-16x9.png", "cover-16x9-v2.png"})

    def test_the_preview_is_never_taken_for_the_cover(self):
        roles, _ = resolve("cover-9x16-preview.png")
        self.assertEqual(roles, {"cover-9x16-preview": "cover-9x16-preview.png"})

    def test_bare_id_names_are_unresolved_with_their_reason(self):
        roles, unresolved = resolve(f"{U1}.png", f"{U2}.jpg")
        self.assertEqual(roles, {})
        self.assertTrue(all("not a cover name" in why for why in unresolved.values()))


if __name__ == "__main__":
    unittest.main()
