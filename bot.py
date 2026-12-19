"""MediaHub Bot: Telegram commands for a single owner."""
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager, nullcontext
import instagram_session
import local_api
import logging
import secrets
import shutil
import os
import re
import tempfile
import time
from pathlib import Path

import httpx

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InputFile, Update
from telegram.request import HTTPXRequest
from telegram.constants import ChatType
from telegram.error import TelegramError
from telegram.ext import (Application, ApplicationHandlerStop, CallbackQueryHandler,
                          CommandHandler, MessageHandler, TypeHandler, filters)
from locks import acquire
from platforms import MediaError, inspect_source, route
from youtube_mux import YoutubeMux, clean_leftovers, pairs
from social import DirectVideo, options as direct_options
import updater


UPLOAD_INTERVAL = 5
CLOUD_LIMIT = 45_000_000
LOCAL_LIMIT = 2_000_000_000
LOCAL_URL = local_api.URL

FAILED = "❌ The video could not be sent."
# Sleep mode is stored in a file, so it survives a reboot.
PAUSED = Path(__file__).with_name(".paused")
ASLEEP = "The bot is asleep and ignores links. Send /restart to wake it."
CHECK_DELAY = 600       # First update check after startup, in seconds.
CHECK_EVERY = 86_400    # Then once a day.
UPDATING = "MediaHub Bot is installing an update. Send the link again in a minute."

# The last version announced in Telegram. A different VERSION means an update was installed.
ANNOUNCED = Path(__file__).with_name(".announced_version")


def update_notice(folder=None):
    """The installed version and a Telegram message about it, or None if it was announced."""
    folder = folder or Path(__file__).parent
    try:
        version = (folder / "VERSION").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return None
    if not re.fullmatch(r"[0-9]{1,4}(?:\.[0-9]{1,4}){1,2}", version):
        return None
    try:
        if (folder / ANNOUNCED.name).read_text(encoding="utf-8").strip() == version:
            return None
    except (OSError, UnicodeError):
        pass
    notes, inside = [], False
    try:
        lines = (folder / "CHANGES.md").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        lines = []
    for line in lines:
        if line.startswith("## "):
            inside = line[3:].strip() == version
        elif inside and line.startswith("- ") and len(notes) < 5:
            notes.append("• " + line[2:].strip().replace("`", "")[:200])
    return version, "\n".join([f"🆕 MediaHub Bot {version} is installed.", *notes])


async def start(update, context):
    await update.message.reply_text(
        "Send one YouTube, Instagram or X video link that you have permission to download, then pick a quality. "
        "Use /status for the current state and /cancel to cancel. /stop puts the bot to sleep, /restart wakes or restarts it. "
        "Instagram stories need your own linked account: see /instagram."
    )


async def status(update, context):
    data = context.bot_data
    if PAUSED.exists():
        return await update.message.reply_text(ASLEEP)
    stage = data.get("stage", "Waiting for a quality choice." if "menu" in data else "Ready for YouTube, Instagram and X.")
    mode = " Local API · 2000 MB." if data.get("local_api") else ""
    await update.message.reply_text("The bot is running. " + stage + mode)


def clear_menu(data):
    data.pop("menu", None)
    timer = data.pop("timer", None)
    if timer:
        timer.cancel()


def drop_work(data):
    """Cancel the running job and the open menu. Returns whether there was anything to cancel."""
    task = data.get("job")
    active = task or "menu" in data
    clear_menu(data)
    if task:
        task.cancel()
    return bool(active)


async def cancel(update, context):
    active = drop_work(context.bot_data)
    await update.message.reply_text("Cancelled." if active else "Nothing is running.")


async def stop(update, context):
    drop_work(context.bot_data)
    PAUSED.touch()
    await update.message.reply_text("The bot is now asleep. Any running job was cancelled. Send /restart to wake it.")


async def restart(update, context):
    data = context.bot_data
    if update.message.date.timestamp() < data["started"]:
        return  # Sent before startup. Prevents a restart loop.
    if PAUSED.exists():
        PAUSED.unlink()
        return await update.message.reply_text("The bot is awake again. You can send a link.")
    if os.getenv("MEDIAHUB_SERVICE") != "1":
        return await update.message.reply_text(
            "Autostart is not installed. Restart the bot from the terminal window where you opened it.")
    await update.message.reply_text("Restarting. Send /status in a few seconds.")
    data["restart"] = True
    context.application.stop_running()


