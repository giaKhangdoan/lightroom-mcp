"""Generate a chart with neutral and chromatic patches at several lightnesses."""
from __future__ import annotations

import colorsys
from pathlib import Path

import numpy as np
from PIL import ImageCms
import struct
import zlib


def make_chart(size: int = 384) -> np.ndarray:
    chart = np.empty((size, size, 3), dtype=np.float32)
    rows, columns = 6, 15
    for row in range(rows):
        value = (row + 1) / 7
        for column in range(columns):
            rgb = (value,) * 3 if column < 3 else colorsys.hsv_to_rgb(
                (column - 3) / 12, 0.4 if row % 2 == 0 else 0.7, value
            )
            top, bottom = row * size // rows, (row + 1) * size // rows
            left, right = column * size // columns, (column + 1) * size // columns
            yy, xx = np.mgrid[top:bottom, left:right]
            texture = 0.9 + 0.1 * np.sin(xx * 0.31) * np.cos(yy * 0.27)
            chart[top:bottom, left:right] = np.asarray(rgb) * texture[..., None]
    for x in range(min(size, 360)):
        chart[:16, x] = colorsys.hsv_to_rgb(x / 360, 0.8, 0.7)
    return chart


def write_chart(path):
    """Write a compact 16-bit RGB TIFF with an embedded sRGB profile."""
    width, height = 480, 600
    chart = np.zeros((height, width, 3), dtype=np.float64)
    for i in range(11):
        level = i / 10
        chart[:300, i * width // 11:(i + 1) * width // 11] = level
    # Lab L*=30/55/80, C*=20/40; clip colours outside the sRGB gamut.
    inverse = np.linalg.inv(np.array([[0.4124564, 0.3575761, 0.1804375],
                                      [0.2126729, 0.7151522, 0.0721750],
                                      [0.0193339, 0.1191920, 0.9503041]]))
    for row, (lightness, chroma) in enumerate((l, c) for l in (30, 55, 80) for c in (20, 40)):
        for hue in range(24):
            angle = 2 * np.pi * hue / 24
            fy = (lightness + 16) / 116
            f = np.array([fy + chroma * np.cos(angle) / 500, fy,
                          fy - chroma * np.sin(angle) / 200])
            xyz = np.where(f ** 3 > 0.0088564517, f ** 3, (f - 16 / 116) / 7.787037)
            linear = np.clip(inverse @ (xyz * [0.95047, 1, 1.08883]), 0, 1)
            rgb = np.where(linear <= 0.0031308, 12.92 * linear, 1.055 * linear ** (1 / 2.4) - 0.055)
            chart[300 + row * 50:350 + row * 50, hue * 20:(hue + 1) * 20] = rgb
    pixels = np.rint(chart * 65535).astype('<u2').tobytes()
    compressed = zlib.compress(pixels, 9)
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
    # One strip, Deflate compression, RGB, embedded ICC profile.
    entries = 14
    extra = 8 + 2 + entries * 12 + 4
    bits_offset = extra
    profile_offset = bits_offset + 6
    resolution_offset = profile_offset + len(profile)
    strip_offset = resolution_offset + 8
    def entry(tag, typ, count, value):
        return struct.pack('<HHII', tag, typ, count, value)
    tags = b''.join((entry(256, 4, 1, width), entry(257, 4, 1, height),
                     entry(258, 3, 3, bits_offset), entry(259, 3, 1, 8), entry(262, 3, 1, 2),
                     entry(273, 4, 1, strip_offset), entry(277, 3, 1, 3),
                     entry(278, 4, 1, height), entry(279, 4, 1, len(compressed)),
                     entry(282, 5, 1, resolution_offset), entry(283, 5, 1, resolution_offset),
                     entry(284, 3, 1, 1), entry(296, 3, 1, 2),
                     entry(34675, 7, len(profile), profile_offset)))
    Path(path).write_bytes(b'II' + struct.pack('<HIH', 42, 8, entries) + tags + struct.pack('<I', 0) +
                           struct.pack('<HHH', 16, 16, 16) + profile + struct.pack('<II', 72, 1) + compressed)


if __name__ == "__main__":
    write_chart(Path(__file__).with_name("chart.tif"))
