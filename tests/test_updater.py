"""Automatic updates. No network: GitHub answers come from a mock transport. Versions are made up."""
import asyncio
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
import zipfile

import httpx

import bot
import updater
from updater import UpdateError

ZIP_URL = f"https://github.com/Crdksnn/MediaHubBot/releases/download/v9.9/{updater.ASSET}"
SUMS_URL = "https://github.com/Crdksnn/MediaHubBot/releases/download/v9.9/SHA256SUMS"
CDN = "https://release-assets.githubusercontent.com/github-production-release-asset/1/abc?sig=x"


def package(version="9.9", extra=(), files=None):
    """A release ZIP like scripts/package.py builds, with a few files."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in (files or {"VERSION": version + "\n", "bot.py": "NEW = True\n",
                                     "requirements.txt": "httpx==0.28.1\n",
                                     "docs/mac.md": "# New guide\n"}).items():
            archive.writestr("MediaHubBot/" + name, data)
        for info, data in extra:
            archive.writestr(info, data)
    return buffer.getvalue()


def release(version="9.9", **change):
    tag = "v" + version
    data = {"tag_name": tag, "draft": False, "prerelease": False, "assets": [
        {"name": updater.ASSET, "browser_download_url": ZIP_URL.replace("v9.9", tag)},
        {"name": "SHA256SUMS", "browser_download_url": SUMS_URL.replace("v9.9", tag)}]}
    data.update(change)
    return data


def github(zip_data, version="9.9", sums=None, release_data=None):
    """Mock transport for the API, the release files and GitHub's file host."""
    sums = sums if sums is not None else (
        f"{hashlib.sha256(zip_data).hexdigest()}  {updater.ASSET}\n"
        f"{'0' * 64}  MediaHubBot-Other.zip\n").encode()
    seen = []

    def handle(request):
        seen.append(request)
        url = str(request.url)
        if url == updater.LATEST:
            return httpx.Response(200, json=release_data or release(version))
        if url == ZIP_URL.replace("v9.9", "v" + version):
            return httpx.Response(302, headers={"location": CDN})
        if url == CDN:
            return httpx.Response(200, content=zip_data)
        if url == SUMS_URL.replace("v9.9", "v" + version):
            return httpx.Response(200, content=sums)
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handle)), seen


def ok(*args, **kwargs):
    return subprocess.CompletedProcess(args, 0)


