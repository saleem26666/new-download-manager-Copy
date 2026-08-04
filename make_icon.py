"""
Generate app.ico for IDM Clone using only standard library (no Pillow needed).
Creates a simple download-arrow icon as a .ico file.
Run: python make_icon.py
"""
import struct, os, zlib

def make_png(size):
    w = h = size
    # White background with blue download arrow
    img = []
    for y in range(h):
        row = []
        for x in range(w):
            # Background: dark blue gradient
            r, g, b, a = 30, 60, 120, 255
            cx, cy = w//2, h//2
            # Circle body
            dist = ((x-cx)**2 + (y-cy)**2)**0.5
            radius = w * 0.45
            if dist < radius:
                r, g, b = 0, 120, 215  # Windows blue
            # Arrow body (vertical bar)
            bar_w = max(2, w // 8)
            bar_h = h // 2
            bar_x = cx - bar_w // 2
            if bar_x <= x <= bar_x + bar_w and cy - h//4 <= y <= cy + h//8:
                r, g, b = 255, 255, 255
            # Arrow head (triangle pointing down)
            arrow_y = cy + h//8
            arrow_half = w // 5
            if y >= arrow_y:
                rel_y = y - arrow_y
                arrow_max_y = h//5
                if rel_y < arrow_max_y:
                    spread = int(rel_y * arrow_half / arrow_max_y)
                    if abs(x - cx) <= spread:
                        r, g, b = 255, 255, 255
            # Anti-alias edge
            if abs(dist - radius) < 1.5:
                alpha = max(0, int(255 * (radius - dist + 1.5) / 1.5))
                a = min(255, alpha)
            elif dist > radius:
                r, g, b, a = 0, 0, 0, 0
            row.extend([r, g, b, a])
        img.append(bytes(row))
    
    def png_chunk(tag, data):
        c = zlib.crc32(tag + data) & 0xffffffff
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', c)
    
    raw = b''
    for row in img:
        raw += b'\x00' + row  # filter type 0 (None)
    compressed = zlib.compress(raw, 9)
    
    png = b'\x89PNG\r\n\x1a\n'
    png += png_chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0))
    png += png_chunk(b'IDAT', compressed)
    png += png_chunk(b'IEND', b'')
    return png

def make_ico(sizes=(16,32,48,256)):
    pngs = [(s, make_png(s)) for s in sizes]
    # ICO header
    count = len(pngs)
    header = struct.pack('<HHH', 0, 1, count)
    offset = 6 + count * 16
    directory = b''
    data = b''
    for s, png in pngs:
        sz = len(png)
        w = s if s < 256 else 0
        h = s if s < 256 else 0
        directory += struct.pack('<BBBBHHII', w, h, 0, 0, 1, 32, sz, offset)
        data += png
        offset += sz
    return header + directory + data

os.makedirs('assets/icons', exist_ok=True)
ico = make_ico()
with open('assets/icons/app.ico', 'wb') as f:
    f.write(ico)

# Also make extension icons
os.makedirs('extension/icons', exist_ok=True)
for size in (16, 32, 48, 128):
    png = make_png(size)
    with open(f'extension/icons/icon{size}.png', 'wb') as f:
        f.write(png)
    # Also write as .ico for 48
    if size == 48:
        with open(f'extension/icons/icon{size}.png', 'wb') as f:
            f.write(png)

print("Icons created:")
print("  assets/icons/app.ico")
print("  extension/icons/icon16.png")
print("  extension/icons/icon32.png")
print("  extension/icons/icon48.png")
print("  extension/icons/icon128.png")
