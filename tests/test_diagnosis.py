import socket
import unittest
from unittest.mock import patch

import httpx
from yt_dlp.utils import DownloadError, ExtractorError

from media import MediaError
from platform_worker import diagnosis, lookup, SafeReport


class DiagnosisTests(unittest.TestCase):
    @patch("platform_worker.public_ip", return_value="1.1.1.1")
    @patch("httpx.Client.stream")
    def test_x_request_failure(self, stream, dns):
        url = "https://x.com/example/status/123456789"
        for first, expected in [
            ([], "POST guest session 404"),
            ([httpx.Response(200, json={"guest_token": "SECRET"})],
             "POST guest session 200 → GET GraphQL TweetResultByRestId 404"),
        ]:
            stream.reset_mock()
            stream.return_value.__enter__.side_effect = [
                *first, httpx.Response(404, content=b"SECRET")]
            with self.subTest(expected=expected), self.assertRaises(SafeReport) as caught:
                lookup("Twitter", url)
            message = diagnosis(caught.exception)
            self.assertIn(expected, message)
            self.assertIn("HTTP 404", message)
            self.assertEqual(stream.call_count, len(first) + 1)
            for value in ("SECRET", "123456789", "https", "example", "Bearer"):
                self.assertNotIn(value, message)

    def test_wrapped_causes(self):
        secret = "https://example.org/private?token=SECRET"
        for cause, expected in [
            (ExtractorError("Instagram sent an empty media response. log in to " + secret), "IG-EMPTY"),
            (ExtractorError("Restricted Video " + secret), "restricted"),
            (ExtractorError("login required " + secret), "login"),
            (ExtractorError("There is no video in this post " + secret), "No video found"),
            (ExtractorError("rate-limit " + secret), "IG-RATE"),
            (ExtractorError("failed to parse " + secret), "parse"),
            (ExtractorError("unknown", cause=socket.gaierror(secret)), "DNS"),
            (httpx.ReadTimeout(secret), "timed out"),
            (MediaError(secret), "local"),
            (ValueError(secret), "unknown"),
        ]:
            with self.subTest(expected=expected):
                result = diagnosis(DownloadError("wrapper", (type(cause), cause, None)))
                self.assertIn(expected, result)
                self.assertNotIn("SECRET", result)
                self.assertNotIn("https", result)

    @patch("platform_worker.public_ip", return_value="1.1.1.1")
    @patch("httpx.Client.stream")
    def test_instagram_reader(self, stream, dns):
        for status, expected in [(401, "Authentication"), (403, "Access"), (404, "not found"),
                                 (429, "Rate limit"), (302, "login"), (200, "IG-INIT"),
                                 (200, "IG-EMPTY")]:
            def response():
                payload = b'{"status":"ok"}'
                if expected == "IG-EMPTY" and stream.call_count == 2:  # The first request is the embed page.
                    payload = b'<script id="__eqmc">{"l":"fake"}</script>'
                return httpx.Response(status, content=payload,
                    headers={"Location": "/accounts/login/?next=SECRET"})
            stream.reset_mock()
            stream.return_value.__enter__.side_effect = response
            with self.subTest(status=status), self.assertRaises(SafeReport) as caught:
                lookup("Instagram", "https://www.instagram.com/reel/Abc123/")
            text = diagnosis(caught.exception)
            self.assertIn(expected, text)
            self.assertIn(str(status), text)
            self.assertNotIn("SECRET", text)
            self.assertNotIn("Abc123", text)
