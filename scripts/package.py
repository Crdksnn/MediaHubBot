"""Build separate downloads for Windows and Mac. Usage: python scripts/package.py"""
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
# Only this list is packaged, so .env and other local files cannot slip in.
COMMON = ("VERSION", "CHANGES.md", "bot.py", "instagram_session.py", "local_api.py", "locks.py", "media.py", "pair.py", "platform_worker.py", "platforms.py",
          "social.py", "youtube_mux.py", "requirements.txt", ".env.example", "scripts/story_check.py")
SYSTEMS = {
    "Windows": {"scripts/windows_service.py": "scripts/windows_service.py",
                "docs/windows.md": "INSTALL.md", "docs/windows-tr.md": "KURULUM.md"},
    "Mac": {"scripts/service.py": "scripts/service.py", "install.sh": "install.sh",
            "docs/mac.md": "INSTALL.md", "docs/mac-tr.md": "KURULUM.md"},
}


def build(system, folder):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"MediaHubBot-{system}.zip"
    files = {**{name: name for name in COMMON}, **SYSTEMS[system]}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for source, target in files.items():
            # Keep line endings independent of the build machine. install.sh needs LF on a Mac.
            text = (ROOT / source).read_text(encoding="utf-8")
            archive.writestr("MediaHubBot/" + target, text.encode("utf-8"))
    return path


if __name__ == "__main__":
    for system in SYSTEMS:
        print(build(system, ROOT / "dist").name)
