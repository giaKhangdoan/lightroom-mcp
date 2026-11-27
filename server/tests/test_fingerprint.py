from __future__ import annotations

import time
from dataclasses import replace
from functools import lru_cache

import numpy as np
import pytest

from lr_style_mcp import analyze, analyze_image, distance, hints, residuals, srgb_to_lab
from lr_style_mcp.fingerprint import L_BINS, TINT_RESIDUAL_SLICE, TINT_SIGMA
from lr_style_mcp.imaging import ImageData
from scenes import gray_patch_masks, make_scenes
from toy_render import toy_render


@pytest.fixture(scope="session")
def cached_scenes():
    def freeze_fingerprint(value):
        for array in (value.tint, value.tint_valid, value.tint_reliability, value.neutral_support):
            array.setflags(write=False)
        return value

    @lru_cache(maxsize=None)
    def scenes(seed, size, include_real, fraction):
        images = make_scenes(seed=seed, size=size, include_real=include_real, surface_fraction=fraction)
        for image in images.values():
            image.setflags(write=False)
        return images

    @lru_cache(maxsize=None)
    def rendered(seed, size, include_real, fraction, name, params):
        image = toy_render(scenes(seed, size, include_real, fraction)[name], dict(params))
        image.setflags(write=False)
        return image, freeze_fingerprint(analyze(image))

    @lru_cache(maxsize=None)
    def fingerprint(seed, size, include_real, fraction, name):
        return freeze_fingerprint(analyze(scenes(seed, size, include_real, fraction)[name]))

    return scenes, rendered, fingerprint


def _grade_b(shift: float) -> dict[str, float]:
    sat = shift / 0.2
    return {
        key: value
        for zone in ("Shadow", "Midtone", "Highlight")
        for key, value in ((f"ColorGrade{zone}Hue", 90), (f"ColorGrade{zone}Sat", sat))
    }


def _style(shift: float, contrast: float, saturation: float) -> dict[str, float]:
    return {**_grade_b(shift), "Contrast2012": contrast, "Saturation": saturation}


def _lowest_chroma_tints(rgb: np.ndarray, lab: np.ndarray) -> list[np.ndarray]:
    lab = lab.reshape(-1, 3)
    flat = np.asarray(rgb).reshape(-1, 3)
    byte_values = np.rint(flat * 255)
    keep = ~np.any((byte_values <= 1) | (byte_values >= 254), axis=1)
    chroma = np.hypot(lab[:, 1], lab[:, 2])
    estimates = []
    for centre_l in L_BINS:
        weights = np.exp(-0.5 * ((lab[:, 0] - centre_l) / TINT_SIGMA) ** 2) * keep
        support = weights > 0.01
        bin_chroma = chroma[support]
        count = max(1, int(np.ceil(len(bin_chroma) * 0.15)))
        selected = np.argpartition(bin_chroma, count - 1)[:count]
        values = lab[support, 1:3][selected]
        selected_weights = weights[support][selected]
        estimates.append(np.average(values, axis=0, weights=selected_weights))
    return estimates


def _lab_to_srgb(lab: np.ndarray) -> np.ndarray:
    fy = (lab[..., 0] + 16) / 116
    f = np.stack((fy + lab[..., 1] / 500, fy, fy - lab[..., 2] / 200), axis=-1)
    cube = f**3
    xyz = np.where(cube > 0.0088564517, cube, (116 * f - 16) / 903.3)
    xyz *= np.array([0.95047, 1.0, 1.08883])
    linear = xyz @ np.array(
        [[3.2404542, -1.5371385, -0.4985314], [-0.9692660, 1.8760108, 0.0415560], [0.0556434, -0.2040259, 1.0572252]],
    ).T
    return np.where(linear <= 0.0031308, 12.92 * linear, 1.055 * np.maximum(linear, 0) ** (1 / 2.4) - 0.055)


