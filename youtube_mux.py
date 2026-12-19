"""Merge one approved YouTube video into a temporary MP4, keeping its URLs in memory."""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from urllib.parse import parse_qs, urlsplit

import httpx

from media import HIDDEN, MediaEngine, MediaError, StreamError, Transfer
from platforms import inspect_source, route


# Windows cannot pass open files to FFmpeg by descriptor, so a named temporary folder is used there.
NAMED_FILES = os.name == "nt"
PREFIX = "mediahub-mux-"


def clean_leftovers():
    """Delete this bot's own folders left behind by a sudden shutdown, such as a power cut."""
    for folder in Path(tempfile.gettempdir()).glob(PREFIX + "*"):
        shutil.rmtree(folder, ignore_errors=True)


def valid_stream(url):
    return isinstance(url, str) and re.fullmatch(
        r"https://(?:[a-z0-9-]+\.)+googlevideo\.com/videoplayback\?[^#\s\\]+", url)


def identity(url):
    query = parse_qs(urlsplit(url).query, keep_blank_values=True, max_num_fields=256)
    values = [query.get(k, []) for k in ("id", "itag")]
    if any(len(v) != 1 or not v[0] for v in values):
        raise MediaError("The media ID could not be verified in the redirect.")
    return values


def pairs(info, limit):
    if (info.get("_type", "video") != "video" or "entries" in info or info.get("is_live")
            or info.get("has_drm") or info.get("availability") not in (None, "public", "unlisted")):
        raise MediaError("Restricted, live or multi-item content is not supported.")
    videos, audios = [], []
    for row in info.get("formats") or []:
        size = row.get("filesize")
        if (row.get("protocol") != "https" or row.get("has_drm") or row.get("fragments")
                or not valid_stream(row.get("url"))
                or (size is not None and (type(size) is not int or not 0 < size <= limit))):
            continue
        v, a = row.get("vcodec"), row.get("acodec")
        if (row.get("ext") == "mp4" and a == "none" and str(v).startswith(("avc1", "h264"))
                and type(row.get("height")) is int and row["height"] > 0):
            videos.append(row)
        if (row.get("ext") in ("m4a", "mp4") and v == "none"
                and str(a).startswith(("mp4a", "aac"))):
            audios.append(row)
    if not audios:
        raise MediaError("No suitable direct AAC audio stream found.")
    if not videos:
        raise MediaError("No suitable direct H.264 video stream found.")
    options = {}
    for video in sorted(videos, key=lambda x: x["height"], reverse=True):
        for audio in sorted(audios, key=lambda x: x.get("filesize") or 0, reverse=True):
            if (video.get("filesize") or 0) + (audio.get("filesize") or 0) <= limit:
                options.setdefault((video.get("width"), video["height"]), (video, audio))
                break
    if not options:
        raise MediaError("Audio and video together exceed the size limit.")
    return options


def choose(info, limit, resolution=None):
    options = pairs(info, limit)
    if resolution is None:
        return next(iter(options.values()))
    if resolution not in options:
        raise MediaError("The chosen quality is no longer available. Send the link again.")
    return options[resolution]


@dataclass(frozen=True)
class Result:
    width: int
    height: int
    audio: str
    size: int
    duration: float


async def run(tool, *args, **kwargs):
    proc = await asyncio.create_subprocess_exec(
        tool, "-v", "error", *args, stderr=asyncio.subprocess.DEVNULL, **HIDDEN, **kwargs)
    try:
        data, _ = await proc.communicate()
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()
    if proc.returncode:
        raise MediaError(f"{tool} failed.")
    return data


COPY = ("-map", "0:v:0", "-map", "1:a:0", "-map_metadata", "-1", "-c", "copy", "-f", "mp4")


async def join_named(video, audio, output):
    with tempfile.TemporaryDirectory(prefix=PREFIX) as folder:
        inputs = []
        for name, file in (("v.mp4", video), ("a.mp4", audio)):
            file.seek(0)
            path = Path(folder) / name
            with open(path, "wb") as copy:
                shutil.copyfileobj(file, copy)
            inputs.extend(["-protocol_whitelist", "file", "-f", "mov", "-i", str(path)])
        result = Path(folder) / "out.mp4"
        await run("ffmpeg", "-nostdin", *inputs, *COPY, str(result))
        with open(result, "rb") as merged:
            shutil.copyfileobj(merged, output)
        output.flush()


