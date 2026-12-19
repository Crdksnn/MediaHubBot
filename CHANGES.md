# Changes

The bot sends the lines under the installed version to your Telegram chat once, after an update. Keep each version to five short lines.

## 1.8.1
- X posts that quote another post now work: the bot downloads the top video.
- If an X post has several videos, the first one is downloaded.
- On Windows, automatic updates no longer reinstall packages when nothing changed.

## 1.8
- MediaHub Bot now updates itself from GitHub once a day while it runs as a service.
- Every download is checked against the release checksums and tested before it is installed.
- If a new version can't start, the previous one comes back automatically.
- Add MEDIAHUB_AUTO_UPDATE=off to .env to be told about new versions only.
- The setup guides are now in English only.

## 1.7.1
- The setup guides are now in English only (INSTALL.md).
- The Instagram story message has one Setup guide button.

## 1.7
- Instagram posts with several items: the bot asks which video you want.
- A link copied in a web browser with img_index goes straight to that item.
- Photo items and missing item numbers get a clear reply.

## 1.6.2
- Instagram post links with new share tags (such as cnvx or gwpx) are accepted.
- If a post shows no video to logged-out visitors, your linked Instagram account is tried.
- Photo and multi-item posts now get a clear reply.
- The bot tells you here when a new version is installed.

## 1.6.1
- Instagram stories are fetched directly by their number.
- `scripts/story_check.py` checks a story without showing your session key.

## 1.6
- Optional Instagram story downloads through your own linked account.
- `/instagram` and `/instagram_off` commands.
