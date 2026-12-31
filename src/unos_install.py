# SPDX-License-Identifier: MIT
"""Identify UNOS from its mounted System volume. Never infer ownership from a label."""
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile
from uuid import UUID
from unos_space import TOLERANCE, STUB_SIZE, EFI_SIZE, MIN_INSTALL_FREE

MARKER = "unos-setup.json"
RESOURCES = "Finish Installation.app/Contents/Resources"


@dataclass(frozen=True)
class Identity:
    name: str
    uuid: str
    type: str
    size: int
    offset: int

    @classmethod
    def of(cls, part):
        return cls(part.name, str(UUID(part.uuid)), part.type, part.size, part.offset)

    @property
    def end(self):
        return self.offset + self.size


@dataclass(frozen=True)
class Pending:
    after: str
    offset: int
    size: int
    stub: Identity | None = None
    efi: Identity | None = None
    creating: str | None = None
    removing: bool = False


@dataclass(frozen=True)
class Install:
    format_version: int
    installer_version: str
    vgid: str
    efi_uuid: str
    created: str
    stub: Identity
    efi: Identity
    removing: bool = False

    def write(self, folder):
        path = Path(folder) / MARKER
        with tempfile.NamedTemporaryFile("w", dir=folder, delete=False) as f:
            json.dump(asdict(self), f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        Path(f.name).replace(path)


def mark(osi, efi, mount, version):
    record = Install(1, version, str(UUID(osi.vgid)), str(UUID(efi.uuid)),
                     datetime.now(timezone.utc).isoformat(),
                     Identity.of(osi.partition), Identity.of(efi))
    # The System marker commits ownership only after the EFI copy is complete.
    record.write(mount)
    record.write(Path(osi.system) / RESOURCES)


def identify(osi, parts):
    if not osi.stub or not osi.system:
        return None
    try:
        path = Path(osi.system) / RESOURCES / MARKER
        if path.is_symlink() or path.stat().st_size > 4096:
            return None
        obj = json.loads(path.read_text())
        record = Install(**dict(obj, stub=Identity(**obj["stub"]), efi=Identity(**obj["efi"])))
        record = locate(parts, record)
        if (type(record.format_version) is not int or record.format_version != 1
                or not isinstance(record.installer_version, str) or not record.installer_version
                or type(record.removing) is not bool or not datetime.fromisoformat(record.created).tzinfo
                or record.vgid != str(UUID(osi.vgid))
                or record.efi_uuid != str(UUID(record.efi.uuid))
                or record.stub != Identity.of(osi.partition)):
            return None
        validate_pair(parts, record)
        return record
    except (AttributeError, OSError, KeyError, TypeError, ValueError, RecursionError):
        return None


def require(condition):
    if not condition:
        raise ValueError("The partitions do not match the UNOS record. Setup stopped.")


def locate(parts, record):
    """Follow partitions by unique ID. macOS may number them differently after a restart."""
    real = [p for p in parts if not p.free]
    found = {}
    for key in ("stub", "efi"):
        old = getattr(record, key)
        live = [Identity.of(p) for p in real if old and str(UUID(p.uuid)) == old.uuid]
        if live:
            # Everything except the number must still match.
            require(len(live) == 1 and replace(live[0], name=old.name) == old)
            found[key] = live[0]
    if isinstance(record, Pending):
        if record.creating == "stub":
            area = [p.name for p in parts if p.free and (p.offset, p.size) == (record.offset, record.size)]
            found["after"] = area[0] if area else record.after
        elif "stub" in found:
            index = [p.name for p in real].index(found["stub"].name)
            require(index > 0)
            found["after"] = real[index - 1].name
    return replace(record, **found)


def resolve_creation(parts, record):
    """Only undo an intent when the live map proves the attempted space is free."""
    require(record.removing is False and record.efi is None)
    require(type(record.offset) is int and type(record.size) is int and record.size >= MIN_INSTALL_FREE)
    require(all(a.offset + a.size <= b.offset for a, b in zip(parts, parts[1:])))
    if record.creating == "stub":
        require(record.stub is None)
        require(any(p.free and p.name == record.after and p.offset == record.offset
                    and p.size == record.size for p in parts))
        return None

    require(record.creating == "efi" and record.stub is not None)
    stub_only = replace(record, creating=None)
    validate_pair(parts, stub_only)
    end = record.offset + record.size
    cursor = record.stub.end
    for p in parts:
        if p.free and p.offset == cursor:
            cursor += p.size
            if cursor >= end:
                return stub_only
    raise ValueError("Could not verify the remaining free space.")


def validate_pair(parts, record):
    stub, efi = record.stub, record.efi
    real = [p for p in parts if not p.free]
    names = [p.name for p in real]
    ids = [str(UUID(p.uuid)) for p in real]
    require(len(names) == len(set(names)) and len(ids) == len(set(ids)))
    pending = isinstance(record, Pending)
    if pending:
        require(record.creating is None and stub is not None and type(record.removing) is bool)
        require(type(record.offset) is int and type(record.size) is int and record.size >= MIN_INSTALL_FREE)
        before = real[names.index(record.after)]
        require(names.index(stub.name) == names.index(record.after) + 1)
        # A reported alignment gap may precede the selected free entry.
        before_end = before.offset + before.size
        require(before_end <= record.offset <= stub.offset <= before_end + TOLERANCE)
        require(abs(stub.size - STUB_SIZE) <= TOLERANCE and (efi or stub).end <= record.offset + record.size)
        # Nothing else may have been created in the selected free area.
        require(all(p.name == stub.name or (efi and str(UUID(p.uuid)) == efi.uuid)
                    for p in real if record.offset <= p.offset < record.offset + record.size))
        if efi:
            require(abs(efi.size - EFI_SIZE) <= TOLERANCE)
    else:
        require(record.efi_uuid == str(UUID(efi.uuid)))
    require(all(a.offset + a.size <= b.offset for a, b in zip(parts, parts[1:])))
    require(real and real[0].type in ("Apple_APFS_ISC", "EFI"))
    disk = real[0].name.rsplit("s", 1)[0]
    for p in (stub, efi) if efi else (stub,):
        require(re.fullmatch(r"disk[0-9]+", disk) and
                re.fullmatch(disk + r"s[1-9][0-9]*", p.name) and
                p.name not in (real[0].name, disk + "s1") and
                type(p.size) is int and type(p.offset) is int and p.offset > 0)
    require(stub.type == "Apple_APFS" and 0 < stub.size <= 5_000_000_000)
    part = real[names.index(stub.name)]
    require(Identity.of(part) == stub)
    container = part.container
    require(container and container["DesignatedPhysicalStore"] == stub.name)
    require(len(container["PhysicalStores"]) == 1 and
            container["PhysicalStores"][0]["DeviceIdentifier"] == stub.name)
    groups = container["VolumeGroups"]
    roles = [v["Roles"] for v in container["Volumes"]]
    allowed = [["Data"], ["Preboot"], ["Recovery"], ["System"]]
    if pending:
        require(len(groups) <= 1 and all(r == [] or r in allowed for r in roles))
        if efi is None:
            return False
    else:
        require(len(groups) == 1 and str(UUID(groups[0]["APFSVolumeGroupUUID"])) == record.vgid)
        require(sorted(roles) == allowed)
    require(efi.type == "EFI" and 0 < efi.size <= 1_000_000_000)
    require(stub.uuid != efi.uuid and 0 <= efi.offset - stub.end <= TOLERANCE)
    require(not any(stub.end <= p.offset < efi.offset for p in real))
    if efi.uuid in ids:
        require(Identity.of(real[ids.index(efi.uuid)]) == efi)
        return True
    # Only a previously confirmed removal may resume without a live EFI. Its old
    # number may belong to another partition by now, so only the ID counts.
    require(record.removing and efi.uuid not in ids and vacant(parts, efi))
    return False


def vacant(parts, area):
    return any(p.free and p.offset <= area.offset and
               p.offset + p.size >= area.end for p in parts)


def plan(parts, record, mac, running):
    require(running and record is not None and mac.type == "Apple_APFS")
    require(record.stub and mac.uuid not in (record.stub.uuid, record.efi and record.efi.uuid))
    require(any(not p.free and p.name == mac.name and Identity.of(p) == mac for p in parts))
    has_efi = validate_pair(parts, record)
    commands = []
    if has_efi:
        commands.append(["eraseVolume", "free", "free", record.efi.name])
    # Without a replacement name, deleteContainer frees the physical store.
    commands.append(["apfs", "deleteContainer", record.stub.name])
    return commands


def reclaim(parts, record, mac):
    if (0 <= record.stub.offset - mac.end <= TOLERANCE
            and not any(not p.free and mac.end <= p.offset < (record.efi or record.stub).end for p in parts)
            and vacant(parts, record.stub) and (not record.efi or vacant(parts, record.efi))
            and any(not p.free and p.name == mac.name and Identity.of(p) == mac for p in parts)):
        return [["apfs", "resizeContainer", mac.name, "0"]]
    return []


def begin_removal(record, system):
    pending = replace(record, removing=True)
    pending.write(Path(system) / RESOURCES)
    return pending