async def join(video, audio, output):
    inputs = []
    for file in (video, audio):
        file.seek(0)
        inputs.extend(["-protocol_whitelist", "fd", "-f", "mov", "-fd", str(file.fileno()), "-i", "fd:"])
    await run("ffmpeg", "-nostdin", *inputs, *COPY, "fd:",
              pass_fds=(video.fileno(), audio.fileno()), stdout=output)


async def merge(video, audio, output, limit):
    await (join_named if NAMED_FILES else join)(video, audio, output)
    size = os.fstat(output.fileno()).st_size
    if not 0 < size <= limit:
        raise MediaError("The merged file has an invalid size.")
    output.seek(0)
    data = await run("ffprobe", "-protocol_whitelist", "fd", "-f", "mov",
                     "-count_packets", "-show_entries",
                     "stream=codec_name,width,height,duration,nb_read_packets", "-of", "json",
                     "fd:", stdin=output, stdout=asyncio.subprocess.PIPE)
    v, a = json.loads(data)["streams"]
    duration = float(v["duration"])
    if (v["codec_name"] != "h264" or a["codec_name"] != "aac"
            or min(int(s["nb_read_packets"]) for s in (v, a)) <= 0
            or duration <= 0 or abs(duration - float(a["duration"])) > 1):
        raise MediaError("Audio and video could not be verified.")
    output.seek(0)
    return Result(v["width"], v["height"], a["codec_name"], size, duration)


class YoutubeMux(MediaEngine):
    async def _stream(self, source, file, **kwargs):
        def checked(locations):
            if len(locations) != 1 or not valid_stream(locations[0]):
                raise MediaError("The media redirect target was refused.")
            if identity(source) != identity(locations[0]):
                raise MediaError("The media or format ID changed.")
            return locations[0]

        seen = set()
        url = source
        while len(seen) < 3 and url not in seen:
            seen.add(url)
            result = await self._download(url, file, redirect=checked, **kwargs)
            if isinstance(result, int):
                return result
            url = result
        raise MediaError("Too many media redirects.")

    def __init__(self, approved_urls=(), **kwargs):
        super().__init__([route(url)[1] for url in approved_urls], **kwargs)

    async def _fetch(self, info, resolution, output):
        video, audio = choose(info, self.limit, resolution)
        with tempfile.TemporaryFile() as vf, tempfile.TemporaryFile() as af:
            self.progress = Transfer(self.limit, audio=True)
            tasks = [asyncio.create_task(self._stream(video["url"], vf)),
                     asyncio.create_task(self._stream(audio["url"], af, mime="audio/mp4"))]
            try:
                await asyncio.gather(*tasks)
            finally:
                # Finish cancellation before closing either file or refreshing stale URLs.
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
            self.progress.preparing = True
            copies = 3 if NAMED_FILES else 1
            if shutil.disk_usage(tempfile.gettempdir()).free < copies * self.limit + 64_000_000:
                raise MediaError("Not enough disk space to merge the streams.")
            result = await merge(vf, af, output, self.limit)
            if resolution and (result.width, result.height) != resolution:
                raise MediaError("The file resolution does not match your choice.")
            return result

    @asynccontextmanager
    async def open(self, url, *, confirmed=False, resolution=None, info=None):
        """info is the lookup result behind the menu. Without it the source is looked up here."""
        key, canonical = route(url)
        if key != "Youtube" or confirmed is not True or canonical not in self.approved:
            raise MediaError("Permission and confirmation are required.")
        if self.busy:
            raise MediaError("Another job is already running.")
        self.busy = True
        try:
            with tempfile.TemporaryFile() as output:
                try:
                    async with asyncio.timeout(self.seconds):
                        result = None
                        if info:
                            try:
                                result = await self._fetch(info, resolution, output)
                            except StreamError:
                                pass  # The stored URL no longer works. Look it up once more.
                        if result is None:
                            info = await asyncio.wait_for(inspect_source(key, canonical), 30)
                            result = await self._fetch(info, resolution, output)
                except (TimeoutError, httpx.TimeoutException):
                    raise MediaError("Time limit exceeded.") from None
                except (httpx.HTTPError, OSError, KeyError, ValueError, TypeError):
                    raise MediaError("Transfer or file verification error.") from None
                yield output, result
        finally:
            self.busy = False
