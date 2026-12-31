#!/usr/bin/python3
# SPDX-License-Identifier: MIT
import unos_run
import os, os.path, re, sys, termios, json, getpass
from dataclasses import dataclass, replace

import unos_disk, unos_install, unos_trackpad, unos_journal
from unos_space import (STUB_SIZE, MIN_INSTALL_FREE, DEFAULT_SPACE, resize_limits, macos_size, neighbour)
import system, osenum, diskutil, osinstall, asahi_firmware, m1n1, bugs
from util import *

MIN_MACOS_VERSION = "13.5"


@dataclass
class IPSW:
    version: str
    min_macos: str
    min_iboot: str
    min_sfr: str
    devices: list
    url: str

@dataclass
class Device:
    min_ver: str

CHIP_MIN_VER = {
    0x8103: "11.0",     # T8103, M1
    0x6000: "12.0",     # T6000, M1 Pro
    0x6001: "12.0",     # T6001, M1 Max
    0x6002: "12.3",     # T6002, M1 Ultra
    0x8112: "12.4",     # T8112, M2
    0x6020: "13.1",     # T6020, M2 Pro
    0x6021: "13.1",     # T6021, M2 Max
    0x6022: "13.4",     # T6022, M2 Ultra
    0x8122: "14.8.3",   # T8122, M3
    0x6030: "14.8.3",   # T6030, M3 Pro
    0x6031: "14.8.3",   # T6031, M3 Max (16-core)
    0x6034: "14.8.3",   # T6034, M3 Max (14-core)
}

DEVICES = {
    "j274ap":   Device("11.0"),  # Mac mini (M1, 2020)
    "j293ap":   Device("11.0"),  # MacBook Pro (13-inch, M1, 2020)
    "j313ap":   Device("11.0"),  # MacBook Air (M1, 2020)
    "j456ap":   Device("11.3"),  # iMac (24-inch, M1, 2021)
    "j457ap":   Device("11.3"),  # iMac (24-inch, M1, 2021)
    "j314cap":  Device("12.0"),  # MacBook Pro (14-inch, M1 Max, 2021)
    "j314sap":  Device("12.0"),  # MacBook Pro (14-inch, M1 Pro, 2021)
    "j316cap":  Device("12.0"),  # MacBook Pro (16-inch, M1 Max, 2021)
    "j316sap":  Device("12.0"),  # MacBook Pro (16-inch, M1 Pro, 2021)
    "j375cap":  Device("12.3"),  # Mac Studio (M1 Max, 2022)
    "j375dap":  Device("12.3"),  # Mac Studio (M1 Ultra, 2022)
    "j413ap":   Device("12.4"),  # MacBook Air (M2, 2022)
    "j493ap":   Device("12.4"),  # MacBook Pro (13-inch, M2, 2022)
    "j414cap":  Device("13.2"),  # MacBook Pro (14-inch, M2 Max, 2023)
    "j414sap":  Device("13.2"),  # MacBook Pro (14-inch, M2 Pro, 2023)
    "j416cap":  Device("13.2"),  # MacBook Pro (16-inch, M2 Max, 2023)
    "j416sap":  Device("13.2"),  # MacBook Pro (16-inch, M2 Pro, 2023)
    "j473ap":   Device("13.2"),  # Mac mini (M2, 2023)
    "j474sap":  Device("13.2"),  # Mac mini (M2 Pro, 2023)
    "j415ap":   Device("13.4"),  # MacBook Air (15-inch, M2, 2023)
    "j475cap":  Device("13.4"),  # Mac Studio (M2 Max, 2023)
    "j475dap":  Device("13.4"),  # Mac Studio (M2 Ultra, 2023)
    "j180dap":  Device("13.4"),  # Mac Pro (M2 Ultra, 2023)
    "j433ap":   Device("14.8.3"), # iMac (24-inch, M3, 2023)
    "j434ap":   Device("14.8.3"), # iMac (24-inch, M3, 2023)
    "j504ap":   Device("14.8.3"), # MacBook Pro (14-inch, M3, 2023)
    "j613ap":   Device("14.8.3"), # MacBook Air (13-inch, M3, 2024)
    "j615ap":   Device("14.8.3"), # MacBook Air (15-inch, M3, 2024)
    "j514sap":  Device("14.8.3"), # MacBook Pro (14-inch, M3 Pro, 2023)
    "j514cap":  Device("14.8.3"), # MacBook Pro (14-inch, M3 Max, 2023)
    "j514map":  Device("14.8.3"), # MacBook Pro (14-inch, M3 Max, 2023)
    "j516sap":  Device("14.8.3"), # MacBook Pro (16-inch, M3 Pro, 2023)
    "j516cap":  Device("14.8.3"), # MacBook Pro (16-inch, M3 Max, 2023)
    "j516map":  Device("14.8.3"), # MacBook Pro (16-inch, M3 Max, 2023)
}

