"""Routing for single posts and format checks for approved sources."""
import asyncio
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

import instagram_session
from media import HIDDEN, MediaError


INSTAGRAM_HOSTS = {"instagram.com", "www.instagram.com"}
X_HOSTS = {"x.com", "www.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"}
X_SHARE = {"a", "s", "t", "ref_src", "utm_source", "utm_medium", "utm_campaign", "utm_content"}
RESERVED = {
    "url", "next", "redirect", "redirect_url", "redirect_uri", "return_to",
    "target", "dest", "continue", "list", "playlist", "img_index", "index",
    "id", "v", "video_id", "media_id", "reel_id", "shortcode",
}


def route(url):
    if not isinstance(url, str) or len(url) > 2048 or not re.fullmatch(
            r"https://[A-Za-z0-9./_?=&%-]+", url):
        raise MediaError("Invalid HTTPS link.")
    parts = urlsplit(url)
    host, path = parts.netloc.lower(), parts.path
    if host in X_HOSTS:
        status = re.fullmatch(r"/([A-Za-z0-9_]{1,15})/status/([1-9][0-9]{0,19})/?", path)
        if not status:
            raise MediaError("A link to a single X post is required.")
        seen = set()
        for item in parts.query.split("&") if parts.query else ():
            name, _, value = item.partition("=")
            name = name.lower()
            if (name not in X_SHARE or name in seen
                    or not re.fullmatch(r"(?:[A-Za-z0-9_.=-]|%3[Dd]|%2[BbFf]|%5[Ee]){1,256}", value)):
                raise MediaError("Unsupported X link parameter.")
            seen.add(name)
        account, post_id = status.groups()
        return "Twitter", f"https://x.com/{account}/status/{post_id}"
    story = re.fullmatch(r"/stories/([A-Za-z0-9._]{1,30})/([0-9]{1,25})/?", path)
    if host in INSTAGRAM_HOSTS and path.startswith("/stories/"):
        if not story or story[1] == "highlights" or not re.fullmatch(r"[1-9][0-9]{5,24}", story[2]):
            raise MediaError("Only a link to a single Instagram story is supported. Highlights are not.")
        seen = set()
        for item in parts.query.split("&") if parts.query else ():
            name, _, value = item.partition("=")
            name = name.lower()
            if (not re.fullmatch(r"[a-z0-9_.-]{1,64}", name) or name in seen or name in RESERVED
                    or not re.fullmatch(r"(?:[A-Za-z0-9_.=-]|%3[Dd]|%2[BbFf]){1,256}", value)):
                raise MediaError("Unsupported Instagram parameter. A link to a single story is required.")
            seen.add(name)
        # Share tags are dropped. The source is rebuilt from the account name and story number.
        return "InstagramStory", f"https://www.instagram.com/stories/{story[1]}/{story[2]}/"
    post = re.fullmatch(r"/(reel|p)/([A-Za-z0-9_-]{1,64})/?", path)
    if host in INSTAGRAM_HOSTS and post:
        kind, shortcode = post.groups()
        seen, index = set(), None
        for item in parts.query.split("&") if parts.query else ():
            name, _, value = item.partition("=")
            name = name.lower()
            if name == "img_index" and name not in seen:
                # The browser adds the open carousel item (1-based). The app's share links do not.
                if not re.fullmatch(r"[1-9][0-9]?", value) or int(value) > 20:
                    raise MediaError("Unsupported Instagram carousel item number.")
                index = int(value)
            elif (not re.fullmatch(r"[a-z0-9_.-]{1,64}", name) or name in seen
                    or name in RESERVED
                    or not re.fullmatch(r"(?:[A-Za-z0-9_.=-]|%3[Dd]|%2[BbFf]){1,256}", value)):
                raise MediaError("Unsupported Instagram parameter. A link to a single video is required.")
            seen.add(name)
        # Instagram keeps adding share tags with new names (cnvx, gwpx, jplx...). They are
        # dropped: the source is rebuilt from the verified path and the item number only.
        source = f"https://www.instagram.com/{kind}/{shortcode}/"
        return "Instagram", source + (f"?img_index={index}" if index else "")
    params = {}
    for item in parts.query.split("&") if parts.query else ():
        name, _, value = item.partition("=")
        name = name.lower()
        # Share tags change often and are dropped below. Only names that could select
        # other content are refused.
        if (name in params or not re.fullmatch(r"[a-z0-9_.-]{1,64}", name)
                or (name in RESERVED and name != "v")
                or not re.fullmatch(r"(?:[A-Za-z0-9_.=-]|%[2-9A-Fa-f][0-9A-Fa-f]){1,256}", value)):
            raise MediaError("Playlist or unsupported link parameter.")
        params[name] = value

    youtube = host in {"youtube.com", "www.youtube.com", "m.youtube.com"}
    if "v" in params and not (youtube and path == "/watch"):
        raise MediaError("Ambiguous video ID.")
    if youtube or host == "youtu.be":
        if youtube and path == "/watch":
            video = params.get("v", "")
        else:
            prefix = "/shorts/" if youtube else "/"
            video = path[len(prefix):].removesuffix("/") if path.startswith(prefix) else ""
        if re.fullmatch("[A-Za-z0-9_-]{11}", video):
            return "Youtube", "https://www.youtube.com/watch?v=" + video
    raise MediaError("A supported link to a single video or post is required.")


