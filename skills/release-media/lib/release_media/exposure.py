"""Is a release out? One answer for every step, from the publications and the distributor's read (CONTRACT.md).

Out is any post public or scheduled, on YouTube, Instagram or Facebook, one on the platform whose
visibility was never recorded (a YouTube video recorded from the owner's link), or any listing on the
distributor, whatever its state. A post recorded as the owner's word for him to confirm (`outcome_unknown`,
a Facebook Reel he linked) is uncertain until he does: never not out.
Not out needs both platforms read and showing nothing; anything less is "not verified", which refuses
an act rather than permitting it. A missing record proves nothing: records began after the first
releases, and a run can fail after its external act.

This one function replaces the six checks that asked the question their own way (CONTRACT.md,
"What it replaces"): "any publish record naming the release", the cover offer's "already out" and
"not verified" criteria, the adoption gate, the YouTube step's "already out", the pitch-only branch's
claim check, and the story Shorts step's "already on the channel".
"""

from __future__ import annotations

from typing import Any

from .common import Refusal, ts
from .distrokid import tokens

# `unknown`: listed, its state not shown; listed is out whatever the state.
LISTED = ("live", "scheduled", "in_review", "processing", "needs_fix", "rejected", "taken_down", "unknown")
# Which parts each irreversible act depends on, read in the run that does it.
ACTS = {"regenerate": ("youtube", "distrokid"), "upscale": ("youtube", "distrokid"),
        "upload": ("youtube", "distrokid"), "story-shorts": ("youtube",), "submit": ("distrokid",)}
# The parts an act needs read in this run even when the release is out already: an upload and the story
# Shorts ask what the queue holds of the release, which the distributor's "live" does not answer; a submit
# asks what is on the distributor, which a public video does not answer (a cover act on an out release is
# refused for being out, so it needs nothing more). `youtube` is the queue's part (`scan publications`).
MUST_READ = {"upload": ("youtube",), "story-shorts": ("youtube",), "submit": ("distrokid",)}
# The steps that hold each platform's access (the recipe's step access), named when a part is missing.
READERS = {"youtube": "Create cover images, Create music story shorts or Propose the release's posts",
           "distrokid": "Create cover images, Create text content, Create music story shorts, Propose the "
                        "release's posts, Distribute single to DistroKid or Propose story shorts"}


def _listed(state: Any) -> bool:
    return state in LISTED


# Where a publication is, as youtube-records' `publications` reads it (its `out`), that says nothing either
# way: the worker is acting on it, or its outcome is unknown. Never read as not out (its contract, rule 19).
UNCERTAIN = ("in_flight", "unknown")


