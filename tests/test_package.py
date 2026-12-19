import ast
from pathlib import Path
import tempfile
import unittest
import zipfile

from scripts import package


class PackageTests(unittest.TestCase):
    def test_version(self):
        text = (package.ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.assertRegex(text, r"^[0-9]+(\.[0-9]+){1,2}$")

    def test_separate_downloads(self):
        with tempfile.TemporaryDirectory() as folder:
            names = {}
            for system in package.SYSTEMS:
                with zipfile.ZipFile(package.build(system, Path(folder))) as archive:
                    names[system] = {n.removeprefix("MediaHubBot/") for n in archive.namelist()}
                    self.assertNotIn(b"\r\n", archive.read("MediaHubBot/bot.py"))
                    self.assertNotIn("KURULUM.md", names[system])
                    for guide in ("INSTALL.md",):
                        content = archive.read("MediaHubBot/" + guide)
                        for text in (system, "/pair", "/status", "/cancel", "Video sent"):
                            self.assertIn(text.encode(), content)
                    self.assertEqual(archive.read("MediaHubBot/VERSION").strip(),
                                     (package.ROOT / "VERSION").read_bytes().strip())
        for files in names.values():
            self.assertNotIn(".env", files)
            # Local modules used by each packaged module are packaged too.
            local = {p.stem for p in package.ROOT.glob("*.py")}
            for name in (n for n in files if n.endswith(".py")):
                tree = ast.parse((package.ROOT / name).read_text(encoding="utf-8"))
                used = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
                self.assertLessEqual({f"{m}.py" for m in used & local}, files)
        self.assertEqual(names["Windows"] - names["Mac"], {"scripts/windows_service.py"})
        self.assertEqual(names["Mac"] - names["Windows"], {"scripts/service.py", "install.sh"})


if __name__ == "__main__":
    unittest.main()
