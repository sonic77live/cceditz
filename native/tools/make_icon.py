"""Makes cceditz.ico (the violet lightning-bolt mark in seven sizes):  python tools/make_icon.py <out.ico>"""

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtWidgets import QApplication

app = QApplication([])
from cceditz.ui.editor import LogoTile  # noqa: E402
from cceditz.ui.theme import apply_theme  # noqa: E402

apply_theme(app)
SIZES = [16, 24, 32, 48, 64, 128, 256]
pngs = []
for size in SIZES:
    tile = LogoTile(size)
    image = tile.grab().toImage()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    pngs.append(bytes(data))

out = Path(sys.argv[1] if len(sys.argv) > 1 else "cceditz.ico")
header = struct.pack("<HHH", 0, 1, len(SIZES))
offset = 6 + 16 * len(SIZES)
entries = b""
for size, png in zip(SIZES, pngs):
    entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(png), offset)
    offset += len(png)
out.write_bytes(header + entries + b"".join(pngs))
print(f"{out}  ({out.stat().st_size // 1024} KB)")
