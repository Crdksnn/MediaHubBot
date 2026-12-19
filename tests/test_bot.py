import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from telegram import Update
from telegram.ext import TypeHandler
from telegram.request import HTTPXRequest

import bot


def user(uid):
    return dict(id=uid, first_name="Test", is_bot=False)


def event(text="/start", uid=41, chat=41, kind="private", callback=False):
    msg = {"message_id": 1, "date": 1, "chat": dict(id=chat, type=kind),
           "from": user(uid), "text": text}
    if text.startswith("/"):
        msg["entities"] = [dict(type="bot_command", offset=0, length=len(text))]
    if callback:
        msg["from"] = user(99)
        return {"update_id": 1, "callback_query": {
            "from": user(uid), "id": "a", "chat_instance": "b",
            "message": msg, "data": "test"}}
    return dict(update_id=1, message=msg)


class ConfigTests(unittest.TestCase):
    @patch.dict("os.environ", {}, clear=True)
    @patch("bot.Path.is_file", return_value=False)
    @patch("bot.Application.builder")
    def test_no_settings_no_bot(self, builder, exists):
        with self.assertRaises(ValueError):
            bot.configured_app()
        builder.assert_not_called()

    @patch.dict("os.environ", {}, clear=True)
    @patch("bot.Path.is_file", return_value=True)
    @patch("bot.Path.read_text")
    @patch("bot.build_app")
    def test_local_config(self, build, read, exists):
        read.return_value = "# test\nTELEGRAM_BOT_TOKEN=99:test\nTELEGRAM_USER_ID=41"
        with patch("bot.local_api.ACTIVE") as marker:
            marker.exists.return_value = False
            bot.configured_app()
            build.assert_called_once_with("99:test", "41")
            marker.exists.return_value = True
            bot.configured_app()
            build.assert_called_with("99:test", "41", local=True)
        read.return_value += "\nTELEGRAM_USER_ID=42"
        with self.assertRaises(ValueError):
            bot.configured_app()

    def test_invalid_settings(self):
        for token, owner in [("", "41"), ("bad", "41"), ("99:test", ""),
                             ("99:test", "-1"), ("99:test", "0"), ("99:test", "@me")]:
            with self.assertRaises(ValueError):
                bot.build_app(token, owner)


class StartTests(unittest.TestCase):
    def test_second_copy_refused(self):
        with tempfile.TemporaryDirectory() as folder, patch("tempfile.gettempdir", return_value=folder):
            first = bot.only_copy("99:test")
            with self.assertRaisesRegex(SystemExit, "already"):
                bot.only_copy("99:test")
            bot.only_copy("98:test").close()
            first.close()
            bot.only_copy("99:test").close()

    def test_restart_exit_code(self):
        app = SimpleNamespace(bot=SimpleNamespace(token="99:test"), bot_data={}, run_polling=lambda **kw: None)
        with tempfile.TemporaryDirectory() as folder, patch("tempfile.gettempdir", return_value=folder), \
                patch("bot.configured_app", return_value=app), patch("bot.logging.disable"):
            self.assertIsNone(bot.main())
            app.bot_data["restart"] = True
            with self.assertRaises(SystemExit) as stopped:
                bot.main()
            self.assertEqual(stopped.exception.code, 75)


