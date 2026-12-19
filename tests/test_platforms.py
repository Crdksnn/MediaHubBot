import unittest
import httpx
from yt_dlp.extractor import get_info_extractor
from platform_worker import diagnosis, lookup, RestrictedDL
from unittest.mock import patch

from media import MediaError
from platforms import PlatformService, route

YT = "https://www.youtube.com/watch?v=Abc1234_567"
IG = "https://www.instagram.com/reel/Abc_123/"
X = "https://x.com/example/status/12345"
MP4 = dict(format_id="one", ext="mp4", protocol="https", height=360,
           vcodec="avc1", acodec="mp4a", url="https://video.twimg.com/v.mp4")


class PlatformTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.fetch = self.enterContext(patch("platforms.inspect_source"))
        self.service = PlatformService([YT, IG, X])

    async def test_routes(self):
        for url, expected, key, host in [
            ("https://youtu.be/Abc1234_567?si=abc", YT, "Youtube", "rr1.googlevideo.com"),
            ("https://m.youtube.com/shorts/Abc1234_567", YT, "Youtube", "rr1.googlevideo.com"),
            ("https://instagram.com/reel/Abc_123/?igsh=abc", IG, "Instagram", "s.cdninstagram.com"),
            ("https://twitter.com/example/status/12345?s=20", X, "Twitter", "video.twimg.com"),
        ]:
            self.fetch.return_value = dict(formats=[dict(MP4, url=f"https://{host}/v.mp4")])
            result = await self.service.check(url, confirmed=True)
            self.fetch.assert_awaited_with(key, expected)
            self.assertEqual(result[0].height, 360)
        self.assertEqual(route("https://instagram.com/p/ABC123/")[0], "Instagram")

    async def test_x_share_cleanup(self):
        self.fetch.return_value = dict(formats=[MP4])
        for shared in (X + "?a=abc_-123&s=20",
                       "https://twitter.com/example/status/12345/?s=46&t=test&a=abc%3D",
                       "https://mobile.twitter.com/example/status/12345?ref_src=twsrc%5Etfw"):
            await self.service.check(shared, confirmed=True)
            self.fetch.assert_awaited_with("Twitter", X)
        self.assertEqual(self.fetch.await_count, 3)

    async def test_x_share_restrictions(self):
        for suffix in ("a=x&a=y", "a=x&status=654", "a=x&list=1", "a=x&url=other",
                       "a=x&redirect=elsewhere", "a=%0A", "id=222", "a=x&video_id=5"):
            with self.subTest(suffix=suffix), self.assertRaises(MediaError):
                route(X + "?" + suffix)
        for link in (X.replace("12345", "abc"), X + "/photo/1?a=test",
                     X.replace("x.com", "x.com.example") + "?a=ok"):
            with self.assertRaises(MediaError):
                route(link)
        self.fetch.assert_not_called()

    async def test_instagram_share_cleanup(self):
        self.fetch.return_value = dict(formats=[dict(MP4, url="https://s.cdninstagram.com/v.mp4")])
        for query in ("utm_source=ig_web_copy_link&igvp=YWJjZA==",
                      "utm_source=ig_web_copy_link&IgVp=YWJjZA%3D%3D",
                      "igsh=YWJjZA%3D%3D&utm_medium=copy_link",
                      "utm_campaign=reels&igshid=abc"):
            await self.service.check(IG + "?" + query, confirmed=True)
            self.fetch.assert_awaited_with("Instagram", IG)
        self.assertEqual(route("https://instagram.com/p/ABC?igvp=abc"),
                         ("Instagram", "https://www.instagram.com/p/ABC/"))

    async def test_reel_identity_ignores_unknown_tracking(self):
        self.fetch.return_value = dict(formats=[dict(MP4, url="https://s.cdninstagram.com/v.mp4")])
        for suffix in ("utm_source=ig_web_copy_link&lqvp=YWJjZA==",
                       "future_share_42=ab%2Fcd%3D%3D", "other=abc-123&tracking=x.y"):
            await self.service.check("https://instagram.com/reel/Abc_123?" + suffix, confirmed=True)
            self.fetch.assert_awaited_with("Instagram", IG)
        self.assertEqual(self.fetch.await_count, 3)

    def test_carousel_item_number_is_kept(self):
        # The browser adds the open item. Share tags are still dropped.
        for query in ("img_index=3", "igsh=abc&img_index=3", "IMG_INDEX=3&cnvx=abc"):
            with self.subTest(query=query):
                self.assertEqual(route("https://www.instagram.com/p/DgilYEuDT5Q/?" + query),
                                 ("Instagram", "https://www.instagram.com/p/DgilYEuDT5Q/?img_index=3"))
        canonical = "https://www.instagram.com/p/DgilYEuDT5Q/?img_index=20"
        self.assertEqual(route(canonical), ("Instagram", canonical))

    def test_post_share_tags_are_dropped(self):
        # Real share links from the Instagram app, December 2026.
        for query in ("cnvx=MTVmMnl4YjB0OWppbA==", "gwpx=MTVmMnl4YjB0OWppbA==",
                      "utm_source=ig_web_copy_link&igsh=abc&jplx=azlsdmJx"):
            with self.subTest(query=query):
                self.assertEqual(route("https://www.instagram.com/p/DgilYEuDT5Q/?" + query),
                                 ("Instagram", "https://www.instagram.com/p/DgilYEuDT5Q/"))

    async def test_reel_identity_cannot_be_replaced(self):
        for link in (IG + "?v=Other", IG + "?video_id=Other", IG + "?redirect_uri=other",
                     IG + "?share=a&SHARE=b", IG + "?share=%0D%0A", IG + "extra?x=1",
                     "https://instagram.com/reel/?id=abc", "https://instagram.com/p/Abc?img_index=0",
                     "https://instagram.com/p/Abc?future=a&id=other",
                     "https://instagram.com.evil.example/reel/Abc_123?future=abc"):
            with self.subTest(link=link), self.assertRaises(MediaError):
                route(link)
        self.fetch.assert_not_called()

    async def test_instagram_share_restrictions(self):
        for suffix in ("url=other", "list=abc", "next=test", "img_index=0", "img_index=21",
                       "img_index=2&img_index=3", "img_index=abc", "img_index=02",
                       "igsh=abc&igsh=def", "igvp=%0a", "igvp=abc&redirect=other"):
            with self.subTest(suffix=suffix), self.assertRaises(MediaError):
                route(IG + "?utm_source=ig_web_copy_link&" + suffix)
        for link in (X + "?igvp=abc", IG.replace(".com", ".com.evil") + "?igvp=a"):
            with self.assertRaises(MediaError):
                route(link)
        self.fetch.assert_not_called()

    async def test_youtube_share_tags_are_dropped(self):
        self.fetch.return_value = dict(formats=[dict(MP4, url="https://rr1.googlevideo.com/v.mp4")])
        for link in ("https://youtu.be/Abc1234_567?is=2zyEBAM2lxxg_33M",
                     "https://youtu.be/Abc1234_567?si=abc&t=15",
                     "https://youtube.com/shorts/Abc1234_567?is=abc-1&feature=share",
                     YT + "&pp=ygUE%3D&ab_channel=Sample%20Channel", YT + "&future_tag=1"):
            await self.service.check(link, confirmed=True)
            self.fetch.assert_awaited_with("Youtube", YT)
        self.assertEqual(self.fetch.await_count, 5)

    async def test_youtube_identity_cannot_be_replaced(self):
        for link in (YT + "&list=PL1", YT + "&LIST=PL1", YT + "&index=2", YT + "&is=a&IS=b",
                     YT + "&V=Other123456", YT + "&url=other", YT + "&redirect=other",
                     YT + "&video_id=Other123456", YT + "&is=%0A", YT + "&is=",
                     "https://youtu.be/Abc1234_567?v=Other123456",
                     "https://youtu.be/Abc1234_567?is=a&list=PL1",
                     "https://youtu.be.example.org/Abc1234_567?is=a"):
            with self.subTest(link=link), self.assertRaises(MediaError):
                route(link)
        self.fetch.assert_not_called()

    async def test_bad_links(self):
        for url in [YT+"&list=abc", YT+"&v=Abc1234_567", X+"/photo/1",
                    IG+"?url=bad", "https://x.com.evil.com/example/status/12345",
                    "https://user@x.com/example/status/12345", X.replace("https:", "http:"),
                    "https://127.0.0.1/a", IG+"#abc", YT+"\n", X+"?next=http://localhost"]:
            with self.subTest(url=url), self.assertRaises(MediaError):
                route(url)
        self.fetch.assert_not_called()

    async def test_confirmation_and_allowlist(self):
        with self.assertRaises(MediaError):
            await self.service.check(YT)
        with self.assertRaises(MediaError):
            await PlatformService().check(X, confirmed=True)
        self.fetch.assert_not_called()

    async def test_restricted_or_unsupported(self):
        for extra in [dict(availability="private"), dict(has_drm=True), dict(is_live=True),
                      dict(_type="playlist"), dict(entries=[]), dict(formats=[])]:
            self.fetch.return_value = dict({"formats": [MP4]}, **extra)
            with self.assertRaises(MediaError):
                await self.service.check(X, confirmed=True)
        self.assertEqual(self.fetch.await_count, 6)

    async def test_format_filter(self):
        bad = [dict(MP4, **change) for change in [
            dict(has_drm=True), dict(protocol="m3u8"), dict(ext="webm"),
            dict(url="https://video.twimg.com.evil.example/file"),
            dict(filesize=50_000_000), dict(vcodec="none"), dict(height=None)]]
        self.fetch.return_value = dict(formats=bad + [MP4, MP4])
        result = await self.service.check(X, confirmed=True)
        self.assertEqual(len(result), 1)
        self.assertNotIn("https", repr(result))

    async def test_timeout_and_busy(self):
        self.service.busy = True
        with self.assertRaisesRegex(MediaError, "already running"):
            await self.service.check(X, confirmed=True)
        self.service.busy = False
        self.fetch.side_effect = TimeoutError
        with self.assertRaisesRegex(MediaError, "timed out"):
            await self.service.check(X, confirmed=True)
        self.assertFalse(self.service.busy)


