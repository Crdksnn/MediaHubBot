import os
import stat
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock
from telegram import Update
from pair import identify, save


class PairTests(unittest.IsolatedAsyncioTestCase):
    async def test_pair(self):
        bot = AsyncMock()
        def event(uid, kind, text):
            return Update.de_json({"update_id": uid, "message": {
                "message_id": 1, "date": 1, "text": text,
                "chat": dict(id=uid, type=kind),
                "from": dict(id=uid, is_bot=False, first_name="Test")}}, None)
        bot.get_updates.side_effect = [[event(1, "private", "/start"),
                                       event(2, "group", "/pair abc")],
                                      [event(3, "private", "/pair abc")]]
        self.assertEqual(await identify(bot, "/pair abc"), 3)

    def test_private_file(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            save(path, "99:test", 3)
            if os.name != "nt":  # Windows does not use these permission bits. The user folder's permissions apply.
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            with self.assertRaises(FileExistsError):
                save(path, "99:test", 4)
