#!/bin/sh
# SPDX-License-Identifier: MIT

set -e

if [ "${0%/*}" != "$0" ]; then
    cd "${0%/*}"
fi

export LC_ALL=en_US.UTF-8
export LANG=en_US.UTF-8

export DYLD_LIBRARY_PATH=$PWD/Frameworks/Python.framework/Versions/Current/lib
export DYLD_FRAMEWORK_PATH=$PWD/Frameworks
python=Frameworks/Python.framework/Versions/3.13/bin/python3.13
export SSL_CERT_FILE=$PWD/Frameworks/Python.framework/Versions/Current/etc/openssl/cert.pem
# Bootstrap does part of this, but install.sh can be run standalone
# so do it again for good measure.
export PATH="$PWD/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"


version=$(sw_vers -productVersion)
major=${version%%.*}
minor=${version#*.}
if [ "$major" -lt 13 ] || { [ "$major" -eq 13 ] && [ "${minor%%.*}" -lt 5 ]; }; then
    echo "Please update to macOS 13.5 or later."
    exit 1
fi
if [ "$(arch)" != arm64 ]; then
    if [ "$(sysctl -n hw.optional.arm64 2>/dev/null || :)" != 1 ] &&
       [ "$(sysctl -n sysctl.proc_translated 2>/dev/null || :)" != 1 ]; then
        echo "Setup needs a Mac with Apple silicon (M1, M2 or M3)."
        exit 1
    fi
    exec arch -arm64 /usr/bin/env "UNOS_DRY_RUN=${UNOS_DRY_RUN:-0}" ./install.sh "$@"
fi

export REPO_BASE=.
export PYTHONDONTWRITEBYTECODE=1
$python -m venv venv
venv/bin/pip3 install --no-index --no-cache-dir --disable-pip-version-check *.whl


exec </dev/tty >/dev/tty 2>/dev/tty
exec venv/bin/python3 main.py "$@"
