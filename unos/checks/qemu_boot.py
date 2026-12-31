#!/usr/bin/env python3
"""Start the QEMU build of our U-Boot and look at its screen. Changes no real disk.

    python3 unos/checks/qemu_boot.py U-BOOT.BIN CASE OUT [--loader BOOTAA64.EFI]

CASE is hello (a stick whose program prints a line and returns), none (no
stick), prompt (a key during the countdown) or unos (needs a UNOS loader).
disk starts --loader from the internal partition the device tree names, past
other startable partitions; both adds a stick, which goes first; gone names a
partition that is not there; unnamed names none, so the disk is left alone.
unos-disk is disk with a UNOS loader and its --apps.
Pictures and serial.log go to OUT. Needs QEMU, mtools and dtc.
"""
import argparse
import json
from pathlib import Path
import socket
import struct
import subprocess
import tempfile
import time
import uuid
import zlib


def make_stick(path, loader, mib=256):
    """A Master Boot Record disk with one FAT32 partition, as Disk Utility makes."""
    start, total = 2048, mib * 2048
    with open(path, "wb") as f:
        f.truncate(mib << 20)
        f.seek(446)
        f.write(struct.pack("<B3sB3sII", 0, b"\xfe\xff\xff", 0x0c, b"\xfe\xff\xff", start, total - start))
        f.seek(510)
        f.write(b"\x55\xaa")
    where = f"{path}@@{start * 512}"
    subprocess.run(["mformat", "-i", where, "-F", "-T", str(total - start), "-h", "255", "-s", "63", "::"], check=True)
    subprocess.run(["mmd", "-i", where, "::/EFI", "::/EFI/BOOT"], check=True)
    subprocess.run(["mcopy", "-i", where, loader, "::/EFI/BOOT/BOOTAA64.EFI"], check=True)


KIND_EFI = uuid.UUID("c12a7328-f81f-11d2-ba4b-00a0c93ec93b")
OURS = "5c0a3a52-6c2e-4f0e-9d53-0b6c5f1f7a11"


