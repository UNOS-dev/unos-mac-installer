# SPDX-License-Identifier: MIT
import ast
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
import zipfile
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))
import main
import m1n1
import unos_run
import unos_space as space
import unos_trackpad as trackpad
from osinstall import OSInstaller


class QuietCase(unittest.TestCase):
    def setUp(self):
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))


class Setup(QuietCase):
    def test_single_choice(self):
        data = json.loads((ROOT / "unos/installer_data.json").read_text())
        choice = main.InstallerMain.choose_os(SimpleNamespace(data=data))
        self.assertEqual(choice["name"], "UNOS startup from USB")
        self.assertEqual(choice["supported_fw"], ["13.5", "14.8.3"])
        installer = OSInstaller(None, data, choice)
        self.assertEqual(installer.name, "UNOS")
        self.assertEqual(installer.min_size, space.EFI_SIZE)
        with patch("osinstall.zipfile.ZipFile") as z, patch.dict(os.environ, REPO_BASE="https://invalid"):
            installer.load_package()
            z.assert_called_once_with("os/unos-boot.zip")

    def test_local_boot_tree(self):
        data = json.loads((ROOT / "unos/installer_data.json").read_text())
        template, = data["os_list"]
        loader = OSInstaller(None, data, template)
        with tempfile.TemporaryDirectory() as d, contextlib.chdir(d):
            Path("os").mkdir()
            with zipfile.ZipFile("os/unos-boot.zip", "w") as archive:
                archive.writestr("esp/m1n1/boot.bin", b"fake stage two")
                archive.writestr("other/file", b"skip")
            loader.load_package()
            with loader.pkg:
                loader.extract_tree(template["partitions"][0]["source"], "fake-efi")
            self.assertEqual(Path("fake-efi/m1n1/boot.bin").read_bytes(), b"fake stage two")
            self.assertFalse(Path("fake-efi/other").exists())

    def test_reporting_absent(self):
        for path in [*SRC.glob("*.py"), *ROOT.glob("scripts/*.sh"), SRC / "install.sh"]:
            self.assertNotRegex(path.read_text(), r"stats[.]|REPORT_TAG|reporting|\bEXPERT\b")

    def test_limits(self):
        self.assertEqual(space.MIN_INSTALL_FREE, 3067084800)
        for total in (256_000_000_000, 100_000_000_127, 1 << 38):
            for preferred in (0, total - 6_200_123_456):
                args = total, 70_000_000_000, preferred
                maximum, overhead = space.resize_limits(*args)
                for amount in (space.MIN_INSTALL_FREE, min(space.DEFAULT_SPACE, maximum), maximum):
                    size = space.macos_size(*args, amount)
                    self.assertEqual(size % space.PART_ALIGN, 0)
                    self.assertGreaterEqual(size, preferred)
                    self.assertGreaterEqual(size, total - 32_000_000_000)
                    self.assertGreaterEqual(total - size, amount)
                    self.assertLess(total - size - amount, space.PART_ALIGN)
                for n in (space.MIN_INSTALL_FREE - 1, maximum + 1):
                    with self.assertRaises(ValueError):
                        space.macos_size(*args, n)
                if preferred:
                    self.assertGreater(overhead, 16_000_000_000)
        with self.assertRaises(ValueError):
            space.macos_size(100_000_000_000, 40_000_000_000, 0, space.DEFAULT_SPACE)

    def test_logo(self):
        with tempfile.TemporaryDirectory() as d:
            src, dest = Path(d) / "src", Path(d) / "dest"
            variables = ["chosen.asahi,efi-system-partition=abc", "chainload=abc;m1n1/boot.bin"]
            self.assertEqual(m1n1.LOGO_SIZE, 327696)
            for logo in (b"", m1n1.LOGO + b"STACKBOT" + b"\xff" * (327680 - 8)):
                src.write_bytes(b"STACKBOT\xff\x00binarySTACKBOT" + logo)
                m1n1.build(src, dest, variables)
                self.assertEqual(m1n1.extract_vars(dest), variables)
                self.assertTrue(dest.read_bytes().startswith(src.read_bytes()))
            for bad in (b"none", b"STACKBOT" + m1n1.LOGO + b"bad", b"STACKBOT\xff\0"):
                src.write_bytes(bad)
                self.assertIsNone(m1n1.extract_vars(src))

    def test_command_boundary(self):
        for path in SRC.rglob("*.py"):
            if path.name == "unos_run.py":
                continue
            tree = ast.parse(path.read_text(), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = [a.name for a in node.names] + [getattr(node, "module", None)]
                    self.assertNotIn("subprocess", names, path)
                if isinstance(node, ast.Call):
                    self.assertNotRegex(ast.unparse(node.func), r"^(subprocess\.|os\.(system|popen|spawn|exec))", path)

    def test_dry_run(self):
        out = io.StringIO()
        with patch.dict(os.environ, UNOS_DRY_RUN="1"), patch("subprocess.run") as fake, contextlib.redirect_stdout(out):
            unos_run.run(["diskutil", "apfs", "resizeContainer", "fake", "limits", "-plist"])
            for cmd in (["diskutil", "addPartition"], ["diskutil", "apfs", "resizeContainer", "fake", "0"],
                        ["diskutil", "apfs", "deleteContainer"], ["diskutil", "mount"],
                        ["bless"], ["newfs_msdos"], ["bputil", "-g", "-p", "secret"], ["other"]):
                with self.assertRaises(unos_run.DryRunStop):
                    unos_run.run(cmd)
            unos_run.run(["diskutil", "mount", "readOnly", "fake"])
            self.assertEqual(fake.call_count, 2)
            with self.assertRaises(unos_run.DryRunStop):
                unos_run.run(["diskutil", "mount", "readOnly", "fake", "extra"])
            with self.assertRaises(unos_run.DryRunStop):
                main.fsctl_set_bootable("fake", True)
        self.assertNotIn("secret", out.getvalue())
        self.assertIn("Stopping here", out.getvalue())

    def test_audit_writes(self):
        # Audit hooks cannot be removed. Isolate this test from the test runner.
        with tempfile.TemporaryDirectory() as d:
            code = """import unos_run, pathlib, os
unos_run.protect_writes()
r, w = os.pipe()
with open(w, "wb") as pipe:
    pipe.write(b"query")
assert os.read(r, 5) == b"query"
os.close(r)
pathlib.Path('test').write_bytes(b'fake')
"""
            result = subprocess.run([sys.executable, "-B", "-c", code], cwd=d, capture_output=True,
                                    env=dict(os.environ, UNOS_DRY_RUN="1", PYTHONPATH=str(SRC)), check=True)
            self.assertIn(b"Would run write test", result.stdout)
            self.assertFalse((Path(d) / "test").exists())


class Trackpad(QuietCase):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "Documents").mkdir()
        self.usb = self.root / "stick"
        boot = self.usb / "EFI/BOOT/BOOTAA64.EFI"
        boot.parent.mkdir(parents=True)
        boot.touch()
        self.disk = Mock()
        self.info = dict(Internal=False, BusProtocol="USB", MountPoint=str(self.usb),
                         FilesystemType="msdos", DeviceIdentifier="fake")
        self.disk.disk_parts = {"fake": {"Partitions": [self.info]}}
        self.disk.get.return_value = self.info
        self.name = "TPMTFW-J415.BIN"

    def test_usb_filters(self):
        self.assertEqual(list(trackpad.usb_roots(self.disk)), [self.usb])
        for key, val in (("Internal", True), ("BusProtocol", "PCI"), ("MountPoint", ""),
                         ("FilesystemType", "exfat")):
            with patch.dict(self.info, {key: val}):
                self.assertFalse(list(trackpad.usb_roots(self.disk)))
        (self.usb / "EFI/BOOT/BOOTAA64.EFI").unlink()
        self.assertFalse(list(trackpad.usb_roots(self.disk)))

    def test_save_and_copy_later(self):
        user = SimpleNamespace(pw_dir=str(self.root), pw_uid=os.getuid(), pw_gid=os.getgid())
        ask = Mock(return_value=False)
        with patch("pwd.getpwnam", return_value=user):
            trackpad.save({"apple/tpmtfw-j415.bin": b"HIDF\0\xfftest"}, self.root, "user", self.disk, ask)
        ask.assert_called_once()
        docs = self.root / "Documents/UNOS trackpad file" / self.name
        self.assertEqual(docs.read_bytes(), b"HIDF\0\xfftest")
        self.assertEqual(docs.stat().st_uid, user.pw_uid)
        stick = self.usb / self.name
        self.assertFalse(stick.exists())
        files = trackpad.files_from_efi(self.root)
        self.assertEqual(files, {self.name: b"HIDF\0\xfftest"})
        stick.write_bytes(b"old")
        (self.usb / "TIME-ZONE.TXT").unlink(missing_ok=True)
        with patch("unos_disk.time_zone", return_value=("America/Chicago", -360)):
            trackpad.offer_usb(files, self.disk, Mock(side_effect=[True, False]))
        self.assertEqual((self.usb / "TIME-ZONE.TXT").read_text(), "America/Chicago\n")
        self.assertEqual(stick.read_bytes(), b"old")
        trackpad.offer_usb(files, self.disk, Mock(side_effect=[True, True]))
        self.assertEqual(stick.read_bytes(), b"HIDF\0\xfftest")
        trackpad.offer_usb(files, self.disk, Mock(side_effect=[True]))

    def test_empty_and_verify(self):
        trackpad.save({}, self.root, None, self.disk, self.fail)
        self.disk.get_list.assert_not_called()
        with patch.object(Path, "read_bytes", return_value=b"bad"), self.assertRaises(OSError):
            trackpad.copy_file(self.root, self.name, b"HIDF\0\xfftest", self.fail)

    def test_firmware_names_and_binary_headers(self):
        files = {"apple/tpmtfw-j415.bin": b"HIDF\x01\x00\xff",
                 "apple/tpmtfw-j314cap.bin": b"HIDF\0\x02",
                 "apple/tpmtfw-model-2_v1.bin": b"HIDF\xff\x80"}
        trackpad.save(files, self.root, None, self.disk, lambda _: True)
        for source, data in files.items():
            name = source.split("/")[-1].upper()
            self.assertEqual((self.usb / name).read_bytes(), data)
            self.assertEqual((self.root / "UNOS" / name).read_bytes(), data)
        self.assertFalse((self.usb / "apple").exists())