class Folder(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, data in {"VERSION": "1.7.1\n", "bot.py": "OLD = True\n",
                           "requirements.txt": "httpx==0.28.1\n", "docs/mac.md": "# Old guide\n",
                           ".env": "TELEGRAM_BOT_TOKEN=1:secret\n", ".instagram_session": "key",
                           "local_only.py": "mine\n"}.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_bytes(data.encode())


class VersionTests(unittest.TestCase):
    def test_numbers_and_setting(self):
        self.assertEqual(updater.number("1.7"), (1, 7, 0))
        self.assertGreater(updater.number("1.10"), updater.number("1.9.9"))
        for text in ("", "v1.7", "1", "1.7.1.2", "1.7 ", "latest", None):
            self.assertIsNone(updater.number(text))
        for value in ("off", "OFF", " 0", "false", "no"):
            self.assertFalse(updater.enabled(value))
        for value in ("", "on", None, "yes"):
            self.assertTrue(updater.enabled(value))


class GitHubTests(unittest.TestCase):
    def test_latest_release(self):
        client, _ = github(b"zip")
        self.assertEqual(updater.latest(client), ("9.9", ZIP_URL, SUMS_URL))

    def test_untrusted_release_data(self):
        elsewhere = release()
        elsewhere["assets"][0]["browser_download_url"] = "https://example.org/MediaHubBot-Mac.zip"
        no_sums = release(assets=release()["assets"][:1])
        for data in (release(draft=True), release(prerelease=True), release(tag_name="latest"),
                     release(tag_name="v1.7;rm"), elsewhere, no_sums, {"message": "Not Found"}):
            with self.subTest(data=str(data)[:60]):
                client, _ = github(b"zip", release_data=data)
                with self.assertRaises(UpdateError):
                    updater.latest(client)

    def test_downloads_stay_on_github(self):
        def handle(request):
            if request.url.path == "/hop":
                return httpx.Response(302, headers={"location": "https://evil.example/zip"})
            if request.url.path == "/plain":
                return httpx.Response(302, headers={"location": "http://github.com/x"})
            if request.url.path == "/big":
                return httpx.Response(200, content=b"x" * 2000)
            return httpx.Response(404)
        client = httpx.Client(transport=httpx.MockTransport(handle))
        for url, reason in (("https://github.com/hop", "outside GitHub"),
                            ("https://github.com/plain", "outside GitHub"),
                            ("https://example.org/zip", "outside GitHub"),
                            ("https://github.com:8443/zip", "outside GitHub"),
                            ("https://github.com/big", "larger"),
                            ("https://github.com/missing", "HTTP 404")):
            with self.subTest(url=url), self.assertRaisesRegex(UpdateError, reason) as caught:
                updater.get(client, url, 1000)
            self.assertNotIn("evil", str(caught.exception))

    def test_checksum(self):
        data = b"release"
        good = f"{hashlib.sha256(data).hexdigest()}  {updater.ASSET}\n".encode()
        updater.verify(data, good)
        updater.verify(data, good.replace(b"  ", b" *"))
        with self.assertRaisesRegex(UpdateError, "does not match"):
            updater.verify(data + b"!", good)
        with self.assertRaisesRegex(UpdateError, "does not cover"):
            updater.verify(data, f"{'a' * 64}  MediaHubBot-Other.zip\n".encode())


class StageTests(Folder):
    def test_good_release(self):
        staged = updater.stage(package(), "9.9", self.root)
        self.assertEqual((staged / "bot.py").read_text(), "NEW = True\n")
        self.assertEqual(staged, self.root / ".update" / "9.9")

    def test_unexpected_files(self):
        link = zipfile.ZipInfo("MediaHubBot/link.py")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        cases = [
            [(zipfile.ZipInfo("MediaHubBot/../escape.py"), "x")],
            [(zipfile.ZipInfo("/etc/escape"), "x")],
            [(zipfile.ZipInfo("Other/bot.py"), "x")],
            [(zipfile.ZipInfo("MediaHubBot/.env"), "TELEGRAM_BOT_TOKEN=evil")],
            [(zipfile.ZipInfo("MediaHubBot/.venv/bin/python"), "x")],
            [(zipfile.ZipInfo("MediaHubBot/.local-api/telegram-bot-api"), "x")],
            [(zipfile.ZipInfo("MediaHubBot/.instagram_session"), "x")],
            [(zipfile.ZipInfo("MediaHubBot/a b.py"), "x")],
            [(link, "/etc/passwd")],
        ]
        for extra in cases:
            with self.subTest(name=extra[0][0].filename), self.assertRaises(UpdateError):
                updater.stage(package(extra=extra), "9.9", self.root)
        self.assertEqual((self.root / ".env").read_text(), "TELEGRAM_BOT_TOKEN=1:secret\n")
        self.assertFalse((self.root.parent / "escape.py").exists())

    def test_wrong_or_broken_package(self):
        with self.assertRaisesRegex(UpdateError, "not MediaHub Bot 9.9"):
            updater.stage(package("9.8"), "9.9", self.root)
        with self.assertRaisesRegex(UpdateError, "not MediaHub Bot"):
            updater.stage(package(files={"VERSION": "9.9"}), "9.9", self.root)
        with self.assertRaisesRegex(UpdateError, "not a valid ZIP"):
            updater.stage(b"not a zip", "9.9", self.root)


class PrepareTests(Folder):
    def test_start_check_only_when_packages_are_unchanged(self):
        staged = updater.stage(package(), "9.9", self.root)
        calls = []
        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "1:secret"}):
            updater.prepare(staged, self.root, run=lambda args, **kw: calls.append((args, kw)) or ok())
        self.assertEqual(len(calls), 1)
        args, kw = calls[0]
        self.assertEqual(args[1], "-c")
        self.assertIn("import bot", args[2])
        self.assertEqual(kw["cwd"], staged)
        self.assertNotIn("TELEGRAM_BOT_TOKEN", kw["env"])

    def test_line_endings_are_not_a_change(self):
        (self.root / "requirements.txt").write_bytes(b"httpx==0.28.1\r\n")
        staged = updater.stage(package(), "9.9", self.root)
        calls = []
        updater.prepare(staged, self.root, run=lambda args, **kw: calls.append(args) or ok())
        self.assertEqual([c[1] for c in calls], ["-c"])

    def test_new_packages_then_check(self):
        staged = updater.stage(package(files={"VERSION": "9.9", "bot.py": "",
                                              "requirements.txt": "httpx==0.29.0\n"}), "9.9", self.root)
        calls = []
        updater.prepare(staged, self.root, run=lambda args, **kw: calls.append(args) or ok())
        self.assertEqual(calls[0][1:4], ["-m", "pip", "install"])
        self.assertEqual(calls[0][-1], str(staged / "requirements.txt"))
        self.assertEqual(calls[1][1], "-c")

    def test_failures_stop_the_update(self):
        staged = updater.stage(package(files={"VERSION": "9.9", "bot.py": "",
                                              "requirements.txt": "new\n"}), "9.9", self.root)
        fail = subprocess.CompletedProcess([], 1)
        with self.assertRaisesRegex(UpdateError, "packages"):
            updater.prepare(staged, self.root, run=lambda *a, **k: fail)
        answers = iter([ok(), fail])
        with self.assertRaisesRegex(UpdateError, "start check"):
            updater.prepare(staged, self.root, run=lambda *a, **k: next(answers))

        def timeout(*a, **k):
            raise subprocess.TimeoutExpired("pip", 1)
        with self.assertRaisesRegex(UpdateError, "could not be checked"):
            updater.prepare(staged, self.root, run=timeout)