class WorkerTests(unittest.TestCase):
    def test_only_direct_youtube(self):
        with RestrictedDL("Youtube") as client:
            self.assertEqual(set(client.params["extractor_args"]["youtube"]["skip"]), {"hls", "dash"})
            with self.assertRaisesRegex(MediaError, "stream"):
                client.urlopen("https://manifest.googlevideo.com/test")
            with self.assertRaisesRegex(MediaError, "allowlist"):
                client.urlopen("https://example.com/test")

    @patch("platform_worker.public_ip", return_value="1.1.1.1")
    @patch("httpx.Client.stream")
    def test_303_limit(self, stream, dns):
        stream.return_value.__enter__.side_effect = [
            httpx.Response(303, headers={"Location": YT + "&t=" + str(n)}) for n in range(3)]
        with RestrictedDL("Youtube") as client, self.assertRaisesRegex(MediaError, "limit"):
            client.urlopen(YT)
        self.assertEqual(stream.call_count, 3)

    @patch("platform_worker.public_ip", return_value="1.1.1.1")
    @patch("httpx.Client.stream")
    def test_303_shorts_page_of_same_video(self, stream, dns):
        # yt-dlp adds these two parameters to the page address.
        source = YT + "&bpctr=9999999999&has_verified=1"
        for target in ("/shorts/Abc1234_567", "/shorts/Abc1234_567?bpctr=9999999999",
                       "/watch?v=Abc1234_567&themeRefresh=1"):
            stream.return_value.__enter__.side_effect = [
                httpx.Response(303, headers={"Location": target}), httpx.Response(200, content=b"ok")]
            with self.subTest(target=target), RestrictedDL("Youtube") as client:
                self.assertEqual(client.urlopen(source).read(), b"ok")
        for target, label in (("/shorts/Other123456", "not the same video"), ("/", "other YouTube page"),
                              ("https://m.youtube.com/watch?v=Abc1234_567", "other site")):
            stream.reset_mock(side_effect=True)
            stream.return_value.__enter__.side_effect = [
                httpx.Response(303, headers={"Location": target})]
            with self.subTest(target=target), RestrictedDL("Youtube") as client:
                with self.assertRaisesRegex(MediaError, label) as caught:
                    client.urlopen(source)
                self.assertNotIn("Other123456", str(caught.exception))
                stream.assert_called_once()

    @patch("platform_worker.public_ip", return_value="1.1.1.1")
    @patch("httpx.Client.stream")
    def test_303_same_video(self, stream, dns):
        from yt_dlp.networking import Request
        stream.return_value.__enter__.side_effect = [
            httpx.Response(303, headers={"Location": "/watch?v=Abc1234_567&t=5"}),
            httpx.Response(200, content=b"ok")]
        with RestrictedDL("Youtube") as client:
            req = Request(YT, headers={"Authorization": "secret"})
            self.assertEqual(client.urlopen(req).read(), b"ok")
        self.assertEqual(dns.await_count, 2)
        self.assertNotIn("Authorization", stream.call_args.kwargs["headers"])

    @patch("platform_worker.public_ip", return_value="1.1.1.1")
    @patch("httpx.Client.stream")
    def test_303_denied(self, stream, dns):
        for target, expected in [
            ("https://www.google.com/sorry/index?secret=hidden", "verification"),
            ("https://consent.youtube.com/m?secret=hidden", "consent"),
            ("https://accounts.google.com/ServiceLogin", "login"),
            ("//evil.example/watch?v=Abc1234_567", "refused"),
            ("https://127.0.0.1/a", "refused"),
            (YT.replace("https:", "http:"), "refused"),
            (YT.replace("567", "568"), "refused"),
            (YT, "loop"), ("", "refused")]:
            stream.reset_mock()
            stream.return_value.__enter__.return_value = httpx.Response(303, headers={"Location":target})
            with self.subTest(target=target), RestrictedDL("Youtube") as client:
                with self.assertRaisesRegex(MediaError, expected) as caught:
                    client.urlopen(YT)
                self.assertNotIn("hidden", str(caught.exception))
                stream.assert_called_once()

    def test_private_diagnostics(self):
        for error in [ValueError(YT), RuntimeError("Sign in " + YT), httpx.ConnectError(YT)]:
            self.assertNotIn(YT, diagnosis(error))
        self.assertIn("login", diagnosis(RuntimeError("Sign in " + YT)))

    @patch("platform_worker.public_ip", side_effect=AssertionError("Unexpected DNS"))
    def test_real_extractors_mock_network_boundary(self, dns):
        for url in (YT, IG, X):
            key, canonical = route(url)
            extractor = get_info_extractor(key)
            self.assertTrue(extractor.suitable(canonical))
            with patch("platform_worker.instagram_embed", return_value=None), \
                    patch.object(type(extractor()), "extract", return_value={"formats": [MP4]}) as mocked:
                data = lookup(key, canonical)
                mocked.assert_called_once_with(canonical)
                self.assertEqual(data["formats"][0]["height"], 360)
        dns.assert_not_called()

    @patch("platform_worker.public_ip", return_value="1.1.1.1")
    def test_network_policy(self, dns):
        with RestrictedDL("Twitter") as client:
            for url in [YT, "https://localhost/a", "https://api.x.com.evil.example/a"]:
                with self.assertRaises(MediaError):
                    client.urlopen(url)
            dns.assert_not_called()
            with patch("httpx.Client.stream") as stream:
                stream.return_value.__enter__.return_value = httpx.Response(302)
                with self.assertRaises(MediaError):
                    client.urlopen(X)
                stream.assert_called_once()
                stream.return_value.__enter__.return_value = httpx.Response(200, content=b"ok")
                self.assertEqual(client.urlopen(X).read(), b"ok")