async def instagram(update, context):
    if not instagram_session.read():
        return await ask_to_link(update.message, context, None)
    await update.message.reply_text("Your Instagram account is linked for video stories. "
                                    "Send /instagram_off to unlink it on this computer.")


async def instagram_off(update, context):
    removed = instagram_session.remove()
    first = "The Instagram account was unlinked from this computer." if removed else "No Instagram account was linked."
    await update.message.reply_text(first + " " + instagram_session.LOG_OUT)


async def show(message, resolution, text):
    """Turn the menu message into a status line after the choice. This also removes the buttons."""
    if resolution is None:
        return
    try:
        await message.edit_text(f"{text}\nQuality: {resolution[0]} × {resolution[1]}")
    except TelegramError:
        pass  # The status line is informational. The download continues if it cannot be updated.


def clock(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes:02d}:{seconds:02d}"


def download_text(progress, now):
    if progress.preparing:
        return "🎬 Preparing and checking the MP4…"
    elapsed = max(0.01, now - progress.started)
    done = sum(progress.done.values())
    rate = done / elapsed / 1e6
    lines = ["📥 Downloading · /cancel"]
    amount = f"{done / 1e6:.1f} MB"
    if progress.done.keys() == progress.totals.keys():
        total = sum(progress.totals.values())
        percent = min(99, done * 100 // total)
        blocks = percent // 10
        lines.append("█" * blocks + "░" * (10 - blocks) + f"  {percent}%")
        amount += f" / {total / 1e6:.1f} MB"
        if elapsed >= 3 and all(progress.done.values()):
            # Parallel streams finish when the slower remaining stream finishes.
            eta = max((progress.totals[k] - n) * elapsed / n for k, n in progress.done.items())
            if eta >= 1:
                lines.append("Download ETA ≈ " + clock(eta))
    lines.append(f"{amount} · {rate:.2f} MB/s")
    return "\n".join(lines)


def sending_text(size, elapsed):
    # The local HTTP upload can finish minutes before Telegram confirms delivery.
    # Move a fixed-width indicator back and forth instead of inventing a percentage.
    step = int(elapsed / UPLOAD_INTERVAL) % 16
    left = min(step, 16 - step)
    bar = "░" * left + "██" + "░" * (8 - left)
    amount = f"{size / 1e6:.1f} MB · " if size else ""
    return (f"📤 Sending to Telegram · /cancel\n{bar}  In progress\n"
            f"{amount}Elapsed {clock(elapsed)}")


@asynccontextmanager
async def updates(message, data, resolution, render, interval):
    async def tick():
        previous = None
        while True:
            await asyncio.sleep(interval)
            text = render()
            data["stage"] = text
            if text != previous:
                await show(message, resolution, text)
                previous = text

    task = asyncio.create_task(tick())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def process(message, data, url, resolution, info=None):
    try:
        await show(message, resolution, "⏳ Downloading and preparing the video. Send /cancel to cancel.")
        key, url = route(url)
        youtube = key == "Youtube"
        local = data.get("local_api", False)
        limit = LOCAL_LIMIT if local else CLOUD_LIMIT
        if resolution is None:
            info = await asyncio.wait_for(inspect_source(key, url), 30)
            if key == "Instagram" and info.get("carousel"):
                return await choose_item(message, data, url, info["carousel"])
            options = pairs(info, limit) if youtube else direct_options(key, info, limit)
            menu, rows = {}, []
            for width, height in options:
                if type(width) is not int or width <= 0:
                    continue
                token = "video:" + secrets.token_urlsafe(12)
                menu[token] = (url, (width, height), info)
                label = f"Download · {width} × {height}" + (" (approx.)" if info.get("approximate") else "")
                rows.append([InlineKeyboardButton(label, callback_data=token)])
                if len(rows) == 12:
                    break
            if not rows:
                raise MediaError("No resolution information found.")
            sound = "Sound included." if youtube else "Sound is kept if the video has any."
            await message.reply_text(
                f"Which quality should I download? {sound} By tapping Download you confirm that you have permission to download it.",
                reply_markup=InlineKeyboardMarkup(rows))
            data["menu"] = menu
            data["timer"] = asyncio.get_running_loop().call_later(600, clear_menu, data)
            return
        engine = (YoutubeMux if youtube else DirectVideo)([url], limit=limit, seconds=1800 if local else 90)
        async with AsyncExitStack() as stack:
            async with updates(message, data, resolution,
                               lambda: download_text(engine.progress, time.monotonic()), 5):
                file, video = await stack.enter_async_context(
                    engine.open(url, confirmed=True, resolution=resolution, info=info))
            resolution = video.width, video.height
            if local and shutil.disk_usage(local_api.ROOT).free < video.size + 64_000_000:
                raise MediaError("Not enough disk space for the local Telegram upload.")
            # Multipart streams to the local server, which then uploads to Telegram.
            # Allow time for both transfers and for the server's final response.
            timeouts = {"read_timeout": 2400, "write_timeout": 300} if local else {"write_timeout": 120}
            started = time.monotonic()

            def upload_text():
                return sending_text(getattr(video, "size", None), time.monotonic() - started)

            data["stage"] = upload_text()
            await show(message, resolution, data["stage"])
            async with (updates(message, data, resolution, upload_text, UPLOAD_INTERVAL),
                        asyncio.timeout(2700 if local else 150)):
                await message.reply_video(
                    InputFile(file, filename="MediaHub.mp4", read_file_handle=False),
                    width=video.width, height=video.height, duration=int(video.duration),
                    **timeouts)
    except asyncio.CancelledError:
        await show(message, resolution, "🚫 Cancelled.")
        raise
    except MediaError as error:
        await show(message, resolution, FAILED)
        await message.reply_text(str(error))
    except TimeoutError:
        await show(message, resolution, FAILED)
        await message.reply_text("Timed out. You can send the link again.")
    except Exception:
        await show(message, resolution, FAILED)
        await message.reply_text("The job could not be completed. Check the link and the connection to Telegram.")
    else:
        await show(message, resolution, "✅ Video sent.")


async def choose_item(message, data, url, items):
    """A multi-item post with several videos: ask which one. Each button looks up one item."""
    menu, rows = {}, []
    source = url.partition("?")[0]
    for row in items[:10]:
        number, width, height = row.get("index"), row.get("width"), row.get("height")
        if type(number) is not int or not 1 <= number <= 20:
            continue
        token = "video:" + secrets.token_urlsafe(12)
        # The item URL goes through route() again when the button starts the lookup.
        menu[token] = (f"{source}?img_index={number}",)
        size = f" · {width} × {height}" if type(width) is int and type(height) is int else ""
        rows.append([InlineKeyboardButton(f"🎬 Item {number}{size}", callback_data=token)])
    if not rows:
        raise MediaError("No video found in this post.")
    await message.reply_text(
        "This post has several videos. Which one? Tip: a link copied in a web browser "
        "while the item is open (with img_index) opens that item directly.",
        reply_markup=InlineKeyboardMarkup(rows))
    data["menu"] = menu
    data["timer"] = asyncio.get_running_loop().call_later(600, clear_menu, data)


def launch(message, context, url, resolution=None, info=None):
    data = context.bot_data
    clear_menu(data)
    data["stage"] = "Preparing the video." if resolution else "Looking up qualities."
    task = asyncio.create_task(process(message, data, url, resolution, info))
    data["job"] = task

    def finished(done):
        if not done.cancelled():
            done.exception()
        if data.get("job") is done:
            data.pop("stage", None)
            data.pop("job", None)

    task.add_done_callback(finished)


async def link(update, context):
    if PAUSED.exists():
        return await update.message.reply_text(ASLEEP)
    if context.bot_data.get("updating"):
        return await update.message.reply_text(UPDATING)
    if "job" in context.bot_data:
        return await update.message.reply_text("A job is already running. Send /cancel to cancel it.")
    text = update.message.text.strip()
    if instagram_session.VALID.search(text) and "instagram.com" not in text:
        # The bot never stores or uses this text. Telegram keeps the message, so warn.
        return await update.message.reply_text(
            "This looks like an Instagram session key. Never send it in Telegram: delete the message now. "
            + instagram_session.LOG_OUT + " Then link the account again on your computer.")
    try:
        key, url = route(text)
    except MediaError as error:
        return await update.message.reply_text(str(error))
    if key == "InstagramStory" and not instagram_session.read():
        return await ask_to_link(update.message, context, url)
    launch(update.message, context, url)


async def ask_to_link(message, context, url):
    """Explain the one-time link on the computer, then offer to retry the same story."""
    token = "story:" + secrets.token_urlsafe(12)
    context.bot_data["story"] = (token, url, time.monotonic())

    await message.reply_text(
        instagram_session.link_steps(), parse_mode="HTML", disable_web_page_preview=True,
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("📖 Setup guide", url=instagram_session.guide())],
            [InlineKeyboardButton("🔄 I linked it, try again", callback_data=token)]]))


