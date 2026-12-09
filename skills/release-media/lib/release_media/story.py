"""When a release's two story Shorts go out (CONTRACT.md, "Story Shorts").

Story Shorts follow the full video, never come before it: the anchor is the later of the release date
and the moment the full video went (or goes) public. The slots are the first two `MUSIC_STORY_SHORTS_DAYS`
days on or after the anchor + 7, at 19:00 in the channel's zone, whose 19:00 is still ahead; a release
whose anchor is long past gets the next two such days ahead. Either way a day that is another active
release's date is skipped, and no slot is ever in the past (an upload with a past `publishAt` is refused
by YouTube).
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from .common import Refusal

DAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
HOUR = time(19, 0)  # the story Shorts' hour, local, by the recipe's rule
AFTER_RELEASE = 7


def parse_days(text: str) -> list[int]:
    found = []
    for word in re.findall(r"[A-Za-z]+", text or ""):
        day = DAYS.get(word[:3].lower())
        if day is None:
            raise Refusal("STORY_DAYS", f"MUSIC_STORY_SHORTS_DAYS has {word!r}, not a weekday (e.g. Tue,Fri)")
        if day not in found:
            found.append(day)
    if not found:
        raise Refusal("STORY_DAYS", "MUSIC_STORY_SHORTS_DAYS names no weekday (e.g. Tue,Fri)")
    return found


def utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def slots(days: list[int], zone: str, *, start: date, now: datetime, busy: set[str], count: int = 2) -> list[dict]:
    """The first `count` rule days on or after `start` whose 19:00 in `zone` is after `now`."""
    tz = ZoneInfo(zone)
    out = []
    day = start
    for _ in range(400):
        if day.weekday() in days and day.isoformat() not in busy:
            at = datetime.combine(day, HOUR, tz)
            if at > now:
                out.append({"date": day.isoformat(), "local": f"{HOUR:%H:%M}", "zone": zone, "publish_at": utc_iso(at)})
                if len(out) == count:
                    return out
        day += timedelta(days=1)
    raise Refusal("STORY_SLOTS", "no free story-Short day in the next 400 days")


def plan(days: list[int], zone: str, release_day: str, now: datetime, busy: set[str],
         full_at: datetime | None = None) -> dict:
    """{mode, anchor, slots}: a week after max(release date, the full video's public time), always ahead.

    "new" while that week has not passed (the slots are the rule's); "long-out" once it has (the owner is
    asked about the story Shorts the channel may already have).
    """
    tz = ZoneInfo(zone)
    anchor = date.fromisoformat(release_day)
    if full_at is not None:
        anchor = max(anchor, full_at.astimezone(tz).date())
    today = now.astimezone(tz).date()
    start = anchor + timedelta(days=AFTER_RELEASE)
    mode = "new" if start >= today else "long-out"
    return {"mode": mode, "anchor": anchor.isoformat(), "slots": slots(days, zone, start=max(start, today), now=now,
                                                                         busy=busy)}
