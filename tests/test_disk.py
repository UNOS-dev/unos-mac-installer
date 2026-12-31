# SPDX-License-Identifier: MIT
import contextlib
import io
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import main
from unittest.mock import Mock, patch
from uuid import uuid4
import zipfile

import test_removal
import unos_disk as d
import unos_install as u
import unos_trackpad
from diskutil import DiskUtil, Partition
from main import InstallerMain
from unos_space import EFI_SIZE, STUB_SIZE


class FakeDisk:
    """Enough of diskutil to add and erase partitions in one table."""
    addPartition = DiskUtil.addPartition

    def __init__(self, table, mounts):
        self.table, self.mounts, self.commands, self.fail = table, mounts, [], None
        self.list = {"AllDisks": [p.name for p in table]}

    def get_list(self):
        pass

    def get_partitions(self, disk):
        return self.table

    def get_partition_info(self, name, refresh_apfs=False):
        return next(p for p in self.table if p.name == name and not p.free)

    def remount_rw(self, target):
        pass

    def mount(self, name):
        return str(self.mounts[next(p.uuid for p in self.table if p.name == name and not p.free)])

    def get(self, *args):
        return {"FilesystemType": "msdos"}

    def action(self, *args, **_):
        self.commands.append(args)
        if self.fail == args[0]:
            raise KeyboardInterrupt
        if args[0] == "addPartition":
            i = next(i for i, p in enumerate(self.table) if p.free and p.name == args[1])
            area, size = self.table[i], int(args[4])
            new = Partition("disk0s9", area.offset, size, False, args[2].strip("%"), str(uuid4()))
            self.mounts[new.uuid] = self.mounts["new"]
            self.table[i:i + 1] = [new, replace(area, name="disk0s9", offset=area.offset + size, size=area.size - size)]
            if self.fail == "after":
                raise KeyboardInterrupt
        elif args[0] in ("eraseVolume", "apfs"):
            name = args[-1]
            i = next(i for i, p in enumerate(self.table) if p.name == name and not p.free)
            self.table[i] = replace(self.table[i], name=self.table[i - 1].name, free=True, type=None, uuid=None)
            for j in (i, i - 1):  # merge neighbouring free space, as the real map shows it
                if j >= 0 and j + 1 < len(self.table) and self.table[j].free and self.table[j + 1].free:
                    self.table[j:j + 2] = [replace(self.table[j], size=self.table[j].size + self.table[j + 1].size)]


