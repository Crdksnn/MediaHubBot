"""Start the bot at Windows sign-in and reopen it after a crash. No administrator rights needed.

Usage: .venv\\Scripts\\python.exe scripts\\windows_service.py install | remove | status
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from locks import acquire

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "MediaHubBot"
LOCK = ROOT / ".service.lock"
STOP = ROOT / ".service.stop"
LOG = ROOT / "bot.log"
RESTART = 75


def wait(seconds, sleep=time.sleep):
    """Return False if a stop was requested."""
    for _ in range(int(seconds)):
        if STOP.exists():
            return False
        sleep(1)
    return not STOP.exists()


def supervise(command, sleep=time.sleep):
    """Run the bot. Ends after a clean exit and restarts it 30 seconds after an error."""
    lock = acquire(LOCK)
    if lock is None:
        return
    STOP.unlink(missing_ok=True)
    env = dict(os.environ, MEDIAHUB_SERVICE="1", PYTHONUTF8="1", PYTHONUNBUFFERED="1")
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    try:
        while True:
            with open(LOG, "w", encoding="utf-8") as log:
                bot = subprocess.Popen(command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                       stdout=log, stderr=log, **flags)
                while bot.poll() is None:
                    if STOP.exists():
                        bot.terminate()
                        bot.wait()
                        return
                    sleep(1)
            if bot.returncode == 0 or not wait(1 if bot.returncode == RESTART else 30, sleep):
                return
    finally:
        STOP.unlink(missing_ok=True)
        lock.close()


def running():
    lock = acquire(LOCK)
    if lock is None:
        return True
    lock.close()
    return False


def stop_service():
    if not running():
        return
    STOP.touch()
    for _ in range(30):
        time.sleep(1)
        if not running():
            return
    raise SystemExit("The bot did not stop. Try again shortly.")


def install():
    import winreg

    if not (ROOT / ".env").exists():
        raise SystemExit(".env is missing. Pair first with pair.py.")
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise SystemExit("FFmpeg not found. Open a new PowerShell window after installing it.")
    stop_service()
    command = [str(ROOT / ".venv/Scripts/pythonw.exe"), str(Path(__file__).resolve()), "run"]
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, subprocess.list2cmdline(command))
    subprocess.Popen(command, cwd=ROOT, close_fds=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    for _ in range(10):
        time.sleep(1)
        if running():
            print("Autostart installed. The bot is running in the background. You can close this window.")
            return
    raise SystemExit("The bot did not start in the background. See bot.log for details.")


def remove():
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, NAME)
    except FileNotFoundError:
        pass
    stop_service()
    print("The bot was stopped and autostart was removed.")


def status():
    print("Running." if running() else "Not running in the background.")


if __name__ == "__main__":
    commands = {"install": install, "remove": remove, "status": status,
                "run": lambda: supervise([str(ROOT / ".venv/Scripts/python.exe"), str(ROOT / "bot.py")])}
    if os.name != "nt":
        raise SystemExit("This tool is for Windows only.")
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        raise SystemExit(__doc__)
    commands[sys.argv[1]]()
