"""Read-only development environment check; never contacts a network."""
import platform
import shutil
import sys
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    print(f"Operating system: {platform.system()} {platform.release()}")
    print(f"Architecture: {platform.machine()}")
    print(f"Python: {platform.python_version()}")
    print(f"Project: {root}")
    print(f"Virtual environment active: {sys.prefix != sys.base_prefix}")
    for tool in ("git", "brew", "ffmpeg", "ffprobe", "deno"):
        print(f"{tool}: {'available' if shutil.which(tool) else 'not found'}")
    print(f"Local .env exists: {(root / '.env').is_file()}")
    print("No secrets read. No installations or network requests performed.")
    if sys.version_info < (3, 10):
        print("Python 3.10+ required for planned dependencies; prefer 3.12.")
        return 1
    if platform.system() != "Darwin":
        print("Not macOS: target-device validation still required.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