def test_t1_gray_pixel_and_lowest_chroma_on_mixed_scenes(cached_scenes):
    size = 384
    get_scenes, get_rendered, _ = cached_scenes
    scenes = get_scenes(41, size, False, 0.18)
    patch_masks = gray_patch_masks((size, size))
    patch_fraction = sum(mask.sum() for mask in patch_masks) / patch_masks[0].size
    assert patch_fraction <= 0.05

    errors = {cast: {method: [[] for _ in L_BINS] for method in ("gray_pixel", "lowest_chroma")} for cast in ("grade", "wb")}
    reliability = {cast: [[] for _ in L_BINS] for cast in ("grade", "wb")}
    valid_per_cast: list[tuple[str, str, float, int]] = []
    for name in scenes:
        for cast in ("grade", "wb"):
            for shift in (3, 6, 10, 14, 17, 20):
                params = _grade_b(shift) if cast == "grade" else {"IncrementalTemperature": shift * 7.6}
                rendered, fingerprint = get_rendered(41, size, False, 0.18, name, tuple(sorted(params.items())))
                sampled = rendered[::2, ::2]
                gray_tint, gray_valid, gray_reliability = fingerprint.tint, fingerprint.tint_valid, fingerprint.tint_reliability
                truth_lab = srgb_to_lab(rendered)
                lowest_tints = _lowest_chroma_tints(sampled, truth_lab[::2, ::2])
                sample_count = 0
                for index, mask in enumerate(patch_masks):
                    truth = np.median(truth_lab[mask], axis=0)[1:3]
                    lowest_tint = lowest_tints[index]
                    if gray_valid[index]:
                        errors[cast]["gray_pixel"][index].append(float(np.linalg.norm(gray_tint[index] - truth)))
                        errors[cast]["lowest_chroma"][index].append(float(np.linalg.norm(lowest_tint - truth)))
                        reliability[cast][index].append(float(gray_reliability[index]))
                        sample_count += 1
                cast_lab = np.median(truth_lab[patch_masks[3]], axis=0)
                assert abs(cast_lab[2] - shift) <= 1, f"{cast} requested b* +{shift}, got +{cast_lab[2]:.2f}"
                valid_per_cast.append((name, cast, shift, sample_count))

    for cast, values in errors.items():
        for index, lightness in enumerate(L_BINS):
            gray_errors = values["gray_pixel"][index]
            lowest_errors = values["lowest_chroma"][index]
            print(f"T1 {cast} L{lightness:.0f}: gray-pixel={np.mean(gray_errors):.3f}, lowest-chroma={np.mean(lowest_errors):.3f} delta-ab, valid={len(gray_errors)}/36, reliability={np.mean(reliability[cast][index]):.3f}")
    gray_means = {cast: float(np.mean(sum(values["gray_pixel"][2:5], []))) for cast, values in errors.items()}
    lowest_means = {cast: float(np.mean(sum(values["lowest_chroma"][2:5], []))) for cast, values in errors.items()}
    print(f"T1 L45-L75 mean delta-ab: gray-pixel grade={gray_means['grade']:.3f} WB={gray_means['wb']:.3f}; lowest-chroma grade={lowest_means['grade']:.3f} WB={lowest_means['wb']:.3f}")
    assert lowest_means["grade"] > 1.0, f"T1 grade lowest-chroma mean unexpectedly passed: {lowest_means['grade']:.3f} Δab"
    assert lowest_means["wb"] > 1.0, f"T1 WB lowest-chroma mean unexpectedly passed: {lowest_means['wb']:.3f} Δab"
    assert min(count for _, _, _, count in valid_per_cast) >= 3
    assert gray_means["grade"] <= 1.0 and gray_means["wb"] <= 1.0, f"T1 gray-pixel mean Δab grade={gray_means['grade']:.3f}, WB={gray_means['wb']:.3f}"


def test_t2_tint_led_style_pairs(cached_scenes):
    get_scenes, get_rendered, _ = cached_scenes
    scenes = get_scenes(92, 512, True, 0.18)
    pairs = {
        "grade": (_grade_b(3), _grade_b(8)),
        "wb": ({"IncrementalTemperature": -60}, {"IncrementalTemperature": 60}),
        "split": (
            {"ColorGradeShadowHue": 210, "ColorGradeShadowSat": 30, "ColorGradeHighlightHue": 50, "ColorGradeHighlightSat": 30},
            {"ColorGradeShadowHue": 50, "ColorGradeShadowSat": 30, "ColorGradeHighlightHue": 210, "ColorGradeHighlightSat": 30},
        ),
    }
    names = tuple(scenes)
    ratios = {}
    for axis, (first_style, second_style) in pairs.items():
        first = {name: get_rendered(92, 512, True, 0.18, name, tuple(sorted(first_style.items())))[1] for name in names}
        second = {name: get_rendered(92, 512, True, 0.18, name, tuple(sorted(second_style.items())))[1] for name in names}
        same = float(np.mean([distance(first[left], first[right]).total for i, left in enumerate(names) for right in names[i + 1 :]]))
        different = float(np.mean([distance(first[name], second[name]).total for name in names]))
        ratios[axis] = same / different
        print(f"T2 {axis}: same={same:.3f}, different={different:.3f}, ratio={ratios[axis]:.3f}")
    mean_ratio = float(np.mean(list(ratios.values())))
    print(f"T2 tint mean ratio={mean_ratio:.3f}")
    for axis, ratio in ratios.items():
        assert ratio < 0.5, f"T2 {axis} ratio={ratio:.3f}; per-axis={ratios}"


