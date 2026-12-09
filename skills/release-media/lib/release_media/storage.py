"""Files in the run's storage, through the run's `s3` command, and provider downloads.

A provider's result URL expires within days, so every file the tool records is uploaded first and
recorded by the durable key the worker chose.
"""

from __future__ import annotations

import re
from pathlib import Path

from .common import Refusal
from .proc import call

KEY_LINE = re.compile(r"S3 Key:\s*(\S+)")


def upload(path: str | Path, name: str | None = None) -> str:
    argv = ["s3", "upload", str(path)] + (["--name", name] if name else [])
    res = call(argv, timeout=600)
    m = KEY_LINE.search(res.stdout)
    if res.code != 0 or not m:
        raise Refusal("STORAGE_FAILED", f"s3 upload of {path} failed: {(res.stderr or res.stdout).strip()[:300]}")
    return m.group(1)


def download(key: str, dest: str | Path) -> Path:
    res = call(["s3", "download", key, str(dest)], timeout=600)
    if res.code != 0 or not Path(dest).exists():
        raise Refusal("STORAGE_FAILED", f"s3 download of {key} failed: {(res.stderr or res.stdout).strip()[:300]}")
    return Path(dest)


def presign(key: str) -> str:
    res = call(["s3", "presign-get", key, "--expires-in", "3600"], timeout=120)
    m = re.search(r"https?://\S+", res.stdout)
    if res.code != 0 or not m:
        raise Refusal("STORAGE_FAILED", f"s3 presign-get of {key} failed: {(res.stderr or res.stdout).strip()[:300]}")
    return m.group(0)


def fetch_url(url: str, dest: str | Path) -> Path:
    """A provider's result, over HTTPS only, by `curl` (`--proto =https` refuses a redirect elsewhere)."""
    if not url.startswith("https://"):
        raise Refusal("PROVIDER_URL", f"the provider returned a URL the tool does not fetch: {url[:120]}")
    res = call(["curl", "-fsSL", "--proto", "=https", "--max-time", "300", "-o", str(dest), url], timeout=330)
    if res.code != 0 or not Path(dest).exists():
        raise Refusal("PROVIDER_DOWNLOAD", f"downloading the provider's result failed: {res.stderr.strip()[:300]}", 6)
    return Path(dest)
