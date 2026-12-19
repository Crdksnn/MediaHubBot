"""Restricted one-shot yt-dlp metadata lookup. Downloads no files."""
import asyncio
import io
import json
import re
import sys
import socket
from urllib.parse import urljoin, urlsplit

import httpx
from yt_dlp import YoutubeDL
from yt_dlp.extractor import get_info_extractor
from yt_dlp.extractor.twitter import TwitterIE
from yt_dlp.networking import Request, Response

from instagram_session import NOT_LINKED, SIGNED_OUT
from media import MediaError, public_ip
from platforms import route


class SafeReport(MediaError):
    """Fixed local labels and numeric status codes only."""


def causes(error):
    queue, seen = [error], set()
    while queue and len(seen) < 12:
        exc = queue.pop(0)
        if not isinstance(exc, BaseException) or id(exc) in seen:
            continue
        seen.add(id(exc))
        yield exc
        info = getattr(exc, "exc_info", None)
        if isinstance(info, tuple) and len(info) >= 2:
            queue.append(info[1])
        queue.extend((getattr(exc, "cause", None), exc.__cause__, exc.__context__))


def diagnosis(error):
    errors = list(causes(error))
    for exc in errors:
        if isinstance(exc, SafeReport):
            return str(exc)
        if isinstance(exc, socket.gaierror):
            return "DNS could not resolve the host name."
        if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
            return "The connection to the platform timed out."
        if isinstance(exc, httpx.HTTPError):
            return "The HTTPS connection failed or was interrupted."
        if isinstance(exc, MediaError):
            return "A local source or connection check refused the request."
        status = getattr(exc, "status", None)
        if type(status) is int and 400 <= status <= 599:
            return http_reason(status)
    message = " ".join(str(exc).lower() for exc in errors)
    for words, label in [
        (("unable to extract lsd token",), "IG-INIT · The extractor did not find the expected LSD field on the start page."),
        (("instagram sent an empty media response",), "IG-EMPTY · The extractor found no media information in the response."),
        (("too many requests", "rate-limit", "rate limit", "please wait a few minutes"), "IG-RATE · The rate limit was reached."),
        (("private video", "private post", "private account", "restricted video", "who follow this account"), "The content is private or restricted."),
        (("sign in", "login required", "not a bot", "login page", "log in to", "login_required"), "The platform asks for a login or verification."),
        (("no video in this post",), "No video found in the post."),
        (("unable to extract", "failed to parse", "invalid json"), "The extractor could not parse the platform response."),
        (("video unavailable", "not available"), "The video is not available from this link."),
        (("javascript", "js runtime", "challenge"), "JavaScript support or platform verification is required."),
        (("no video formats", "only images", "no formats"), "The extractor found no video format."),
    ]:
        if any(word in message for word in words):
            return label
    return "The extractor got no media information. The cause is unknown."


def http_reason(status):
    reason = {401: "Authentication required.", 403: "Access denied.",
              404: "Source not found.", 429: "Rate limit exceeded."}
    return f"HTTP {status} · " + reason.get(status, "The platform request failed.")


HOSTS = {
    "Youtube": {"www.youtube.com", "youtube.com", "youtubei.googleapis.com"},
    "Instagram": {"www.instagram.com", "i.instagram.com", "instagram.com"},
    # The session key is attached to these requests only.
    "InstagramStory": {"www.instagram.com"},
    "Twitter": {"x.com", "www.x.com", "api.x.com", "api.twitter.com",
                "twitter.com", "cdn.syndication.twimg.com"},
}


# X answers 404 to the default httpx name. We send our own name and do not imitate a browser.
CLIENT_NAME = "MediaHubBot/0.1"


