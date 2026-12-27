"""Exercise the patch's shell commands with fakes, without starting U-Boot."""
from pathlib import Path
import subprocess
import unittest

BOOT = Path(__file__).resolve().parents[1] / "boot"


def environment():
    patch = (BOOT / "u-boot.patch").read_text()
    hunk = patch.split("@@\n", 1)[1].split("diff --git", 1)[0]
    env = {}
    for line in hunk.splitlines():
        if line.startswith(("+", " ")):
            text = line[1:]
            if text.startswith(" "):
                env[key] += " " + text.strip()
            else:
                key, env_value = text.split("=", 1)
                env[key] = env_value
    return env


# The first EFI app returns. Then the stick is absent, then present again.
# A scan can succeed with no entries. Only selection tells us there is one.
FAKES = r"""
round=1
run() {
    case "$1" in
        unos_show) eval "$unos_show" ;;
        unos_retry) eval "$unos_retry" ;;
        *) exit 2 ;;
    esac
}
setenv() {
    case "$1" in
        stdout) stdout=$2 ;;
        stderr) stderr=$2 ;;
        *) exit 3 ;;
    esac
}
trace() { echo "$round $1 $stdout $stderr"; }
bootmeth() { [ "$*" = "order efi" ] || exit 4; }
bootflow() {
    case "$*" in
        scan) trace scan ;;
        "select 0") [ "$round" != 2 ] || return 1; selected=$round ;;
        select) selected= ;;
        boot) [ "$selected" = "$round" ] || exit 5; trace ConOut; return 1 ;;
        *) exit 6 ;;
    esac
}
pause() { trace pause; }
usb() {
    [ "$*" = reset ] && [ -z "$selected" ] || exit 7
    trace reset
    [ "$round" -lt 3 ] || exit 0
    round=$((round + 1))
}
eval "$unos_boot"
exit 8
"""


class Console(unittest.TestCase):
    def test_retry_and_conout(self):
        env = environment()
        self.assertEqual(env["stdin"], "serial,usbkbd,spikbd,mtpkbd")
        self.assertEqual(env["boot_targets"], "usb")
        result = subprocess.run(["/bin/sh", "-c", FAKES], env=env, text=True,
                                capture_output=True, timeout=2, check=True)
        expected = []
        for attempt in (1, 2, 3):
            expected.append(f"{attempt} scan serial serial")
            if attempt != 2:
                expected.append(f"{attempt} ConOut vidconsole,serial vidconsole,serial")
            expected.append(f"{attempt} pause vidconsole,serial vidconsole,serial")
            expected.append(f"{attempt} reset serial serial")
        self.assertEqual(result.stdout.splitlines(), expected)


if __name__ == "__main__":
    unittest.main()
