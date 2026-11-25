from __future__ import annotations

import os
from pathlib import Path

import numpy as np

from lr_style_mcp.imaging import load_image


SCENE_NAMES = ("foliage", "sky", "snow", "night", "portrait", "balanced")
PATCH_FRACTION = 0.18
SURFACE_FRACTION = 0.18
SURFACE_POSITIONS = ((0.06, 0.06), (0.44, 0.06), (0.82, 0.06), (0.06, 0.84), (0.44, 0.84), (0.82, 0.84))


def _hsv_to_rgb(hue: np.ndarray, saturation: np.ndarray, value: np.ndarray) -> np.ndarray:
    h = np.mod(hue, 1.0) * 6
    sector = np.floor(h).astype(np.int32)
    fraction = h - sector
    p = value * (1 - saturation)
    q = value * (1 - fraction * saturation)
    t = value * (1 - (1 - fraction) * saturation)
    choices = np.stack(
        (
            np.stack((value, t, p), axis=-1),
            np.stack((q, value, p), axis=-1),
            np.stack((p, value, t), axis=-1),
            np.stack((p, q, value), axis=-1),
            np.stack((t, p, value), axis=-1),
            np.stack((value, p, q), axis=-1),
        ),
        axis=0,
    )
    indices = np.broadcast_to((sector % 6)[None, ..., None], (1, *sector.shape, 3))
    return np.take_along_axis(choices, indices, axis=0)[0]


def _to_linear(srgb: np.ndarray) -> np.ndarray:
    return np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)


def make_scenes(seed: int = 20261125, size: int = 512, include_real: bool = True, surface_fraction: float = SURFACE_FRACTION) -> dict[str, np.ndarray]:
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:size, 0:size]
    xf, yf = x / max(1, size - 1), y / max(1, size - 1)
    noise = rng.normal(0, 0.025, size=(size, size))
    base_hues = {
        "foliage": 0.30 + 0.055 * np.sin(7 * xf) + 0.025 * np.sin(11 * yf),
        "sky": 0.58 + 0.045 * np.sin(4 * yf) + 0.025 * np.cos(9 * xf),
        "snow": 0.57 + 0.12 * np.sin(6 * xf + 3 * yf),
        "night": 0.69 + 0.10 * np.sin(5 * xf - 4 * yf),
        "portrait": 0.075 + 0.035 * np.sin(5 * xf + 2 * yf),
        "balanced": np.mod(0.08 + 0.82 * xf + 0.12 * np.sin(5 * yf), 1),
    }
    outputs: dict[str, np.ndarray] = {}
    for index, name in enumerate(SCENE_NAMES):
        hue = np.mod(base_hues[name] + noise * (0.45 + index * 0.04), 1)
        light_pattern = 0.5 + 0.5 * np.sin((2.5 + index * 0.4) * np.pi * xf + (1.3 + index * 0.2) * np.pi * yf)
        value = np.clip(0.16 + light_pattern * (0.65 if name != "night" else 0.50) + noise, 0.06, 0.94)
        if name == "snow":
            saturation = np.clip(0.12 + 0.28 * np.abs(np.sin(9 * xf + 5 * yf)) + np.abs(noise), 0.03, 0.5)
        elif name == "portrait":
            saturation = np.clip(0.30 + 0.14 * np.sin(6 * yf) + noise, 0.12, 0.62)
        elif name == "night":
            saturation = np.clip(0.88 + 0.08 * np.sin(7 * xf - 5 * yf) + noise, 0.72, 0.99)
        else:
            saturation = np.clip(0.48 + 0.25 * np.sin(7 * xf - 5 * yf) + noise, 0.15, 0.92)
        srgb = _hsv_to_rgb(hue, saturation, value).astype(np.float64)
        srgb *= np.exp(rng.normal(0, 0.035, size=(size, size, 3)))
        srgb = np.clip(srgb, 0, 1)
        if surface_fraction:
            _stamp_neutral_surfaces(srgb, rng, surface_fraction)
        _stamp_gray_patch(srgb)
        outputs[name] = _to_linear(srgb).astype(np.float32)

    if include_real:
        for path in _real_image_paths():
            try:
                image = load_image(path)
            except ValueError:
                continue
            outputs[f"real_{path.stem}"] = _to_linear(image.rgb).astype(np.float32)
    return outputs


def _real_image_paths() -> list[Path]:
    paths: list[Path] = []
    for item in os.environ.get("LRSM_REAL_IMAGES", "").split(os.pathsep):
        if not item.strip():
            continue
        candidate = Path(item.strip())
        if candidate.is_dir():
            paths.extend(p for p in sorted(candidate.iterdir()) if p.is_file())
        elif candidate.is_file():
            paths.append(candidate)
    return paths


def _lab_l_to_srgb(lightness: float) -> float:
    fy = (lightness + 16) / 116
    y_value = fy**3 if fy**3 > 0.0088564517 else (116 * fy - 16) / 903.3
    return 12.92 * y_value if y_value <= 0.0031308 else 1.055 * y_value ** (1 / 2.4) - 0.055


def _stamp_neutral_surfaces(srgb: np.ndarray, rng: np.random.Generator, fraction: float = SURFACE_FRACTION) -> None:
    height, width = srgb.shape[:2]
    side = max(1, round(min(height, width) * fraction))
    for index, (x_fraction, y_fraction) in enumerate(SURFACE_POSITIONS):
        left = min(width - side, round(x_fraction * width))
        top = min(height - side, round(y_fraction * height))
        yy, xx = np.mgrid[:side, :side]
        texture = np.clip(0.65 + 0.35 * (0.5 + 0.5 * np.sin(xx * 0.34 + index) * np.cos(yy * 0.29)) + rng.normal(0, 0.02, (side, side)), 0.35, 1.0)
        base = _lab_l_to_srgb((15, 30, 45, 60, 75, 90)[index])
        tile = np.stack((base * texture + 0.002, base * texture, base * texture - 0.002), axis=-1)
        srgb[top : top + side, left : left + side] = np.clip(tile, 0, 1)


def _patch_box(shape: tuple[int, int]) -> tuple[int, int, int, int]:
    height, width = shape
    side = max(12, round(min(height, width) * PATCH_FRACTION))
    left, top = (width - side) // 2, (height - side) // 2
    return left, top, left + side, top + side


def _stamp_gray_patch(srgb: np.ndarray) -> None:
    height, width = srgb.shape[:2]
    left, top, right, bottom = _patch_box((height, width))
    step = max(1, (bottom - top) // 6)
    for index, lightness in enumerate((15, 30, 45, 60, 75, 90)):
        row_top = top + index * step
        row_bottom = bottom if index == 5 else row_top + step
        srgb[row_top:row_bottom, left:right] = _lab_l_to_srgb(lightness)


def gray_patch_masks(size: int | tuple[int, int] = 512) -> list[np.ndarray]:
    height, width = (size, size) if isinstance(size, int) else size
    left, top, right, bottom = _patch_box((height, width))
    step = max(1, (bottom - top) // 6)
    masks = []
    for index in range(6):
        row_top = top + index * step
        row_bottom = bottom if index == 5 else row_top + step
        mask = np.zeros((height, width), dtype=bool)
        mask[row_top:row_bottom, left:right] = True
        masks.append(mask)
    return masks
