import gzip
import os
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest

UNOS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(UNOS / "boot"))
import make_boot as boot

PKG = Path(os.environ.get("ASAHI_PKG", UNOS.parents[1] / "upstream/pkg"))
INSTALLER = PKG / "installer.tar.gz"
UEFI = PKG / "uefi-only-20261002-asahi-7.1.13-2.zip"
LOGO = (UNOS / "logo/logo.bin").read_bytes()
FIRST = bytes(8) + boot.MARKER
TREE = (struct.pack(">10I", 0xd00dfeed, 72, 56, 72, 40, 17, 16, 0, 0, 16)
        + bytes(16) + struct.pack(">4I", 1, 0, 2, 9))
STOCK = gzip.compress(b"stock", mtime=0)
SECOND = FIRST + TREE * 2 + STOCK


class Boot(unittest.TestCase):
    def roundtrip(self, first, second, stock):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            for replacement in (None, gzip.compress(b"fake U-Boot", mtime=0)):
                boot.build(first, second, LOGO, replacement, out)
                self.assertEqual((out / "m1n1.bin").read_bytes(), first + LOGO)
                data = (out / boot.ESP).read_bytes()
                pos = second.index(boot.MARKER) + 8
                self.assertEqual(data[pos:pos + len(LOGO)], LOGO)
                self.assertEqual(data[:pos] + data[pos + len(LOGO):],
                                 second[:-len(stock)] + (replacement or stock))
                with self.assertRaises(ValueError):
                    boot.verify(data + b"!", LOGO, second)

    def test_fake(self):
        self.roundtrip(FIRST, SECOND, STOCK)

    @unittest.skipUnless(INSTALLER.exists() and UEFI.exists(), "provide ASAHI_PKG for released files")
    def test_released(self):
        first, second = boot.inputs(INSTALLER, UEFI)
        loader, trees, stock = boot.split(second)
        self.assertEqual((len(first), len(loader), len(trees), len(stock)),
                         (1146880, 3801088, 3449672, 312832))
        self.roundtrip(first, second, stock)

    def test_bad_inputs(self):
        for bad in (b"", SECOND + boot.MARKER, FIRST + STOCK, FIRST + TREE[:8],
                    FIRST + TREE[:4] + bytes(4) + TREE[8:] + STOCK,
                    FIRST + TREE[:-1] + STOCK, SECOND[:-1], SECOND + b"\0",
                    SECOND + STOCK, SECOND[:-8] + bytes(8)):
            with self.subTest(length=len(bad)), self.assertRaises(ValueError):
                boot.split(bad)
        for first, logo, replacement in ((FIRST + b"x", LOGO, STOCK),
                                         (FIRST, LOGO[:-1], STOCK),
                                         (FIRST, LOGO, b"raw"),
                                         (FIRST, LOGO, STOCK + STOCK)):
            with self.assertRaises(ValueError):
                boot.build(first, SECOND, logo, replacement, None)
        for digest in (boot.STAGE1, boot.INSTALLER, boot.UEFI):
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                boot.checked(b"bad", digest, "fake")


if __name__ == "__main__":
    unittest.main()