class Flow(QuietCase):
    def test_resize_preflight_and_handoff(self):
        from diskutil import Partition
        from dataclasses import replace
        from uuid import uuid4
        setup = Mock()
        total = 200_000_000_000
        mac = Partition("disk0s2", 4096, total, False, "Apple_APFS", str(uuid4()),
                        container=dict(CapacityCeiling=total, CapacityFree=80_000_000_000))
        setup.choose_os.return_value = {"supported_fw": ["13.5"]}
        setup.choose_ipsw.side_effect = SystemExit(1)
        with self.assertRaises(SystemExit):
            main.InstallerMain.action_resize(setup, mac)
        setup.dutil.resizeContainer.assert_not_called()
        setup.choose_ipsw.side_effect = None
        setup.dutil.get_resize_limits.return_value = {"MinimumSizePreferred": 0}
        setup.get_size.return_value = space.DEFAULT_SPACE
        new = space.macos_size(total, 80_000_000_000, 0, space.DEFAULT_SPACE)
        area = Partition(mac.name, mac.offset+new, total-new, True, None)
        setup.refresh.side_effect = [[mac], [replace(mac, size=new), area]]
        main.InstallerMain.action_resize(setup, mac)
        setup.dutil.resizeContainer.assert_called_once_with(mac.name, new)
        setup.action_install_into_free.assert_called_once_with([area])
        gap = replace(area, size=space.TOLERANCE)
        available = replace(area, offset=area.offset+gap.size, size=area.size-gap.size)
        setup.refresh.side_effect = [[mac], [replace(mac, size=new), gap, available]]
        main.InstallerMain.action_resize(setup, mac)
        setup.action_install_into_free.assert_called_with([available])

    @patch("main.osinstall.OSInstaller")
    def test_apple_failure_and_interruption(self, installer):
        from diskutil import Partition
        setup = Mock()
        setup.choose_os.return_value = {"supported_fw": ["13.5"]}
        area = Partition("disk0s2", 4096, space.DEFAULT_SPACE, True, None)
        setup.parts = setup.refresh.return_value = [area]
        stub = setup.stub.StubInstaller.return_value
        setup.yesno.return_value = False
        main.InstallerMain.action_install_into_free(setup, [area])
        stub.load_ipsw.assert_not_called()
        setup.yesno.return_value = True
        stub.load_ipsw.side_effect = OSError()
        with self.assertRaisesRegex(ValueError, "Apple"):
            main.InstallerMain.action_install_into_free(setup, [area])
        setup.dutil.addPartition.assert_not_called()
        stub.load_ipsw.side_effect = None
        def added(*args):
            setup.dutil.journal.created = True
        setup.dutil.addPartition.side_effect = added
        setup.do_install.side_effect = OSError()
        with patch("main.p_warning") as warning, self.assertRaises(OSError):
            main.InstallerMain.action_install_into_free(setup, [area])
        self.assertEqual(warning.call_count, 2)

    def test_dry_partition_stops_before_journal(self):
        from diskutil import DiskUtil
        disk = Mock()
        disk.list = {"AllDisks": []}
        with patch.dict(os.environ, UNOS_DRY_RUN="1"), contextlib.redirect_stdout(io.StringIO()) as out:
            with self.assertRaises(unos_run.DryRunStop):
                DiskUtil.addPartition(disk, "disk0s2", "apfs", "UNOS", space.STUB_SIZE)
        self.assertIn("diskutil addPartition disk0s2 apfs UNOS", out.getvalue())
        disk.journal.before.assert_not_called()
        disk.action.assert_not_called()
