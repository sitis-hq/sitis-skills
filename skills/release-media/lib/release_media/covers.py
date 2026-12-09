"""A cover file's role from its name, for releases made before the records (CONTRACT.md, "Adoption").

The old cover step named its files freely: `cover-1x1` is the clean square beside a `-text` one in some
releases and the text square beside a `-clean` one in others, a few files carry only an id, and a
release can hold two files for one role. So a name never decides alone: the files of one run are
resolved together, and whatever is not certain is left unresolved with its reason. Nothing is ever
taken because it came first.
"""

from __future__ import annotations

import re
from typing import Any

# `<slug>-cover-<shape>[-<marker>][-<anything>…].<ext>`. Only clean, text and preview are markers: a
# word such as `spring` or an id after the shape tells nothing.
NAME = re.compile(r"^(?:[a-z0-9]+(?:[-_][a-z0-9]+)*[-_])?cover[-_](1x1|16x9|9x16)"
                  r"(?:[-_](clean|text|preview))?(?:[-_][a-z0-9]+)*\.(?:png|jpe?g|webp)$", re.I)


def parse_cover_name(filename: str) -> tuple[str, str | None] | None:
    """(shape, marker) of a cover file's name, or None when it is not a cover name."""
    m = NAME.match(filename.rsplit("/", 1)[-1])
    return (m.group(1).lower(), m.group(2).lower() if m.group(2) else None) if m else None


def resolve_cover_files(files: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], list[tuple[dict[str, Any], str]]]:
    """The run's files → ({role: file}, [(file, why unresolved)]). Each role is taken only when certain."""
    roles: dict[str, dict[str, Any]] = {}
    unresolved: list[tuple[dict[str, Any], str]] = []
    by_shape: dict[str, list[tuple[dict[str, Any], str | None]]] = {"1x1": [], "16x9": [], "9x16": []}
    for f in files:
        parsed = parse_cover_name(str(f.get("filename") or ""))
        if parsed is None:
            unresolved.append((f, "not a cover name: the role cannot be told from it"))
        else:
            by_shape[parsed[0]].append((f, parsed[1]))

    def unresolve(items: list[tuple[dict[str, Any], str | None]], why: str) -> None:
        unresolved.extend((f, why) for f, _ in items)

    wide = by_shape["16x9"]
    if len(wide) == 1 and wide[0][1] in (None, "clean"):
        roles["cover-16x9"] = wide[0][0]
    elif wide:
        unresolve(wide, f"{len(wide)} 16:9 files where one is expected" if len(wide) > 1
                  else f"a 16:9 file marked {wide[0][1]}")

    tall = by_shape["9x16"]
    previews = [x for x in tall if x[1] == "preview"]
    covers = [x for x in tall if x[1] in (None, "clean")]
    others = [x for x in tall if x[1] == "text"]
    unresolve(others, "a 9:16 file marked text")
    for found, role in ((previews, "cover-9x16-preview"), (covers, "cover-9x16")):
        if len(found) == 1:
            roles[role] = found[0][0]
        elif found:
            unresolve(found, f"{len(found)} files for {role} where one is expected")

    squares = by_shape["1x1"]
    if len(squares) > 2:
        unresolve(squares, f"{len(squares)} squares for two roles")
    else:
        marked = {m: f for f, m in squares if m in ("clean", "text")}
        plain = [f for f, m in squares if m is None]
        odd = [(f, m) for f, m in squares if m == "preview"]
        unresolve(odd, "a square marked preview")
        if len(marked) != len([1 for _, m in squares if m in ("clean", "text")]):
            unresolve([x for x in squares if x[1] in ("clean", "text")], "two squares with one marker")
            marked = {}
        for m, f in marked.items():
            roles[f"cover-1x1-{m}"] = f
        if len(plain) == 1 and len(marked) == 1:
            free = "text" if "clean" in marked else "clean"
            roles[f"cover-1x1-{free}"] = plain[0]
        elif len(plain) == 1:
            unresolve([(plain[0], None)], "a lone unmarked square: clean or text cannot be told"
                      if not marked else "an unmarked square beside both marked ones")
        elif plain:
            unresolve([(f, None) for f in plain], "two unmarked squares: clean and text cannot be told")
    return roles, unresolved
