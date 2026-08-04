"""Run this once to generate extension icons."""
import struct, zlib, os

def make_png(size):
    r, g, b = 37, 99, 235   # #2563eb blue
    raw = b""
    cx = cy = size / 2
    for y in range(size):
        raw += b"\x00"
        for x in range(size):
            dist = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5
            if dist > cx:
                raw += b"\x00\x00\x00\x00"
            else:
                a = 255 if dist < cx - 1 else int(255 * (cx - dist))
                raw += bytes([r, g, b, a])
    compressed = zlib.compress(raw, 9)
    def chunk(tag, data):
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", compressed) + chunk(b"IEND", b"")

dest = os.path.join(os.path.dirname(__file__), "extension", "icons")
os.makedirs(dest, exist_ok=True)
for sz in (16, 48, 128):
    path = os.path.join(dest, f"icon{sz}.png")
    with open(path, "wb") as f:
        f.write(make_png(sz))
    print(f"  Created {path}")
print("Icons ready!")
