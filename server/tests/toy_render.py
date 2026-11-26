from __future__ import annotations

from io import BytesIO
from typing import Mapping

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter

from lr_style_mcp.fingerprint import HSL_BANDS
from lr_style_mcp.imaging import srgb_to_lab


_RGB_TO_XYZ = np.array(
    [[0.4124564, 0.3575761, 0.1804375],
     [0.2126729, 0.7151522, 0.0721750],
     [0.0193339, 0.1191920, 0.9503041]],
    dtype=np.float64,
)
_XYZ_TO_RGB = np.linalg.inv(_RGB_TO_XYZ)
_XYZ_TO_LMS = np.array(
    [[0.8951, 0.2664, -0.1614], [-0.7502, 1.7135, 0.0367], [0.0389, -0.0685, 1.0296]],
    dtype=np.float64,
)
_LMS_TO_XYZ = np.linalg.inv(_XYZ_TO_LMS)


def _linear_to_srgb(linear: np.ndarray) -> np.ndarray:
    linear = np.clip(linear, 0, 1)
    return np.where(linear <= 0.0031308, 12.92 * linear, 1.055 * linear ** (1 / 2.4) - 0.055)


def _srgb_to_linear(srgb: np.ndarray) -> np.ndarray:
    return np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)


def _lab_to_srgb(lab: np.ndarray) -> np.ndarray:
    fy = (lab[..., 0] + 16) / 116
    fx = fy + lab[..., 1] / 500
    fz = fy - lab[..., 2] / 200
    f = np.stack((fx, fy, fz), axis=-1)
    cube = f**3
    xyz = np.where(cube > 0.0088564517, cube, (116 * f - 16) / 903.3)
    xyz *= np.array([0.95047, 1.0, 1.08883])
    linear = xyz @ _XYZ_TO_RGB.T
    return _linear_to_srgb(linear)


def _smoothstep(low: float, high: float, value: np.ndarray) -> np.ndarray:
    x = np.clip((value - low) / (high - low), 0, 1)
    return x * x * (3 - 2 * x)


