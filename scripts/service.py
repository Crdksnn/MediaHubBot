"""launchd agent that starts the bot at Mac login. No administrator rights needed.

Usage: .venv/bin/python scripts/service.py install | remove | status
"""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import time

LABEL = "local.mediahub.bot"
ROOT = Path(__file__).resolve().parents[1]
PROTECTED = ("Documents", "Desktop", "Downloads", "Library")


def plist_path():
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def definition(root, ffmpeg, log):
    folders = dict.fromkeys([str(Path(ffmpeg).parent), "/usr/bin", "/bin", "/usr/sbin", "/sbin"])
    return {
        "Label": LABEL,
        "ProgramArguments": [str(root / ".venv/bin/python"), str(root / "bot.py")],
        "WorkingDirectory": str(root),
        # launchd does not know the Homebrew path, so it is set for FFmpeg. The token is never written here.
        "EnvironmentVariables": {"PATH": ":".join(folders), "MEDIAHUB_SERVICE": "1",
                                 "PYTHONUNBUFFERED": "1"},
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 30,
        "Umask": 0o077,
        "StandardOutPath": str(log),
        "StandardErrorPath": str(log),
    }


def blocked(root, home):
    """macOS may block background programs from files in these folders."""
    try:
        first = root.relative_to(home).parts[0]
    except (ValueError, IndexError):
        return False
    return first in PROTECTED


def launchctl(*args):
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def target():
    return f"gui/{os.getuid()}/{LABEL}"


def loaded():
    return launchctl("print", target()).returncode == 0


def unload():
    if loaded():
        launchctl("bootout", target())
        for _ in range(30):
            if not loaded():
                return
            time.sleep(1)
        raise SystemExit("The old bot process did not stop. Try again shortly.")


def install():
    if blocked(ROOT, Path.home()):
        raise SystemExit("This folder is inside Documents, Desktop or Downloads. macOS may block background "
                         "access to it. Move the project to your home folder, for example ~/MediaHubBot.")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not shutil.which("ffprobe"):
        raise SystemExit("FFmpeg not found.")
    for name in (".env", ".venv/bin/python"):
        if not (ROOT / name).exists():
            raise SystemExit(f"{name} is missing. Run install.sh first.")
    unload()
    path = plist_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    log = Path.home() / "Library" / "Logs" / "MediaHubBot.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(plistlib.dumps(definition(ROOT, ffmpeg, log)))
    result = launchctl("bootstrap", f"gui/{os.getuid()}", str(path))
    if result.returncode:
        path.unlink()
        raise SystemExit("Autostart could not be installed: " + result.stderr.strip())
    print("Autostart installed. The bot is running in the background. You can close the terminal.")


def remove():
    unload()
    plist_path().unlink(missing_ok=True)
    print("The bot was stopped and autostart was removed.")


def status():
    text = launchctl("print", target())
    if text.returncode:
        print("Autostart is not installed.")
    else:
        print("Running." if "state = running" in text.stdout else
              "Installed but not running right now. Details: ~/Library/Logs/MediaHubBot.log")


if __name__ == "__main__":
    commands = {"install": install, "remove": remove, "status": status}
    if sys.platform != "darwin":
        raise SystemExit("This tool is for macOS only.")
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        raise SystemExit(__doc__)
    commands[sys.argv[1]]()
