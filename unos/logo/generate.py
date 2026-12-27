#!/usr/bin/env python3
"""Regenerate with Python 3.13, librsvg (rsvg-convert) and ImageMagick 7."""
from pathlib import Path
from struct import pack
from subprocess import check_output
from xml.etree import ElementTree
import zlib

HERE = Path(__file__).resolve().parent
# Small sizes use the classic RGB and mask entries, as Asahi's icon does. macOS
# misreads PNG data in icp4 and icp5.
CLASSIC = {16: ("is32", "s8mk"), 32: ("il32", "l8mk"), 48: ("ih32", "h8mk"), 128: ("it32", "t8mk")}
ICONS = {32: ("ic11",), 64: ("ic12",), 128: ("ic07",),
         256: ("ic08", "ic13"), 512: ("ic09", "ic14"), 1024: ("ic10",)}


def render(size, tile):
    mark = ElementTree.parse(HERE / "mark.svg").getroot()
    width = (24 if size <= 32 else 22) if tile else 26
    inset = (32 - width) / 2
    mark.attrib.update(x=str(inset), y=str(inset), width=str(width), height=str(width))
    # Keep a fully transparent corner pixel even at 16 px.
    radius = max(4, 112 / size)
    bg = f'rx="{radius}" fill="#222222"' if tile else 'fill="black"'
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
           f'<rect width="32" height="32" {bg}/>'
           f'{ElementTree.tostring(mark, encoding="unicode")}</svg>')
    large = check_output(["rsvg-convert", "-w", str(size * 4)], input=svg.encode())
    args = ["magick", "png:-", "-filter", "Box", "-resize", "25%", "-depth", "8", "-strip"]
    return check_output(args + ["rgba:-"], input=large)


def png(size, pixels):
    def block(tag, data):
        return pack(">I", len(data)) + tag + data + pack(">I", zlib.crc32(tag + data))

    header = pack(">2I5B", size, size, 8, 6, 0, 0, 0)
    width = 4 * size
    rows = b"".join(b"\0" + pixels[i:i + width] for i in range(0, len(pixels), width))
    return (b"\x89PNG\r\n\x1a\n" + block(b"IHDR", header)
            + block(b"IDAT", zlib.compress(rows, 9)) + block(b"IEND", b""))


def chunk(tag, data):
    return pack(">4sI", tag.encode(), len(data) + 8) + data


def packed(channel):
    """Apple's run-length format, using literal runs of up to 128 bytes only."""
    return b"".join(bytes([len(part) - 1]) + part
                    for part in (channel[i:i + 128] for i in range(0, len(channel), 128)))


def generate(out):
    payload = bytearray(b"m1n1_logo_256128")
    for size in (256, 128):
        pixels = render(size, False)
        (out / f"logo-{size}.png").write_bytes(png(size, pixels))
        payload.extend(pixels)
    (out / "logo.bin").write_bytes(payload)

    icons = bytearray()
    for size, (color, mask) in CLASSIC.items():
        pixels = render(size, True)
        icons.extend(chunk(color, (b"\0" * 4 if color == "it32" else b"")
                           + b"".join(packed(pixels[c::4]) for c in range(3))))
        icons.extend(chunk(mask, pixels[3::4]))
    for size, tags in ICONS.items():
        image = png(size, render(size, True))
        for tag in tags:
            icons.extend(chunk(tag, image))
    (out / "unos.icns").write_bytes(chunk("icns", icons))


if __name__ == "__main__":
    generate(HERE)
