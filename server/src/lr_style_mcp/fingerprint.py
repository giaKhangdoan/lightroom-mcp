from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

import numpy as np
from scipy.ndimage import gaussian_filter

from .imaging import ImageData, is_grayscale, load_image, srgb_to_lab


L_BINS = np.array([15.0, 30.0, 45.0, 60.0, 75.0, 90.0])
SKIN_HUE = (20.0, 80.0)
SKIN_CHROMA = (8.0, 45.0)
SKIN_LIGHTNESS = (25.0, 90.0)
TINT_SIGMA = 8.0
MEAN_SHIFT_BANDWIDTH = 4.0
MEAN_SHIFT_ITERATIONS = 10
MIN_TINT_RELIABILITY = 0.03
MIN_TINT_PIXELS = 300.0
MIN_SEED_MODE_SHARE = 0.5
MIN_BAND_SHARE = 0.03
MIN_BAND_PIXELS = 1500.0
MIN_CHROMA = 8.0
FULL_CHROMA = 12.0
TINT_EDGE_WEIGHT_FACTOR = 0.3
HSL_BANDS = (
    ("Red", 0.0),
    ("Orange", 30.0),
    ("Yellow", 60.0),
    ("Green", 120.0),
    ("Aqua", 180.0),
    ("Blue", 225.0),
    ("Purple", 270.0),
    ("Magenta", 315.0),
)
TINT_RESIDUAL_SLICE = slice(0, 12)
DEFAULT_WEIGHTS = {
    "tint_mid_high": 2.0,
    "median_l": 1.0,
}


@dataclass(frozen=True)
class BandFingerprint:
    share: float
    chroma: float
    hue: float
    lightness: float
    pixel_count: float


@dataclass(frozen=True)
class Fingerprint:
    tint: np.ndarray
    tint_valid: np.ndarray
    tint_reliability: np.ndarray
    neutral_support: np.ndarray
    tone: Mapping[str, float]
    median_l: float
    bands: Mapping[str, BandFingerprint]
    chroma_mean: float
    chroma_p90: float
    grayscale: bool
    warnings: tuple[str, ...]
    color_pixel_count: int
    chromatic_pixel_count: float
    tint_confidence: np.ndarray | None = None
    skin_share: float = 0.0
    skin_hue: float | None = None
    skin_chroma: float | None = None

    def __post_init__(self):
        if self.tint_confidence is None:
            object.__setattr__(self, "tint_confidence", np.asarray(self.tint_valid, dtype=np.float64).copy())


@dataclass(frozen=True)
class DistanceResult:
    total: float
    components: Mapping[str, float]
    hints: Mapping[str, object]


def _hue_degrees(rgb: np.ndarray) -> np.ndarray:
    maximum = np.max(rgb, axis=1)
    minimum = np.min(rgb, axis=1)
    delta = maximum - minimum
    hue = np.zeros(maximum.shape, dtype=np.float64)
    nonzero = delta > 1e-12
    red = nonzero & (maximum == rgb[:, 0])
    green = nonzero & (maximum == rgb[:, 1])
    blue = nonzero & (maximum == rgb[:, 2])
    hue[red] = 60 * np.mod((rgb[red, 1] - rgb[red, 2]) / delta[red], 6)
    hue[green] = 60 * ((rgb[green, 2] - rgb[green, 0]) / delta[green] + 2)
    hue[blue] = 60 * ((rgb[blue, 0] - rgb[blue, 1]) / delta[blue] + 4)
    return np.mod(hue, 360)


def _band_weights(hue: np.ndarray, index: int) -> np.ndarray:
    centres = np.array([centre for _, centre in HSL_BANDS])
    centre = centres[index]
    previous = centres[(index - 1) % len(centres)]
    following = centres[(index + 1) % len(centres)]
    left_width = (centre - previous) % 360
    right_width = (following - centre) % 360
    offset = (hue - centre + 180) % 360 - 180
    width = np.where(offset < 0, left_width, right_width)
    return np.maximum(0.0, 1.0 - np.abs(offset) / width)