def youtube_redirect(source, locations, seen):
    rejected = "HTTP 303: refused a target that could not be verified."
    if len(locations) != 1 or not re.fullmatch(r"[!-~]{1,4096}", locations[0]) or "\\" in locations[0]:
        raise SafeReport(rejected)
    try:
        dest = urljoin(source, locations[0])
        parts = urlsplit(dest)
    except ValueError:
        raise SafeReport(rejected) from None
    if parts.scheme != "https":
        raise SafeReport(rejected)
    host = parts.netloc.lower()
    if host in {"www.google.com", "google.com", "www.youtube.com"} and parts.path.startswith("/sorry"):
        raise SafeReport("HTTP 303: Google redirected to a verification page. Stopped.")
    if host in {"consent.google.com", "consent.youtube.com"}:
        raise SafeReport("HTTP 303: Google redirected to a consent page. Stopped.")
    if host == "accounts.google.com" or parts.path == "/signin":
        raise SafeReport("HTTP 303: stopped a redirect to a login page.")
    if host not in {"www.youtube.com", "youtube.com"}:
        raise SafeReport(rejected + " (other site)")
    if parts.path != "/watch" and not parts.path.startswith("/shorts/"):
        raise SafeReport(rejected + " (other YouTube page)")
    try:
        same = route(source) == route(dest)
    except MediaError:
        same = False
    if not same:
        raise SafeReport(rejected + " (not the same video)")
    if dest in seen or len(seen) >= 3:
        raise SafeReport("HTTP 303: redirect loop or step limit.")
    return dest


def x_stage(target):
    # Do not add raw paths, queries, headers or identifiers to the report.
    path = target.path
    if path == "/1.1/guest/activate.json":
        return "guest session"
    if path.startswith("/i/api/graphql/"):
        if path.endswith("/TweetResultByRestId"):
            return "GraphQL TweetResultByRestId"
        return "GraphQL"
    if path.startswith("/1.1/statuses/show/"):
        return "post API"
    if target.host == "cdn.syndication.twimg.com" and path == "/tweet-result":
        return "embedded post"
    return "other X request"


class DirectTwitterIE(TwitterIE):
    @classmethod
    def ie_key(cls):
        return "Twitter"

    def _extract_variant_formats(self, variant, video_id):
        if ".m3u8" in (variant.get("url") or ""):
            return [], {}
        return super()._extract_variant_formats(variant, video_id)


