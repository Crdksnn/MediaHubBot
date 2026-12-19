"""Automatic updates from the public GitHub releases of MediaHub Bot.

The bot checks the latest release once a day. A newer version is downloaded from GitHub only,
checked against the release's SHA256SUMS, unpacked into .update/, given its packages and a start
check in a separate process, and copied over the program files while the bot is idle. The bot then
restarts and sends the release notes. Settings (.env), the Instagram session, .venv and .local-api/
are never written. If the new version cannot start, the previous files are restored.

No account, token or AI service is used. Set MEDIAHUB_AUTO_UPDATE=off in .env to only be told
about new versions.
"""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
from urllib.parse import urlsplit
import zipfile

import httpx

ROOT = Path(__file__).resolve().parent
REPO = "Crdksnn/MediaHubBot"
PAGE = f"https://github.com/{REPO}/releases/latest"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"
ASSET = "MediaHubBot-Windows.zip" if os.name == "nt" else "MediaHubBot-Mac.zip"
SUMS = "SHA256SUMS"
# GitHub sends release files from these hosts. Anything else is refused, redirects included.
HOSTS = {"api.github.com", "github.com", "objects.githubusercontent.com",
         "release-assets.githubusercontent.com"}
SETTING = "MEDIAHUB_AUTO_UPDATE"
LIMIT = 30_000_000
# Top-level names an update never writes, whatever the download contains.
KEEP = {".env", ".instagram_session", ".instagram_session.new", ".paused", ".announced_version",
        ".venv", ".local-api", ".update", ".git", ".service.lock", ".service.stop", "bot.log"}
NAME = re.compile(r"MediaHubBot/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+){0,3}")
MODULES = ("bot", "platforms", "platform_worker", "social", "youtube_mux", "media", "local_api",
           "pair", "locks", "instagram_session", "updater")
STARTS = 3  # Failed starts of a new version before the previous one is restored.


class UpdateError(Exception):
    """A fixed, readable reason. No paths, URLs or file contents."""


def work(root=None):
    return (root or ROOT) / ".update"


def number(text):
    """(1, 7, 0) for "1.7", None for anything that is not a version."""
    if not isinstance(text, str) or not re.fullmatch(r"[0-9]{1,4}(?:\.[0-9]{1,4}){1,2}", text):
        return None
    parts = tuple(int(part) for part in text.split("."))
    return parts + (0,) * (3 - len(parts))


def installed(root=None):
    try:
        text = ((root or ROOT) / "VERSION").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return None
    return text if number(text) else None


def enabled(value):
    return str(value or "").strip().lower() not in {"off", "0", "false", "no"}


def get(client, url, limit, accept="application/octet-stream"):
    """Body of a GitHub URL. Follows at most five redirects, each to a GitHub host over HTTPS."""
    for _ in range(6):
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.hostname not in HOSTS or parts.port not in (None, 443):
            raise UpdateError("A download address outside GitHub was refused.")
        with client.stream("GET", url, headers={"Accept": accept, "User-Agent": "MediaHubBot-updater"}) as reply:
            if reply.is_redirect:
                url = reply.headers.get("location", "")
                continue
            if reply.status_code != 200:
                raise UpdateError(f"GitHub answered HTTP {reply.status_code}.")
            body = bytearray()
            for chunk in reply.iter_bytes(65536):
                body += chunk
                if len(body) > limit:
                    raise UpdateError("The download is larger than expected.")
            return bytes(body)
    raise UpdateError("GitHub redirected too many times.")


def latest(client):
    """(version, ZIP URL, checksum URL) of the latest published release."""
    try:
        data = json.loads(get(client, LATEST, 1_000_000, "application/vnd.github+json"))
        tag = data["tag_name"]
        assets = {a["name"]: a["browser_download_url"] for a in data.get("assets") or ()}
    except (ValueError, KeyError, TypeError):
        raise UpdateError("The latest release could not be read.") from None
    version = tag[1:] if isinstance(tag, str) and tag.startswith("v") else None
    if not number(version) or data.get("draft") or data.get("prerelease"):
        raise UpdateError("The latest release could not be read.")
    wanted = {name: f"{DOWNLOADS}{tag}/{name}" for name in (ASSET, SUMS)}
    if any(assets.get(name) != url for name, url in wanted.items()):
        raise UpdateError(f"The release has no checked {ASSET}.")
    return version, wanted[ASSET], wanted[SUMS]


def verify(data, sums):
    for line in sums.decode("utf-8", "replace").splitlines():
        digest, _, name = line.strip().partition(" ")
        if name.strip().lstrip("*") == ASSET:
            if hashlib.sha256(data).hexdigest() != digest.lower():
                raise UpdateError("The download does not match the release checksum.")
            return
    raise UpdateError("The release checksum list does not cover this download.")


def stage(data, version, root=None):
    """Unpack a verified ZIP into .update/<version>/ after checking every name in it."""
    target = work(root) / version
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True)
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise UpdateError("The download is not a valid ZIP file.") from None
    with archive:
        members = [m for m in archive.infolist() if not m.is_dir()]
        if len(members) > 300 or sum(m.file_size for m in members) > 50_000_000:
            raise UpdateError("The download is larger than expected.")
        for member in members:
            relative = member.filename.removeprefix("MediaHubBot/")
            if (not NAME.fullmatch(member.filename) or ".." in member.filename.split("/")
                    or stat.S_ISLNK(member.external_attr >> 16) or relative.split("/")[0] in KEEP):
                raise UpdateError("The download contains an unexpected file.")
            path = target / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(archive.read(member))
    if installed(target) != version or not (target / "bot.py").is_file():
        raise UpdateError(f"The download is not MediaHub Bot {version}.")
    return target