@pytest.mark.report
def test_report_content_dependent_hints(cached_scenes):
    get_scenes, get_rendered, _ = cached_scenes
    scenes = get_scenes(92, 512, True, 0.18)
    hint_pairs = {
        "contrast": ({"Contrast2012": -8}, {"Contrast2012": 8}),
        "saturation": ({"Saturation": -10}, {"Saturation": 10}),
        "fade": ({}, {"Blacks2012": 30}),
        "hsl_hue": ({}, {"HueAdjustmentOrange": 20, "HueAdjustmentGreen": -20}),
    }
    names = tuple(scenes)
    common = {name: get_rendered(92, 512, True, 0.18, name, ())[1] for name in names}

    def hint_value(first, second, axis):
        values = hints(first, second)
        if axis == "contrast":
            return abs(values["tone_delta_l"]["mid_slope"])
        if axis == "fade":
            return abs(values["tone_delta_l"]["fade"])
        if axis == "saturation":
            return abs(values["global_chroma_delta"]["mean"])
        bands = values["bands"]
        return float(np.mean([abs(band["hue_delta_degrees"]) for band in bands.values()])) if bands else 0.0

    for axis, (first_style, second_style) in hint_pairs.items():
        first = common if not first_style else {name: get_rendered(92, 512, True, 0.18, name, tuple(sorted(first_style.items())))[1] for name in names}
        second = {name: get_rendered(92, 512, True, 0.18, name, tuple(sorted(second_style.items())))[1] for name in names}
        same = float(np.mean([hint_value(first[left], first[right], axis) for i, left in enumerate(names) for right in names[i + 1 :]]))
        different = float(np.mean([hint_value(first[name], second[name], axis) for name in names]))
        ratio = same / different if different else float("inf")
        print(f"hint {axis}: same={same:.3f}, different={different:.3f}, ratio={ratio:.3f}")

    tint_pairs = {
        "shadow teal 20 vs 0": ({"ColorGradeShadowHue": 180, "ColorGradeShadowSat": 20}, {}),
        "shadow teal 20 vs orange 20": ({"ColorGradeShadowHue": 180, "ColorGradeShadowSat": 20}, {"ColorGradeShadowHue": 30, "ColorGradeShadowSat": 20}),
        "midtone magenta 15 vs 0": ({"ColorGradeMidtoneHue": 300, "ColorGradeMidtoneSat": 15}, {}),
        "highlight warm 20 vs 0": ({"ColorGradeHighlightHue": 50, "ColorGradeHighlightSat": 20}, {}),
        "highlight warm 15 vs 30": ({"ColorGradeHighlightHue": 50, "ColorGradeHighlightSat": 15}, {"ColorGradeHighlightHue": 50, "ColorGradeHighlightSat": 30}),
        "b+5 vs b+7": (_grade_b(5), _grade_b(7)),
        "WB +10 vs +25": ({"IncrementalTemperature": 10}, {"IncrementalTemperature": 25}),
    }
    for label, (first_style, second_style) in tint_pairs.items():
        first = {name: get_rendered(92, 512, True, 0.18, name, tuple(sorted(first_style.items())))[1] for name in names}
        second = {name: get_rendered(92, 512, True, 0.18, name, tuple(sorted(second_style.items())))[1] for name in names}
        same = float(np.mean([distance(first[left], first[right]).total for i, left in enumerate(names) for right in names[i + 1 :]]))
        different = float(np.mean([distance(first[name], second[name]).total for name in names]))
        ratio = same / different if different else float("inf")
        print(f"tint report {label}: same={same:.3f}, different={different:.3f}, ratio={ratio:.3f}")


