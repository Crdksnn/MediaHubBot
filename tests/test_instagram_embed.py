"""Instagram embed page. No network. Pages and IDs are made up."""
import asyncio
import json
import subprocess
import unittest
from unittest.mock import patch

import httpx

from media import MediaError
from platform_worker import SafeReport, lookup
from social import DirectVideo, options

URL = "https://www.instagram.com/reel/Abc123/"
EMBED = "/p/Abc123/embed/captioned/"
VIDEO = "https://scontent-ist1-1.cdninstagram.com/o1/v/t16/sample.mp4?efg=a&oh=b"


def media(**change):
    return dict({"shortcode": "Abc123", "is_video": True, "has_audio": True, "video_url": VIDEO,
                 "dimensions": {"width": 1080, "height": 1920}}, **change)


def page(item, name="shortcode_media"):
    context = json.dumps({"gql_data": {name: item}}).replace("/", "\\/")
    body = json.dumps({"require": [["PolarisEmbedSimple", "init", [], [{"contextJSON": context}]]]})
    return httpx.Response(200, text=f"<html><script>s.handle({body});</script></html>")


def ask(embed, url=URL, session=None):
    """Real httpx client, fake transport. Only the embed page can contain media."""
    sent, real = [], httpx.Client

    def handle(request):
        sent.append(request)
        if request.url.path == EMBED:
            return embed
        return httpx.Response(200, text='<script id="__eqmc">{"l":"fake"}</script>'
                              if request.url.path == "/" else '{"status":"ok"}')

    result = error = None
    with (patch("platform_worker.public_ip", return_value="1.1.1.1"),
          patch("platform_worker.httpx.Client",
                lambda **kw: real(transport=httpx.MockTransport(handle), **kw))):
        try:
            result = lookup("Instagram", url, session)
        except SafeReport as exc:
            error = str(exc)
    return sent, result, error


class EmbedTests(unittest.TestCase):
    def test_single_public_request(self):
        for name in ("shortcode_media", "xdt_shortcode_media"):
            sent, info, error = ask(page(media(), name))
            self.assertIsNone(error)
            self.assertEqual([r.url.path for r in sent], [EMBED])
            self.assertEqual(sent[0].headers["user-agent"], "MediaHubBot/0.1")
            self.assertNotIn("cookie", sent[0].headers)
            self.assertTrue(info["approximate"])
            self.assertEqual(options("Instagram", info), {(1080, 1920): VIDEO})

    def test_unusable_page_falls_back(self):
        for item in (media(shortcode="Other1"), media(video_url=None), None,
                     media(edge_sidecar_to_children={"edges": []}), media(dimensions=None)):
            with self.subTest(item=item):
                sent, _, error = ask(page(item))
                self.assertEqual(len(sent), 4)
                self.assertIn("IG-EMPTY", error)
                self.assertIn("embed 200 → start 200", error)
                self.assertNotIn("Abc123", error)
        self.assertIn("IG-EMPTY", ask(httpx.Response(200, text='"contextJSON":"{broken"'))[2])

    def test_refusal_stops_immediately(self):
        login = httpx.Response(302, headers={"location": "/accounts/login/?next=SECRET"})
        for reply, expected in ((httpx.Response(429), "429"), (login, "login")):
            sent, _, error = ask(reply)
            self.assertEqual(len(sent), 1)
            self.assertIn(expected, error)
            self.assertNotIn("SECRET", error)

    def test_foreign_host_rejected(self):
        _, info, _ = ask(page(media(video_url="https://cdninstagram.com.example.org/a.mp4")))
        with self.assertRaises(MediaError):
            options("Instagram", info)


def sidecar(*nodes):
    return media(is_video=False, video_url=None,
                 edge_sidecar_to_children={"edges": [{"node": n} for n in nodes]})


PHOTO = {"is_video": False, "dimensions": {"width": 1080, "height": 1080}}


def clip(name, width=1080, height=1920):
    return {"is_video": True, "video_url": VIDEO + "&" + name,
            "dimensions": {"width": width, "height": height}}


class CarouselTests(unittest.TestCase):
    def test_several_videos_are_listed(self):
        sent, info, error = ask(page(sidecar(PHOTO, clip("a"), clip("b", 720, 1280))))
        self.assertIsNone(error)
        self.assertEqual(len(sent), 1)
        self.assertEqual(info, {"carousel": [{"index": 2, "width": 1080, "height": 1920},
                                             {"index": 3, "width": 720, "height": 1280}]})
        self.assertNotIn("sample.mp4", json.dumps(info))

    def test_item_from_the_link(self):
        post = page(sidecar(PHOTO, clip("a"), clip("b", 720, 1280)))
        _, info, error = ask(post, URL + "?img_index=3")
        self.assertIsNone(error)
        self.assertEqual(options("Instagram", info), {(720, 1280): VIDEO + "&b"})
        key = "12345678%3AFakeSessionKey0123%3A7%3AAYcFakeTail-_x"
        for index, expected in ((1, "Item 1 of this post is a photo"), (5, "has 3 items")):
            for session in (None, key):
                with self.subTest(index=index, linked=bool(session)):
                    sent, _, error = ask(post, URL + f"?img_index={index}", session)
                    self.assertIn(expected, error)
                    # A definite answer: nothing else is tried, the account is not used,
                    # and linking an account is not suggested.
                    self.assertEqual(len(sent), 1)
                    self.assertNotIn("cookie", sent[0].headers)
                    self.assertNotIn("/instagram", error)

    def test_single_video_carousel_needs_no_menu(self):
        _, info, error = ask(page(sidecar(PHOTO, clip("a"), PHOTO)))
        self.assertIsNone(error)
        self.assertEqual(options("Instagram", info), {(1080, 1920): VIDEO + "&a"})
        _, _, error = ask(page(sidecar(PHOTO, PHOTO)))
        self.assertIn("no video", error)

    def test_hidden_carousel_videos_fall_back(self):
        sent, _, error = ask(page(sidecar(clip("a"), dict(clip("b"), video_url=None))))
        self.assertGreater(len(sent), 1)
        self.assertIn("/instagram", error)

    def test_extractor_playlist_is_not_a_video(self):
        with patch("platform_worker.RestrictedDL.extract_info",
                   return_value={"_type": "playlist", "entries": []}):
            _, info, error = ask(page(None))
        self.assertIsNone(info)
        self.assertIn("IG-MULTI", error)
        self.assertIn("/instagram", error)


class ResolutionTests(unittest.IsolatedAsyncioTestCase):
    async def test_approximate_size_reports_actual(self):
        clip = await asyncio.to_thread(subprocess.check_output, [
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=90x160:duration=1",
            "-c:v", "libx264", "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", "pipe:1"],
            timeout=10)
        transport = httpx.MockTransport(lambda request: httpx.Response(
            200, headers={"content-type": "video/mp4"}, content=clip))

        async def download(size, approximate):
            info = dict(approximate=approximate, formats=[dict(
                url=VIDEO, protocol="https", width=size[0], height=size[1])])
            with patch("social.inspect_source", return_value=info), \
                    patch("media.public_ip", return_value="1.1.1.1"):
                async with DirectVideo([URL], transport=transport).open(
                        URL, confirmed=True, resolution=size) as (_, video):
                    return video.width, video.height

        self.assertEqual(await download((1080, 1920), True), (90, 160))
        for size, approximate in (((1080, 1920), False), ((1080, 1080), True), ((1920, 1080), True)):
            with self.subTest(size=size), self.assertRaisesRegex(MediaError, "does not match"):
                await download(size, approximate)


if __name__ == "__main__":
    unittest.main()