def child_env():
    # Never pass the bot token on, even if it was set as an environment variable.
    return {k: v for k, v in os.environ.items() if not k.upper().startswith("TELEGRAM")}


def prepare(staged, root=None, run=subprocess.run):
    """Install changed packages, then import the new code once in a separate process."""
    root = root or ROOT
    new, old = staged / "requirements.txt", root / "requirements.txt"
    try:
        # Line endings may differ (Windows), the package list may not.
        changed = (new.read_bytes().replace(b"\r\n", b"\n").strip()
                   != (old.read_bytes() if old.exists() else b"").replace(b"\r\n", b"\n").strip())
        if changed:
            result = run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                          "--quiet", "-r", str(new)], cwd=staged, env=child_env(),
                         capture_output=True, timeout=900)
            if result.returncode:
                raise UpdateError("The packages for the new version could not be installed.")
        result = run([sys.executable, "-c", "import " + ", ".join(MODULES)], cwd=staged,
                     env=dict(child_env(), PYTHONDONTWRITEBYTECODE="1"), capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        raise UpdateError("The new version could not be checked.") from None
    if result.returncode:
        raise UpdateError("The new version did not pass the start check.")


def download(version, zip_url, sums_url, root=None, client=None, run=subprocess.run):
    """Fetch, verify, unpack and check one release. Returns the staged folder."""
    own = client is None
    client = client or httpx.Client(timeout=60, follow_redirects=False)
    try:
        data = get(client, zip_url, LIMIT)
        verify(data, get(client, sums_url, 100_000))
    finally:
        if own:
            client.close()
    staged = stage(data, version, root)
    prepare(staged, root, run)
    return staged


def files(folder):
    names = sorted(p.relative_to(folder) for p in folder.rglob("*") if p.is_file())
    # VERSION goes last: a half-finished copy never claims to be the new version.
    return sorted(names, key=lambda p: p.as_posix() == "VERSION")


def replace(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".update-new")
    shutil.copy2(source, temporary)
    os.replace(temporary, target)


def apply(staged, root=None):
    """Copy the staged files over the program, keeping a backup. Restores everything on failure."""
    root = root or ROOT
    old, new = installed(root), installed(staged)
    backup = work(root) / f"backup-{old}"
    shutil.rmtree(backup, ignore_errors=True)
    names = files(staged)
    done = []
    try:
        for name in names:
            if (root / name).is_file():
                replace(root / name, backup / name)
        for name in names:
            replace(staged / name, root / name)
            done.append(name)
    except OSError:
        restore(backup, done, root)
        raise UpdateError("The program files could not be replaced. The previous version was kept.") from None
    write(work(root) / "pending.json", {"from": old, "to": new, "starts": 0,
                                        "files": [n.as_posix() for n in names]})
    shutil.rmtree(staged, ignore_errors=True)
    return new


def restore(backup, names, root):
    for name in names:
        saved = backup / name
        if saved.is_file():
            replace(saved, root / name)
        else:
            (root / name).unlink(missing_ok=True)  # A file the update added.


def read(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def starting(root=None):
    """Call first at startup. After too many failed starts of a new version, restore the old one."""
    root = root or ROOT
    pending = read(work(root) / "pending.json")
    if not isinstance(pending, dict):
        return
    pending["starts"] = int(pending.get("starts", 0)) + 1
    if pending["starts"] <= STARTS:
        write(work(root) / "pending.json", pending)
        return
    names = [Path(n) for n in pending.get("files", []) if isinstance(n, str)]
    try:
        restore(work(root) / f"backup-{pending.get('from')}", names, root)
    except OSError:
        return  # Try again at the next start.
    skipped = set(read(work(root) / "skip.json") or []) | {pending.get("to")}
    write(work(root) / "skip.json", sorted(v for v in skipped if isinstance(v, str)))
    write(work(root) / "notice.json", {"text": (
        f"⚠️ MediaHub Bot {pending.get('to')} did not start, so {pending.get('from')} was restored. "
        "This version will not be installed again automatically.")})
    (work(root) / "pending.json").unlink(missing_ok=True)


def started(root=None):
    """The new version is running. Forget the pending update."""
    (work(root) / "pending.json").unlink(missing_ok=True)


def skipped(version, root=None):
    return version in (read(work(root) / "skip.json") or [])


def skip(version, root=None):
    write(work(root) / "skip.json", sorted(set(read(work(root) / "skip.json") or []) | {version}))


def first_time(version, root=None):
    """True once per version, for the "new version available" message."""
    path = work(root) / "told.json"
    if read(path) == version:
        return False
    write(path, version)
    return True


def notice(root=None):
    """A message about an earlier update for the owner, once."""
    path = work(root) / "notice.json"
    data = read(path)
    path.unlink(missing_ok=True)
    return data.get("text") if isinstance(data, dict) and isinstance(data.get("text"), str) else None


def newer(client=None, root=None):
    """(version, ZIP URL, checksum URL) if GitHub has a newer release that was not skipped."""
    own = client is None
    client = client or httpx.Client(timeout=30, follow_redirects=False)
    try:
        found = latest(client)
    finally:
        if own:
            client.close()
    current = number(installed(root))
    if current is None or number(found[0]) <= current or skipped(found[0], root):
        return None
    return found
