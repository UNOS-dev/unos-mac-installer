# SPDX-License-Identifier: MIT
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "scripts/unos-mac.sh").read_text()
SHA = hashlib.sha256(b"test").hexdigest()


class Bootstrap(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.log = self.root / "calls"
        self.log.touch()
        self.env = dict(PATH=work.name, TMPDIR=work.name, LOG=str(self.log),
                        OS="Darwin", ARCH="arm64", ARM="1", CHIP="Apple M2", VERSION_OS="13.5")
        # No system PATH fallback. The final fake records the handoff and exits.
        for name, command in {
            "uname": 'case "$1" in -s) echo "$OS";; -m) echo "$ARCH";; esac',
            "sysctl": 'case "$2" in machdep.cpu.brand_string) echo "$CHIP";; *) echo "$ARM";; esac',
            "sw_vers": 'echo "$VERSION_OS"',
            "curl": 'echo "curl $*" >> "$LOG"; while [ "$1" != -o ]; do shift; done; printf test > "$2"',
            "tar": 'echo tar >> "$LOG"',
            "caffeinate": 'echo "handoff $*" >> "$LOG"',
        }.items():
            path = self.root / name
            path.write_text("#!/bin/sh\nset -eu\n" + command + "\n")
            path.chmod(0o700)
        for name in ("mktemp", "cp", "shasum"):
            (self.root / name).symlink_to("/usr/bin/" + name if name == "shasum"
                                          else next(p / name for p in (Path("/bin"), Path("/usr/bin")) if (p/name).exists()))

    def invoke(self, script=None, **env):
        if script is None:
            script = SCRIPT.replace("@VERSION@", "1.0").replace("@SHA256@", SHA)
        return subprocess.run(["/bin/sh"], input=script, env=dict(self.env, **env),
                              cwd=self.root, text=True, capture_output=True, timeout=3)

    def test_checks_before_download(self):
        for env in [dict(OS="Linux"), dict(CHIP="Apple M4"), dict(CHIP="Apple M5 Pro"),
                    dict(CHIP="Apple M10"), dict(ARCH="x86_64", ARM="0"),
                    dict(VERSION_OS="13.4.9"), dict(VERSION_OS="12.6"), dict(UNOS_SETUP_BASE="http://bad")]:
            with self.subTest(env=env):
                self.assertNotEqual(self.invoke(**env).returncode, 0)
        for script in (SCRIPT, SCRIPT.replace("@VERSION@", "1"), SCRIPT.replace("@SHA256@", SHA),
                       SCRIPT.replace("@VERSION@", "1").replace("@SHA256@", SHA).rsplit("fi", 1)[0]):
            self.assertNotEqual(self.invoke(script).returncode, 0)
        self.assertEqual(self.log.read_text(), "")

    def test_rosetta(self):
        result = self.invoke(BASE="http://ignored", ARCH="x86_64", CHIP="Apple M3 Max", VERSION_OS="14.8.3", UNOS_DRY_RUN="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.log.read_text().splitlines()
        self.assertIn("--proto =https --proto-redir =https", calls[0])
        self.assertIn("https://unos.dev/mac-setup/installer-1.0.tar.gz", calls[0])
        self.assertEqual(calls[1], "tar")
        self.assertIn("UNOS_DRY_RUN=1", calls[2])

    def test_local_package(self):
        local = self.root / "local test.tar.gz"
        local.write_bytes(b"wrong")
        result = self.invoke(UNOS_SETUP_PACKAGE=str(local))
        self.assertIn("safety check", result.stderr)
        self.assertEqual(self.log.read_text(), "")
        local.write_bytes(b"test")
        result = self.invoke(UNOS_SETUP_PACKAGE=str(local), CHIP="Apple M1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("curl", self.log.read_text())
        self.assertEqual(len(list(self.root.glob("unos-setup.*"))), 2)

    def test_shell_syntax(self):
        for path in ROOT.rglob("*.sh"):
            subprocess.run(["/bin/sh", "-n", str(path)], check=True)
