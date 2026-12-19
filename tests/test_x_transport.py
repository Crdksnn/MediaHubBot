"""X requests: the default path of the installed yt-dlp compared with RestrictedDL.

No network. Both paths really build the request and only the sending is fake.
Mocking httpx.Client.stream as a whole would hide the headers that httpx adds.
Responses and the post ID are made up. These tests do not prove how X really behaves.
"""
import copy
import http.client
import io
import json
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import httpx
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

from platform_worker import DirectTwitterIE, SafeReport, lookup

URL = "https://x.com/example/status/123456789"
GUEST = "/1.1/guest/activate.json"
TOKEN = (200, {"guest_token": "FAKE"})
VIDEO = "https://video.twimg.com/amplify_video/1/vid/avc1/640x360/sample.mp4"
TWEET = (200, {"data": {"tweetResult": {"result": {
    "__typename": "Tweet",
    "legacy": {"full_text": "fake", "extended_entities": {"media": [{
        "id_str": "1", "type": "video", "media_key": "13_1",
        "video_info": {"duration_millis": 1000, "variants": [
            {"content_type": "video/mp4", "bitrate": 832000, "url": VIDEO}]}}]}},
}}}})


class Sent:
    def __init__(self, method, host, path, headers, body):
        self.method, self.host, self.path, self.body = method, host, path, body
        self.headers = {k.lower(): v for k, v in headers.items()}

    @property
    def core(self):
        names = ("content-length", "content-type")
        return (self.method, self.host, self.path, self.body,
                *(self.headers.get(name) for name in names))


def restricted(server):
    """The project's path. Real httpx client, fake transport."""
    sent, real = [], httpx.Client

    def handle(request):
        target = urlsplit(str(request.url))
        sent.append(Sent(request.method, request.headers["host"], target.path,
                         request.headers, request.read()))
        status, data = server(sent[-1])
        return httpx.Response(status, json=data)

    result = error = None
    with (patch("platform_worker.public_ip", return_value="1.1.1.1"),
          patch("platform_worker.httpx.Client",
                lambda **kw: real(transport=httpx.MockTransport(handle), **kw))):
        try:
            result = lookup("Twitter", URL)
        except SafeReport as exc:
            error = str(exc)
    return sent, result, error


def default(server):
    """The installed yt-dlp's own urllib path. Real HTTP output, fake socket."""
    sent = []

    class Socket:
        def __init__(self):
            self.raw = b""

        def sendall(self, data):
            self.raw += data

        def makefile(self, *args, **kwargs):
            head, _, body = self.raw.partition(b"\r\n\r\n")
            line, _, fields = head.partition(b"\r\n")
            method, path, _ = line.decode().split(" ")
            headers = dict(http.client.parse_headers(io.BytesIO(fields + b"\r\n\r\n")))
            sent.append(Sent(method, headers["Host"], urlsplit(path).path, headers, body))
            status, data = server(sent[-1])
            data = json.dumps(data).encode()
            return io.BytesIO(b"HTTP/1.1 %d X\r\nContent-Type: application/json\r\n"
                              b"Content-Length: %d\r\n\r\n" % (status, len(data)) + data)

        def settimeout(self, *args):
            pass

        def close(self):
            pass

    def connect(connection):
        connection.sock = Socket()

    result = error = None
    with (patch("http.client.HTTPSConnection.connect", connect),
          patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS")),
          YoutubeDL({"quiet": True, "no_warnings": True, "cachedir": False, "proxy": "",
                     "retries": 0, "extractor_retries": 0}, auto_init=False) as client):
        client.to_stderr = lambda *args, **kwargs: None
        client.add_info_extractor(DirectTwitterIE())
        try:
            result = client.extract_info(URL, ie_key="Twitter", download=False, process=False)
        except DownloadError as exc:
            error = str(exc)
    return sent, result, error


class RequestTests(unittest.TestCase):
    def setUp(self):
        (self.ours,), _, _ = restricted(lambda request: (404, {}))
        (self.usual,), _, _ = default(lambda request: (404, {}))

    def test_guest_request_core_is_identical(self):
        # An empty POST is sent with an explicit length on both paths.
        self.assertEqual(self.ours.core, self.usual.core)
        self.assertEqual(self.ours.core, (
            "POST", "api.x.com", GUEST, b"", "0", "application/x-www-form-urlencoded"))
        # assertEqual is avoided so that the value cannot appear in failure output.
        self.assertTrue(self.ours.headers["authorization"] == self.usual.headers["authorization"])

    def test_only_general_headers_differ(self):
        names = set(self.ours.headers) | set(self.usual.headers)
        differ = {n for n in names if self.ours.headers.get(n) != self.usual.headers.get(n)}
        self.assertEqual(differ, {"user-agent", "accept", "accept-language", "sec-fetch-mode",
                                  "accept-encoding", "connection"})
        # The default path claims to be a browser. We send our own name.
        self.assertTrue(self.usual.headers["user-agent"].startswith("Mozilla/5.0"))
        self.assertEqual(self.ours.headers["user-agent"], "MediaHubBot/0.1")


