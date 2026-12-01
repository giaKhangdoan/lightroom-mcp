"""Bounded, deadline-aware matching against an injected fingerprint evaluator."""
from __future__ import annotations

import time
import json
import os
from pathlib import Path
from dataclasses import replace

import dfols
import numpy as np
from scipy.optimize import lsq_linear

from .bridge import BridgeError
from .fingerprint import DEFAULT_WEIGHTS, L_BINS, TINT_EDGE_WEIGHT_FACTOR, hints, residuals


MATCH_PARAMS = {"global_tint_weight": 1.0, "skin_min_share": 0.02,
                "skin_weight": 1.0, "skin_tolerance_deg": 4.0}

SKIN_RISKY_KEYS = frozenset(
    [f'ColorGrade{zone}{part}' for zone in ('Midtone', 'Highlight', 'Global')
     for part in ('Hue', 'Sat', 'Lum')]
    + [f'SplitToningHighlight{part}' for part in ('Hue', 'Saturation')]
    + [f'{prefix}Adjustment{band}' for prefix in ('Hue', 'Saturation', 'Luminance')
       for band in ('Red', 'Orange', 'Yellow')]
    + ['RedHue', 'RedSaturation'])


def match_params():
    # LRSM_MATCH_PARAMS is for eval/tuning only.
    overrides = json.loads(os.environ.get("LRSM_MATCH_PARAMS", "{}"))
    if not isinstance(overrides, dict) or overrides.keys() - MATCH_PARAMS.keys():
        raise ValueError("LRSM_MATCH_PARAMS must be an object with known keys")
    for key, value in overrides.items():
        try:
            valid = not isinstance(value, bool) and isinstance(value, (int, float)) and np.isfinite(float(value))
        except OverflowError:
            valid = False
        if not valid:
            raise ValueError(f"invalid LRSM_MATCH_PARAMS value for {key}")
        if value < 0 or (key in ("global_tint_weight", "skin_min_share") and value > 1):
            raise ValueError(f"out of range LRSM_MATCH_PARAMS value for {key}")
    return {**MATCH_PARAMS, **overrides}


def relative_tint(delta, weights, global_weight):
    weights = np.asarray(weights, dtype=float)
    if not np.any(weights > 0):
        return delta.copy()
    global_delta = np.average(delta, axis=0, weights=weights)
    return delta - (1 - global_weight) * global_delta


def tint_delta(ref, cur, mask, global_weight):
    delta = ref.tint - cur.tint
    ref_weights = ref.tint_confidence * mask
    cur_weights = cur.tint_confidence * mask
    if not np.any(ref_weights) or not np.any(cur_weights):
        return delta
    global_delta = (np.average(ref.tint, axis=0, weights=ref_weights) -
                    np.average(cur.tint, axis=0, weights=cur_weights))
    return delta - (1 - global_weight) * global_delta


def load_gains(process_version=None):
    override = os.environ.get("LRSM_GAINS")
    candidates = [Path.cwd(), *Path(__file__).resolve().parents]
    path = Path(override) if override else next(
        (root / "calibration" / "gains-pv6.json" for root in candidates
         if (root / "calibration" / "gains-pv6.json").is_file()),
        Path.cwd() / "calibration" / "gains-pv6.json")
    try:
        gains = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise BridgeError("NOT_CALIBRATED", "Chưa calibration; chạy: python -m lr_style_mcp.calibrate "
                          "--backend lr --out calibration/gains-pv6.json") from exc
    except (ValueError, UnicodeError, OSError) as exc:
        raise BridgeError("INVALID_CALIBRATION", f"Không đọc được JSON calibration {path}: {exc}") from exc
    if not isinstance(gains, dict) or gains.get("process_version") == "toy":
        raise BridgeError("INVALID_CALIBRATION", "Không thể dùng gains toy cho Lightroom.")
    if process_version is not None and gains.get("process_version") != process_version:
        raise BridgeError("INVALID_CALIBRATION", "Process Version của ảnh khác file calibration.")
    return gains


GRADE_ZONES = (("SplitToningShadowHue", "SplitToningShadowSaturation"),
               ("ColorGradeMidtoneHue", "ColorGradeMidtoneSat"),
               ("SplitToningHighlightHue", "SplitToningHighlightSaturation"))


def grade_columns(gain_table, zones, in_session):
    columns = []
    for hue, sat in zones:
        sat_gain = (np.asarray(gain_table.get(sat, {}).get("tint", np.zeros((6, 2))))
                    if sat not in in_session else np.zeros((6, 2)))
        hue_gain = (np.asarray(gain_table.get(hue, {}).get("tint", np.zeros((6, 2))))
                    if hue not in in_session else np.zeros((6, 2)))
        sat_base = gain_table.get(hue, {}).get("base", {}).get(sat, 30)
        columns.extend((sat_gain.ravel() * 20, hue_gain.ravel() * (20 / (max(sat_base, 1) * np.pi / 180))))
    return columns


def rounded(key, number, table):
    item = table[key]
    if key.endswith("Hue"):
        number %= 360
    number = np.clip(number, item["min"], item["max"])
    result = float(np.clip(item["min"] + round((number - item["min"]) / item["step"]) * item["step"],
                           item["min"], item["max"]))
    return result % 360 if key.endswith("Hue") else result


def bounded_fit(matrix, delta, weights, regularization, lower, upper):
    count = matrix.shape[1]
    return lsq_linear(np.vstack((matrix * weights[:, None], regularization * np.eye(count))),
                      np.r_[delta * weights, np.zeros(count)], bounds=(lower, upper)).x


