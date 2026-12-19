"""Instagram stories through the owner's own session. No network. Accounts, IDs and keys are made up."""
import asyncio
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import httpx

import instagram_session
from media import MediaError
from platform_worker import SafeReport, lookup
import platforms
from platforms import route
from social import DirectVideo, options
import test_bot
from test_bot import event

SECRET = "12345678%3AFakeSessionKey0123%3A7%3AAYcFakeTail-_x"
STORY = "https://www.instagram.com/stories/sample.account/3500000000000000001/"
SHARED = ("https://www.instagram.com/stories/sample.account/3500000000000000001"
          "?utm_source=ig_story_item_share&cnvx=ZjE2YTFweW1ubzN6&igsh=abc")
VIDEO = "https://scontent-ist1-1.cdninstagram.com/o1/v/t16/sample.mp4?efg=a&oh=b"
INFO = "/api/v1/media/3500000000000000001/info/"


def item(**change):
    return dict({"pk": "3500000000000000001", "id": "3500000000000000001_555", "media_type": 2,
                 "has_audio": True, "video_versions": [
                     {"type": 101, "width": 720, "height": 1280, "url": VIDEO},
                     {"type": 102, "width": 480, "height": 854, "url": VIDEO + "&small=1"}]}, **change)


def answers(story=None):
    return {INFO: story or httpx.Response(200, json={"status": "ok", "items": [
        item(user={"username": "Sample.Account"})]})}


def ask(replies, session=SECRET, url=STORY, key="InstagramStory"):
    """Real httpx client, fake transport."""
    sent, real = [], httpx.Client

    def handle(request):
        sent.append(request)
        return replies.get(request.url.path, httpx.Response(404))

    result = error = None
    with (patch("platform_worker.public_ip", return_value="1.1.1.1"),
          patch("platform_worker.httpx.Client",
                lambda **kw: real(transport=httpx.MockTransport(handle), **kw))):
        try:
            result = lookup(key, url, session)
        except SafeReport as exc:
            error = str(exc)
    return sent, result, error


