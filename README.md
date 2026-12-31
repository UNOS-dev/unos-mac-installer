# UNOS Setup for Mac

Setup adds two small startup partitions to a Mac's internal drive, so the Mac can start UNOS from a USB stick. On Macs that UNOS knows, setup can then download UNOS to its own partition, so it starts without the stick. Setup does not make a USB stick for you.

Based on the [Asahi Linux installer](https://github.com/AsahiLinux/asahi-installer). UNOS Setup for Mac is **not made or supported by the Asahi Linux project**. For UNOS help, see [unos.dev](https://unos.dev).

**Development status:** one MacBook Air (15-inch, M2) has been set up and starts UNOS from a stick. UNOS on the internal drive is tested with simulated disks and in an emulator only. `scripts/unos-mac.sh` is a template and refuses to start until a release build fills it in.

## Using a released copy

1. Back up your Mac. You need a supported M1, M2 or M3 model, macOS 13.5 or later, an administrator account, internet access for Apple files and a prepared UNOS stick. M4, M5 and newer Macs are not supported. Some models need a later macOS update.
2. In Terminal on macOS, run `curl -fsSL https://unos.dev/mac | sh`. Enter your Mac password when asked.
3. Choose **Add UNOS startup files in existing free space** if offered. Otherwise choose **Make space for UNOS beside macOS**. Enter how much space to set aside for UNOS. The default is 12 GB when available, which leaves room to put UNOS itself on the Mac later. Check the macOS sizes before and after, then confirm. Setup checks Apple’s files and asks separately before adding the partitions in the space just freed.
4. Confirm the two startup partitions and the change of startup disk. Setup keeps at least 38 GB free when shrinking macOS. If saved copies called snapshots block the change, finish pending updates and back up with Time Machine before trying again.
5. On a laptop, allow setup to copy the Apple trackpad file and your time zone to your stick. If the stick is absent, plug it in later and choose **Copy the trackpad file to a UNOS stick**. Setup also saves a copy in **Documents → UNOS trackpad file**. Keep this Apple file on your own Mac and stick. Setup sends no usage reports.
6. Follow the prompts to shut down. Wait 25 seconds. Hold the power button until startup options appear and choose **UNOS**. If asked which volume to recover, choose your usual macOS volume. Follow the prompts to allow startup for UNOS and restart with the stick connected. Hold the power button at startup to choose macOS again.

## Putting UNOS on the Mac

First start the Mac from its UNOS stick and check that UNOS works there. UNOS then writes `MACPARTS.TXT` on the stick, and setup stops without it, or if it names another model. Then run setup again from macOS with the stick plugged in and choose **Put UNOS on this Mac**. This needs about 8 GB of free space straight after the startup partitions, and is offered only on the models listed in `src/unos_disk.py`.

Setup asks for the download code, adds an 8 GB FAT partition, downloads UNOS and its apps from unos.dev, and checks every part and the saved files. If the download stops, run setup again and it goes on from there. Setup carries over the settings from the stick the first time, and adds `MACPARTS.TXT`, the time zone and the trackpad file. Reports and device information are not copied. Last, it writes the ID of that partition into the startup program's settings, and keeps the earlier startup program as `m1n1/boot.old`. A UNOS stick that is plugged in still starts first. The same choice, now called **Update UNOS on this Mac**, downloads a newer version and keeps the settings. The old version stays in place until the new one is complete.

The download is a private test. The server decides which Mac models get a version. `unos/web/` holds the web program, its settings and `make_release.py`, which prepares a build. The code is a secret on the server and is not in this repository.

UNOS on a Mac keeps its settings. Files saved in it are lost when it shuts down.

## Removing UNOS

Start your usual macOS system and run setup again. Choose **Remove UNOS**, check the names, sizes and identifiers, then type `remove UNOS`. Setup selects macOS as the startup disk before removal. It offers to grow macOS only when the freed space is directly beside it. Your USB stick and Documents copy stay in place.

Setup checks a record named `unos-setup.json` beside the startup program on the UNOS System volume. A second copy is on the small EFI startup partition. Regular removal requires a matching System record. If removal stops after freeing EFI, run **Remove UNOS** again. Setup checks its saved removal record and verifies the gap before proceeding. Never use a general disk wipe tool to finish setup or removal.

If setup stops early, run it again from macOS and choose **Clean up an unfinished UNOS setup**. Review the partitions and type `remove UNOS` to confirm. Setup keeps a temporary, root-owned record at `/Library/Application Support/UNOS Setup/pending.json` until it verifies the finished setup or cleanup. If the first partition was never created and the same space is still free, setup returns to the menu. If only the first partition was created and verified, setup can offer to remove it. If setup cannot verify what happened, keep the partitions and see [unos.dev](https://unos.dev) for help.

## What gets installed

- A 2.5 GB Apple file system (APFS) volume group named UNOS holds the first startup program, m1n1 stage 1.
- A 500 MB FAT partition called EFI holds m1n1 stage 2, U-Boot and Apple hardware files. U-Boot looks for `EFI/BOOT/BOOTAA64.EFI` on the stick, and then on the one internal partition that setup named.
- Only if you choose it, an 8 GB FAT partition holds UNOS. A record named `unos-disk.json` beside the setup record identifies it.
- Setup requests 2,999,975,936 bytes for the partitions and allows another 64 MiB for alignment, for a minimum of 3,067,084,800 bytes. Extra space set aside stays free. UNOS reads the trackpad file only from the root of the stick it started from. Setup copies the complete file, including its HIDF header, with the folder removed and the filename capitalized. The file is also kept under `UNOS/` on EFI with a name such as `TPMTFW-J415.BIN`.

## Testing and building

Run `python3 -m unittest discover -s tests` from the repository root with Python 3.13. Tests use fake commands, temporary folders and simulated partition tables. They include `sh -n` syntax checks. No administrator access, network or installation is required.

For a release, build U-Boot as described in `unos/boot/README.md`, then run

```sh
unos/build-package.sh VERSION u-boot-nodtb.bin.gz
unos/make-source-bundle.sh VERSION build-apple
```

The first writes `releases/installer-VERSION.tar.gz` and a filled-in `releases/unos-mac.sh`. The second writes the matching source code, which must be published with it. See `unos/NOTICES.md`. The m1n1 programs are Asahi's released files with only the UNOS logo added. Do not fetch or build m1n1 source.

The script downloads `https://unos.dev/mac-setup/installer-VERSION.tar.gz` and checks its SHA-256. Use `UNOS_SETUP_BASE` for another HTTPS folder, or `UNOS_SETUP_PACKAGE=/path/file.tar.gz` for a local copy with the same check.

For an authorized hardware preview, set `UNOS_DRY_RUN=1` on the shell running the release script. The bootstrap still prepares its private temporary folder and Python environment. The scan may leave System and Preboot volumes mounted read-only. Setup prints the first change it would make, such as resizing macOS or adding a partition, and stops there. This cannot preview steps that depend on that change.

## License
Copyright The Asahi Linux Contributors

The Asahi Linux installer is distributed under the MIT license. See LICENSE for the
license text.

This installer vendors [python-asn1](https://github.com/andrivet/python-asn1), which
is distributed under the same license.

The MIT license covers the installer. Released startup programs have their own licenses. Apple hardware files are collected locally and are not part of the release archive.
