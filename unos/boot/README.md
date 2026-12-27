# Building UNOS startup files

UNOS Setup for Mac is based on the Asahi Linux installer. It is not made
or supported by the Asahi Linux project. The internal startup files let
the Mac start UNOS from a USB stick.

## Build and package

Run from the repository root. Use a fresh Debian arm64 Linux container
with Git, patch, make, GCC, binutils, bc, bison, flex, swig, pkg-config,
Python 3 and its development files, setuptools, pyelftools, libssl-dev,
libgnutls28-dev, libncurses-dev, device-tree-compiler, gzip and tar.
Allow room for a full Linux checkout and source archive.

```sh
unos/boot/build-u-boot.sh apple
unos/make-source-bundle.sh 1.0 build-apple
```

The script uses the release tags in versions.sh, checks both commits,
copies Apple's Linux tree inputs as in uefi-only-build.yaml and sets
LOCALVERSION to -asahi-v2026.07-3. The fixed build time, disabled
automatic suffix and gzip -n -9 remove host timestamps and filenames.
Use the same toolchain for repeat builds. To rebuild from a source bundle,
unpack it on Linux and run the first command from its root. It uses the
two local source tar files. Compare build-apple/uboot.config with
sources/uboot.config.

On macOS or Linux use Python 3.13, curl, tar, bsdtar and either xar,
a bsdtar that reads the Python package or 7z. Place installer.tar.gz
and uefi-only-20261002-asahi-7.1.13-2.zip in ASAHI_PKG (default
../upstream/pkg). Supply the other installer files before packaging.

```sh
unos/build-package.sh 1.0 build-apple/u-boot-nodtb.bin.gz
python3.13 -m unittest discover -s unos/checks -v
```

This writes releases/installer-1.0.tar.gz and releases/unos-mac.sh.
Review [the release checklist](../NOTICES.md) before distribution.
To compare against upstream without changing U-Boot, run
`python3.13 unos/boot/make_boot.py INSTALLER.tar.gz UEFI.zip OUT --stock-u-boot`.
Stock mode retains the upstream boot policy, including internal targets.
Never ship it as the USB-only build.

## Logo and byte checks

Run `python3.13 unos/logo/generate.py` only to regenerate artwork.
The checked files used librsvg 2.62.2 and ImageMagick 7.1.2-25.
The mark has a 26/32 width on black. The icon uses the dark tile
and 4/32 radius of terminal.svg with extra rounding on the smallest icon.

m1n1's own Makefile makes this payload with ImageMagick's rgba: output on
black, 256 pixels first and then 128. The generator writes the same layout.

The loaders end at 1,146,880 and 3,801,088 bytes. The second file has
41 consecutive device trees totalling 3,449,672 bytes and one gzip
member starting at 7,250,760. No padding is inserted. The logo adds
327,696 bytes, a multiple of 16. Every tree retains its 8-byte alignment
and gzip is a byte stream. The original gzip offset itself is 8 modulo
16. The check removes the logo and compares the entire file against
the pinned input, substituting only the chosen gzip in custom mode.

## U-Boot changes

* Keep stdin unchanged for serial, USB and both Apple keyboard drivers.
  Set stdout and stderr to serial. Before console_init_r, common/console.c
  writes to serial. Afterwards the environment selects serial for both
  streams. The existing NO_FB_CLEAR preserves the framebuffer during
  video probe. lib/efi_loader/efi_setup.c calls efi_gop_register with
  VIDEO enabled. efi_gop.c probes the first video device through
  uclass_first_device_err even without vidconsole in stdout. At EFI
  handoff the original Apple output list is active again. Apple's
  ft_board_setup retains its normal keyboard and framebuffer checks.
* Keep BOOTDELAY=1 and USE_PREBOOT. USB_KEYBOARD defaults PREBOOT to
  usb start. No welcome message is added. Change BOOTCOMMAND to run
  unos_boot and enable CMD_PAUSE. ARCH_APPLE selects CMD_USB and implies
  BOOTSTD_FULL. Its defaults select the script method and HUSH_PARSER,
  which implements while and builds cmd/test.c for true. The build checks
  the generated configuration.
