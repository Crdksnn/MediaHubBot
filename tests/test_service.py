import contextlib
import io
import os
from pathlib import Path
import plistlib
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts import service


@unittest.skipIf(os.name == "nt", "launchd is macOS only")
class ServiceTests(unittest.TestCase):
    def test_definition(self):
        root = Path("/Users/example/MediaHubBot")
        data = service.definition(root, "/opt/homebrew/bin/ffmpeg", "/tmp/x.log")
        self.assertEqual(plistlib.loads(plistlib.dumps(data)), data)
        self.assertEqual(data["ProgramArguments"], [f"{root}/.venv/bin/python", f"{root}/bot.py"])
        self.assertTrue(data["EnvironmentVariables"]["PATH"].startswith("/opt/homebrew/bin:"))
        self.assertEqual(data["KeepAlive"], {"SuccessfulExit": False})
        self.assertNotIn("TOKEN", str(data))

    def test_protected_folders(self):
        home = Path("/Users/example")
        self.assertTrue(service.blocked(home / "Documents/a/b", home))
        self.assertTrue(service.blocked(home / "Desktop/MediaHubBot", home))
        self.assertFalse(service.blocked(home / "MediaHubBot", home))
        self.assertFalse(service.blocked(Path("/opt/bot"), home))

    def test_install_and_remove(self):
        calls, running = [], [True]

        def launchctl(*args):
            calls.append(args[0])
            if args[0] in ("bootout", "bootstrap"):
                running[0] = args[0] == "bootstrap"
            return SimpleNamespace(returncode=0 if args[0] != "print" or running[0] else 113,
                                   stdout="state = running", stderr="")

        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            root = home / "MediaHubBot"
            (root / ".venv/bin").mkdir(parents=True)
            (root / ".venv/bin/python").touch()
            (root / ".env").write_text("TELEGRAM_BOT_TOKEN=99:SECRET")
            with patch("scripts.service.Path.home", return_value=home), \
                    patch("scripts.service.ROOT", root), \
                    patch("scripts.service.launchctl", side_effect=launchctl), \
                    patch("scripts.service.shutil.which", return_value="/opt/homebrew/bin/ffmpeg"), \
                    contextlib.redirect_stdout(io.StringIO()):
                service.install()
                path = service.plist_path()
                self.assertNotIn("SECRET", path.read_text())
                self.assertEqual(calls, ["print", "bootout", "print", "bootstrap"])
                service.remove()
                self.assertFalse(path.exists())
                self.assertFalse(running[0])
                (root / ".env").unlink()
                with self.assertRaisesRegex(SystemExit, "missing"):
                    service.install()


if __name__ == "__main__":
    unittest.main()
