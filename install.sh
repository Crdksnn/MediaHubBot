#!/bin/bash
# MediaHub Bot setup. Safe to run again. An existing .env is kept.
set -e
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

ask() {
  read -r -p "$1 (yes/no): " answer
  [ "$answer" = "yes" ]
}

if [ "$(uname -s)" != "Darwin" ]; then
  echo "This installer is for macOS only."; exit 1
fi

case "$PWD/" in
  "$HOME/Documents/"*|"$HOME/Desktop/"*|"$HOME/Downloads/"*)
    echo "This folder is inside Documents, Desktop or Downloads. macOS may block background access to it."
    echo "Move the folder to your home folder and run it from there, for example ~/MediaHubBot."; exit 1;;
esac

missing=""
command -v python3.12 >/dev/null || missing="$missing python@3.12"
{ command -v ffmpeg && command -v ffprobe; } >/dev/null || missing="$missing ffmpeg"
if [ -n "$missing" ]; then
  if ! command -v brew >/dev/null; then
    echo "Missing:$missing. Install Homebrew from https://brew.sh first, then run this command again."; exit 1
  fi
  ask "Homebrew will install:$missing. Continue?" || exit 1
  # shellcheck disable=SC2086
  brew install $missing
fi

[ -x .venv/bin/python ] || python3.12 -m venv .venv
echo "Installing Python packages."
.venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt

if [ ! -f .env ]; then
  echo "Telegram pairing. Paste the token only here and never share it."
  .venv/bin/python pair.py
  [ -f .env ] || { echo "Pairing was not completed. Run the command again."; exit 1; }
fi

if ask "Start the bot automatically when you log in to this Mac?"; then
  .venv/bin/python scripts/service.py install
else
  echo "Ready. To start the bot by hand: .venv/bin/python bot.py"
fi