class ApplyTests(Folder):
    def test_files_replaced_settings_kept(self):
        staged = updater.stage(package(), "9.9", self.root)
        self.assertEqual(updater.apply(staged, self.root), "9.9")
        self.assertEqual((self.root / "bot.py").read_text(), "NEW = True\n")
        self.assertEqual(updater.installed(self.root), "9.9")
        self.assertEqual((self.root / ".env").read_text(), "TELEGRAM_BOT_TOKEN=1:secret\n")
        self.assertEqual((self.root / ".instagram_session").read_text(), "key")
        self.assertEqual((self.root / "local_only.py").read_text(), "mine\n")
        backup = self.root / ".update" / "backup-1.7.1"
        self.assertEqual((backup / "bot.py").read_text(), "OLD = True\n")
        pending = json.loads((self.root / ".update" / "pending.json").read_text())
        self.assertEqual((pending["from"], pending["to"], pending["starts"]), ("1.7.1", "9.9", 0))
        self.assertFalse(staged.exists())

    def test_version_is_written_last(self):
        staged = updater.stage(package(), "9.9", self.root)
        self.assertEqual(updater.files(staged)[-1].as_posix(), "VERSION")

    def test_failed_copy_restores_everything(self):
        staged = updater.stage(package(files={"VERSION": "9.9", "bot.py": "NEW\n", "added.py": "x",
                                              "requirements.txt": "httpx==0.28.1\n"}), "9.9", self.root)
        real, count = updater.replace, []

        def flaky(source, target):
            count.append(target)
            if target == self.root / "requirements.txt" and source.parent == staged:
                raise OSError("disk full")
            real(source, target)
        with patch("updater.replace", side_effect=flaky), \
                self.assertRaisesRegex(UpdateError, "previous version was kept"):
            updater.apply(staged, self.root)
        self.assertEqual((self.root / "bot.py").read_text(), "OLD = True\n")
        self.assertFalse((self.root / "added.py").exists())
        self.assertEqual(updater.installed(self.root), "1.7.1")
        self.assertFalse((self.root / ".update" / "pending.json").exists())


