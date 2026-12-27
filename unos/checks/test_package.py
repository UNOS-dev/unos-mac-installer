"""Run only packaging scripts, in a disposable tree with fake downloads."""
import gzip
import hashlib
import io
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import unittest
import zipfile

from test_boot import FIRST, SECOND, UNOS, UEFI, boot


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Package(unittest.TestCase):
    def test_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            for name in ("src", "scripts", "asahi_firmware", "dl", "unos/boot", "unos/logo", "unos/licenses/m1n1"):
                (root / name).mkdir(parents=True)
            for name in ("build.sh", "unos/build-package.sh", "unos/boot/package.py",
                         "unos/boot/make_boot.py", "unos/logo/logo.bin"):
                shutil.copy(UNOS.parent / name, root / name)
            for name in ("LICENSE", "unos/NOTICES.md", "unos/boot/COPYING", "unos/logo/unos.icns",
                         "unos/licenses/m1n1/LICENSE"):
                (root / name).write_text("fake")
            (root / "src/asahi_firmware").symlink_to("../asahi_firmware")
            (root / "scripts/unos-mac.sh").write_text("@VERSION@ @SHA256@")
            (root / "unos/installer_data.json").write_text("{}")
            (root / "new.gz").write_bytes(gzip.compress(b"new", mtime=0))
            pkg = root.parent / "upstream/pkg"
            pkg.mkdir(parents=True)
            (pkg / "boot").mkdir()
            first = pkg / "boot/m1n1.bin"
            first.write_bytes(FIRST)
            with tarfile.open(pkg / "installer.tar.gz", "w:gz") as tar:
                tar.add(first, "./boot/m1n1.bin")
            with zipfile.ZipFile(pkg / UEFI.name, "w") as archive:
                archive.writestr(boot.ESP.as_posix(), SECOND)
            module = root / "unos/boot/make_boot.py"
            code = module.read_text()
            for pin, path in [(boot.INSTALLER, pkg / "installer.tar.gz"),
                              (boot.STAGE1, first), (boot.UEFI, pkg / UEFI.name)]:
                code = code.replace(pin, digest(path))
            module.write_text(code)
            self.fake_downloads(root)
            cmd = ["./unos/build-package.sh", "1.2", "new.gz"]
            archive = root / "releases/installer-1.2.tar.gz"
            for attempt in range(2):
                result = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                if attempt == 0:
                    expected = digest(archive)
                self.assertEqual(digest(archive), expected)
                self.assertIn(expected, result.stdout)
                self.assertEqual((root / "releases/unos-mac.sh").read_text(), "1.2 " + expected)
            with tarfile.open(archive) as tar:
                self.assertEqual(tar.extractfile("./licenses/m1n1/LICENSE").read(), b"fake")
                self.assertEqual(tar.extractfile("./installer_data.json").read(), b"{}")
                with zipfile.ZipFile(io.BytesIO(tar.extractfile("./os/unos-boot.zip").read())) as z:
                    self.assertEqual(z.namelist(), ["esp/", "esp/m1n1/", "esp/m1n1/boot.bin"])
                    self.assertTrue(z.read("esp/m1n1/boot.bin").endswith((root / "new.gz").read_bytes()))
            next((root / "dl").glob("*.pkg")).write_bytes(b"tampered")
            result = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("SHA-256 mismatch", result.stderr)

    def fake_downloads(self, root):
        dl = root / "dl"
        lib = root / "libffi/3.5.2"
        (lib / "lib").mkdir(parents=True)
        (lib / "LICENSE").touch()
        (lib / "lib/libffi.dylib").touch()
        ffi = dl / "libffi-3.5.2-macos.tar.gz"
        with tarfile.open(ffi, "w:gz") as f:
            f.add(lib, "libffi/3.5.2")
        framework = root / "Versions/Current"
        (framework / "lib/python3.13/lib-dynload").mkdir(parents=True)
        (framework / "etc/openssl").mkdir(parents=True)
        (root / "Python_Framework.pkg").mkdir()
        with tarfile.open(root / "Python_Framework.pkg/Payload", "w:gz") as f:
            f.add(framework, "Versions/Current")
        python = dl / "python-3.13.17-macos11.pkg"
        with tarfile.open(python, "w") as f:
            f.add(root / "Python_Framework.pkg/Payload", "Python_Framework.pkg/Payload")
        script = root / "build.sh"
        code = script.read_text().replace("if command -v xar", "if false")
        code = re.sub("LIBFFI_SHA=[a-f0-9]{64}", "LIBFFI_SHA=" + digest(ffi), code)
        for var, pin in re.findall(r'fetch "\$(\w+)_PKG" "\$\w+_URI" ([0-9a-f]{64})', code):
            path = python
            if var != "PYTHON":
                path = dl / re.search(var + r'_PKG="?([^"\n]+)', code)[1]
                with zipfile.ZipFile(path, "w") as f:
                    f.writestr("certifi/cacert.pem", b"fake")
                    f.writestr("certifi-test.dist-info/licenses/LICENSE", b"fake")
            code = code.replace(pin, digest(path))
        script.write_text(code)


if __name__ == "__main__":
    unittest.main()
