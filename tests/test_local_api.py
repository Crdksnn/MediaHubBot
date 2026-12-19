import asyncio
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import bot
import local_api
from media import MediaError
from youtube_mux import pairs
from social import options


V = dict(width=1920, height=1080, protocol="https", ext="mp4", vcodec="avc1.42", acodec="none",
         url="https://rr1.googlevideo.com/videoplayback?v=v", filesize=310_000_000)
A = dict(protocol="https", ext="m4a", acodec="mp4a.40.2", vcodec="none",
         url="https://rr1.googlevideo.com/videoplayback?v=a", filesize=12_000_000)
SOURCES = [
    ("https://www.youtube.com/watch?v=Abc1234_567", "Youtube", [V, A]),
    ("https://x.com/example/status/12345", "Twitter", [dict(V, url="https://video.twimg.com/sample.mp4")]),
    ("https://www.instagram.com/reel/Abc123/", "Instagram", [dict(V, url="https://s.cdninstagram.com/sample.mp4")])
]


class Limits(unittest.IsolatedAsyncioTestCase):
    def test_boundary(self):
        for _, key, rows in SOURCES:
            def menu(n):
                info = dict(formats=[dict(rows[0], filesize=n), *rows[1:]])
                if key == "Youtube":
                    return pairs(info, bot.LOCAL_LIMIT)
                return options(key, info, bot.LOCAL_LIMIT)
            maximum = 2_000_000_000 - (A["filesize"] if key == "Youtube" else 0)
            self.assertIn((1920, 1080), menu(maximum))
            with self.assertRaises(MediaError):
                menu(maximum + 1)

    async def test_menu_and_delivery(self):
        for url, key, rows in SOURCES:
            message = AsyncMock()
            data = {}
            with patch("bot.inspect_source", return_value=dict(formats=rows)):
                await bot.process(message, data, url, None)
                self.assertNotIn("menu", data)
                data["local_api"] = True
                await bot.process(message, data, url, None)
                choice = next(iter(data["menu"].values()))
                bot.clear_menu(data)
            @asynccontextmanager
            async def opened(engine, *args, **kwargs):
                self.assertEqual(engine.limit, 2_000_000_000)
                self.assertGreater(engine.seconds, 90)
                with TemporaryFile() as file:
                    file.truncate(46_000_000)
                    yield file, SimpleNamespace(width=1920, height=1080, duration=600, size=46_000_000)
            engine = bot.YoutubeMux if key == "Youtube" else bot.DirectVideo
            with patch.object(engine, "open", opened):
                await bot.process(message, data, *choice)
            message.reply_video.assert_awaited_once()
            call = message.reply_video.await_args
            self.assertGreater(call.kwargs["read_timeout"], 800)
            self.assertFalse(isinstance(call.args[0].input_file_content, bytes))

    async def test_clients(self):
        cloud = bot.build_app("99:test", "41")
        self.assertTrue(cloud.bot.base_url.startswith("https://api.telegram.org/"))
        app = bot.build_app("99:test", "41", local=True)
        self.assertTrue(app.bot.local_mode)
        self.assertEqual(app.bot.base_url, "http://127.0.0.1:18081/bot99:test")
        self.assertTrue(app.bot.base_file_url.startswith(local_api.URL + "/file/bot"))
        with self.assertRaisesRegex(bot.TelegramError, "Local API unavailable"):
            await app.bot.get_me()