class RollbackTests(Folder):
    def test_new_version_that_keeps_failing_is_rolled_back(self):
        updater.apply(updater.stage(package(), "9.9", self.root), self.root)
        for _ in range(updater.STARTS):
            updater.starting(self.root)
            self.assertEqual(updater.installed(self.root), "9.9")
        updater.starting(self.root)
        self.assertEqual(updater.installed(self.root), "1.7.1")
        self.assertEqual((self.root / "bot.py").read_text(), "OLD = True\n")
        self.assertEqual((self.root / "docs/mac.md").read_text(), "# Old guide\n")
        self.assertTrue(updater.skipped("9.9", self.root))
        text = updater.notice(self.root)
        self.assertIn("9.9 did not start", text)
        self.assertIn("1.7.1 was restored", text)
        self.assertIsNone(updater.notice(self.root))  # Only once.
        self.assertFalse((self.root / ".update" / "pending.json").exists())

    def test_successful_start_ends_the_watch(self):
        updater.apply(updater.stage(package(), "9.9", self.root), self.root)
        updater.starting(self.root)
        updater.started(self.root)
        for _ in range(updater.STARTS + 2):
            updater.starting(self.root)
        self.assertEqual(updater.installed(self.root), "9.9")

    def test_nothing_pending(self):
        updater.starting(self.root)
        updater.started(self.root)
        self.assertEqual(updater.installed(self.root), "1.7.1")


class EndToEndTests(Folder):
    def test_download_verify_stage_check(self):
        data = package()
        client, seen = github(data)
        found = updater.newer(client, self.root)
        self.assertEqual(found, ("9.9", ZIP_URL, SUMS_URL))
        staged = updater.download(*found, root=self.root, client=client, run=ok)
        self.assertEqual((staged / "bot.py").read_text(), "NEW = True\n")
        self.assertEqual({r.url.host for r in seen},
                         {"api.github.com", "github.com", "release-assets.githubusercontent.com"})
        for request in seen:
            self.assertNotIn("authorization", request.headers)
            self.assertNotIn("cookie", request.headers)

    def test_tampered_download_is_refused(self):
        client, _ = github(package(), sums=f"{'b' * 64}  {updater.ASSET}\n".encode())
        with self.assertRaisesRegex(UpdateError, "does not match"):
            updater.download("9.9", ZIP_URL, SUMS_URL, root=self.root, client=client, run=ok)
        self.assertFalse((self.root / ".update" / "9.9").exists())

    def test_only_newer_and_not_skipped(self):
        for version, expected in (("1.7.1", None), ("1.7.0", None), ("1.7.2", "1.7.2")):
            client, _ = github(b"zip", version)
            with self.subTest(version=version):
                found = updater.newer(client, self.root)
                self.assertEqual(found and found[0], expected)
        updater.skip("1.7.2", self.root)
        client, _ = github(b"zip", "1.7.2")
        self.assertIsNone(updater.newer(client, self.root))

    def test_told_once(self):
        self.assertTrue(updater.first_time("9.9", self.root))
        self.assertFalse(updater.first_time("9.9", self.root))
        self.assertTrue(updater.first_time("9.10", self.root))


