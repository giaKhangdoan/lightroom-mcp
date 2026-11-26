"""Generate a chart with neutral and chromatic patches at several lightnesses."""
from __future__ import annotations

import colorsys
from pathlib import Path

import numpy as np
from PIL import Image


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


if __name__ == "__main__":
    Image.fromarray(np.rint(make_chart() * 255).astype(np.uint8)).save(Path(__file__).with_name("chart.tif"))