@pytest.mark.report
def test_report_neutral_support_in_missing_or_small_surfaces(cached_scenes):
    get_scenes, get_rendered, _ = cached_scenes
    results = {}
    for label, fraction in (("none", 0.0), ("small", 0.08)):
        scenes = get_scenes(41, 384, False, fraction)
        errors = [[] for _ in L_BINS]
        for name in scenes:
            for params in (_grade_b(3), _grade_b(10), _grade_b(20), {"IncrementalTemperature": 3 * 7.6}, {"IncrementalTemperature": 10 * 7.6}, {"IncrementalTemperature": 20 * 7.6}):
                rendered, fp = get_rendered(41, 384, False, fraction, name, tuple(sorted(params.items())))
                lab = srgb_to_lab(rendered)
                for index in (2, 3, 4):
                    if fp.tint_valid[index]:
                        truth = np.median(lab[gray_patch_masks(rendered.shape[:2])[index]], axis=0)[1:3]
                        errors[index].append(float(np.linalg.norm(fp.tint[index] - truth)))
        results[label] = [(len(errors[i]), max(errors[i], default=0)) for i in (2, 3, 4)]
        print(f"neutral support {label} L45/L60/L75 (valid, max delta-ab): {results[label]}")


def test_sodium_cast_keeps_reliable_bins_and_recovers_each_neutral_bin():
    linear = make_scenes(seed=112, include_real=False)["night"]
    source = np.where(linear <= 0.0031308, linear * 12.92, 1.055 * linear ** (1 / 2.4) - 0.055)
    source_lab = srgb_to_lab(source)
    source_lab[..., 2] += 38
    cast = np.clip(_lab_to_srgb(source_lab), 0, 1)
    fp = analyze(cast)
    patch_masks = gray_patch_masks(cast.shape[:2])
    cast_lab = srgb_to_lab(cast)
    white = cast_lab[patch_masks[5]]
    assert float(np.median(np.hypot(white[:, 1], white[:, 2]))) > 30
    valid = np.flatnonzero(fp.tint_valid)
    assert len(valid) >= 3
    errors = []
    for index in valid:
        truth = np.median(cast_lab[patch_masks[index]], axis=0)[1:3]
        errors.append(float(np.linalg.norm(fp.tint[index] - truth)))
    maximum_error = max(errors)
    assert maximum_error <= 2.0, f"sodium tint valid bins={len(valid)}/6 max Δab={maximum_error:.3f}"


def test_band_only_in_reference_is_excluded_and_residual_length_is_fixed(cached_scenes):
    _, _, fingerprint = cached_scenes
    reference = fingerprint(23, 512, False, 0.18, "sky")
    target = fingerprint(23, 512, False, 0.18, "foliage")
    result = distance(reference, target)
    assert reference.bands["Blue"].share >= 0.03
    assert target.bands["Blue"].share < 0.03
    first = residuals(reference, target)
    changed_validity = replace(target, tint_valid=np.logical_not(target.tint_valid))
    second = residuals(reference, changed_validity)
    assert first.size == second.size
    assert "Blue" not in result.hints["bands"]
    assert len(first) == 12
    for index in range(6):
        if not (reference.tint_valid[index] and changed_validity.tint_valid[index]):
            tint = second[TINT_RESIDUAL_SLICE].reshape(6, 2)
            assert np.all(tint[index] == 0)


def test_edge_tint_bins_have_lower_distance_weight(cached_scenes):
    image = cached_scenes[2](23, 128, False, 0.18, "balanced")
    reference = replace(image, tint=np.zeros((6, 2)), tint_valid=np.ones(6, dtype=bool), grayscale=False)
    target = replace(reference, tint=np.ones((6, 2)))
    tint_residuals = residuals(reference, target)[TINT_RESIDUAL_SLICE].reshape(6, 2)
    assert np.allclose(tint_residuals[[0, 1, 5]] ** 2, 0.3 * tint_residuals[2:5] ** 2)


def test_content_hints_are_separate_from_optimizer_residuals(cached_scenes):
    image = cached_scenes[2](23, 128, False, 0.18, "balanced")
    changed = replace(image, tone={key: value + 5 for key, value in image.tone.items()}, chroma_mean=image.chroma_mean + 3, median_l=image.median_l + 2)
    result = distance(image, changed)
    assert np.allclose(residuals(image, changed), 0)
    assert result.total == 0
    assert result.hints["tone_delta_l"]["fade"] == 5
    assert result.hints["global_chroma_delta"]["mean"] == 3
    assert "Content-dependent" in result.hints["note"]
    assert len(image.neutral_support) == len(L_BINS)
    assert np.all(image.neutral_support >= 0)
    matched = residuals(image, changed, brightness="match")
    assert len(matched) == 13 and matched[-1] == 2