class Migration(unittest.TestCase):
    @unittest.skipIf(local_api.os.name == "nt", "POSIX file permissions are used only on Mac")
    def test_private_settings(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "credentials"
            path.write_text("123\n" + "a"*32 + "\n")
            with patch.object(local_api, "CONFIG", path):
                path.chmod(0o600)
                self.assertEqual(local_api.credentials()["TELEGRAM_API_ID"], "123")
                if local_api.os.name != "nt":
                    path.chmod(0o644)
                    with self.assertRaises(SystemExit):
                        local_api.credentials()

    def test_logout_refusal(self):
        with patch("local_api.httpx.Client") as client:
            post = client.return_value.__enter__.return_value.post
            post.return_value.status_code = 403
            with self.assertRaises(SystemExit):
                local_api.logout("99:test", False)
            self.assertEqual(post.call_args.args[0], "https://api.telegram.org/bot99:test/logOut")
            post.return_value.status_code = 200
            post.return_value.json.return_value = {"result": True}
            local_api.logout("99:test", True)
            self.assertTrue(post.call_args.args[0].startswith(local_api.URL + "/"))

    def test_unrelated_listener_rejected(self):
        with patch("local_api.subprocess.run") as run:
            run.return_value = SimpleNamespace(returncode=0, stdout="n*:18081")
            self.assertFalse(local_api.owns_port(888))
            run.return_value.stdout = "p888\nn127.0.0.1:18081\n"
            self.assertTrue(local_api.owns_port(888))


class LocalTransfer(unittest.IsolatedAsyncioTestCase):
    async def test_stream_over_cloud_limit(self):
        """A real MP4 with a 46 MB free atom, mock CDN and loopback Telegram."""
        import hashlib
        import httpx
        import json
        import subprocess
        from telegram import InputFile

        clip = await asyncio.to_thread(subprocess.check_output, [
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=160x90:duration=1",
            "-c:v", "libx264", "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", "pipe:1"
        ], timeout=20)
        chunk = bytes(46000)
        prefix = clip + (46_000_008).to_bytes(4, "big") + b"free"
        size = len(prefix) + len(chunk)*1000
        digest = hashlib.sha256(prefix)
        for _ in range(1000):
            digest.update(chunk)

        class Stream(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield prefix
                for _ in range(1000):
                    yield chunk

        def reply(req):
            return httpx.Response(200, headers={"Content-Type": "video/mp4"}, stream=Stream())

        received = []
        async def receive(reader, writer):
            try:
                header = await reader.readuntil(b"\r\n\r\n")
                length = int(header.lower().split(b"content-length: ")[1].splitlines()[0])
                start = await reader.readuntil(b'filename="MediaHub.mp4"')
                start += await reader.readuntil(b"\r\n\r\n")
                remaining = size
                check = hashlib.sha256()
                while remaining:
                    data = await reader.readexactly(min(65536, remaining))
                    remaining -= len(data)
                    check.update(data)
                await reader.readexactly(length - len(start) - size)
                received.append(check.digest())
                response = json.dumps(dict(ok=True, result=dict(message_id=1, date=1,
                                      chat=dict(id=41, type="private")))).encode()
                writer.write(f"HTTP/1.1 200 OK\r\nContent-Length: {len(response)}\r\nConnection: close\r\n\r\n".encode() + response)
                await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        url, _, rows = SOURCES[1]
        info = dict(formats=[dict(rows[0], width=160, height=90, filesize=None)])
        engine = bot.DirectVideo([url], limit=bot.LOCAL_LIMIT, transport=httpx.MockTransport(reply))
        listener = await asyncio.start_server(receive, "127.0.0.1", 0)
        async with listener, asyncio.timeout(45):
            with patch("bot.LOCAL_URL", f"http://127.0.0.1:{listener.sockets[0].getsockname()[1]}"), \
                    patch("media.public_ip", return_value="1.1.1.1"):
                app = bot.build_app("99:test", "41", local=True)
                app.bot_data["server"] = Mock(poll=Mock(return_value=None))
                async with engine.open(url, resolution=(160, 90), confirmed=True, info=info) as (file, video):
                    await app.bot.send_video(41, InputFile(file, filename="MediaHub.mp4", read_file_handle=False))
                await app.bot.request.shutdown()
                self.assertTrue(file.closed)
                self.assertEqual(received, [digest.digest()])


class ServiceSwitch(unittest.TestCase):
    def setUp(self):
        import plistlib
        from scripts import service
        home = Path(self.enterContext(TemporaryDirectory()))
        plist = home / "test.plist"
        plist.write_bytes(plistlib.dumps({"WorkingDirectory": str(local_api.ROOT)}))
        self.marker = home / "enabled"
        self.paused = home / "paused"
        self.paused.touch()
        self.enterContext(patch.object(local_api, "ACTIVE", self.marker))
        self.enterContext(patch.object(bot, "PAUSED", self.paused))
        self.enterContext(patch.object(service, "plist_path", return_value=plist))
        self.enterContext(patch.object(local_api.os, "getuid", return_value=123, create=True))
        self.unload = self.enterContext(patch.object(service, "unload"))
        self.launch = self.enterContext(patch.object(service, "launchctl", return_value=Mock(returncode=0)))
        self.enterContext(patch.object(bot, "configured_app", return_value=SimpleNamespace(
            bot=SimpleNamespace(token="99:test"))))
        self.enterContext(patch.object(bot, "only_copy", return_value=nullcontext()))
        self.enterContext(patch.object(local_api, "server", side_effect=lambda: nullcontext(
            Mock(poll=Mock(return_value=None)))))
        self.logout = self.enterContext(patch.object(local_api, "logout"))
        self.enterContext(patch("builtins.print"))

    def test_busy(self):
        self.paused.unlink()
        with self.assertRaises(SystemExit):
            local_api.switch(True)
        self.unload.assert_not_called()
        self.logout.assert_not_called()

    def test_failed_switch(self):
        self.logout.side_effect = SystemExit("refused")
        with self.assertRaises(SystemExit):
            local_api.switch(True)
        self.assertFalse(self.marker.exists())
        self.launch.assert_called_once()

    def test_round_trip(self):
        local_api.switch(True)
        self.logout.assert_called_once_with("99:test", local=False)
        self.assertTrue(self.marker.exists())
        local_api.switch(False)
        self.logout.assert_called_with("99:test", local=True)
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.launch.call_count, 2)
