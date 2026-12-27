# SPDX-License-Identifier: MIT
"""Durable record of the two partition creations, independent of the stub."""
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
import stat
import tempfile

from unos_install import Identity, Pending, require

PATH = Path("/Library/Application Support/UNOS Setup/pending.json")
OWNER = 0


def trusted(path, mode):
    info = path.lstat()
    require(info.st_uid == OWNER and info.st_mode == mode)


def read():
    try:
        trusted(PATH.parent, stat.S_IFDIR | 0o755)
        trusted(PATH, stat.S_IFREG | 0o644)
    except FileNotFoundError:
        return None
    require(PATH.stat().st_size <= 4096)
    data = json.loads(PATH.read_text())
    for key in ("stub", "efi"):
        if data[key] is not None:
            data[key] = Identity(**data[key])
    return Pending(**data)


def sync_folder():
    fd = os.open(PATH.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def update(previous, record):
    require(os.geteuid() == OWNER)
    if not PATH.parent.exists():
        PATH.parent.mkdir(mode=0o755)
        PATH.parent.chmod(0o755)  # bootstrap uses umask 077
    require(read() == previous)
    if record is None:
        PATH.unlink()
    else:
        with tempfile.NamedTemporaryFile("w", dir=PATH.parent, delete=False) as f:
            json.dump(asdict(record), f)
            f.flush()
            os.fchmod(f.fileno(), 0o644)
            os.fsync(f.fileno())
        Path(f.name).replace(PATH)
    sync_folder()
    return record


class Journal:
    def __init__(self, area):
        self.area = area
        self.record = None
        self.created = False

    def before(self, after, kind):
        if self.record is None:
            require(after == self.area.name and kind == "Apple_APFS")
            new = Pending(after, self.area.offset, self.area.size, creating="stub")
        else:
            require(after == self.record.stub.name and kind == "EFI" and not self.record.efi)
            new = replace(self.record, creating="efi")
        self.record = update(self.record, new)

    def after(self, part):
        new = replace(self.record, creating=None, **{self.record.creating: Identity.of(part)})
        self.record = update(self.record, new)

    def finish(self, verified):
        if not verified or (verified.stub, verified.efi) != (self.record.stub, self.record.efi):
            raise ValueError("Could not verify the UNOS startup record. The cleanup record was kept.")
        update(self.record, None)
