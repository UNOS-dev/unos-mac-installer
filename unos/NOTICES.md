# UNOS Setup for Mac

This is based on the Asahi Linux installer. It is not made or supported by
the Asahi Linux project. It adds startup files for a UNOS USB stick.
It can also download UNOS to the internal drive, from a private address
that needs a code. UNOS itself is not part of the release archive.

## Components and source

| Component | Version and source | Licence |
| --- | --- | --- |
| Installer and asahi_firmware | [Asahi installer](https://github.com/AsahiLinux/asahi-installer/tree/09279fb91264160f8cb7960289370069bef479f9), v0.9.2 plus seven commits, with UNOS changes in this release | MIT, see LICENSE. Copyright (c) 2021 The Asahi Linux contributors |
| Python-ASN1 | [2.5.0](https://pypi.org/project/asn1/2.5.0/), vendored as asahi_firmware/asn1.py with a spelling correction | MIT. Python-ASN1 is copyright (c) 2007-2016 by the Python-ASN1 authors |
| m1n1 stage 1 | [v1.6.1](https://github.com/AsahiLinux/m1n1/tree/06a4601a351ebfd1abb6abba9a44c34e40d94776), from installer v0.9.2 | MIT at this revision, plus bundled licences |
| m1n1 stage 2 | [8095415](https://github.com/AsahiLinux/m1n1/tree/809541515659bf4e504807fd72bc0a539be5eee7), from uefi-only-20261002-asahi-7.1.13-2.zip | MIT at this revision, plus bundled licences |
| U-Boot | [asahi-v2026.07-3](https://github.com/AsahiLinux/u-boot/tree/77d126bcb0a969535381dd94f1fce2594a32b304), modified by unos/boot/u-boot.patch | GPL-2.0+ for most files. Distribute the whole under GPL version 2. Keep Licenses/README and individual exceptions |
| Linux Apple device trees | [asahi-7.1.13-2](https://github.com/AsahiLinux/linux/tree/13aba96fb344feb5708d998c54331a719431a3db/arch/arm64/boot/dts/apple), compiled in the U-Boot tree | SPDX headers are GPL-2.0+ OR MIT, with two GPL-2.0 OR MIT files. The Linux directory Makefile is GPL-2.0. Keep included headers and their own terms |
| CPython framework | [3.13.17](https://www.python.org/ftp/python/3.13.17/), macOS universal package, trimmed by build.sh | PSF-2.0 and bundled notices in the Python distribution |
| libffi | [3.5.2](https://github.com/libffi/libffi/tree/v3.5.2), Homebrew arm64 Tahoe bottle | MIT, see LICENSE.libffi |
| cryptography | [50.0.2](https://pypi.org/project/cryptography/50.0.2/) | Apache-2.0 OR BSD-3-Clause, plus bundled dependencies including OpenSSL |
| cffi | [2.0.0](https://pypi.org/project/cffi/2.0.0/) | MIT |
| pycparser | [2.23](https://pypi.org/project/pycparser/2.23/) | BSD-3-Clause |
| typing_extensions | [4.16.0](https://pypi.org/project/typing-extensions/4.16.0/) | PSF-2.0 |
| certifi | [2026.11.20](https://pypi.org/project/certifi/2026.11.20/), Mozilla certificate bundle | MPL-2.0, see LICENSE.certifi |
| UNOS mark and picker icon | UNOS visuals/unos-wordmark.svg, first path. This release includes unos/logo/mark.svg and its renderer | UNOS artwork. No separate artwork licence was supplied |

Copyright The Asahi Linux Contributors. Both released m1n1 loaders carry
the MIT notice. The MIT terms in LICENSE apply to those portions. The
only addition to each loader is the separate UNOS logo payload. Later
m1n1 is GPL-2.0. Do not substitute a newer build under these notices.

licenses/m1n1 holds m1n1's licence, its list of included work and the
texts they name. They are the same at both revisions. Every part offers a
permissive choice, which this release uses where GPL is the other option.
licenses/rust holds the terms of the Rust libraries in m1n1's lock file:
bitflags 2.13.0, log 0.4.33 and uuid 1.23.4 (MIT or Apache-2.0),
rust-fatfs 4eccb50 (MIT) and sha1_smol 1.0.1 (BSD-3-Clause, stage 2 only).
Both loaders still contain m1n1's built-in Asahi Linux logo, which is not
shown. Keep these folders, the Python licence and the wheel licences with
the release. Apple firmware comes from the Mac during setup and is not
included in these release archives.

## Release checklist

1. With the original Apple build directory and the matching installer
   working tree, run `unos/make-source-bundle.sh VERSION build-apple`.
   Review its contents before publishing. It uses the tagged commits
   directly, excluding build products and local changes to the checkouts.
2. Publish `unos-source-VERSION.tar.gz` alongside the installer binary
   with the same access. Include the full U-Boot and Linux trees at the
   linked commits, all licence and copyright files, included headers,
   the exact U-Boot configuration, dated change notices, patch, version
   pins, build and installation scripts and instructions. Publish any
   additional local changes and necessary build inputs too. A link to
   a moving repository does not supply corresponding source.
3. Include the GPL version 2 text (COPYING), MIT text, these notices and
   all bundled third-party notices with the binaries. Keep source available
   wherever the binaries are distributed. See GPL version 2 sections 1–3.
   The archive covers the custom Apple build. Stock mode is for comparison
   only and would require the matching upstream build recipe if distributed.
