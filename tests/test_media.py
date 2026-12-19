import asyncio
import os
from pathlib import Path
import ssl
import subprocess
import tempfile
import unittest
from unittest.mock import patch, Mock

import httpx

from media import MediaEngine, MediaError, public_ip

URL = "https://media.example/test.mp4"


class MediaTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.clip = subprocess.check_output([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
            "color=blue:size=160x90:rate=5:duration=1", "-c:v", "libx264",
            "-threads", "1", "-movflags", "frag_keyframe+empty_moov",
            "-f", "mp4", "pipe:1"
        ], timeout=15)

    def setUp(self):
        self.files = []
        original = tempfile.TemporaryFile

        def track():
            file = original()
            self.files.append(file)
            return file

        self.enterContext(patch("media.tempfile.TemporaryFile", side_effect=track))
        self.dns = self.enterContext(patch("media.public_ip", return_value="1.1.1.1"))
        self.response = httpx.Response(200, headers={"Content-Type": "video/mp4"},
                                       content=self.clip)
        self.handler = Mock(return_value=self.response)
        self.engine = MediaEngine([URL], transport=httpx.MockTransport(self.handler))

    def tearDown(self):
        self.assertFalse(self.engine.busy)
        self.assertTrue(all(file.closed for file in self.files))

    async def test_real_mp4(self):
        async with self.engine.open_video(URL, confirmed=True) as (file, video):
            self.assertEqual(file.read(), self.clip)
            if os.name != "nt":  # macOS and Linux remove the file name right away.
                self.assertEqual(os.fstat(file.fileno()).st_nlink, 0)
            self.assertEqual((video.width, video.height, video.codec), (160, 90, "h264"))
            request = self.handler.call_args.args[0]
            self.assertEqual(request.url.host, "1.1.1.1")
            self.assertEqual(request.headers["host"], "media.example")
            self.assertEqual(request.extensions["sni_hostname"], "media.example")
            with self.assertRaisesRegex(MediaError, "already running"):
                async with self.engine.open_video(URL, confirmed=True):
                    self.fail()
        if os.name == "nt":  # Windows deletes the file when it closes.
            self.assertFalse(os.path.exists(file.name))

    async def test_local_https(self):
        # Only this test uses a loopback address and a temporary port instead of DNS.
        async def serve(reader, writer):
            try:
                await reader.readuntil(b"\r\n\r\n")
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: video/mp4\r\n"
                             b"Connection: close\r\n\r\n" + self.clip)
                await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        with tempfile.TemporaryDirectory() as folder:
            cert = Path(folder) / "cert.pem"
            key = Path(folder) / "key.pem"
            subprocess.run([
                "openssl", "req", "-x509", "-newkey", "ec",
                "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                "-keyout", key, "-out", cert, "-days", "1",
                "-subj", "/CN=media.example", "-addext", "subjectAltName=DNS:media.example"
            ], check=True, timeout=10, stderr=subprocess.PIPE)
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(cert, key)
            trusted = ssl.create_default_context(cafile=str(cert))
            server = await asyncio.start_server(serve, "127.0.0.1", 0, ssl=tls)
            async with server:
                port = server.sockets[0].getsockname()[1]

                class LocalTransport(httpx.AsyncHTTPTransport):
                    async def handle_async_request(self, request):
                        request.url = request.url.copy_with(port=port)
                        return await super().handle_async_request(request)

                self.dns.return_value = "127.0.0.1"
                self.engine.transport = LocalTransport(verify=trusted)
                async with self.engine.open_video(URL, confirmed=True) as (file, video):
                    self.assertEqual(file.read(), self.clip)
                    self.assertEqual(video.size, len(self.clip))

    async def rejected(self, pattern, url=URL, confirmed=True):
        with self.assertRaisesRegex(MediaError, pattern):
            async with self.engine.open_video(url, confirmed=confirmed):
                self.fail()

    async def test_policy(self):
        await self.rejected("permission", confirmed=False)
        await self.rejected("Unsupported", "https://other.example/test.mp4")
        for url in ["http://media.example/test.mp4", URL+"?list=abc",
                    "https://127.0.0.1/a.mp4", "https://u@media.example/test.mp4",
                    "https://media.example/../x.mp4", "https://media.example/a.m3u8"]:
            self.engine.approved = {url}
            await self.rejected("Unsupported", url)
        self.dns.assert_not_awaited()
        self.handler.assert_not_called()

    async def test_private_dns(self):
        for ip in ["127.0.0.1", "::1", "192.168.1.1", "169.254.169.254"]:
            with patch.object(asyncio.get_running_loop(), "getaddrinfo",
                              return_value=[(0, 0, 0, "", (ip, 443))]):
                with self.assertRaises(MediaError):
                    await public_ip("media.example")

    async def test_redirect(self):
        self.handler.return_value = httpx.Response(302, headers={"Location": URL})
        await self.rejected("redirect")
        self.handler.assert_called_once()

    async def test_limits(self):
        self.engine.limit = 10
        await self.rejected("file size")
        del self.response.headers["content-length"]
        await self.rejected("limit")
        self.engine.limit = 45_000_000
        with patch("media.shutil.disk_usage", return_value=Mock(free=0)):
            await self.rejected("disk space")

    async def test_corrupt(self):
        self.handler.return_value = httpx.Response(200, headers={"Content-Type": "video/mp4"},
                                                   content=b"0000ftypbroken")
        await self.rejected("stream")

    async def test_timeout_and_cancel(self):
        started = asyncio.Event()

        async def wait(host):
            started.set()
            await asyncio.Event().wait()

        self.dns.side_effect = wait
        self.engine.seconds = 0.02
        await self.rejected("timed out")
        started.clear()
        self.engine.seconds = 5
        task = asyncio.create_task(self.rejected("unused"))
        await asyncio.wait_for(started.wait(), 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task

    async def test_consumer_failure(self):
        with self.assertRaises(RuntimeError):
            async with self.engine.open_video(URL, confirmed=True):
                raise RuntimeError("upload")
