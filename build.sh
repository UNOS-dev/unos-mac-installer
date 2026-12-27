#!/bin/sh
# SPDX-License-Identifier: MIT

set -e

cd "$(dirname "$0")"

PYTHON_VER=3.13.17
PYTHON_PKG=python-$PYTHON_VER-macos11.pkg
PYTHON_URI="https://www.python.org/ftp/python/$PYTHON_VER/$PYTHON_PKG"

LIBFFI_VER=3.5.2
LIBFFI_BASE_URI="https://ghcr.io/v2/homebrew/core/libffi/blobs"
LIBFFI_SHA=564ce412bbf20deb184e488fe9b1cbf94b5c770965e48567c829a5f580141a95
LIBFFI_PKG="libffi-$LIBFFI_VER-macos.tar.gz"

PYCRYPTO_URI="https://files.pythonhosted.org/packages/e5/56/d194340cc4a57535e82e1bee9e89667ac4b7c13b5d3f59686deae3094dd5/cryptography-50.0.2-cp311-abi3-macosx_11_0_arm64.whl"
PYCRYPTO_PKG="cryptography-50.0.2-cp311-abi3-macosx_11_0_arm64.whl"

TYPING_EXTS_URI="https://files.pythonhosted.org/packages/49/d3/b8441a820a491ddfc024b0b0cf0393375b75ea13866d9c66727e54c2fc80/typing_extensions-4.16.0-py3-none-any.whl"
TYPING_EXTS_PKG="typing_extensions-4.16.0-py3-none-any.whl"

CFFI_URI="https://files.pythonhosted.org/packages/4a/d2/a6c0296814556c68ee32009d9c2ad4f85f2707cdecfd7727951ec228005d/cffi-2.0.0-cp313-cp313-macosx_11_0_arm64.whl"
CFFI_PKG="cffi-2.0.0-cp313-cp313-macosx_11_0_arm64.whl"

PYCPARSER_URI="https://files.pythonhosted.org/packages/a0/e3/59cd50310fc9b59512193629e1984c1f95e5c8ae6e5d8c69532ccc65a7fe/pycparser-2.23-py3-none-any.whl"
PYCPARSER_PKG="pycparser-2.23-py3-none-any.whl"

CERTIFI_PKG=certifi-2026.11.20-py3-none-any.whl
CERTIFI_URI="https://files.pythonhosted.org/packages/6d/39/5eec3296860b94ac20bb8ed807725b88f6adfab3f343df592afd975f5f86/$CERTIFI_PKG"

M1N1="$PWD/m1n1"
ARTWORK="$PWD/artwork"
AFW="$PWD/asahi_firmware"
SRC="$PWD/src"
DL="$PWD/dl"
PACKAGE="$PWD/package"
RELEASES="$PWD/releases"
RELEASES_DEV="$PWD/releases-dev"

rm -rf "$PACKAGE"

mkdir -p "$DL" "$PACKAGE" "$RELEASES" "$RELEASES_DEV"
mkdir -p "$PACKAGE/bin"

echo "Determining version..."

if [ -z "$VER" ] && [ -e .git ]; then
    VER=$(git describe --always --dirty --tags)
fi

if [ -z "$VER" ]; then
    if [ -e version.tag ]; then
        VER="$(cat version.tag)"
    else
        echo "Could not determine version!"
        exit 1
    fi
fi

echo "Version: $VER"

echo "Downloading installer components..."

cd "$DL"

fetch() {
    file=$1 url=$2 digest=$3
    shift 3
    if [ ! -e "$file" ]; then
        curl -fsSL "$@" -o "$file.part" "$url"
        mv "$file.part" "$file"
    fi
    python3 - "$file" "$digest" <<'PYTHON'
import hashlib, pathlib, sys
if hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest() != sys.argv[2]:
    sys.exit("SHA-256 mismatch for " + sys.argv[1])
PYTHON
}

fetch "$PYTHON_PKG" "$PYTHON_URI" 3053592af66128269efab37fe7851a4894920b27c442aeec99ce4d34d17c07e3
fetch "$LIBFFI_PKG" "$LIBFFI_BASE_URI/sha256:$LIBFFI_SHA" "$LIBFFI_SHA" -H 'Authorization: Bearer QQ=='
fetch "$PYCRYPTO_PKG" "$PYCRYPTO_URI" fa8f5efb344d6908a1ce62f4a24e2e5780f825d6f53f5f50ec5ffacac72936cb
fetch "$TYPING_EXTS_PKG" "$TYPING_EXTS_URI" 481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8
fetch "$CFFI_PKG" "$CFFI_URI" 45d5e886156860dc35862657e1494b9bae8dfa63bf56796f2fb56e1679fc0bca
fetch "$PYCPARSER_PKG" "$PYCPARSER_URI" e5c6e8d3fbad53479cab09ac03729e0a9faf2bee3db8208a550daf5af81a5934
fetch "$CERTIFI_PKG" "$CERTIFI_URI" 7422df25243767b9877031a2248cb14d09ddac9beee846f4cef3d5c9191d488f