async def retry_story(update, context):
    query = update.callback_query
    data = context.bot_data
    token, url, created = data.get("story", (None, None, 0))
    if query.data != token or time.monotonic() - created > 1800:
        return await query.answer("This button is no longer valid. Send the story link again.", show_alert=True)
    if not instagram_session.read():
        return await query.answer("No Instagram account is linked yet. Finish step 4 on the computer, then tap again.",
                                  show_alert=True)
    if PAUSED.exists() or "job" in data:
        return await query.answer("The bot is busy or asleep. Try again in a moment.", show_alert=True)
    data.pop("story", None)
    if url is None:
        return await query.answer("Account linked. Send a story link now.", show_alert=True)
    await query.answer("Account linked. Looking up the story.")
    launch(query.message, context, url)


async def select_quality(update, context):
    query = update.callback_query
    choice = context.bot_data.get("menu", {}).get(query.data)
    if not choice or "job" in context.bot_data:
        return await query.answer("This choice is no longer valid. Send the link again if needed.")
    if len(choice) == 1:
        # A carousel item: replace the item buttons, then look up that item's qualities.
        await query.answer("Looking up this item.")
        try:
            await query.message.edit_text(f"🎬 Item {choice[0].rpartition('=')[2]} selected.")
        except TelegramError:
            pass
        return launch(query.message, context, choice[0])
    await query.answer("Preparing the video.")
    launch(query.message, context, *choice)


