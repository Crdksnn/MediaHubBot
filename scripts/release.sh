#!/bin/bash
# Run by GitHub Actions. Publishes the version in VERSION unless it already exists.
set -euo pipefail
cd "$(dirname "$0")/.."
version="$(tr -d '[:space:]' < VERSION)"
[[ "$version" =~ ^[0-9]+(\.[0-9]+){1,2}$ ]] || { echo "Invalid VERSION."; exit 1; }
tag="v$version"
published="$(gh release list --limit 1000 --json tagName --jq '.[].tagName')"
if grep -qxF "$tag" <<< "$published"; then
  echo "$tag is already published."
  exit 0
fi
python3 scripts/package.py
# The bot's automatic update checks every download against this list.
(cd dist && sha256sum MediaHubBot-*.zip > SHA256SUMS)
gh release create "$tag" dist/*.zip dist/SHA256SUMS --target "$GITHUB_SHA" --title "MediaHub Bot $tag" \
  --notes "Download MediaHubBot-Windows.zip for Windows or MediaHubBot-Mac.zip for Mac. The setup steps are in INSTALL.md inside the ZIP."