* boot_targets=usb supplies the entire device list. bootmeth order efi
  restricts the scan to the EFI file method, excluding global EFI boot
  manager entries and scripts. U-Boot rejects combining an explicit
  method order with scan -G or an explicit device label.
* In cmd/bootflow.c, bootflow scan clears the old selection and results.
  It can succeed with no entries. With no -a or -b it records valid
  entries without starting them. Only if bootflow select 0 finds the
  first entry do we run unos_show and then bootflow boot. The chained
  commands stop on failure. A brief U-Boot launch message may be visible.
* unos_show sets stdout and stderr to vidconsole,serial. With CONSOLE_MUX,
  the live callback in common/console.c calls iomux_doenv in common/iomux.c
  to replace the output device list. In lib/efi_loader/efi_console.c,
  efi_cout_output_string calls puts, which uses fputs(stdout, ...) after
  device initialization. Even a previously registered ConOut uses the
  current devices. A missing video device can still leave only serial
  active, so check the graphical display.
* Keep the normal EFI file loader. boot/bootmeth_efi.c reads
  EFI/BOOT/BOOTAA64.EFI using the selected block device and partition
  through bootmeth_common_read_file. lib/efi_loader/efi_bootbin.c builds
  the EFI device and image paths from that same partition and filename.
  UNOS therefore gets the stick's own FAT volume as its boot device.
  Use one bootable USB stick. This selects the first USB EFI entry and
  does not verify its identity or enforce a filesystem type.
* An empty scan, failed launch or returning application runs unos_retry.
  Bare bootflow select drops the old selection before USB devices go away.
  Restore both outputs for pause and wait for one key. Set both to serial
  before usb reset. The next loop does a fresh scan and restores both
  outputs again before boot. common/usb_kbd.c reuses the unchanged stdin
  list when the USB keyboard registers again. The fake shell check covers
  a returned application, an empty scan and another launch.
* A countdown key skips bootcmd entirely in common/autoboot.c. The
  two-line common/main.c hook runs unos_show before cli_loop for that
  case and any other return to the prompt. The hook is conditional on
  the environment entry. No EFI service code changes.

## QEMU checks for the reviewer

Build with `unos/boot/build-u-boot.sh qemu`. qemu.config adds a PCI USB
controller, keyboard, storage and Bochs video and uses the Apple delay
and command. The build keeps QEMU's memory addresses and stdin and
copies the actual patched environment commands. Only the QEMU build
stages U-Boot's own lib/efi_loader/helloworld.efi as
build-qemu/conout/EFI/BOOT/BOOTAA64.EFI. QEMU presents that directory
as a read-only virtual FAT stick. Run from the repository root with
a graphical display.

```sh
qemu-system-aarch64 -machine virt -cpu cortex-a57 -m 1024 \
  -bios build-qemu/u-boot/u-boot.bin -serial stdio -monitor none \
  -device VGA -device qemu-xhci,id=xhci -device usb-kbd,bus=xhci.0 \
  -drive if=none,id=stick,file=fat:build-qemu/conout,format=raw,readonly=on \
  -device usb-storage,bus=xhci.0,drive=stick
```

1. Watch the **graphical window**. The search should be quiet there.
   Require `Hello, world!` on screen. The app writes it through
   systab->con_out->output_string. Serial output alone fails this test.
   Check the file path and USB partition in the app's boot device output.
2. The app exits back to U-Boot. At the retry message press a key in
   the window. Require a fresh greeting on screen after the USB reset.
3. Repeat without the last two options. Expect the retry message and
   no greeting. Press a key twice, waiting for the message each time.
4. Restart and interrupt the countdown. Check that the prompt is visible
   and accepts input. For a full UNOS test replace the -drive argument
   with `if=none,id=stick,file=stick.img,format=raw,snapshot=on` using a
   partitioned USB image. Check graphics and keyboard input in UNOS.

QEMU has no m1n1 logo and cannot verify Apple's display handoff.
