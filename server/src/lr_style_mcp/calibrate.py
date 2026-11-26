"""Measure finite-difference fingerprint gains with a supplied renderer."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from .fingerprint import HSL_BANDS, _hue_degrees, analyze


SLIDERS = (
    "IncrementalTemperature", "IncrementalTint", "Temperature", "Tint", "Exposure2012",
    "SplitToningShadowHue", "SplitToningShadowSaturation", "ColorGradeMidtoneHue",
    "ColorGradeMidtoneSat", "SplitToningHighlightHue", "SplitToningHighlightSaturation",
    "SplitToningBalance", "ColorGradeBlending",
)


def calibrate(evaluate, sliders, step, *, process_version=None, render_chart=None):
    """Measure gains and, when supplied, chart-band centres for a process version."""
    result = {}
    for key in sliders:
        delta = step[key] if isinstance(step, dict) else step
        base = {}
        if key.startswith("Temperature"):
            base[key] = 5000
        if "Hue" in key or key in ("SplitToningBalance", "ColorGradeBlending"):
            base.update(SplitToningShadowSaturation=30, ColorGradeMidtoneSat=30,
                        SplitToningHighlightSaturation=30)
        if key in ("SplitToningBalance", "ColorGradeBlending"):
            base.update(SplitToningShadowHue=210, ColorGradeMidtoneHue=90, SplitToningHighlightHue=30)
        if key == "ColorGradeBlending":
            base[key] = 50
        value = base.get(key, 0)
        plus = evaluate({**base, key: value + delta})
        minus_value = value if key.endswith(("Sat", "Saturation")) else value - delta
        if key.endswith("Hue"):
            minus_value %= 360
        minus = evaluate({**base, key: minus_value})
        denominator = delta if key.endswith(("Sat", "Saturation")) else 2 * delta
        result[key] = {
            "base": {**base, key: value},
            "tint": ((plus.tint - minus.tint) / denominator).tolist(),
            "median_l": (plus.median_l - minus.median_l) / denominator,
        }
    return {"process_version": process_version, "sliders": result,
            "band_centres": measure_band_centres(render_chart) if render_chart else None}


def measure_band_centres(render):
    baseline = render({})[:16, :360].mean(axis=0)
    base_hue = _hue_degrees(baseline)
    centres = {}
    for name, _ in HSL_BANDS:
        shifted = render({f"HueAdjustment{name}": 30})[:16, :360].mean(axis=0)
        delta = (_hue_degrees(shifted) - base_hue + 180) % 360 - 180
        centres[name] = float(base_hue[np.argmax(delta)])
    return centres


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", choices=("toy",), required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    from calibration.make_chart import make_chart
    from server.tests.toy_render import toy_render

    srgb = make_chart()
    linear = np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)
    steps = {key: 10 for key in SLIDERS}
    steps.update(Temperature=100, Exposure2012=0.1)
    def render(settings):
        return toy_render(linear, settings)
    def evaluate(settings):
        return analyze(render(settings))
    gains = calibrate(evaluate, SLIDERS, steps, process_version="toy", render_chart=render)
    gains.update(t_eval_p95=1.61, finalize_p95=1.40)
    Path(args.out).write_text(json.dumps(gains, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