class RouteTests(unittest.TestCase):
    def test_story_links(self):
        self.assertEqual(route(SHARED), ("InstagramStory", STORY))
        self.assertEqual(route(STORY.rstrip("/")), ("InstagramStory", STORY))
        self.assertEqual(route(STORY.replace("www.", "")), ("InstagramStory", STORY))
        for link in ("https://www.instagram.com/stories/highlights/17912345678901234/",
                     "https://www.instagram.com/stories/sample.account/",
                     "https://www.instagram.com/stories/sample.account/12ab/",
                     "https://www.instagram.com/stories/sample.account/0123456789/",
                     STORY + "?next=https%3A%2F%2Fexample.org", STORY + "?id=1",
                     STORY + "?igsh=a&igsh=b", STORY.replace("https", "http"),
                     "https://instagram.com.example.org/stories/sample.account/3500000000000000001/"):
            with self.subTest(link=link), self.assertRaises(MediaError):
                route(link)


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / ".instagram_session"
        self.enterContext(patch("instagram_session.PATH", self.path))

    def test_private_file(self):
        self.assertIsNone(instagram_session.read())
        instagram_session.save(SECRET)
        self.assertEqual(instagram_session.read(), SECRET)
        if os.name != "nt":  # Windows does not use these permission bits.
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        instagram_session.save(SECRET.replace("Fake", "Next"))
        self.assertIn("Next", instagram_session.read())
        self.assertEqual([p.name for p in self.path.parent.iterdir()], [".instagram_session"])
        self.assertTrue(instagram_session.remove())
        self.assertFalse(instagram_session.remove())

    def test_bad_values(self):
        for value in ("", "password123", "abc%3Adef", "12345678%3Ashort", SECRET + " x", SECRET + "\n2"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                instagram_session.save(value)
        self.assertFalse(self.path.exists())
        self.path.write_text("not a key")
        self.assertIsNone(instagram_session.read())


class WorkerTests(unittest.TestCase):
    def test_video_story(self):
        sent, info, error = ask(answers())
        self.assertIsNone(error)
        self.assertEqual([r.url.path for r in sent], [INFO])
        self.assertFalse(sent[0].url.params)
        for request in sent:
            self.assertEqual(request.headers["host"], "www.instagram.com")
            self.assertEqual(request.headers["cookie"], "sessionid=" + SECRET)
            self.assertEqual(request.headers["x-ig-app-id"], "936619743392459")
            self.assertEqual(request.headers["user-agent"], "MediaHubBot/0.1")
        self.assertNotIn("approximate", info)
        self.assertEqual(options("InstagramStory", info),
                         {(720, 1280): VIDEO, (480, 854): VIDEO + "&small=1"})

    def test_matched_by_id_when_pk_missing(self):
        _, info, error = ask(answers(httpx.Response(200, json={"items": [item(pk=None)]})))
        self.assertIsNone(error)
        self.assertEqual(len(info["formats"]), 2)

    def test_failures_never_show_the_key(self):
        login = httpx.Response(302, headers={"location": "https://www.instagram.com/accounts/login/"})
        cases = [
            (answers(httpx.Response(200, json={"items": [item(pk="1", id="1_555")]})), "not available"),
            (answers(httpx.Response(200, json={"items": []})), "not available"),
            (answers(httpx.Response(200, json={"items": [item(user={"username": "someone.else"})]})),
             "not available"),
            (answers(httpx.Response(404, text="<html></html>")), "not available"),
            (answers(httpx.Response(200, json={"items": [item(media_type=1, video_versions=None)]})), "photo"),
            (answers(login), "did not accept"),
            (answers(httpx.Response(401, json={"message": "login_required"})), "did not accept"),
            (answers(httpx.Response(200, json={"message": "login_required", "status": "fail"})), "did not accept"),
            (answers(httpx.Response(200, text="<html>log in</html>")), "did not accept"),
            (answers(httpx.Response(429)), "429"),
        ]
        for replies, expected in cases:
            with self.subTest(expected=expected):
                _, _, error = ask(replies)
                self.assertIn(expected, error)
                self.assertIn("Instagram story ·", error)
                self.assertNotIn(SECRET, error)
                self.assertNotIn("FakeSessionKey", error)

    def test_key_never_leaves_www_instagram(self):
        from platform_worker import HOSTS, RestrictedDL
        self.assertEqual(HOSTS["InstagramStory"], {"www.instagram.com"})
        for target in ("https://i.instagram.com/api/v1/media/3500000000000000001/info/",
                       "https://scontent.cdninstagram.com/x.mp4", "https://example.org/"):
            with self.subTest(target=target), patch("platform_worker.httpx.Client") as client, \
                    RestrictedDL("InstagramStory", SECRET) as dl:
                with self.assertRaisesRegex(SafeReport, "allowlist"):
                    dl.urlopen(target)
                client.assert_not_called()

    def test_no_key_no_request(self):
        sent, _, error = ask(answers(), session=None)
        self.assertEqual(sent, [])
        self.assertIn("own Instagram account", error)

    def test_post_fallback_uses_the_key_only_after_the_public_pages(self):
        reel = "https://www.instagram.com/reel/Abc123/"
        number = 0
        for char in "Abc123":
            number = number * 64 + "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_".index(char)
        info_path = f"/api/v1/media/{number}/info/"
        video = httpx.Response(200, json={"items": [item(code="Abc123", user={"username": "x"})]})
        sent, info, error = ask({info_path: video}, key="Instagram", url=reel)
        self.assertIsNone(error)
        self.assertEqual(len(info["formats"]), 2)
        self.assertEqual(sent[-1].url.path, info_path)
        self.assertEqual(sent[-1].headers["cookie"], "sessionid=" + SECRET)
        self.assertEqual(sent[-1].headers["host"], "www.instagram.com")
        self.assertGreater(len(sent), 1)
        for request in sent[:-1]:
            self.assertNotIn("cookie", request.headers)
        cases = [
            (httpx.Response(200, json={"items": [item(code="Abc123", media_type=8)]}), "could not be read"),
            (httpx.Response(200, json={"items": [item(code="Abc123", media_type=1, video_versions=None)]}), "photo"),
            (httpx.Response(200, json={"items": [item(code="Other1")]}), "did not find this post"),
            (httpx.Response(404), "did not find this post"),
            (httpx.Response(302, headers={"location": "https://www.instagram.com/accounts/login/"}), "did not accept"),
        ]
        for reply, expected in cases:
            with self.subTest(expected=expected):
                _, _, error = ask({info_path: reply}, key="Instagram", url=reel)
                self.assertIn(expected, error)
                self.assertIn("signed-in", error)
                self.assertNotIn(SECRET, error)
                self.assertNotIn("FakeSessionKey", error)

    def test_signed_in_carousel(self):
        number = 0
        for char in "Abc123":
            number = number * 64 + "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_".index(char)
        path = f"/api/v1/media/{number}/info/"
        photo = {"media_type": 1}
        small = item(video_versions=[{"width": 480, "height": 854, "url": VIDEO}])
        post = httpx.Response(200, json={"items": [item(code="Abc123", media_type=8,
                                                        carousel_media=[photo, item(), small])]})
        reel = "https://www.instagram.com/p/Abc123/"
        _, info, error = ask({path: post}, key="Instagram", url=reel)
        self.assertIsNone(error)
        self.assertEqual(info, {"carousel": [{"index": 2, "width": 720, "height": 1280},
                                             {"index": 3, "width": 480, "height": 854}]})
        _, info, error = ask({path: post}, key="Instagram", url=reel + "?img_index=3")
        self.assertIsNone(error)
        self.assertEqual(options("InstagramStory", info), {(480, 854): VIDEO})
        for index, expected in ((1, "Item 1 of this post is a photo"), (4, "has 3 items")):
            with self.subTest(index=index):
                _, _, error = ask({path: post}, key="Instagram", url=f"{reel}?img_index={index}")
                self.assertIn(expected, error)
        one = httpx.Response(200, json={"items": [item(code="Abc123", media_type=8,
                                                       carousel_media=[photo, small])]})
        _, info, error = ask({path: one}, key="Instagram", url=reel)
        self.assertEqual(len(info["formats"]), 1)

    def test_no_key_for_public_posts(self):
        public = {"formats": [{"url": VIDEO, "format_id": "embed", "ext": "mp4", "protocol": "https"}]}
        with patch("platform_worker.instagram_embed", return_value=public):
            sent, info, error = ask({}, key="Instagram", url="https://www.instagram.com/reel/Abc123/")
        self.assertIsNone(error)
        self.assertEqual(sent, [])
        # Without a linked account nothing carries a key, and the reply points to /instagram.
        sent, _, error = ask({}, session=None, key="Instagram", url="https://www.instagram.com/reel/Abc123/")
        self.assertTrue(sent)
        for request in sent:
            self.assertNotIn("cookie", request.headers)
        self.assertIn("/instagram", error)
        self.assertNotIn("signed-in", error)


class PipeTests(unittest.IsolatedAsyncioTestCase):
    async def test_key_travels_through_the_pipe_only(self):
        calls = []

        async def spawn(*args, **kwargs):
            proc = AsyncMock()
            proc.returncode = 0

            async def communicate(data):
                calls.append((args, kwargs, data))
                return json.dumps({"formats": []}).encode(), b""
            proc.communicate = communicate
            return proc

        with tempfile.TemporaryDirectory() as folder, \
                patch("instagram_session.PATH", Path(folder) / "s"), \
                patch("asyncio.create_subprocess_exec", side_effect=spawn):
            with self.assertRaisesRegex(MediaError, "own Instagram account"):
                await platforms.inspect_source("InstagramStory", STORY)
            self.assertEqual(calls, [])
            reel = "https://www.instagram.com/reel/Abc123/"
            await platforms.inspect_source("Instagram", reel)
            instagram_session.save(SECRET)
            await platforms.inspect_source("InstagramStory", STORY)
            await platforms.inspect_source("Instagram", reel)
            await platforms.inspect_source("Twitter", "https://x.com/a/status/1")
        (_, _, unlinked), (story_args, story_kw, story_in), (post_args, post_kw, post_in), (_, _, x_in) = calls
        self.assertEqual(json.loads(unlinked), ["Instagram", reel])
        self.assertEqual(json.loads(story_in), ["InstagramStory", STORY, SECRET])
        self.assertEqual(json.loads(post_in), ["Instagram", reel, SECRET])
        self.assertEqual(json.loads(x_in), ["Twitter", "https://x.com/a/status/1"])
        self.assertNotIn(SECRET, json.dumps([story_args, story_kw["env"], post_args, post_kw["env"]]))


class DownloadTests(unittest.IsolatedAsyncioTestCase):
    @patch("media.public_ip", return_value="1.1.1.1")
    async def test_video_is_fetched_without_the_key(self, dns):
        clip = await asyncio.to_thread(subprocess.check_output, [
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=90x160:duration=1",
            "-c:v", "libx264", "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", "pipe:1"], timeout=10)
        seen = []

        def reply(request):
            seen.append(request)
            return httpx.Response(200, headers={"content-type": "video/mp4"}, content=clip)

        info = {"formats": [dict(url=VIDEO, protocol="https", ext="mp4", width=90, height=160)]}
        engine = DirectVideo([STORY], transport=httpx.MockTransport(reply))
        async with engine.open(STORY, confirmed=True, resolution=(90, 160), info=info) as (file, video):
            self.assertEqual(file.read(), clip)
            self.assertEqual((video.width, video.height), (90, 160))
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0].headers["host"], "scontent-ist1-1.cdninstagram.com")
        self.assertNotIn("cookie", seen[0].headers)


class StoryBotTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = test_bot.BotTests.asyncSetUp
    dispatch = test_bot.BotTests.dispatch
    wait_job = test_bot.BotTests.wait_job

    async def asyncTearDown(self):
        self.assertNotIn(SECRET, json.dumps(self.sent, default=str))

    def key_file(self):
        return self.enterContext(patch("instagram_session.PATH",
                                       Path(self.enterContext(tempfile.TemporaryDirectory())) / "s"))

    def buttons(self):
        markup = self.sent[-1]["reply_markup"]
        rows = markup.inline_keyboard if hasattr(markup, "inline_keyboard") else markup["inline_keyboard"]
        return [b if isinstance(b, dict) else b.to_dict() for row in rows for b in row]

    async def tap(self, data):
        cb = event(callback=True)
        cb["callback_query"]["data"] = data
        await self.dispatch(cb)
        return self.sent[-1]

    async def test_story_without_account(self):
        path = self.key_file()
        with patch("bot.inspect_source") as fetch:
            await self.dispatch(event(SHARED))
            fetch.assert_not_called()
        self.assertNotIn("job", self.app.bot_data)
        message = self.sent[-1]
        self.assertEqual(message["parse_mode"], "HTML")
        self.assertIn("instagram_session.py", message["text"])
        self.assertIn("Never send the value here", message["text"])
        guide, rehber, retry = self.buttons()
        self.assertTrue(guide["url"].endswith("#optional-instagram-stories"))
        self.assertIn("-tr.md#instagram-storyleri-iste%C4%9Fe-ba%C4%9Fl%C4%B1", rehber["url"])
        self.assertTrue(retry["callback_data"].startswith("story:"))
        # Not linked yet: the tap explains and starts nothing.
        with patch("bot.inspect_source") as fetch:
            answer = await self.tap(retry["callback_data"])
            fetch.assert_not_called()
        self.assertIn("No Instagram account is linked yet", answer["text"])
        self.assertTrue(answer["show_alert"])
        # Linked: the same story is looked up without sending the link again.
        instagram_session.save(SECRET)
        info = {"formats": [dict(url=VIDEO, protocol="https", ext="mp4", width=720, height=1280)]}
        with patch("bot.inspect_source", return_value=info) as fetch:
            await self.tap(retry["callback_data"])
            await self.wait_job()
            fetch.assert_awaited_once_with("InstagramStory", STORY)
        self.assertIn("720 × 1280", json.dumps(self.sent[-1]["reply_markup"], ensure_ascii=False, default=str))
        # The button works once.
        with patch("bot.inspect_source") as fetch:
            answer = await self.tap(retry["callback_data"])
            fetch.assert_not_called()
        self.assertIn("no longer valid", answer["text"])
        self.assertTrue(path.exists())

    async def test_instagram_command_and_expiry(self):
        self.key_file()
        await self.dispatch(event("/instagram"))
        self.assertIn("instagram_session.py", self.sent[-1]["text"])
        retry = self.buttons()[-1]["callback_data"]
        instagram_session.save(SECRET)
        with patch("bot.inspect_source") as fetch:
            answer = await self.tap(retry)
            fetch.assert_not_called()
        self.assertIn("Send a story link now", answer["text"])
        await self.dispatch(event("/instagram_off"))
        await self.dispatch(event(SHARED))
        retry = self.buttons()[-1]["callback_data"]
        instagram_session.save(SECRET)
        with patch("bot.time.monotonic", return_value=10**9), patch("bot.inspect_source") as fetch:
            answer = await self.tap(retry)
            fetch.assert_not_called()
        self.assertIn("no longer valid", answer["text"])
        answer = await self.tap("story:forged")
        self.assertIn("no longer valid", answer["text"])

    async def test_story_menu_and_unlink(self):
        path = self.key_file()
        instagram_session.save(SECRET)
        await self.dispatch(event("/instagram"))
        self.assertIn("is linked", self.sent[-1]["text"])
        info = {"formats": [dict(url=VIDEO, protocol="https", ext="mp4", width=720, height=1280)]}
        with patch("bot.inspect_source", return_value=info) as fetch:
            await self.dispatch(event(SHARED))
            await self.wait_job()
            fetch.assert_awaited_once_with("InstagramStory", STORY)
        self.assertIn("720 × 1280", json.dumps(self.sent[-1]["reply_markup"], ensure_ascii=False, default=str))
        await self.dispatch(event("/instagram_off"))
        self.assertFalse(path.exists())
        self.assertIn("Where you're logged in", self.sent[-1]["text"])

    async def test_pasted_key_is_not_used(self):
        self.key_file()
        with patch("bot.inspect_source") as fetch:
            for text in (SECRET, "sessionid=" + SECRET):
                await self.dispatch(event(text))
                self.assertIn("Never send it in Telegram", self.sent[-1]["text"])
            fetch.assert_not_called()
        self.assertIsNone(instagram_session.read())
        self.sent.clear()  # The test sent the key itself. The bot's own replies never contain it.

    async def test_owner_only(self):
        path = self.key_file()
        instagram_session.save(SECRET)
        await self.dispatch(event("/instagram_off", uid=42, chat=42))
        self.assertTrue(path.exists())
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
