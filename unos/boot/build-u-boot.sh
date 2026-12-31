#!/bin/bash
# Build in a fresh directory on Debian arm64. See README.md for dependencies.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
. "$here/versions.sh"
target=${1:-apple}
case $target in
    apple) config=apple_m1_defconfig ;;
    qemu) config=qemu_arm64_defconfig ;;
    *) echo "Usage: $0 [apple|qemu]" >&2; exit 2 ;;
esac

# Also accept the pristine trees from make-source-bundle.sh.
prepare() {
    local name=$1 tag=$2 commit=$3
    if test -f "$here/../../sources/$name.tar"; then
        grep -Fxq "$commit $tag" "$here/../../sources/versions"
        tar xf "$here/../../sources/$name.tar"
    else
        git clone --depth 1 --branch "$tag" "https://github.com/AsahiLinux/$name.git" "$name"
        test "$(git -C "$name" rev-parse HEAD)" = "$commit"
    fi
}

mkdir "build-$target"
cd "build-$target"
prepare u-boot "$UBOOT_TAG" "$UBOOT_COMMIT"
if test "$target" = apple; then
    prepare linux "$LINUX_TAG" "$LINUX_COMMIT"
    cp linux/arch/arm64/boot/dts/apple/*.{dts,dtsi,h} u-boot/dts/upstream/src/arm64/apple/
fi
cd u-boot
patch -p1 < "$here/u-boot.patch"
if test "$target" = qemu; then
    # Retain QEMU's addresses and keyboard list. Share every command with Apple.
    envfile=board/emulation/qemu-arm/qemu-arm.env
    sed -i '/^\(stdout\|stderr\|boot_targets\)=/d' "$envfile"
    tail -n +2 board/apple/mac/mac.env >> "$envfile"
    cat "$here/qemu.config" >> "configs/$config"
fi
echo 'CONFIG_LOCALVERSION_AUTO=n' >> "configs/$config"
export LOCALVERSION="-$UBOOT_TAG" ARCH=arm SOURCE_DATE_EPOCH=1790899200
make "$config"
for setting in CMD_PAUSE CMD_FDT CMD_PART CMD_NVME CMD_FS_GENERIC CMD_BOOTEFI NVME HUSH_PARSER CMD_USB CMD_RUN CMD_BOOTMETH CMD_BOOTFLOW_FULL \
               BOOTMETH_EFILOADER USB_KEYBOARD USB_STORAGE VIDEO NO_FB_CLEAR CONSOLE_MUX SYS_CONSOLE_IS_IN_ENV; do
    grep -Fx "CONFIG_$setting=y" .config || { echo "Missing CONFIG_$setting" >&2; exit 1; }
done
grep -Fx '# CONFIG_VIDEO_LOGO is not set' .config
grep -Fx 'CONFIG_BOOTDELAY=1' .config
grep -Fx 'CONFIG_BOOTCOMMAND="run unos_boot"' .config
grep -Fx 'CONFIG_PREBOOT="usb start"' .config
make -j"${JOBS:-2}"
if test "$target" = qemu; then
    # QEMU exposes this directory as a read-only virtual FAT USB stick.
    mkdir -p ../conout/EFI/BOOT
    cp lib/efi_loader/helloworld.efi ../conout/EFI/BOOT/BOOTAA64.EFI
fi
gzip -n -9 -c u-boot-nodtb.bin > ../u-boot-nodtb.bin.gz
cp .config ../uboot.config
sha256sum ../u-boot-nodtb.bin.gz
