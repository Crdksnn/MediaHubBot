# MediaHub Bot · Mac setup

**First time?** Use steps 1–5. Already paired? Go to [Update](#update). Keep your computer awake and online while using the bot from your phone.

Download **MediaHubBot-Mac.zip** from the [latest release](https://github.com/Crdksnn/MediaHubBot/releases/latest). Use the ZIP under Assets. The VERSION file shows the version you downloaded.

You need [Homebrew](https://brew.sh). The installer asks before adding Python 3.12 and FFmpeg if they are missing.

1. Open the official **@BotFather** chat in Telegram and send `/newbot`. Choose a name and a username that ends with `bot`. The token you receive is the key to your bot. Do not share it.
2. Download `MediaHubBot-Mac.zip`. Double-click it if it did not unpack by itself in Downloads. Then paste this into Terminal:

   ```sh
   cp -R ~/Downloads/MediaHubBot/. ~/MediaHubBot/ && bash ~/MediaHubBot/install.sh
   ```

3. Paste the token when asked. Nothing appears on screen, which is normal.
4. Check the displayed bot username, type `yes` and press Enter. Within 5 minutes, send the full `/pair …` line shown in Terminal to your own bot. From then on the bot recognizes only your account.
5. Answer `yes` to the autostart question. The bot runs in the background and starts each time you log in.

Do not move the folder into Documents, Desktop or Downloads. macOS may block background access there.

## Send your first video

1. In Telegram, open **your new bot** and send `/status`. If it is asleep, send `/restart`. If pairing expired, repeat the pairing step using a fresh code. Never share your token or pairing code.
2. Send one public YouTube, Instagram or X video link you have permission to download. Choose **Download** with the resolution you want within 10 minutes. Try a short video first. The default limit is 45 MB per file.
3. For long downloads, the message refreshes about every 5 seconds. YouTube audio and video download together. The percentage and ETA depend on known sizes. The estimate covers downloading only. **Sending to Telegram** shows a moving indicator, file size and elapsed upload time. The moving blocks indicate activity, not a measured upload percentage.
4. Wait for **✅ Video sent.** Open the separate video reply. The player inside your original link is only a preview. Save the reply using Telegram’s video menu.

Use `/cancel` to stop a job, `/stop` to sleep and `/restart` to wake the bot. It handles one job at a time. If a link fails, try a lower quality or another public single-video post. Keep the hidden `.env` file private. If your token leaks, revoke it in @BotFather.

## Update

From version 1.8 on, the bot updates itself once a day while the background service runs, and tells you in Telegram before and after. To be told only, add `MEDIAHUB_AUTO_UPDATE=off` to `.env`. To update by hand, or to move to 1.8 from an older version:

Wait for the current job to finish. Move the previous extracted folder out of Downloads, unpack the new ZIP there and repeat step 2. Keep the installed `~/MediaHubBot` folder. Choose `yes` for automatic startup to restart the background bot.

## Stop or remove

```sh
cd ~/MediaHubBot
.venv/bin/python scripts/service.py status    # is it running?
.venv/bin/python scripts/service.py remove    # stop it and remove autostart
```

To uninstall completely, delete the `MediaHubBot` folder after running `remove`.

## Instagram posts with several items

If a post has more than one video, the bot shows a button for each video, such as **🎬 Item 2 · 720 × 1280**. Tap one to get its quality menu. Photos in the post are skipped. Links shared from the Instagram app don't include the item you had open. In a web browser on instagram.com, the address changes to `…?img_index=3` when you move through the post. Copy that address to go straight to that item.

## Optional: Instagram stories

Instagram shows stories only to signed-in accounts. To download them, link **your own** Instagram account on the computer that runs the bot. This is off until you link it.

**Read this first.** Instagram's terms do not allow automated collection without its permission, so Instagram may warn or temporarily restrict your account. The saved session key gives full access to your account until that session is logged out. It is kept in a private `.instagram_session` file in the bot folder and is sent only to `www.instagram.com`. It is never added to Git or the release ZIPs. Turn on two-factor authentication in Instagram before you start.

1. On the computer, open a **private window** in Chrome or Edge, go to `https://www.instagram.com` and sign in to your own account.
2. Open the developer tools with Cmd+Option+I. Go to **Application → Storage → Cookies → https://www.instagram.com**.
3. Select the `sessionid` row, double-click its **Value** and copy it.
4. Close the private window without logging out. Logging out would end the session the bot uses.
5. Run these lines and paste the value when asked. Nothing appears on screen, which is normal.

   ```sh
   cd ~/MediaHubBot
   .venv/bin/python instagram_session.py
   ```

6. Send a link to a **video** story to your bot and pick a quality. `/instagram` shows whether an account is linked.

**Never paste the session key into Telegram, a website or a message.** If it leaks, log the session out in Instagram.

To unlink, send `/instagram_off` to the bot or run the same command with `remove` at the end. Then log the session out in Instagram under **Accounts Center → Password and security → Where you're logged in**.

Limits: only video stories that your own account can see. Photo stories and highlights are not supported. Stories disappear after 24 hours. When an account is linked, the bot also uses it for a post, but only when Instagram shows no video to logged-out visitors.

You can link a separate Instagram account made for the bot instead of your main one. The bot then sees only what that account can see: public accounts, plus private accounts it follows.

If a story fails, run this and check the last line. `200 status=ok, items=1` means Instagram returned the story. The output never shows the session key.

```sh
cd ~/MediaHubBot
.venv/bin/python scripts/story_check.py "STORY_LINK"
```

## Optional local Telegram Bot API on macOS

The standard configuration still uses Telegram's hosted API and a 45 MB limit. Local mode raises the bot's combined file budget to 2,000,000,000 bytes. Allow several GB of free storage for temporary copies. Network speed, timeouts, available formats and site restrictions still apply.

1. Keep the standard Mac autostart setup. Build the [official server](https://github.com/tdlib/telegram-bot-api#installation) for your Mac. The release ZIP contains the Python integration only. Under the bot folder create a private directory with `mkdir -m 700 .local-api` and install the executable as `.local-api/telegram-bot-api` with mode 700.
2. Obtain your own application ID and hash from [Telegram](https://my.telegram.org) under **API development tools**. These credentials are separate from the BotFather token.
3. Wait until no job is active. Send `/stop` to the bot and wait for the sleep message. Run the following in Terminal.

    ```sh
    cd ~/MediaHubBot
    .venv/bin/python local_api.py
    ```

4. Enter the ID and hash in the hidden prompts and type `evet` to confirm. The script checks the listener on 127.0.0.1 port 18081 before requesting [logOut](https://core.telegram.org/bots/api#logout). The hosted API may be unavailable for 10 minutes. A listening socket does not validate the credentials. If Telegram refuses the logout the previous mode stays selected.
5. After restart send `/restart`, then `/status`. Look for `Local API · 2000 MB`. Test a small authorized clip first, then one over 45 MB. To return to hosted mode after at least 10 minutes, pause the bot and run the same command again. Never run two instances with the same token.

Credentials and Telegram server state are kept under `.local-api/` in the project. They are private, unencrypted and excluded from version control and release packages. Never share or publish the folder. The server starts and stops with the existing bot. It only listens on loopback. Do not expose its port. If a startup fails, check credentials, available disk space, port conflicts and the Mac service status before retrying.


### Build the server for a first-time local setup

Skip this section if local mode is already working. For step 1 above, use Homebrew, Git and the Apple command line tools. Run each line in Terminal. Stop on any error. The final command should report Bot API 10.5. Continue with step 2 above.

```sh
cd ~/MediaHubBot
brew install cmake gperf openssl@3
mkdir -p -m 700 .local-api
git clone https://github.com/tdlib/telegram-bot-api.git .local-api/source
git -C .local-api/source checkout 5df614c91dab8662cfbb24a501ec89949fdcfebb
git -C .local-api/source submodule update --init --recursive
cmake -S .local-api/source -B .local-api/build -DCMAKE_BUILD_TYPE=Release -DOPENSSL_ROOT_DIR="$(brew --prefix openssl@3)"
cmake --build .local-api/build --target telegram-bot-api -j 4
install -m 700 .local-api/build/telegram-bot-api .local-api/telegram-bot-api
.local-api/telegram-bot-api --version
```