def make_disk(path, loader, apps=None, block=4096):
    """An internal disk with 4096-byte blocks: a decoy, ours, another decoy."""
    mib = (1 << 20) // block
    parts = [(str(uuid.uuid4()), 1 * mib, 260 * mib), (OURS, 261 * mib, 1000 * mib), (str(uuid.uuid4()), 1261 * mib, 260 * mib)]
    total = 1522 * mib
    table = b"".join(KIND_EFI.bytes_le + uuid.UUID(i).bytes_le + struct.pack("<QQQ", start, start + size - 1, 0) + bytes(72)
                     for i, start, size in parts).ljust(128 * 128, b"\0")

    def header(here, other, entries):
        def pack(crc):
            return struct.pack("<8s4I4Q16sQ3I", b"EFI PART", 0x10000, 92, crc, 0, here, other, 6, total - 6,
                               uuid.UUID(int=1).bytes_le, entries, 128, 128, zlib.crc32(table))
        return pack(zlib.crc32(pack(0)))

    with open(path, "wb") as f:
        f.truncate(total * block)
        f.seek(446)
        f.write(struct.pack("<B3sB3sII", 0, b"\0\2\0", 0xee, b"\xff" * 3, 1, total - 1))
        f.seek(510)
        f.write(b"\x55\xaa")
        for at, data in ((1, header(1, total - 1, 2)), (2, table), (total - 5, table), (total - 1, header(total - 1, 1, total - 5))):
            f.seek(at * block)
            f.write(data)
    for name, start, size in parts:
        where = f"{path}@@{start * block}"
        subprocess.run(["mformat", "-i", where, "-F", "-M", str(block), "-T", str(size), "-h", "255", "-s", "63", "-c", "1", "::"], check=True)
        subprocess.run(["mmd", "-i", where, "::/EFI", "::/EFI/BOOT"], check=True)
        subprocess.run(["mcopy", "-i", where, loader, "::/EFI/BOOT/BOOTAA64.EFI"], check=True)
        if apps and name == OURS:
            subprocess.run(["mcopy", "-i", where, apps, "::/UNOSAPPS.IMG"], check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("uboot", type=Path)
    parser.add_argument("case", choices=["hello", "none", "prompt", "unos", "disk", "both", "gone", "unnamed", "unos-disk"])
    parser.add_argument("out", type=Path)
    parser.add_argument("--loader", type=Path)
    parser.add_argument("--apps", type=Path, help="UNOSAPPS.IMG for unos-disk")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    log = args.out / "serial.log"
    base = ["qemu-system-aarch64", "-cpu", "max", "-m", "4G", "-display", "none"]
    kind = "virt,virtualization=on,gic-version=3"
    with tempfile.TemporaryDirectory(dir="/tmp") as scratch:
        folder = Path(scratch)
        # As m1n1 does it: U-Boot starts at EL2, and the tree names a Mac.
        tree = folder / "mac.dtb"
        subprocess.run([*base, "-machine", f"{kind},dumpdtb={tree}"], check=True, capture_output=True)
        subprocess.run(["fdtput", "-t", "s", tree, "/", "compatible", "linux,dummy-virt", "apple,arm-platform"], check=True)
        extra = []
        disk = args.case in ("disk", "both", "gone", "unnamed", "unos-disk")
        if disk:
            if args.case != "unnamed":
                name = str(uuid.uuid4()) if args.case == "gone" else OURS
                subprocess.run(["fdtput", "-t", "s", tree, "/chosen", "unos,system-partition", name], check=True)
            make_disk(folder / "disk.img", args.loader, args.apps)
            extra = ["-drive", f"if=none,id=disk,format=raw,file={folder}/disk.img",
                     "-device", "nvme,drive=disk,serial=1,logical_block_size=4096,physical_block_size=4096",
                     "-trace", "pci_nvme_flush_ns", "-D", args.out / "flushes.log"]
        if args.loader and (not disk or args.case == "both"):
            make_stick(folder / "stick.img", args.loader)
            extra += ["-drive", f"if=none,id=stick,format=raw,file={folder}/stick.img", "-device", "usb-storage,drive=stick"]
        vm = subprocess.Popen([*base, "-machine", kind, "-dtb", tree, "-accel", "tcg,thread=multi", "-bios", args.uboot,
                               "-serial", f"file:{log}", "-device", "bochs-display", "-device", "qemu-xhci",
                               "-device", "usb-kbd", *extra, "-qmp", f"unix:{folder}/q,server=on,wait=off", "-no-reboot"])
        try:
            while True:
                if vm.poll() is not None:
                    raise RuntimeError("QEMU stopped at once")
                link = socket.socket(socket.AF_UNIX)
                try:
                    link.connect(str(folder / "q"))
                    break
                except OSError:
                    link.close()
                    time.sleep(.1)
            stream = link.makefile("rw")
            stream.readline()

            def ask(what, **arguments):
                stream.write(json.dumps({"execute": what, "arguments": arguments}) + "\n")
                stream.flush()
                while "event" in (answer := json.loads(stream.readline())):
                    pass
                if "error" in answer:
                    raise RuntimeError(answer)

            def picture(name):
                ask("screendump", filename=str(args.out.resolve() / name), format="png")

            def press(*keys):
                for key in keys:
                    ask("send-key", keys=[{"type": "qcode", "data": key}])
                    time.sleep(.3)

            def wait(text, count=1, limit=90):
                end = time.time() + limit
                while log.read_text(errors="replace").count(text) < count:
                    if time.time() > end or vm.poll() is not None:
                        picture("failed.png") if vm.poll() is None else None
                        raise RuntimeError(f"no {text!r}:\n" + log.read_text(errors="replace")[-2000:])
                    time.sleep(.2)
            ask("qmp_capabilities")
            if args.case == "prompt":
                wait("Hit any key")
                press("spc")
                wait("=>")
                press("v", "e", "r", "s", "i", "o", "n", "ret")
                time.sleep(2)
                picture("prompt.png")
            elif args.case.startswith("unos"):
                wait("Hit any key")
                for i in range(1, 25):
                    picture(f"{i:02}.png")
                    time.sleep(2)
                if disk and "pci_nvme_flush_ns" not in (args.out / "flushes.log").read_text():
                    raise RuntimeError("UNOS wrote its report but the disk was never told to flush")
            else:
                wait("Hit any key")
                picture("1-searching.png")
                if args.case in ("hello", "disk", "both"):
                    wait("Hello, world!")
                    wait("UNOS did not start")
                    said = log.read_text(errors="replace")
                    if disk and ("NVMe" in said.split("Hello, world!")[1]) != (args.case == "disk"):
                        raise RuntimeError("started from the wrong place:\n" + said[-1500:])
                    time.sleep(1)
                    picture("2-did-not-start.png")
                    ask("query-status")
                    press("spc")
                    vm.wait(timeout=20)  # -no-reboot turns its restart into an exit
                else:
                    for i in (1, 2):
                        wait("UNOS was not found on this Mac" if args.case == "gone" else "No UNOS stick found", i)
                        time.sleep(1)
                        picture(f"{i + 1}-round-{i}.png")
                        press("spc")
            print("PASS", args.case)
        finally:
            vm.kill()
            vm.wait()


if __name__ == "__main__":
    main()
