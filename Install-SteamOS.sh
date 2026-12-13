#!/bin/bash
# NFS Underground GlobalVR - one-run SteamOS / Linux install (ROG Ally X, Steam Deck, ...).
# Put the two disc .iso files in this folder, then in Desktop Mode run:  bash Install-SteamOS.sh
# Options are passed on, e.g.   bash Install-SteamOS.sh --width 1280 --height 800
#                               bash Install-SteamOS.sh --shortcut-only
cd "$(dirname "$(readlink -f "$0")")" || exit 1
if [ ! -t 1 ] && command -v konsole >/dev/null; then
    exec konsole --hold -e bash "$(pwd)/Install-SteamOS.sh" "$@"
fi
export PYTHONDONTWRITEBYTECODE=1
python3 addon/SteamOS/steamos_setup.py "$@" 2>&1 | tee "install-log.txt"
echo
echo "A copy of this output was saved to: $(pwd)/install-log.txt"