class RestrictedDL(YoutubeDL):
    def to_stderr(self, message, *args, **kwargs):
        # Raw yt-dlp error output may contain the post ID.
        return

    def __init__(self, key, session=None):
        self.key = key
        self.session = session if key == "InstagramStory" else None
        # The signed-in client also serves the post fallback, which logs and reports differently.
        self.label, self.missing = "story", GONE
        self.steps = []
        self.remaining = 12_000_000
        self.requests_left = 12
        super().__init__({
            "quiet": True, "no_warnings": True, "cachedir": False, "noplaylist": True,
            "skip_download": True, "retries": 0, "extractor_retries": 0,
            "js_runtimes": {}, "remote_components": set(), "socket_timeout": 8,
            "extractor_args": {"youtube": {"skip": ["hls", "dash"]}},
        }, auto_init=False)
        # Given a class, yt-dlp would use its own TwitterIE. An instance is required.
        self.add_info_extractor(DirectTwitterIE() if key == "Twitter" else get_info_extractor(key))

    def urlopen(self, req):
        return self._request_checked(req, ())

    def _request_checked(self, req, seen):
        if isinstance(req, str):
            req = Request(req)
        if (not isinstance(req, Request) or req.method not in ("GET", "POST", "HEAD")
                or not re.fullmatch(r"https://[a-z0-9.-]+/[!-~]*", req.url)
                or self.requests_left <= 0):
            raise SafeReport("Unsupported request.")
        target = httpx.URL(req.url)
        host = target.host
        if host not in HOSTS[self.key]:
            category = {
                "manifest.googlevideo.com": "segmented stream",
                "i.ytimg.com": "preview",
                "music.youtube.com": "YouTube Music",
                "m.youtube.com": "mobile YouTube",
                "accounts.google.com": "login",
                "consent.youtube.com": "consent",
                "www.google.com": "Google",
            }.get(host, "other")
            raise SafeReport(f"The target is not on the allowlist ({category}).")
        self.requests_left -= 1
        address = asyncio.run(public_ip(host))
        headers = {k: v for k, v in req.headers.items()
                   if k.lower() not in {"cookie", "host", "accept-encoding", "proxy-authorization"}}
        headers.update({"Host": host, "Accept-Encoding": "identity"})
        if self.key in ("Twitter", "Instagram", "InstagramStory"):
            headers["User-Agent"] = CLIENT_NAME
        if self.session:
            headers["Cookie"] = "sessionid=" + self.session
        with httpx.Client(trust_env=False, timeout=8, follow_redirects=False) as client:
            with client.stream(req.method, target.copy_with(host=address), headers=headers,
                               content=req.data, extensions={"sni_hostname": host}) as response:
                if self.key == "Twitter":
                    status = response.status_code
                    self.steps.append(f"{req.method} {x_stage(target)} {status}")
                    if status >= 400:
                        raise SafeReport(http_reason(status))
                    if response.is_redirect:
                        raise SafeReport("The X redirect was not followed.")
                if self.key == "InstagramStory":
                    status = response.status_code
                    self.steps.append(f"{self.label} {status}")
                    if response.is_redirect or status in (401, 403):
                        raise SafeReport(SIGNED_OUT)
                    if status == 404:
                        raise SafeReport(self.missing)
                    if status >= 400:
                        raise SafeReport(http_reason(status))
                if self.key == "Instagram":
                    stage = ("access" if target.path.endswith("/get_ruling_for_content/")
                             else "media" if target.path == "/api/graphql"
                             else "embed" if target.path.endswith("/embed/captioned/")
                             else "post" if target.path.startswith(("/p/", "/reel/"))
                             else "start")
                    status = response.status_code
                    self.steps.append(f"{stage} {status}")
                    if response.is_redirect:
                        dest = urlsplit(urljoin(req.url, response.headers.get("location", "")))
                        if dest.hostname in HOSTS["Instagram"] and dest.path.startswith("/accounts/login"):
                            raise SafeReport("Instagram redirected to the login page.")
                        raise SafeReport("The Instagram redirect was not followed.")
                    if status >= 400:
                        raise SafeReport(http_reason(status))
                    if response.headers.get("content-encoding", "identity") != "identity":
                        raise SafeReport("The compression type of the Instagram response is not supported.")
                if response.status_code == 303 and self.key == "Youtube":
                    if req.method != "GET":
                        raise SafeReport("HTTP 303: refused a redirect for a request other than GET.")
                    chain = (*seen, req.url)
                    dest = youtube_redirect(req.url, response.headers.get_list("location"), chain)
                    return self._request_checked(Request(dest), chain)
                if (not 200 <= response.status_code < 300
                        or response.headers.get("content-encoding", "identity") != "identity"):
                    raise SafeReport(f"Unsupported platform response (HTTP {response.status_code}).")
                body = io.BytesIO()
                for chunk in response.iter_bytes(65536):
                    self.remaining -= len(chunk)
                    if self.remaining < 0:
                        raise SafeReport("The response is too large.")
                    body.write(chunk)
                body.seek(0)
                return Response(body, req.url, response.headers, status=response.status_code)


class Final(SafeReport):
    """A definite answer about the post. No further source is tried."""


def item_index(url):
    """The 1-based carousel item from a verified link, or None."""
    query = urlsplit(url).query
    return int(query.partition("=")[2]) if query.startswith("img_index=") else None


def carousel(items, index):
    """Pick one video from a multi-item post. Each item is a video's info or None for a photo."""
    if index is not None:
        if index > len(items):
            raise Final(f"This post has {len(items)} items. Item {index} does not exist.")
        if items[index - 1] is None:
            raise Final(f"Item {index} of this post is a photo. Only videos are supported.")
        return items[index - 1]
    videos = [(number, info) for number, info in enumerate(items, 1) if info]
    if not videos:
        raise Final("This post has no video.")
    if len(videos) == 1:
        return videos[0][1]
    listing = []
    for number, info in videos[:10]:
        best = max(info["formats"], key=lambda f: (f.get("width") or 0) * (f.get("height") or 0))
        listing.append({"index": number, "width": best.get("width"), "height": best.get("height")})
    return {"carousel": listing}


class MissingVideo(Exception):
    pass