def limited_grade(key, target, item, origin):
    radius = 0.1 * (item["max"] - item["min"])
    delta = (target - origin + 180) % 360 - 180 if key.endswith("Hue") else target - origin
    result = origin + np.clip(delta, -radius, radius)
    return result % 360 if key.endswith("Hue") else result


def draft_settings(delta, gains, keys, start, kind, weights=None):
    table = keys.get("keys", keys)
    gain_table = gains.get("raw" if kind == "raw" else "non_raw", gains.get("sliders", {}))
    in_session = {key for key, entry in gain_table.items() if entry.get("in_session")}
    wb = ("Temperature", "Tint") if kind == "raw" else ("IncrementalTemperature", "IncrementalTint")
    wb = [key for key in wb if key in table and key in gain_table and key not in in_session]
    zones = [pair for pair in GRADE_ZONES if all(k in table and k in gain_table and k not in in_session
                                                  for k in pair)
             and start.get(pair[1], table[pair[1]]["default"]) <= 25]
    columns, lower, upper = [], [], []
    for key in wb:
        origin = start.get(key, table[key]["default"])
        column = np.asarray(gain_table[key]["tint"]).ravel()
        if key == "Temperature":
            column = column * -(origin ** 2) / 1e6
            # The calibrated incremental range is expressed in mireds on the RAW temperature axis.
            coord = 1e6 / origin
            low, high = max(1e6 / table[key]["max"], coord - 15), min(1e6 / table[key]["min"], coord + 15)
        else:
            coord = origin
            radius = 12 if key.endswith("Tint") else 15
            low, high = max(table[key]["min"], coord - radius), min(table[key]["max"], coord + radius)
        columns.append(column)
        lower.append(low - coord)
        upper.append(high - coord)
    balance = "SplitToningBalance"
    use_balance = (balance in table and balance in gain_table and balance not in in_session
                   and any(start.get(sat, table[sat]["default"]) > 0 for _, sat in zones))
    if use_balance:
        origin = start.get(balance, table[balance]["default"])
        columns.append(np.asarray(gain_table[balance]["tint"]).ravel())
        lower.append(max(table[balance]["min"] - origin, -30))
        upper.append(min(table[balance]["max"] - origin, 30))
    columns.extend(grade_columns(gain_table, zones, in_session))
    for hue, sat in zones:
        extent = min(25, table[sat]["max"]) / 20
        lower.extend((-extent, -extent))
        upper.extend((extent, extent))
    if not columns:
        return {}
    matrix = np.column_stack(columns)
    weights = np.ones(12) if weights is None else np.asarray(weights, dtype=float)
    fit = bounded_fit(matrix, np.asarray(delta).ravel(), weights, 0.5, lower, upper)
    result = {}
    for key, change in zip(wb, fit):
        origin = start.get(key, table[key]["default"])
        value = 1e6 / (1e6 / origin + change) if key == "Temperature" else origin + change
        value = rounded(key, value, table)
        if abs(value - origin) >= 2:
            result[key] = value
    if use_balance:
        origin = start.get(balance, table[balance]["default"])
        value = rounded(balance, limited_grade(balance, origin + fit[len(wb)], table[balance], origin)
                        if origin != table[balance]["default"] else origin + fit[len(wb)], table)
        if abs(value - origin) >= 2:
            result[balance] = value
    for index, (hue, sat) in enumerate(zones):
        old_hue = start.get(hue, table[hue]["default"])
        old_sat = start.get(sat, table[sat]["default"])
        offset = len(wb) + int(use_balance) + 2 * index
        a, b = fit[offset:offset + 2] * 20
        a += old_sat * np.cos(np.deg2rad(old_hue))
        b += old_sat * np.sin(np.deg2rad(old_hue))
        amount = min(np.hypot(a, b), 25)
        angle = np.degrees(np.arctan2(b, a)) % 360
        if old_sat != table[sat]["default"]:
            amount = limited_grade(sat, amount, table[sat], old_sat)
        if old_hue != table[hue]["default"]:
            angle = limited_grade(hue, angle, table[hue], old_hue)
        amount, angle = rounded(sat, amount, table), rounded(hue, angle, table)
        if abs(amount - old_sat) >= 2:
            result[sat] = amount
        if amount and abs((angle - old_hue + 180) % 360 - 180) >= 2:
            result[hue] = angle
    return result


def tone_curve_points(x, y, gap=24, slope=(.6, 1.6)):
    """Curve through matched quantiles, anchored at both ends; LR flattens the curve past its end points."""
    pairs = [(0.0, float(np.clip(y[0] - x[0], 0, 40)))]
    for a, b in zip(np.asarray(x, float), np.asarray(y, float)):
        if gap <= a <= 255 - gap and a - pairs[-1][0] >= gap:
            pairs.append((a, b))
    pairs.append((255.0, float(np.clip(255 + y[-1] - x[-1], 215, 255))))
    out = [pairs[0]]
    for a, b in pairs[1:]:
        run = a - out[-1][0]
        b = np.clip(b, out[-1][1] + slope[0] * run, out[-1][1] + slope[1] * run)
        out.append((a, float(min(b, 255))))
    points = [int(round(v)) for pair in out for v in pair]
    if all(abs(a - b) < 2 for a, b in zip(points[::2], points[1::2])):
        return []
    return points


