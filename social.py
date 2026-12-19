"""Single-file MP4 flow for Instagram posts, Instagram stories and X."""
import asyncio
from contextlib import asynccontextmanager
import json
import math
import re
import tempfile
from urllib.parse import urlsplit

import httpx

from media import Transfer, MediaEngine, MediaError, StreamError
from platforms import CDNS, inspect_source, route
from youtube_mux import Result, run


def options(key, info, limit=45_000_000):
    if (key not in ("Instagram", "InstagramStory", "Twitter") or not isinstance(info, dict)
            or info.get("_type", "video") != "video" or "entries" in info
            or info.get("availability") not in (None, "public", "unlisted")
            or info.get("has_drm") or info.get("is_live")):
        raise MediaError("Restricted, live or multi-item posts are not supported.")
    choices = {}
    for item in info.get("formats") or []:
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        if not isinstance(url, str) or not re.fullmatch(
                r"https://[a-z0-9.-]+/[^#\s\\]+", url):
            continue
        parts = urlsplit(url)
        if not any(parts.netloc == root or parts.netloc.endswith("." + root)
                   for root in CDNS[key]):
            continue
        width, height, size = item.get("width"), item.get("height"), item.get("filesize")
        if (item.get("protocol") != "https" or item.get("has_drm") or item.get("fragments")
                or item.get("vcodec") == "none" or item.get("ext") not in (None, "mp4")
                or not parts.path.lower().endswith(".mp4")
                or any(type(x) is not int or not 0 < x <= 16384 for x in (width, height))
                or (size is not None and (type(size) is not int or not 0 < size <= limit))):
            continue
        choices.setdefault((width, height), url)
    if not choices:
        raise MediaError("No suitable single MP4 found in this post. Try a post with one video.")
    return dict(sorted(choices.items(), key=lambda pair: -pair[0][0] * pair[0][1]))


async def verify(file, size, resolution, exact=True):
    file.seek(0)
    raw = await run("ffprobe", "-protocol_whitelist", "fd", "-f", "mov",
                    "-show_entries", "stream=codec_type,codec_name,width,height:format=duration",
                    "-of", "json", "fd:", stdin=file, stdout=asyncio.subprocess.PIPE)
    data = json.loads(raw)
    videos = [s for s in data["streams"] if s["codec_type"] == "video"]
    audio = [s["codec_name"] for s in data["streams"] if s["codec_type"] == "audio"]
    duration = float(data["format"]["duration"])
    if (len(videos) != 1 or videos[0]["codec_name"] != "h264"
            or audio not in ([], ["aac"]) or not math.isfinite(duration) or duration <= 0):
        raise MediaError("Incompatible video format. H.264 is required, with AAC if there is sound.")
    actual = videos[0]["width"], videos[0]["height"]
    # For an approximate size only the aspect ratio is checked. The real resolution is reported.
    same_shape = abs(actual[0] * resolution[1] / (actual[1] * resolution[0]) - 1) <= 0.03
    if actual != resolution and (exact or not same_shape):
        raise MediaError("The downloaded video does not match the chosen quality.")
    file.seek(0)
    return Result(*actual, audio[0] if audio else "none", size, duration)


class DirectVideo(MediaEngine):
    def __init__(self, approved_urls=(), **kwargs):
        super().__init__([route(url)[1] for url in approved_urls], **kwargs)

    async def _fetch(self, key, info, resolution, file):
        target = options(key, info, self.limit).get(resolution)
        if not target:
            raise MediaError("The chosen quality is no longer available. Send the link again.")
        self.progress = Transfer(self.limit)
        size = await self._download(target, file)
        self.progress.preparing = True
        return await verify(file, size, resolution, exact=not info.get("approximate"))

    @asynccontextmanager
    async def open(self, url, *, resolution, confirmed=False, info=None):
        """info is the lookup result behind the menu. Without it the source is looked up here."""
        key, canonical = route(url)
        if (key not in ("Instagram", "InstagramStory", "Twitter") or confirmed is not True
                or canonical not in self.approved):
            raise MediaError("Permission and confirmation are required.")
        if self.busy:
            raise MediaError("Another job is already running.")
        self.busy = True
        try:
            with tempfile.TemporaryFile() as file:
                try:
                    async with asyncio.timeout(self.seconds):
                        result = None
                        if info:
                            try:
                                result = await self._fetch(key, info, resolution, file)
                            except StreamError:
                                pass  # The stored URL no longer works. Look it up once more.
                        if result is None:
                            info = await asyncio.wait_for(inspect_source(key, canonical), 30)
                            result = await self._fetch(key, info, resolution, file)
                except (TimeoutError, httpx.TimeoutException):
                    raise MediaError("The job timed out.") from None
                except (httpx.HTTPError, OSError, ValueError, TypeError, KeyError):
                    raise MediaError("The transfer or the MP4 check failed.") from None
                yield file, result
        finally:
            self.busy = False