def embed_video(node):
    """A video node's info, None for a photo. Raises MissingVideo if the page hides the video."""
    if not node.get("is_video"):
        return None
    video, size = node.get("video_url"), node["dimensions"]
    width, height = size["width"], size["height"]
    if not isinstance(video, str):
        raise MissingVideo
    # The size on the page may belong to the cover. The real resolution is measured after download.
    return {"approximate": True, "formats": [{
        "url": video, "format_id": "embed", "ext": "mp4", "protocol": "https",
        "width": width, "height": height,
        "acodec": "none" if node.get("has_audio") is False else None}]}


def instagram_embed(client, url):
    """The video on Instagram's public embed page, a list of carousel videos, or None."""
    code = urlsplit(url).path.split("/")[2]
    page = client.urlopen(f"https://www.instagram.com/p/{code}/embed/captioned/").read()
    found = re.search(r'"contextJSON"\s*:\s*("(?:[^"\\]|\\.)*")', page.decode("utf-8", "replace"))
    try:
        data = json.loads(json.loads(found[1]))["gql_data"]
        media = data.get("shortcode_media") or data["xdt_shortcode_media"]
        if media["shortcode"] != code:
            return None
        children = media.get("edge_sidecar_to_children")
        if children:
            nodes = [edge["node"] for edge in children["edges"]][:20]
            if not nodes:
                return None
            return carousel([embed_video(node) for node in nodes], item_index(url))
        return embed_video(media)
    except (TypeError, ValueError, KeyError, AttributeError, MissingVideo):
        return None


# Instagram's public web app ID, also used by yt-dlp. It identifies the app, not a person.
IG_APP_ID = "936619743392459"
GONE = ("This story is not available. It may be older than 24 hours, deleted, "
        "or hidden from your Instagram account.")


def instagram_json(client, url):
    response = client.urlopen(Request(url, headers={"X-IG-App-ID": IG_APP_ID, "Accept": "*/*"}))
    try:
        data = json.loads(response.read())
    except (ValueError, UnicodeError):
        raise SafeReport(SIGNED_OUT) from None
    if not isinstance(data, dict) or data.get("require_login") or data.get("message") == "login_required":
        raise SafeReport(SIGNED_OUT)
    return data


def instagram_story(client, url):
    """One video story, seen through the owner's own Instagram session."""
    account, story = urlsplit(url).path.split("/")[2:4]
    # The story number is in the link, so Instagram's account lookup is not needed.
    data = instagram_json(client, f"https://www.instagram.com/api/v1/media/{story}/info/")
    items = data.get("items")
    item = items[0] if isinstance(items, list) and items and isinstance(items[0], dict) else None
    if item is None or story not in (str(item.get("pk")), str(item.get("id", "")).split("_")[0]):
        raise SafeReport(GONE)
    owner = item.get("user")
    if (isinstance(owner, dict) and isinstance(owner.get("username"), str)
            and owner["username"].lower() != account.lower()):
        raise SafeReport(GONE)
    return video_formats(item, "This story is a photo. Only video stories are supported.")


def video_formats(item, photo):
    versions = item.get("video_versions")
    if item.get("media_type") != 2 or not isinstance(versions, list) or not versions:
        if photo is None:
            raise SafeReport("A video in this post could not be read.")
        raise SafeReport(photo)
    formats = []
    for number, version in enumerate(versions[:20]):
        if isinstance(version, dict):
            formats.append({
                "url": version.get("url"), "format_id": f"ig-{number}", "ext": "mp4",
                "protocol": "https", "width": version.get("width"), "height": version.get("height"),
                "acodec": "none" if item.get("has_audio") is False else None})
    return {"formats": formats}


SHORTCODE = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
HINT = "If this is a video post, linking an Instagram account with /instagram may help."
POST_GONE = "Instagram did not find this post for your account. It may be deleted or hidden."


