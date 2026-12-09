"""The provider seam. One adapter module per provider, all with the same functions; this picks the one in use.

Switching providers is a new module here and this line, never a recipe change: recipes name the
skill, the owner's model settings and the destinations, nothing of a provider. The functions an
adapter offers: `catalogue(query)`, `describe(id)`, `price(entry, options)`, `image_request`,
`video_request`, `music_request`, `submit_and_wait`, `task_id`, `result_files`, `search_word`,
and `NAME` / `CREDENTIAL` / `CURRENCY`.
"""

from __future__ import annotations

from types import ModuleType

from . import poyo


def current() -> ModuleType:
    return poyo
