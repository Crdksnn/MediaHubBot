"""Local one-time Telegram pairing for first setup."""
import asyncio
import getpass
import logging
import os
from pathlib import Path
import re
import secrets
import sys
import warnings

from telegram import Bot
from telegram.constants import ChatType
from telegram.error import InvalidToken


def save(path, token, uid):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as file:
        file.write(f"TELEGRAM_BOT_TOKEN={token}\nTELEGRAM_USER_ID={uid}\n")


async def identify(bot, command):
    offset = None
    while True:
        updates = await bot.get_updates(offset=offset, timeout=10, allowed_updates=["message"])
        for update in updates:
            offset = update.update_id + 1
            msg = update.message
            if (msg and msg.chat.type == ChatType.PRIVATE and msg.from_user
                    and not msg.from_user.is_bot and msg.chat.id == msg.from_user.id
                    and msg.text == command):
                return msg.from_user.id


async def setup():
    path = Path(__file__).with_name(".env")
    if path.exists():
        print("The existing .env was kept. Setup stopped.")
        return
    if not sys.stdin.isatty():
        raise SystemExit("A terminal is required.")
    warnings.simplefilter("error", getpass.GetPassWarning)
    token = getpass.getpass("Paste your BotFather token here and press Enter (hidden): ").strip()
    if not re.fullmatch(r"[1-9][0-9]*:[A-Za-z0-9_-]+", token):
        raise SystemExit("Invalid token format. Try again.")
    async with Bot(token) as bot:
        print(f"Connected to Telegram. Bot: @{bot.username}")
        if input("If this is the bot you created, type yes and press Enter: ").strip().lower() != "yes":
            return
        command = "/pair " + secrets.token_hex(12)
        print(f"Within 5 minutes, send this line from your own account to the private chat with @{bot.username}:")
        print(command, flush=True)
        uid = await asyncio.wait_for(identify(bot, command), timeout=300)
    save(path, token, uid)
    print("Paired. The settings were saved to the .env file on this computer.")


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    try:
        asyncio.run(setup())
    except InvalidToken:
        raise SystemExit("Telegram rejected the token.") from None
    except TimeoutError:
        raise SystemExit("Pairing timed out.") from None
    except (Exception, KeyboardInterrupt):
        raise SystemExit("Setup stopped. Check the connection and the .env file.") from None
