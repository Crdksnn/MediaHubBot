"""Optional link to your own Instagram account, used only for stories.

The session key gives full access to the account until it is logged out, so it is kept in a
file that only your user can read. It is never sent anywhere except www.instagram.com.
Usage: python instagram_session.py         link or replace the account
       python instagram_session.py remove  unlink it
"""
import getpass
import html
import os
from pathlib import Path
import re
import sys
import warnings

PATH = Path(__file__).with_name(".instagram_session")
# sessionid looks like "<user number>%3A<letters>%3A<number>%3A<letters>".
VALID = re.compile(r"[1-9][0-9]{2,19}(?:%3A|:)[A-Za-z0-9_.%:-]{10,400}")
NOT_LINKED = ("Instagram stories need your own Instagram account. On the computer that runs the bot, "
              "run instagram_session.py in the bot folder. The setup guide explains each step.")
SIGNED_OUT = ("Instagram did not accept the linked session. It may have expired or been logged out. "
              "Link the account again with instagram_session.py.")
GUIDE = "https://github.com/Crdksnn/MediaHubBot/blob/main/docs/{}.md#{}"


def guides():
    """Links to the story section of this computer's setup guide, in English and Turkish."""
    system = "windows" if os.name == "nt" else "mac"
    return (GUIDE.format(system, "optional-instagram-stories"),
            GUIDE.format(system + "-tr", "instagram-storyleri-iste%C4%9Fe-ba%C4%9Fl%C4%B1"))


def link_steps():
    """Telegram message, as HTML, that explains how to link the account on this computer."""
    if os.name == "nt":
        tools, command = "F12", "cd ~\\MediaHubBot\n.venv\\Scripts\\python.exe instagram_session.py"
        shell = "PowerShell"
    else:
        tools, command = "Cmd+Option+I", "cd ~/MediaHubBot\n.venv/bin/python instagram_session.py"
        shell = "Terminal"
    return (
        "🔒 <b>Link your Instagram account to download stories</b>\n"
        "Instagram shows stories only to signed-in accounts. Do this once on the computer that runs the bot:\n\n"
        "1. Open a private window in Chrome or Edge, go to instagram.com and sign in to your own account.\n"
        f"2. Press {tools}, then open Application → Cookies → https://www.instagram.com.\n"
        "3. Copy the value of <code>sessionid</code>. Close the window without logging out.\n"
        f"4. Run this in {shell} and paste the value when asked:\n"
        f"<pre>{html.escape(command)}</pre>\n"
        "5. Tap <b>I linked it, try again</b> below.\n\n"
        "⚠️ Never send the value here. Instagram may warn or restrict accounts used for automated downloads. "
        "Read the risks in the guide first.")


LOG_OUT = ("To end the session completely, log it out in Instagram: Accounts Center → "
           "Password and security → Where you're logged in.")


def valid(value):
    return isinstance(value, str) and VALID.fullmatch(value) is not None


def read(path=None):
    """The saved session key, or None if there is none or it is unusable."""
    try:
        value = (path or PATH).read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return None
    return value if valid(value) else None


def save(value, path=None):
    path = path or PATH
    if not valid(value):
        raise ValueError("This does not look like an Instagram sessionid value.")
    temporary = path.with_name(path.name + ".new")
    temporary.unlink(missing_ok=True)
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as file:
        file.write(value + "\n")
    os.replace(temporary, path)


def remove(path=None):
    """Delete the saved key. Returns whether there was one."""
    try:
        (path or PATH).unlink()
    except FileNotFoundError:
        return False
    return True


def main(argv):
    if argv == ["remove"]:
        print("Instagram account unlinked." if remove() else "No Instagram account was linked.")
        print(LOG_OUT)
        return
    if argv:
        raise SystemExit(__doc__)
    if not sys.stdin.isatty():
        raise SystemExit("An interactive terminal is required.")
    print("Link your own Instagram account for stories. Read the risks in the setup guide first.")
    print("Never paste this value into Telegram, a website or a message.")
    warnings.simplefilter("error", getpass.GetPassWarning)
    value = getpass.getpass("Paste the sessionid value and press Enter (hidden): ").strip().strip('"')
    try:
        save(value)
    except ValueError as error:
        raise SystemExit(str(error)) from None
    print("Instagram account linked. Send an Instagram story link to the bot to try it.")
    print("Unlink with /instagram_off in Telegram or: python instagram_session.py remove")


if __name__ == "__main__":
    main(sys.argv[1:])
