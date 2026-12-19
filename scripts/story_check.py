"""Check an Instagram story lookup without ever printing the session key.

Usage: .venv/bin/python scripts/story_check.py "<story link>"
Prints only whether a session is linked, the HTTP status code and Instagram's short status.
"""
import sys
from pathlib import Path
from urllib.parse import urlsplit

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import instagram_session  # noqa: E402
from platform_worker import CLIENT_NAME, IG_APP_ID  # noqa: E402
from platforms import route  # noqa: E402
from media import MediaError  # noqa: E402


def summary(response):
    try:
        data = response.json()
    except ValueError:
        return "not JSON"
    if not isinstance(data, dict):
        return "unexpected JSON"
    parts = [f"{k}={str(data[k])[:60]}" for k in ("status", "message") if k in data]
    if isinstance(data.get("items"), list):
        parts.append(f"items={len(data['items'])}")
    return ", ".join(parts) or "no status fields"


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    try:
        key, url = route(sys.argv[1])
    except MediaError:
        key = None
    if key != "InstagramStory":
        sys.exit("Send a story link like https://www.instagram.com/stories/<user>/<id>/")
    story = urlsplit(url).path.split("/")[3]
    session = instagram_session.read()
    print("Session linked:", "yes" if session else "no")
    if not session:
        sys.exit("Link an account first: .venv/bin/python instagram_session.py")
    headers = {"User-Agent": CLIENT_NAME, "X-IG-App-ID": IG_APP_ID, "Accept": "*/*",
               "Cookie": "sessionid=" + session}
    with httpx.Client(timeout=10, follow_redirects=False) as client:
        try:
            response = client.get(f"https://www.instagram.com/api/v1/media/{story}/info/", headers=headers)
        except httpx.HTTPError as error:
            sys.exit(f"Story info: network error ({type(error).__name__})")
    where = urlsplit(response.headers.get("location", "")).path if response.is_redirect else ""
    print("Story info:", response.status_code, where or summary(response))


if __name__ == "__main__":
    main()