class BotUpdateTests(unittest.IsolatedAsyncioTestCase):
    def app(self, **data):
        app = SimpleNamespace(bot=SimpleNamespace(send_message=AsyncMock()), bot_data=dict(data),
                              stop_running=MagicMock())
        return app

    def texts(self, app):
        return [c.args[1] for c in app.bot.send_message.await_args_list]

    @patch.dict(os.environ, {"MEDIAHUB_SERVICE": "1"})
    async def test_installs_when_idle_then_restarts(self):
        app = self.app(job="running")

        async def finish_job(seconds):
            app.bot_data.pop("job", None)
        with patch("updater.newer", return_value=("9.9", ZIP_URL, SUMS_URL)), \
                patch("updater.installed", return_value="1.7.1"), \
                patch("updater.download", return_value=Path("staged")) as download, \
                patch("updater.apply", return_value="9.9") as apply, \
                patch("bot.asyncio.sleep", side_effect=finish_job) as sleep:
            await bot.update_once(app, 41)
        download.assert_called_once_with("9.9", ZIP_URL, SUMS_URL)
        apply.assert_called_once_with(Path("staged"))
        sleep.assert_awaited()  # It waited for the running job.
        self.assertTrue(app.bot_data["restart"])
        app.stop_running.assert_called_once()
        self.assertIn("⬇️ Installing MediaHub Bot 9.9", self.texts(app)[0])
        app.bot.send_message.assert_awaited_with(41, self.texts(app)[0])

    async def test_off_or_no_service_only_tells(self):
        for env, data in (({"MEDIAHUB_SERVICE": "1"}, {"auto_update": False}), ({}, {})):
            with self.subTest(env=env), patch.dict(os.environ, env, clear=True), \
                    tempfile.TemporaryDirectory() as folder, \
                    patch("updater.ROOT", Path(folder)), \
                    patch("updater.newer", return_value=("9.9", ZIP_URL, SUMS_URL)), \
                    patch("updater.installed", return_value="1.7.1"), \
                    patch("updater.download") as download:
                app = self.app(**data)
                await bot.update_once(app, 41)
                await bot.update_once(app, 41)
                download.assert_not_called()
                self.assertEqual(len(self.texts(app)), 1)
                self.assertIn("9.9 is available. You have 1.7.1", self.texts(app)[0])
                self.assertIn(updater.PAGE, self.texts(app)[0])

    @patch.dict(os.environ, {"MEDIAHUB_SERVICE": "1"})
    async def test_problems_never_stop_the_bot(self):
        with tempfile.TemporaryDirectory() as folder, patch("updater.ROOT", Path(folder)), \
                patch("updater.newer", return_value=("9.9", ZIP_URL, SUMS_URL)), \
                patch("updater.installed", return_value="1.7.1"):
            app = self.app()
            with patch("updater.download", side_effect=UpdateError("The download does not match.")):
                await bot.update_once(app, 41)
            self.assertIn("update to 9.9 stopped: The download does not match.", self.texts(app)[0])
            self.assertTrue(updater.skipped("9.9", Path(folder)))
            app = self.app()
            with patch("updater.download", side_effect=httpx.ConnectError("offline")):
                await bot.update_once(app, 41)
            self.assertEqual(self.texts(app), [])
            app = self.app()
            with patch("updater.newer", side_effect=httpx.ConnectError("offline")):
                await bot.update_once(app, 41)
            with patch("updater.download", return_value=Path("s")), \
                    patch("updater.apply", side_effect=UpdateError("Could not replace.")):
                await bot.update_once(app, 41)
            self.assertNotIn("updating", app.bot_data)
            self.assertNotIn("restart", app.bot_data)
            app.stop_running.assert_not_called()

    async def test_loop_survives_errors(self):
        calls = []

        async def broken(app, owner):
            calls.append(1)
            raise RuntimeError("bug")
        sleeps = []

        async def sleep(seconds):
            sleeps.append(seconds)
            if len(sleeps) == 3:
                raise asyncio.CancelledError
        with patch("bot.update_once", side_effect=broken), patch("bot.asyncio.sleep", side_effect=sleep):
            with self.assertRaises(asyncio.CancelledError):
                await bot.update_loop(self.app(), 41)
        self.assertEqual(sleeps, [bot.CHECK_DELAY, bot.CHECK_EVERY, bot.CHECK_EVERY])
        self.assertEqual(len(calls), 2)


class SettingTests(unittest.TestCase):
    @patch.dict("os.environ", {}, clear=True)
    @patch("bot.Path.is_file", return_value=True)
    @patch("bot.Path.read_text")
    @patch("bot.build_app")
    def test_env_switch(self, build, read, exists):
        build.return_value = SimpleNamespace(bot_data={})
        with patch("bot.local_api.ACTIVE") as marker:
            marker.exists.return_value = False
            read.return_value = "TELEGRAM_BOT_TOKEN=99:test\nTELEGRAM_USER_ID=41"
            self.assertTrue(bot.configured_app().bot_data["auto_update"])
            read.return_value += "\nMEDIAHUB_AUTO_UPDATE=off"
            self.assertFalse(bot.configured_app().bot_data["auto_update"])
            read.return_value += "\nOTHER=1"
            with self.assertRaises(ValueError):
                bot.configured_app()


class PackageTests(unittest.TestCase):
    def test_updater_ships_and_checksums_are_published(self):
        import scripts.package as package_script  # noqa: F401
        root = Path(updater.__file__).parent
        self.assertIn("updater.py", (root / "scripts/package.py").read_text())
        release = (root / "scripts/release.sh").read_text()
        self.assertIn("sha256sum MediaHubBot-*.zip > SHA256SUMS", release)
        self.assertIn("dist/SHA256SUMS", release)
        self.assertIn(".update/", (root / ".gitignore").read_text())


if __name__ == "__main__":
    unittest.main()
