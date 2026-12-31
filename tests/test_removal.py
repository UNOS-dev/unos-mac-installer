# SPDX-License-Identifier: MIT
import contextlib
import io
import os
from dataclasses import replace
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import unos_install as u
import unos_journal as journal
from diskutil import Partition
from main import InstallerMain
from unos_space import EFI_SIZE, STUB_SIZE, MIN_INSTALL_FREE, TOLERANCE


class Removal(unittest.TestCase):
    def setUp(self):
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.enterContext(patch.object(journal, "PATH", root / "journal/pending.json"))
        self.enterContext(patch.object(journal, "OWNER", os.geteuid()))
        (root / u.RESOURCES).mkdir(parents=True)
        self.path = root / u.RESOURCES / u.MARKER
        self.table = []
        offset = 20480
        for i, (kind, label, size) in enumerate([
            ("Apple_APFS_ISC", "ISC", EFI_SIZE),
            ("Apple_APFS", "macOS", 100_000_000_000),
            ("Apple_APFS", "Asahi", STUB_SIZE),
            ("EFI", "Asahi 1", EFI_SIZE),
            ("EFI", "Asahi 2", EFI_SIZE),
            ("Apple_APFS", "UNOS", STUB_SIZE),
            ("EFI", "EFI - UNOS", EFI_SIZE),
            ("Apple_APFS_Recovery", "Recovery", 5_000_000_000)
        ], 1):
            name = f"disk0s{i}"
            container = dict(DesignatedPhysicalStore=name, PhysicalStores=[dict(DeviceIdentifier=name)],
                             VolumeGroups=[dict(APFSVolumeGroupUUID=str(uuid4()))],
                             Volumes=[dict(Roles=[r]) for r in ("Data", "System", "Recovery", "Preboot")])
            self.table.append(Partition(name, offset, size, False, kind, str(uuid4()),
                                        label=label, container=container if kind == "Apple_APFS" else None))
            offset += size
        self.stub, self.efi = self.table[5:7]
        self.osi = SimpleNamespace(stub=True, system=str(root), partition=self.stub, label="UNOS",
                                   vgid=self.stub.container["VolumeGroups"][0]["APFSVolumeGroupUUID"])
        self.mac = u.Identity.of(self.table[1])
        u.mark(self.osi, self.efi, root, "test")
        self.assertEqual(self.path.read_bytes(), (root / u.MARKER).read_bytes())
        self.record = u.identify(self.osi, self.table)
        self.assertIsNotNone(self.record)

    def test_only_ours(self):
        self.assertEqual(u.plan(self.table, self.record, self.mac, True), [
            ["eraseVolume", "free", "free", "disk0s7"], ["apfs", "deleteContainer", "disk0s6"]])
        other = self.table[2]
        self.osi.partition = other
        self.osi.vgid = other.container["VolumeGroups"][0]["APFSVolumeGroupUUID"]
        self.assertIsNone(u.identify(self.osi, self.table))
        with self.assertRaises(ValueError):
            u.plan(self.table, None, self.mac, True)

    def test_marker(self):
        original = self.path.read_text()
        self.path.unlink()
        self.assertIsNone(u.identify(self.osi, self.table))
        for bad in ["", "{", "null", "[]", "{}"] + [
                json.dumps(dict(json.loads(original), **{key: value}))
                for key, value in [("vgid", str(uuid4())), ("efi_uuid", str(uuid4())),
                                   ("format_version", 2), ("created", "bad"), ("removing", 1)]]:
            self.path.write_text(bad)
            self.assertIsNone(u.identify(self.osi, self.table))

    def test_mismatches(self):
        for index in (1, 5, 6):
            part = self.table[index]
            for key, value in (("size", part.size+1), ("offset", part.offset+1), ("uuid", str(uuid4())),
                               ("name", "disk0s99"), ("type", "Apple_APFS_ISC"), ("type", "Apple_APFS_Recovery")):
                table = self.table.copy()
                table[index] = replace(part, **{key: value})
                with self.subTest(index=index, key=key), self.assertRaises(ValueError):
                    u.plan(table, self.record, self.mac, True)
        for mac, running in ((self.mac, False), (self.record.stub, True)):
            with self.assertRaises(ValueError):
                u.plan(self.table, self.record, mac, running)
        self.stub.container["Volumes"].append(dict(Roles=[]))
        with self.assertRaises(ValueError):
            u.plan(self.table, self.record, self.mac, True)

    def test_caps_and_first_slot(self):
        for index, name, change in [(5, "stub", dict(size=5_000_000_001)),
                                    (6, "efi", dict(size=1_000_000_001)),
                                    (6, "efi", dict(name="disk0s1"))]:
            table = self.table.copy()
            table[index] = replace(table[index], **change)
            record = replace(self.record, **{name: u.Identity.of(table[index])})
            with self.assertRaises(ValueError):
                u.plan(table, record, self.mac, True)

    def test_resume(self):
        self.table[6] = replace(self.efi, name=self.stub.name, free=True, type=None, uuid=None)
        self.assertIsNone(u.identify(self.osi, self.table))
        pending = u.begin_removal(self.record, self.osi.system)
        self.assertEqual(u.identify(self.osi, self.table), pending)
        self.assertEqual(u.plan(self.table, pending, self.mac, True), [["apfs", "deleteContainer", "disk0s6"]])
        self.table[6].size -= 1
        self.assertIsNone(u.identify(self.osi, self.table))

    def test_adjacency(self):
        self.table[5:7] = [replace(self.stub, free=True, size=STUB_SIZE + EFI_SIZE)]
        self.assertEqual(u.reclaim(self.table, self.record, self.mac), [])
        mac = replace(self.table[1], size=self.stub.offset-self.mac.offset)
        self.table[1:5] = [mac]
        self.assertEqual(u.reclaim(self.table, self.record, u.Identity.of(mac)),
                         [["apfs", "resizeContainer", "disk0s2", "0"]])

    def test_confirmation_and_reread(self):
        setup = Mock()
        setup.sysinfo.boot_mode = "macOS"
        setup.sysinfo.boot_uuid = "running"
        setup.cur_os = SimpleNamespace(partition=self.table[1], stub=False, vgid="running", system="/")
        setup.parts = self.table
        setup.refresh.return_value = self.table[:-2]
        with patch("main.input_prompt", return_value="yes"):
            InstallerMain.remove(setup, [(self.osi, self.record)])
        setup.refresh.assert_not_called()
        with patch("main.input_prompt", return_value="remove UNOS"), self.assertRaises(ValueError):
            InstallerMain.remove(setup, [(self.osi, self.record)])
        setup.bless.assert_not_called()
        setup.dutil.action.assert_not_called()

    def test_full_fake_removal(self):
        setup = Mock()
        setup.sysinfo.boot_mode = "macOS"
        setup.sysinfo.boot_uuid = "running"
        setup.cur_os = SimpleNamespace(partition=self.table[1], stub=False, vgid="running", system="/")
        setup.parts = self.table
        after_efi = self.table.copy()
        after_efi[6] = replace(self.efi, free=True, uuid=None, type=None, name=self.stub.name)
        after_both = self.table.copy()
        after_both[5:7] = [replace(self.stub, free=True, size=STUB_SIZE + EFI_SIZE)]
        setup.refresh.side_effect = [self.table, self.table, self.table, after_efi, after_both]
        with patch("main.input_prompt", return_value="remove UNOS"):
            InstallerMain.remove(setup, [(self.osi, self.record)])
        setup.bless.assert_called_once_with(setup.cur_os)
        self.assertEqual([c.args for c in setup.dutil.action.call_args_list], [
            ("eraseVolume", "free", "free", "disk0s7"), ("apfs", "deleteContainer", "disk0s6")])
        setup.yesno.assert_not_called()

    def test_menu_free_space_and_foreign_stub(self):
        setup = Mock()
        setup.sysinfo.boot_mode = "macOS"
        setup.sysinfo.boot_uuid = "running"
        setup.choice.return_value = "q"
        for part in self.table:
            part.os = []
        self.table[1].os = [SimpleNamespace(stub=False, vgid="running", version="14", partition=self.table[1], system="/")]
        self.table[2].os = [SimpleNamespace(stub=True, system=self.osi.system,
                                           partition=self.table[2], vgid=str(uuid4()))]
        free = Partition(self.efi.name, self.efi.offset + self.efi.size, MIN_INSTALL_FREE, True, None)
        self.table[-1].offset += free.size
        self.table.insert(-1, free)
        with patch("main.diskutil.DiskUtil") as disk, patch("main.osenum.OSEnum"):
            disk.return_value.get_partitions.return_value = self.table
            disk.return_value.find_system_disk.return_value = "disk0"
            InstallerMain.main_loop(setup)
            self.assertEqual(set(setup.choice.call_args.args[1]), {"f", "q"})
            self.osi.m1n1_ver = "old"
            self.osi.sys_vol_bootable = True
            self.stub.os = [self.osi]
            InstallerMain.main_loop(setup)
            self.assertEqual(set(setup.choice.call_args.args[1]), {"f", "x", "m", "v", "t", "q"})
            free.size -= 1
            InstallerMain.main_loop(setup)
            self.assertIn("r", setup.choice.call_args.args[1])

    def pending_area(self):
        self.table[-1].offset = self.stub.offset + MIN_INSTALL_FREE
        return Partition("disk0s5", self.stub.offset, MIN_INSTALL_FREE, True, None)

    def renumber(self, names):
        """What a restart did on the first real Mac: same partitions, other numbers."""
        for part, name in zip([p for p in self.table if not p.free], names, strict=True):
            part.name = f"disk0s{name}"
            if part.container:
                part.container.update(DesignatedPhysicalStore=part.name,
                                      PhysicalStores=[dict(DeviceIdentifier=part.name)])

    def test_restart_renumbers(self):
        self.renumber([1, 2, 3, 4, 5, 7, 8, 6])
        record = u.identify(self.osi, self.table)
        self.assertEqual((record.stub.name, record.efi.name), ("disk0s7", "disk0s8"))
        self.assertEqual(u.plan(self.table, record, self.mac, True), [
            ["eraseVolume", "free", "free", "disk0s8"], ["apfs", "deleteContainer", "disk0s7"]])
        for part, field, value in ((self.stub, "size", STUB_SIZE + 1), (self.efi, "offset", self.efi.offset + 1),
                                   (self.efi, "uuid", str(uuid4())), (self.stub, "type", "EFI")):
            before = getattr(part, field)
            setattr(part, field, value)
            self.assertIsNone(u.identify(self.osi, self.table))
            setattr(part, field, before)

    def test_restart_during_removal(self):
        u.begin_removal(self.record, self.osi.system)
        gap = replace(self.efi, free=True, type=None, uuid=None)
        self.table[6] = gap
        # The recovery partition now has the number the removed EFI used to have.
        self.renumber([1, 2, 3, 4, 5, 6, 7])
        gap.name = self.stub.name
        record = u.identify(self.osi, self.table)
        self.assertEqual(u.plan(self.table, record, self.mac, True), [["apfs", "deleteContainer", "disk0s6"]])
        # Here the APFS partition itself has that number.
        self.renumber([1, 2, 3, 4, 5, 7, 8])
        record = u.identify(self.osi, self.table)
        self.assertEqual(u.plan(self.table, record, self.mac, True), [["apfs", "deleteContainer", "disk0s7"]])

    def test_restart_during_setup(self):
        area = self.pending_area()
        j = journal.Journal(area)
        j.before(area.name, self.stub.type)
        # Nothing was created. Only the number before the free space changed.
        parts = self.table[:5] + [area, self.table[7]]
        parts[4].name = area.name = "disk0s9"
        self.assertIsNone(u.resolve_creation(parts, u.locate(parts, journal.read())))
        parts[4].name = area.name = "disk0s5"
        j.after(self.stub)
        self.table.pop(6)
        self.renumber([1, 2, 3, 4, 7, 8, 6])
        setup = self.scan_pending(self.table)
        self.assertEqual(set(setup.choice.call_args.args[1]), {"c", "q"})
        saved = journal.read()
        self.assertEqual((saved.after, saved.stub.name), ("disk0s7", "disk0s8"))
        self.assertEqual(u.plan(self.table, saved, self.mac, True), [["apfs", "deleteContainer", "disk0s8"]])

    def test_journal_lifecycle(self):
        area = self.pending_area()
        j = journal.Journal(area)
        with patch("os.fsync", wraps=os.fsync) as sync:
            j.before(area.name, self.stub.type)
            self.assertEqual(sync.call_count, 2)
        self.assertEqual(journal.PATH.stat().st_mode & 0o777, 0o644)
        self.assertEqual(journal.PATH.parent.stat().st_mode & 0o777, 0o755)
        self.assertEqual(journal.PATH.stat().st_uid, os.geteuid())
        for part in (self.stub, self.efi):
            with self.assertRaises(ValueError):
                u.plan(self.table, journal.read(), self.mac, True)
            j.after(part)
            self.assertEqual(j.record, journal.read())
            if part is self.stub:
                j.before(self.stub.name, "EFI")
        self.assertEqual(u.plan(self.table, j.record, self.mac, True),
                         u.plan(self.table, self.record, self.mac, True))
        with self.assertRaisesRegex(ValueError, "verify"):
            j.finish(None)
        self.assertEqual(journal.read(), j.record)
        j.finish(u.identify(self.osi, self.table))
        self.assertFalse(journal.PATH.exists())

    def test_partial_roles_and_safeguards(self):
        area = self.pending_area()
        pending = u.Pending(area.name, area.offset, area.size, self.record.stub)
        with self.assertRaises(ValueError):  # unexpected unrecorded EFI
            u.plan(self.table, pending, self.mac, True)
        self.table.pop(6)
        ct = self.stub.container
        ct["VolumeGroups"] = []
        for roles in ([], [[]], [["Data"]], [["Preboot"], ["System"], ["Recovery"]]):
            ct["Volumes"] = [dict(Roles=r) for r in roles]
            self.assertEqual(u.plan(self.table, pending, self.mac, True),
                             [["apfs", "deleteContainer", self.stub.name]])
        for groups, roles in (([{}, {}], []), ([], ["VM"]), ([{}], ["Data", "Backup"])):
            ct.update(Volumes=[dict(Roles=roles)], VolumeGroups=groups)
            with self.assertRaises(ValueError):
                u.plan(self.table, pending, self.mac, True)
        ct.update(Volumes=[], VolumeGroups=[])
        for field, value in (("name", "disk0s8"), ("uuid", str(uuid4())), ("offset", self.stub.offset+1),
                             ("type", "Apple_APFS_ISC"), ("size", STUB_SIZE-1)):
            bad = replace(pending, stub=replace(pending.stub, **{field: value}))
            with self.assertRaises(ValueError):
                u.plan(self.table, bad, self.mac, True)

    def test_gap_and_adjusted_size(self):
        from diskutil import DiskUtil
        area = self.pending_area()
        self.stub.offset += TOLERANCE
        self.stub.size += TOLERANCE
        self.efi.offset += 3*TOLERANCE
        self.efi.size += TOLERANCE
        disk = Mock()
        disk.journal = journal.Journal(area)
        disk.list = {"AllDisks": [area.name]}
        disk.get_partitions.return_value = self.table
        for part, after, fmt, size in [(self.stub, area.name, "apfs", STUB_SIZE),
                                       (self.efi, self.stub.name, "%EFI%", EFI_SIZE)]:
            disk.get_partition_info.return_value = part
            DiskUtil.addPartition(disk, after, fmt, "fake", size)
        self.assertEqual(len(u.plan(self.table, journal.read(), self.mac, True)), 2)
        record = replace(self.record, stub=u.Identity.of(self.stub), efi=u.Identity.of(self.efi))
        self.assertEqual(len(u.plan(self.table, record, self.mac, True)), 2)
        self.efi.size -= 1
        with self.assertRaises(ValueError):
            u.plan(self.table, record, self.mac, True)
        self.efi.offset += 1
        with self.assertRaises(ValueError):
            u.plan(self.table, replace(record, efi=u.Identity.of(self.efi)), self.mac, True)
        mac = replace(self.table[1], size=area.offset-self.mac.offset)
        self.assertTrue(u.reclaim([mac, area], record, u.Identity.of(mac)))
        blocker = replace(self.table[2], offset=area.offset, size=4096)
        self.assertFalse(u.reclaim([mac, blocker, area], record, u.Identity.of(mac)))

    def test_pending_menu_and_cleanup(self):
        area = self.pending_area()
        setup = Mock()
        setup.sysinfo.boot_mode = "macOS"
        setup.sysinfo.boot_uuid = "running"
        setup.choice.return_value = "c"
        for p in self.table:
            p.os = []
        self.table[1].os = [SimpleNamespace(stub=False, vgid="running", version="14",
                                            partition=self.table[1], system="/")]
        self.table.pop(6)
        j = journal.Journal(area)
        j.before(area.name, self.stub.type)
        with patch("main.diskutil.DiskUtil") as disk, patch("main.osenum.OSEnum"):
            disk.return_value.get_partitions.return_value = self.table
            disk.return_value.find_system_disk.return_value = "disk0"
            self.assertFalse(InstallerMain.main_loop(setup))
            setup.choice.assert_not_called()
            j.after(self.stub)
            self.stub.size += 1
            self.assertFalse(InstallerMain.main_loop(setup))
            setup.choice.assert_not_called()
            self.assertEqual(journal.read(), j.record)
            self.stub.size -= 1
            InstallerMain.main_loop(setup)
            setup.remove.assert_called_once_with([], j.record)
            self.assertEqual(setup.choice.call_args.args[1]["c"], "Clean up an unfinished UNOS setup")
            with patch("main.input_prompt", return_value="no"):
                InstallerMain.remove(setup, [], j.record)
            setup.bless.assert_not_called()
            setup.refresh.side_effect = [self.table]*3 + [self.table[:5]+[area,self.table[-1]]]
            with patch("main.input_prompt", return_value="remove UNOS"):
                InstallerMain.remove(setup, [], j.record)
            setup.dutil.action.assert_called_once_with("apfs", "deleteContainer", self.stub.name)
            self.assertIsNone(journal.read())

    def scan_pending(self, parts):
        setup = Mock()
        setup.sysinfo.boot_mode = "macOS"
        setup.sysinfo.boot_uuid = "running"
        setup.choice.return_value = "q"
        for part in parts:
            part.os = []
        parts[1].os = [SimpleNamespace(stub=False, vgid="running", version="14",
                                      partition=parts[1], system="/")]
        with patch("main.diskutil.DiskUtil") as disk, patch("main.osenum.OSEnum"):
            disk.return_value.get_partitions.return_value = parts
            disk.return_value.find_system_disk.return_value = "disk0"
            InstallerMain.main_loop(setup)
            disk.return_value.action.assert_not_called()
        return setup

    def test_refused_stub_creation(self):
        area = self.pending_area()
        j = journal.Journal(area)
        j.before(area.name, self.stub.type)
        for entries in ([replace(area, size=area.size-1)], [replace(area, offset=area.offset-1)],
                        [area, self.stub], [self.stub], []):
            with patch("main.p_warning") as warning:
                setup = self.scan_pending(self.table[:5]+entries+self.table[-1:])
                self.assertIn("https://unos.dev", warning.call_args.args[0])
            setup.choice.assert_not_called()
            self.assertEqual(journal.read(), j.record)
        with patch("main.p_message") as message:
            setup = self.scan_pending(self.table[:5]+[area]+self.table[-1:])
            self.assertIn("changed nothing", message.call_args_list[0].args[0])
        self.assertIsNone(journal.read())
        self.assertIn("f", setup.choice.call_args.args[1])

    def test_refused_efi_creation(self):
        area = self.pending_area()
        j = journal.Journal(area)
        j.before(area.name, self.stub.type)
        j.after(self.stub)
        j.before(self.stub.name, "EFI")
        rest = Partition(self.stub.name, j.record.stub.end, area.size-self.stub.size, True, None)
        for entries in ([self.stub], [self.stub, self.efi], [self.stub, rest, self.efi],
                        [replace(self.stub, uuid=str(uuid4())), rest],
                        [self.stub, replace(rest, size=rest.size-1)],
                        [self.stub, replace(rest, offset=rest.offset+1, size=rest.size-1)]):
            setup = self.scan_pending(self.table[:5]+entries+self.table[-1:])
            setup.choice.assert_not_called()
            self.assertEqual(journal.read(), j.record)
        parts = self.table[:6]+[rest]+self.table[-1:]
        setup = self.scan_pending(parts)
        self.assertIn("c", setup.choice.call_args.args[1])
        self.assertEqual(journal.read(), replace(j.record, creating=None))
        self.assertEqual(u.plan(parts, journal.read(), self.mac, True),
                         [["apfs", "deleteContainer", self.stub.name]])

    def test_explicit_alignment_entry(self):
        from diskutil import DiskUtil
        from osenum import OSEnum
        disk = Mock()
        disk.list = {"AllDisks": [self.stub.name]}
        for size in (TOLERANCE, TOLERANCE+1):
            gap = Partition(self.stub.name, self.record.stub.end, size, True, None)
            efi = replace(self.efi, offset=gap.offset+size)
            parts = self.table[:6]+[gap, efi, replace(self.table[-1], offset=efi.offset+efi.size)]
            disk.get_partitions.return_value = parts
            disk.get_partition_info.return_value = efi
            osi = SimpleNamespace(stub=True, attached_partitions=None)
            enum = Mock()
            enum.collect_part.side_effect = lambda p, inspect: p.os.append(osi) if p is self.stub else None
            OSEnum.collect(enum, parts)
            record = replace(self.record, efi=u.Identity.of(efi))
            if size == TOLERANCE:
                self.assertIs(DiskUtil.addPartition(disk, self.stub.name, "%EFI%", "fake", EFI_SIZE), efi)
                self.assertEqual(osi.attached_partitions, [efi])
                self.assertEqual(len(u.plan(parts, record, self.mac, True)), 2)
            else:
                with self.assertRaises(ValueError):
                    DiskUtil.addPartition(disk, self.stub.name, "%EFI%", "fake", EFI_SIZE)
                self.assertIsNone(osi.attached_partitions)
                with self.assertRaises(ValueError):
                    u.plan(parts, record, self.mac, True)