def draft_tone_hsl(cur, goal, keys, start, brightness):
    from .fingerprint import HSL_BANDS, _band_weights, _hue_degrees
    from .imaging import lab_to_srgb
    from .style import _skin

    table = keys.get('keys', keys)
    result = {}
    percentiles = [2, 25, 50, 75, 98]
    current_l = np.percentile(cur[..., 0], percentiles)
    target_l = np.percentile(goal[..., 0], percentiles)
    if brightness == 'keep':
        target_l[2] = np.clip(target_l[2], current_l[2] - 3, current_l[2] + 3)
    def encode(light):
        light = np.clip(light, 0, 100)
        y = np.where(light > 8, ((light + 16) / 116) ** 3, light / 903.3)
        return np.round(255 * np.where(y <= .0031308, 12.92 * y, 1.055 * y ** (1 / 2.4) - .055))
    points = tone_curve_points(encode(current_l), encode(target_l))
    key = 'ToneCurvePV2012'
    if key in table and points:
        result[key] = points
    hue = _hue_degrees(lab_to_srgb(cur).reshape(-1, 3)).reshape(cur.shape[:2])
    skin = _skin(cur).any()
    for i, (band, _) in enumerate(HSL_BANDS):
        w = _band_weights(hue, i)
        if w.mean() < .02:
            continue
        chroma = np.hypot(cur[..., 1], cur[..., 2])
        target_chroma = np.hypot(goal[..., 1], goal[..., 2])
        c = float(np.sum(chroma * w) / w.sum())
        tc = float(np.sum(target_chroma * w) / w.sum())
        dl = float(np.sum((goal[..., 0] - cur[..., 0]) * w) / w.sum())
        for prefix, change, limit in (('SaturationAdjustment', 100 * (tc / max(c, 1e-6) - 1), 40),
                                      ('LuminanceAdjustment', 2.5 * dl, 30)):
            key = prefix + band
            if key not in table:
                continue
            if skin and band in ('Red', 'Orange'):
                limit = 15 if prefix.startswith('Saturation') else 10
            origin = start.get(key, table[key]['default'])
            value = rounded(key, origin + np.clip(change, -limit, limit), table)
            if abs(value - origin) >= 3:
                result[key] = value
    return result

class StopMatch(Exception):
    pass


def _interior(key, number, item, start=None):
    if key.endswith("Hue"):
        return number
    lower, upper, default = item["min"], item["max"], item["default"]
    start = default if start is None else start
    if key == "Temperature":
        lower, upper, number, default, start = 1e6 / upper, 1e6 / lower, 1e6 / number, 1e6 / default, 1e6 / start
    margin = 0.1 * (upper - lower)
    number = np.clip(number, lower + (min(margin, abs(start - lower)) if lower != default else 0),
                     upper - (min(margin, abs(start - upper)) if upper != default else 0))
    return 1e6 / number if key == "Temperature" else number


def _barrier(key, number, item, start=None):
    if key.endswith("Hue"):
        return 0.0
    lower, upper, default = item["min"], item["max"], item["default"]
    start = default if start is None else start
    if key == "Temperature":
        lower, upper, number, default, start = 1e6 / upper, 1e6 / lower, 1e6 / number, 1e6 / default, 1e6 / start
    margin = 0.1 * (upper - lower)
    return 5 * sum(max(0, (min(margin, abs(start - limit)) - abs(number - limit)) / margin) ** 2
                    for limit in (lower, upper) if limit != default)


