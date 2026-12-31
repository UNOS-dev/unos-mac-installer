# SPDX-License-Identifier: MIT
"""UNOS itself on the internal disk: one FAT partition after its startup files.

The startup files stay on their own partition. A record beside the setup record
says which partition is ours, so it is never found by its name.
"""
from dataclasses import asdict, dataclass, replace
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import tempfile
import time
import urllib.error
import urllib.request
from uuid import UUID
import zipfile

import unos_run
from unos_install import RESOURCES, Identity, require, vacant
from unos_space import SYSTEM_SIZE, TOLERANCE

MARKER = "unos-disk.json"
TYPE = "Microsoft Basic Data"
LABEL = "UNOS"
VARIABLE = "chosen.unos,system-partition"
MIN_FREE = SYSTEM_SIZE + 2 * TOLERANCE
LOADER = "EFI/BOOT/BOOTAA64.EFI"
FILES = ("UNOSAPPS.IMG", "EFI/BOOT/LICENSES.TXT", LOADER)  # The loader goes last: it makes the partition startable.
BLOCK = 1 << 20
# The Macs UNOS knows. The server decides which of them get a version, so a model
# is switched on only after UNOS has run there from a stick.
MODELS = ("j413ap", "j414cap", "j415ap", "j493ap")
SERVER = "https://unos.dev/mac-setup/unos"
SETTINGS = "UNOS-SET.BIN"
PASSED = "MACPARTS.TXT"  # UNOS writes it on a stick start: the model and the steps that worked.


