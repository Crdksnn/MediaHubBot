import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import httpx
import bot
from media import MediaError, Transfer
from youtube_mux import YoutubeMux
from test_youtube_mux import V, A, URL


class ProgressTests(unittest.IsolatedAsyncioTestCase):
    def test_slowest_stream(self):
        transfer = Transfer(20_000_000, audio=True)
        transfer.started = 0
        transfer.header("video/mp4", 10_000_000)
        transfer.header("audio/mp4", 1_000_000)
        transfer.add("video/mp4", 9_000_000)
        transfer.add("audio/mp4", 100_000)
        text = bot.download_text(transfer, 10)
        self.assertIn("82%", text)
        self.assertIn("01:30", text)
        self.assertIn("0.91 MB/s", text)

    def test_unknown_size(self):
        transfer = Transfer(20)
        transfer.add("video/mp4", 12)
        text = bot.download_text(transfer, transfer.started + 10)
        self.assertNotIn("%", text)
        self.assertNotIn("ETA", text)
        with self.assertRaises(MediaError):
            transfer.add("audio/mp4", 9)

    async def test_both_streams_start_before_either_finishes(self):
        entered = []
        ready = asyncio.Event()
        async def download(url, file, **kwargs):
            entered.append(file)
            if len(entered) == 2:
                ready.set()
            await asyncio.wait_for(ready.wait(), 1)
            return 12
        mux = YoutubeMux([URL])
        with patch.object(mux, "_download", side_effect=download), patch("youtube_mux.merge") as merge:
            merge.return_value = SimpleNamespace(width=160, height=90)
            async with mux.open(URL, confirmed=True, info=dict(formats=[V,A])):
                self.assertEqual(len(entered), 2)
            self.assertTrue(all(f.closed for f in entered))

    async def test_failure_stops_other_stream(self):
        started, stopped = asyncio.Event(), asyncio.Event()
        async def download(url, file, **kwargs):
            if url == V["url"]:
                await started.wait()
                raise MediaError("failed")
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                self.assertFalse(file.closed)
                stopped.set()
        mux = YoutubeMux([URL], seconds=1)
        with patch.object(mux, "_download", side_effect=download):
            with self.assertRaisesRegex(MediaError, "failed"):
                async with mux.open(URL, confirmed=True, info=dict(formats=[V,A])):
                    self.fail()
        self.assertTrue(stopped.is_set())
        self.assertFalse(mux.busy)

    async def test_unknown_combined_size(self):
        class Stream(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b"0000ftyp1234"
        def reply(request):
            mime = "audio/mp4" if request.url.params["v"] == "a" else "video/mp4"
            return httpx.Response(200, stream=Stream(), headers={"content-type":mime})
        mux = YoutubeMux([URL], limit=20, transport=httpx.MockTransport(reply))
        with patch("media.public_ip", return_value="1.1.1.1"):
            with self.assertRaisesRegex(MediaError, "size"):
                async with mux.open(URL, confirmed=True, info=dict(formats=[V,A])):
                    self.fail()
        self.assertLessEqual(sum(mux.progress.done.values()), 20)

    async def test_periodic_edit_cleanup(self):
        data, message = {}, AsyncMock()
        async with bot.updates(message, data, (1920,1080), lambda: "progress", 0.005):
            await asyncio.wait_for(self.wait_edit(message), 1)
        self.assertEqual(data["stage"], "progress")
        count = message.edit_text.await_count
        await asyncio.sleep(0.02)
        self.assertEqual(message.edit_text.await_count, count)

    async def wait_edit(self, message):
        while not message.edit_text.await_count:
            await asyncio.sleep(0.001)

    async def test_cancel_waits_for_both(self):
        files = []
        ready = asyncio.Event()
        async def download(url, file, **kwargs):
            files.append(file)
            if len(files) == 2:
                ready.set()
            await asyncio.Event().wait()
        mux = YoutubeMux([URL])
        async def run():
            async with mux.open(URL, confirmed=True, info=dict(formats=[V,A])):
                self.fail()
        with patch.object(mux, "_download", side_effect=download):
            job = asyncio.create_task(run())
            await asyncio.wait_for(ready.wait(), 1)
            job.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await job
        self.assertFalse(mux.busy)
        self.assertTrue(all(f.closed for f in files))

    async def test_no_overlapping_updates(self):
        message = AsyncMock()
        entered = asyncio.Event()
        async def slow(text):
            entered.set()
            await asyncio.Event().wait()
        message.edit_text.side_effect = slow
        async with bot.updates(message, {}, (1920,1080), lambda: "working", 0.005):
            await asyncio.wait_for(entered.wait(), 1)
        message.edit_text.side_effect = None
        await bot.show(message, (1920,1080), "done")
        self.assertEqual(message.edit_text.await_count, 2)
        self.assertTrue(message.edit_text.await_args.args[0].startswith("done"))

    def test_upload_indicator(self):
        initial = bot.sending_text(292871171, 0)
        next_tick = bot.sending_text(292871171, 5)
        self.assertIn("292.9 MB", initial)
        self.assertIn("00:05", next_tick)
        self.assertNotEqual(initial.splitlines()[1], next_tick.splitlines()[1])
        self.assertNotIn("%", next_tick)
        self.assertNotIn("ETA", next_tick)
        self.assertIn("01:30", bot.sending_text(1000000, 90))

    async def test_upload_stage_visible_until_telegram_replies(self):
        from contextlib import asynccontextmanager
        from tempfile import TemporaryFile
        @asynccontextmanager
        async def opened(*args, **kwargs):
            with TemporaryFile() as file:
                yield file, SimpleNamespace(width=160, height=90, duration=2, size=60000000)
        data, message = {}, AsyncMock()
        entered, finish = asyncio.Event(), asyncio.Event()
        async def deliver(*args, **kwargs):
            entered.set()
            await finish.wait()
        message.reply_video.side_effect = deliver
        with patch("bot.YoutubeMux.open", side_effect=opened), patch("bot.UPLOAD_INTERVAL", 0.01):
            job = asyncio.create_task(bot.process(message, data, URL, (160,90)))
            try:
                await asyncio.wait_for(entered.wait(), 1)
                self.assertIn("Sending to Telegram", data["stage"])
                self.assertIn("60.0 MB", data["stage"])
                first = data["stage"]
                async with asyncio.timeout(1):
                    while first == data["stage"]:
                        await asyncio.sleep(0.005)
                self.assertNotIn("Video sent.", message.edit_text.await_args.args[0])
            finally:
                finish.set()
                await job
        self.assertIn("Video sent.", message.edit_text.await_args.args[0])