class BotTests(unittest.IsolatedAsyncioTestCase):
    async def test_social_menus_and_upload(self):
        @asynccontextmanager
        async def fake_open(link, *, resolution, confirmed, info):
            with tempfile.TemporaryFile() as file:
                file.write(b"social")
                file.seek(0)
                yield file, SimpleNamespace(width=640, height=360, duration=2)

        for url, key, host in [
            ("https://www.instagram.com/reel/Abc123/", "Instagram", "s.cdninstagram.com"),
            ("https://x.com/example/status/12345", "Twitter", "video.twimg.com"),
        ]:
            info = dict(formats=[dict(width=640, height=360, protocol="https",
                                      url=f"https://{host}/sample.mp4")])
            with patch("bot.inspect_source", return_value=info) as fetch, \
                    patch("bot.DirectVideo.open", side_effect=fake_open) as direct:
                shared = url + ("?utm_source=ig_web_copy_link&new_tag=YWJjZA=="
                                if key == "Instagram" else "?a=abc_123-xyz&s=20")
                await self.dispatch(event(shared))
                await self.wait_job()
                fetch.assert_awaited_once_with(key, url)
                direct.assert_not_called()
                cb = event(callback=True)
                cb["callback_query"]["data"] = next(iter(self.app.bot_data["menu"]))
                await self.dispatch(cb)
                await self.wait_job()
                direct.assert_called_once_with(url, confirmed=True, resolution=(640, 360), info=info)
                fetch.assert_awaited_once()  # The menu lookup is reused.
        self.assertEqual(self.uploads, [b"social", b"social"])

    async def test_carousel_item_menu(self):
        post = "https://www.instagram.com/p/Abc123/"
        listing = {"carousel": [{"index": 2, "width": 720, "height": 1280},
                                {"index": 5, "width": None, "height": None},
                                {"index": 99, "width": 1, "height": 1}]}
        video = dict(formats=[dict(width=720, height=1280, protocol="https",
                                   url="https://s.cdninstagram.com/v.mp4")])
        with patch("bot.inspect_source", side_effect=[listing, video]) as fetch:
            await self.dispatch(event(post + "?cnvx=MTVm"))
            await self.wait_job()
            markup = json.dumps(self.sent[-1]["reply_markup"], ensure_ascii=False, default=str)
            self.assertIn("Item 2 · 720 × 1280", markup)
            self.assertIn("Item 5", markup)
            self.assertNotIn("Item 99", markup)
            tokens = list(self.app.bot_data["menu"])
            self.assertEqual(self.app.bot_data["menu"][tokens[0]], (post + "?img_index=2",))
            cb = event(callback=True)
            cb["callback_query"]["data"] = tokens[0]
            await self.dispatch(cb)
            await self.wait_job()
        self.assertEqual(fetch.await_args_list[1].args, ("Instagram", post + "?img_index=2"))
        self.assertIn("Item 2 selected", self.edits[-1]["text"])
        self.assertIn("720", str(self.sent[-1]["reply_markup"]))

    async def wait_job(self):
        await self.app.bot_data["job"]
        await asyncio.sleep(0)

    async def test_telegram_download(self):
        url = "https://www.youtube.com/watch?v=Abc1234_567"
        selected = []

        @asynccontextmanager
        async def fake_open(link, *, resolution, confirmed, info):
            selected.append((link, resolution, confirmed))
            with tempfile.TemporaryFile() as file:
                file.write(b"test")
                file.seek(0)
                yield file, SimpleNamespace(width=720, height=1280, duration=8)

        with patch("bot.inspect_source", return_value={}) as inspect, \
                patch("bot.pairs", return_value={(720, 1280): None}), \
                patch("bot.YoutubeMux.open", side_effect=fake_open) as mux:
            await self.dispatch(event(url, uid=42, chat=42))
            inspect.assert_not_called()
            await self.dispatch(event(url))
            await self.wait_job()
            mux.assert_not_called()
            self.assertIn("720", str(self.sent[0]["reply_markup"]))
            cb = event(callback=True)
            cb["callback_query"]["data"] = next(iter(self.app.bot_data["menu"]))
            await self.dispatch(cb)
            await self.wait_job()
            await self.dispatch(cb)
            self.assertEqual(selected, [(url, (720, 1280), True)])
            self.assertEqual(self.uploads, [b"test"])
            # YouTube shows the same status line after the choice, and the buttons go away.
            self.assertEqual([e["text"][0] for e in self.edits], ["⏳", "📤", "✅"])
            for edit in self.edits:
                self.assertIn("720 × 1280", edit["text"])
                self.assertNotIn("reply_markup", edit)

    async def choose(self, opener):
        """Open the X menu and pick the quality. The fake opener replaces the real download."""
        info = dict(formats=[dict(width=640, height=360, protocol="https",
                                  url="https://video.twimg.com/sample.mp4")])
        self.enterContext(patch("bot.inspect_source", return_value=info))
        self.enterContext(patch("bot.DirectVideo.open", side_effect=opener))
        await self.dispatch(event("https://x.com/example/status/12345"))
        await self.wait_job()
        self.assertEqual(self.edits, [])
        tap = event(callback=True)
        tap["callback_query"]["data"] = next(iter(self.app.bot_data["menu"]))
        await self.dispatch(tap)
        return tap

    def states(self):
        for edit in self.edits:
            self.assertIn("640 × 360", edit["text"])
            self.assertNotIn("reply_markup", edit)
            self.assertNotIn("http", edit["text"])
        return [edit["text"][0] for edit in self.edits]

    @asynccontextmanager
    async def ready_video(self, *args, **kwargs):
        with tempfile.TemporaryFile() as file:
            file.write(b"ok")
            file.seek(0)
            yield file, SimpleNamespace(width=640, height=360, duration=2)

    async def test_progress_replaces_menu(self):
        await self.choose(self.ready_video)
        await self.wait_job()
        self.assertEqual(self.states(), ["⏳", "📤", "✅"])
        self.assertEqual(self.uploads, [b"ok"])

    async def test_approximate_quality_is_labelled(self):
        info = dict(approximate=True, formats=[dict(
            width=1080, height=1920, protocol="https", url="https://s.cdninstagram.com/a.mp4")])
        self.enterContext(patch("bot.inspect_source", return_value=info))
        self.enterContext(patch("bot.DirectVideo.open", side_effect=self.ready_video))
        await self.dispatch(event("https://www.instagram.com/reel/Abc123/"))
        await self.wait_job()
        self.assertIn("1080 × 1920 (approx.)", json.dumps(
            self.sent[-1]["reply_markup"], ensure_ascii=False, default=str))
        tap = event(callback=True)
        tap["callback_query"]["data"] = next(iter(self.app.bot_data["menu"]))
        await self.dispatch(tap)
        await self.wait_job()
        self.assertIn("1080 × 1920", self.edits[0]["text"])
        self.assertIn("640 × 360", self.edits[-1]["text"])  # The measured resolution.

    async def test_stop_sleeps_until_restart(self):
        link = event("https://x.com/example/status/12345")

        async def wait(*args):
            await asyncio.Event().wait()
        with patch("bot.inspect_source", side_effect=wait) as inspect:
            await self.dispatch(link)
            await asyncio.sleep(0.01)
            job = self.app.bot_data["job"]
            await self.dispatch(event("/stop"))
            await asyncio.gather(job, return_exceptions=True)
            self.assertTrue(job.cancelled())
            await asyncio.sleep(0)
            inspect.reset_mock()
            for text in ("https://x.com/example/status/12345", "/status"):
                await self.dispatch(event(text))
                self.assertIn("asleep", self.sent[-1]["text"])
            inspect.assert_not_called()
            # Sleep mode is in the file, so a new process starts asleep too.
            self.assertTrue(bot.PAUSED.exists())
            self.assertEqual(await self.restart_at(5), 0)  # Wakes up without ending the process.
            self.assertIn("awake again", self.sent[-1]["text"])
            await self.dispatch(link)
            await asyncio.sleep(0.01)
            inspect.assert_called_once()
            await self.dispatch(event("/cancel"))

    async def test_stop_needs_owner(self):
        await self.dispatch(event("/stop", uid=42, chat=42))
        self.assertFalse(bot.PAUSED.exists())
        self.assertEqual(self.sent, [])

    async def restart_at(self, offset):
        data = event("/restart")
        data["message"]["date"] = self.app.bot_data["started"] + offset
        with patch.object(type(self.app), "stop_running") as stop:
            await self.dispatch(data)
        return stop.call_count

    async def test_restart(self):
        with patch.dict("os.environ", {"MEDIAHUB_SERVICE": "1"}):
            self.assertEqual(await self.restart_at(-5), 0)  # An old message does not start a loop.
            self.assertEqual(self.sent, [])
            self.assertEqual(await self.restart_at(5), 1)
            self.assertTrue(self.app.bot_data["restart"])
        with patch.dict("os.environ", {"MEDIAHUB_SERVICE": ""}):
            self.assertEqual(await self.restart_at(5), 0)
            self.assertIn("not installed", self.sent[-1]["text"])

    async def test_progress_failure(self):
        def broken(*args, **kwargs):
            raise bot.MediaError("Fake reason.")
        await self.choose(broken)
        await self.wait_job()
        self.assertEqual(self.states(), ["⏳", "❌"])
        self.assertEqual(self.sent[-1]["text"], "Fake reason.")

    async def test_progress_cancel(self):
        closed = []

        @asynccontextmanager
        async def slow(*args, **kwargs):
            try:
                await asyncio.Event().wait()
                yield
            finally:
                closed.append(len(self.edits))
        await self.choose(slow)
        job = self.app.bot_data["job"]
        await asyncio.sleep(0.05)
        await self.dispatch(event("/cancel"))
        await asyncio.gather(job, return_exceptions=True)
        self.assertTrue(job.cancelled())
        self.assertEqual(self.states(), ["⏳", "🚫"])
        self.assertEqual(closed, [1])  # The temporary source closes before the cancel text appears.
        self.assertEqual(self.uploads, [])

    async def test_progress_edit_error_keeps_delivery(self):
        self.edit_fails = True
        await self.choose(self.ready_video)
        await self.wait_job()
        self.assertEqual(len(self.edits), 3)
        self.assertEqual(self.uploads, [b"ok"])

    async def test_cancel_search(self):
        async def wait(*args):
            await asyncio.Event().wait()
        with patch("bot.inspect_source", side_effect=wait):
            await self.dispatch(event("https://youtu.be/Abc1234_567"))
            await self.dispatch(event("/status"))
            self.assertIn("Looking up", self.sent[-1]["text"])
            await self.dispatch(event("/cancel"))
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            self.assertNotIn("menu", self.app.bot_data)
    async def asyncSetUp(self):
        self.sent = []
        self.uploads = []
        self.edits = []
        self.edit_fails = False
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch("bot.PAUSED", Path(folder) / ".paused"))
        identity = dict(id=99, first_name="Test", username="test_bot", is_bot=True)

        async def fake_request(url, method, request_data=None, **kwargs):
            if url.endswith("/getMe"):
                result = identity
            else:
                if url.endswith("/sendVideo"):
                    self.uploads.append(request_data.multipart_data["video"][1].read())
                self.sent.append(request_data.parameters)
                if url.endswith("/editMessageText"):
                    self.edits.append(request_data.parameters)
                    if self.edit_fails:
                        return 400, b'{"ok":false,"error_code":400,"description":"Bad Request"}'
                result = event()["message"]
            return 200, json.dumps(dict(ok=True, result=result)).encode()

        self.enterContext(patch.object(HTTPXRequest, "do_request", side_effect=fake_request))
        self.app = bot.build_app("99:test", "41")
        self.probe = AsyncMock()
        self.app.add_handler(TypeHandler(Update, self.probe), group=1)
        await self.enterAsyncContext(self.app)

    async def dispatch(self, data):
        await self.app.process_update(Update.de_json(data, self.app.bot))

    async def test_commands(self):
        await self.dispatch(event())
        await self.dispatch(event("/status"))
        self.assertEqual([p["chat_id"] for p in self.sent], [41, 41])
        self.assertIn("/status", self.sent[0]["text"])
        self.assertIn("running", self.sent[1]["text"])

    async def test_denied_before_any_handler(self):
        missing = event()
        del missing["message"]["from"]
        inline = event(callback=True)
        del inline["callback_query"]["message"]
        for data in [event(uid=42, chat=42), event("/status", uid=42),
                     event(chat=42), event(kind="group"), event(kind="supergroup"),
                     event("merhaba", uid=42), event(callback=True, uid=42),
                     event(callback=True, kind="group"), missing, inline, {"update_id": 1}]:
            await self.dispatch(data)
            self.probe.assert_not_awaited()
            self.assertEqual(self.sent, [])

    async def test_owner_callback_passes_guard(self):
        await self.dispatch(event(callback=True))
        self.probe.assert_awaited_once()
        self.assertEqual(self.sent, [])
