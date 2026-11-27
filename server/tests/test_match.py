from __future__ import annotations

import json
import os
from functools import lru_cache
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from lr_style_mcp.fingerprint import analyze, distance
from lr_style_mcp.imaging import srgb_to_lab
from lr_style_mcp.match import match
from scenes import gray_patch_masks, make_scenes
from toy_render import _lab_to_srgb, toy_render


DATA = Path(__file__).with_name("data")
KEYS = json.loads((DATA / "keys-toy.json").read_text(encoding="utf-8"))
GAINS = json.loads((DATA / "gains-toy.json").read_text(encoding="utf-8"))
SCOPE_A = {"IncrementalTemperature", "IncrementalTint", "SplitToningShadowHue",
           "SplitToningShadowSaturation", "ColorGradeMidtoneHue", "ColorGradeMidtoneSat",
           "SplitToningHighlightHue", "SplitToningHighlightSaturation", "SplitToningBalance",
           "ColorGradeBlending"}


@pytest.fixture(scope="session")
def render_factory():
    @lru_cache(maxsize=None)
    def create(seed=41, fraction=0.18):
        scenes = make_scenes(seed=seed, size=256, include_real=False, surface_fraction=fraction)

        @lru_cache(maxsize=None)
        def image(name, settings):
            return toy_render(scenes[name], dict(settings))

        @lru_cache(maxsize=None)
        def render(name, settings):
            rendered = image(name, settings)
            return rendered, analyze(rendered)

        render.image = image
        render.scenes = scenes
        return render
    return create


@pytest.fixture(scope="session")
def renders(render_factory):
    return render_factory()


