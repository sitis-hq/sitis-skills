"""The output contract of `cmr.py`: one JSON document on stdout, a refusal with a code and an exit code.

Adapted once from sitis-hq/youtube-skills `lib/ytskills/common.py` at commit 3e286af (MIT, the same
owner); owned here from now on and not kept in step with it. Changed: a refusal carries a stable
`code` and its own exit code (the media tool tells "too small" from "provider failed" from "engine
missing"), and an answer always carries `ok`.

The agent reads the document, so its shape is the interface: `{"ok": true, ...}` on success,
`{"ok": false, "code": ..., "error": ...}` on a refusal. Diagnostics go to stderr.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from typing import Any, Callable

# Exit codes (CONTRACT.md, "Exit codes").
EXIT_OK = 0
EXIT_REFUSED = 2      # a guard, a setting, an unverified reply, a bad input
EXIT_INTERNAL = 3     # an error the tool did not foresee; the traceback is on stderr
EXIT_SHORT = 5        # a measured file is below its floor or its destination's minimum
EXIT_PROVIDER = 6     # the provider CLI failed or timed out; reported as is, never retried elsewhere
EXIT_ENGINE = 7       # the upscale engine is unavailable (import, version, device)


class Refusal(Exception):
    """A state the tool will not work around. The message says what to do next."""

    def __init__(self, code: str, message: str, exit_code: int = EXIT_REFUSED, **extra: Any):
        super().__init__(message)
        self.code = code
        self.exit_code = exit_code
        self.extra = extra


def ts(value: Any) -> datetime | None:
    """A timestamp as an aware UTC datetime, whatever its form (milliseconds or microseconds, Z or +00:00).

    Comparing the strings was wrong across forms: "…00.5Z" sorts after "…00.500001+00:00".
    """
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        at = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def emit(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def note(message: str) -> None:
    """Diagnostics go to stderr, so stdout stays one parseable document."""
    print(message, file=sys.stderr)


def run(main: Callable[[list[str] | None], Any], argv: list[str] | None = None) -> int:
    """Call main; print its answer, or turn a Refusal (or any error) into a refusal document and its exit code."""
    try:
        out = main(argv)
    except Refusal as e:
        emit({"ok": False, "code": e.code, "error": str(e), **e.extra})
        return e.exit_code
    except Exception as e:  # noqa: BLE001 — the answer stays one JSON document whatever went wrong
        import traceback
        traceback.print_exc(file=sys.stderr)
        emit({"ok": False, "code": "INTERNAL_ERROR", "error": f"{type(e).__name__}: {e}"})
        return EXIT_INTERNAL
    if isinstance(out, dict) and "ok" not in out:
        out = {"ok": True, **out}
    emit(out)
    return EXIT_OK