def compute(scan: dict[str, Any] | None, publications: list[dict[str, Any]], release: dict[str, Any] | None, *,
            run_started: str | None = None, fresh_for: str | None = None, title: str | None = None) -> dict[str, Any]:
    """`publications`: this release's own set, as youtube-records' `publications` facts (`video_id`, `role`,
    `format`, `out`, `platform`, …), read by the queue's part. `title`: the bound title (cmr.py
    `release_title`); without it, the release record's."""
    scan = scan or {}
    yt = scan.get("youtube") if isinstance(scan.get("youtube"), dict) else None
    dk = scan.get("distrokid") if isinstance(scan.get("distrokid"), dict) else None
    yt_ok = bool(yt and yt.get("verified"))
    dk_state = (dk or {}).get("state")
    dk_ok = dk_state is not None and dk_state != "not verified"
    bound = title is not None
    title = title or (release or {}).get("title")
    if yt_ok and bound and yt.get("title_tokens") != tokens(title):
        # The queue's part read under another title is no read of this song; what it found public or
        # scheduled still counts as out (in doubt, an act is refused, never permitted).
        yt_ok = False
    if dk_ok and not _listed(dk_state) and (not isinstance(dk.get("title_tokens"), list) or
                                             (title and dk["title_tokens"] != tokens(title))):
        # "Absent" under another title (a working title since renamed) says nothing of this song. A listing
        # stays out: taking an act for out when in doubt refuses it, never permits it.
        dk = {"state": "not verified", "reason": f"the distributor was read for {dk.get('title_tokens')}, not for "
              f"this release's title {title!r}: read it again", "as_of": dk.get("as_of")}
        dk_ok = False

    # The format this release's set holds a video as, `long`, wins over a part's own list of it: a short
    # song's full video runs under YouTube's 180-second Short limit, and a read that took it for a Short
    # made a public song read as having no full video. An item only ever makes a video long.
    recorded = {f["video_id"]: "long" for f in publications if f.get("video_id") and f.get("format") == "long"}

    def entry(v: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
        got = {k: v.get(k) for k in keys if k in v}
        if v.get("video_id") in recorded:
            got["format"] = recorded[v["video_id"]]
        return got

    # An item the queue holds public or scheduled is out, as the publication says (a handed-off one is
    # scheduled, a published one public by the visibility it records). One whose visibility was never
    # recorded (`on_platform`: recorded from the owner's link, or held for him after the platform took it)
    # is out as the platform holds it: no step reads the channel to place it (the owner, 2026-12-24), and
    # in doubt an act is refused, never permitted.
    def held(f: dict[str, Any]) -> dict[str, Any]:
        return {"video_id": f.get("video_id"), "format": f.get("format"), "title": f.get("title"),
                "role": f.get("role"), **({"platform": f["platform"]} if f.get("platform") else {}),
                **({"status": "on_platform"} if f.get("out") == "on_platform" else {})}

    held_public = [held(f) for f in publications if f.get("out") in ("public", "on_platform")]
    held_scheduled = [held(f) for f in publications if f.get("out") == "scheduled"]
    public: list[dict[str, Any]] = []
    seen: set[str] = set()
    for p in [*((yt or {}).get("public") or []), *held_public]:
        vid = p.get("video_id")
        if vid and vid not in seen:
            seen.add(vid)
            public.append(entry(p, ("video_id", "format", "published_at", "title", "story", "role", "platform",
                                    "status")))
    scheduled: list[dict[str, Any]] = []
    for s in [*((yt or {}).get("scheduled") or []), *held_scheduled]:
        vid = s.get("video_id")
        if vid is None or vid not in seen:
            seen.add(vid)
            scheduled.append(entry(s, ("video_id", "publish_at", "title", "format", "story", "role", "platform")))
    uncertain = [{k: f.get(k) for k in ("id", "role", "state", "out", "video_id")}
                 for f in publications if f.get("out") in UNCERTAIN]

    if dk_ok:
        distrokid = {k: dk.get(k) for k in ("state", "release_date", "albumuuid", "upc", "isrc", "stores", "as_of")
                     if dk.get(k) is not None}
    elif release and _listed(release.get("distributor_state")):
        # The release record keeps what an earlier read saw; a listing seen once is a fact.
        distrokid = {"state": release["distributor_state"], "release_date": release.get("date"),
                     "albumuuid": release.get("albumuuid"), "from": "release record"}
    else:
        distrokid = {"state": "not verified", **({"reason": dk.get("reason")} if dk and dk.get("reason") else {})}

    if public or scheduled or _listed(distrokid.get("state")):
        out: Any = True
    elif yt_ok and dk_ok and not uncertain:
        out = False
    else:
        out = "not verified"

    answer = {"verified": {"youtube": yt_ok, "distrokid": dk_ok,
                           "as_of": {"youtube": (yt or {}).get("as_of"), "distrokid": (dk or {}).get("as_of")}},
              "public": public, "scheduled": scheduled, "distrokid": distrokid, "out": out,
              **({"uncertain": uncertain} if uncertain else {})}
    if fresh_for is not None:
        check_fresh(answer, fresh_for, run_started)
    return answer


def check_fresh(answer: dict[str, Any], act: str, run_started: str | None, since: str | None = None) -> None:
    """Refuse an act on a read older than this run (or than `since`, e.g. the owner's answer)."""
    if act not in ACTS:
        raise Refusal("USAGE", f"--fresh-for takes {', '.join(ACTS)}")
    floor_at = max((t for t in (ts(run_started), ts(since)) if t is not None), default=None)
    floor = floor_at.isoformat().replace("+00:00", "Z") if floor_at else ""
    for part in ACTS[act]:
        must = part in MUST_READ.get(act, ())
        if not answer["verified"][part]:
            if answer["out"] is True and not must:
                continue  # out already; the caller reports it
            raise Refusal("EXPOSURE_NOT_VERIFIED",
                          f"whether this release is out is not verified: {part} has not been read for it. The "
                          f"{act} waits until a step that reads {part} has read it ({READERS[part]}); "
                          "Create cover images reads both", part=part)
        as_of = answer["verified"]["as_of"][part] or ""
        if floor_at is not None and (ts(as_of) is None or ts(as_of) < floor_at):
            raise Refusal("SCAN_STALE", f"the {part} read of this release is from {as_of}, before "
                          f"{'the owner answered' if ts(since) and (ts(run_started) is None or ts(since) > ts(run_started)) else 'this run started'}"
                          f" ({floor}): read {part} again in this run before the {act}", part=part)
    if act == "submit":
        # The submit's own question is the distributor's state, never `out`: listed in any state → it is
        # released already; absent while a post of the song is public or scheduled → the owner says
        # whether it is submitted (the plan's "YouTube done, DistroKid not"); absent elsewhere → submit.
        state = answer["distrokid"].get("state")
        answer["submit"] = "listed" if _listed(state) else "ask" if answer["out"] is True else "submit"
    if act == "upload":
        # The upload's own question is whether this release's full video exists, public or scheduled: a
        # listing on the distributor, or Shorts and Reels, leave it to be uploaded (6.0 reconciles the
        # other formats).
        full = [v for v in [*answer["public"], *answer["scheduled"]] if v.get("format") == "long"]
        answer["upload"] = "full-out" if full else "upload"