CDNS = {"Youtube": ("googlevideo.com",), "Instagram": ("cdninstagram.com", "fbcdn.net"),
        "InstagramStory": ("cdninstagram.com", "fbcdn.net"), "Twitter": ("video.twimg.com",)}


@dataclass(frozen=True)
class Format:
    identifier: str
    height: int
    size: int | None
    audio: bool | None


def formats(key, info, limit):
    if (not isinstance(info, dict) or info.get("_type", "video") != "video"
            or "entries" in info or info.get("has_drm") or info.get("is_live")
            or info.get("availability") not in (None, "public", "unlisted")):
        raise MediaError("Restricted, live or multi-item content is not supported.")
    choices = {}
    for item in info.get("formats") or []:
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        if not isinstance(url, str) or not re.fullmatch(r"https://[a-zA-Z0-9.-]+/[!-~]+", url):
            continue
        host = urlsplit(url).netloc.lower()
        if not any(host == domain or host.endswith("." + domain) for domain in CDNS[key]):
            continue
        height, size = item.get("height"), item.get("filesize")
        fid, audio = item.get("format_id"), item.get("acodec")
        if (item.get("ext") != "mp4" or item.get("protocol") != "https"
                or item.get("has_drm") or item.get("fragments")
                or item.get("vcodec") == "none" or type(height) is not int or height <= 0
                or not isinstance(fid, str) or not re.fullmatch(r"[\w.-]{1,128}", fid)
                or (size is not None and (type(size) is not int or not 0 < size <= limit))):
            continue
        choices[fid] = Format(fid, height, size, None if not audio else audio != "none")
    if not choices:
        raise MediaError("No direct MP4 within the size limit was found.")
    return sorted(choices.values(), key=lambda f: f.height, reverse=True)


def worker_env():
    """The token is not passed to the child process. Windows networking needs SYSTEMROOT."""
    env = {"PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1"}
    if os.name == "nt":
        env.update(PATH="", SYSTEMROOT=os.environ["SYSTEMROOT"])
    return env


async def inspect_source(key, url):
    request = [key, url]
    if key in ("Instagram", "InstagramStory"):
        session = instagram_session.read()
        if key == "InstagramStory" and not session:
            raise MediaError(instagram_session.NOT_LINKED)
        # Sent through the pipe only: never in arguments or the environment, which other
        # programs on the computer can list. Posts use it only if the public pages show no video.
        if session:
            request.append(session)
    worker = Path(__file__).with_name("platform_worker.py")
    proc = await asyncio.create_subprocess_exec(
        sys.executable, str(worker), stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        env=worker_env(), **HIDDEN)
    try:
        output, _ = await proc.communicate(json.dumps(request).encode())
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()
    if proc.returncode:
        if output:
            raise MediaError(json.loads(output)["error"])
        raise MediaError("The source could not be reached or is not supported well enough.")
    return json.loads(output)


class PlatformService:
    def __init__(self, approved_urls=(), *, seconds=30, limit=45_000_000):
        self.allowed = frozenset(route(url) for url in approved_urls)
        self.seconds = seconds
        self.limit = limit
        self.busy = False

    async def check(self, url, *, confirmed=False):
        key, canonical = route(url)
        if confirmed is not True or (key, canonical) not in self.allowed:
            raise MediaError("Local approval and user confirmation are required.")
        if self.busy:
            raise MediaError("Another job is already running.")
        self.busy = True
        try:
            async with asyncio.timeout(self.seconds):
                info = await inspect_source(key, canonical)
                return formats(key, info, self.limit)
        except TimeoutError:
            raise MediaError("The platform lookup timed out.") from None
        except (ValueError, OSError, TypeError):
            raise MediaError("The platform response could not be read.") from None
        finally:
            self.busy = False


async def main():
    import getpass

    if not sys.stdin.isatty():
        raise SystemExit("An interactive terminal is required.")
    url = getpass.getpass("Paste the link to one post you may download (hidden): ")
    try:
        key, _ = route(url)
        print(f"{key}: only format information will be looked up.")
        if input("Type yes if you have permission to download and want to run the lookup: ").strip() != "yes":
            return
        options = await PlatformService([url]).check(url, confirmed=True)
        for option in options:
            size = f"{option.size} bytes" if option.size else "unknown size"
            audio = {True: "with sound", False: "silent", None: "no sound information"}[option.audio]
            print(f"MP4 · {option.height} pixels high · {size} · {audio}")
    except MediaError as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    asyncio.run(main())