async def tell(app, owner_id, text):
    try:
        await app.bot.send_message(owner_id, text)
    except TelegramError:
        pass


async def update_once(app, owner_id):
    """Check GitHub once. Installs a newer release when the bot is idle, then restarts."""
    data = app.bot_data
    try:
        found = await asyncio.to_thread(updater.newer)
    except (updater.UpdateError, httpx.HTTPError, OSError):
        return  # GitHub could not be reached. Try again tomorrow.
    if not found:
        return
    version, zip_url, sums_url = found
    current = updater.installed()
    if not data.get("auto_update", True) or os.getenv("MEDIAHUB_SERVICE") != "1":
        # Off, or no background service to restart the bot: only tell the owner, once per version.
        if updater.first_time(version):
            await tell(app, owner_id, f"🆕 MediaHub Bot {version} is available. You have {current}. "
                                      f"Download it from {updater.PAGE}")
        return
    try:
        staged = await asyncio.to_thread(updater.download, version, zip_url, sums_url)
    except updater.UpdateError as error:
        updater.skip(version)
        return await tell(app, owner_id, f"⚠️ The automatic update to {version} stopped: {error} "
                                         f"MediaHub Bot {current} keeps running.")
    except (httpx.HTTPError, OSError):
        return
    while "job" in data or "menu" in data:
        await asyncio.sleep(60)
    data["updating"] = True
    try:
        await asyncio.to_thread(updater.apply, staged)
    except updater.UpdateError as error:
        data.pop("updating", None)
        updater.skip(version)
        return await tell(app, owner_id, f"⚠️ The automatic update to {version} stopped: {error}")
    await tell(app, owner_id, f"⬇️ Installing MediaHub Bot {version}. The bot restarts and is back "
                              "in about a minute. The changes follow after the restart.")
    data["restart"] = True
    app.stop_running()


async def update_loop(app, owner_id):
    await asyncio.sleep(CHECK_DELAY)
    while True:
        try:
            await update_once(app, owner_id)
        except asyncio.CancelledError:
            raise
        except Exception:
            pass  # An update problem must never stop the bot.
        await asyncio.sleep(CHECK_EVERY)


