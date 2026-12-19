# MediaHub Bot · Windows setup

**First time?** Use steps 1–5. Already paired? Go to [Update](#update). Keep your computer awake and online while using the bot from your phone.

Download **MediaHubBot-Windows.zip** from the [latest release](https://github.com/Crdksnn/MediaHubBot/releases/latest). Use the ZIP under Assets. The VERSION file shows the version you downloaded.

You need Windows 10 or 11.

1. Open the official **@BotFather** chat in Telegram and send `/newbot`. Choose a name and a username that ends with `bot`. The token you receive is the key to your bot. Do not share it.
2. Open **PowerShell** from the Start menu (not as administrator) and install Python and FFmpeg:

   ```powershell
   winget install --id Python.Python.3.12 -e --source winget
   winget install --id Gyan.FFmpeg -e --source winget
   ```

3. Save `MediaHubBot-Windows.zip` to Downloads.
4. Close PowerShell and **open it again**, then run these lines one by one:

   ```powershell
   Expand-Archive ~\Downloads\MediaHubBot-Windows.zip -DestinationPath ~ -Force
   cd ~\MediaHubBot
   py -3.12 -m venv .venv
   .venv\Scripts\python.exe -m pip install -r requirements.txt
   .venv\Scripts\python.exe pair.py
   ```

   Paste the token by right-clicking in the window. Nothing appears on screen, which is normal. Check the displayed bot username, type `yes` and press Enter. Within 5 minutes, send the full `/pair …` line to your own bot. From then on the bot recognizes only your account.
5. Start the bot in the background. It will also start each time you sign in:

   ```powershell
   .venv\Scripts\python.exe scripts\windows_service.py install
   ```

## Send your first video

1. In Telegram, open **your new bot** and send `/status`. If it is asleep, send `/restart`. If pairing expired, repeat the pairing step using a fresh code. Never share your token or pairing code.
2. Send one public YouTube, Instagram or X video link you have permission to download. Choose **Download** with the resolution you want within 10 minutes. Try a short video first. The default limit is 45 MB per file.
3. For long downloads, the message refreshes about every 5 seconds. YouTube audio and video download together. The percentage and ETA depend on known sizes. The estimate covers downloading only. **Sending to Telegram** shows a moving indicator, file size and elapsed upload time. The moving blocks indicate activity, not a measured upload percentage.
4. Wait for **✅ Video sent.** Open the separate video reply. The player inside your original link is only a preview. Save the reply using Telegram’s video menu.

Use `/cancel` to stop a job, `/stop` to sleep and `/restart` to wake the bot. It handles one job at a time. If a link fails, try a lower quality or another public single-video post. Keep the hidden `.env` file private. If your token leaks, revoke it in @BotFather.

## Update

From version 1.8 on, the bot updates itself once a day while the background service runs, and tells you in Telegram before and after. To be told only, add `MEDIAHUB_AUTO_UPDATE=off` to `.env`. To update by hand, or to move to 1.8 from an older version, save the new ZIP to Downloads and run these lines. Your settings are kept:

```powershell
cd ~\MediaHubBot
.venv\Scripts\python.exe scripts\windows_service.py remove
Expand-Archive ~\Downloads\MediaHubBot-Windows.zip -DestinationPath ~ -Force
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe scripts\windows_service.py install
```

## Stop or remove

```powershell
cd ~\MediaHubBot
.venv\Scripts\python.exe scripts\windows_service.py status    # is it running?
.venv\Scripts\python.exe scripts\windows_service.py remove    # stop it and remove autostart
```

To uninstall completely, delete the `MediaHubBot` folder after running `remove`.

## Instagram posts with several items

If a post has more than one video, the bot shows a button for each video, such as **🎬 Item 2 · 720 × 1280**. Tap one to get its quality menu. Photos in the post are skipped. Links shared from the Instagram app don't include the item you had open. In a web browser on instagram.com, the address changes to `…?img_index=3` when you move through the post. Copy that address to go straight to that item.

## Optional: Instagram stories

Instagram shows stories only to signed-in accounts. To download them, link **your own** Instagram account on the computer that runs the bot. This is off until you link it.

**Read this first.** Instagram's terms do not allow automated collection without its permission, so Instagram may warn or temporarily restrict your account. The saved session key gives full access to your account until that session is logged out. It is kept in a private `.instagram_session` file in the bot folder and is sent only to `www.instagram.com`. It is never added to Git or the release ZIPs. Turn on two-factor authentication in Instagram before you start.

1. On the computer, open a **private window** in Chrome or Edge, go to `https://www.instagram.com` and sign in to your own account.
2. Open the developer tools with F12. Go to **Application → Storage → Cookies → https://www.instagram.com**.
3. Select the `sessionid` row, double-click its **Value** and copy it.
4. Close the private window without logging out. Logging out would end the session the bot uses.
5. Run these lines and paste the value when asked. Nothing appears on screen, which is normal.

   ```powershell
   cd ~\MediaHubBot
   .venv\Scripts\python.exe instagram_session.py
   ```

6. Send a link to a **video** story to your bot and pick a quality. `/instagram` shows whether an account is linked.

**Never paste the session key into Telegram, a website or a message.** If it leaks, log the session out in Instagram.

To unlink, send `/instagram_off` to the bot or run the same command with `remove` at the end. Then log the session out in Instagram under **Accounts Center → Password and security → Where you're logged in**.

Limits: only video stories that your own account can see. Photo stories and highlights are not supported. Stories disappear after 24 hours. When an account is linked, the bot also uses it for a post, but only when Instagram shows no video to logged-out visitors.

You can link a separate Instagram account made for the bot instead of your main one. The bot then sees only what that account can see: public accounts, plus private accounts it follows.

If a story fails, run this and check the last line. `200 status=ok, items=1` means Instagram returned the story. The output never shows the session key.

```powershell
cd ~\MediaHubBot
.venv\Scripts\python.exe scripts\story_check.py "STORY_LINK"
```
