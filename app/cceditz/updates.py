"""Looks on GitHub for a newer release. Only the public release list is read: nothing about the user is sent."""

from __future__ import annotations

import json
import re
import urllib.request

from .version import VERSION

REPO = "sonic77live/cceditz"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOAD_PAGE = f"https://github.com/{REPO}/releases/latest"


def parse(version: str) -> tuple[int, ...] | None:
    """"v1.0.12" -> (1, 0, 12); None for anything that is not a plain version number (like "dev")."""
    match = re.fullmatch(r"v?(\d+(?:\.\d+)*)", version.strip())
    return tuple(int(part) for part in match.group(1).split(".")) if match else None


def is_newer(latest: str, current: str) -> bool:
    new, old = parse(latest), parse(current)
    return bool(new and old and new > old)


def latest_release(timeout: float = 8) -> dict:
    """{"version": "1.0.12", "url": page of that release, "notes": its text} of the newest published release."""
    request = urllib.request.Request(LATEST_API, headers={"Accept": "application/vnd.github+json", "User-Agent": "CCEditz"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = json.load(response)
    return {"version": str(data.get("tag_name", "")).lstrip("v"), "url": data.get("html_url") or DOWNLOAD_PAGE,
            "notes": data.get("body") or ""}


def check(current: str = VERSION) -> dict | None:
    """The newer release, or None when this copy is up to date, run from source, or GitHub cannot be reached."""
    if parse(current) is None:
        return None
    try:
        release = latest_release()
    except Exception:  # offline or GitHub down: try again next start
        return None
    return release if is_newer(release["version"], current) else None
