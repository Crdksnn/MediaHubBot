"""Windows code paths. Parts that can run on any system are tested here with fake data."""
import asyncio
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from locks import acquire
from scripts import windows_service as service
import youtube_mux


class LockTests(unittest.TestCase):
    def test_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "x.lock"
            first = acquire(path)
            self.assertIsNone(acquire(path))
            first.close()
            acquire(path).close()


class NamedMuxTests(unittest.IsolatedAsyncioTestCase):
    async def test_named_files(self):
        def make(*args):
            return subprocess.check_output([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", *args,
                "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", "pipe:1"], timeout=20)

        video = await asyncio.to_thread(make, "color=size=160x90:duration=1", "-c:v", "libx264")
        audio = await asyncio.to_thread(make, "sine=duration=1", "-c:a", "aac")
        with tempfile.TemporaryDirectory() as folder, \
                patch("tempfile.tempdir", folder), patch("youtube_mux.NAMED_FILES", True):
            with tempfile.TemporaryFile() as vf, tempfile.TemporaryFile() as af, \
                    tempfile.TemporaryFile() as output:
                vf.write(video)
                af.write(audio)
                result = await youtube_mux.merge(vf, af, output, 45_000_000)
            self.assertEqual((result.width, result.height, result.audio), (160, 90, "aac"))
            self.assertEqual(list(Path(folder).glob("mediahub-mux-*")), [])
            (Path(folder) / "mediahub-mux-old").mkdir()
            (Path(folder) / "other").mkdir()
            youtube_mux.clean_leftovers()
            self.assertFalse((Path(folder) / "mediahub-mux-old").exists())
            self.assertTrue((Path(folder) / "other").exists())


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, path in (("ROOT", self.folder), ("LOCK", self.folder / "lock"),
                           ("STOP", self.folder / "stop"), ("LOG", self.folder / "bot.log")):
            self.enterContext(patch.object(service, name, path))

    def test_restarts_until_clean_exit(self):
        # The fake bot exits with the next code on each start.
        script = ("import pathlib,sys;p=pathlib.Path('count');"
                  "n=len(p.read_text()) if p.exists() else 0;"
                  "p.write_text('x'*(n+1));sys.exit((1,75,0)[n])")
        naps = []

        def sleep(seconds):
            naps.append(seconds)
            time.sleep(0.005)

        service.supervise([sys.executable, "-c", script], sleep)
        self.assertEqual((self.folder / "count").read_text(), "xxx")
        self.assertGreaterEqual(len(naps), 31)  # 30 seconds after an error, 1 second after /restart.
        self.assertFalse(service.running())

    def test_stop_request_ends_bot(self):
        def sleep(seconds):
            self.assertTrue(service.running())
            service.STOP.touch()

        service.supervise([sys.executable, "-c", "import time;time.sleep(60)"], sleep)
        self.assertFalse(service.STOP.exists())
        self.assertFalse(service.running())


if __name__ == "__main__":
    unittest.main()