def _rgb_to_hsv(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    maximum = np.max(rgb, axis=2)
    minimum = np.min(rgb, axis=2)
    delta = maximum - minimum
    hue = np.zeros(maximum.shape, dtype=np.float64)
    nonzero = delta > 1e-12
    red = nonzero & (maximum == rgb[..., 0])
    green = nonzero & (maximum == rgb[..., 1])
    blue = nonzero & (maximum == rgb[..., 2])
    hue[red] = np.mod((rgb[..., 1][red] - rgb[..., 2][red]) / delta[red], 6)
    hue[green] = (rgb[..., 2][green] - rgb[..., 0][green]) / delta[green] + 2
    hue[blue] = (rgb[..., 0][blue] - rgb[..., 1][blue]) / delta[blue] + 4
    hue = np.mod(hue * 60, 360)
    saturation = np.divide(delta, maximum, out=np.zeros_like(delta), where=maximum > 1e-12)
    return hue, saturation, maximum


def _hsv_to_rgb(hue: np.ndarray, saturation: np.ndarray, value: np.ndarray) -> np.ndarray:
    h = np.mod(hue, 360) / 60
    sector = np.floor(h).astype(np.int32)
    fraction = h - sector
    p = value * (1 - saturation)
    q = value * (1 - fraction * saturation)
    t = value * (1 - (1 - fraction) * saturation)
    out = np.empty((*value.shape, 3), dtype=np.float64)
    choices = (
        (value, t, p), (q, value, p), (p, value, t),
        (p, q, value), (t, p, value), (value, p, q),
    )
    for index, channels in enumerate(choices):
        mask = sector % 6 == index
        for channel in range(3):
            out[..., channel][mask] = channels[channel][mask]
    return out


def _hsl_band_weights(hue: np.ndarray, index: int) -> np.ndarray:
    centres = np.array([centre for _, centre in HSL_BANDS])
    centre = centres[index]
    left_width = (centre - centres[(index - 1) % len(centres)]) % 360
    right_width = (centres[(index + 1) % len(centres)] - centre) % 360
    offset = (hue - centre + 180) % 360 - 180
    width = np.where(offset < 0, left_width, right_width)
    return np.maximum(0.0, 1.0 - np.abs(offset) / width)


def _wb_von_kries(rgb: np.ndarray, params: Mapping[str, float]) -> np.ndarray:
    raw_temp = float(params.get("IncrementalTemperature", params.get("Temperature", 0.0)))
    temp = raw_temp - 5500 if raw_temp > 1000 else raw_temp
    tint = float(params.get("IncrementalTint", params.get("Tint", 0.0)))
    xyz = rgb @ _RGB_TO_XYZ.T
    lms = xyz @ _XYZ_TO_LMS.T
    gains = np.array([np.exp(temp * 0.0022), np.exp(-tint * 0.0022), np.exp(-temp * 0.0022)])
    return (lms * gains) @ _LMS_TO_XYZ.T @ _XYZ_TO_RGB.T


def _grade(lab: np.ndarray, params: Mapping[str, float]) -> np.ndarray:
    params = dict(params)
    for zone in ("Shadow", "Highlight"):
        for suffix, lr_suffix in (("Hue", "Hue"), ("Sat", "Saturation")):
            lr_key = f"SplitToning{zone}{lr_suffix}"
            if lr_key in params:
                params[f"ColorGrade{zone}{suffix}"] = params[lr_key]
    if "SplitToningBalance" in params:
        params["ColorGradeBalance"] = params["SplitToningBalance"]
    if not any(float(params.get(f"ColorGrade{zone}Sat", 0.0)) for zone in ("Shadow", "Midtone", "Highlight")):
        return lab.copy()
    lightness = lab[..., 0]
    blending = float(params.get("ColorGradeBlending", 50.0))
    width = 15 + blending * 0.12
    centres = (24 + float(params.get("ColorGradeBalance", 0.0)) * 0.12, 50.0, 76 + float(params.get("ColorGradeBalance", 0.0)) * 0.12)
    zone_weights = np.stack([np.exp(-0.5 * ((lightness - centre) / width) ** 2) for centre in centres], axis=-1)
    zone_weights /= np.maximum(np.sum(zone_weights, axis=-1, keepdims=True), 1e-12)
    out = lab.copy()
    for index, zone in enumerate(("Shadow", "Midtone", "Highlight")):
        hue = np.deg2rad(float(params.get(f"ColorGrade{zone}Hue", 0.0)))
        amount = float(params.get(f"ColorGrade{zone}Sat", 0.0)) * 0.2 * zone_weights[..., index]
        out[..., 1] += amount * np.cos(hue)
        out[..., 2] += amount * np.sin(hue)
    return out


def toy_render(img_linear: np.ndarray, params: Mapping[str, float]) -> np.ndarray:
    """Render a Lightroom-like grade; returns quantized sRGB float values."""
    linear = np.asarray(img_linear, dtype=np.float64).copy()
    if linear.ndim != 3 or linear.shape[2] != 3:
        raise ValueError("img_linear must be an H×W×3 array")

    linear = _wb_von_kries(linear, params)
    linear *= 2 ** float(params.get("Exposure2012", 0.0))
    shadow_ev = float(params.get("Shadows2012", 0.0)) / 100 * 0.55
    highlight_ev = float(params.get("Highlights2012", 0.0)) / 100 * 0.45
    if shadow_ev or highlight_ev:
        luminance = np.clip(linear @ np.array([0.2126, 0.7152, 0.0722]), 0, 1)
        local_l = gaussian_filter(luminance, sigma=max(2.0, min(linear.shape[:2]) / 80), mode="nearest")
        shadow_mask = 1 - _smoothstep(0.12, 0.48, local_l)
        highlight_mask = _smoothstep(0.48, 0.88, local_l)
        local_gain = 2 ** (shadow_ev * shadow_mask + highlight_ev * highlight_mask)
        linear *= local_gain[..., None]

    contrast = float(params.get("Contrast2012", 0.0)) / 100
    if contrast:
        y = np.clip(linear @ np.array([0.2126, 0.7152, 0.0722]), 1e-5, 1 - 1e-5)
        logit = np.log(y / (1 - y)) + contrast * 8 * (y - 0.18)
        mapped = 1 / (1 + np.exp(-np.clip(logit, -30, 30)))
        linear *= (mapped / y)[..., None]
    blacks = float(params.get("Blacks2012", 0.0))
    if blacks:
        y = np.clip(linear @ np.array([0.2126, 0.7152, 0.0722]), 0, 1)
        lift = np.maximum(0, blacks) / 100 * 0.035 * (1 - _smoothstep(0.08, 0.42, y))
        linear += lift[..., None]
        linear *= np.clip(1 + min(blacks, 0) / 100 * 0.25, 0.65, 1)
    whites = float(params.get("Whites2012", 0.0))
    if whites:
        y = np.clip(linear @ np.array([0.2126, 0.7152, 0.0722]), 0, 1)
        roll = np.maximum(0, whites) / 100 * 0.12 * _smoothstep(0.72, 1.0, y)
        linear *= (1 - roll)[..., None]
        if whites < 0:
            linear *= 1 + max(-0.35, whites / 100 * 0.12)

    srgb = _linear_to_srgb(linear)
    lab = _grade(srgb_to_lab(srgb), params)
    srgb = _lab_to_srgb(lab)

    hue, saturation, value = _rgb_to_hsv(srgb)
    original_hue = hue.copy()
    for index, (name, _) in enumerate(HSL_BANDS):
        if not any(float(params.get(f"{key}Adjustment{name}", 0.0)) for key in ("Hue", "Saturation", "Luminance")):
            continue
        membership = _hsl_band_weights(original_hue, index) * saturation
        hue += membership * float(params.get(f"HueAdjustment{name}", 0.0))
        saturation *= 1 + membership * float(params.get(f"SaturationAdjustment{name}", 0.0)) / 100
        value *= 2 ** (membership * float(params.get(f"LuminanceAdjustment{name}", 0.0)) / 100 * 0.25)
    saturation = np.clip(saturation * (1 + float(params.get("Saturation", 0.0)) / 100), 0, 1)
    vibrance = float(params.get("Vibrance", 0.0)) / 100
    saturation = np.clip(saturation + vibrance * saturation * (1 - saturation), 0, 1)
    srgb = _hsv_to_rgb(hue, saturation, np.clip(value, 0, 1))
    srgb = np.rint(np.clip(srgb, 0, 1) * 255) / 255

    quality = params.get("JPEGQuality")
    if quality is not None:
        buffer = BytesIO()
        Image.fromarray(np.rint(srgb * 255).astype(np.uint8), mode="RGB").save(
            buffer, format="JPEG", quality=int(quality)
        )
        buffer.seek(0)
        with Image.open(buffer) as compressed:
            srgb = np.asarray(compressed.convert("RGB"), dtype=np.float64) / 255
    return srgb.astype(np.float32)