class InternalDisk(test_removal.Removal):
    def setUp(self):
        super().setUp()
        root = Path(self.osi.system)
        self.efi_root, self.unos_root, self.stick = (root / n for n in ("efi", "unos", "stick"))
        for path in (self.efi_root / "m1n1", self.efi_root / "UNOS", self.unos_root, self.stick / "EFI/BOOT"):
            path.mkdir(parents=True)
        (self.efi_root / "m1n1/boot.bin").write_bytes(b"old startup")
        (self.efi_root / "UNOS/TPMTFW-J414C.BIN").write_bytes(b"trackpad")
        (self.stick / d.LOADER).write_bytes(b"loader" * 1000)
        (self.stick / "UNOSAPPS.IMG").write_bytes(b"apps" * (1 << 19))
        (self.stick / "MACHINE.DTB").write_bytes(b"private")
        free = Partition(self.efi.name, self.efi.offset + self.efi.size, 9_000_000_000, True, None)
        self.table[-1].offset += free.size
        self.table.insert(-1, free)
        self.before = [replace(p) for p in self.table]
        self.dutil = FakeDisk(self.table, {self.efi.uuid: self.efi_root, "new": self.unos_root})
        self.setup = Mock()
        self.setup.dutil, self.setup.parts, self.setup.refresh = self.dutil, self.table, lambda: self.table
        self.setup.yesno.return_value = True
        self.enterContext(contextlib.chdir(root))
        Path("os").mkdir()
        with zipfile.ZipFile("os/unos-boot.zip", "w") as pkg:
            pkg.writestr("esp/m1n1/boot.bin", b"new startup")
        self.enterContext(patch.object(unos_trackpad, "usb_roots", lambda _: iter([self.stick])))
        self.newfs = self.enterContext(patch("unos_disk.unos_run.run"))
        self.enterContext(patch("main.unos_run.check"))
        self.enterContext(patch("diskutil.unos_run.check"))

    def add(self):
        return InstallerMain.action_disk(self.setup, self.osi, self.record)

    def state(self):
        return d.identify(self.osi.system, self.record, self.table)

    def test_add_update_remove(self):
        self.add()
        disk = self.state()
        self.assertEqual((disk.state, disk.part.name), ("ready", "disk0s9"))
        self.assertEqual(self.newfs.call_args.args[0][-1], "/dev/rdisk0s9")
        for name in d.FILES:
            self.assertEqual((self.unos_root / name).read_bytes(), (self.stick / name).read_bytes())
        self.assertEqual((self.unos_root / "TPMTFW-J414C.BIN").read_bytes(), b"trackpad")
        self.assertTrue((self.unos_root / "UTC-OFFSET.TXT").exists())
        self.assertFalse((self.unos_root / "MACHINE.DTB").exists())
        self.assertEqual((self.efi_root / "m1n1/boot.bin").read_bytes(),
                         b"new startup" + f"chosen.unos,system-partition={disk.part.uuid}\n".encode())
        self.assertEqual((self.efi_root / "m1n1/boot.old").read_bytes(), b"old startup")
        # Updating keeps the partition, its settings, and never formats again.
        (self.unos_root / "UNOS-SET.BIN").write_bytes(b"settings")
        (self.stick / d.LOADER).write_bytes(b"newer")
        commands = len(self.dutil.commands)
        self.add()
        self.assertEqual((self.unos_root / d.LOADER).read_bytes(), b"newer")
        self.assertEqual((self.unos_root / "UNOS-SET.BIN").read_bytes(), b"settings")
        self.assertEqual((len(self.dutil.commands), self.newfs.call_count), (commands, 1))
        self.remove()

    def remove(self):
        setup = self.setup
        setup.sysinfo.boot_mode, setup.sysinfo.boot_uuid = "macOS", "running"
        setup.cur_os = SimpleNamespace(partition=self.table[1], stub=False, vgid="running", system="/")
        setup.yesno.return_value = False
        record = u.identify(self.osi, self.table)
        start = len(self.dutil.commands)
        with patch("main.input_prompt", return_value="remove UNOS"):
            InstallerMain.remove(setup, [(self.osi, record)])
        self.assertEqual([c[-1] for c in self.dutil.commands[start:] if c[0] != "unmount"], ["disk0s9", "disk0s7", "disk0s6"])
        others = [p for p in self.before if not p.free and p.uuid not in (self.stub.uuid, self.efi.uuid)]
        self.assertEqual([p for p in self.table if not p.free], others)

    def test_interrupted(self):
        self.dutil.fail = "addPartition"
        with self.assertRaises(KeyboardInterrupt):
            self.add()
        self.assertEqual((self.state().state, self.state().part), ("creating", None))
        self.dutil.fail = "after"
        with self.assertRaises(KeyboardInterrupt):
            self.add()
        self.assertEqual((self.state().state, self.state().part.name), ("creating", "disk0s9"))
        self.assertEqual((self.efi_root / "m1n1/boot.bin").read_bytes(), b"old startup")
        # It is ours, so setup finishes it without a second partition.
        self.dutil.fail = None
        self.dutil.get = lambda *_: {}
        with patch("unos_disk.copy", side_effect=OSError), self.assertRaises(OSError):
            self.add()
        self.assertEqual((self.efi_root / "m1n1/boot.bin").read_bytes(), b"old startup")
        self.add()
        self.assertEqual(self.state().state, "ready")
        self.assertEqual(sum(p.type == d.TYPE for p in self.table), 1)

    def test_someone_elses_partition(self):
        """A partition in the free space that setup did not make is never used."""
        foreign = Partition("disk0s9", self.efi.offset + self.efi.size, d.SYSTEM_SIZE, False, d.TYPE, str(uuid4()))
        i = next(i for i, p in enumerate(self.table) if p.free)
        self.table[i:i + 1] = [foreign]
        self.assertIsNone(self.state())
        self.assertIsNone(d.space(self.table, self.record))
        with self.assertRaises(ValueError):
            self.add()
        self.assertEqual(self.dutil.commands, [])

    def test_changed_partition_refused(self):
        self.add()
        i = next(i for i, p in enumerate(self.table) if p.type == d.TYPE)
        good = self.table[i]
        for change in (dict(uuid=str(uuid4())), dict(size=good.size - (1 << 20)), dict(type="EFI"), dict(offset=good.offset + 4096)):
            self.table[i] = replace(good, **change)
            with self.assertRaises(ValueError, msg=change):
                self.state()
        self.table[i] = replace(good, name="disk0s4")  # a new number alone is fine
        self.assertEqual(self.state().part.name, "disk0s4")

    def test_stick_must_be_complete(self):
        (self.stick / "UNOSAPPS.IMG").unlink()
        with self.assertRaises(ValueError):
            self.add()
        self.assertEqual(self.dutil.commands, [])


# The inherited removal tests already run in their own file.
for name in dir(test_removal.Removal):
    if name.startswith("test_") and name not in vars(InternalDisk):
        setattr(InternalDisk, name, None)
del name

if __name__ == "__main__":
    main()