def instagram_post(client, url):
    """A single-video post seen through the owner's own session, when the public pages show none."""
    code = urlsplit(url).path.split("/")[2]
    # Longer codes belong to private-account share links and do not map to a media number.
    if len(code) > 12:
        raise SafeReport("This post link cannot be checked with your account.")
    number = 0
    for char in code:
        number = number * 64 + SHORTCODE.index(char)
    data = instagram_json(client, f"https://www.instagram.com/api/v1/media/{number}/info/")
    items = data.get("items")
    item = items[0] if isinstance(items, list) and items and isinstance(items[0], dict) else None
    if item is None or item.get("code") != code:
        raise SafeReport(POST_GONE)
    if item.get("media_type") == 8:
        children = item.get("carousel_media")
        if not isinstance(children, list) or not children:
            raise SafeReport("The items of this post could not be read.")
        return carousel([video_formats(child, None) if isinstance(child, dict) and child.get("media_type") == 2
                         else None for child in children[:20]], item_index(url))
    return video_formats(item, "This post is a photo. Only video posts are supported.")


def lookup(key, url, session=None):
    if route(url) != (key, url):
        raise SafeReport("The source did not match.")
    if key == "InstagramStory" and not session:
        raise SafeReport(NOT_LINKED)
    public = None
    with RestrictedDL(key, session) as client:
        try:
            if key == "InstagramStory":
                info = instagram_story(client, url)
            else:
                info = instagram_embed(client, url) if key == "Instagram" else None
                info = info or client.extract_info(url, ie_key=key, download=False, process=False)
                if key == "Instagram" and ("entries" in info or info.get("_type") == "playlist"):
                    raise SafeReport("IG-MULTI · The public page lists several items without their videos.")
                if key == "Twitter" and ("entries" in info or info.get("_type") == "playlist"):
                    # A post with several videos, or one that quotes a post with a video. yt-dlp lists
                    # the post's own videos first, then the quoted post's: take the top one.
                    first = next(iter(info.get("entries") or ()), None)
                    if not isinstance(first, dict) or "entries" in first:
                        raise SafeReport("No video found in the post.")
                    info = first
        except Final:
            raise
        except Exception as error:
            if key not in ("Instagram", "InstagramStory", "Twitter"):
                raise
            platform = {"Twitter": "X", "Instagram": "Instagram"}.get(key, "Instagram story")
            steps = " → ".join(client.steps) or "no HTTP response recorded"
            report = f"{diagnosis(error)}\n{platform} · {steps}"
            if key != "Instagram":
                raise SafeReport(report) from None
            if not session:
                raise SafeReport(f"{report}\n{HINT}") from None
            public = steps
    if public is not None:
        # The public pages showed no video. Ask once more as the owner's linked account.
        with RestrictedDL("InstagramStory", session) as signed:
            signed.label, signed.missing = "signed-in", POST_GONE
            try:
                info = instagram_post(signed, url)
            except Final:
                raise
            except Exception as error:
                steps = " → ".join([public, *signed.steps])
                raise SafeReport(f"{diagnosis(error)}\nInstagram · {steps}") from None
    result = {name: info[name] for name in ("_type", "availability", "has_drm", "is_live", "approximate")
              if name in info}
    if "carousel" in info:
        # Only item numbers and sizes leave the worker. The bot asks which video to fetch.
        result["carousel"] = [{k: row[k] if type(row[k]) is int else None for k in ("index", "width", "height")}
                              for row in info["carousel"]]
        return result
    if "entries" in info:
        result["entries"] = []
        return result
    result["formats"] = []
    for item in (info.get("formats") or [])[:200]:
        fields = ("url", "format_id", "width", "height", "filesize", "protocol", "ext",
                  "vcodec", "acodec", "has_drm")
        row = {k: item.get(k) for k in fields}
        row["fragments"] = bool(item.get("fragments"))
        if not row["protocol"] and str(row["url"]).startswith("https://"):
            row["protocol"] = "https"
        result["formats"].append(row)
    return result


if __name__ == "__main__":
    try:
        data = json.dumps(lookup(*json.load(sys.stdin)))
        if len(data) > 1_000_000:
            raise ValueError
        sys.stdout.write(data)
    except Exception as error:
        sys.stdout.write(json.dumps({"error": diagnosis(error)}))
        sys.exit(1)