def _mean_shift(values: np.ndarray, weights: np.ndarray, negative_grayness: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
    if float(np.sum(weights)) <= 0:
        return np.zeros(2), np.zeros(2), 0.0

    take = max(1, int(np.ceil(values.shape[0] * 0.15)))
    lowest = np.argpartition(negative_grayness, take - 1)[:take]
    seed_weights = weights[lowest]
    seed = np.average(values[lowest], axis=0, weights=seed_weights)
    centre = seed.copy()

    if values.shape[0] > 8192:
        # Evenly spaced samples keep mean-shift deterministic and bound work on a 512px image.
        sample_indices = np.linspace(0, values.shape[0] - 1, 8192, dtype=np.int32)
        sample_values = values[sample_indices]
        sample_weights = weights[sample_indices]
    else:
        sample_values, sample_weights = values, weights
    for _ in range(MEAN_SHIFT_ITERATIONS):
        delta = sample_values - centre
        kernel = sample_weights * np.exp(-0.5 * np.sum(delta * delta, axis=1) / (MEAN_SHIFT_BANDWIDTH**2))
        kernel_sum = float(np.sum(kernel))
        if kernel_sum <= 1e-12:
            break
        next_centre = np.sum(sample_values * kernel[:, None], axis=0) / kernel_sum
        movement = next_centre - centre
        if float(movement[0] * movement[0] + movement[1] * movement[1]) < 0.0001:
            centre = next_centre
            break
        centre = next_centre

    seed_delta = values[lowest] - centre
    mode_share = float(np.sum(seed_weights[np.sum(seed_delta * seed_delta, axis=1) <= (2 * MEAN_SHIFT_BANDWIDTH) ** 2]) / np.sum(seed_weights))
    return centre, seed, mode_share


def _grayness_index(rgb: np.ndarray) -> np.ndarray:
    linear = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    log_rgb = np.log(np.maximum(linear, 1e-5))
    gradients = []
    for channel in range(3):
        dx = gaussian_filter(log_rgb[..., channel], sigma=1.0, order=(0, 1))
        dy = gaussian_filter(log_rgb[..., channel], sigma=1.0, order=(1, 0))
        gradients.append(np.hypot(dx, dy))
    magnitudes = np.stack(gradients, axis=-1)
    mean = np.mean(magnitudes, axis=-1)
    variation = np.std(magnitudes, axis=-1) / (mean + 1e-5)
    return np.exp(-0.5 * (variation / 0.25) ** 2) * mean / (mean + 0.01)


def _tint_confidence(bin_weight: float, support: float, reliability: float, seed_share: float, drift: float) -> float:
    def ramp(value: float) -> float:
        value = min(max(value, 0.0), 1.0)
        return value * value * (3 - 2 * value)
    return (
        ramp((bin_weight - MIN_TINT_PIXELS) / MIN_TINT_PIXELS)
        * ramp((support - MIN_TINT_PIXELS) / MIN_TINT_PIXELS)
        * ramp((reliability - MIN_TINT_RELIABILITY) / MIN_TINT_RELIABILITY)
        * ramp((seed_share - MIN_SEED_MODE_SHARE) / (1 - MIN_SEED_MODE_SHARE))
        * ramp((2 * MEAN_SHIFT_BANDWIDTH - drift) / MEAN_SHIFT_BANDWIDTH)
    )


def _estimate_tints(
    rgb: np.ndarray,
    lab: np.ndarray,
    pixel_scale: int = 1,
    grayness: np.ndarray | None = None,
    color_mask: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    flat_rgb = rgb.reshape(-1, 3)
    flat_lab = lab.reshape(-1, 3)
    lightness = flat_lab[:, 0]
    if color_mask is None:
        byte_values = np.rint(flat_rgb * 255)
        color_mask = ~np.any((byte_values <= 1) | (byte_values >= 254), axis=1)
    ab = flat_lab[:, 1:3]
    flat_grayness = (_grayness_index(rgb) if grayness is None else grayness).reshape(-1)
    tint = np.zeros((len(L_BINS), 2), dtype=np.float64)
    tint_valid = np.zeros(len(L_BINS), dtype=bool)
    tint_reliability = np.zeros(len(L_BINS), dtype=np.float64)
    neutral_support = np.zeros(len(L_BINS), dtype=np.float64)
    confidence = np.zeros(len(L_BINS), dtype=np.float64)
    for index, centre_l in enumerate(L_BINS):
        weights = np.exp(-0.5 * ((lightness - centre_l) / TINT_SIGMA) ** 2) * color_mask
        bin_weight = float(np.sum(weights))
        if bin_weight * pixel_scale < MIN_TINT_PIXELS:
            continue
        support = weights > 0.01
        values = ab[support]
        bin_weights = weights[support]
        if values.shape[0] == 0:
            continue
        seed_grayness = -flat_grayness[support]
        weighted_grayness = bin_weights * flat_grayness[support]
        support = weighted_grayness > max(float(np.max(weighted_grayness)) * 0.001, 1e-12)
        values = values[support]
        bin_weights = weighted_grayness[support]
        seed_grayness = seed_grayness[support]
        if values.shape[0] == 0 or float(np.sum(bin_weights)) <= 1e-12:
            continue
        tint[index], seed, seed_share = _mean_shift(values, bin_weights, seed_grayness)
        delta_a = values[:, 0] - tint[index, 0]
        delta_b = values[:, 1] - tint[index, 1]
        in_mode = delta_a * delta_a + delta_b * delta_b <= (2 * MEAN_SHIFT_BANDWIDTH) ** 2
        reliability = float(np.sum(bin_weights[in_mode]) / np.sum(bin_weights))
        neutral_support[index] = float(np.sum(bin_weights[in_mode])) * pixel_scale
        tint_reliability[index] = reliability
        drift = float(np.linalg.norm(tint[index] - seed))
        confidence[index] = _tint_confidence(bin_weight * pixel_scale, neutral_support[index],
                                             reliability, seed_share, drift)
        tint_valid[index] = (
            reliability >= MIN_TINT_RELIABILITY
            and drift <= 2 * MEAN_SHIFT_BANDWIDTH
            and seed_share >= MIN_SEED_MODE_SHARE
            and neutral_support[index] >= MIN_TINT_PIXELS
        )
    return tint, tint_valid, tint_reliability, neutral_support, confidence


def _normalize_input(image: ImageData | np.ndarray) -> tuple[np.ndarray, bool, tuple[str, ...]]:
    if isinstance(image, ImageData):
        return np.asarray(image.rgb, dtype=np.float64), image.grayscale, image.warnings
    rgb = np.asarray(image, dtype=np.float64)
    if rgb.ndim != 3 or rgb.shape[2] != 3:
        raise ValueError("image must be an H×W×3 sRGB array")
    return rgb, is_grayscale(srgb_to_lab(rgb)), ()


def analyze(image: ImageData | np.ndarray) -> Fingerprint:
    source_rgb, grayscale, warnings = _normalize_input(image)
    sampling_step = 2 if min(source_rgb.shape[:2]) >= 256 else 1
    rgb = source_rgb[::sampling_step, ::sampling_step]
    pixel_scale = sampling_step * sampling_step
    lab = srgb_to_lab(rgb)
    flat_lab = lab.reshape(-1, 3)
    lightness = flat_lab[:, 0]
    chroma = np.hypot(flat_lab[:, 1], flat_lab[:, 2])
    candidates = ((chroma >= SKIN_CHROMA[0]) & (chroma <= SKIN_CHROMA[1]) &
                  (lightness >= SKIN_LIGHTNESS[0]) & (lightness <= SKIN_LIGHTNESS[1]))
    skin_hues = np.degrees(np.arctan2(flat_lab[candidates, 2], flat_lab[candidates, 1])) % 360
    selected = (skin_hues >= SKIN_HUE[0]) & (skin_hues <= SKIN_HUE[1])
    skin = np.zeros(len(flat_lab), dtype=bool)
    skin[candidates] = selected
    flat_rgb = rgb.reshape(-1, 3)
    byte_values = np.rint(flat_rgb * 255)
    clipped = np.any((byte_values <= 1) | (byte_values >= 254), axis=1)
    color_mask = ~clipped
    color_count = int(np.count_nonzero(color_mask) * pixel_scale)
    tint, tint_valid, tint_reliability, neutral_support, confidence = _estimate_tints(
        rgb, lab, pixel_scale, _grayness_index(rgb), color_mask
    )

    percentiles = np.percentile(lightness, [0.5, 25, 50, 75, 99.5])
    tone = {
        "fade": float(percentiles[0]),
        "ceiling": float(percentiles[4]),
        "mid_slope": float(percentiles[3] - percentiles[1]),
    }
    median_l = float(percentiles[2])

    color_chroma = chroma[color_mask]
    if color_chroma.size:
        chroma_mean = float(np.mean(color_chroma))
        chroma_p90 = float(np.percentile(color_chroma, 90))
    else:
        chroma_mean = chroma_p90 = 0.0

    chroma_ramp = np.clip((chroma - MIN_CHROMA) / (FULL_CHROMA - MIN_CHROMA), 0, 1)
    chromatic = color_mask & (chroma_ramp > 0)
    chromatic_count = float(np.sum(chroma_ramp[chromatic]) * pixel_scale)
    bands: dict[str, BandFingerprint] = {}
    if chromatic_count:
        sample_chromatic = chromatic
        sample_chromatic_count = float(np.sum(chroma_ramp[sample_chromatic]))
        hues = _hue_degrees(flat_rgb[sample_chromatic])
        band_chroma = chroma[sample_chromatic]
        band_l = lightness[sample_chromatic]
        lab_hue = np.arctan2(flat_lab[sample_chromatic, 2], flat_lab[sample_chromatic, 1])
        ramp_weight = chroma_ramp[sample_chromatic]
        sin_lab_hue, cos_lab_hue = np.sin(lab_hue), np.cos(lab_hue)
        count_scale = pixel_scale
        for index, (name, _) in enumerate(HSL_BANDS):
            membership = _band_weights(hues, index) * ramp_weight
            total = float(np.sum(membership))
            if total <= 1e-12:
                bands[name] = BandFingerprint(0.0, 0.0, 0.0, 0.0, 0.0)
                continue
            sin_h = float(np.sum(sin_lab_hue * membership))
            cos_h = float(np.sum(cos_lab_hue * membership))
            bands[name] = BandFingerprint(
                share=total / max(sample_chromatic_count, 1e-12),
                chroma=float(np.sum(band_chroma * membership) / total),
                hue=float(np.arctan2(sin_h, cos_h)),
                lightness=float(np.sum(band_l * membership) / total),
                pixel_count=total * count_scale,
            )
    else:
        bands = {name: BandFingerprint(0.0, 0.0, 0.0, 0.0, 0.0) for name, _ in HSL_BANDS}

    return Fingerprint(
        tint=tint,
        tint_valid=tint_valid,
        tint_reliability=tint_reliability,
        neutral_support=neutral_support,
        tone=tone,
        median_l=median_l,
        bands=bands,
        chroma_mean=chroma_mean,
        chroma_p90=chroma_p90,
        grayscale=grayscale,
        warnings=warnings,
        color_pixel_count=color_count,
        chromatic_pixel_count=chromatic_count,
        tint_confidence=confidence,
        skin_share=float(np.mean(skin)),
        skin_hue=float(np.median(skin_hues[selected])) if np.any(skin) else None,
        skin_chroma=float(np.median(chroma[skin])) if np.any(skin) else None,
    )


def analyze_image(path: str | Path) -> Fingerprint:
    return analyze(load_image(path))


def _entries(
    fp_ref: Fingerprint,
    fp_cur: Fingerprint,
    weights: Mapping[str, float],
    brightness: str,
) -> list[tuple[str, float, float, bool]]:
    if brightness not in ("keep", "match"):
        raise ValueError("brightness must be 'keep' or 'match'")
    entries: list[tuple[str, float, float, bool]] = []
    for index in range(len(L_BINS)):
        active = not fp_ref.grayscale and fp_ref.tint_valid[index] and fp_cur.tint_valid[index]
        tint_weight = weights["tint_mid_high"] * (TINT_EDGE_WEIGHT_FACTOR if index in (0, 1, 5) else 1.0)
        for channel in range(2):
            delta = fp_cur.tint[index, channel] - fp_ref.tint[index, channel] if active else 0.0
            entries.append(("tint", float(delta), tint_weight, active))

    if brightness == "match":
        entries.append(("brightness", fp_cur.median_l - fp_ref.median_l, weights["median_l"], True))
    return entries


def hints(fp_ref: Fingerprint, fp_cur: Fingerprint) -> dict[str, object]:
    result: dict[str, object] = {
        "note": "Content-dependent hints for reference only",
        "tone_delta_l": {key: fp_cur.tone[key] - fp_ref.tone[key] for key in ("fade", "ceiling", "mid_slope")},
        "global_chroma_delta": {
            "mean": fp_cur.chroma_mean - fp_ref.chroma_mean,
            "p90": fp_cur.chroma_p90 - fp_ref.chroma_p90,
        },
    }
    bands = {}
    for name in (band for band, _ in HSL_BANDS):
        ref_band = fp_ref.bands[name]
        cur_band = fp_cur.bands[name]
        active = (
            not fp_ref.grayscale
            and min(ref_band.share, cur_band.share) >= MIN_BAND_SHARE
            and min(ref_band.pixel_count, cur_band.pixel_count) >= MIN_BAND_PIXELS
        )
        if active:
            hue_delta = (cur_band.hue - ref_band.hue + np.pi) % (2 * np.pi) - np.pi
            bands[name] = {
                "chroma_delta": cur_band.chroma - ref_band.chroma,
                "hue_delta_degrees": float(np.degrees(hue_delta)),
                "lightness_delta": cur_band.lightness - ref_band.lightness,
            }
    result["bands"] = bands
    return result


def residuals(
    fp_ref: Fingerprint,
    fp_cur: Fingerprint,
    weights: Mapping[str, float] | None = None,
    brightness: str = "keep",
) -> np.ndarray:
    effective_weights = DEFAULT_WEIGHTS if weights is None else {**DEFAULT_WEIGHTS, **weights}
    entries = _entries(fp_ref, fp_cur, effective_weights, brightness)
    return np.array([delta * np.sqrt(weight) for _, delta, weight, _ in entries], dtype=np.float64)


def distance(
    fp_ref: Fingerprint,
    fp_cur: Fingerprint,
    weights: Mapping[str, float] | None = None,
    brightness: str = "keep",
) -> DistanceResult:
    effective_weights = DEFAULT_WEIGHTS if weights is None else {**DEFAULT_WEIGHTS, **weights}
    entries = _entries(fp_ref, fp_cur, effective_weights, brightness)
    grouped: dict[str, float] = {}
    for component, delta, weight, active in entries:
        if not active:
            continue
        grouped[component] = grouped.get(component, 0.0) + weight * delta * delta
    components = {key: float(np.sqrt(value)) for key, value in grouped.items()}
    return DistanceResult(total=float(np.sqrt(sum(grouped.values()))), components=components, hints=hints(fp_ref, fp_cur))