def build_app(token: str, owner: str, *, local=False) -> Application:
    if not re.fullmatch(r"[1-9][0-9]*:[A-Za-z0-9_-]+", token):
        raise ValueError("TELEGRAM_BOT_TOKEN is missing or malformed.")
    if not re.fullmatch(r"[1-9][0-9]{0,15}", owner):
        raise ValueError("TELEGRAM_USER_ID must be a positive user number.")
    owner_id = int(owner)

    async def authorize(update, context):
        user = update.effective_user
        chat = update.effective_chat
        if not (
            (update.message or update.callback_query)
            and user and not user.is_bot and user.id == owner_id
            and chat and chat.type == ChatType.PRIVATE and chat.id == owner_id
        ):
            raise ApplicationHandlerStop

    async def ready(app):
        print("MediaHub is connected to Telegram. Press Ctrl+C to stop.", flush=True)
        app.bot_data["updater"] = asyncio.create_task(update_loop(app, owner_id))
        problem = updater.notice()
        if problem:
            await tell(app, owner_id, problem)
        notice = update_notice()
        if notice:
            version, text = notice
            try:
                await app.bot.send_message(owner_id, text)
            except TelegramError:
                return  # Try again at the next start.
            try:
                ANNOUNCED.write_text(version + "\n", encoding="utf-8")
            except OSError:
                pass

    async def stop_jobs(app):
        task = app.bot_data.pop("updater", None)
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        clear_menu(app.bot_data)
        job = app.bot_data.get("job")
        if job:
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)

    builder = Application.builder().token(token).post_init(ready).post_stop(stop_jobs)
    if local:
        # Never route the bot token through an environment proxy or a redirect.
        async def check_server(request):
            child = app.bot_data.get("server")
            if child is None or child.poll() is not None:
                if app.running:
                    app.bot_data["restart"] = True
                    app.stop_running()
                raise TelegramError("Local API unavailable.")

        def direct():
            return HTTPXRequest(httpx_kwargs={"trust_env": False, "follow_redirects": False,
                                              "event_hooks": {"request": [check_server]}})
        builder.base_url(LOCAL_URL + "/bot").base_file_url(LOCAL_URL + "/file/bot")
        builder.local_mode(True).request(direct()).get_updates_request(direct())
    app = builder.build()
    app.bot_data["local_api"] = local
    # The negative group runs first. A rejection also stops the later groups.
    app.add_handler(TypeHandler(Update, authorize), group=-1)
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(CommandHandler("cancel", cancel))
    app.add_handler(CommandHandler("stop", stop))
    app.add_handler(CommandHandler("restart", restart))
    app.add_handler(CommandHandler("instagram", instagram))
    app.add_handler(CommandHandler("instagram_off", instagram_off))
    app.bot_data["started"] = int(time.time())
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, link))
    app.add_handler(CallbackQueryHandler(select_quality, pattern=r"^(video|yt):"))
    app.add_handler(CallbackQueryHandler(retry_story, pattern=r"^story:"))
    return app


def configured_app():
    keys = ("TELEGRAM_BOT_TOKEN", "TELEGRAM_USER_ID")
    values = {}
    path = Path(__file__).with_name(".env")
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            key, sep, value = line.partition("=")
            if not sep or key not in (*keys, updater.SETTING) or key in values:
                raise ValueError("Edit .env to match the format of .env.example.")
            values[key] = value.strip()
    args = [os.getenv(key, values.get(key, "")) for key in keys]
    app = build_app(*args, local=True) if local_api.ACTIVE.exists() else build_app(*args)
    app.bot_data["auto_update"] = updater.enabled(
        os.getenv(updater.SETTING, values.get(updater.SETTING, "on")))
    return app


def only_copy(token):
    """Prevent a second copy of the same bot. The lock is released when the process ends."""
    path = Path(tempfile.gettempdir()) / f"mediahub-{token.partition(':')[0]}.lock"
    file = acquire(path)
    if file is None:
        raise SystemExit("The bot is already running. A second copy was not started.")
    return file


def main():
    # HTTP request URLs and error details may contain the token.
    logging.disable(logging.CRITICAL)
    # After an update: count this start, and restore the previous version if the new one keeps failing.
    updater.starting()
    try:
        app = configured_app()
    except (OSError, UnicodeError):
        raise SystemExit("The .env file could not be read.") from None
    except ValueError as error:
        raise SystemExit(str(error)) from None
    lock = only_copy(app.bot.token)
    updater.started()  # The new code loaded and the settings were read.
    clean_leftovers()
    try:
        with local_api.server() if app.bot_data.get("local_api") else nullcontext() as child:
            if child is not None:
                app.bot_data["server"] = child
            app.run_polling(allowed_updates=["message", "callback_query"])
    except Exception:
        raise SystemExit("The bot stopped. Check the local settings and the network connection.") from None
    finally:
        lock.close()
    if app.bot_data.get("restart"):
        raise SystemExit(75)  # The background service restarts only after a non-zero exit.


if __name__ == "__main__":
    main()