@dataclass(frozen=True)
class Disk:
    """state: creating (perhaps nothing was made), filling, ready or removing."""
    format_version: int
    vgid: str
    state: str
    offset: int
    size: int
    known: tuple
    part: Identity | None = None
    version: str = ""

    def write(self, system):
        path = Path(system) / RESOURCES / MARKER
        with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as f:
            json.dump(asdict(self), f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        Path(f.name).replace(path)
        return self


def forget(system):
    (Path(system) / RESOURCES / MARKER).unlink()


def after(parts, end):
    """The entry straight after `end`, past one small alignment gap."""
    rest = [p for p in parts if p.offset + p.size > end]
    if rest and rest[0].free and rest[0].size <= TOLERANCE:
        rest = rest[1:]
    return rest[0] if rest and 0 <= rest[0].offset - end <= TOLERANCE else None


def space(parts, install):
    """The free space UNOS may use: only what follows its startup files."""
    area = after(parts, install.efi.end)
    return area if area and area.free and area.size >= MIN_FREE else None


def identify(system, install, parts):
    """None without a record. Raises ValueError unless the live disk matches it."""
    path = Path(system) / RESOURCES / MARKER
    if not path.exists() and not path.is_symlink():
        return None
    try:
        require(not path.is_symlink() and path.stat().st_size <= 65536)
        obj = json.loads(path.read_text())
        record = Disk(**dict(obj, known=tuple(obj["known"]), part=obj["part"] and Identity(**obj["part"])))
        require(type(record.format_version) is int and record.format_version == 1 and record.vgid == install.vgid)
        require(record.state in ("creating", "filling", "ready", "removing") and isinstance(record.version, str))
        require(all(type(n) is int and n > 0 for n in (record.offset, record.size)))
        require(0 <= record.offset - install.efi.end <= TOLERANCE)
        real = [p for p in parts if not p.free]
        ids = [str(UUID(p.uuid)) for p in real]
        require(len(ids) == len(set(ids)) and all(a.offset + a.size <= b.offset for a, b in zip(parts, parts[1:])))
        next_one = after(parts, install.efi.end)
        if record.state == "creating":
            require(record.part is None and install.efi.uuid in record.known)
            if next_one and next_one.free:
                return record
            # Something is there now. It is ours only if it is new and exactly what was asked for.
            require(next_one and str(UUID(next_one.uuid)) not in record.known)
            found = Identity.of(next_one)
        else:
            require(record.part is not None)
            if record.part.uuid not in ids:
                require(record.state == "removing" and vacant(parts, record.part))
                return record
            require(next_one and not next_one.free)
            found = Identity.of(next_one)
            require(replace(found, name=record.part.name) == record.part)
        require(found.type == TYPE and abs(found.size - SYSTEM_SIZE) <= TOLERANCE)
        require(found.uuid not in (install.stub.uuid, install.efi.uuid))
        require(re.fullmatch(r"disk[0-9]+s[1-9][0-9]*", found.name)
                and found.name.rsplit("s", 1)[0] == install.efi.name.rsplit("s", 1)[0])
        return replace(record, part=found)
    except (AttributeError, OSError, KeyError, TypeError, RecursionError) as e:
        raise ValueError("Could not read the record of UNOS on this disk. Setup stopped.") from e


class Creation:
    """Takes the place of the setup journal while diskutil adds the partition."""
    created = False

    def __init__(self, record, system):
        self.record, self.system = record, system

    def before(self, name, kind):
        require(kind == TYPE)
        self.record.write(self.system)

    def after(self, part):
        self.record = replace(self.record, state="filling", part=Identity.of(part)).write(self.system)


def create(dutil, parts, install, system):
    area = space(parts, install)
    require(area is not None)
    known = tuple(str(UUID(p.uuid)) for p in parts if not p.free)
    record = Disk(1, install.vgid, "creating", area.offset, area.size, known)
    dutil.journal = Creation(record, system)
    part = dutil.addPartition(install.efi.name, f"%{TYPE}%", "%noformat%", SYSTEM_SIZE)
    return replace(dutil.journal.record, part=Identity.of(part))


def erase(dutil, record):
    """An empty FAT32 volume on our partition only."""
    if dutil.get("info", "-plist", record.part.name).get("MountPoint"):
        dutil.action("unmount", record.part.name)
    unos_run.run(["newfs_msdos", "-F", "32", "-v", LABEL, f"/dev/r{record.part.name}"], check=True,
                 stdout=unos_run.PIPE)


def model_name(device_class):
    """J414cAP is j414c, as in the device tree."""
    return device_class.lower().removesuffix("ap")


def worked(folder, device_class):
    """The steps that worked when UNOS started this Mac model, from the record in this folder."""
    path = Path(folder) / PASSED
    model = model_name(device_class)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 4096:
        return []
    lines = path.read_text(encoding="ascii", errors="replace").splitlines()
    # UNOS itself ignores a file that is cut short or goes on after End. Files
    # of version 1 could list a step that had been skipped, so they don't count.
    # With no step between the model and End, nothing is known to work.
    good = (len(lines) >= 5 and lines[0] == "UNOS Mac steps that worked, 2"
            and lines[2] == f"Mac apple,{model}" and lines[-1] == "End" and lines.count("End") == 1)
    return lines[3:-1] if good else []


def ran_here(folder, device_class):
    return bool(worked(folder, device_class))


def listed(steps, name):
    return any(step.startswith(name + ": ") for step in steps)


def keyboard_ok(steps, device_class):
    # UNOS never lists the keyboard on the J415, where it is known to work.
    return model_name(device_class) == "j415" or listed(steps, "Mac keyboard")


def limits(steps):
    """What will not work on this Mac yet, in words."""
    found = []
    if not listed(steps, "Mac trackpad"):
        found.append("The trackpad did not work in UNOS on this Mac. You will need a USB mouse.")
    if not (listed(steps, "Own tables") and listed(steps, "Apps")):
        found.append("Added apps will not run in UNOS on this Mac yet.")
    return found


class WrongCode(Exception):
    pass


class NotReady(Exception):
    pass


class Server:
    """The private download. The code goes in a header, never in an address or a log."""

    def __init__(self, code, model, base=SERVER, open_url=urllib.request.urlopen):
        require(base.startswith("https://"))
        self.code, self.model, self.base, self.open_url = code, model_name(model), base, open_url

    def get(self, name):
        request = urllib.request.Request(f"{self.base}/{name}", headers={"X-UNOS-Code": self.code, "User-Agent": "UNOS-Setup"})
        try:
            return self.open_url(request, timeout=60)
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise WrongCode from None
            if e.code == 404:
                raise NotReady from None
            raise

    def release(self):
        """What to install on this model. Raises ValueError unless it is complete and fits."""
        with self.get(f"{self.model}.json") as f:
            data = json.loads(f.read(65536))
        files = {f["name"]: f for f in data["files"]}
        require(isinstance(data["version"], str) and re.fullmatch(r"[A-Za-z0-9 ._-]{1,64}", data["version"]))
        require(data["model"] == self.model and set(files) == set(FILES) and len(data["files"]) == len(FILES))
        for file in files.values():
            for item in (file, *file["parts"]):
                require(type(item["size"]) is int and 0 < item["size"] < 1 << 32 and re.fullmatch(r"[0-9a-f]{64}", item["sha256"]))
            require(file["parts"] and sum(p["size"] for p in file["parts"]) == file["size"])
        require(sum(f["size"] for f in files.values()) <= SYSTEM_SIZE // 3)  # old and new side by side
        return data["version"], files

    def part(self, part, out, start, progress):
        """One part at `start` in the open file. Tries again from its beginning."""
        for attempt in range(4):
            out.seek(start)
            out.truncate()
            hasher, done = hashlib.sha256(), 0
            try:
                with self.get(part["sha256"]) as source:
                    while done <= part["size"] and (block := source.read(BLOCK)):
                        hasher.update(block)
                        out.write(block)
                        done += len(block)
                        progress(start + min(done, part["size"]))
                if (done, hasher.hexdigest()) == (part["size"], part["sha256"]):
                    return
            except (WrongCode, NotReady):
                break  # a newer version replaced this one, or the code changed
            except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError):
                pass
            if attempt < 3:
                time.sleep(5 * attempt)
        raise ValueError("The download stopped or did not arrive correctly. Run setup again to go on from here.")

    def fetch(self, file, root, progress=lambda done: None):
        """Download beside the old file, keeping good parts of an earlier try."""
        dest = Path(root) / file["name"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        new = dest.with_suffix(".NEW")
        with open(new, "r+b" if new.exists() else "w+b") as out:
            start, kept = 0, True
            for part in file["parts"]:
                if kept:
                    out.seek(start)
                    kept = hashlib.sha256(out.read(part["size"])).hexdigest() == part["sha256"]
                if not kept:
                    self.part(part, out, start, progress)
                start += part["size"]
            out.truncate(start)
            out.flush()
            fcntl.fcntl(out.fileno(), fcntl.F_FULLFSYNC)
        with open(new, "rb") as f:
            fcntl.fcntl(f.fileno(), fcntl.F_NOCACHE, 1)
            if hashlib.file_digest(f, "sha256").hexdigest() != file["sha256"]:
                f.close()
                new.unlink()
                raise ValueError(f"{file['name']} was not saved correctly. Run setup again.")
        return new, dest


def copy(name, source, root):
    data = (Path(source) / name).read_bytes()
    dest = Path(root) / name
    temp = dest.with_suffix(".NEW")
    with open(temp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    temp.replace(dest)


def write_text(root, name, text):
    path = Path(root) / name
    with open(path, "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())


def time_zone(link="/etc/localtime"):
    """The Mac's zone name, such as America/New_York, and its minutes from UTC."""
    import datetime
    name = os.path.realpath(link).partition("/zoneinfo/")[2]
    name = re.sub(r"^(posix|right|default)/", "", name)
    offset = datetime.datetime.now().astimezone().utcoffset()
    return (name if re.fullmatch(r"[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*", name) else None), int(offset.total_seconds() // 60)


def point_startup(efi_root, uuid, package="os/unos-boot.zip"):
    """Put our startup program on its partition, with the ID of UNOS's partition."""
    folder = Path(efi_root) / "m1n1"
    current = folder / "boot.bin"
    require(folder.is_dir() and not folder.is_symlink() and current.is_file() and not current.is_symlink())
    new = folder / "boot.new"
    # m1n1 stage 1 adds its own settings straight after this file, then the zeros
    # that end the list. Zeros here would hide stage 1's settings.
    with zipfile.ZipFile(package) as pkg:
        data = pkg.read("esp/m1n1/boot.bin")
    data += f"{VARIABLE}={uuid}\n".encode()
    with open(new, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    require(new.read_bytes() == data)
    if current.read_bytes() == data:
        new.unlink()
        return
    old = folder / "boot.old"
    old.unlink(missing_ok=True)
    current.rename(old)
    try:
        new.rename(current)
    except OSError:
        old.rename(current)
        raise
    require(current.read_bytes() == data)
