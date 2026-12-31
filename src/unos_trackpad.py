# SPDX-License-Identifier: MIT
import os
from pathlib import Path
import pwd
import re
import tempfile
import unos_disk
from unos_run import CalledProcessError

PATTERN = re.compile(r"TPMTFW-[^/]+\.BIN")


def files_from_efi(root):
    folder = Path(root) / "UNOS"
    if folder.is_symlink() or not folder.is_dir():
        return {}
    return {p.name.upper(): p.read_bytes() for p in folder.iterdir()
            if PATTERN.fullmatch(p.name.upper()) and not p.is_symlink() and p.is_file()}


def copy_file(folder, name, data, ask, owner=None):
    path = Path(folder) / name
    if not PATTERN.fullmatch(name) or path.is_symlink() or path.parent.is_symlink():
        raise ValueError("Unexpected trackpad file or folder.")
    if path.exists():
        if path.read_bytes() == data:
            return True
        if not ask(f"Replace the different file in {folder}?"):
            return False

    # Write a new inode, so an existing hard link cannot redirect the write.
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as temp:
        tmp = Path(temp.name)
        try:
            temp.write(data)
            temp.flush()
            if owner:
                os.fchown(temp.fileno(), *owner)
            temp.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
    if path.read_bytes() != data:
        raise OSError("The trackpad file did not copy correctly.")
    return True


def usb_roots(dutil):
    dutil.get_list()
    for disk in dutil.disk_parts.values():
        for part in disk.get("Partitions", [disk]):
            info = dutil.get("info", "-plist", part["DeviceIdentifier"])
            mount = info.get("MountPoint")
            if (mount and info.get("Internal") is False and info.get("BusProtocol") == "USB"
                    and info.get("FilesystemType", "").lower() in ("msdos", "fat", "fat32")
                    and (Path(mount) / "EFI/BOOT/BOOTAA64.EFI").is_file()):
                yield Path(mount)


def offer_usb(files, dutil, ask):
    if not files:
        return
    for root in usb_roots(dutil):
        if ask(f"Copy the trackpad file to {root}?"):
            if root not in usb_roots(dutil):
                print("The USB stick is no longer available.")
                return
            for name, data in files.items():
                if copy_file(root, name, data, ask):
                    print("Trackpad file copied and checked.")
            # UNOS cannot ask macOS for the time zone, so the stick carries it.
            zone = unos_disk.time_zone()[0]
            if zone and not (root / "TIME-ZONE.TXT").exists():
                unos_disk.write_text(root, "TIME-ZONE.TXT", zone + "\n")
            return
    print("You can copy the trackpad file to a UNOS stick later from the menu.")


def save(files, root, user, dutil, ask):
    if not files:
        return
    folder = Path(root) / "UNOS"
    folder.mkdir(exist_ok=True)
    copies = {}
    for source, data in files.items():
        name = Path(source).name.upper()
        copy_file(folder, name, data, ask)
        copies[name] = data

    if user:
        try:
            account = pwd.getpwnam(user)
            owner = account.pw_uid, account.pw_gid
            docs = Path(account.pw_dir) / "Documents"
            dest = docs / "UNOS trackpad file"
            if docs.is_symlink() or dest.is_symlink():
                raise OSError
            if not dest.exists():
                dest.mkdir(mode=0o700)
                os.chown(dest, *owner, follow_symlinks=False)
            for name, data in copies.items():
                if copy_file(dest, name, data, ask, owner):
                    print("Saved a copy in Documents, in the UNOS trackpad file folder.")
        except (KeyError, OSError):
            print("Could not save to Documents. You can try the USB option below.")
    try:
        offer_usb(copies, dutil, ask)
    except (OSError, CalledProcessError):
        print("Could not copy to USB. Try again later from the menu.")