IPSW_VERSIONS = [
    IPSW("13.5",
         "13.0",
         "iBoot-8422.141.2",
         "22.7.74.0.0,0",
         None,
         "https://updates.cdn-apple.com/2023SummerFCS/fullrestores/032-69606/D3E05CDF-E105-434C-A4A1-4E3DC7668DD0/UniversalMac_13.5_22G74_Restore.ipsw"),
    IPSW("14.8.3",
         "14.6",
         "iBoot-10151.140.19",
         "23.10.220.0.0,0",
         ["j433ap", "j434ap", "j504ap", "j613ap", "j615ap", "j514sap", "j514cap", "j514map", "j516sap", "j516cap", "j516map"],
         "https://updates.cdn-apple.com/2025FallFCS/patches/089-71124/49AD260A-D47F-4B5E-A793-30446187196E/com_apple_MobileAsset_MacSoftwareUpdate/f6d1ac9149f6a06401ff87fae5b262c420bfc5f7.zip"),
]

class InstallerMain:
    def __init__(self, version):
        import stub
        self.stub = stub
        self.version = version
        with open("installer_data.json") as f:
            self.data = json.load(f)
        self.credentials_validated = False
        self.ipsw = None
        self.osins = None
        self.m1n1 = "boot/m1n1.bin"
        self.m1n1_ver = m1n1.get_version(self.m1n1)
        self.sys_disk = None

    def input(self):
        self.flush_input()
        return input()

    def get_size(self, prompt, default=None, min=None, max=None):
        self.flush_input()
        if default is not None:
            prompt += f" ({default})"
        new_size = input_prompt(prompt + f": ").strip()
        try:
            if default is not None and not new_size:
                new_size = default
            if new_size.lower() == "min" and min is not None:
                val = min
            elif new_size.lower() == "max" and max is not None:
                val = max
            elif new_size.replace(".", "", 1).isdigit():
                val = psize(new_size + "GB")
            elif new_size.upper().endswith("B"):
                val = psize(new_size.upper())
            else:
                val = psize(new_size.upper() + "B")
        except (ValueError, OverflowError, IndexError):
            val = None

        if val is None:
            p_error(f"Invalid size '{new_size}'.")

        return val

    def choice(self, prompt, options, default=None):
        is_array = False

        if isinstance(options, list):
            is_array = True
            options = {str(i+1): v for i, v in enumerate(options)}
            if default is not None:
                default += 1

        for k, v in options.items():
            p_choice(f"  {col(BRIGHT)}{k}{col(NORMAL)}: {v}")

        if default:
            prompt += f" ({default})"

        while True:
            self.flush_input()
            res = input_prompt(prompt + ": ").strip()
            if res == "" and default is not None:
                res = str(default)
            if res not in options:
                p_warning(f"Enter one of the following: {', '.join(map(str, options.keys()))}")
                continue
            print()
            if is_array:
                return int(res) - 1
            else:
                return res

    def yesno(self, prompt, default=False):
        if default:
            prompt += " (Y/n): "
        else:
            prompt += " (y/N): "

        while True:
            self.flush_input()
            res = input_prompt(prompt).strip()
            if not res:
                return default
            elif res.lower() in ("y", "yes", "1", "true"):
                return True
            elif res.lower() in ("n", "no", "0", "false"):
                return False

            p_warning(f"Please enter 'Y' or 'N'")

    def check_cur_os(self):
        if self.cur_os is None:
            sys.exit("Start your usual macOS system and try again.")
        if not self.cur_os.admin_users or self.cur_os.admin_users == ["_mbsetupuser"]:
            sys.exit("No administrator account was found. Sign in to macOS and try again.")
        if self.sysinfo.boot_mode == "macOS" and self.sysinfo.login_user not in self.cur_os.admin_users:
            sys.exit("Please sign in with a Mac administrator account.")

    def get_admin_credentials(self):
        if self.credentials_validated:
            return

        p_message("Enter your Mac administrator password to continue.")
        if self.sysinfo.boot_mode == "macOS":
            self.admin_user = self.sysinfo.login_user
        else:
            if len(self.cur_os.admin_users) > 1:
                p_question("Choose an admin user for authentication:")
                idx = self.choice("User", self.cur_os.admin_users)
            else:
                idx = 0
            self.admin_user = self.cur_os.admin_users[idx]

        if os.getenv("UNOS_DRY_RUN") == "1":
            self.admin_password = ""
            return
        self.admin_password = getpass.getpass(f'Password for {self.admin_user}: ')

    def action_install_into_free(self, avail_free):
        template = self.choose_os()

        self.osins = osinstall.OSInstaller(self.dutil, self.data, template)
        self.osins.load_package()

        frees = {str(i): p.desc for i, p in enumerate(self.parts)
                 if p in avail_free and p.size >= MIN_INSTALL_FREE}

        if len(frees) > 1:
            print()
            p_question("Choose a free area to install into:")
            idx = self.choice("Target area", frees)
        else:
            idx = list(frees.keys())[0]
        free_part = self.parts[int(idx)]

        print()
        p_message(f"Available free space: {ssize(free_part.size)}")

        if not self.yesno("Add the two UNOS startup partitions here and set UNOS as the startup disk?"):
            return True
        ipsw = self.choose_ipsw(template["supported_fw"])
        self.ins = self.stub.StubInstaller(self.sysinfo, self.dutil, self.osinfo)
        # Opening Apple's remote ZIP reads its directory before changing the disk.
        try:
            self.ins.load_ipsw(ipsw)
            self.ins.pkg.getinfo(self.ins.path("BuildManifest.plist"))
        except Exception as exc:
            raise ValueError("Could not read the startup files from Apple. Check your connection and try again.") from exc
        if not any(p.free and (p.name, p.offset, p.size) == (free_part.name, free_part.offset, free_part.size)
                   for p in self.refresh()):
            raise ValueError("The free space changed. Setup stopped.")
        journal = self.dutil.journal = unos_journal.Journal(free_part)
        try:
            self.part = self.dutil.addPartition(free_part.name, "apfs", self.osins.name, STUB_SIZE)
            self.do_install()
        except BaseException:
            if journal.created:
                p_warning("Apart from any resize, setup left macOS and your files unchanged.")
                p_warning("Run setup again and it will offer to clean up any partitions it can verify.")
            raise

    def action_repair_or_upgrade(self, oses, upgrade):
        choices = {str(i): f"{p.label} ({p.name})" for i, (p, o) in enumerate(oses)}

        if len(choices) > 1:
            print()
            if upgrade:
                p_question("Choose an existing install to upgrade:")
            else:
                p_question("Choose an incomplete install to repair:")
            idx = self.choice("Installed OS", choices)
        else:
            idx = list(choices.keys())[0]

        self.part, osi = oses[int(idx)]

        if upgrade:
            p_progress(f"Upgrading installation {self.part.name} ({self.part.label})")
            p_info(f"  Previous startup program: {osi.m1n1_ver}")
            p_info(f"  New startup program: {self.m1n1_ver}")
            print()
        else:
            p_progress(f"Resuming installation into {self.part.name} ({self.part.label})")

        self.ins = self.stub.StubInstaller(self.sysinfo, self.dutil, self.osinfo)
        if not self.ins.check_existing_install(osi):
            op = "upgrade" if upgrade else "repair"
            p_error(   "The existing installation is missing files.")
            p_message(f"This tool can only {op} installations that completed the first")
            p_message( "stage of the installation process. If it was interrupted, please")
            p_message("stop here and keep the partitions in place.")
            return False

        if upgrade:
            # Note: we get the vars out of the boot.bin in the system volume instead of the
            # actual installed fuOS. This is arguably the better option, since it allows
            # users to fix their install using this functionality if they messed up the boot
            # object.
            vars = m1n1.extract_vars(self.ins.boot_obj_path)
            efi = osi.attached_partitions[0].uuid.lower()
            if (not vars or f"chosen.asahi,efi-system-partition={efi}" not in vars
                    or f"chainload={efi};m1n1/boot.bin" not in vars):
                p_error("Could not verify the UNOS startup settings.")
                return False

        self.dutil.remount_rw(self.ins.osi.system)
        self.ins.repair(self.cur_os)
        if upgrade:
            p_progress("Keeping your startup settings...")
            m1n1.build(self.m1n1, self.ins.boot_obj_path, vars)

        # Unhide the SystemVersion, if hidden
        self.ins.prepare_for_bless()

        # Go for step2 again
        self.step2()

    def action_set_vol_bootable(self, oses):
        choices = {str(i): f"{p.label} ({p.name})" for i, (p, o) in enumerate(oses)}

        if len(choices) > 1:
            print()
            p_question("Choose an install to fix macOS 27 compatibility on:")
            idx = self.choice("Installed OS", choices)
        else:
            idx = list(choices.keys())[0]

        self.part, osi = oses[int(idx)]

        self.dutil.remount_rw(osi.system)
        fsctl_set_bootable(osi.system, True)
        print()
        p_success("You may need to restart before UNOS appears in System Settings.")
        p_success(f"Press enter to continue.")
        self.input()
        print()

        return True

    def action_rebuild_vendorfw(self, oses):
        choices = {str(i): f"{p.label} ({p.name})" for i, (p, o) in enumerate(oses)}

        if len(choices) > 1:
            print()
            p_question("Choose an install to rebuild firmware for:")
            idx = self.choice("Installed OS", choices)
        else:
            idx = list(choices.keys())[0]

        self.part, osi = oses[int(idx)]
        self.ins = self.stub.StubInstaller(self.sysinfo, self.dutil, self.osinfo)
        if not self.ins.check_existing_install(osi):
            p_error(   "The existing installation is missing files.")
            p_message(f"This tool can only rebuild firmware on installations that completed the first")
            p_message( "stage of the installation process. If it was interrupted, please")
            p_message("stop here and keep the partitions in place.")
            return False

        target = osi.attached_partitions[0]
        mountpoint = self.dutil.mount(target.name)

        os.makedirs("vendorfw", exist_ok=True)
        fw_pkg = asahi_firmware.core.FWPackage("vendorfw")
        ipsw = None
        for ver in IPSW_VERSIONS:
            if ver.version == osi.version:
                ipsw = ver
                break
        if ipsw is None:
            p_error(f"This install is using an unsupported macOS version {osi.version}")
            p_message("Unable to rebuild firmware")
            return False

        self.ins.load_ipsw(ipsw)
        self.ins.load_identity()
        self.ins.collect_firmware(fw_pkg)
        fw_pkg.close()

        p_plain(f"  Copying firmware into {target.name} partition...")
        base = os.path.join(mountpoint, "vendorfw")
        logging.info(f"Firmware -> {base}")
        shutil.copytree(fw_pkg.path, base, dirs_exist_ok=True)
        asahi = os.path.join(mountpoint, "asahi")
        all_fw = "all_firmware.tar.gz"
        shutil.copy(all_fw, os.path.join(asahi, all_fw))

        print()
        self.save_trackpads(mountpoint)
        p_success(f"Firmware rebuild complete. Press enter to continue.")
        self.input()
        print()

        return True

    def do_install(self):
        p_progress(f"Preparing UNOS startup files on {self.part.name} ({self.part.label})")

        self.ins.prepare_volume(self.part)
        self.ins.check_volume()
        self.ins.install_files(self.cur_os)

        self.osins.partition_disk(self.part.name)

        pkg = None
        if self.osins.needs_firmware:
            os.makedirs("vendorfw", exist_ok=True)
            pkg = asahi_firmware.core.FWPackage("vendorfw")
            self.ins.collect_firmware(pkg)
            pkg.close()
            self.osins.firmware_package = pkg

        self.osins.install(self.ins)

        for i in self.osins.idata_targets:
            self.ins.collect_installer_data(i)
            shutil.copy("installer.log", os.path.join(i, "installer.log"))

        efi = self.osins.efi_part
        mount = self.dutil.mount(efi.name)
        unos_install.mark(self.ins.osi, efi, mount, self.version)
        try:
            verified = unos_install.identify(self.ins.osi, self.refresh())
        except Exception as exc:
            raise ValueError("Could not verify the new partitions. The cleanup record was kept.") from exc
        self.dutil.journal.finish(verified)
        self.save_trackpads(mount)
        self.step2()

    def save_trackpads(self, mount):
        unos_trackpad.save(self.ins.trackpads, mount, self.sysinfo.login_user,
                           self.dutil, self.yesno)

    def choose_ipsw(self, supported_fw=None):
        sys_iboot = split_ver(self.sysinfo.sys_firmware)
        sys_macos = split_ver(self.sysinfo.macos_ver)
        sys_sfr = split_ver(self.sysinfo.sfr_full_ver)
        chip_min = split_ver(CHIP_MIN_VER.get(self.sysinfo.chip_id, "0"))
        device_min = split_ver(self.device.min_ver)
        minver = [ipsw for ipsw in IPSW_VERSIONS
                 if split_ver(ipsw.version) >= max(chip_min, device_min)
                 and (supported_fw is None or ipsw.version in supported_fw)
                 and (ipsw.devices is None or self.sysinfo.device_class in ipsw.devices)]
        avail = [ipsw for ipsw in minver
                 if split_ver(ipsw.min_iboot) <= sys_iboot
                 and split_ver(ipsw.min_macos) <= sys_macos
                 and split_ver(ipsw.min_sfr) <= sys_sfr]

        minver.sort(key=lambda ipsw: split_ver(ipsw.version))

        if not avail:
            p_error("Your system firmware is too old.")
            p_error(f"Please upgrade to macOS {minver[0].version} or newer.")
            sys.exit(1)

        self.ipsw = ipsw = avail[-1]
        p_message(f"Using Apple hardware files from macOS {ipsw.version}.")
        print()

        return ipsw

    def choose_os(self):
        template, = self.data["os_list"]
        return template

    def set_reduced_security(self):
        while True:
            self.get_admin_credentials()
            print()
            p_progress("Preparing the new OS for booting in Reduced Security mode...")
            try:
                unos_run.run(["bputil", "-g", "-v", self.ins.osi.vgid,
                                "-u", self.admin_user, "-p", self.admin_password], check=True)
                break
            except unos_run.CalledProcessError:
                p_error("Could not change UNOS security settings. Press enter to try again.")
                self.input()

        self.credentials_validated = True
        print()

    def bless(self, target=None):
        target = target or self.ins.osi
        while True:
            self.get_admin_credentials()
            print()
            p_progress("Setting the startup disk...")
            try:
                unos_run.run(["bless", "--setBoot",
                                "--device", "/dev/" + target.sys_volume,
                                "--user", self.admin_user, "--stdinpass"],
                               input=self.admin_password.encode("utf-8"),
                               check=True)
                break
            except unos_run.CalledProcessError:
                if self.admin_password.strip() != self.admin_password:
                    p_warning("Please enter your password again at the next prompt.")
                    try:
                        unos_run.run(["bless", "--setBoot",
                                        "--device", "/dev/" + target.sys_volume,
                                        "--user", self.admin_user], check=True)
                        print()
                        return
                    except unos_run.CalledProcessError:
                        pass
                p_error("Could not set the startup disk. Press enter to try again.")
                self.input()

        self.credentials_validated = True
        print()

    def step2(self):
        is_1tr = self.sysinfo.boot_mode == "one true recoveryOS"
        is_recovery = "recoveryOS" in self.sysinfo.boot_mode
        if is_1tr and self.ins.osi.paired:
            unos_run.run([self.ins.step2_sh], check=True)
            self.bless()
            self.step2_completed()
        elif is_recovery:
            self.set_reduced_security()
            self.bless()
            self.step2_indirect()
        else:
            self.bless()
            self.step2_indirect()

    def flush_input(self):
        try:
            termios.tcflush(sys.stdin, termios.TCIFLUSH)
        except:
            pass

    def step2_completed(self):
        p_prompt("Press enter to restart.")
        self.input()
        unos_run.run(["shutdown", "-r", "now"], check=True)

    def step2_indirect(self):
        self.ins.prepare_for_step2()
        p_message("One step remains. After shutdown, wait 25 seconds.")
        p_message("Hold the power button until you see startup options. Choose UNOS.")
        p_message("If asked which volume to recover, choose your usual macOS volume.")
        p_message("Sign in and follow the UNOS prompts. Keep your UNOS stick plugged in.")
        p_message("To try again, start macOS and choose Repair in this setup.")
        p_prompt("Press enter to shut down.")
        self.input()
        unos_run.run(["shutdown", "-h", "now"], check=True)

    def action_resize(self, target):
        self.choose_ipsw(self.choose_os()["supported_fw"])
        limits = self.dutil.get_resize_limits(target.name)
        total = target.container["CapacityCeiling"]
        free = target.container["CapacityFree"]
        preferred = limits["MinimumSizePreferred"]
        maximum, overhead = resize_limits(total, free, preferred)
        if overhead > 16_000_000_000 or (overhead and maximum < MIN_INSTALL_FREE):
            p_warning("Time Machine snapshots (saved copies) or a pending update may be holding space.")
            p_message("Finish any macOS updates and back up with Time Machine, then try again.")
            if maximum >= MIN_INSTALL_FREE and not self.yesno("Continue anyway?"):
                return True
        if maximum < MIN_INSTALL_FREE:
            p_warning("There is not enough space to keep 38 GB free in macOS. Free some space and try again.")
            return False

        p_message("Starting UNOS from a USB stick needs the minimum. To put UNOS on this Mac later, choose 12 GB or more.")
        p_message(f"Minimum about {ssize(MIN_INSTALL_FREE)}. Maximum about {ssize(maximum)}.")
        p_message("Enter an amount such as 12 GB, or type min or max. Any extra space stays free.")
        default = "12 GB" if maximum >= DEFAULT_SPACE else "max"
        while True:
            amount = self.get_size("How much space should UNOS get?", default,
                                   min=MIN_INSTALL_FREE, max=maximum)
            if amount is None:
                continue
            try:
                new = macos_size(total, free, preferred, amount)
                break
            except ValueError as e:
                p_error(str(e))
        p_message(f"macOS now has {ssize(total)}. After this change it will have {ssize(new)}.")
        p_message(f"This frees {ssize(total - new)}. Your Mac may pause during the change.")
        if self.yesno("Make this change?"):
            current = next((p for p in self.refresh() if not p.free and p.name == target.name), None)
            if not current or unos_install.Identity.of(current) != unos_install.Identity.of(target):
                raise ValueError("The macOS partition changed. Setup stopped.")
            minimum = self.dutil.get_resize_limits(target.name)["MinimumSizePreferred"]
            if macos_size(total, current.container["CapacityFree"], minimum, amount) != new:
                raise ValueError("Available space changed. Setup stopped.")
            self.dutil.resizeContainer(target.name, new)
            self.parts = self.refresh()
            for i, part in enumerate(self.parts):
                if part.free or part.name != target.name or part.uuid != target.uuid:
                    continue
                area = neighbour(self.parts, i)
                if (area and area.free and area.name == target.name and area.size >= MIN_INSTALL_FREE
                        and area.offset < target.offset + target.size):
                    area.desc = f"{ssize(area.size)} free after macOS"
                    return self.action_install_into_free([area])
            raise ValueError("Could not verify the space just freed. No startup partitions were added.")
        return True

    def main(self):
        p_message(f"{DISTRO} Setup for Mac")
        p_message("Based on the Asahi Linux installer. Not made or supported by the Asahi Linux project.")
        p_message("This adds about 3 GB of startup files. UNOS runs from your USB stick, or from its own partition on this Mac.")
        p_message(f"Back up your Mac before making changes. Help at {DISTRO_DOCS}")
        self.sysinfo = system.SystemInfo()
        self.device = DEVICES.get(self.sysinfo.device_class)
        if self.sysinfo.chip_id not in CHIP_MIN_VER or not self.device:
            p_error("This Mac is not supported yet. Setup supports M1, M2 and M3 Macs.")
            p_error("M4, M5 and newer Macs are not supported.")
            sys.exit(1)
        if split_ver(self.sysinfo.macos_ver) < split_ver(MIN_MACOS_VERSION):
            sys.exit("Please update to macOS 13.5 or later.")
        if self.sysinfo.boot_mode == "macOS" and self.sysinfo.login_user in (None, "", "unknown"):
            sys.exit("Sign in to macOS on this Mac and try again.")
        bugs.run_checks(self)
        while self.main_loop():
            pass

    def refresh(self):
        self.dutil.get_info()
        if self.dutil.find_system_disk() != self.sys_disk:
            raise ValueError("The internal disk changed. Setup stopped.")
        return self.dutil.get_partitions(self.sys_disk)

    def remove(self, installs, pending=None):
        running = (self.sysinfo.boot_mode == "macOS" and not self.cur_os.stub
                   and self.cur_os.vgid == self.sysinfo.boot_uuid and self.cur_os.system == "/")
        if not running:
            p_error("Start your usual macOS system before removing UNOS.")
            return True
        if pending:
            record = pending
        else:
            choices = [f"{o.label} ({o.partition.name})" for o, _ in installs]
            idx = self.choice("Remove which UNOS setup?", choices) if len(choices) > 1 else 0
            osi, record = installs[idx]
        mac = unos_install.Identity.of(self.cur_os.partition)

        def checked(parts):
            live = unos_journal.read() if pending else unos_install.identify(osi, parts)
            if live != record:
                raise ValueError("The UNOS record changed. Setup stopped.")
            commands = unos_install.plan(parts, record, mac, running)
            if disk_state(parts):
                commands.insert(0, ["eraseVolume", "free", "free", disk_state(parts).part.name])
            return commands

        def disk_state(parts):
            """The record of UNOS's own partition while that partition exists."""
            disk = None if pending else unos_disk.identify(osi.system, record, parts)
            return disk if disk and disk.part and not unos_install.vacant(parts, disk.part) else None

        commands = checked(self.parts)
        p_message("macOS will become the startup disk. Setup will remove only these partitions.")
        for cmd in commands:
            part = next(p for p in self.parts if not p.free and p.name == cmd[-1])
            label = part.label or (part.info or {}).get("VolumeName") or (part.info or {}).get("MediaName") or part.type
            p_message(f"  {part.name}  {ssize(part.size)}  {label} ({part.type})")
        p_message("macOS, your files and other systems will stay in place.")
        self.flush_input()
        if input_prompt("Type remove UNOS to continue: ") != "remove UNOS":
            return True
        parts = self.refresh()
        checked(parts)
        disk = disk_state(parts)
        self.bless(self.cur_os)
        if not record.removing:
            checked(self.refresh())
            if pending:
                record = unos_journal.update(record, replace(record, removing=True))
            else:
                self.dutil.remount_rw(osi.system)
                record = unos_install.begin_removal(record, osi.system)
        if disk:
            replace(disk, state="removing").write(osi.system)
        while commands:
            current = checked(self.refresh())
            if current != commands:
                raise ValueError("The partitions changed. Removal stopped.")
            self.dutil.action(*commands.pop(0))
            if disk:
                if not unos_install.vacant(self.refresh(), disk.part):
                    raise ValueError("The UNOS space is not free. Removal stopped.")
                unos_disk.forget(osi.system)
                disk = None
        parts = self.refresh()
        if not all(unos_install.vacant(parts, p) for p in (record.stub, record.efi) if p):
            p_warning("The UNOS space is not free. Setup stopped without resizing macOS.")
            return False
        if pending:
            unos_journal.update(record, None)
        grow = unos_install.reclaim(parts, record, mac)
        if grow and self.yesno("Give the adjoining free space back to macOS?"):
            if grow != unos_install.reclaim(self.refresh(), record, mac):
                raise ValueError("The free space changed. Setup stopped.")
            self.dutil.action(*grow[0])
        p_success("UNOS startup partitions removed.")
        return False

    def action_disk(self, osi, record):
        """Put UNOS on its own partition here, or bring it up to date."""
        disk = unos_disk.identify(osi.system, record, self.parts)
        if disk and disk.state == "removing":
            p_warning("Removal was interrupted. Choose Remove UNOS to finish.")
            return True
        if disk and disk.part is None:
            p_message("The earlier attempt to add the partition changed nothing.")
            self.dutil.remount_rw(osi.system)
            unos_disk.forget(osi.system)
            disk = None
        model = self.sysinfo.device_class
        # A start from a stick shows which parts of UNOS work on this Mac.
        root = self.dutil.mount(disk.part.name) if disk and disk.state == "ready" else None
        sticks = [s for s in unos_trackpad.usb_roots(self.dutil) if unos_disk.ran_here(s, model)]
        proof = sticks[0] if sticks else root if root and unos_disk.ran_here(root, model) else None
        if not proof:
            p_warning("UNOS has not started this Mac from a UNOS stick yet, or that stick is not plugged in.")
            p_message("Start this Mac from the stick once and wait for the desktop. Then shut UNOS down,")
            p_message("come back to macOS with the stick plugged in, and try again.")
            return False
        steps = unos_disk.worked(proof, model)
        if not unos_disk.keyboard_ok(steps, model):
            p_warning("The keyboard did not work when UNOS started this Mac, so setup will not put UNOS on it.")
            p_message("Nothing was changed. You can still start UNOS from the stick.")
            return False
        for text in unos_disk.limits(steps):
            p_warning(text)
        server = release = None
        for _ in range(3):
            self.flush_input()
            # Read directly, so the code never reaches the log.
            code = getpass.getpass("Download code (not shown as you type): ").strip()
            try:
                if not re.fullmatch(r"[!-~]{1,64}", code):
                    raise unos_disk.WrongCode
                server = unos_disk.Server(code, model)
                release = server.release()
                break
            except unos_disk.WrongCode:
                p_error("That code did not work.")
            except unos_disk.NotReady:
                p_warning("UNOS is not ready for this Mac model yet. It still runs from a UNOS stick.")
                return False
            except OSError:
                p_error("Could not reach unos.dev. Check your internet connection and try again.")
                return False
        if not release:
            return False
        new_version, files = release
        size = sum(f["size"] for f in files.values())
        if disk:
            p_message(f"This updates UNOS on {disk.part.name} ({ssize(disk.part.size)}) to version {new_version}.")
        else:
            p_message(f"This adds a partition of {ssize(unos_disk.SYSTEM_SIZE)} after the UNOS startup files.")
            p_message("macOS and your files stay as they are. UNOS will write only to its own partition.")
        p_message(f"Setup downloads UNOS {new_version} ({ssize(size)}). A UNOS stick that is plugged in still starts first.")
        p_warning("UNOS on a Mac is a test version. It keeps its settings, but files you save in it are lost when it shuts down.")
        if not self.yesno("Continue?"):
            return True
        if unos_install.identify(osi, self.refresh()) != record or unos_disk.identify(osi.system, record, self.parts) != disk:
            raise ValueError("The partitions changed. Setup stopped.")
        parts = self.refresh()
        if not disk:
            if not unos_disk.space(parts, record):
                raise ValueError("The free space changed. Setup stopped.")
            unos_run.check(["diskutil", "addPartition", record.efi.name, f"%{unos_disk.TYPE}%", "%noformat%",
                            str(unos_disk.SYSTEM_SIZE)])
            self.dutil.remount_rw(osi.system)
            p_progress("Adding the UNOS partition...")
            disk = unos_disk.create(self.dutil, parts, record, osi.system)
            unos_disk.erase(self.dutil, disk)
        else:
            self.dutil.remount_rw(osi.system)
            if disk.state != "filling":
                disk = replace(disk, state="filling").write(osi.system)
            elif not (self.dutil.get("info", "-plist", disk.part.name).get("FilesystemType") == "msdos"):
                unos_disk.erase(self.dutil, disk)
        root = self.dutil.mount(disk.part.name)
        ready = []
        for name in unos_disk.FILES:
            total = files[name]["size"]
            p_progress(f"Downloading and checking {name} ({ssize(total)})...")
            shown = -1

            def progress(done):
                nonlocal shown
                if done * 100 // total != shown:
                    shown = done * 100 // total
                    print(f"\r  {shown}%", end="", flush=True)
            ready.append(server.fetch(files[name], root, progress))
            print()
        # Swap only when both are here, so an update cannot leave a mixed pair.
        for new, dest in ready:
            new.replace(dest)
        if str(proof) != str(root):
            unos_disk.copy(unos_disk.PASSED, proof, root)
        # Carry settings over once. Never the old report or device tree: UNOS
        # reads its report to decide what to leave off.
        if sticks and not os.path.exists(os.path.join(root, unos_disk.SETTINGS)):
            saved = sticks[0] / unos_disk.SETTINGS
            if saved.is_file() and not saved.is_symlink() and saved.stat().st_size <= 1 << 20:
                unos_disk.copy(unos_disk.SETTINGS, sticks[0], root)
        zone, minutes = unos_disk.time_zone()
        unos_disk.write_text(root, "UTC-OFFSET.TXT", str(minutes))
        if zone:
            unos_disk.write_text(root, "TIME-ZONE.TXT", zone + "\n")
        efi = self.dutil.mount(record.efi.name)
        for name, data in unos_trackpad.files_from_efi(efi).items():
            unos_trackpad.copy_file(root, name, data, lambda _: True)
        if (unos_install.identify(osi, self.refresh()) != record
                or unos_disk.identify(osi.system, record, self.refresh()) != disk):
            raise ValueError("The partitions changed. Setup stopped.")
        unos_disk.point_startup(efi, disk.part.uuid)
        replace(disk, state="ready", version=new_version).write(osi.system)
        p_success("UNOS is on this Mac. Remove any UNOS stick, restart, and choose UNOS in startup options.")
        return False

    def main_loop(self):
        p_progress("Checking the internal disk...")
        self.dutil = diskutil.DiskUtil()
        self.dutil.get_info()
        self.sys_disk = self.dutil.find_system_disk()
        self.parts = self.dutil.get_partitions(self.sys_disk)
        self.osinfo = osenum.OSEnum(self.sysinfo, self.dutil, self.sys_disk)
        try:
            original = pending = unos_journal.read()
            if pending:
                pending = unos_install.locate(self.parts, pending)
            if pending and pending.creating is not None:
                pending = unos_install.resolve_creation(self.parts, pending)
                if pending is None:
                    unos_journal.update(original, None)
                    p_message("The earlier attempt to add a startup partition changed nothing.")
            elif pending:
                unos_install.validate_pair(self.parts, pending)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            p_warning("Could not verify the unfinished setup. Keep the partitions and see https://unos.dev for help.")
            return False

        # An incomplete stub may have no mountable System volume at all.
        scan = [p for p in self.parts if not pending or p.name != pending.stub.name]
        self.osinfo.collect(scan)
        free, installs, repairs, upgrades, firmware, fixes, copies = [], [], [], [], [], [], []
        self.cur_os = default_os = None
        for p in self.parts:
            if p.free and p.size >= MIN_INSTALL_FREE and p.name != self.sys_disk:
                p.desc = f"{ssize(p.size)} free after {p.name}"
                free.append(p)
            if p.type != "Apple_APFS":
                continue
            if pending and p.name == pending.stub.name:
                continue
            if not p.os and p.label in ("UNOS", "UNOS - Data"):
                p_warning("Setup may have stopped early. This unverified volume will be left alone.")
            for osi in p.os:
                if not osi.stub:
                    if osi.version and self.sysinfo.boot_uuid == osi.vgid:
                        self.cur_os = osi
                    if osi.version and self.sysinfo.default_boot == osi.vgid:
                        default_os = osi
                    continue
                record = unos_install.identify(osi, self.parts)
                if not record:
                    p_warning(f"Could not verify {p.name}. Setup may have been interrupted or belong to another system. Leaving it alone.")
                    continue
                installs.append((osi, record))
                if record.removing:
                    p_warning("Removal was interrupted. Choose Remove UNOS to finish.")
                    continue
                copies.append(osi)
                if osi.m1n1_ver:
                    firmware.append((p, osi))
                    if osi.m1n1_ver != self.m1n1_ver:
                        upgrades.append((p, osi))
                elif not (osi.bp and osi.bp.get("coih")):
                    repairs.append((p, osi))
                if not osi.sys_vol_bootable:
                    fixes.append((p, osi))

        if self.cur_os is None and self.sysinfo.boot_mode != "macOS":
            self.cur_os = default_os
        self.check_cur_os()
        mac = self.cur_os.partition
        p_message(f"macOS uses a partition of {ssize(mac.size)}. Setup needs about {ssize(MIN_INSTALL_FREE)}.")
        if pending:
            try:
                unos_install.plan(self.parts, pending, unos_install.Identity.of(mac),
                                  self.sysinfo.boot_mode == "macOS" and self.cur_os.system == "/")
            except ValueError:
                p_warning("Could not verify this setup from macOS. Keep the partitions and see https://unos.dev for help.")
                return False
            if original != pending:
                unos_journal.update(original, pending)
            actions = {"c": "Clean up an unfinished UNOS setup", "q": "Quit"}
            if self.choice("Choose what to do", actions, "q") == "c":
                return self.remove([], pending)
            return False
        actions = {}
        if repairs:
            actions["p"] = "Repair an unfinished UNOS setup"
        if free and self.sysinfo.boot_mode == "macOS":
            actions["f"] = "Add UNOS startup files in existing free space"
        elif self.sysinfo.boot_mode == "macOS":
            actions["r"] = "Make space for UNOS beside macOS"
        if upgrades:
            actions["m"] = "Update the UNOS startup program"
        if firmware:
            actions["v"] = "Rebuild Apple hardware files for UNOS"
        if fixes:
            actions["7"] = "Show UNOS in startup options"
        if copies:
            actions["t"] = "Copy the trackpad file to a UNOS stick"
        disks = []
        if (self.sysinfo.boot_mode == "macOS"
                and self.sysinfo.device_class.lower() in unos_disk.MODELS):
            for osi, record in installs:
                if record.removing:
                    continue
                try:
                    state = unos_disk.identify(osi.system, record, self.parts)
                except ValueError as e:
                    p_warning(str(e))
                    continue
                if state or unos_disk.space(self.parts, record):
                    disks.append((osi, record, state))
        if len(disks) == 1:
            actions["d"] = "Update UNOS on this Mac" if disks[0][2] and disks[0][2].state == "ready" else "Put UNOS on this Mac"
        if installs and self.sysinfo.boot_mode == "macOS":
            actions["x"] = "Remove UNOS"
        actions["q"] = "Quit"
        act = self.choice("Choose what to do", actions, "q" if installs else next(iter(actions)))
        if act == "q":
            return False
        if act == "x":
            return self.remove(installs)
        if act in ("v", "7", "m", "p") and not self.yesno(f"{actions[act]}?"):
            return True
        if act in ("t", "v", "7", "m", "p", "d"):
            parts = self.refresh()
            if any(unos_install.identify(osi, parts) != record for osi, record in installs):
                raise ValueError("The UNOS partitions changed. Setup stopped.")
        if act == "d":
            return self.action_disk(*disks[0][:2])
        if act == "t":
            choices = [f"{o.label} ({o.partition.name})" for o in copies]
            osi = copies[self.choice("Choose a setup", choices) if len(copies) > 1 else 0]
            mount = self.dutil.mount(osi.attached_partitions[0].name)
            unos_trackpad.offer_usb(unos_trackpad.files_from_efi(mount), self.dutil, self.yesno)
            return True
        if act == "r":
            return self.action_resize(self.cur_os.partition)
        if act == "f":
            return self.action_install_into_free(free)
        if act == "v":
            return self.action_rebuild_vendorfw(firmware)
        if act == "7":
            return self.action_set_vol_bootable(fixes)
        return self.action_repair_or_upgrade(upgrades if act == "m" else repairs, act == "m")

if __name__ == "__main__":
    unos_run.protect_writes()
    dry = os.getenv("UNOS_DRY_RUN") == "1"
    logging.basicConfig(level=logging.CRITICAL if dry else logging.DEBUG,
                        format='%(asctime)s %(name)-12s %(levelname)-8s %(message)s',
                        datefmt='%m-%d %H:%M',
                        filename=None if dry else "installer.log",
                        filemode='w')

    # Upstream logs firmware manifest entries, including hashes, at INFO.
    for handler in logging.getLogger().handlers:
        handler.addFilter(lambda record: "tpmtfw-" not in record.getMessage().lower())
    logging.info("Startup")

    try:
        with open("version.tag") as f:
            installer_version = f.read().strip()
        logging.info(f"Version: {installer_version}")
        InstallerMain(installer_version).main()
    except ValueError as e:
        p_error(str(e))
        sys.exit(1)
    except KeyboardInterrupt:
        print()
        logging.info("KeyboardInterrupt")
        p_error("Interrupted")
        sys.exit(130)
    except Exception:
        logging.exception("Setup stopped")
        p_error("Setup stopped." if dry else "Setup stopped. Details are in the local installer.log file.")
        sys.exit(1)
