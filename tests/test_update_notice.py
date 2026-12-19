"""The one-time Telegram message after an update. No network."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from telegram.error import NetworkError

import bot

CHANGES = """# Changes

Intro line that is not sent.

## 1.6.2
- First `fix`.
- Second fix.
- Third fix.
- Fourth fix.
- Fifth fix.
- Sixth fix is cut.

## 1.6.1
- Older note.
"""


class NoticeTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.folder / "VERSION").write_text("1.6.2\n")
        (self.folder / "CHANGES.md").write_text(CHANGES)

    def test_message_for_a_new_version(self):
        version, text = bot.update_notice(self.folder)
        self.assertEqual(version, "1.6.2")
        lines = text.splitlines()
        self.assertEqual(lines[0], "🆕 MediaHub Bot 1.6.2 is installed.")
        self.assertEqual(lines[1:], ["• First fix.", "• Second fix.", "• Third fix.",
                                     "• Fourth fix.", "• Fifth fix."])
        self.assertNotIn("Older", text)
        self.assertNotIn("Intro", text)
        (self.folder / "VERSION").write_text("1.6.1")
        self.assertEqual(bot.update_notice(self.folder)[1].splitlines()[1:], ["• Older note."])

    def test_only_once_per_version(self):
        (self.folder / ".announced_version").write_text("1.6.2\n")
        self.assertIsNone(bot.update_notice(self.folder))
        (self.folder / ".announced_version").write_text("1.6.1\n")
        self.assertEqual(bot.update_notice(self.folder)[0], "1.6.2")

    def test_missing_or_odd_files(self):
        (self.folder / "CHANGES.md").unlink()
        self.assertEqual(bot.update_notice(self.folder)[1], "🆕 MediaHub Bot 1.6.2 is installed.")
        for value in ("", "latest", "1.6.2; rm", "1\n2"):
            with self.subTest(value=value):
                (self.folder / "VERSION").write_text(value)
                self.assertIsNone(bot.update_notice(self.folder))
        (self.folder / "VERSION").unlink()
        self.assertIsNone(bot.update_notice(self.folder))


class StartupTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.mark = folder / ".announced_version"
        self.enterContext(patch("bot.ANNOUNCED", self.mark))
        self.enterContext(patch("bot.update_notice", return_value=("1.6.2", "🆕 note")))
        self.app = bot.build_app("99:test", "41")

    async def test_sent_to_the_owner_once(self):
        with patch("telegram.ext.ExtBot.send_message", new_callable=AsyncMock) as send:
            await self.app.post_init(self.app)
        send.assert_awaited_once_with(41, "🆕 note")
        self.assertEqual(self.mark.read_text(), "1.6.2\n")

    async def test_retried_when_telegram_fails(self):
        with patch("telegram.ext.ExtBot.send_message", new_callable=AsyncMock,
                   side_effect=NetworkError("down")):
            await self.app.post_init(self.app)
        self.assertFalse(self.mark.exists())

    async def test_nothing_when_already_announced(self):
        with patch("bot.update_notice", return_value=None), \
                patch("telegram.ext.ExtBot.send_message", new_callable=AsyncMock) as send:
            await self.app.post_init(self.app)
        send.assert_not_awaited()


class PackageTests(unittest.TestCase):
    def test_notes_exist_for_the_current_version(self):
        version, text = bot.update_notice(Path(bot.__file__).parent) or (None, "")
        if version is None:  # Already announced on this computer.
            return
        self.assertGreater(len(text.splitlines()), 1, "Add lines for this version to CHANGES.md")


if __name__ == "__main__":
    unittest.main()
