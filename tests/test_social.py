import asyncio
import subprocess
import unittest
from unittest.mock import patch

import httpx
from media import MediaError
from social import DirectVideo, options


IG = "https://www.instagram.com/reel/Abc123/"
X = "https://x.com/example/status/12345"
SOURCES = [(IG, "Instagram", "scontent.cdninstagram.com"),
           (X, "Twitter", "video.twimg.com")]


def row(host):
    return dict(width=160, height=90, url=f"https://{host}/video.mp4?sig=test", protocol="https")


class SocialTests(unittest.IsolatedAsyncioTestCase):
    def test_twitter_variants(self):
        from platform_worker import DirectTwitterIE
        reader = DirectTwitterIE()
        self.assertEqual(reader._extract_variant_formats(
            {"url": "https://video.twimg.com/test.m3u8"}, "12345"), ([], {}))
        formats, _ = reader._extract_variant_formats(
            {"url": "https://video.twimg.com/v/640x360/test.mp4"}, "12345")
        self.assertEqual(formats[0]["width"], 640)

    def test_policy(self):
        for _, key, host in SOURCES:
            good = row(host)
            self.assertEqual(list(options(key, {"formats": [good, good]})), [(160, 90)])
            for change in [dict(availability="private"), dict(is_live=True), dict(entries=[]),
                           dict(has_drm=True), dict(_type="playlist")]:
                with self.assertRaises(MediaError):
                    options(key, dict(formats=[good], **change))
            for change in [row(host+".evil.org"), row("user@"+host), row("127.0.0.1"),
                           dict(protocol="m3u8"), dict(height=None), dict(has_drm=True),
                           dict(filesize=45_000_001), dict(fragments=True), dict(ext="webm")]:
                with self.assertRaises(MediaError):
                    options(key, dict(formats=[dict(good, **change)]))

    @patch("social.inspect_source")
    async def test_permission_and_stale_selection(self, fetch):
        fetch.return_value = dict(formats=[row(SOURCES[0][2])])
        for engine, confirmed in [(DirectVideo(), True), (DirectVideo([IG]), False)]:
            with self.assertRaises(MediaError):
                async with engine.open(IG, confirmed=confirmed, resolution=(160, 90)):
                    self.fail()
        fetch.assert_not_called()
        with self.assertRaisesRegex(MediaError, "quality"):
            async with DirectVideo([IG]).open(IG, confirmed=True, resolution=(1280, 720)):
                self.fail()

    @patch("media.public_ip", return_value="1.1.1.1")
    @patch("social.inspect_source")
    async def test_direct_mp4(self, fetch, dns):
        clip = await asyncio.to_thread(subprocess.check_output, [
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=160x90:duration=1",
            "-f", "lavfi", "-i", "sine=duration=1", "-c:v", "libx264", "-c:a", "aac",
            "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", "pipe:1"], timeout=10)
        def reply(request):
            return httpx.Response(200, headers={"content-type":"video/mp4"}, content=clip)
        for url, key, host in SOURCES:
            fetch.return_value = dict(formats=[row(host)])
            engine = DirectVideo([url], transport=httpx.MockTransport(reply))
            async with engine.open(url, confirmed=True, resolution=(160, 90)) as (file, result):
                self.assertEqual(file.read(), clip)
                self.assertEqual(result.audio, "aac")
                self.assertGreater(result.duration, 0)
            self.assertTrue(file.closed)
            self.assertFalse(engine.busy)

    @patch("media.public_ip", return_value="1.1.1.1")
    @patch("social.inspect_source")
    async def test_menu_lookup_is_reused(self, fetch, dns):
        clip = await asyncio.to_thread(subprocess.check_output, [
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=160x90:duration=1",
            "-c:v", "libx264", "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", "pipe:1"], timeout=10)

        def reply(request):
            if "old" in request.url.params:
                return httpx.Response(403)
            return httpx.Response(200, headers={"content-type": "video/mp4"}, content=clip)

        for url, _, host in SOURCES:
            fresh = row(host)
            stale = dict(fresh, url=fresh["url"] + "&old=1")
            for item, lookups in ((fresh, 0), (stale, 1)):
                fetch.reset_mock()
                fetch.return_value = dict(formats=[fresh])
                engine = DirectVideo([url], transport=httpx.MockTransport(reply))
                with self.subTest(url=url, lookups=lookups):
                    async with engine.open(url, confirmed=True, resolution=(160, 90),
                                           info=dict(formats=[item])) as (file, _):
                        self.assertEqual(file.read(), clip)
                    self.assertEqual(fetch.await_count, lookups)
