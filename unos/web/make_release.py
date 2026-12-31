#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Prepare a UNOS build for the private download. Uploads nothing.

    python3 unos/web/make_release.py BUILD-FOLDER VERSION MODEL... --out FOLDER

BUILD-FOLDER holds EFI/BOOT/BOOTAA64.EFI, EFI/BOOT/LICENSES.TXT and UNOSAPPS.IMG. MODEL is a name from
the device tree, such as j414c. Only name models where that build has run from a
stick. The folder gets parts named by their SHA-256 and one MODEL.json each.
"""
import argparse
import hashlib
import json
from pathlib import Path

PART = 100 << 20
FILES = ("UNOSAPPS.IMG", "EFI/BOOT/LICENSES.TXT", "EFI/BOOT/BOOTAA64.EFI")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("build", type=Path)
    parser.add_argument("version")
    parser.add_argument("models", nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    files = []
    for name in FILES:
        whole, parts = hashlib.sha256(), []
        with open(args.build / name, "rb") as f:
            while block := f.read(PART):
                whole.update(block)
                digest = hashlib.sha256(block).hexdigest()
                (args.out / digest).write_bytes(block)
                parts.append({"sha256": digest, "size": len(block)})
        files.append({"name": name, "size": sum(p["size"] for p in parts), "sha256": whole.hexdigest(), "parts": parts})
    for model in args.models:
        (args.out / f"{model}.json").write_text(json.dumps({"version": args.version, "model": model, "files": files}, indent=1) + "\n")
    print(f"{len(list(args.out.iterdir()))} files in {args.out}")


if __name__ == "__main__":
    main()
