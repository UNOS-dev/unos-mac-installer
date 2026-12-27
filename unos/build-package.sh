#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
for file in scripts/unos-mac.sh unos/installer_data.json; do
    if [ ! -s "$file" ]; then
        echo "Missing $file. Add the installer program files before packaging." >&2
        exit 1
    fi
done
for token in @VERSION@ @SHA256@; do
    grep -Fq "$token" scripts/unos-mac.sh || { echo "Missing $token in scripts/unos-mac.sh" >&2; exit 1; }
done
version=${1:-}
case "$version" in
    ''|*[!a-zA-Z0-9._-]*) echo "Usage: $0 VERSION [u-boot-nodtb.bin.gz]" >&2; exit 2 ;;
esac
pkg=${ASAHI_PKG:-../upstream/pkg}
uboot=${2:-build-apple/u-boot-nodtb.bin.gz}
boot=$(mktemp -d "$PWD/build-boot.XXXXXXXX")
trap 'rm -rf "$boot"' EXIT
python3 unos/boot/make_boot.py "$pkg/installer.tar.gz" \
    "$pkg/uefi-only-20261002-asahi-7.1.13-2.zip" "$boot" --u-boot "$uboot"
VER="$version" UNOS_BOOT="$boot" M1N1_STAGE1="$boot/m1n1.bin" LOGO="$PWD/unos/logo/unos.icns" ./build.sh
archive="releases/installer-$version.tar.gz"
digest=$(python3 -c 'import hashlib, sys; print(hashlib.file_digest(open(sys.argv[1], "rb"), "sha256").hexdigest())' "$archive")
echo "$digest  $archive"
sed -e "s/@VERSION@/$version/g" -e "s/@SHA256@/$digest/g" scripts/unos-mac.sh > releases/unos-mac.sh
chmod +x releases/unos-mac.sh
