from pathlib import Path
from struct import unpack_from
import unittest
import zlib

HERE = Path(__file__).resolve().parents[1] / "logo"
ORANGE = bytes.fromhex("e38d1cff")


def png(data, size):
    """Decode the generator's 8-bit, non-interlaced RGBA PNGs."""
    if data[:8] != b"\x89PNG\r\n\x1a\n" or unpack_from(">2I5B", data, 16) != (size, size, 8, 6, 0, 0, 0):
        raise ValueError("Wrong PNG format")
    pos = 8
    compressed = bytearray()
    while pos < len(data):
        length, tag = unpack_from(">I4s", data, pos)
        end = pos + length + 8
        if zlib.crc32(data[pos + 4:end]) != unpack_from(">I", data, end)[0]:
            raise ValueError("Bad PNG CRC")
        if tag == b"IDAT":
            compressed.extend(data[pos + 8:end])
        pos = end + 4
    raw = zlib.decompress(compressed)
    stride = size * 4
    if len(raw) != (stride + 1) * size:
        raise ValueError("Wrong PNG length")
    if any(raw[::stride + 1]):
        raise ValueError("Expected unfiltered rows")
    return b"".join(raw[i + 1:i + stride + 1] for i in range(0, len(raw), stride + 1))


class Logo(unittest.TestCase):
    def test_logo(self):
        data = (HERE / "logo.bin").read_bytes()
        self.assertEqual(len(data), 327696)
        self.assertEqual(data[:16], b"m1n1_logo_256128")
        self.assertEqual(set(data[19::4]), {255})
        pos = 16
        for size in (256, 128):
            image = png((HERE / f"logo-{size}.png").read_bytes(), size)
            self.assertTrue(image == data[pos:pos + len(image)])
            self.assertIn(ORANGE, image)
            self.assertEqual(image[:4], bytes.fromhex("000000ff"))
            self.assertGreater(len(set(image[::4])), 32)
            pos += len(image)

    def test_icns(self):
        data = (HERE / "unos.icns").read_bytes()
        self.assertEqual(unpack_from(">4sI", data), (b"icns", len(data)))
        sizes = dict(ic07=128, ic08=256, ic09=512,
                     ic10=1024, ic11=32, ic12=64, ic13=256, ic14=512)
        classic = dict(is32=16, s8mk=16, il32=32, l8mk=32, ih32=48, h8mk=48, it32=128, t8mk=128)
        pos = 8
        while pos < len(data):
            tag, length = unpack_from(">4sI", data, pos)
            if tag.decode() in classic:
                size = classic.pop(tag.decode())
                body = data[pos+8:pos+length]
                if tag.endswith(b"mk"):
                    self.assertEqual(len(body), size*size)
                    self.assertEqual((body[0], body[size*size//2 + size//2]), (0, 255))
                else:
                    body = body[4:] if tag == b"it32" else body
                    raw = bytearray()
                    while body:
                        raw.extend(body[1:body[0]+2])
                        body = body[body[0]+2:]
                    self.assertEqual(len(raw), 3*size*size)
                    middle = [raw[c*size*size + size*size//2 + size//2] for c in range(3)]
                    self.assertGreater(middle[0], middle[2] + 100)  # orange, in R G B order
                pos += length
                continue
            size = sizes.pop(tag.decode())
            image = png(data[pos+8:pos+length], size)
            self.assertIn(ORANGE, image)
            # Nothing but orange: no tile and no dark edge around the mark.
            for i in range(0, len(image), 4):
                if image[i+3] > 32:
                    self.assertLess(max(abs(a - b) for a, b in zip(image[i:i+3], ORANGE)), 12)
            for index in (0, size-1, size*(size-1), size*size-1):
                self.assertEqual(image[4*index + 3], 0)
            pos += length
        self.assertEqual(pos, len(data))
        self.assertFalse(sizes or classic)


if __name__ == "__main__":
    unittest.main()