@pytest.fixture(scope="session")
def t3_adjacent_results(renders):
    grade = {"IncrementalTemperature": 40, "IncrementalTint": 15,
             "SplitToningShadowHue": 210, "SplitToningShadowSaturation": 35,
             "ColorGradeMidtoneHue": 310, "ColorGradeMidtoneSat": 30,
             "SplitToningHighlightHue": 55, "SplitToningHighlightSaturation": 40}
    names = ("foliage", "sky", "snow", "night", "portrait", "balanced")
    reductions, errors, violations = [], [], []
    for index in range(8):
        reference_name = names[index % len(names)]
        target_name = names[(index + 1 + index // len(names)) % len(names)]
        ref_image, ref = renders(reference_name, tuple(sorted(grade.items())))
        _, initial = renders(target_name, ())
        _, oracle = renders(target_name, tuple(sorted(grade.items())))
        clock = [0]
        def evaluate(settings):
            clock[0] += 1.61
            return renders(target_name, tuple(sorted(settings.items())))[1]
        settings, report = match(ref, evaluate, {}, GAINS, KEYS, "keep", 22 * 1.61 + 1e-8, "jpeg", 1.61,
                                 now=lambda: clock[0])
        image, final = renders(target_name, tuple(sorted(settings.items())))
        fixed = ref.tint_valid & initial.tint_valid
        before = distance(ref, replace(initial, tint_valid=fixed)).total
        after = distance(ref, replace(final, tint_valid=fixed)).total
        floor = distance(ref, replace(oracle, tint_valid=fixed)).total
        gap = (before - after) / (before - floor) if before != floor else float("nan")
        actual_before = distance(ref, initial).total
        actual_after = distance(ref, final).total
        reductions.append(100 * (actual_before - actual_after) / actual_before if actual_before else float("nan"))
        masks = gray_patch_masks(image.shape[:2])
        lab, ref_lab = srgb_to_lab(image), srgb_to_lab(ref_image)
        band_errors = [abs(float(np.median(lab[mask, 2]) - np.median(ref_lab[mask, 2])))
                       for mask in masks[2:5]]
        valid = ref.tint_valid[2:5]
        errors.extend(error for error, usable in zip(band_errors, valid) if usable)
        if not np.any(valid):
            assert report["stop_reason"] == "no_comparable_bins" or report["warnings"]
        print(f"T3 pair {index}: start={before:.2f} achieved={after:.2f} oracle={floor:.2f} "
              f"reduction={(100 * (before - after) / before if before else float('nan')):.2f}% "
              f"gap_closed={gap:.2%} b_error45-75={band_errors} "
              f"evals={report['evaluations']} sliders={report['slider_count']} bounds={report['bounds_hit']} "
              f"bins_start={(ref.tint_valid & initial.tint_valid).astype(int)} "
              f"bins_end={(ref.tint_valid & final.tint_valid).astype(int)}")
        if report["evaluations"] > 22 or report["slider_count"] > 25 or report["bounds_hit"]:
            violations.append((reference_name, target_name, report["bounds_hit"]))
        if np.any(valid) and report["stop_reason"] == "no_comparable_bins":
            violations.append((reference_name, target_name, "no_comparable_bins"))
        allowed = {"IncrementalTemperature", "IncrementalTint", "SplitToningShadowHue",
                   "SplitToningShadowSaturation", "ColorGradeMidtoneHue", "ColorGradeMidtoneSat",
                   "SplitToningHighlightHue", "SplitToningHighlightSaturation", "SplitToningBalance",
                   "ColorGradeBlending"}
        assert set(report["changed"]) <= allowed
    assert np.mean(reductions) >= 60, f"T3 mean reduction={np.mean(reductions):.2f}%; {reductions}"
    assert not violations, violations
    return errors


@pytest.fixture(scope="session", params=[(7, False), (41, True), (41, False)])
def t3_independent_results(request, render_factory):
    seed, grade_only = request.param
    names = ("foliage", "sky", "snow", "night", "portrait", "balanced")
    grade = {"IncrementalTemperature": 40, "IncrementalTint": 15,
             "SplitToningShadowHue": 210, "SplitToningShadowSaturation": 35,
             "ColorGradeMidtoneHue": 310, "ColorGradeMidtoneSat": 30,
             "SplitToningHighlightHue": 55, "SplitToningHighlightSaturation": 40}
    if grade_only:
        grade = {key: value for key, value in grade.items() if not key.startswith("Incremental")}
    render = render_factory(seed)
    pairs = [(names[i], names[(i + 3) % 6]) for i in range(6)] + [("snow", "night"), ("night", "snow")]
    reductions, errors, failures = [], [], []
    for name_a, name_b in pairs:
        ref_image, ref = render(name_a, tuple(sorted(grade.items())))
        _, initial = render(name_b, ())
        _, oracle = render(name_b, tuple(sorted(grade.items())))
        clock = [0.0]
        seen = []
        def evaluate(settings):
            clock[0] += 1.61
            seen.append(dict(settings))
            return render(name_b, tuple(sorted(settings.items())))[1]
        settings, report = match(ref, evaluate, {}, GAINS, KEYS, "keep", 35.42 + 1e-6,
                                 "jpeg", 1.61, now=lambda: clock[0])
        image, final = render(name_b, tuple(sorted(settings.items())))
        fixed = ref.tint_valid & initial.tint_valid
        before = distance(ref, replace(initial, tint_valid=fixed)).total
        after = distance(ref, replace(final, tint_valid=fixed)).total
        oracle_distance = distance(ref, replace(oracle, tint_valid=fixed)).total
        reduction = 100 * (before - after) / before if before else float("nan")
        lab, ref_lab = srgb_to_lab(image), srgb_to_lab(ref_image)
        pair_errors = [abs(float(np.median(lab[mask, 2]) - np.median(ref_lab[mask, 2])))
                       for mask in gray_patch_masks(image.shape[:2])[2:5]]
        reductions.append(reduction)
        valid = ref.tint_valid[2:5]
        errors.extend(error for error, usable in zip(pair_errors, valid) if usable)
        if not np.any(valid):
            assert report["stop_reason"] == "no_comparable_bins" or report["warnings"]
        if (np.any(valid) and report["stop_reason"] == "no_comparable_bins") or report["bounds_hit"]:
            failures.append((name_a, name_b, report["stop_reason"], report["bounds_hit"]))
        print(f"T3 seed={seed} grade_only={grade_only} {name_a}->{name_b} start={before:.2f} "
              f"end={after:.2f} oracle={oracle_distance:.2f} reduction={reduction:.2f} "
              f"errors45-75={[round(x, 2) for x in pair_errors]} evals={report['evaluations']} "
              f"bounds={report['bounds_hit']} stop={report['stop_reason']}")
        if seed == 7 and not grade_only and name_a == "sky" and name_b == "portrait":
            print(f"sky->portrait settings: start={seen[0]} init={seen[2]} final={settings}")
        assert report["evaluations"] <= 22 and report["slider_count"] <= 25
        assert set(report["changed"]) <= SCOPE_A
    assert not failures, failures
    assert np.mean(reductions) >= 60, reductions
    return errors



def test_t3_recovery_on_eight_different_scene_pairs(t3_adjacent_results):
    assert t3_adjacent_results


@pytest.mark.xfail(strict=True, reason='known limit (plan.md "Quyáº¿t Ä‘á»‹nh phase 03 â€“ WB trÆ°á»›c"): WB-first staging leaves some pairs up to ~3.92 b* at valid L45 on the toy renderer; re-measure in phase 06/10')
def test_t3_adjacent_b_accuracy(t3_adjacent_results):
    assert max(t3_adjacent_results) <= 3, t3_adjacent_results


def test_t3_independent_seed_and_grade_only(t3_independent_results):
    assert t3_independent_results


@pytest.mark.xfail(strict=True, reason='known limit (plan.md "Quyáº¿t Ä‘á»‹nh phase 03 â€“ WB trÆ°á»›c"): WB-first staging leaves some pairs up to ~3.92 b* at valid L45 on the toy renderer; re-measure in phase 06/10')
def test_t3_independent_b_accuracy(t3_independent_results):
    assert max(t3_independent_results) <= 3, t3_independent_results

def test_threshold_stops_on_first_evaluation(renders):
    fp = renders("sky", ())[1]
    result, report = match(fp, lambda _: fp, {}, GAINS, KEYS, "keep", 22, "jpeg", 1,
                           now=lambda: 0)
    assert result == {}
    assert report["stop_reason"] == "threshold"
    assert report["evaluations"] == 1
    assert report["free_parameters"] == ["IncrementalTemperature", "IncrementalTint"]
    _, zero_noise = match(fp, lambda _: fp, {}, GAINS, KEYS, "keep", 22, "jpeg", 1,
                          now=lambda: 0, noise=0)
    assert zero_noise["stop_reason"] == "threshold"


def test_low_reference_confidence_does_not_fake_threshold(renders):
    _, fp = renders("sky", ())
    valid = np.array([False, False, False, True, False, False])
    confidence = np.array([0, 0, 0, 0.0018, 0, 0])
    reference = replace(fp, tint_valid=valid, tint_confidence=confidence, grayscale=False)
    tint = fp.tint.copy()
    tint[3, 1] += 20
    target = replace(fp, tint=tint, tint_valid=valid, tint_confidence=confidence, grayscale=False)
    _, report = match(reference, lambda _: target, {}, GAINS, KEYS, "keep", 30, "jpeg", 1.61,
                      now=lambda: 0)
    assert report["stop_reason"] != "threshold"
    valid = np.array([False, False, False, True, True, True])
    confidence = np.array([0, 0, 0, 0.0018, 0.78, 0.74])
    reference = replace(fp, tint_valid=valid, tint_confidence=confidence, grayscale=False)
    target = replace(fp, tint=tint, tint_valid=valid, tint_confidence=confidence, grayscale=False)
    _, report = match(reference, lambda _: target, {}, GAINS, KEYS, "keep", 30, "jpeg", 1.61,
                      now=lambda: 0)
    assert report["stop_reason"] != "threshold"


def test_opposite_tints_cannot_cancel_the_confidence_floor(renders):
    _, fp = renders("sky", ())
    valid = np.array([False, False, False, True, False, False])
    reference = replace(fp, tint=np.zeros((6, 2)), tint_valid=valid,
                        tint_confidence=np.ones(6), grayscale=False)
    start_tint = np.zeros((6, 2))
    start_tint[3, 1] = 5
    probe_tint = -start_tint
    start = replace(reference, tint=start_tint, neutral_support=np.full(6, 1000.0),
                    tint_reliability=np.ones(6))
    probe = replace(reference, tint=probe_tint, tint_confidence=np.full(6, 0.5),
                    neutral_support=np.full(6, 1000.0), tint_reliability=np.ones(6))
    calls = [0]
    def evaluate(_):
        calls[0] += 1
        return start if calls[0] == 1 else probe
    _, report = match(reference, evaluate, {}, GAINS, KEYS, "keep", 30, "jpeg", 1.61, now=lambda: 0)
    assert report["stop_reason"] != "threshold"


def test_deadline_never_starts_an_evaluation_that_finishes_late(renders):
    grade = {"IncrementalTemperature": 40, "IncrementalTint": 15,
             "SplitToningShadowHue": 210, "SplitToningShadowSaturation": 35,
             "ColorGradeMidtoneHue": 310, "ColorGradeMidtoneSat": 30,
             "SplitToningHighlightHue": 55, "SplitToningHighlightSaturation": 40}
    ref = renders("snow", tuple(sorted(grade.items())))[1]
    clock, completed, seen = [0], [], []
    def evaluate(settings):
        clock[0] += 3
        completed.append(clock[0])
        fp = renders("portrait", tuple(sorted(settings.items())))[1]
        seen.append((dict(settings), fp))
        return fp
    result, report = match(ref, evaluate, {}, GAINS, KEYS, "keep", 45, "jpeg", 3,
                      now=lambda: clock[0], noise=0)
    print(f"#25 wall={clock[0]} evals={report['evaluations']} stop={report['stop_reason']}")
    assert max(completed) <= 45
    assert len(completed) <= 15
    assert report["stop_reason"] == "time_budget"
    from lr_style_mcp.fingerprint import residuals
    first = seen[0][1]
    fixed = ref.tint_valid & first.tint_valid
    ref_weight = np.sqrt(ref.tint_confidence)
    base = residuals(ref, replace(first, tint_valid=fixed)).reshape(6, 2) * ref_weight[:, None]
    def objective(item):
        settings, fp = item
        actual = residuals(ref, replace(fp, tint_valid=fixed)).reshape(6, 2) * ref_weight[:, None]
        support = np.clip(fp.neutral_support / np.maximum(first.neutral_support, 1), 0, 1)
        reliability = np.clip(fp.tint_reliability / np.maximum(first.tint_reliability, 1e-12), 0, 1)
        blend = 1 - fp.tint_confidence
        fallback = np.where(base >= 0, 1, -1) * (
            np.abs(base) + ((1.01 - support * reliability) * ref_weight)[:, None])
        fallback[~fixed] = 0
        penalty = []
        barriers = []
        for key in report["penalty_parameters"]:
            item = KEYS["keys"][key]
            delta = settings.get(key, item["default"]) - item["default"]
            if key.endswith("Hue"):
                delta = (delta + 180) % 360 - 180
            weight = 0.2 if key.endswith(("Saturation", "Sat")) and item["default"] == 0 else 0.05
            penalty.append(np.sqrt(weight) * delta / (item["max"] - item["min"]))
            from lr_style_mcp.match import _barrier
            barriers.append(_barrier(key, settings.get(key, item["default"]), item, item["default"]))
        skin = 0.0
        if first.skin_share >= 0.02 and first.skin_hue is not None and fp.skin_hue is not None:
            skin = max(0, abs(fp.skin_hue - np.clip(first.skin_hue, 45, 55)) - 4)
        return np.linalg.norm(np.r_[(np.sqrt(1 - blend)[:, None] * actual).ravel(),
                                    (np.sqrt(blend)[:, None] * fallback).ravel(),
                                    2 * (fp.median_l - first.median_l), skin, penalty, barriers])
    best = min(seen, key=objective)
    assert result == best[0]


def test_calibration_fixture_has_toy_band_centres():
    from toy_render import _hsl_band_weights
    from lr_style_mcp.calibrate import measure_band_centres
    import colorsys
    hue = np.arange(360, dtype=float)
    base = np.array([colorsys.hsv_to_rgb(x / 360, 0.8, 0.7) for x in hue])
    calls = []
    def render(settings):
        calls.append(settings)
        changed = base.copy()
        if settings:
            name = next(iter(settings)).removeprefix("HueAdjustment")
            centre = GAINS["band_centres"][name] + 8
            offset = (hue - centre + 180) % 360 - 180
            delta = np.maximum(0, 1 - abs(offset) / 30) * 30
            changed = np.array([colorsys.hsv_to_rgb(((x + d) % 360) / 360, 0.8, 0.7)
                                for x, d in zip(hue, delta)])
        return np.tile(changed, (16, 1, 1))
    measured_shifted = measure_band_centres(render)
    assert len(calls) == 9
    for name, centre in GAINS["band_centres"].items():
        assert abs((measured_shifted[name] - centre - 8 + 180) % 360 - 180) <= 1
    hues = np.arange(360, dtype=float)
    for index, (name, centre) in enumerate(GAINS["band_centres"].items()):
        measured = hues[np.argmax(_hsl_band_weights(hues, index))]
        assert abs((centre - measured + 180) % 360 - 180) <= 5, name


def test_calibration_probes_saturation_within_bounds(renders):
    from lr_style_mcp.calibrate import calibrate
    _, fp = renders("sky", ())
    calls = []
    def evaluate(settings):
        calls.append(settings)
        assert all(value >= 0 for key, value in settings.items() if key.endswith(("Sat", "Saturation")))
        return fp
    result = calibrate(evaluate, ["ColorGradeMidtoneSat"], 10, process_version="test-pv")
    assert result["process_version"] == "test-pv"
    assert [x["ColorGradeMidtoneSat"] for x in calls] == [10, 0]
    calls.clear()
    result = calibrate(evaluate, ["ColorGradeMidtoneHue"], 10, process_version="test-pv")
    assert [x["ColorGradeMidtoneHue"] for x in calls] == [10, 350]
    assert result["sliders"]["ColorGradeMidtoneHue"]["base"]["ColorGradeMidtoneHue"] == 0


def test_optimizer_considers_balance_and_blending(renders):
    _, base = renders("sky", ())
    ref = replace(base, tint=base.tint + 5)
    gain = np.ones((6, 2)).tolist()
    gains = {"sliders": {key: {"tint": gain} for key in ("SplitToningBalance", "ColorGradeBlending")}}
    calls = []
    def evaluate(settings):
        calls.append(dict(settings))
        shift = 0.02 * (settings.get("SplitToningBalance", 0) + settings.get("ColorGradeBlending", 50) - 50)
        return replace(base, tint=base.tint + shift)
    match(ref, evaluate, {}, gains, KEYS, "keep", 30, "jpeg", 1.61, now=lambda: 0, noise=0)
    assert any(settings.get("SplitToningBalance", 0) != 0 for settings in calls)
    assert any(settings.get("ColorGradeBlending", 50) != 50 for settings in calls)


def run_pair(renders, reference, target, grade, start=None, brightness="keep", crs=None):
    ref_image, ref = renders(reference, tuple(sorted(grade.items())))
    clock = [0.0]
    seen = []
    def evaluate(settings):
        clock[0] += 1.61
        image, fp = renders(target, tuple(sorted(settings.items())))
        seen.append((dict(settings), fp))
        return fp
    settings, report = match(ref, evaluate, start or {}, GAINS, KEYS, brightness, 35.42 + 1e-6,
                             "jpeg", 1.61, crs=crs, now=lambda: clock[0])
    result_image, result_fp = renders(target, tuple(sorted(settings.items())))
    return ref_image, ref, result_image, result_fp, settings, report, seen


def test_t4_warm_highlights_and_keep_brightness(renders):
    grade = {"IncrementalTemperature": 50, "SplitToningHighlightHue": 60,
             "SplitToningHighlightSaturation": 40}
    ref_image, ref = renders("sky", tuple(sorted(grade.items())))
    linear = make_scenes(seed=41, size=256, include_real=False)["portrait"]
    srgb = np.where(linear <= 0.0031308, linear * 12.92, 1.055 * linear ** (1 / 2.4) - 0.055)
    lab = srgb_to_lab(srgb)
    lab[..., 2] += 3
    srgb = _lab_to_srgb(lab)
    cast = np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)
    clock = [0.0]
    def evaluate(settings):
        clock[0] += 1.61
        return analyze(toy_render(cast, settings))
    settings, _ = match(ref, evaluate, {}, GAINS, KEYS, "keep", 35.42 + 1e-6,
                        "jpeg", 1.61, now=lambda: clock[0])
    image = toy_render(cast, settings)
    mask = gray_patch_masks(image.shape[:2])[4]
    error = abs(float(np.median(srgb_to_lab(image)[mask, 2]) - np.median(srgb_to_lab(ref_image)[mask, 2])))
    print(f"T4 warm b_error={error:.3f}")
    assert error <= 3
    _, _, _, result, _, _, seen = run_pair(renders, "snow", "night", {"Exposure2012": 1}, brightness="keep")
    difference = abs(result.median_l - seen[0][1].median_l)
    print(f"T4 brightness_change={difference:.3f}")
    assert difference <= 5


def test_scope_a_crs_and_no_crs(renders):
    grade = {"IncrementalTemperature": 40, "Saturation": 30, "Vibrance": 20, "Contrast2012": 20,
             "HueAdjustmentOrange": 25}
    crs = {f"crs:{key}": value for key, value in grade.items() if key != "IncrementalTemperature"}
    *_, result, report, _ = run_pair(renders, "portrait", "balanced", grade, crs=crs)
    print(f"0b changed={report['changed']}")
    assert all(result.get(key) == value for key, value in grade.items() if key != "IncrementalTemperature")
    *_, result, report, _ = run_pair(renders, "portrait", "balanced", grade)
    allowed = {"IncrementalTemperature", "IncrementalTint", "SplitToningShadowHue",
               "SplitToningShadowSaturation", "ColorGradeMidtoneHue", "ColorGradeMidtoneSat",
               "SplitToningHighlightHue", "SplitToningHighlightSaturation", "SplitToningBalance",
               "ColorGradeBlending"}
    assert set(report["changed"]) <= allowed
    assert report["hints"]


def test_0b_applies_tint_neutral_crs_and_curve(renders, tmp_path):
    from lr_style_mcp.imaging import read_crs_xmp
    _, fp = renders("sky", ())
    path = tmp_path / "reference.xmp"
    path.write_text('<x crs:Saturation="30"><crs:ToneCurvePV2012><rdf:Seq>'
                    '<rdf:li>0, 20</rdf:li><rdf:li>255, 255</rdf:li></rdf:Seq>'
                    '</crs:ToneCurvePV2012></x>', encoding="utf-8")
    crs = read_crs_xmp(path)
    result, report = match(fp, lambda _: fp, {}, GAINS, KEYS, "keep", 30, "jpeg", 1.61,
                           crs=crs, now=lambda: 0)
    assert result["Saturation"] == 30
    assert result["ToneCurvePV2012"] == [0, 20, 255, 255]
    assert report["evaluations"] >= 3


def test_missing_neutral_support_cannot_create_a_false_match(renders):
    _, base = renders("sky", ())
    ref = replace(base, tint=np.zeros((6, 2)), tint_valid=np.ones(6, dtype=bool), grayscale=False,
                  tint_confidence=np.ones(6))
    initial = replace(ref, tint=np.full((6, 2), 5.0), neutral_support=np.full(6, 1000.0))
    missing = replace(ref, tint_valid=np.zeros(6, dtype=bool), neutral_support=np.zeros(6),
                      tint_confidence=np.zeros(6))
    calls = [0]
    def evaluate(_):
        calls[0] += 1
        return initial if calls[0] == 1 else missing
    result, report = match(ref, evaluate, {}, GAINS, KEYS, "keep", 30, "jpeg", 1.61,
                           now=lambda: 0)
    assert report["stop_reason"] != "threshold"
    assert result == {}


def test_invalid_supported_bin_has_smooth_loss_penalty(renders, monkeypatch):
    import dfols
    from types import SimpleNamespace
    from lr_style_mcp.fingerprint import residuals
    _, base = renders("sky", ())
    ref = replace(base, tint=np.zeros((6, 2)), tint_valid=np.ones(6, bool), grayscale=False,
                  tint_confidence=np.ones(6))
    initial = replace(ref, tint=np.full((6, 2), 5.0), neutral_support=np.full(6, 1000.0),
                      tint_reliability=np.ones(6), tint_confidence=np.ones(6))
    measured = []
    calls = [0]
    solving = [False]
    def evaluate(_):
        if not solving[0]:
            return initial
        calls[0] += 1
        support = 250 if calls[0] == 1 else 200
        return replace(ref, tint_valid=np.zeros(6, bool), neutral_support=np.full(6, support),
                       tint_reliability=np.ones(6), tint_confidence=np.zeros(6))
    def solve(objective, database, **kwargs):
        solving[0] = True
        x = database.get_x(database.get_starting_eval_idx())
        for _ in range(2):
            vector = objective(x)
            measured.append(np.hypot(vector[:12], vector[12:24]))
        return SimpleNamespace(flag=0, msg="test")
    monkeypatch.setattr(dfols, "solve", solve)
    _, report = match(ref, evaluate, {}, GAINS, KEYS, "keep", 30, "jpeg", 1.61,
                      now=lambda: 0, threshold=0)
    original = np.abs(residuals(ref, initial))
    assert np.all(np.abs(measured[0]) >= original)
    assert np.all(np.abs(measured[1]) > np.abs(measured[0]))
    assert report["bins"]["start_valid"] == [True] * 6


def test_support_boundary_has_no_large_validity_cliff(renders, monkeypatch):
    import dfols
    from types import SimpleNamespace
    _, base = renders("sky", ())
    ref = replace(base, tint=np.zeros((6, 2)), tint_valid=np.ones(6, bool), grayscale=False,
                  tint_confidence=np.ones(6))
    initial = replace(ref, tint=np.full((6, 2), 5.0), neutral_support=np.full(6, 301.0),
                      tint_reliability=np.ones(6), tint_confidence=np.ones(6))
    calls, samples = [0], []
    def evaluate(_):
        calls[0] += 1
        if calls[0] <= 3:
            return initial
        valid = calls[0] == 4
        from lr_style_mcp.fingerprint import _tint_confidence
        support = 300.01 if valid else 299.99
        confidence = _tint_confidence(1000, support, 1, 1, 0)
        return replace(ref, tint_valid=np.full(6, valid), neutral_support=np.full(6, support),
                       tint_reliability=np.ones(6), tint_confidence=np.full(6, confidence))
    def solve(objective, database, **kwargs):
        x = database.get_x(database.get_starting_eval_idx())
        samples.extend((objective(x)[:24].copy(), objective(x)[:24].copy()))
        return SimpleNamespace(flag=0, msg="test")
    monkeypatch.setattr(dfols, "solve", solve)
    match(ref, evaluate, {}, GAINS, KEYS, "keep", 30, "jpeg", 1.61, now=lambda: 0, threshold=0)
    print(f"support boundary residual max jump={np.max(np.abs(samples[0] - samples[1])):.4f}")
    assert np.max(np.abs(samples[0] - samples[1])) < 0.1


def test_validity_change_without_support_change_has_no_cliff(renders, monkeypatch):
    import dfols
    from types import SimpleNamespace
    _, base = renders("sky", ())
    ref = replace(base, tint=np.zeros((6, 2)), tint_valid=np.ones(6, bool), grayscale=False,
                  tint_confidence=np.ones(6))
    initial = replace(ref, tint=np.full((6, 2), 5.0), neutral_support=np.full(6, 1000.0),
                      tint_reliability=np.ones(6), tint_confidence=np.ones(6))
    calls, samples = [0], []
    def evaluate(_):
        calls[0] += 1
        if calls[0] <= 3:
            return initial
        return replace(ref, tint_valid=np.full(6, calls[0] == 4), neutral_support=np.full(6, 1000.0),
                       tint_reliability=np.ones(6), tint_confidence=np.full(6, 0.5))
    def solve(objective, database, **kwargs):
        x = database.get_x(database.get_starting_eval_idx())
        samples.extend((objective(x)[:24].copy(), objective(x)[:24].copy()))
        return SimpleNamespace(flag=0, msg="test")
    monkeypatch.setattr(dfols, "solve", solve)
    match(ref, evaluate, {}, GAINS, KEYS, "keep", 30, "jpeg", 1.61, now=lambda: 0, threshold=0)
    jump = float(np.max(np.abs(samples[0] - samples[1])))
    print(f"validity-only residual max jump={jump:.4f}")
    assert jump < 0.1
    assert np.any(samples[0] > 0) and np.max(samples[0]) < 7.081


def test_strong_grade_without_comparable_midtones_stops(renders):
    grade = {"IncrementalTemperature": -70, "IncrementalTint": 45,
             "SplitToningShadowHue": 120, "SplitToningShadowSaturation": 60,
             "ColorGradeMidtoneHue": 20, "ColorGradeMidtoneSat": 55,
             "SplitToningHighlightHue": 250, "SplitToningHighlightSaturation": 65}
    for a, b in (("foliage", "night"), ("balanced", "snow")):
        *_, settings, report, _ = run_pair(renders, a, b, grade)
        print(f"strong {a}->{b}: stop={report['stop_reason']} bins={report['comparison_mask']}")
        assert settings == {} and report["stop_reason"] == "no_comparable_bins"


def test_small_neutral_surfaces_never_false_threshold(render_factory):
    render = render_factory(41, 0.08)
    names = ("foliage", "sky", "snow", "night", "portrait", "balanced")
    grade = {"IncrementalTemperature": 40, "IncrementalTint": 15,
             "SplitToningShadowHue": 210, "SplitToningShadowSaturation": 35,
             "ColorGradeMidtoneHue": 310, "ColorGradeMidtoneSat": 30,
             "SplitToningHighlightHue": 55, "SplitToningHighlightSaturation": 40}
    missing = 0
    for a, b in [(names[i], names[(i + 3) % 6]) for i in range(6)] + [("snow", "night"), ("night", "snow")]:
        _, ref = render(a, tuple(sorted(grade.items())))
        _, initial = render(b, ())
        if not np.any((ref.tint_valid & initial.tint_valid)[2:5]):
            missing += 1
            _, report = match(ref, lambda _: initial, {}, GAINS, KEYS, "keep", 30, "jpeg", 1.61,
                              now=lambda: 0)
            assert report["stop_reason"] == "no_comparable_bins" and report["warnings"]
    print(f"small neutral surfaces: no comparable midtone bins={missing}/8")
    assert missing > 0


def test_11_preedited_and_0b_cap(renders):
    eligible = [key for key in KEYS["keys"] if "Adjustment" in key]
    edited = {key: 15 for key in eligible}
    edited.update({key: 15 for key in ("Saturation", "Vibrance", "Contrast2012", "Highlights2012",
                                        "Shadows2012", "Blacks2012")})
    assert len(edited) == 30
    grade = {"IncrementalTemperature": 40, "ColorGradeMidtoneHue": 60, "ColorGradeMidtoneSat": 40}
    *_, result, report, _ = run_pair(renders, "sky", "snow", grade, start=edited)
    assert report["slider_count"] <= 25
    assert all(result.get(key, value) == value for key, value in edited.items())
    crs_keys = [key for key, item in KEYS["keys"].items() if item["format"] == "both"][:35]
    crs = {"crs:" + key: 20 for key in crs_keys}
    *_, _, capped, _ = run_pair(renders, "sky", "snow", grade, crs=crs)
    print(f"#11 changed={report['slider_count']}; 0b 35-key changed={capped['slider_count']}")
    assert len(crs) == 35 and capped["slider_count"] <= 25


def test_0b_cap_with_preedited_candidates(renders):
    _, fp = renders("balanced", ())
    fp = replace(fp, bands={key: replace(band, share=0.125, pixel_count=3000)
                            for key, band in fp.bands.items()})
    keys = [key for key in KEYS["keys"] if "Adjustment" in key]
    keys += ["Saturation", "Vibrance", "Contrast2012", "Highlights2012", "Shadows2012", "Blacks2012"]
    start = {key: 15 for key in keys}
    crs = {"crs:" + key: 40 for key in keys}
    result, report = match(fp, lambda _: fp, start, GAINS, KEYS, "keep", 30, "jpeg", 1.61,
                           crs=crs, now=lambda: 0)
    print(f"0b preedited cap: changed={report['slider_count']}")
    assert len(start) == len(crs) == 30
    assert any(result.get(key) == 40 for key in keys)
    assert report["slider_count"] <= 25


def test_11_penalty_anchors_preedited_free_sliders(renders):
    _, base = renders("sky", ())
    ref = replace(base, tint=base.tint + 5)
    hsl = [key for key in KEYS["keys"] if "Adjustment" in key]
    start = {key: 15 for key in hsl}
    start.update(IncrementalTemperature=30, IncrementalTint=20, ColorGradeMidtoneHue=120,
                 ColorGradeMidtoneSat=30, SplitToningBalance=15, ColorGradeBlending=65)
    assert len(start) == 30
    result, report = match(ref, lambda _: base, start, GAINS, KEYS, "keep", 30, "jpeg", 1.61,
                           now=lambda: 0, noise=0)
    assert result == start
    assert report["slider_count"] == 0


def test_11_real_preedited_grade_does_not_drift(renders):
    start = dict(IncrementalTemperature=30, IncrementalTint=20, ColorGradeMidtoneHue=120,
                 ColorGradeMidtoneSat=30, SplitToningBalance=15, ColorGradeBlending=65,
                 SplitToningHighlightHue=40, SplitToningHighlightSaturation=25)
    hsl = [key for key in KEYS["keys"] if "Adjustment" in key][:22]
    start.update({key: 15 for key in hsl})
    assert len(start) == 30
    grade = {**start, "IncrementalTemperature": 40}
    for a, b in (("portrait", "sky"), ("foliage", "balanced"), ("snow", "night")):
        *_, settings, report, _ = run_pair(renders, a, b, grade, start=start)
        hue = settings.get("ColorGradeMidtoneHue", 120)
        hue_drift = abs((hue - 120 + 180) % 360 - 180)
        shadow_sat = settings.get("SplitToningShadowSaturation", 0)
        print(f"#11 real {a}->{b}: mid_hue={hue} drift={hue_drift} shadow_sat={shadow_sat} "
              f"changed={report['slider_count']}")
        assert report["slider_count"] <= 25
        assert hue_drift <= 36 and abs(shadow_sat) <= 15


def test_stages_report_wb_before_grading(renders):
    grade = {"IncrementalTemperature": 40, "ColorGradeMidtoneHue": 200, "ColorGradeMidtoneSat": 40}
    *_, _, report, seen = run_pair(renders, "sky", "portrait", grade)
    assert len(report["evaluation_stages"]) == report["evaluations"] == len(seen)
    assert report["stages"][0] == "wb"
    assert report["evaluation_stages"].count("wb") <= 6
    for (settings, _), stage in zip(seen, report["evaluation_stages"]):
        if stage == "wb":
            assert set(settings) <= {"IncrementalTemperature", "IncrementalTint"}
    assert report["evaluation_stages"] == sorted(report["evaluation_stages"], key={"wb": 0, "grading": 1}.get)


def test_unchanged_stage_a_best_is_not_evaluated_again(renders, monkeypatch):
    import dfols
    from types import SimpleNamespace
    _, base = renders("sky", ())
    ref = replace(base, tint=base.tint + 10)
    seen = []
    def evaluate(settings):
        seen.append(dict(settings))
        return base
    monkeypatch.setattr(dfols, "solve", lambda *args, **kwargs: SimpleNamespace(flag=0, msg="test"))
    _, report = match(ref, evaluate, {}, {"sliders": {}}, KEYS, "keep", 30, "jpeg", 1.61,
                      now=lambda: 0, threshold=0)
    assert len(seen) == 2
    assert report["evaluation_stages"] == ["wb", "wb"]


def test_14_excluded_blue_crs(renders):
    _, ref = renders("sky", (("IncrementalTemperature", 40),))
    _, baseline = renders("foliage", ())
    from lr_style_mcp.fingerprint import hints
    assert "Blue" not in hints(ref, baseline)["bands"]
    crs = {f"crs:{prefix}AdjustmentBlue": 30 for prefix in ("Hue", "Saturation", "Luminance")}
    *_, settings, report, _ = run_pair(renders, "sky", "foliage", {"IncrementalTemperature": 40}, crs=crs)
    assert all(key.removeprefix("crs:") not in settings for key in crs)
    print(f"#14 changed={report['changed']}")


def test_15_extreme_grade_avoids_bounds(renders):
    grade = {"IncrementalTemperature": 30, "ColorGradeMidtoneHue": 100, "ColorGradeMidtoneSat": 100}
    *_, report, _ = run_pair(renders, "sky", "balanced", grade)
    print(f"#15 bounds={report['bounds_hit']} evals={report['evaluations']}")
    assert not report["bounds_hit"]


@pytest.fixture(scope="session")
def sodium_result(renders):
    scene = make_scenes(seed=112, size=256, include_real=False)["night"]
    source = np.where(scene <= 0.0031308, scene * 12.92, 1.055 * scene ** (1 / 2.4) - 0.055)
    lab = srgb_to_lab(source)
    lab[..., 2] += 38
    srgb = _lab_to_srgb(lab)
    linear = np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)
    ref_image, ref = renders("snow", ())
    clock = [0.0]
    seen = []
    def evaluate(settings):
        clock[0] += 1.61
        seen.append(dict(settings))
        return analyze(toy_render(linear, settings))
    settings, report = match(ref, evaluate, {}, GAINS, KEYS, "keep", 35.42 + 1e-6, "jpeg", 1.61,
                             now=lambda: clock[0])
    image = toy_render(linear, settings)
    mask = gray_patch_masks(image.shape[:2])[4]
    error = abs(float(np.median(srgb_to_lab(image)[mask, 2]) - np.median(srgb_to_lab(ref_image)[mask, 2])))
    print(f"#13 b_error={error:.3f} bounds={report['bounds_hit']} evals={report['evaluations']} "
          f"stop={report['stop_reason']} start={seen[0]} init={seen[2]} settings={settings}")
    return error, report["bounds_hit"]



