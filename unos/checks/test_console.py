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


# The stick is absent twice, then present, and its EFI program returns. U-Boot's
# USB reset is not safe after an EFI program ran, so that case restarts the Mac.
# A scan can succeed with no entries. Only selection tells us there is one.
FAKES = r"""
round=1
run() {
    case "$1" in
        unos_show) eval "$unos_show" ;;
        unos_retry) eval "$unos_retry" ;;
        unos_failed) eval "$unos_failed" ;;
        unos_disk) trace disk; return 1 ;;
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
        "select 0") [ "$round" = 3 ] || return 1; selected=$round ;;
        select) selected= ;;
        boot) [ "$selected" = "$round" ] || exit 5; trace ConOut; return 1 ;;
        *) exit 6 ;;
    esac
}
pause() { trace pause; }
usb() {
    [ "$*" = reset ] && [ -z "$selected" ] || exit 7
    trace reset
    round=$((round + 1))
}
reset() { trace restart; exit 0; }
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
        screen = "vidconsole,serial vidconsole,serial"
        expected = []
        for attempt in (1, 2):
            expected += [f"{attempt} scan serial serial", f"{attempt} disk serial serial", f"{attempt} pause {screen}",
                         f"{attempt} reset serial serial"]
        expected += ["3 scan serial serial", f"3 ConOut {screen}", f"3 pause {screen}", f"3 restart {screen}"]
        self.assertEqual(result.stdout.splitlines(), expected)


if __name__ == "__main__":
    unittest.main()