def test_renderer_preserves_neutral_grays_and_has_realistic_wb():
    neutral = np.full((32, 32, 3), 0.18, dtype=np.float32)
    base = toy_render(neutral, {})
    adjusted = toy_render(neutral, {"Vibrance": 80, "HueAdjustmentRed": 80, "SaturationAdjustmentRed": 80, "LuminanceAdjustmentRed": 80})
    assert np.max(np.abs(adjusted - base)) <= 1 / 255
    base_b = srgb_to_lab(base)[16, 16, 2]
    for temp in (-100, 100):
        shifted = srgb_to_lab(toy_render(neutral, {"IncrementalTemperature": temp}))[16, 16, 2] - base_b
        assert 10 <= abs(shifted) <= 20


def test_real_images_are_loaded_at_512_and_masks_fit(tmp_path, monkeypatch):
    from PIL import Image

    path = tmp_path / "sample.png"
    Image.new("RGB", (200, 100), (80, 100, 150)).save(path)
    monkeypatch.setenv("LRSM_REAL_IMAGES", str(path))
    image = make_scenes(size=32, include_real=True)["real_sample"]
    assert image.shape == (100, 200, 3)
    assert all(mask.shape == image.shape[:2] for mask in gray_patch_masks(image.shape[:2]))


def test_grayscale_reference_has_no_active_tint_residuals(tmp_path):
    from PIL import Image

    path = tmp_path / "gray.png"
    Image.fromarray(np.tile(np.arange(256, dtype=np.uint8), (256, 1)), "L").save(path)
    gray = analyze_image(path)
    color = analyze(np.asarray(Image.open(path).convert("RGB"), dtype=np.float32) / 255)
    result = distance(gray, color)
    assert gray.grayscale
    assert set(result.components) <= {"tint"}
    assert np.all(residuals(gray, color) == 0)
    assert len(residuals(gray, color, brightness="match")) == 13


@pytest.mark.slow
def test_analyze_512px_is_under_150ms():
    linear = make_scenes(seed=17, include_real=False)["balanced"]
    srgb = np.where(linear <= 0.0031308, linear * 12.92, 1.055 * linear ** (1 / 2.4) - 0.055)
    image = ImageData(srgb, False, (), (512, 512))
    analyze(image)
    timings = []
    for _ in range(5):
        started = time.perf_counter()
        analyze(image)
        timings.append((time.perf_counter() - started) * 1000)
    median_ms = float(np.median(timings))
    assert median_ms <= 150, f"analyze median={median_ms:.1f} ms; samples={timings}"


def test_analyze_unchanged_from_phase07_baseline():
    import json
    from pathlib import Path
    from lr_style_mcp.server import report
    expected = json.loads((Path(__file__).parent / 'data' / 'fingerprint-before-phase07.json').read_text(encoding='utf-8'))
    def compare(a, b):
        if isinstance(a, dict):
            assert a.keys() == b.keys()
            for key in a:
                compare(a[key], b[key])
        elif isinstance(a, (list, tuple)):
            assert len(a) == len(b)
            for left, right in zip(a, b):
                compare(left, right)
        elif isinstance(a, (int, float)) and not isinstance(a, bool):
            assert abs(a - b) <= 1e-9
        else:
            assert a == b
    for name, linear in make_scenes(seed=17, include_real=False).items():
        srgb = np.where(linear <= 0.0031308, linear * 12.92, 1.055 * linear ** (1 / 2.4) - 0.055)
        actual = report(analyze(ImageData(srgb, False, (), (512, 512))))
        for key in ('skin_share', 'skin_hue', 'skin_chroma'):
            actual.pop(key)
        compare(actual, expected[name])

def test_skin_statistics_synthetic_patches():
    from lr_style_mcp.fingerprint import analyze
    skin = np.tile(np.array([0.65, 0.45, 0.35]), (40, 40, 1))
    other = np.tile(np.array([0.2, 0.3, 0.7]), (40, 40, 1))
    mixed = analyze(np.concatenate([skin, other], axis=1))
    assert mixed.skin_share == pytest.approx(0.5)
    assert 20 <= mixed.skin_hue <= 80 and 8 <= mixed.skin_chroma <= 45
    absent = analyze(other)
    assert absent.skin_share == 0 and absent.skin_hue is None and absent.skin_chroma is None
