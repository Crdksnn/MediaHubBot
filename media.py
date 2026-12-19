"""Download pre-approved direct MP4 sources."""
import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time

import httpx


# On Windows, keep the background bot from opening console windows for its helper tools.
HIDDEN = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


class MediaError(Exception):
    pass


class StreamError(MediaError):
    """The server refused the media URL, for example because it expired."""


@dataclass(frozen=True)
class Video:
    size: int
    width: int
    height: int
    codec: str


async def public_ip(host):
    records = await asyncio.get_running_loop().getaddrinfo(
        host, 443, type=socket.SOCK_STREAM
    )
    for _, _, _, _, address in records:
        ip = ipaddress.ip_address(address[0])
        if ip.is_global and not ip.is_multicast and not ip.is_reserved:
            return str(ip)
    raise MediaError("No public network address found.")


async def probe(file, size):
    file.seek(0)
    process = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-protocol_whitelist", "pipe",
        "-f", "mov", "-select_streams", "V:0",
        "-show_entries", "stream=width,height,codec_name", "-of", "json",
        "pipe:0", stdin=file, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, **HIDDEN,
    )
    try:
        output, _ = await process.communicate()
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()
    try:
        stream = json.loads(output)["streams"][0]
        if process.returncode or min(stream["width"], stream["height"]) <= 0:
            raise ValueError
        return Video(size, stream["width"], stream["height"], stream["codec_name"])
    except (ValueError, TypeError, KeyError, IndexError):
        raise MediaError("No readable video stream found.") from None


class Transfer:
    """One attempt. All mutations run on the same event loop, without awaits."""
    def __init__(self, limit, audio=False):
        self.limit = limit
        self.started = time.monotonic()
        self.done = {"video/mp4": 0}
        if audio:
            self.done["audio/mp4"] = 0
        self.totals = {}
        self.preparing = False

    def header(self, kind, length):
        self.totals[kind] = length
        if sum(self.totals.get(k, n) for k, n in self.done.items()) > self.limit:
            raise MediaError("The file exceeded the size limit.")

    def add(self, kind, count):
        if sum(self.done.values()) + count > self.limit:
            raise MediaError("The file exceeded the size limit.")
        self.done[kind] = self.done.get(kind, 0) + count


class MediaEngine:
    def __init__(self, approved_urls=(), *, limit=45_000_000, seconds=90, transport=None):
        # The allowlist comes from local configuration only.
        self.approved = frozenset(approved_urls)
        self.limit = limit
        self.seconds = seconds
        self.transport = transport
        self.progress = Transfer(limit)
        self.busy = False

    async def _download(self, url, file, *, mime="video/mp4", budget=None, redirect=None):
        limit = self.limit if budget is None else min(budget, self.limit)
        host = httpx.URL(url).host
        # Pin the DNS result to the connection and keep the host name for TLS verification.
        ip = await public_ip(host)
        target = httpx.URL(url).copy_with(host=ip)
        headers = {"Host": host, "Accept-Encoding": "identity"}
        async with httpx.AsyncClient(transport=self.transport, trust_env=False,
                                     follow_redirects=False, timeout=10) as client:
            async with client.stream("GET", target, headers=headers,
                                     extensions={"sni_hostname": host}) as response:
                if response.status_code != 200:
                    if response.is_redirect:
                        if redirect and response.status_code in (301, 302, 303, 307, 308):
                            return redirect(response.headers.get_list("location"))
                        raise MediaError("Unexpected redirect refused.")
                    raise StreamError(f"Could not fetch the stream (HTTP {response.status_code}).")
                if (response.headers.get("content-type", "").split(";")[0].strip().lower()
                        != mime or response.headers.get("content-encoding", "identity") != "identity"):
                    raise MediaError("Only direct MP4 is supported.")
                length = response.headers.get("content-length")
                if length is not None and (not re.fullmatch("[0-9]{1,12}", length)
                                           or not 0 < int(length) <= limit):
                    raise MediaError("The file size is invalid or too large.")
                if length is not None:
                    self.progress.header(mime, int(length))
                size = 0
                async for chunk in response.aiter_bytes(65536):
                    size += len(chunk)
                    if size > limit:
                        raise MediaError("The file exceeded the size limit.")
                    if shutil.disk_usage(tempfile.gettempdir()).free < len(chunk) + 64_000_000:
                        raise MediaError("Not enough disk space.")
                    self.progress.add(mime, len(chunk))
                    file.write(chunk)
                    await asyncio.sleep(0)
                if length is not None and size != int(length):
                    raise MediaError("The download is incomplete.")
                file.seek(4)
                if file.read(4) != b"ftyp":
                    raise MediaError("Invalid MP4 header.")
                self.progress.header(mime, size)
                return size

    @asynccontextmanager
    async def open_video(self, url, *, confirmed=False):
        if confirmed is not True:
            raise MediaError("Download permission must be confirmed.")
        if (url not in self.approved or len(url) > 2048 or
                not re.fullmatch(r"https://(?:[a-z0-9-]+\.)+[a-z]{2,63}/[A-Za-z0-9_/-]+\.mp4", url)):
            raise MediaError("Unsupported source.")
        if self.busy:
            raise MediaError("Another job is already running.")
        self.busy = True
        try:
            with tempfile.TemporaryFile() as file:
                try:
                    self.progress = Transfer(self.limit)
                    async with asyncio.timeout(self.seconds):
                        size = await self._download(url, file)
                        video = await probe(file, size)
                except (TimeoutError, httpx.TimeoutException):
                    raise MediaError("The job timed out.") from None
                except (OSError, httpx.HTTPError, httpx.InvalidURL, UnicodeError):
                    raise MediaError("Connection, disk or FFprobe error.") from None
                file.seek(0)
                yield file, video
        finally:
            self.busy = False
