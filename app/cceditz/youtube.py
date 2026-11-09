"""Searching YouTube and downloading videos with yt-dlp (no account or API key needed).

Downloaded files go to  %APPDATA%\\CCEditz\\downloads  and can be imported into the project right away.
Only download what you have the right to use.
"""

from __future__ import annotations

import os
import re
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import ffmpeg

VIDEO_FORMAT = ("bv*[height<=1080][vcodec^=avc1]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]/b")
AUDIO_FORMAT = "ba[ext=m4a]/ba/b"


@dataclass
class Result:
    id: str
    title: str
    channel: str
    duration: float | None  # seconds
    url: str

    @property
    def thumbnail(self) -> str:
        return f"https://i.ytimg.com/vi/{self.id}/mqdefault.jpg"

    @property
    def length_text(self) -> str:
        if not self.duration:
            return ""
        total = int(self.duration)
        hours, rest = divmod(total, 3600)
        return f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60}:{rest % 60:02d}"


def download_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    folder = Path(base) / "CCEditz" / "downloads"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _yt_dlp():
    try:
        import yt_dlp
    except ImportError as error:
        raise RuntimeError("yt-dlp is not installed. Run setup.bat again, or:  pip install yt-dlp") from error
    return yt_dlp


def _base_options() -> dict:
    options = {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True, "socket_timeout": 20}
    try:
        options["ffmpeg_location"] = str(Path(ffmpeg.find_tool("ffmpeg")).parent)
    except ffmpeg.FFmpegMissing:
        pass
    return options


def search(query: str, count: int = 15) -> list[Result]:
    """Videos matching the text, or the video behind a pasted link."""
    query = query.strip()
    if not query:
        return []
    yt_dlp = _yt_dlp()
    is_link = re.match(r"https?://", query) is not None
    options = {**_base_options(), "extract_flat": "in_playlist", "skip_download": True}
    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(query if is_link else f"ytsearch{count}:{query}", download=False)
    entries = info.get("entries") if info and info.get("_type") == "playlist" else [info]
    results = []
    for entry in entries or []:
        if not entry or not entry.get("id"):
            continue
        results.append(Result(
            id=entry["id"],
            title=entry.get("title") or entry["id"],
            channel=entry.get("channel") or entry.get("uploader") or "",
            duration=entry.get("duration"),
            url=entry.get("webpage_url") or entry.get("url") or f"https://www.youtube.com/watch?v={entry['id']}",
        ))
    return results


def fetch_thumbnail(result: Result) -> bytes | None:
    try:
        with urllib.request.urlopen(result.thumbnail, timeout=15) as response:
            return response.read()
    except Exception:
        return None


def download(result: Result, audio_only: bool = False, progress: Callable[[float], None] | None = None) -> str:
    """Downloads a video (best quality up to 1080p, as mp4) or just its sound. Returns the path of the file."""
    yt_dlp = _yt_dlp()

    def hook(info: dict) -> None:
        if progress and info.get("status") == "downloading":
            total = info.get("total_bytes") or info.get("total_bytes_estimate") or 0
            if total:
                progress(min(1.0, info.get("downloaded_bytes", 0) / total))

    options = {
        **_base_options(),
        "format": AUDIO_FORMAT if audio_only else VIDEO_FORMAT,
        "outtmpl": str(download_dir() / "%(title).80B [%(id)s].%(ext)s"),
        "windowsfilenames": True,
        "progress_hooks": [hook],
        "overwrites": False,
    }
    if not audio_only:
        options["merge_output_format"] = "mp4"
    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(result.url, download=True)
    downloads = info.get("requested_downloads") or []
    path = downloads[0].get("filepath") if downloads else None
    if not path or not Path(path).exists():
        raise RuntimeError("The download finished, but the file could not be found.")
    return path
