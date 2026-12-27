#!/bin/sh
# SPDX-License-Identifier: MIT

set -e

DISTRO="##DISTRO##"
VGID="##VGID##"

if [ "${UNOS_DRY_RUN:-0}" = 1 ]; then
    echo "Dry run. Stopping before changing startup settings."
    exit 0
fi

cd "${0%/*}"
system_dir="$(cd ../../../; pwd)"
echo "$DISTRO Setup for Mac (second step)"
echo "Based on the Asahi Linux installer. Not made or supported by the Asahi Linux project."

retry_startup() {
    echo "Press enter to shut down. Wait 25 seconds, then hold the power button"
    echo "until startup options appear. Choose UNOS."
    read -r answer
    shutdown -h now
    exit 1
}

policy=$(bputil -d -v "$VGID")
if ! printf '%s\n' "$policy" | grep -q ': Paired'; then
    echo "This copy of macOS Recovery does not match UNOS."
    echo "Press enter to choose UNOS as the startup disk again."
    read -r answer
    while ! bless --setBoot --mount "$system_dir"; do
        echo "Could not set the startup disk. Press enter to try again."
        read -r answer
    done
    retry_startup
fi

if ! printf '%s\n' "$policy" | grep -q 'one true recoveryOS'; then
    echo "To finish setup, keep the power button held down continuously as the Mac starts."
    retry_startup
fi

echo "Your Mac will ask to change security settings for UNOS only."
echo "Your macOS security settings stay the same."
echo "Use your usual macOS name and password both times."
echo "Press enter to continue."
read -r answer

while ! bputil -nc -v "$VGID"; do
    echo "Could not change UNOS security settings. Press enter to try again."
    read -r answer
done

while ! kmutil configure-boot -c boot.bin --raw --entry-point 2048 --lowest-virtual-address 0 -v "$system_dir"; do
    echo
    echo "Could not set up the UNOS startup files."
    echo "Press enter to try again."
    read -r answer
done

echo
echo "Wrapping up..."
echo

mount -u -w "$system_dir"

if [ -e "$system_dir/.IAPhysicalMedia" ]; then
    mv "$system_dir/.IAPhysicalMedia" "$system_dir/IAPhysicalMedia-disabled.plist"
fi

if [ -e "$system_dir/System/Library/CoreServices/SystemVersion-disabled.plist" ]; then
    mv -f "$system_dir/System/Library/CoreServices/SystemVersion-disabled.plist" \
        "$system_dir/System/Library/CoreServices/SystemVersion.plist"
fi

echo
echo "Plug in your UNOS stick and press enter to restart."
read -r answer

reboot
