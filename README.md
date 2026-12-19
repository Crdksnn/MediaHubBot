<p align="center">
  <img src="docs/assets/mediahub.png" alt="MediaHub Bot for Telegram · YouTube, Instagram and X" width="100%">
</p>

<p align="center">
  <strong>Send a link. Pick a quality. Get an MP4 in your Telegram chat.</strong><br>
  Run your own bot on a Mac or Windows PC and use it from your phone or computer.
</p>

<p align="center">
  <a href="https://github.com/Crdksnn/MediaHubBot/releases/latest/download/MediaHubBot-Mac.zip"><img src="docs/assets/mac.svg" width="248" alt="Download MediaHub Bot for Mac"></a>
  &nbsp;
  <a href="https://github.com/Crdksnn/MediaHubBot/releases/latest/download/MediaHubBot-Windows.zip"><img src="docs/assets/windows.svg" width="248" alt="Download MediaHub Bot for Windows"></a>
</p>

<p align="center">
  <a href="https://github.com/Crdksnn/MediaHubBot/releases/latest"><strong>Latest release</strong></a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#commands">Commands</a> ·
  <a href="#limits-and-privacy">Limits &amp; privacy</a>
</p>

## Quick start

| Choose your computer | English setup guide | Maximum file size |
| --- | --- | --- |
| **macOS** | [Set up on Mac](docs/mac.md) | 45 MB by default · [2000 MB with the optional local server](docs/mac.md#optional-local-telegram-bot-api-on-macos) |
| **Windows 10 & 11** | [Set up on Windows](docs/windows.md) | 45 MB |

1. **Create your bot.** Open [@BotFather](https://t.me/BotFather), send `/newbot` and choose a username ending in `bot`. Keep the token private.
2. **Install and pair.** Download the ZIP above. Follow `INSTALL.md`. Paste the token into the installer. Within five minutes, send the full `/pair …` line to **your new bot** in a private chat.
3. **Try a short video.** Send `/status` to check the connection. Send one public video link you have permission to download, then tap **Download** next to a resolution within ten minutes.

> [!TIP]
> Keep the host computer awake and online. Once paired, you can send links from Telegram on your phone. Only your paired account can use the bot.

## What happens in Telegram

YouTube audio and video download in parallel. The quality menu becomes a progress message that updates about every five seconds. Here’s an example.

```text
📥 Downloading · /cancel
██████░░░░  60%
Download ETA ≈ 02:30
175.5 MB / 292.5 MB · 0.78 MB/s
Quality: 1920 × 1080
```

| Stage | What to expect |
| --- | --- |
| 📥 **Downloading** | The bar shows the share of bytes downloaded. If the total size is unknown, you’ll see the amount received and the speed. |
| 🎬 **Preparing** | FFmpeg combines the streams and checks the MP4. The download estimate excludes this step and the upload. |
| 📤 **Sending to Telegram** | Moving blocks show activity. The timer shows elapsed upload time. Telegram doesn’t report an upload percentage to the bot. |
| ✅ **Video sent** | Open the bot’s separate video reply to play or save the file. The player inside your original link is a preview. |

## Commands

| Command | Action |
| --- | --- |
| `/status` | Check the current job or see if the bot is ready. |
| `/cancel` | Cancel the current job or close the quality menu. |
| `/stop` | Cancel the current job and put the bot to sleep. |
| `/restart` | Wake the bot or restart an active bot with autostart enabled. |
| `/instagram` | Show whether your own Instagram account is linked for stories. |
| `/instagram_off` | Unlink the Instagram account from this computer. |

## Limits and privacy

- **One video at a time.** Use a public post. Private accounts and live streams are unsupported, except stories your linked account can see. Instagram offers one quality. Some Reels with licensed music may be unavailable.
- **Instagram posts with several items.** The bot asks which video you want. A link copied in a web browser while an item is open (it contains `img_index`) goes straight to that item. Links shared from the Instagram app don't say which item was open.
- **Instagram stories are optional.** They need your own linked Instagram account and carry a risk of account restrictions. Read the story section of the [Mac](docs/mac.md#optional-instagram-stories) or [Windows](docs/windows.md#optional-instagram-stories) guide first. Only video stories your linked account can see are supported. A separate Instagram account for the bot works too. If linked, the account is also tried for a post that shows no video to logged-out visitors.
- **Your credentials stay on your computer.** Keep `.env` and the optional `.local-api/` folder private. If your token leaks, use `/revoke` in [@BotFather](https://t.me/BotFather).
- **Update notes in Telegram.** After an update, the bot sends you the new version number and the main changes once.
- **Your copy stays in Telegram.** The bot removes its temporary media files after sending. Respect copyright and the rules of each platform.

<details>
<summary><strong>Updating MediaHub Bot</strong></summary>

**From version 1.8 on, the bot updates itself.** Once a day it checks the [latest release](https://github.com/Crdksnn/MediaHubBot/releases/latest) on GitHub. When a newer version is out and no download is running, it fetches the ZIP from GitHub only, checks it against the release's `SHA256SUMS`, tests that the new code starts, keeps a backup and restarts. You get a Telegram message before the restart and the list of changes after it. If the new version can't start, the previous one is restored and you're told. Your `.env`, the Instagram session and `.local-api/` are never touched, and no account or paid service is used.

- Automatic install needs the background service from the setup guide. Without it, the bot only tells you that a new version is available.
- To get the message only, add `MEDIAHUB_AUTO_UPDATE=off` to `.env` and restart the bot.
- The daily check sends one request to `api.github.com`, which sees your IP address like any website visit.

**Updating to 1.8 from an older version** is a one-time manual step. Download the [latest release](https://github.com/Crdksnn/MediaHubBot/releases/latest) and follow the update instructions for [Mac](docs/mac.md#update) or [Windows](docs/windows.md#update). Your settings are kept.

</details>

<details>
<summary><strong>Development and releases</strong></summary>

Run `python -m unittest discover -s tests` with FFmpeg and OpenSSL installed. Tests use mocks and local servers. Run `python scripts/package.py` to build both ZIPs in `dist/`. If a story fails, `python scripts/story_check.py "<story link>"` shows Instagram's status code without the session key.

To publish a new version, change `VERSION` on `main`. [GitHub Actions](https://github.com/Crdksnn/MediaHubBot/actions/workflows/test.yml) publishes the release after Windows tests pass. Existing releases are kept.

</details>

## Support the project

MediaHub Bot is free and open source. If it saves you time, you can support its maintenance on [GitHub Sponsors](https://github.com/sponsors/Crdksnn) or with the **Sponsor** button at the top of this page. Bug reports and pull requests are welcome too.

## Disclaimer

MediaHub Bot is a personal tool that runs on your own computer. Use it only for content you have the right to download, such as your own videos or videos whose owner allows downloading. You are responsible for following copyright law and the terms of each platform. The authors are not affiliated with YouTube, Instagram, X or Telegram and accept no liability for how the software is used.

## License

[MIT](LICENSE)
