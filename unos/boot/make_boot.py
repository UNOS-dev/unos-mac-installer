#!/usr/bin/env python3
"""Assemble released binaries without rebuilding m1n1 or the device trees."""
import argparse
import hashlib
import io
from pathlib import Path
import struct
import tarfile
import zipfile
import zlib

INSTALLER = "484d999e53b4aef27d17c4478e49567e96842f8a6cb35c073a0df5bf0bbe8276"
STAGE1 = "9ff1a82396e792052901aa52a02965cbe91892be891b43d583394f87bdd97945"
UEFI = "fd886f920807a4cd09b816b0b48ebfc83809cf07dc050ad43a677fb6d0663cb4"
MARKER = b"STACKBOT"
MAGIC = b"m1n1_logo_256128"
FDT = bytes.fromhex("d00dfeed")
ESP = Path("esp/m1n1/boot.bin")


def checked(data, digest, name):
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"SHA-256 mismatch for {name}")
    return data


def inputs(installer, uefi):
    archive = checked(installer.read_bytes(), INSTALLER, installer)
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        first = tar.extractfile("./boot/m1n1.bin").read()
        checked(first, STAGE1, "stage 1")
    archive = checked(uefi.read_bytes(), UEFI, uefi)
    with zipfile.ZipFile(io.BytesIO(archive)) as package:
        return first, package.read(ESP.as_posix())


def boundary(data):
    if data.count(MARKER) != 1:
        raise ValueError("Expected exactly one STACKBOT")
    return data.index(MARKER) + len(MARKER)


def check_gzip(data):
    stream = zlib.decompressobj(31)
    try:
        raw = stream.decompress(data, 16 * 1024 * 1024)
    except zlib.error as exc:
        raise ValueError("Invalid U-Boot gzip") from exc
    if not raw or not stream.eof or stream.unused_data:
        raise ValueError("Expected one complete, nonempty U-Boot gzip member")


def split(data):
    start = pos = boundary(data)
    while data.startswith(FDT, pos):
        if len(data) - pos < 40:
            raise ValueError("Truncated device tree")
        _, size, tree, strings, reserve, version, compat, _, ns, nt = struct.unpack_from(
            ">10I", data, pos)
        if not (version == 17 and compat == 16 and size % 8 == 0
                and 40 <= reserve <= tree - 16 and tree + nt <= strings
                and strings + ns <= size <= len(data) - pos and nt >= 4
                and data[pos + tree + nt - 4:pos + tree + nt] == b"\0\0\0\x09"):
            raise ValueError("Invalid device tree header or size")
        pos += size
    if pos == start:
        raise ValueError("Missing device trees")
    check_gzip(data[pos:])
    return data[:start], data[start:pos], data[pos:]


def verify(output, logo, original):
    pos = boundary(output)
    if (not output.startswith(logo, pos)
            or output[:pos] + output[pos + len(logo):] != original):
        raise ValueError("Boot file failed byte comparison")


def build(first, second, logo, replacement, out):
    if boundary(first) != len(first):
        raise ValueError("Unexpected stage 1 payload")
    if len(logo) != 327696 or not logo.startswith(MAGIC) or set(logo[19::4]) != {255}:
        raise ValueError("Invalid opaque RGBA logo")
    loader, trees, stock = split(second)
    if replacement is not None:
        check_gzip(replacement)
    tail = stock if replacement is None else replacement
    # The 16-byte multiple preserves all existing FDT and gzip offsets modulo 16.
    files = [(Path("m1n1.bin"), first + logo, first),
             (ESP, loader + logo + trees + tail,
              second if replacement is None else second[:-len(stock)] + tail)]
    for name, data, original in files:
        verify(data, logo, original)
    for name, data, original in files:
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        verify(path.read_bytes(), logo, original)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("installer", type=Path)
    parser.add_argument("uefi", type=Path)
    parser.add_argument("out", type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--u-boot", type=Path, metavar="u-boot-nodtb.bin.gz")
    group.add_argument("--stock-u-boot", action="store_true")
    args = parser.parse_args()
    try:
        first, second = inputs(args.installer, args.uefi)
        logo = (Path(__file__).resolve().parents[1] / "logo/logo.bin").read_bytes()
        build(first, second, logo, args.u_boot.read_bytes() if args.u_boot else None, args.out)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
