"""Package native-size renders of the vector mark as a Windows icon."""
from pathlib import Path
from struct import pack

from resvg_py import svg_to_bytes


def build():
    source = Path(__file__).with_name("QuendaSync.svg")
    sizes = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
    directory = bytearray(pack("<HHH", 0, 1, len(sizes)))
    images = bytearray()
    for size in sizes:
        png = svg_to_bytes(svg_path=str(source), width=size, height=size)
        if png[16:24] != pack(">II", size, size):
            raise ValueError(f"Unexpected icon dimensions at {size}px")
        offset = 6 + 16 * len(sizes) + len(images)
        # ICO uses a zero dimension byte to represent 256 pixels.
        side = size % 256
        directory.extend(pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(png), offset))
        images.extend(png)
    source.with_suffix(".ico").write_bytes(directory + images)


if __name__ == "__main__":
    build()
