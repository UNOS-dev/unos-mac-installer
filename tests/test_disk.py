# SPDX-License-Identifier: MIT
import contextlib
import hashlib
import io
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import main
import urllib.error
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


PASSED = """UNOS Mac steps that worked, 2
UNOS 0.1.0 build 0123abcd
Mac apple,j414c
Mac clock: try 1 is good
Mac keyboard: try 2 is good
Mac trackpad: way 6 did its work
Own tables: try 1 is good
Apps: try 1 is good
End
"""


class FakeServer:
    """Answers as the web program does. `broken` counts answers to cut short."""
    code, broken = "right", 0

    def __init__(self):
        self.asked, self.objects = [], {}
        self.release(b"loader" * 1000, b"apps" * 5000)

    def release(self, loader, apps):
        files = []
        for name, data in zip(d.FILES, (apps, b"licence texts", loader), strict=True):
            parts = [data[i:i + 7000] for i in range(0, len(data), 7000)]
            digest = lambda b: hashlib.sha256(b).hexdigest()
            self.objects.update({digest(p): p for p in parts})
            files.append(dict(name=name, size=len(data), sha256=digest(data), parts=[dict(sha256=digest(p), size=len(p)) for p in parts]))
        self.loader, self.apps = loader, apps
        self.manifest = dict(version="1.0", model="j414c", files=files)

    def __call__(self, request, timeout):
        name = request.full_url.removeprefix(d.SERVER + "/")
        self.asked.append(name)
        fail = lambda n: urllib.error.HTTPError(request.full_url, n, "", {}, None)
        if request.get_header("X-unos-code") != self.code:
            raise fail(401)
        if name == "j414c.json" and self.manifest:
            return io.BytesIO(json.dumps(self.manifest).encode())
        if name not in self.objects:
            raise fail(404)
        if self.broken:
            self.broken -= 1
            return io.BytesIO(self.objects[name][:100])
        return io.BytesIO(self.objects[name])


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
        self.server = FakeServer()
        self.enterContext(patch.object(d.Server.__init__, "__defaults__", (d.SERVER, self.server)))
        self.enterContext(patch("unos_disk.time.sleep"))
        self.typed = self.enterContext(patch("main.getpass.getpass", return_value="right"))
        (self.stick / "MACHINE.DTB").write_bytes(b"private")
        (self.stick / "UNOS-REPORT.TXT").write_bytes(b"old report")
        (self.stick / "UNOS-SET.BIN").write_bytes(b"from the stick")
        free = Partition(self.efi.name, self.efi.offset + self.efi.size, 9_000_000_000, True, None)
        self.table[-1].offset += free.size
        self.table.insert(-1, free)
        self.before = [replace(p) for p in self.table]
        self.dutil = FakeDisk(self.table, {self.efi.uuid: self.efi_root, "new": self.unos_root})
        (self.stick / "MACPARTS.TXT").write_text(PASSED)
        self.setup = Mock()
        self.setup.sysinfo.device_class = "j414cAP"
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
        self.assertEqual((self.unos_root / d.LOADER).read_bytes(), self.server.loader)
        self.assertEqual((self.unos_root / "UNOSAPPS.IMG").read_bytes(), self.server.apps)
        self.assertEqual((self.unos_root / "EFI/BOOT/LICENSES.TXT").read_bytes(), b"licence texts")
        self.assertEqual(list(self.unos_root.rglob("*.NEW")), [])
        self.assertEqual((self.unos_root / "TPMTFW-J414C.BIN").read_bytes(), b"trackpad")
        self.assertTrue((self.unos_root / "UTC-OFFSET.TXT").exists())
        self.assertFalse((self.unos_root / "MACHINE.DTB").exists())
        self.assertFalse((self.unos_root / "UNOS-REPORT.TXT").exists())
        self.assertIn("j414c", (self.unos_root / "MACPARTS.TXT").read_text())
        self.assertEqual((self.unos_root / "UNOS-SET.BIN").read_bytes(), b"from the stick")
        self.assertEqual((self.efi_root / "m1n1/boot.bin").read_bytes(),
                         b"new startup" + f"chosen.unos,system-partition={disk.part.uuid}\n".encode())
        self.assertEqual((self.efi_root / "m1n1/boot.old").read_bytes(), b"old startup")
        # Updating keeps the partition, its settings, and never formats again.
        (self.unos_root / "UNOS-SET.BIN").write_bytes(b"settings")
        # and need no stick, because UNOS has already run here.
        self.server.release(b"newer", self.server.apps)
        commands = len(self.dutil.commands)
        with patch.object(unos_trackpad, "usb_roots", lambda _: iter([])):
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
        with patch.object(d.Server, "fetch", side_effect=OSError), self.assertRaises(OSError):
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

    def test_stick_must_have_started_this_mac(self):
        self.assertTrue(d.ran_here(self.stick, "j414cap"))
        for text in (PASSED.replace("j414c", "j415"), PASSED.replace("j414c", "j414"), PASSED.replace("End\n", ""),
                     PASSED + "more\n", PASSED.replace("worked, 2", "worked, 1"), "\n".join(PASSED.splitlines()[:3] + ["End\n"]), "", None):
            path = self.stick / "MACPARTS.TXT"
            path.unlink() if text is None else path.write_text(text)
            self.assertFalse(self.add())
            self.assertEqual(self.dutil.commands, [])

    def test_steps_that_did_not_work(self):
        def drop(*names):
            return "".join(l for l in PASSED.splitlines(True) if not l.startswith(names))
        path = self.stick / "MACPARTS.TXT"
        path.write_text(drop("Mac keyboard"))
        self.assertFalse(self.add())
        self.assertEqual(self.dutil.commands, [])
        self.assertEqual(self.typed.call_count, 0)
        self.assertTrue(d.keyboard_ok(["Own tables: try 1 is good"], "J415AP"))
        steps = lambda: d.worked(self.stick, "j414cap")
        path.write_text(PASSED)
        self.assertEqual(d.limits(steps()), [])
        for names, count in ((["Mac trackpad"], 1), (["Own tables"], 1), (["Apps"], 1), (["Mac trackpad", "Apps"], 2)):
            path.write_text(drop(*names))
            self.assertEqual(len(d.limits(steps())), count)
        self.add()
        self.assertEqual(self.state().state, "ready")

    def test_code(self):
        self.typed.side_effect = ["wrong", "", "right"]
        self.add()
        self.assertEqual(self.state().state, "ready")
        self.assertNotIn("right", " ".join(self.server.asked))

    def test_refused_before_any_change(self):
        def refused(error=None):
            with self.assertRaises(error) if error else contextlib.nullcontext():
                self.assertFalse(self.add())
            self.assertEqual(self.dutil.commands, [])
            self.assertIsNone(self.state())
        self.typed.return_value = "wrong"
        refused()
        self.assertEqual(self.typed.call_count, 3)
        self.typed.return_value = "right"
        good = self.server.manifest
        self.server.manifest = None  # this model is not switched on
        refused()
        for change in (dict(model="j415"), dict(files=good["files"][:1]), dict(files=[dict(good["files"][0], name="../x"), *good["files"][1:]]),
                       dict(files=[dict(good["files"][0], size=5), *good["files"][1:]])):
            self.server.manifest = dict(good, **change)
            refused(ValueError)

    def test_broken_download(self):
        self.server.broken = 2
        self.add()
        self.assertEqual((self.unos_root / "UNOSAPPS.IMG").read_bytes(), self.server.apps)
        # A stop during an update leaves the old pair in place, and keeps good parts.
        old = self.server.loader, self.server.apps
        self.server.release(b"L" * 6000, b"new " * 5000)
        parts = [p["sha256"] for p in self.server.manifest["files"][0]["parts"]]
        lost = self.server.objects.pop(parts[2])
        with self.assertRaises(ValueError):
            self.add()
        self.assertEqual(((self.unos_root / d.LOADER).read_bytes(), (self.unos_root / "UNOSAPPS.IMG").read_bytes()), old)
        self.server.objects[parts[2]] = lost
        self.server.asked.clear()
        self.add()
        self.assertNotIn(parts[0], self.server.asked)
        self.assertEqual((self.unos_root / "UNOSAPPS.IMG").read_bytes(), self.server.apps)
        self.assertEqual(self.state().state, "ready")


# The inherited removal tests already run in their own file.
for name in dir(test_removal.Removal):
    if name.startswith("test_") and name not in vars(InternalDisk):
        setattr(InternalDisk, name, None)
del name

if __name__ == "__main__":
    main()