class ResponseTests(unittest.TestCase):
    def test_library_name_rejection(self):
        # Live check on 16 December 2026: python-httpx 404, MediaHubBot/0.1 200.
        def server(request):
            if request.headers["user-agent"].startswith("python-"):
                return 404, {}
            return TOKEN if request.path == GUEST else TWEET

        with patch("platform_worker.CLIENT_NAME", "python-httpx/0.28.1"):
            sent, _, error = restricted(server)
        self.assertEqual(len(sent), 1)
        self.assertIn("X · POST guest session 404", error)
        sent, info, error = restricted(server)
        self.assertIsNone(error)
        self.assertEqual({r.headers["user-agent"] for r in sent}, {"MediaHubBot/0.1"})
        self.assertEqual(info["formats"][0]["url"], VIDEO)

    def test_our_layer_completes_when_server_accepts(self):
        sent, info, error = restricted(lambda r: TOKEN if r.path == GUEST else TWEET)
        self.assertIsNone(error)
        self.assertEqual([r.method for r in sent], ["POST", "GET"])
        self.assertEqual(sent[1].headers["x-guest-token"], "FAKE")
        item = info["formats"][0]
        self.assertEqual((item["url"], item["width"], item["height"]), (VIDEO, 640, 360))

    def test_top_video_of_a_quote_post(self):
        def clip(number):
            url = VIDEO.replace("/1/", f"/{number}/")
            return {"id_str": str(number), "type": "video", "media_key": f"13_{number}",
                    "video_info": {"duration_millis": 1000, "variants": [
                        {"content_type": "video/mp4", "bitrate": 832000, "url": url}]}}, url

        def post(own, quoted):
            data = copy.deepcopy(TWEET)
            result = data[1]["data"]["tweetResult"]["result"]
            result["legacy"]["extended_entities"] = {"media": [m for m, _ in own]} if own else {}
            if quoted:
                result["quoted_status_result"] = {"result": {"legacy": {
                    "full_text": "quoted", "extended_entities": {"media": [m for m, _ in quoted]}}}}
            return data

        main, inner, second = clip(2), clip(3), clip(4)
        photo = ({"id_str": "5", "type": "photo", "media_key": "3_5"}, None)
        cases = [
            ("own video above a quoted video", post([main], [inner]), main[1]),
            ("only the quoted post has a video", post([], [inner]), inner[1]),
            ("photo above a quoted video", post([photo], [inner]), inner[1]),
            ("two videos in the post", post([main, second], []), main[1]),
        ]
        for name, data, expected in cases:
            with self.subTest(name):
                _, info, error = restricted(lambda r, d=data: TOKEN if r.path == GUEST else d)
                self.assertIsNone(error)
                self.assertNotIn("entries", info)
                self.assertEqual([f["url"] for f in info["formats"]], [expected])

    def test_stream_playlist_is_skipped(self):
        # Live failure on 16 December 2026: the HLS playlist was requested and the allowlist stopped it.
        post = copy.deepcopy(TWEET)
        media = post[1]["data"]["tweetResult"]["result"]["legacy"]["extended_entities"]["media"]
        media[0]["video_info"]["variants"].insert(0, {
            "content_type": "application/x-mpegURL",
            "url": "https://video.twimg.com/amplify_video/1/pl/sample.m3u8?tag=14"})
        sent, info, error = restricted(lambda r: TOKEN if r.path == GUEST else post)
        self.assertIsNone(error)
        self.assertEqual(len(sent), 2)
        self.assertEqual([f["url"] for f in info["formats"]], [VIDEO])

    def test_graphql_error_body(self):
        def server(request):
            return TOKEN if request.path == GUEST else (404, {"errors": [{"message": "fake reason"}]})

        # The default path reads the 404 body. We stop at the status code and keep the text out of the report.
        self.assertIn("fake reason", default(server)[2])
        error = restricted(server)[2]
        self.assertIn("GraphQL TweetResultByRestId 404", error)
        self.assertNotIn("fake reason", error)

    def test_rate_limit_never_switches_identity(self):
        # After a 429 the default path switches to another endpoint as Googlebot. We stop.
        def server(request):
            return 429, {}

        sent = default(server)[0]
        self.assertEqual(sent[-1].host, "cdn.syndication.twimg.com")
        self.assertEqual(sent[-1].headers["user-agent"], "Googlebot")
        sent, _, error = restricted(server)
        self.assertEqual([r.path for r in sent], [GUEST])
        self.assertIn("HTTP 429", error)


if __name__ == "__main__":
    unittest.main()
