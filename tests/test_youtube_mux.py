import asyncio
import subprocess
import unittest
from unittest.mock import patch

import httpx
from media import MediaError
from youtube_mux import YoutubeMux, choose

URL = "https://www.youtube.com/watch?v=Abc1234_567"
V = dict(url="https://rr1.googlevideo.com/videoplayback?v=v", protocol="https",
         ext="mp4", height=90, vcodec="avc1.42", acodec="none")
A = dict(url="https://rr1.googlevideo.com/videoplayback?v=a", protocol="https",
         ext="m4a", vcodec="none", acodec="mp4a.40.2")


class MuxTests(unittest.IsolatedAsyncioTestCase):
    def test_exact_resolution(self):
        small = dict(V, width=160)
        info = dict(formats=[small, dict(V, width=320, height=180), A])
        self.assertEqual(choose(info, 45_000_000, (160, 90)), (small, A))
        with self.assertRaises(MediaError):
            choose(info, 45_000_000, (640, 360))

    @patch("media.public_ip", return_value="1.1.1.1")
    async def test_cdn_redirect(self, dns):
        from tempfile import TemporaryFile
        source = "https://rr1.googlevideo.com/videoplayback?id=xyz&itag=137"
        target = source.replace("rr1", "rr2")
        for dest in [target, target.replace("xyz", "abc"), target+"2",
                     target.replace("googlevideo.com", "evil.example"), target+"&id=abc"]:
            def reply(req):
                if req.headers["host"].startswith("rr1"):
                    return httpx.Response(302, headers={"Location": dest})
                return httpx.Response(200, content=b"0000ftyp1234", headers={"content-type":"video/mp4"})
            engine = YoutubeMux([URL], transport=httpx.MockTransport(reply))
            with TemporaryFile() as f:
                if dest == target:
                    self.assertEqual(await engine._stream(source, f), 12)
                else:
                    with self.assertRaises(MediaError):
                        await engine._stream(source, f)

    def test_choose(self):
        big = dict(V, height=1080, filesize=44_000_000)
        audio = dict(A, filesize=2_000_000)
        self.assertEqual(choose(dict(formats=[big, audio, V]), 45_000_000), (V, audio))

    def test_unsafe(self):
        for change in [dict(has_drm=True), dict(url="https://googlevideo.com.evil.org/x"),
                       dict(url="https://a@rr1.googlevideo.com/x"), dict(protocol="m3u8"),
                       dict(fragments=True), dict(acodec="none")]:
            with self.assertRaises(MediaError):
                choose(dict(formats=[V, dict(A, **change)]), 45_000_000)

    async def test_gate(self):
        with patch("youtube_mux.inspect_source") as fetch:
            for engine, confirmed in [(YoutubeMux([]), True), (YoutubeMux([URL]), False)]:
                with self.assertRaises(MediaError):
                    async with engine.open(URL, confirmed=confirmed):
                        self.fail()
            fetch.assert_not_called()

    @patch("youtube_mux.inspect_source", return_value=dict(formats=[V, A]))
    @patch("media.public_ip", return_value="1.1.1.1")
    async def test_combined_budget(self, dns, fetch):
        def reply(req):
            mime = "audio/mp4" if req.url.params["v"] == "a" else "video/mp4"
            return httpx.Response(200, content=b"0000ftyp1234", headers={"content-type": mime})
        engine = YoutubeMux([URL], limit=20, transport=httpx.MockTransport(reply))
        with self.assertRaisesRegex(MediaError, "size"):
            async with engine.open(URL, confirmed=True):
                self.fail()
        self.assertFalse(engine.busy)

    @patch("youtube_mux.inspect_source", return_value=dict(formats=[V, A]))
    async def test_cancel(self, fetch):
        engine = YoutubeMux([URL])
        with patch.object(engine, "_download", side_effect=asyncio.CancelledError) as download:
            with self.assertRaises(asyncio.CancelledError):
                async with engine.open(URL, confirmed=True):
                    self.fail()
            self.assertTrue(download.call_args.args[1].closed)
        self.assertFalse(engine.busy)

    @patch("youtube_mux.inspect_source", return_value=dict(formats=[V, A]))
    @patch("media.public_ip", return_value="1.1.1.1")
    async def test_mux(self, dns, fetch):
        def make(source, codec):
            return subprocess.check_output(["ffmpeg", "-v", "error", "-f", "lavfi",
                "-i", source, "-c", codec, "-threads", "1", "-movflags",
                "frag_keyframe+empty_moov", "-f", "mp4", "pipe:1"], timeout=10)
        video = make("color=blue:size=160x90:rate=5:duration=1", "libx264")
        audio = make("sine=frequency=440:duration=1", "aac")

        def reply(req):
            is_audio = req.url.params["v"] == "a"
            return httpx.Response(200, content=audio if is_audio else video,
                headers={"content-type": "audio/mp4" if is_audio else "video/mp4"})

        engine = YoutubeMux([URL], transport=httpx.MockTransport(reply))
        async with engine.open(URL, confirmed=True) as (file, result):
            self.assertEqual((result.width, result.height), (160, 90))
            self.assertEqual(result.audio, "aac")
            self.assertEqual(file.read(8)[4:], b"ftyp")
            with self.assertRaises(MediaError):
                async with engine.open(URL, confirmed=True):
                    self.fail()
        self.assertTrue(file.closed)
        self.assertFalse(engine.busy)

        # The menu lookup is reused, so no second lookup can fail after the choice.
        fetch.reset_mock()
        sized = dict(V, width=160)
        fetch.return_value = menu = dict(formats=[sized, A])
        async with engine.open(URL, confirmed=True, resolution=(160, 90), info=menu) as (_, result):
            self.assertEqual(result.height, 90)
        fetch.assert_not_called()

        # An expired URL is looked up again exactly once.
        stale = dict(formats=[dict(sized, url=V["url"] + "&old=1"), A])

        def expired(req):
            return httpx.Response(403) if "old" in req.url.params else reply(req)

        engine = YoutubeMux([URL], transport=httpx.MockTransport(expired))
        async with engine.open(URL, confirmed=True, resolution=(160, 90), info=stale) as (_, result):
            self.assertEqual(result.height, 90)
        fetch.assert_awaited_once()
        fetch.reset_mock()
        engine = YoutubeMux([URL], transport=httpx.MockTransport(lambda req: httpx.Response(403)))
        with self.assertRaisesRegex(MediaError, "403"):
            async with engine.open(URL, confirmed=True, resolution=(160, 90), info=stale):
                self.fail()
        fetch.assert_awaited_once()
        self.assertFalse(engine.busy)