def match(ref_fp, evaluate, user_start, gains, keys, brightness, deadline, kind, t_eval,
          crs=None, noise=None, now=time.monotonic, on_eval=None, threshold=1.25, on_best=None):
    """Return the best settings and report. Three non-improving evaluations stop after probing."""
    params = match_params()
    if brightness not in ("keep", "match") or kind not in ("raw", "jpeg", "non-raw"):
        raise ValueError("invalid brightness or kind")
    if t_eval <= 0:
        raise ValueError("t_eval must be positive")
    if gains is None:
        gains = load_gains(user_start.get("ProcessVersion"))
    section = "raw" if kind == "raw" else "non_raw"
    if section in gains:
        gains = {**gains, "sliders": gains[section]}
    in_session = {key for key, entry in gains.get("sliders", {}).items() if entry.get("in_session")}
    table = keys.get("keys", keys)
    start = dict(user_start)
    started = now()
    count = 0
    stale = 0
    stop = "time_budget"
    best = None
    initial_fp = None
    skin_on = False
    initial_l = None
    probing = True
    applying_0b = False
    fixed_crs = set()
    slowest = t_eval
    error_message = None
    warnings = []
    solver_status = None
    stage = "wb"
    evaluation_stages = []
    noise_floor = 0.5 if noise is None else float(noise)

    def value(settings, key):
        return settings.get(key, table[key]["default"])

    def anchor(settings, key):
        current, original = value(settings, key), value(start, key)
        item = table[key]
        if key == "Temperature":
            return (1e6 / current - 1e6 / original) / (1e6 / item["min"] - 1e6 / item["max"])
        if key.endswith("Hue"):
            return ((current - original + 180) % 360 - 180) / 360
        return (current - original) / (item["max"] - item["min"])

    def penalties(settings):
        return ([np.sqrt(0.2 if key in {sat for _, sat in zones} and value(start, key) == 0 else 0.05)
                 * anchor(settings, key) for key in free_options] +
                [_barrier(key, value(settings, key), table[key], value(start, key)) for key in free_options])

    def round_setting(key, number):
        return rounded(key, number, table)

    def score(fp):
        mask = ref_fp.tint_valid & (ref_fp.tint_confidence > 0)
        if initial_fp is not None:
            mask = mask & initial_fp.tint_valid & (initial_fp.tint_confidence > 0)
        comparable = mask & fp.tint_valid & (fp.tint_confidence > 0)
        adjusted = fp.tint if params["global_tint_weight"] == 1 else (
            ref_fp.tint - tint_delta(ref_fp, fp, comparable, params["global_tint_weight"]))
        measured = residuals(ref_fp, replace(fp, tint=adjusted, tint_valid=mask), brightness=brightness)
        ref_weight = np.sqrt(np.clip(ref_fp.tint_confidence, 0, 1))
        tint_result = measured[:12].reshape(6, 2) * ref_weight[:, None]
        fallback = np.zeros((6, 2))
        blend = np.zeros(6)
        if initial_fp is not None:
            original_tint = initial_fp.tint if params["global_tint_weight"] == 1 else (
                ref_fp.tint - tint_delta(ref_fp, initial_fp, mask, params["global_tint_weight"]))
            original = residuals(ref_fp, replace(initial_fp, tint=original_tint,
                                                  tint_valid=mask), brightness=brightness)[:12]
            base = original.reshape(6, 2) * ref_weight[:, None]
            blend = 1 - np.clip(fp.tint_confidence, 0, 1)
            support = np.clip(fp.neutral_support / np.maximum(initial_fp.neutral_support, 1), 0, 1)
            reliability = np.clip(fp.tint_reliability / np.maximum(initial_fp.tint_reliability, 1e-12), 0, 1)
            loss = 1.01 - support * reliability
            fallback = np.where(base >= 0, 1, -1) * (np.abs(base) + (loss * ref_weight)[:, None])
            fallback[~mask] = 0
        result = np.r_[(np.sqrt(1 - blend)[:, None] * tint_result).ravel(),
                       (np.sqrt(blend)[:, None] * fallback).ravel(), measured[12:]]
        if brightness == "keep":
            result = np.append(result, 2 * (fp.median_l - initial_l))
        return result

    def skin_penalty(fp):
        if not skin_on or initial_fp.skin_hue is None:
            return 0.0
        target = np.clip(initial_fp.skin_hue, 45, 55)
        if fp.skin_hue is None or fp.skin_share < 0.5 * initial_fp.skin_share:
            distance = max(target - 20, 80 - target)
        else:
            distance = abs(fp.skin_hue - target)
        return params["skin_weight"] * max(0.0, distance - params["skin_tolerance_deg"])

    def skin_residual(fp):
        return [skin_penalty(fp)] if skin_on else []

    def threshold_distance(fp):
        residual = score(fp)
        reference_weight = np.sqrt(np.clip(ref_fp.tint_confidence, 0, 1))
        tint = np.divide(residual[:24].reshape(2, 6, 2), reference_weight[None, :, None],
                         out=np.zeros((2, 6, 2)), where=reference_weight[None, :, None] > 0)
        return np.hypot(np.linalg.norm(tint), np.linalg.norm(residual[24:]))

    def run(settings, update_best=True):
        nonlocal count, best, stale, stop, initial_fp, initial_l, slowest, error_message, skin_on
        if now() + slowest > deadline:
            stop = "time_budget"
            raise StopMatch
        evaluation_started = now()
        try:
            fp = evaluate(dict(settings))
        except Exception as exc:
            error_message = str(exc)
            stop = "evaluate_error"
            raise StopMatch from exc
        finally:
            slowest = max(slowest, now() - evaluation_started)
        count += 1
        evaluation_stages.append(stage)
        if on_eval is not None:
            on_eval(dict(settings))
        if initial_fp is None:
            initial_fp, initial_l = fp, fp.median_l
            skin_on = fp.skin_share >= params["skin_min_share"] and params["skin_weight"] > 0
            comparable = (ref_fp.tint_valid & fp.tint_valid & (ref_fp.tint_confidence > 0) &
                          (fp.tint_confidence > 0) & (L_BINS >= 45) & (L_BINS <= 75))
            if ref_fp.grayscale or not np.any(comparable):
                warnings.append("No comparable tint bins in L45–L75")
                best = (float("inf"), dict(settings), fp)
                if on_best is not None:
                    on_best(dict(settings), fp)
                stop = "no_comparable_bins"
                raise StopMatch
        if applying_0b:
            # Keep brightness relative to the image after applying selected reference settings.
            initial_l = fp.median_l
            best = None
        residual = score(fp)
        distance_score = float(np.linalg.norm(residual))
        threshold_score = threshold_distance(fp)
        penalty = penalties(settings)
        objective = float(np.linalg.norm(np.r_[distance_score, skin_residual(fp), penalty]))
        if update_best and (best is None or objective < best[0] - 1e-8):
            best = (objective, dict(settings), fp)
            if on_best is not None:
                on_best(dict(settings), fp)
            stale = 0
        elif update_best and not probing:
            stale += 1
        if (update_best and threshold_score < threshold and threshold_distance(best[2]) < threshold and
                not (crs and not applying_0b and stage != "grading")):
            current_mid = (ref_fp.tint_valid & initial_fp.tint_valid & fp.tint_valid &
                           (L_BINS >= 45) & (L_BINS <= 75))
            if not np.any(current_mid):
                warnings.append("No comparable tint bins in L45–L75 after evaluation")
                stop = "no_comparable_bins"
            else:
                stop = "threshold"
            raise StopMatch
        if not probing and stale >= 3:
            stop = "time_budget" if now() + slowest > deadline else "no_improvement"
            raise StopMatch
        return fp

    temp, tint = ("Temperature", "Tint") if kind == "raw" else ("IncrementalTemperature", "IncrementalTint")
    zones = (("SplitToningShadowHue", "SplitToningShadowSaturation"),
             ("ColorGradeMidtoneHue", "ColorGradeMidtoneSat"),
             ("SplitToningHighlightHue", "SplitToningHighlightSaturation"))
    grading_keys = {key for pair in zones for key in pair} | {"SplitToningBalance", "ColorGradeBlending"}
    edited_grade = {key for key in grading_keys if key in table and value(start, key) != table[key]["default"]}

    def radius_warning(key):
        message = f"User-edited {key} limited to 10% of its range"
        if message not in warnings:
            warnings.append(message)

    def grade_limit(key, target):
        if key not in edited_grade or key in fixed_crs:
            return target
        item = table[key]
        origin = value(start, key)
        radius = 0.1 * (item["max"] - item["min"])
        delta = (target - origin + 180) % 360 - 180 if key.endswith("Hue") else target - origin
        if abs(delta) > radius:
            radius_warning(key)
        return limited_grade(key, target, item, origin)
    free = [temp, tint, *(sat for _, sat in zones), *(hue for hue, _ in zones),
            "SplitToningBalance", "ColorGradeBlending"]
    if brightness == "match":
        free.insert(2, "Exposure2012")
    free = [key for key in free if key in table]
    free_options = free.copy()
    n_free = 12 if t_eval <= 1.5 else 8 if t_eval <= 2.5 or t_eval > 3 else 5
    free = [key for key in (temp, tint) if key in table]
    settings = dict(start)
    try:
        baseline = run(settings)
        comparable = ref_fp.tint_valid & baseline.tint_valid
        delta = tint_delta(ref_fp, baseline, comparable, params["global_tint_weight"]).ravel()
        bin_weights = DEFAULT_WEIGHTS["tint_mid_high"] * np.where(
            np.isin(L_BINS, (15, 30, 90)), TINT_EDGE_WEIGHT_FACTOR, 1)
        weights = np.repeat(np.sqrt(bin_weights * ref_fp.tint_confidence * baseline.tint_confidence) *
                            (ref_fp.tint_valid & baseline.tint_valid), 2)
        mandatory = [key for key in (temp, tint, "Exposure2012") if key in free_options]
        def benefit(key):
            gain = np.asarray(gains.get("sliders", {}).get(key, {}).get("tint", np.zeros((6, 2)))).ravel()
            return abs(np.dot(delta * weights, gain * weights)) * (table[key]["max"] - table[key]["min"])
        remaining = [key for key in free_options if key not in mandatory]
        stage_b_free = mandatory + sorted(remaining, key=lambda key: (key in in_session, benefit(key)), reverse=True)[:max(0, n_free - len(mandatory))]
        probe = dict(settings)
        for key in (temp, tint):
            if key in table:
                item = table[key]
                if key == "Temperature":
                    mired = 1e6 / value(settings, key)
                    mired = np.clip(mired + 0.1 * (1e6 / item["min"] - 1e6 / item["max"]),
                                    1e6 / item["max"], 1e6 / item["min"])
                    probe[key] = round_setting(key, 1e6 / mired)
                else:
                    probe[key] = round_setting(key, value(settings, key) + 0.1 * (item["max"] - item["min"]))
        probed = run(probe, update_best=params["global_tint_weight"] == 1)
        candidates = []
        gain_table = gains.get("sliders", {})
        wb_keys = [key for key in (temp, tint) if key in table]
        wb = np.column_stack([np.asarray(gain_table.get(key, {}).get("tint", np.zeros((6, 2)))).ravel()
                              if key not in in_session else np.zeros(12) for key in wb_keys])
        if "Temperature" in wb_keys:
            wb[:, wb_keys.index("Temperature")] *= -(value(settings, "Temperature") ** 2) / 1e6
        def wb_coordinate(state, key):
            return 1e6 / value(state, key) if key == "Temperature" else value(state, key)
        probe_delta = np.array([wb_coordinate(probe, key) - wb_coordinate(settings, key) for key in wb_keys])
        if np.dot(probe_delta, probe_delta):
            measured = (probed.tint - baseline.tint).ravel()
            wb += np.outer(measured - wb @ probe_delta, probe_delta) / np.dot(probe_delta, probe_delta)
        for index, key in enumerate(wb_keys):
            if key in in_session and probe_delta[index]:
                single = dict(settings)
                single[key] = probe[key]
                measured = run(single, update_best=params["global_tint_weight"] == 1)
                wb[:, index] = (measured.tint - baseline.tint).ravel() / probe_delta[index]
        remaining_probe = np.array([delta if key not in in_session else 0
                                    for key, delta in zip(wb_keys, probe_delta)])
        if in_session and np.dot(remaining_probe, remaining_probe):
            residual = (probed.tint - baseline.tint).ravel() - wb @ probe_delta
            wb += np.outer(residual, remaining_probe) / np.dot(remaining_probe, remaining_probe)
        valid = np.repeat(ref_fp.tint_valid & baseline.tint_valid, 2)
        weights = np.repeat(np.sqrt(bin_weights * ref_fp.tint_confidence * baseline.tint_confidence), 2) * valid
        pair_weights = baseline.tint_confidence * valid.reshape(6, 2)[:, 0]
        delta = tint_delta(ref_fp, baseline, valid.reshape(6, 2)[:, 0], params["global_tint_weight"]).ravel()
        wb = np.column_stack([relative_tint(wb[:, i].reshape(6, 2), pair_weights,
                                            params["global_tint_weight"]).ravel()
                              for i in range(wb.shape[1])])
        if np.any(weights) and np.linalg.norm(delta * weights) >= noise_floor:
            lower_wb, upper_wb = [], []
            for key in wb_keys:
                low = _interior(key, table[key]["min"], table[key], value(start, key))
                high = _interior(key, table[key]["max"], table[key], value(start, key))
                if key == "Temperature":
                    low, high = 1e6 / high, 1e6 / low
                lower_wb.append(low - wb_coordinate(start, key))
                upper_wb.append(high - wb_coordinate(start, key))
            fit_wb = bounded_fit(wb, delta, weights, 0.01, lower_wb, upper_wb)
            wb_settings = dict(start)
            for key, change in zip(wb_keys, fit_wb):
                target = wb_coordinate(start, key) + change
                if key == "Temperature":
                    target = 1e6 / target
                if abs(target - value(start, key)) >= 5:
                    wb_settings[key] = round_setting(key, target)
            if wb_settings != start:
                run(wb_settings)
        settings, baseline = dict(best[1]), best[2]
        if brightness == "match" and "Exposure2012" in table:
            stage = "brightness"
            free = ["Exposure2012"]
            exposure = dict(settings)
            exposure["Exposure2012"] = round_setting("Exposure2012", value(start, "Exposure2012") +
                                                np.clip((ref_fp.median_l - baseline.median_l) / 15, -1, 1))
            if exposure != settings:
                run(exposure)
                settings, baseline = dict(best[1]), best[2]
        stage = "grading"
        stage_a_settings, stage_a_fp = dict(settings), baseline
        comparable = ref_fp.tint_valid & initial_fp.tint_valid & baseline.tint_valid
        errors = np.linalg.norm(tint_delta(ref_fp, baseline, comparable, params["global_tint_weight"]), axis=1)
        mid = comparable & (L_BINS >= 45) & (L_BINS <= 75)
        grading_needed = bool(np.any(mid) and np.sqrt(np.mean(errors[mid] ** 2)) > threshold)
        zone_enabled = {}
        for index, (_, sat) in enumerate(zones):
            zone_mask = comparable & np.isin(np.arange(len(L_BINS)), (2 * index, 2 * index + 1))
            zone_enabled[sat] = (value(start, sat) != 0 or
                                 bool(np.any(zone_mask) and np.sqrt(np.mean(errors[zone_mask] ** 2)) > threshold))
        free = [key for key in stage_b_free if (key not in wb_keys or key in in_session) and
                (key in wb_keys or key == "Exposure2012" or (grading_needed and
                 all(key not in pair or zone_enabled[pair[1]] for pair in zones)))]
        if "Exposure2012" in free:
            change = value(settings, "Exposure2012") - value(start, "Exposure2012")
            if abs(change) >= 1 and change * (ref_fp.median_l - baseline.median_l) > 0:
                free.remove("Exposure2012")
        valid = np.repeat(comparable, 2)
        weights = np.repeat(np.sqrt(bin_weights * ref_fp.tint_confidence * baseline.tint_confidence), 2) * valid
        pair_weights = baseline.tint_confidence * valid.reshape(6, 2)[:, 0]
        delta = tint_delta(ref_fp, baseline, valid.reshape(6, 2)[:, 0], params["global_tint_weight"]).ravel()
        columns = grade_columns(gain_table, zones, in_session)
        matrix = np.column_stack([relative_tint(column.reshape(6, 2), pair_weights,
                                                params["global_tint_weight"]).ravel() for column in columns])
        active = weights > 0
        if np.any(active) and np.linalg.norm(delta[active]) >= noise_floor:
            lower, upper = [], []
            for _, sat in zones:
                extent = _interior(sat, table[sat]["max"], table[sat], value(start, sat)) / 20
                lower.extend((-extent, -extent))
                upper.extend((extent, extent))
            fit = bounded_fit(matrix, delta, weights, 0.5, lower, upper)
            for index, (hue, sat) in enumerate(zones):
                a, b = fit[2 * index:2 * index + 2] * 20
                old_hue = np.deg2rad(value(settings, hue))
                a += value(settings, sat) * np.cos(old_hue)
                b += value(settings, sat) * np.sin(old_hue)
                amount = min(np.hypot(a, b), table[sat]["max"])
                angle = np.degrees(np.arctan2(b, a)) % 360
                if (hue not in in_session and sat not in in_session and grading_needed and zone_enabled[sat]
                        and abs(amount - value(settings, sat)) >= 5):
                    offset = 2 * index
                    predicted = matrix[:, offset:offset + 2] @ fit[offset:offset + 2]
                    improvement = np.linalg.norm(delta * weights) - np.linalg.norm((delta - predicted) * weights)
                    candidates.append((improvement, hue, (angle, sat, amount)))
        crs_values = {}
        for raw_key, raw_value in (crs or {}).items():
            key = raw_key.removeprefix("crs:")
            if key not in table or not key.startswith(("HueAdjustment", "SaturationAdjustment",
                    "LuminanceAdjustment", "ColorGrade", "SplitToning", "ToneCurvePV2012", "Vibrance", "Saturation",
                    "Contrast2012", "Highlights2012", "Shadows2012", "Whites2012", "Blacks2012")):
                continue
            if "Adjustment" in key and key.split("Adjustment", 1)[1] not in hints(ref_fp, baseline)["bands"]:
                continue
            if key.startswith("ToneCurvePV2012"):
                try:
                    if isinstance(raw_value, str):
                        parts = raw_value.replace(",", " ").split()
                    else:
                        parts = raw_value
                    curve = [round_setting(key, float(part)) for part in parts]
                except (ValueError, TypeError):
                    continue
                if len(curve) < 4 or len(curve) % 2 or any(a >= b for a, b in zip(curve[::2], curve[2::2])):
                    continue
                old = value(settings, key)
                change = max((abs(a - b) for a, b in zip(curve, old)), default=0) if len(curve) == len(old) else 255
                if change >= 5:
                    candidates.append((change, key, curve))
                    fixed_crs.add(key)
                    crs_values[key] = curve
                continue
            try:
                change = float(raw_value) - value(settings, key)
            except (TypeError, ValueError):
                continue
            if abs(change) >= 5:
                candidates.append((abs(change), key, float(raw_value)))
                fixed_crs.add(key)
                crs_values[key] = round_setting(key, float(raw_value))
        selected = set()
        reserved = sum(value(settings, key) != value(start, key) for key in (temp, tint, "Exposure2012")
                       if key in table and key not in free)
        for _, key, target in sorted(candidates, key=lambda item: (item[0], item[1]), reverse=True):
            group = {key, target[1]} if isinstance(target, tuple) else {key}
            if len(selected | group) > 25 - len(free) - reserved:
                continue
            selected |= group
            if isinstance(target, tuple):
                angle, sat, amount = target
                settings[key] = round_setting(key, grade_limit(key, angle))
                settings[sat] = round_setting(sat, _interior(sat, grade_limit(sat, amount), table[sat], value(start, sat)))
                continue
            if isinstance(target, list):
                settings[key] = target
                continue
            target = grade_limit(key, target)
            settings[key] = round_setting(key, _interior(key, target, table[key], value(start, key))
                                    if key not in crs_values else target)
        fixed_crs &= selected
        settings.update({key: crs_values[key] for key in fixed_crs})
        free = [key for key in free if key not in fixed_crs]
        if fixed_crs:
            reference_settings = {**stage_a_settings, **{key: settings[key] for key in fixed_crs}}
            applying_0b = True
            reference_fp = run(reference_settings)
            applying_0b = False
            initial = reference_fp if settings == reference_settings else run(settings)
        else:
            initial = stage_a_fp if settings == stage_a_settings else run(settings)
        if not fixed_crs and best is not None:
            settings, initial = dict(best[1]), best[2]
        stale = 0
        current_mid = (ref_fp.tint_valid & initial_fp.tint_valid & initial.tint_valid &
                       (ref_fp.tint_confidence > 0) & (initial.tint_confidence > 0) &
                       (L_BINS >= 45) & (L_BINS <= 75))
        if not np.any(current_mid):
            warnings.append("No comparable tint bins in L45–L75 after initialization")
            stop = "no_comparable_bins"
            raise StopMatch
        if not free:
            stop = "threshold" if threshold_distance(best[2]) < threshold else "solver_finished"
        if free and now() + t_eval <= deadline:
            lo, hi, x0 = [], [], []
            for key in free:
                item = table[key]
                lower, upper = item["min"], item["max"]
                if key == "Exposure2012":
                    lower = max(lower, value(start, key) - 1)
                    upper = min(upper, value(start, key) + 1)
                current = value(settings, key)
                if key.endswith("Hue"):
                    origin = value(start, key)
                    current = (current - origin + 180) % 360 - 180
                    radius = 36 if key in edited_grade else 180
                    if key in edited_grade:
                        radius_warning(key)
                    lower, upper = -radius, radius
                elif key == "Temperature":
                    lower, upper, current = 1e6 / upper, 1e6 / lower, 1e6 / current
                elif key in edited_grade:
                    radius_warning(key)
                    radius = 0.1 * (item["max"] - item["min"])
                    lower, upper = max(lower, value(start, key) - radius), min(upper, value(start, key) + radius)
                span = upper - lower
                lo.append(max(lower, current - 0.7 * span))
                hi.append(min(upper, current + 0.7 * span))
                x0.append(current)
            lo, hi, x0 = np.asarray(lo), np.asarray(hi), np.asarray(x0)
            span = hi - lo
            def unpack(x):
                result = dict(settings)
                for key, number in zip(free, lo + x * span):
                    if key.endswith("Hue"):
                        number = (value(start, key) + number) % 360
                    elif key == "Temperature":
                        number = 1e6 / number
                    result[key] = round_setting(key, number)
                return result
            def objective(x):
                current = unpack(x)
                nonlocal probing, stale
                if probing and count >= probe_end_count:
                    probing = False
                    stale = 0
                fp = run(current)
                penalty = penalties(current)
                return np.r_[score(fp), skin_residual(fp), penalty]
            scaled = (x0 - lo) / span
            penalty = penalties(settings)
            database = dfols.EvaluationDatabase(
                [(scaled, np.r_[score(initial), skin_residual(initial), penalty])], starting_eval=0)
            for previous, fp in ((stage_a_settings, stage_a_fp),):
                fixed_keys = (set(settings) | set(previous)) - set(free)
                if any(key not in table or value(previous, key) != value(settings, key) for key in fixed_keys):
                    continue
                vector = np.array([1e6 / value(previous, key) if key == "Temperature" else
                                   (value(previous, key) - value(start, key) + 180) % 360 - 180
                                   if key.endswith("Hue") else value(previous, key) for key in free])
                point = (vector - lo) / span
                if np.all((point >= 0) & (point <= 1)) and all(
                        not np.allclose(point, database.get_x(i)) for i in range(len(database))):
                    penalty = penalties(previous)
                    database.append(point, np.r_[score(fp), skin_residual(fp), penalty])
            _, _, new_directions = database.select_starting_evals(
                0.1, xl=np.zeros(len(free)), xu=np.ones(len(free)))
            probe_end_count = count + (len(new_directions) if new_directions is not None else 0)
            maxfun = max(2, int((deadline - now()) / t_eval) + 1)
            solution = dfols.solve(objective, database, bounds=(np.zeros(len(free)), np.ones(len(free))),
                                   rhobeg=0.1, rhoend=1e-3, maxfun=maxfun, objfun_has_noise=False,
                                   scaling_within_bounds=False, do_logging=False)
            if solution.flag == -3 and now() + slowest <= deadline:
                retry = np.clip(scaled, 0.1, 0.9)
                if not np.allclose(retry, scaled):
                    probing, stale = True, 0
                    retry_settings = unpack(retry)
                    retry_fp = run(retry_settings)
                    retry_penalty = penalties(retry_settings)
                    retry_database = dfols.EvaluationDatabase(
                        [(retry, np.r_[score(retry_fp), skin_residual(retry_fp), retry_penalty])], starting_eval=0)
                    probe_end_count = count + len(free)
                    maxfun = max(2, int((deadline - now()) / slowest))
                    solution = dfols.solve(objective, retry_database,
                                           bounds=(np.zeros(len(free)), np.ones(len(free))),
                                           rhobeg=0.1, rhoend=1e-3, maxfun=maxfun,
                                           objfun_has_noise=False, scaling_within_bounds=False, do_logging=False)
            solver_status = {"flag": solution.flag, "message": solution.msg}
            stop = ("time_budget" if now() + slowest > deadline else
                    "solver_error" if solution.flag < 0 else "no_improvement" if stale >= 3 else "solver_finished")
    except StopMatch:
        pass
    if best is None:
        if initial_fp is None:
            return start, {"stop_reason": stop, "error": error_message, "evaluations": count,
                           "elapsed": now() - started, "changed": {}, "warnings": warnings,
                           "slider_count": 0, "before": None, "after": None, "bounds_hit": [],
                           "barrier_active": [], "free_parameters": free, "comparison_mask": None,
                           "penalty_parameters": free_options,
                           "bins": None, "solver_status": solver_status, "brightness_limit_hit": False,
                           "highlight_tint": None, "hints": None, "skin": None,
                           "stages": list(dict.fromkeys(evaluation_stages)),
                           "evaluation_stages": evaluation_stages,
                           **({"match_params": params} if "LRSM_MATCH_PARAMS" in os.environ else {})}
        best = (float("inf"), start, initial_fp)
    _, result, final_fp = best
    mask = (ref_fp.tint_valid & initial_fp.tint_valid & (ref_fp.tint_confidence > 0) &
            (initial_fp.tint_confidence > 0) & (not ref_fp.grayscale))
    before_residual, after_residual = score(initial_fp), score(final_fp)
    before = {"tint": float(np.linalg.norm(before_residual[:24]))}
    after = {"tint": float(np.linalg.norm(after_residual[:24]))}
    if brightness == "match":
        before["brightness"], after["brightness"] = abs(float(before_residual[24])), abs(float(after_residual[24]))
    changed = {key: {"before": value(start, key), "after": val} for key, val in result.items()
               if key in table and val != value(start, key)}
    boundaries = [key for key, number in result.items() if key in changed and not key.endswith("Hue")
                  and isinstance(number, (int, float)) and any(
                      limit != table[key]["default"] and abs(number - limit) <=
                      0.02 * (table[key]["max"] - table[key]["min"])
                      for limit in (table[key]["min"], table[key]["max"]))]
    report = {"changed": changed, "slider_count": len(changed), "before": before,
              "after": after, "evaluations": count, "elapsed": now() - started,
              "stop_reason": stop, "bounds_hit": boundaries,
              "barrier_active": [key for key in free
                                 if _barrier(key, value(result, key), table[key], value(start, key)) > 0],
              "free_parameters": free,
              "penalty_parameters": free_options,
              "error": error_message, "warnings": warnings, "comparison_mask": mask.tolist(),
              "stages": list(dict.fromkeys(evaluation_stages)), "evaluation_stages": evaluation_stages,
              "bins": {"reference_valid": ref_fp.tint_valid.tolist(), "start_valid": initial_fp.tint_valid.tolist(),
                       "end_valid": final_fp.tint_valid.tolist(),
                       "start_support": initial_fp.neutral_support.tolist(),
                       "end_support": final_fp.neutral_support.tolist(),
                       "start_confidence": initial_fp.tint_confidence.tolist(),
                       "end_confidence": final_fp.tint_confidence.tolist()},
              "solver_status": solver_status,
              "brightness_limit_hit": brightness == "match" and
              abs(value(result, "Exposure2012") - value(start, "Exposure2012")) >= 1,
              "highlight_tint": {"reference": ref_fp.tint[4].tolist(), "result": final_fp.tint[4].tolist(),
                                 "valid": bool(mask[4] and final_fp.tint_valid[4])},
              "skin": {"start_hue": initial_fp.skin_hue, "final_hue": final_fp.skin_hue},
              "hints": hints(ref_fp, final_fp)}
    if "LRSM_MATCH_PARAMS" in os.environ:
        report["match_params"] = params
    return result, report