if [ -r "$M1N1_STAGE1" ]; then
    echo "Using '$M1N1_STAGE1' as m1n1 stage1"
elif [ -n "$UNOS_BOOT" ] || [ ! -r "$M1N1/Makefile" ]; then
    echo "m1n1 missing, did you forget to update the submodules?"
    exit 1
else
    echo "Building m1n1..."

    # Do it twice in case of build system shenanigans with versions
    make -C "$M1N1" RELEASE=1 CHAINLOADING=1 -j4
    make -C "$M1N1" RELEASE=1 CHAINLOADING=1 -j4

    M1N1_STAGE1="$M1N1/build/m1n1.bin"
fi

echo "Copying files..."

cp -RP "$SRC"/* "$PACKAGE/"
rm "$PACKAGE/asahi_firmware"
cp -r "$AFW" "$PACKAGE/"
if [ -r "$LOGO" ]; then
    cp "$LOGO" "$PACKAGE/logo.icns"
elif [ -n "$UNOS_BOOT" ] || [ ! -r "$ARTWORK/logos/icns/AsahiLinux_logomark.icns" ]; then
    echo "artwork missing, did you forget to update the submodules?"
    exit 1
else
    cp "$ARTWORK/logos/icns/AsahiLinux_logomark.icns" "$PACKAGE/logo.icns"
fi
mkdir -p "$PACKAGE/boot"
cp "$M1N1_STAGE1" "$PACKAGE/boot/m1n1.bin"

echo "Extracting libffi..."

cd "$PACKAGE"
tar xf "$DL/$LIBFFI_PKG"

echo "Extracting Python framework..."

mkdir -p "$PACKAGE/Frameworks/Python.framework"

# Some libarchive versions misread XAR paths. The inner gzip/cpio
# archive works directly with bsdtar, including on macOS.
payload=Python_Framework.pkg/Payload
if command -v xar >/dev/null; then
    xar -xf "$DL/$PYTHON_PKG" "$payload"
elif bsdtar -tf "$DL/$PYTHON_PKG" "$payload" >/dev/null 2>&1; then
    bsdtar -xf "$DL/$PYTHON_PKG" "$payload"
else
    7z x "$DL/$PYTHON_PKG" "$payload"
fi
bsdtar -xf "$payload" -C Frameworks/Python.framework
rm "$payload"
rmdir Python_Framework.pkg

cd "$PACKAGE/Frameworks/Python.framework/Versions/Current"

echo "Moving in libffi..."

mv "$PACKAGE/libffi/$LIBFFI_VER/lib/"libffi*.dylib lib/
cp "$PACKAGE/libffi/$LIBFFI_VER/LICENSE" "$PACKAGE/LICENSE.libffi"
rm -rf "$PACKAGE/libffi"

echo "Slimming down Python..."

rm -rf include share
cd lib
rm -rf -- tdb* tk* Tk* libtk* *tcl*
cd python3.*
rm -rf test idlelib
cd lib-dynload
rm -f _test* _tkinter*
    

echo "Copying certificates..."

python3 -m zipfile -e "$DL/$CERTIFI_PKG" "$PACKAGE/certs"
cp "$PACKAGE/certs/certifi/cacert.pem" "$PACKAGE/Frameworks/Python.framework/Versions/Current/etc/openssl/cert.pem"
cp "$PACKAGE"/certs/certifi-*.dist-info/licenses/LICENSE "$PACKAGE/LICENSE.certifi"
rm -rf "$PACKAGE/certs"

echo "Packaging installer..."

cd "$PACKAGE"

for p in "$PYCRYPTO_PKG" "$TYPING_EXTS_PKG" "$CFFI_PKG" "$PYCPARSER_PKG"; do
    cp "$DL/$p" .
done

echo "$VER" > version.tag

PKGFILE="$RELEASES/installer-$VER.tar.gz"
LATEST="$RELEASES/latest"

if [ -n "$UNOS_BOOT" ]; then
    python3 "$SRC/../unos/boot/package.py" "$UNOS_BOOT" "$PKGFILE"
else
    tar czf "$PKGFILE" .
fi
echo "$VER" > "$LATEST"

echo
echo "Built package: $(basename "$PKGFILE")"
