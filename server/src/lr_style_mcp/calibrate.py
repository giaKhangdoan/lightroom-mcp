"""Measure finite-difference fingerprint gains with a supplied renderer."""
from __future__ import annotations

import argparse
import asyncio
from datetime import date
import json
from pathlib import Path
import sys
import tempfile
import threading
import uuid

import numpy as np

from .fingerprint import HSL_BANDS, _hue_degrees, analyze
from .bridge import Bridge, BridgeError
from .imaging import load_image
from .refs import is_reference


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
        valid = plus.tint_valid & minus.tint_valid
        # A bin without neutral support has no trustworthy tint; its gain is unknown, not a number.
        tint = np.where(valid[:, None], (plus.tint - minus.tint) / denominator, 0.0)
        result[key] = {
            "base": {**base, key: value},
            "tint": tint.tolist(),
            "tint_valid": valid.tolist(),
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



GRADE = SLIDERS[5:]
STEPS = {key: 10 for key in SLIDERS}
STEPS.update(Temperature=100, Exposure2012=0.1)
TRANSFER = ("SplitToningShadowHue", "SplitToningShadowSaturation", "ColorGradeMidtoneSat",
            "SplitToningBalance")


def _noise(render):
    pairs = []
    for index in range(10):
        print(f"  Nhiễu: cặp {index + 1}/10", flush=True)
        a, b = analyze(render()), analyze(render())
        pairs.append(np.r_[(a.tint - b.tint).ravel(), a.median_l - b.median_l])
    values = np.asarray(pairs)
    # Pair differences contain noise from two independent renders.
    sigma = np.sqrt(np.mean(values ** 2, axis=0) / 2)
    return {"pairs": 10, "tint": sigma[:12].reshape(6, 2).tolist(), "median_l": float(sigma[12])}


def _verify_restore(original, restored, table):
    for key, expected in original.items():
        if key not in restored:
            raise RuntimeError(f"Khôi phục thiếu trường {key}")
        actual = restored[key]
        if key in table and isinstance(expected, (int, float)) and not isinstance(expected, bool):
            if not isinstance(actual, (int, float)) or abs(actual - expected) > table[key]["step"] / 2 + 1e-9:
                raise RuntimeError(f"Khôi phục sai {key}: {expected} -> {actual}")
        elif actual != expected:
            raise RuntimeError(f"Khôi phục sai {key}")


def _compare(chart, photo):
    valid = np.asarray(chart.get("tint_valid", [True] * 6)) & np.asarray(photo.get("tint_valid", [True] * 6))
    if np.count_nonzero(valid) < 3:
        # Too few neutral bins to compare is no evidence the chart gain is wrong: keep it, flag it.
        return {"gain": photo, "valid_bins": valid.tolist(), "absolute_difference": None,
                "relative_difference": None, "in_session": False, "verified": False,
                "reason": "Không đủ bin trung tính tin cậy để so sánh; giữ hệ số chart (chưa kiểm chứng)"}
    a, b = np.asarray(chart["tint"])[valid], np.asarray(photo["tint"])[valid]
    difference = float(np.linalg.norm(a - b))
    scale = float(np.linalg.norm(a))
    failed = difference > 0.02 + 1e-12 and difference > 0.3 * scale + 1e-12
    return {"gain": photo, "valid_bins": valid.tolist(), "absolute_difference": difference,
            "relative_difference": difference / scale if scale else None,
            "in_session": failed,
            "reason": "Lệch quá 30% và sàn 0,02" if failed else "Trong ngưỡng"}


async def calibrate_lr(bridge, prompt=None):
    prompt = prompt or input
    loop = asyncio.get_running_loop()
    with tempfile.TemporaryDirectory(prefix="lrsm-calibration-") as directory:
        async def select_photo(label, raw, chart=None):
            while True:
                await asyncio.to_thread(prompt, f"Chọn {label}, nhấn D, rồi nhấn Enter tại đây: ")
                try:
                    photo = await bridge.call("get_selected_photo")
                    valid = photo["is_raw"] == raw and not is_reference(photo.get("path"))
                    if chart is None:
                        valid = valid and photo["file_name"].lower() == "chart.tif"
                    if chart:
                        valid = (valid and photo["photo_id"] != chart["photo_id"] and
                                 photo["process_version"] == chart["process_version"] and
                                 (raw or Path(photo["file_name"]).suffix.lower() in (".jpg", ".jpeg")))
                    if valid:
                        return photo
                    print("Ảnh không đúng loại, trùng chart hoặc khác Process Version; hãy chọn lại.", flush=True)
                except BridgeError as exc:
                    if exc.code not in ("NO_PHOTO", "MULTIPLE_PHOTOS"):
                        raise
                    print(f"Không chọn được ảnh: {exc.message} {exc.hint}", flush=True)

        async def run_photo(photo, label, raw, sliders, noise=False):
            photo_id = photo["photo_id"]
            original = await bridge.call("get_settings", photo_id=photo_id)
            snapshot_name = f"Style Match calibration {uuid.uuid4().hex}"
            snapshot = await bridge.call("snapshot_create", photo_id=photo_id, name=snapshot_name)
            table = bridge.keys["keys"]
            family = ("Temperature", "Tint") if raw else ("IncrementalTemperature", "IncrementalTint")
            reset = {key: original[key] for key in (*family, *GRADE) if key in original}
            if label != "chart":
                reset.update({key: 0 for key in GRADE})
            stopped = threading.Event()

            async def restore():
                failures = 0
                while True:
                    try:
                        await bridge.call("snapshot_restore", photo_id=photo_id, snapshot_id=snapshot["snapshot_id"])
                        restored = await bridge.call("get_settings", photo_id=photo_id)
                        _verify_restore(original, restored, table)
                        return
                    except (BridgeError, RuntimeError) as exc:
                        failures += 1
                        print(f"CHƯA khôi phục {photo['file_name']}. Chọn đúng ảnh này, bấm D, "
                              "rồi nhấn Enter để thử lại.", flush=True)
                        print(f"Chi tiết: {exc} {getattr(exc, 'hint', '')}", flush=True)
                        if failures >= 3:
                            print("Trong panel Snapshots, chọn 'Style Match calibration …' để tự khôi phục. "
                                  f"Tên bắt đầu bằng '{snapshot_name}', ID {snapshot['snapshot_id']}; "
                                  "Lightroom thêm thời gian và UUID vào cuối tên.", flush=True)
                        await asyncio.to_thread(prompt, "Nhấn Enter để thử khôi phục lại: ")

            async def wait_stopped(task):
                cancelled = False
                while not task.done():
                    try:
                        await asyncio.shield(task)
                    except asyncio.CancelledError:
                        if not cancelled:
                            print("Đang dừng, chờ khôi phục…", flush=True)
                        cancelled = True
                        stopped.set()
                    except Exception:
                        if not cancelled:
                            raise
                if cancelled:
                    try:
                        task.result()
                    except BaseException:
                        pass
                    raise asyncio.CancelledError
                return task.result()

            async def render(settings=None):
                if stopped.is_set():
                    raise asyncio.CancelledError
                if settings is not None:
                    result = await bridge.set_settings(photo_id, {**reset, **settings})
                    if result.get("failed") or result.get("clamped"):
                        raise RuntimeError(f"Không đặt được slider: {result}")
                if stopped.is_set():
                    raise asyncio.CancelledError
                result = await bridge.call("render_preview", photo_id=photo_id, long_edge=512, out_dir=directory)
                path = Path(result["path"])
                try:
                    return load_image(path).rgb
                finally:
                    path.unlink(missing_ok=True)

            def sync_render(settings=None):
                if stopped.is_set():
                    raise RuntimeError("Đã dừng phép đo")
                return asyncio.run_coroutine_threadsafe(render(settings), loop).result()

            def measure():
                def evaluate(settings):
                    print(f"  Đo {', '.join(settings)}", flush=True)
                    fp = analyze(sync_render(settings))
                    # Strong grading can push edge bins off neutral; the matcher relies on L45–L75.
                    if label == "chart" and np.count_nonzero(fp.tint_valid[2:5]) < 2:
                        raise RuntimeError("Chart thiếu bin trung tính tin cậy ở L45–L75; kiểm tra ảnh và Develop")
                    return fp
                gains = calibrate(evaluate, sliders, STEPS, process_version=photo["process_version"])
                gains.pop("band_centres", None)
                measured_noise = _noise(lambda: sync_render()) if noise else None
                return gains, measured_noise
            primary = None
            try:
                await restore()  # Preflight: the snapshot must be restorable before the first probe.
                task = asyncio.create_task(asyncio.to_thread(measure))
                return photo, *await wait_stopped(task)
            except BaseException as exc:
                primary = exc
                raise
            finally:
                cleanup = asyncio.create_task(restore())
                try:
                    await wait_stopped(cleanup)
                    print(f"Đã khôi phục và kiểm tra {label}.", flush=True)
                except BaseException as exc:
                    if primary is None:
                        raise
                    primary.add_note(f"Khôi phục chưa hoàn tất: {exc}")
                    print(f"Khôi phục chưa hoàn tất: {exc}", flush=True)

        photo = await select_photo("ảnh chart", False)
        print("Đang đo chart; không thao tác Lightroom.", flush=True)
        chart_photo, chart, chart_noise = await run_photo(photo, "chart", False,
            ("IncrementalTemperature", "IncrementalTint", *GRADE), True)
        for key, gain in chart["sliders"].items():
            if sum(gain["tint_valid"][2:5]) < 3:
                gain.update(in_session=True, reason="Chart thiếu bin trung tính ở L45–L75 cho slider này")
        transfer, noises = {}, {"chart": chart_noise}
        sections = {"non_raw": {key: dict(gain) for key, gain in chart["sliders"].items()}}
        for kind, raw, label in (("raw", True, "01_raw_troi"), ("non_raw", False, "02_jpeg")):
            photo = await select_photo(label, raw, chart_photo)
            family = ("Temperature", "Tint") if raw else ("IncrementalTemperature", "IncrementalTint")
            photo, measured, noise = await run_photo(photo, label, raw, (*family, *TRANSFER), raw)
            if noise:
                noises[kind] = noise
            comparisons = {}
            for key in TRANSFER + (() if raw else family):
                comparisons[key] = _compare(chart["sliders"][key], measured["sliders"][key])
                if comparisons[key]["in_session"]:
                    chart["sliders"][key]["in_session"] = True
                    chart["sliders"][key]["reason"] = f"Chuyển giao {label}: {comparisons[key]['reason']}"
            if raw:
                sections["raw"] = {**chart["sliders"], **{key: measured["sliders"][key] for key in family}}
                for key in family:
                    comparisons[key] = {"gain": measured["sliders"][key], "in_session": True,
                                        "reason": "Chart không RAW; cần probe WB trong phiên"}
                    sections["raw"][key].update(in_session=True, reason=comparisons[key]["reason"])
            transfer[kind] = {"photo": photo["file_name"], "sliders": comparisons}
        differences = []
        for key in TRANSFER:
            comparison = _compare(transfer["raw"]["sliders"][key]["gain"],
                                  transfer["non_raw"]["sliders"][key]["gain"])
            if comparison["in_session"] and comparison["absolute_difference"] is not None:
                differences.append(key)
        if len(differences) >= 2:
            for kind in ("raw", "non_raw"):
                for key in TRANSFER:
                    sections[kind][key] = dict(transfer[kind]["sliders"][key]["gain"])
        # Propagate failures discovered on either photo to both tables.
        for section in sections.values():
            for key, gain in chart["sliders"].items():
                if gain.get("in_session") and key in section:
                    section[key].update(in_session=True, reason=gain["reason"])
        return {"process_version": chart["process_version"], "date": date.today().isoformat(),
                "sliders": chart["sliders"], **sections, "noise": noises, "transfer": transfer,
                "systematic_raw_non_raw": differences if len(differences) >= 2 else [],
                "t_eval_p95": 1.61, "finalize_p95": 1.40}


def compare_files(first, second):
    try:
        files = [json.loads(Path(path).read_text(encoding="utf-8")) for path in (first, second)]
        if not files[0].get("process_version") or files[0].get("process_version") != files[1].get("process_version"):
            raise ValueError("Process Version không khớp")
        tables = [(data.get("raw", {}), data.get("non_raw", {})) for data in files]
        passed = True
        for index, section in enumerate(("raw", "non_raw")):
            left, right = tables[0][index], tables[1][index]
            required = set(GRADE) | set(("Temperature", "Tint") if section == "raw" else
                                        ("IncrementalTemperature", "IncrementalTint"))
            if not required <= left.keys() or not required <= right.keys():
                raise ValueError(f"thiếu bảng {section}")
            for key in sorted(set(left) | set(right)):
                if key not in left or key not in right:
                    ok = False
                else:
                    a = np.r_[np.asarray(left[key]["tint"]).ravel(), left[key]["median_l"]]
                    b = np.r_[np.asarray(right[key]["tint"]).ravel(), right[key]["median_l"]]
                    ok = bool(a.shape == b.shape and np.isfinite(a).all() and np.isfinite(b).all() and
                              np.linalg.norm(a - b) <= max(0.02, 0.1 * np.linalg.norm(a)))
                print(f"{section} / {key}: {'PASS' if ok else 'FAIL'}", flush=True)
                passed &= ok
        return passed
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(f"Không thể so sánh file calibration: {exc}") from exc


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", choices=("toy", "lr"))
    parser.add_argument("--out")
    parser.add_argument("--compare", nargs=2, metavar=("A", "B"))
    args = parser.parse_args()
    if args.compare and (args.backend or args.out):
        parser.error("--compare không dùng cùng --backend hoặc --out")
    if not args.compare and not args.backend:
        parser.error("cần --backend hoặc --compare")
    if args.backend == "toy" and not args.out:
        parser.error("--backend toy cần --out")
    try:
        if args.compare:
            return 0 if compare_files(*args.compare) else 1
        if args.backend == "lr":
            async def run():
                bridge = Bridge()
                try:
                    return await calibrate_lr(bridge)
                finally:
                    await bridge.close()
            gains = asyncio.run(run())
        else:
            from calibration.make_chart import make_chart
            from server.tests.toy_render import toy_render
            srgb = make_chart()
            linear = np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)
            def render(settings):
                return toy_render(linear, settings)
            gains = calibrate(lambda settings: analyze(render(settings)), SLIDERS, STEPS,
                              process_version="toy", render_chart=render)
            gains.update(t_eval_p95=1.61, finalize_p95=1.40)
        out = args.out or "calibration/gains-pv6.json"
        Path(out).write_text(json.dumps(gains, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        print(f"Đã lưu {out}", flush=True)
        return 0
    except (BridgeError, RuntimeError, OSError) as exc:
        print(f"Lỗi: {exc}", file=sys.stderr)
        if getattr(exc, "hint", ""):
            print(f"Hướng dẫn: {exc.hint}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
