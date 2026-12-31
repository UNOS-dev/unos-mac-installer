# SPDX-License-Identifier: MIT
from util import align_down, align_up, psize

PART_ALIGN = psize("1MiB")
STUB_SIZE = align_down(psize("2.5GB"), PART_ALIGN)
EFI_SIZE = align_up(psize("500MB"), PART_ALIGN)
SYSTEM_SIZE = align_up(psize("8GB"), PART_ALIGN)
TOLERANCE = 16 * PART_ALIGN
MIN_INSTALL_FREE = STUB_SIZE + EFI_SIZE + 4 * TOLERANCE
MIN_FREE_OS = psize("38GB")
# Room for the startup files and, later, UNOS itself.
DEFAULT_SPACE = psize("12GB")


def resize_limits(total, free, preferred):
    floor = align_up(total - free + MIN_FREE_OS, PART_ALIGN)
    safe = max(floor, align_up(preferred, PART_ALIGN))
    return align_down(total - safe, PART_ALIGN), safe - floor


def macos_size(total, free, preferred, requested):
    maximum, _ = resize_limits(total, free, preferred)
    if not MIN_INSTALL_FREE <= requested <= maximum:
        raise ValueError("Choose an amount within the range shown.")
    return align_down(total - requested, PART_ALIGN)


def neighbour(parts, index):
    """Next entry, allowing one small alignment gap, explicit or implicit."""
    end = parts[index].offset + parts[index].size
    index += 1
    if index < len(parts) and parts[index].free and parts[index].size <= TOLERANCE:
        gap = parts[index]
        if gap.offset != end or gap.size <= 0:
            return None
        index += 1
        if index == len(parts) or parts[index].offset < end + gap.size:
            return None
    if index < len(parts) and 0 <= parts[index].offset - end <= TOLERANCE:
        return parts[index]
    return None
