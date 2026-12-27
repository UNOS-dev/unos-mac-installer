# SPDX-License-Identifier: MIT

def build(src, dest, vars):
    if isinstance(vars, (list, tuple)):
        vars = b"".join(i.encode("ascii") + b"\n" for i in vars) + b"\0\0\0\0"

    with open(src, "rb") as fd:
        m1n1_data = fd.read()

    with open(dest, "wb") as fd:
        fd.write(m1n1_data + vars)

LOGO = b"m1n1_logo_256128"
LOGO_SIZE = len(LOGO) + 4 * (256**2 + 128**2)


def extract_vars(src):
    with open(src, "rb") as fd:
        data = fd.read()

    # STACKBOT ends the binary. Prefer the boundary with the logo header:
    # neither an earlier literal in the binary nor marker bytes in RGBA
    # pixels are delimiters. For a plain image use the last binary marker.
    marker = b"STACKBOT"
    pos = data.find(marker + LOGO)
    if pos >= 0:
        start = pos + len(marker) + LOGO_SIZE
    else:
        pos = data.rfind(marker)
        if pos < 0:
            return None
        start = pos + len(marker)
    try:
        raw, end, _ = data[start:].partition(b"\0")
        lines = raw.decode("ascii").splitlines()
    except UnicodeDecodeError:
        return None
    if not end or any("=" not in line for line in lines if line):
        return None
    return [line for line in lines if line]


def get_version(path):
    with open(path, "rb") as fd:
        data = fd.read()
    if b"##m1n1_ver##" in data:
        return data.split(b"##m1n1_ver##")[1].split(b"\0")[0].decode("ascii")
    else:
        return None
