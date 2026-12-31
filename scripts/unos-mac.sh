#!/bin/sh
# SPDX-License-Identifier: MIT

# Truncation guard. A partial download must not run any part of setup.
if true; then
    set -eu
    fail() { echo "$1" >&2; exit 1; }
    VERSION='@VERSION@'
    SHA256='@SHA256@'
    UNOS_SETUP_BASE=${UNOS_SETUP_BASE:-https://unos.dev/mac-setup}

    echo "UNOS Setup for Mac"
    echo "Based on the Asahi Linux installer. Not made or supported by the Asahi Linux project."
    [ "$(uname -s)" = Darwin ] || fail "Run setup on a Mac with macOS 13.5 or later."
    if [ "$(uname -m)" != arm64 ] && [ "$(sysctl -n hw.optional.arm64 2>/dev/null || :)" != 1 ] &&
       [ "$(sysctl -n sysctl.proc_translated 2>/dev/null || :)" != 1 ]; then
        fail "Setup needs a Mac with Apple silicon (M1, M2 or M3)."
    fi
    chip=$(sysctl -n machdep.cpu.brand_string 2>/dev/null || :)
    case "$chip" in
        "Apple M"[123]|"Apple M"[123]" Pro"|"Apple M"[123]" Max"|"Apple M"[123]" Ultra") ;;
        *) fail "This Mac is not supported yet. Setup supports M1, M2 and M3 Macs. M4, M5 and newer Macs are not supported." ;;
    esac
    os=$(sw_vers -productVersion)
    major=${os%%.*}
    minor=${os#*.}
    minor=${minor%%.*}
    case "$os" in *[!0-9.]*|.*|*..*|*.) fail "Could not read the macOS version." ;; esac
    [ "$os" != "$major" ] && { [ "$major" -gt 13 ] ||
        { [ "$major" -eq 13 ] && [ "$minor" -ge 5 ]; }; } ||
        fail "Please update to macOS 13.5 or later."

    case "$VERSION" in ''|*[!a-zA-Z0-9._+-]*) fail "This setup script has no release version." ;; esac
    case "$SHA256" in *[!a-f0-9]*) fail "This setup script has no release checksum." ;; esac
    [ "${#SHA256}" -eq 64 ] || fail "The release checksum is incomplete."
    case "$UNOS_SETUP_BASE" in https://?*) ;; *) fail "Setup requires HTTPS." ;; esac

    umask 077
    work=$(mktemp -d "${TMPDIR:-/tmp}/unos-setup.XXXXXXXX")
    archive="$work/package.tar.gz"
    if [ -n "${UNOS_SETUP_PACKAGE:-}" ]; then
        cp "$UNOS_SETUP_PACKAGE" "$archive"
    else
        curl -q -fsSL --proto '=https' --proto-redir '=https' -o "$archive" "$UNOS_SETUP_BASE/installer-$VERSION.tar.gz"
    fi
    result=$(shasum -a 256 "$archive")
    [ "${result%% *}" = "$SHA256" ] || fail "The download did not pass its safety check. Setup stopped."
    cd "$work"
    tar -xzf package.tar.gz
    echo "Setup adds about 3 GB of startup files so you can run UNOS from USB. Later it can also put UNOS on this Mac."
    echo "Back up your Mac first. Your partitions and startup settings stay as they are until you confirm."
    echo "Enter your Mac password if asked."
    exec caffeinate -dis sudo /usr/bin/env "UNOS_DRY_RUN=${UNOS_DRY_RUN:-0}" ./install.sh "$@"
fi
