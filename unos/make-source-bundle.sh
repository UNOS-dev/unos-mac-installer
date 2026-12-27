#!/bin/sh
# Run from the release tree after the Apple build. Does not fetch anything.
set -eu
cd "$(dirname "$0")/.."
. unos/boot/versions.sh
version=${1:?Usage: unos/make-source-bundle.sh VERSION [build-apple]}
case "$version" in *[!a-zA-Z0-9._-]*) exit 2 ;; esac
build=${2:-build-apple}
test -s "$build/uboot.config" || { echo "Missing $build/uboot.config" >&2; exit 1; }
mkdir -p releases
work=$(mktemp -d "$PWD/build-source.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
mkdir "$work/sources"
collect() {
    repo=$1 tag=$2 commit=$3
    test "$(git -C "$build/$repo" rev-parse "$tag^{commit}")" = "$commit" || {
        echo "Wrong $repo revision for $tag" >&2; exit 1;
    }
    git -C "$build/$repo" archive --format=tar --prefix="$repo/" "$commit" > "$work/sources/$repo.tar"
    echo "$commit $tag" >> "$work/sources/versions"
}
collect u-boot "$UBOOT_TAG" "$UBOOT_COMMIT"
collect linux "$LINUX_TAG" "$LINUX_COMMIT"
cp "$build/uboot.config" "$work/sources/"
# Include the exact working copies of build, packaging and installation scripts.
export COPYFILE_DISABLE=1
tar -cf "$work/files.tar" --exclude=__pycache__ --exclude='*.pyc' --exclude=.DS_Store \
    LICENSE build.sh unos scripts/unos-mac.sh asahi_firmware src
tar -xf "$work/files.tar" -C "$work"
name="releases/unos-source-$version.tar.gz"
tar -czf "$work/source.tar.gz" -C "$work" sources LICENSE build.sh unos scripts asahi_firmware src
mv "$work/source.tar.gz" "$name"
echo "$name"