@pytest.mark.xfail(strict=True, reason='known limit (plan.md "Quyáº¿t Ä‘á»‹nh phase 03"): the whole #13 extreme-sodium scenario is accepted; highlight saturation ends at 98/100 near its bound')
def test_13_sodium_cast_recovery(sodium_result):
    assert not sodium_result[1], sodium_result[1]


@pytest.mark.xfail(strict=True, reason='known limit (plan.md "Quyáº¿t Ä‘á»‹nh phase 03"): extreme sodium cast misses Â±3 b* on the toy renderer; re-measure in phase 06/10')
def test_13_sodium_b_accuracy(sodium_result):
    assert sodium_result[0] <= 3, sodium_result[0]

@pytest.fixture(scope="session")
def t5_results(renders):
    names = ("foliage", "sky", "snow", "night", "portrait", "balanced")
    grade = {"IncrementalTemperature": 40, "IncrementalTint": 15,
             "SplitToningShadowHue": 210, "SplitToningShadowSaturation": 35,
             "ColorGradeMidtoneHue": 310, "ColorGradeMidtoneSat": 30,
             "SplitToningHighlightHue": 55, "SplitToningHighlightSaturation": 40}
    rng = np.random.default_rng(2026)
    noise_file = os.environ.get("LRSM_NOISE")
    measured_noise = None
    if noise_file:
        measured = json.loads(Path(noise_file).read_text(encoding="utf-8"))["noise"]
        measured_noise = np.maximum(np.asarray(measured["chart"]["tint"]),
                                    np.asarray(measured["raw"]["tint"]))
    reductions, errors, violations = [], [], []
    for i in range(8):
        a, b = names[i % 6], names[(i + 1 + i // 6) % 6]
        ref_image, ref = renders(a, tuple(sorted(grade.items())))
        clock, seen = [0.0], []
        def evaluate(settings):
            clock[0] += 1.61
            img = renders.image(b, tuple(sorted(settings.items())))
            lab = srgb_to_lab(img)
            if measured_noise is None:
                lab[..., 0] += rng.normal(0, 0.5, lab.shape[:2])
                fp = analyze(_lab_to_srgb(lab))
            else:
                fp = analyze(img)
                fp = replace(fp, tint=fp.tint + rng.normal(0, measured_noise))
            seen.append((dict(settings), fp))
            return fp
        settings, report = match(ref, evaluate, {}, GAINS, KEYS, "keep", 35.42 + 1e-6,
                                 "jpeg", 1.61, noise=0.5 if measured_noise is None else float(np.linalg.norm(measured_noise)),
                                 now=lambda: clock[0])
        initial = seen[0][1]
        final = next(fp for params, fp in seen if params == settings)
        before, after = distance(ref, initial).total, distance(ref, final).total
        reductions.append(100 * (before - after) / before if before else float("nan"))
        image = renders.image(b, tuple(sorted(settings.items())))
        lab, ref_lab = srgb_to_lab(image), srgb_to_lab(ref_image)
        pair_errors = [abs(float(np.median(lab[mask, 2]) - np.median(ref_lab[mask, 2])))
                       for mask in gray_patch_masks(image.shape[:2])[2:5]]
        valid = ref.tint_valid[2:5]
        errors.extend(error for error, usable in zip(pair_errors, valid) if usable)
        if not np.any(valid):
            assert report["stop_reason"] == "no_comparable_bins" or report["warnings"]
        print(f"T5 pair={i} reduction={reductions[-1]:.2f} b_error45-75={pair_errors} "
              f"evals={report['evaluations']} bounds={report['bounds_hit']}")
        if report["evaluations"] > 22 or report["slider_count"] > 25 or report["bounds_hit"]:
            violations.append((i, report["bounds_hit"]))
        if np.any(valid) and report["stop_reason"] == "no_comparable_bins":
            violations.append((i, "no_comparable_bins"))
        assert set(report["changed"]) <= SCOPE_A
    assert np.mean(reductions) >= 60
    assert not violations, violations
    return errors



def test_t5_noise_on_eight_pairs(t5_results):
    assert t5_results


@pytest.mark.xfail(strict=True, reason='known limit (plan.md "Quyáº¿t Ä‘á»‹nh phase 03"): noisy pairs can reach Â±3 b* with errors up to ~3.92 on the toy renderer; re-measure in phase 06/10')
def test_t5_b_accuracy(t5_results):
    assert max(t5_results) <= 3, t5_results

def test_35_brightness_is_limited(renders):
    *_, settings, report, _ = run_pair(renders, "sky", "sky", {"Exposure2012": 3}, brightness="match")
    print(f"#35 exposure={settings.get('Exposure2012', 0)} limit={report['brightness_limit_hit']}")
    assert abs(settings.get("Exposure2012", 0)) <= 1
    assert report["brightness_limit_hit"]


@pytest.mark.parametrize("target", ["sky", "portrait"])
def test_match_brightness_refines_negative_exposure(renders, target):
    _, ref, _, final, settings, report, _ = run_pair(
        renders, "sky", target, {"Exposure2012": -0.7}, brightness="match")
    delta = final.median_l - ref.median_l
    print(f"brightness -0.7 sky->{target}: exposure={settings.get('Exposure2012', 0)} "
          f"dL={delta:.3f}, stop={report['stop_reason']}")
    assert abs(settings.get("Exposure2012", 0)) <= 1
    if target == "sky":
        assert abs(delta) <= 1
    assert not (report["stop_reason"] == "threshold" and abs(delta) > 2)


def test_early_no_improvement(renders, monkeypatch):
    import dfols
    _, base = renders("sky", ())
    ref = replace(base, tint=base.tint + 10)
    probes, calls, before = [], [0], []
    def evaluate(_):
        calls[0] += 1
        return base
    def solve(objective, database, **kwargs):
        x = database.get_x(database.get_starting_eval_idx())
        _, _, directions = database.select_starting_evals(0.1, xl=kwargs["bounds"][0], xu=kwargs["bounds"][1])
        probes.append(0 if directions is None else len(directions))
        before.append(calls[0])  # evaluations done before DFO-LS (baseline, probes, Stage A)
        for _ in range(probes[0] + 4):
            objective(x)
        pytest.fail("three post-probe evaluations should have stopped the optimizer")
    monkeypatch.setattr(dfols, "solve", solve)
    _, report = match(ref, evaluate, {}, GAINS, KEYS, "keep", 30, "jpeg", 1.61,
                      now=lambda: 0, noise=0)
    print(f"early stop={report['stop_reason']} evals={report['evaluations']} before={before} probes={probes}")
    assert report["stop_reason"] == "no_improvement"
    assert report["evaluations"] == before[0] + probes[0] + 3


def test_empty_or_edge_only_mask_never_matches(renders):
    _, base = renders("sky", ())
    for valid in (np.zeros(6, dtype=bool), np.array([1, 1, 0, 0, 0, 1], dtype=bool)):
        fp = replace(base, tint_valid=valid)
        result, report = match(fp, lambda _: base, {}, GAINS, KEYS, "keep", 30, "jpeg", 1.61,
                               now=lambda: 0)
        assert result == {} and report["stop_reason"] == "no_comparable_bins"
        assert report["warnings"] and report["evaluations"] == 1
    gray = replace(base, tint_valid=np.ones(6, dtype=bool), grayscale=True)
    _, report = match(gray, lambda _: base, {}, GAINS, KEYS, "keep", 30, "jpeg", 1.61, now=lambda: 0)
    assert report["stop_reason"] == "no_comparable_bins"
    assert not any(report["comparison_mask"])
    no_confidence = replace(base, tint_valid=np.ones(6, dtype=bool), tint_confidence=np.zeros(6))
    _, report = match(no_confidence, lambda _: base, {}, GAINS, KEYS, "keep", 30, "jpeg", 1.61, now=lambda: 0)
    assert report["stop_reason"] == "no_comparable_bins"


@pytest.mark.parametrize("key", ["Shadows2012", "Saturation"])
def test_0b_single_reference_setting_is_fixed(renders, key):
    _, reference = renders("portrait", ((key, 40),))
    clock = [0.0]
    def evaluate(settings):
        clock[0] += 1.61
        return renders("portrait", tuple(sorted(settings.items())))[1]
    result, report = match(reference, evaluate, {}, GAINS, KEYS, "keep", 35.42 + 1e-6,
                           "jpeg", 1.61, crs={"crs:" + key: 40}, now=lambda: clock[0])
    print(f"0b {key}={result.get(key)} stop={report['stop_reason']}")
    assert result[key] == 40


def test_observed_slow_evaluations_prevent_deadline_overrun(renders):
    _, reference = renders("night", (("IncrementalTemperature", 40),))
    clock, ends = [0.0], []
    def evaluate(settings):
        clock[0] += 3
        ends.append(clock[0])
        return renders("portrait", tuple(sorted(settings.items())))[1]
    _, report = match(reference, evaluate, {}, GAINS, KEYS, "keep", 35.42, "jpeg", 1.61,
                      now=lambda: clock[0], threshold=0)
    print(f"slow eval: last={ends[-1]} deadline=35.42 count={len(ends)} stop={report['stop_reason']}")
    assert max(ends) <= 35.42


def test_evaluate_exception_returns_best(renders):
    _, reference = renders("night", (("IncrementalTemperature", 40),))
    calls = []
    def evaluate(settings):
        calls.append(dict(settings))
        if len(calls) == 6:
            raise RuntimeError("export failed")
        return renders("portrait", tuple(sorted(settings.items())))[1]
    result, report = match(reference, evaluate, {}, GAINS, KEYS, "keep", 100, "jpeg", 1.61,
                           now=lambda: 0, threshold=0)
    print(f"evaluate error: {report['stop_reason']} {report['error']} evals={report['evaluations']}")
    assert len(calls) == 6 and result in calls[:5]
    assert report["stop_reason"] == "evaluate_error" and report["error"] == "export failed"


def test_reference_values_are_not_margin_clipped(renders):
    _, base = renders("sky", ())
    crs = {"crs:ColorGradeMidtoneHue": 15, "crs:ColorGradeMidtoneSat": 45}
    result, report = match(base, lambda _: base, {}, GAINS, KEYS, "keep", 30, "jpeg", 1.61,
                           crs=crs, now=lambda: 0)
    assert result["ColorGradeMidtoneHue"] == 15 and result["ColorGradeMidtoneSat"] == 45
    assert "ColorGradeMidtoneHue" not in report["bounds_hit"]


def test_equal_formula_and_crs_candidate_scores_do_not_compare_payloads(renders, monkeypatch):
    import builtins
    import importlib
    from types import SimpleNamespace
    module = importlib.import_module("lr_style_mcp.match")
    _, fp = renders("sky", ())
    base = replace(fp, tint=np.zeros((6, 2)), tint_valid=np.ones(6, bool), grayscale=False)
    ref = replace(base, tint=np.full((6, 2), 20.0))
    gains = {"sliders": {"ColorGradeMidtoneHue": {"tint": (np.ones((6, 2)) * 0.3).tolist(),
                                                    "base": {"ColorGradeMidtoneSat": 30}}}}
    def fit(*args, **kwargs):
        x = np.zeros(len(kwargs["bounds"][0]))
        if len(x) == 6:
            x[3] = 0.3
        return SimpleNamespace(x=x)
    monkeypatch.setattr(module, "lsq_linear", fit)
    monkeypatch.setattr(module.dfols, "solve", lambda *args, **kwargs: SimpleNamespace(flag=0, msg="test"))
    captured = []
    def capture(values, *args, **kwargs):
        values = list(values)
        captured.extend(item for item in values if isinstance(item, tuple) and len(item) == 3 and
                        item[1] == "ColorGradeMidtoneHue")
        return builtins.sorted(values, *args, **kwargs)
    monkeypatch.setattr(module, "sorted", capture, raising=False)
    module.match(ref, lambda _: base, {}, gains, KEYS, "keep", 100, "jpeg", 1.61,
                 now=lambda: 0, threshold=0)
    score = next(item[0] for item in captured if isinstance(item[2], tuple))
    result, _ = module.match(ref, lambda _: base, {}, gains, KEYS, "keep", 100, "jpeg", 1.61,
                             crs={"crs:ColorGradeMidtoneHue": score}, now=lambda: 0, threshold=0)
    assert result["ColorGradeMidtoneHue"] == round(score)


def test_raw_initial_temperature_is_not_margin_clipped(renders):
    _, base = renders("sky", ())
    def fake(settings):
        tint = base.tint.copy()
        tint[:, 1] += (settings.get("Temperature", 5000) - 5000) / 50
        tint[:, 0] += (settings.get("Tint", 18) - 18) / 10
        return replace(base, tint=tint, tint_valid=np.ones(6, bool), grayscale=False)
    ref = fake({"Temperature": 4700})
    seen = []
    def evaluate(settings):
        seen.append(dict(settings))
        return fake(settings)
    result, report = match(ref, evaluate, {"Temperature": 5000, "Tint": 18}, GAINS, KEYS,
                           "keep", 100, "raw", 1.61, now=lambda: 0, threshold=0)
    print(f"RAW 4700: init={seen[2].get('Temperature')} result={result.get('Temperature')}")
    assert 2000 <= seen[2]["Temperature"] < 6800


def test_in_session_wb_probes_each_axis(renders):
    _, base = renders("sky", ())
    def fingerprint(settings):
        tint = base.tint.copy()
        tint[:, 0] += (settings.get("Temperature", 5000) - 5000) / 100
        tint[:, 1] += (settings.get("Tint", 18) - 18) / 10
        return replace(base, tint=tint, tint_valid=np.ones(6, bool), grayscale=False)
    seen = []
    def evaluate(settings):
        seen.append(dict(settings))
        return fingerprint(settings)
    gains = {"sliders": {key: {"in_session": True} for key in ("Temperature", "Tint")}}
    _, report = match(fingerprint({"Temperature": 4700, "Tint": 40}), evaluate,
                      {"Temperature": 5000, "Tint": 18}, gains, KEYS, "keep", 100, "raw", 1.61,
                      now=lambda: 0, threshold=0)
    assert any(s.get("Temperature") != 5000 and s.get("Tint") == 18 for s in seen)
    assert any(s.get("Temperature") == 5000 and s.get("Tint") != 18 for s in seen)
    assert {"Temperature", "Tint"} <= set(report["free_parameters"])


def test_real_grade_with_hue_near_zero(renders):
    grade = {"ColorGradeMidtoneHue": 15, "ColorGradeMidtoneSat": 45}
    ref_image, _, image, _, settings, report, seen = run_pair(renders, "sky", "portrait", grade)
    lab, ref_lab = srgb_to_lab(image), srgb_to_lab(ref_image)
    errors = [abs(float(np.median(lab[mask, 2]) - np.median(ref_lab[mask, 2])))
              for mask in gray_patch_masks(image.shape[:2])[2:5]]
    print(f"hue near zero: init={seen[2][0].get('ColorGradeMidtoneHue')} "
          f"result={settings.get('ColorGradeMidtoneHue')} errors45-75={errors} bounds={report['bounds_hit']}")
    assert max(errors) <= 3
    assert "ColorGradeMidtoneHue" not in report["bounds_hit"]


def test_near_bounds_are_reported_but_hue_wraps(renders):
    _, base = renders("sky", ())
    result, report = match(base, lambda _: base, {}, GAINS, KEYS, "keep", 30, "jpeg", 1.61,
                           crs={"crs:Saturation": 99, "crs:ColorGradeMidtoneHue": 359,
                                "crs:ColorGradeMidtoneSat": 30}, now=lambda: 0)
    assert result["Saturation"] == 99 and "Saturation" in report["bounds_hit"]
    assert "ColorGradeMidtoneHue" not in report["bounds_hit"]
    _, report = match(base, lambda _: base, {"IncrementalTemperature": 99}, GAINS, KEYS,
                      "keep", 30, "jpeg", 1.61, now=lambda: 0)
    assert "IncrementalTemperature" not in report["bounds_hit"]
    _, report = match(base, lambda _: base, {"SplitToningShadowSaturation": 0}, GAINS, KEYS,
                      "keep", 30, "jpeg", 1.61, now=lambda: 0)
    assert "SplitToningShadowSaturation" not in report["bounds_hit"]


def test_soft_barrier_and_initial_margin():
    from lr_style_mcp.match import _barrier, _interior
    table = KEYS["keys"]
    sat = table["ColorGradeMidtoneSat"]
    assert _barrier("ColorGradeMidtoneSat", 0, sat) == 0
    assert _barrier("ColorGradeMidtoneSat", 90, sat) == 0
    assert 0 < _barrier("ColorGradeMidtoneSat", 95, sat) < _barrier("ColorGradeMidtoneSat", 100, sat)
    assert _interior("ColorGradeMidtoneSat", 100, sat) == 90
    assert _barrier("ColorGradeMidtoneHue", 359, table["ColorGradeMidtoneHue"]) == 0
    raw = table["Temperature"]
    assert _interior("Temperature", 2100, raw) > 2100
    assert _barrier("Temperature", 2100, raw) > 0


@pytest.mark.parametrize("temperature", [95, 85])
def test_preedited_wb_has_no_barrier_at_start(renders, temperature):
    from lr_style_mcp.match import _barrier, _interior
    item = KEYS["keys"]["IncrementalTemperature"]
    assert _interior("IncrementalTemperature", temperature, item, temperature) == temperature
    assert _barrier("IncrementalTemperature", temperature, item, temperature) == 0
    assert _barrier("IncrementalTemperature", temperature - 1, item, temperature) == 0
    assert _barrier("IncrementalTemperature", temperature + 1, item, temperature) > 0
    *_, settings, report, _ = run_pair(renders, "sky", "portrait",
                                       {"IncrementalTemperature": temperature},
                                       start={"IncrementalTemperature": temperature})
    print(f"preedited WB: start={temperature}, final={settings['IncrementalTemperature']}, "
          f"barrier_active={report['barrier_active']}")


def test_only_edited_grading_key_has_radius(renders):
    grade = {"SplitToningHighlightHue": 50, "SplitToningHighlightSaturation": 60,
             "ColorGradeMidtoneHue": 200, "ColorGradeMidtoneSat": 40}
    *_, settings, report, _ = run_pair(renders, "sky", "portrait", grade, start={"ColorGradeBlending": 55})
    print(f"preedited Blending: settings={settings}, warnings={report['warnings']}")
    assert settings["SplitToningHighlightSaturation"] > 10
    assert settings["ColorGradeMidtoneSat"] > 10
    assert any("ColorGradeBlending" in warning for warning in report["warnings"])


def test_first_evaluation_error_report_has_full_shape(renders):
    _, fp = renders("sky", ())
    _, normal = match(fp, lambda _: fp, {}, GAINS, KEYS, "keep", 30, "jpeg", 1.61, now=lambda: 0)
    def fail(_):
        raise RuntimeError("first evaluation failed")
    _, failed = match(fp, fail, {}, GAINS, KEYS, "keep", 30, "jpeg", 1.61, now=lambda: 0)
    assert failed.keys() == normal.keys()
    assert failed["stop_reason"] == "evaluate_error" and failed["error"] == "first evaluation failed"


def test_missing_midtones_after_reference_settings_never_threshold(renders):
    _, fp = renders("sky", ())
    ref = replace(fp, tint=np.zeros((6, 2)), tint_valid=np.ones(6, bool),
                  tint_confidence=np.ones(6), grayscale=False)
    initial = replace(ref, tint=np.full((6, 2), 10.0))
    invalid = replace(initial, tint_valid=np.zeros(6, bool), tint_confidence=np.zeros(6))
    _, report = match(ref, lambda settings: invalid if "Shadows2012" in settings else initial,
                      {}, GAINS, KEYS, "keep", 30, "jpeg", 1.61,
                      crs={"crs:Shadows2012": 40}, now=lambda: 0)
    assert report["stop_reason"] == "no_comparable_bins"
    assert report["warnings"]


def test_missing_confidence_defaults_to_valid_bins(renders):
    _, fp = renders("sky", ())
    legacy = replace(fp, tint_confidence=None)
    np.testing.assert_array_equal(legacy.tint_confidence, fp.tint_valid.astype(float))


def test_singular_solver_restarts_when_budget_remains(renders, monkeypatch):
    import dfols
    from types import SimpleNamespace
    _, fp = renders("sky", ())
    reference = replace(fp, tint=fp.tint + 10)
    calls = []
    def solve(objective, database, **kwargs):
        calls.append(database.get_x(database.get_starting_eval_idx()))
        return SimpleNamespace(flag=-3 if len(calls) == 1 else 0, msg="test")
    monkeypatch.setattr(dfols, "solve", solve)
    _, report = match(reference, lambda _: fp, {}, GAINS, KEYS, "keep", 100, "jpeg", 1.61,
                      now=lambda: 0, threshold=0)
    assert len(calls) == 2
    assert report["solver_status"]["flag"] == 0


@pytest.mark.parametrize(("index", "threshold", "direction"), [
    (0, 300.0, 1), (1, 300.0, 1), (2, 0.03, 1), (3, 0.5, 1), (4, 8.0, -1),
])
def test_confidence_covers_each_validity_threshold(index, threshold, direction):
    from lr_style_mcp.fingerprint import _tint_confidence
    values = [1000.0, 1000.0, 1.0, 1.0, 0.0]
    values[index] = threshold
    at = _tint_confidence(*values)
    values[index] = threshold + direction * 1e-5
    above = _tint_confidence(*values)
    values[index] = threshold - direction * 1e-5
    below = _tint_confidence(*values)
    assert at == 0 and below == 0 and 0 <= above < 1e-6


def test_raw_temperature_near_bound(renders, monkeypatch):
    import dfols
    original_solve = dfols.solve
    starts = []
    def checked_solve(objective, database, **kwargs):
        x0 = database.get_x(database.get_starting_eval_idx())
        lo, hi = kwargs["bounds"]
        starts.append((x0.copy(), lo.copy(), hi.copy()))
        return original_solve(objective, database, **kwargs)
    monkeypatch.setattr(dfols, "solve", checked_solve)
    _, base = renders("sky", ())
    ref_tint = base.tint.copy()
    ref_tint[:, 1] += 4
    ref = replace(base, tint=ref_tint)
    seen = []
    def evaluate(settings):
        temp = settings.get("Temperature", 2100)
        tint = base.tint.copy()
        tint[:, 0] += (temp - 2100) / 1000
        seen.append(temp)
        return replace(base, tint=tint)
    result, report = match(ref, evaluate, {"Temperature": 2100}, {"sliders": {}}, KEYS, "keep", 30,
                           "raw", 1.61, now=lambda: 0, noise=0)
    print(f"RAW temperature={result['Temperature']} init={seen[2]} stop={report['stop_reason']} "
          f"solver={report['solver_status']}")
    assert 2000 <= result["Temperature"] <= 50000
    assert seen[0] == 2100
    assert starts and np.all(starts[0][1] <= starts[0][0]) and np.all(starts[0][0] <= starts[0][2])
    assert report["solver_status"] is None or report["solver_status"]["flag"] >= 0


@pytest.mark.parametrize("brightness,lose_after", [("match", "brightness"), ("keep", "crs")])
def test_completed_stage_survives_missing_bins(renders, brightness, lose_after):
    _, fp = renders("sky", ())
    ref = replace(fp, tint=np.zeros((6, 2)), tint_valid=np.ones(6, bool),
                  tint_confidence=np.ones(6), median_l=fp.median_l + (15 if brightness == "match" else 0),
                  grayscale=False)
    def evaluate(settings):
        tint = np.full((6, 2), 10.0 - settings.get("IncrementalTint", 0) / 2)
        missing = (settings.get("Exposure2012", 0) != 0 if lose_after == "brightness"
                   else "Shadows2012" in settings)
        return replace(fp, tint=tint, tint_valid=np.full(6, not missing),
                       tint_confidence=np.ones(6),
                       median_l=fp.median_l + 15 * settings.get("Exposure2012", 0))
    start = {"IncrementalTint": 0, "Exposure2012": 0}
    result, report = match(ref, evaluate, start, GAINS, KEYS, brightness, 30, "jpeg", 1.61,
                           crs={"crs:Shadows2012": 40}, now=lambda: 0, noise=0)
    assert result["Shadows2012"] == 40
    assert result["IncrementalTint"] != 0
    if brightness == "match":
        assert result["Exposure2012"] != 0
        assert "Exposure2012" in report["changed"]
    else:
        assert result["Exposure2012"] == 0
    assert set(report["changed"]) >= {"IncrementalTint", "Shadows2012"}
    assert report["stop_reason"] == "no_comparable_bins" and report["warnings"]


def test_reference_settings_applied_when_wb_meets_threshold(renders):
    _, fp = renders("sky", ())
    ref = replace(fp, tint=np.zeros((6, 2)), tint_valid=np.ones(6, bool),
                  tint_confidence=np.ones(6), grayscale=False)
    def evaluate(settings):
        tint = np.full((6, 2), 10.0 - settings.get("IncrementalTint", 0) / 2)
        return replace(fp, tint=tint, tint_valid=np.ones(6, bool), tint_confidence=np.ones(6))
    start = {"IncrementalTint": 0, "Exposure2012": 0}
    wb, wb_report = match(ref, evaluate, start, GAINS, KEYS, "keep", 30, "jpeg", 1.61,
                          now=lambda: 0, noise=0)
    result, report = match(ref, evaluate, start, GAINS, KEYS, "keep", 30, "jpeg", 1.61,
                           crs={"crs:Shadows2012": 40}, now=lambda: 0, noise=0)
    assert wb_report["stop_reason"] == "threshold" and wb["IncrementalTint"] != 0
    assert result["IncrementalTint"] == wb["IncrementalTint"] and result["Shadows2012"] == 40
    assert set(report["changed"]) >= {"IncrementalTint", "Shadows2012"}
    assert report["stop_reason"] == "threshold" and len(report["changed"]) <= 25


def test_missing_bins_at_start_does_not_apply_reference_settings(renders):
    _, fp = renders('sky', ())
    ref = replace(fp, tint_valid=np.ones(6, bool), tint_confidence=np.ones(6), grayscale=False)
    invalid = replace(fp, tint_valid=np.zeros(6, bool), tint_confidence=np.zeros(6))
    start = {'Exposure2012': 0.3}
    settings, report = match(ref, lambda _: invalid, start, GAINS, KEYS, 'match', 30, 'jpeg', 1.61,
                             crs={'crs:Shadows2012': 40}, now=lambda: 0)
    assert settings == start and report['changed'] == {}
    assert report['stop_reason'] == 'no_comparable_bins' and report['evaluations'] == 1


def test_relative_tint_weights():
    from lr_style_mcp.match import relative_tint
    rng = np.random.default_rng(42)
    delta = rng.normal(size=(6, 2))
    weights = rng.random(6)
    np.testing.assert_allclose(relative_tint(delta, weights, 1), delta, atol=1e-14)
    np.testing.assert_allclose(relative_tint(np.tile([5., -8.], (6, 1)), weights, 0), 0, atol=1e-14)
    assert np.linalg.norm(relative_tint(delta, weights, 0)) > 0


def test_tint_delta_weight_one_matches_fingerprints(renders):
    from lr_style_mcp.match import tint_delta
    _, fp = renders('sky', ())
    rng = np.random.default_rng(123)
    ref = replace(fp, tint=rng.normal(size=(6, 2)), tint_confidence=rng.random(6))
    cur = replace(fp, tint=rng.normal(size=(6, 2)), tint_confidence=rng.random(6))
    mask = np.array([True, False, True, True, False, True])
    np.testing.assert_array_equal(tint_delta(ref, cur, mask, 1), ref.tint - cur.tint)


@pytest.mark.parametrize('raw', ['{"unknown": 1}', '{"skin_weight": "1"}', '[]', 'bad'])
def test_match_params_invalid(monkeypatch, raw):
    from lr_style_mcp.match import match_params
    monkeypatch.setenv('LRSM_MATCH_PARAMS', raw)
    with pytest.raises(ValueError):
        match_params()


def test_match_params_override(monkeypatch):
    from lr_style_mcp.match import match_params
    monkeypatch.setenv('LRSM_MATCH_PARAMS', '{"global_tint_weight": 0.5}')
    assert match_params()['global_tint_weight'] == 0.5


def test_relative_global_cast_does_not_adjust(renders, monkeypatch):
    monkeypatch.setenv('LRSM_MATCH_PARAMS', '{"global_tint_weight": 0}')
    _, base = renders('sky', ())
    ref = replace(base, tint=base.tint + [10, -5])
    result, report = match(ref, lambda _: base, {}, GAINS, KEYS, 'keep', 30, 'jpeg', 1.61,
                           now=lambda: 0, noise=0)
    assert not report['changed'] and not result
    assert report['match_params']['global_tint_weight'] == 0
    assert report['before']['tint'] < 0.02


def test_skin_guard_rejects_magenta_fit(renders, monkeypatch):
    _, base = renders('sky', ())
    base = replace(base, tint=np.zeros((6, 2)), tint_valid=np.ones(6, bool),
                   tint_confidence=np.ones(6), grayscale=False, skin_share=0.2, skin_hue=50)
    ref = replace(base, tint=np.tile([8., 0.], (6, 1)))
    def evaluate(settings):
        amount = settings.get('IncrementalTint', 0)
        return replace(base, tint=np.tile([amount / 5, 0.], (6, 1)), skin_hue=50 - amount)
    gains = {'sliders': {}}
    monkeypatch.setenv('LRSM_MATCH_PARAMS', '{"skin_weight": 0}')
    _, unguarded = match(ref, evaluate, {}, gains, KEYS, 'keep', 30, 'jpeg', 1.61,
                         now=lambda: 0, noise=0)
    monkeypatch.setenv('LRSM_MATCH_PARAMS', '{"skin_weight": 1}')
    _, guarded = match(ref, evaluate, {}, gains, KEYS, 'keep', 30, 'jpeg', 1.61,
                       now=lambda: 0, noise=0)
    assert abs(guarded['skin']['final_hue'] - 50) < abs(unguarded['skin']['final_hue'] - 50)


def test_relative_zone_offset_is_matched(renders, monkeypatch):
    monkeypatch.setenv('LRSM_MATCH_PARAMS', '{"global_tint_weight": 0, "skin_weight": 0}')
    grade = {'SplitToningHighlightHue': 55, 'SplitToningHighlightSaturation': 40}
    _, _, _, _, _, report, _ = run_pair(renders, 'sky', 'sky', grade)
    assert report['before']['tint'] > 1
    assert report['after']['tint'] < report['before']['tint']


def test_head_regression_without_skin_guard(monkeypatch):
    from functools import lru_cache
    from scenes import make_scenes
    from toy_render import toy_render
    from lr_style_mcp.fingerprint import analyze
    data = json.loads((Path(__file__).parent / 'data' / 'match-head-regression.json').read_text())
    scenes = make_scenes(seed=41, size=256, include_real=False, surface_fraction=0.18)
    @lru_cache(None)
    def render(name, settings):
        return analyze(toy_render(scenes[name], dict(settings)))
    for row in data:
        for override in ('{"skin_weight": 0}', None) if row['skin_free'] else ('{"skin_weight": 0}',):
            if override is None:
                monkeypatch.delenv('LRSM_MATCH_PARAMS', raising=False)
            else:
                monkeypatch.setenv('LRSM_MATCH_PARAMS', override)
            clock = [0.0]
            def evaluate(settings):
                clock[0] += 1.61
                return render(row['target'], tuple(sorted(settings.items())))
            ref = render(row['scene'], tuple(sorted(row['grade'].items())))
            np.random.seed(123)
            _, report = match(ref, evaluate, {}, GAINS, KEYS, row['brightness'], 35.420001,
                              'jpeg', 1.61, now=lambda: clock[0])
            assert {key: report[key] for key in row['expected']} == row['expected'], row


def test_relative_cast_probe_is_not_best(renders, monkeypatch):
    monkeypatch.setenv('LRSM_MATCH_PARAMS', '{"global_tint_weight": 0, "skin_weight": 0}')
    _, base = renders('sky', ())
    ref = replace(base, tint=base.tint + [10, -5])
    def evaluate(settings):
        _, fp = renders('sky', tuple(sorted(settings.items())))
        return replace(base, tint=base.tint + (fp.tint - base.tint))
    result, report = match(ref, evaluate, {}, GAINS, KEYS, 'keep', 30, 'jpeg', 1.61,
                           now=lambda: 0, noise=0, threshold=0)
    assert 'IncrementalTemperature' not in report['changed']
    assert 'IncrementalTint' not in report['changed']


@pytest.mark.parametrize('lost', ['missing', 'collapsed'])
def test_skin_guard_penalizes_lost_skin(renders, monkeypatch, lost):
    _, base = renders('sky', ())
    base = replace(base, tint=np.zeros((6, 2)), tint_valid=np.ones(6, bool),
                   tint_confidence=np.ones(6), grayscale=False, skin_share=0.2, skin_hue=50)
    ref = replace(base, tint=np.tile([4., 0.], (6, 1)))
    def evaluate(settings):
        amount = settings.get('IncrementalTint', 0)
        if amount:
            return replace(base, tint=np.tile([4., 0.], (6, 1)),
                           skin_hue=None if lost == 'missing' else 50,
                           skin_share=0.2 if lost == 'missing' else 0.01)
        return base
    monkeypatch.setenv('LRSM_MATCH_PARAMS', '{"skin_weight": 1}')
    _, report = match(ref, evaluate, {}, {'sliders': {}}, KEYS, 'keep', 30, 'jpeg', 1.61,
                      now=lambda: 0, noise=0, threshold=0)
    assert not report['changed']

