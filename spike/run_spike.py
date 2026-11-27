"""Interactive Lightroom SDK experiments. Run only on copies in the test catalog."""

import argparse
import json
import os
import shutil
import socket
import statistics
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import numpy as np
from PIL import Image

OUT = Path(__file__).resolve().parent / "out"
TIMEOUT = 60
RUN_ID = uuid.uuid4().hex
EXPERIMENT = None
CATALOG_PATH = None
NO_STEPS = False
WRITE_LOCK = threading.Lock()


def record_step(step, value):
    if EXPERIMENT is None:
        return
    catalog = CATALOG_PATH
    if step == 'ping':
        catalog = value.get('response', {}).get('result', {}).get('catalog_path', catalog)
    entry = {"run_id": RUN_ID, "experiment": EXPERIMENT, "step": step, "value": value,
             "catalog_path": catalog}
    with WRITE_LOCK:
        with (OUT / "results.jsonl").open("a", encoding="utf-8") as output:
            output.write(json.dumps(entry, ensure_ascii=False) + "\n")


class Bridge:
    def __init__(self, config, timeout=TIMEOUT):
        self.config, self.timeout = config, timeout
        self.request = self.response = self.reader = None

    def __enter__(self):
        for attempt in range(2):
            try:
                return self._connect_once()
            except OSError:
                self.__exit__(None, None, None)
                if attempt == 1:
                    raise

    def _connect_once(self):
        port = self.config.get("recv_port", self.config.get("receive_port"))
        started = time.monotonic()
        deadline = started + min(self.timeout, 15)
        last_error = None
        while self.request is None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ConnectionError(f"Lightroom request handshake failed: {last_error}")
            try:
                self.request = socket.create_connection(("127.0.0.1", port), min(0.5, remaining))
            except OSError as exc:
                last_error = exc
                time.sleep(min(0.1, max(0, deadline - time.monotonic())))
        while time.monotonic() < deadline:
            try:
                self.response = socket.create_connection(
                    ("127.0.0.1", self.config["send_port"]), min(0.5, deadline - time.monotonic())
                )
                self.response.settimeout(min(0.5, deadline - time.monotonic()))
                self.reader = self.response.makefile("rb")
                request_id = uuid.uuid4().hex
                payload = {
                    "id": request_id,
                    "token": self.config["token"],
                    ("cmd" if "recv_port" in self.config else "command"): "ping",
                    "args": {},
                }
                self.request.sendall((json.dumps(payload) + "\n").encode("utf-8"))
                confirmed = False
                while True:
                    line = self.reader.readline()
                    if not line:
                        raise ConnectionError("Lightroom closed the response socket")
                    reply = json.loads(line)
                    if reply.get("id") == request_id:
                        if reply.get("error"):
                            raise RuntimeError(reply["error"])
                        if confirmed or time.monotonic() - started >= 0.25:
                            self.response.settimeout(self.timeout)
                            return self
                        time.sleep(max(0, 0.25 - (time.monotonic() - started)))
                        request_id = uuid.uuid4().hex
                        payload["id"] = request_id
                        self.request.sendall((json.dumps(payload) + "\n").encode("utf-8"))
                        confirmed = True
            except (OSError, ConnectionError) as exc:
                last_error = exc
            if self.reader:
                self.reader.close()
                self.reader = None
            if self.response:
                self.response.close()
                self.response = None
            time.sleep(min(0.05, max(0, deadline - time.monotonic())))
        self.__exit__(None, None, None)
        raise ConnectionError(f"Lightroom response handshake failed: {last_error}")

    def __exit__(self, *exc):
        if self.reader:
            self.reader.close()
        if self.response:
            self.response.close()
        if self.request:
            self.request.close()
        self.reader = self.response = self.request = None

    def call(self, command, _reconnect=True, **args):
        request_start = time.monotonic()
        request_id = uuid.uuid4().hex
        field = "cmd" if "recv_port" in self.config else "command"
        payload = {"id": request_id, "token": self.config["token"], field: command, "args": args}
        self.request.settimeout(self.timeout)
        try:
            self.request.sendall(
                (json.dumps(payload, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
            )
            deadline = time.monotonic() + self.timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError()
                self.response.settimeout(remaining)
                line = self.reader.readline()
                if not line:
                    raise ConnectionError("Lightroom closed the response socket")
                reply = json.loads(line)
                if reply.get("id") == request_id:
                    record_step(command, {"args": args, "response": reply})
                    return reply
        except (socket.timeout, TimeoutError) as exc:
            elapsed = (time.monotonic() - request_start) * 1000
            record_step(command, {"args": args, "error": str(exc) or "timeout"})
            if _reconnect:
                self.__exit__(None, None, None)
                try:
                    self.__enter__()
                except OSError as reconnect_error:
                    record_step("reconnect_error", str(reconnect_error))
            timeout_error = TimeoutError("Quá 60 giây; hãy bấm OK nếu Lightroom đang mở hộp thoại.")
            timeout_error.request_elapsed_ms = elapsed
            raise timeout_error from exc


def ask(message):
    answer = input(message + " rồi nhấn Enter: ")
    record_step("human", {"prompt": message, "answer": answer})
    return answer


def result(bridge, command, **args):
    response = bridge.call(command, **args)
    if "error" in response:
        raise RuntimeError(response["error"])
    return response["result"]


def diff(first, second, prefix=""):
    if isinstance(first, dict) and isinstance(second, dict):
        out = {}
        for key in sorted(first.keys() | second.keys()):
            name = f"{prefix}.{key}" if prefix else key
            if key not in first or key not in second:
                out[name] = {
                    "before": first.get(key, "<missing>"),
                    "after": second.get(key, "<missing>"),
                }
            else:
                out.update(diff(first[key], second[key], name))
        return out
    if isinstance(first, list) and isinstance(second, list):
        out = {}
        for i in range(max(len(first), len(second))):
            name = f"{prefix}[{i}]"
            if i >= len(first) or i >= len(second):
                out[name] = {
                    "before": first[i] if i < len(first) else "<missing>",
                    "after": second[i] if i < len(second) else "<missing>",
                }
            else:
                out.update(diff(first[i], second[i], name))
        return out
    return {} if first == second else {prefix: {"before": first, "after": second}}


def summary(values):
    return {
        "samples_ms": values,
        "median_ms": statistics.median(values),
        "p95_ms": float(np.percentile(values, 95)),
    }


def lab(path):
    rgb = np.asarray(Image.open(path).convert("RGB"), dtype=np.float64) / 255
    rgb = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    xyz = rgb @ np.array(
        [
            [0.4124564, 0.2126729, 0.0193339],
            [0.3575761, 0.7151522, 0.1191920],
            [0.1804375, 0.0721750, 0.9503041],
        ]
    )
    xyz /= [0.95047, 1.0, 1.08883]
    f = np.where(xyz > (6 / 29) ** 3, np.cbrt(xyz), xyz / (3 * (6 / 29) ** 2) + 4 / 29)
    return np.stack(
        (116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])), axis=-1
    )


def render(bridge, label, size=512, directory=None, reuse=False):
    record = result(
        bridge,
        "export_preview",
        size=size,
        reuse=reuse,
        **({"directory": str(directory)} if directory else {}),
    )
    dest = OUT / f"{label}-{uuid.uuid4().hex}.jpg"
    shutil.copyfile(record["path"], dest)
    record["saved_path"] = str(dest)
    record_step("render", record)
    return record


def gradient_centre(delta, shape, axis="x"):
    if shape == "linear":
        profile = delta.mean(axis=0 if axis == "x" else 1)
        if profile.max() <= 0:
            return None
        index = int(np.argmin(np.abs(profile - profile.max() / 2)))
        position = (index + 0.5) / len(profile)
        return [position, None] if axis == "x" else [None, position]
    weight = float(delta.sum())
    if not weight:
        return None
    rows, columns = np.indices(delta.shape)
    return [
        float((columns * delta).sum() / weight / delta.shape[1]),
        float((rows * delta).sum() / weight / delta.shape[0]),
    ]


def displayed_point(point, crop, orientation):
    if crop.get("CropAngle") not in (None, 0):
        return None
    left, top = crop.get("CropLeft") or 0, crop.get("CropTop") or 0
    right = crop.get("CropRight") if crop.get("CropRight") is not None else 1
    bottom = crop.get("CropBottom") if crop.get("CropBottom") is not None else 1
    if right <= left or bottom <= top:
        return None
    x, y = (point[0] - left) / (right - left), (point[1] - top) / (bottom - top)
    transforms = {
        "AB": (x, y),
        "BA": (1 - x, y),
        "CD": (1 - x, 1 - y),
        "DC": (x, 1 - y),
        "CB": (y, x),
        "BC": (1 - y, x),
        "AD": (1 - y, 1 - x),
        "DA": (y, 1 - x),
    }
    return transforms.get(orientation)


def gradient_probe(bridge, shape, label):
    settings = result(bridge, "dump_settings")
    photo = result(bridge, "get_selected_photo")
    crop = {
        key: settings.get(key) for key in ["CropLeft", "CropTop", "CropRight", "CropBottom", "CropAngle"]
    }
    before = render(bridge, "d1-before-" + label, 1024)
    raw = result(bridge, "masks_read").get("corrections") or []
    if not isinstance(raw, list):
        raise ValueError("MaskGroupBasedCorrections không phải mảng; không ghi geometry")
    if shape == "radial":
        component = {
            "What": "Mask/CircularGradient",
            "Left": 0.15,
            "Right": 0.35,
            "Top": 0.15,
            "Bottom": 0.35,
            "Angle": 0,
            "Feather": 50,
            "Midpoint": 50,
            "Roundness": 0,
            "Flipped": False,
            "Version": 2,
            "MaskValue": 1,
            "MaskBlendMode": 0,
        }
    else:
        component = {
            "What": "Mask/Gradient",
            "FullX": 0.15,
            "FullY": 0.25,
            "ZeroX": 0.35,
            "ZeroY": 0.25,
            "MaskValue": 1,
            "MaskBlendMode": 0,
        }
    # Fields every real Lightroom mask entry carries (seen in the D3 dump).
    component.update({
        "MaskID": str(uuid.uuid4()).upper(),
        "MaskSyncID": uuid.uuid4().hex.upper(),
        "MaskName": "Spike " + shape,
        "MaskActive": True,
        "MaskInverted": False,
    })
    correction = {
        "What": "Correction",
        "CorrectionID": str(uuid.uuid4()).upper(),
        "CorrectionSyncID": uuid.uuid4().hex.upper(),
        "CorrectionName": "Spike gradient",
        "CorrectionActive": True,
        "CorrectionAmount": 1,
        "LocalExposure2012": 0.5,
        "CorrectionMasks": [component],
    }
    write = result(bridge, "masks_write_raw", corrections=raw + [correction])
    after = render(bridge, "d1-after-" + label, 1024)
    delta = np.abs(lab(after["saved_path"])[..., 0] - lab(before["saved_path"])[..., 0])
    orientation = photo.get("orientation")
    expected = displayed_point((0.25, 0.25), crop, orientation)
    axis = "y" if orientation in ("CB", "BC", "AD", "DA") else "x"
    centre = gradient_centre(delta, shape, axis=axis)
    error = None
    if centre and expected:
        error = [
            None if value is None else abs(value - expected[index]) * 100
            for index, value in enumerate(centre)
        ]
    return {
        "before": before,
        "after": after,
        "write": write,
        "centre_estimate": centre,
        "expected_centre": expected,
        "crop": crop,
        "orientation": photo.get("orientation"),
        "error_percent_of_edge": error,
    }


KEYS = [
    "Exposure2012",
    "Contrast2012",
    "Highlights2012",
    "Shadows2012",
    "Whites2012",
    "Blacks2012",
    "Clarity2012",
    "Texture",
    "Dehaze",
    "Vibrance",
    "Saturation",
    "HueAdjustmentRed",
    "HueAdjustmentOrange",
    "HueAdjustmentYellow",
    "HueAdjustmentGreen",
    "HueAdjustmentAqua",
    "HueAdjustmentBlue",
    "HueAdjustmentPurple",
    "HueAdjustmentMagenta",
    "SaturationAdjustmentRed",
    "SaturationAdjustmentOrange",
    "SaturationAdjustmentYellow",
    "SaturationAdjustmentGreen",
    "SaturationAdjustmentAqua",
    "SaturationAdjustmentBlue",
]

# The range/default candidates come from the SDK research, not measurements.
KEY_CANDIDATES = {
    key: {
        "min": -5 if key == "Exposure2012" else -100,
        "max": 5 if key == "Exposure2012" else 100,
        "default": 0,
    }
    for key in KEYS
}

COLORS = ["Red", "Orange", "Yellow", "Green", "Aqua", "Blue", "Purple", "Magenta"]
D9_KEYS = list(
    dict.fromkeys(
        KEYS
        + [
            "Temperature",
            "Tint",
            "WhiteBalance",
            "IncrementalTemperature",
            "IncrementalTint",
            "SplitToningShadowHue",
            "SplitToningShadowSaturation",
            "SplitToningHighlightHue",
            "SplitToningHighlightSaturation",
            "SplitToningBalance",
            "ColorGradeMidtoneHue",
            "ColorGradeMidtoneSat",
            "ColorGradeGlobalHue",
            "ColorGradeGlobalSat",
            "ColorGradeGlobalLum",
            "ColorGradeShadowLum",
            "ColorGradeMidtoneLum",
            "ColorGradeHighlightLum",
            "ColorGradeBlending",
            "ToneCurveName2012",
        ]
        + ["LuminanceAdjustment" + color for color in COLORS]
        + ["SaturationAdjustment" + color for color in COLORS]
    )
)


def controller_name(key):
    return {"IncrementalTemperature": "Temperature", "IncrementalTint": "Tint"}.get(
        key, key.removesuffix("2012")
    )


def observe_step(bridge, key, original, white_balance=None, raw=False):
    requested = [1.23, 1.24, 1.25, 1.26, 1.37, 2.37, 3.37]
    if key == "Temperature":
        requested = [5500.23, 5500.24, 5500.37, 5501.37, 5502.37]
    observed = []
    try:
        for value in requested:
            settings = {key: value}
            if key in ("Temperature", "Tint") and raw:
                settings["WhiteBalance"] = "Custom"
            applied = result(
                bridge, "apply_settings", settings=settings, observe_rounding=True, observe_key=key
            )
            observed.append(applied["settings"].get(key) if applied.get("changed") else None)
        numeric = sorted(set(value for value in observed if isinstance(value, (int, float))))
        differences = [
            round(second - first, 8) for first, second in zip(numeric, numeric[1:]) if second > first
        ]
        return {
            "requested": requested,
            "observed": observed,
            "step": min(differences) if differences else None,
        }
    finally:
        try:
            if original != "absent":
                result(bridge, "apply_settings", settings={key: original}, observe_rounding=True)
        finally:
            if key in ("Temperature", "Tint") and white_balance is not None:
                result(
                    bridge,
                    "apply_settings",
                    settings={"WhiteBalance": white_balance},
                    observe_rounding=True,
                )


def experiment(bridge, name):
    data = {"experiment": name, "ping": result(bridge, "ping")}
    if name == "guard":
        ask("Chọn ảnh hoặc để catalog trống")
        try:
            before = result(bridge, "dump_settings")
        except RuntimeError:
            before = None
        target = (before.get("Exposure2012", 0) if before else 0) + 0.37
        reply = bridge.call("apply_settings", settings={"Exposure2012": target})
        after = result(bridge, "dump_settings") if before is not None else None
        data.update(reply=reply, diff=diff(before, after) if before is not None else None)
    elif name == "d10":
        payload = "x" * 100000
        start = time.monotonic()
        echo = result(bridge, "ping", echo=payload)
        data.update(
            roundtrip_ms=(time.monotonic() - start) * 1000, line_intact=echo.get("echo") == payload
        )
        ask("Chọn RAW online để thử hai client đồng thời với export 1024")
        first = {}
        started = threading.Event()

        def slow_request():
            started.set()
            try:
                first["reply"] = bridge.call("export_preview", size=1024)
            except Exception as exc:
                first["error"] = str(exc)
            record_step("d10_first_client", first)

        worker = threading.Thread(target=slow_request, daemon=True)
        worker.start()
        started.wait()
        time.sleep(0.1)
        running_on_connect = worker.is_alive()
        try:
            with Bridge(bridge.config) as second:
                second_result = second.call("ping")
        except Exception as exc:
            second_result = {"error": str(exc)}
        record_step("d10_second_client", second_result)
        worker.join(TIMEOUT + 1)
        data["concurrent"] = {
            "first": first,
            "second": second_result,
            "first_pending_on_connect": running_on_connect,
            "first_still_pending": worker.is_alive(),
        }
        record_step("d10_concurrent", data["concurrent"])
        if worker.is_alive():
            raise TimeoutError("Client đầu vẫn chưa trả lời sau timeout")
        bridge.__exit__(None, None, None)
        reconnects = []
        for index in range(3):
            try:
                child = subprocess.run(
                    [sys.executable, __file__, "--reconnect-child"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=TIMEOUT + 5,
                )
                outcome = {"exit_code": child.returncode, "stdout": child.stdout, "stderr": child.stderr}
            except Exception as exc:
                outcome = {"error": str(exc)}
            reconnects.append(outcome)
            record_step("d10_reconnect", {"attempt": index + 1, "outcome": outcome})
        data["reconnects"] = reconnects
        # Reopen the original client for the offline-export checks.
        bridge.__enter__()
        data["ping_after_reconnects"] = bridge.call("ping")
        ask("Chọn ảnh online để thử đường dẫn tiếng Việt")
        try:
            data["unicode_online"] = render(
                bridge, "d10-online", directory=Path(os.environ["TEMP"]) / "lr-style-mcp" / "Ảnh thử"
            )
        except Exception as exc:
            data["unicode_online"] = {"error": str(exc)}
        for label in ["Ảnh Smart Preview offline", "Ảnh offline không có Smart Preview"]:
            ask("Chọn " + label)
            try:
                data[label] = render(
                    bridge, "d10", directory=Path(os.environ["TEMP"]) / "lr-style-mcp" / "Ảnh thử"
                )
            except Exception as exc:
                data[label] = {"error": str(exc)}
    elif name == "d9":
        data["samples"] = []
        data["absent_at_default"] = {}
        process_versions = set()
        dumps = {}
        for label in [
            "RAW mặc định",
            "RAW đã chỉnh",
            "JPEG mặc định",
            "JPEG đã chỉnh",
            "RAW Process Version cũ",
        ]:
            ask("Chọn ảnh " + label)
            one = result(bridge, "dump_settings")
            two = result(bridge, "dump_settings")
            photo = result(bridge, "get_selected_photo")
            dumps[label] = one
            if one.get("ProcessVersion") is not None:
                process_versions.add(str(one["ProcessVersion"]))
            data["samples"].append(
                {
                    "label": label,
                    "settings": one,
                    "oscillation": diff(one, two),
                    "photo": photo,
                    "find": result(bridge, "find_by_uuid", uuid=photo["uuid"]),
                }
            )
        for format_name, default_label, edited_label in (("RAW", 0, 1), ("JPEG", 2, 3)):
            default = data["samples"][default_label]["settings"]
            edited = data["samples"][edited_label]["settings"]
            data["absent_at_default"][format_name] = {
                key: "absent" for key in edited.keys() - default.keys()
            }
            ask("Chọn lại ảnh " + format_name + " mặc định trong Develop để đọc các key vắng")
            result(bridge, "switch_module", module="develop")
            values = {}
            for key in data["absent_at_default"][format_name]:
                controller_key = controller_name(key)
                try:
                    values[key] = result(bridge, "get_value", key=controller_key).get("value")
                except Exception as exc:
                    values[key] = {"error": str(exc)}
            data["absent_at_default"][format_name] = values
            record_step("d9_missing_defaults", {"format": format_name, "values": values})
        data["steps"] = {}
        data["keys_json"] = {}
        # --no-steps reruns only the samples; step probing takes 10-20 min and does not depend on them.
        for format_name, default_index in () if NO_STEPS else (("RAW", 0), ("JPEG", 2)):
            ask("Chọn ảnh bản sao " + format_name + " để đo step")
            result(bridge, "switch_module", module="develop")
            before = result(bridge, "dump_settings")
            default = data["samples"][default_index]["settings"]
            for key in D9_KEYS:
                if key in ("WhiteBalance", "ToneCurveName2012"):
                    continue
                if format_name == "RAW" and key.startswith("Incremental"):
                    continue
                if format_name == "JPEG" and key in ("Temperature", "Tint"):
                    continue
                controller_key = controller_name(key)
                try:
                    bounds = result(bridge, "get_range", key=controller_key)
                except Exception as exc:
                    bounds = {"error": str(exc)}
                try:
                    probe = observe_step(
                        bridge,
                        key,
                        before.get(key, "absent"),
                        before.get("WhiteBalance") if format_name == "RAW" else None,
                        raw=format_name == "RAW",
                    )
                except Exception as exc:
                    probe = {"error": str(exc)}
                candidate = {
                    "min": bounds.get("min"),
                    "max": bounds.get("max"),
                    "step": probe.get("step"),
                    "default": default.get(key, "absent"),
                }
                data["steps"][format_name + ":" + key] = probe
                data["keys_json"][format_name + ":" + key] = candidate
                record_step(
                    "d9_key",
                    {
                        "key": key,
                        "format": format_name,
                        "probe": probe,
                        "candidate": candidate,
                        "range": bounds,
                    },
                )
            for key in ("WhiteBalance", "ToneCurveName2012"):
                data["keys_json"][format_name + ":" + key] = {
                    "min": None,
                    "max": None,
                    "step": None,
                    "default": default.get(key, "absent"),
                }
            for key in (
                "ToneCurvePV2012",
                "ToneCurvePV2012Red",
                "ToneCurvePV2012Green",
                "ToneCurvePV2012Blue",
            ):
                data["keys_json"][format_name + ":" + key] = {
                    "min": None,
                    "max": None,
                    "step": None,
                    "default": default.get(key, "absent"),
                }
            if "ToneCurvePV2012" in before:
                try:
                    data[format_name + "_curve_without_name"] = result(
                        bridge,
                        "apply_settings",
                        settings={"ToneCurvePV2012": [0, 20, 255, 255]},
                        observe_rounding=True,
                        observe_key="ToneCurvePV2012",
                    )
                finally:
                    result(
                        bridge,
                        "apply_settings",
                        settings={"ToneCurvePV2012": before["ToneCurvePV2012"]},
                        observe_rounding=True,
                    )
        data["process_versions"] = sorted(process_versions)
        record_step(
            "d9_keys_json",
            {
                "keys": data["keys_json"],
                "absent_at_default": data["absent_at_default"],
                "process_versions": data["process_versions"],
            },
        )
    elif name == "d2":
        ask("Chọn RAW 24 MP, bật GPU và tắt tự ghi XMP")
        data["xmp"] = ask("Xác nhận trạng thái Automatically write changes into XMP")
        data["timings"] = {}
        base = result(bridge, "dump_settings")
        for module in ["library", "develop"]:
            result(bridge, "switch_module", module=module)
            ask("Đặt " + module + " ở chế độ Loupe")
            for size in [512, 1024]:
                data["timings"][f"{module}_{size}"] = summary(
                    [render(bridge, "d2", size)["ms"] for _ in range(20)]
                )
                record_step(
                    "d2_summary",
                    {"module": module, "size": size, "timing": data["timings"][f"{module}_{size}"]},
                )
        for count in [12, 25]:
            settings = {key: base.get(key, KEY_CANDIDATES[key]["default"]) for key in KEYS[:count]}
            samples = []
            for index in range(20):
                if count == 25:
                    result(bridge, "switch_module", module="library")
                settings["Exposure2012"] = 0.1 if index % 2 == 0 else 0.2
                start = time.monotonic()
                result(bridge, "apply_settings", settings=settings)
                if count == 25:
                    result(bridge, "switch_module", module="develop")
                samples.append((time.monotonic() - start) * 1000)
                record_step("d2_apply", {"key_count": count, "ms": samples[-1]})
            data[f"apply_{count}"] = summary(samples)
            data[f"apply_{count}_keys"] = list(settings)
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server" / "src"))
        from lr_style_mcp.fingerprint import analyze

        data["t_eval"] = {}
        for module in ("library", "develop"):
            result(bridge, "switch_module", module=module)
            samples = []
            for index in range(20):
                start = time.monotonic()
                result(bridge, "apply_settings", settings={"Exposure2012": 0.2 if index % 2 else 0.1})
                preview = render(bridge, "d2-eval")
                analyze(np.asarray(Image.open(preview["saved_path"]).convert("RGB"), dtype=float) / 255)
                samples.append((time.monotonic() - start) * 1000)
                record_step("d2_t_eval", {"module": module, "ms": samples[-1]})
            data["t_eval"][module] = summary(samples)
        data["session_reuse"] = {}
        for reuse in [False, True]:
            samples = [render(bridge, "d2-reuse", 512, reuse=reuse)["ms"] for _ in range(20)]
            data["session_reuse"][str(reuse)] = summary(samples)
            record_step("d2_reuse_summary", {"reuse": reuse, "timing": summary(samples)})
    elif name == "d8":
        ask("Chọn một ảnh RAW bản sao")
        data["renders"] = []
        result(bridge, "apply_settings", settings={"Exposure2012": 0})
        baseline = render(bridge, "d8-baseline")
        previous_l = float(lab(baseline["saved_path"])[..., 0].mean())
        previous_exposure = 0
        data["fresh_count"] = 0
        for index in range(20):
            exposure = 2 if index % 2 == 0 else 0
            applied = result(bridge, "apply_settings", settings={"Exposure2012": exposure})
            record = render(bridge, "d8")
            record.update(
                exposure=exposure,
                mean_L=float(lab(record["saved_path"])[..., 0].mean()),
                readback=applied,
            )
            data["renders"].append(record)
            expected_direction = exposure - previous_exposure
            moved = (record["mean_L"] - previous_l) * expected_direction > 0
            record["fresh"] = moved
            if index % 2 == 1:
                data["fresh_count"] += int(data["renders"][-2]["fresh"] and moved)
            previous_l = record["mean_L"]
            previous_exposure = exposure
            record_step("d8_measurement", record)
    elif name == "d7":
        ask("Chọn một ảnh và giữ nguyên thông số")
        data["pairs"] = []
        for _ in range(10):
            first = render(bridge, "d7")
            second = render(bridge, "d7")
            delta = np.abs(lab(first["saved_path"]) - lab(second["saved_path"]))
            data["pairs"].append(
                {
                    "renders": [first, second],
                    "mean_abs_Lab": delta.mean(axis=(0, 1)).tolist(),
                    "p99_abs_Lab": np.percentile(delta, 99, axis=(0, 1)).tolist(),
                }
            )
            record_step("d7_pair", data["pairs"][-1])
    elif name == "d5":
        ask("Chọn ảnh bản sao trong Develop và ghi số bước History ban đầu")
        base = result(bridge, "dump_settings")
        settings = {}
        for key in KEYS[:12]:
            value = base.get(key, 0)
            delta = 0.1 if key == "Exposure2012" else 1
            maximum = 5 if key == "Exposure2012" else 100
            settings[key] = value - delta if value + delta > maximum else value + delta
        data["apply"] = result(bridge, "apply_settings", settings=settings)
        data["history_apply"] = ask("Ghi số bước History tăng sau applyDevelopSettings")
        values = {
            "Exposure": 0.1,
            "Contrast": 1,
            "Highlights": 1,
            "Shadows": 1,
            "Whites": 1,
            "Blacks": 1,
            "Clarity": 1,
            "Texture": 1,
            "Dehaze": 1,
            "Vibrance": 1,
            "Saturation": 1,
            "Tint": 1,
        }
        for group in [False, True]:
            if group:
                values = {
                    key: value + (0.1 if key == "Exposure" else 1) for key, value in values.items()
                }
            data[str(group)] = result(
                bridge, "controller_values", values=values, group=group, delta=True
            )
            data["history_" + str(group)] = ask("Ghi số bước History tăng")
    elif name == "d3":
        ask("Chọn ảnh có Sky mask và Radial Gradient")
        baseline = result(bridge, "dump_settings")
        snap = result(bridge, "snapshot_create")
        data["snapshot"] = snap
        data["baseline"] = baseline
        record_step("d3_snapshot", {"snapshot": snap, "baseline": baseline})
        for module in ["library", "develop"]:
            result(bridge, "switch_module", module=module)
            ask("Thay đổi nhiều thông số và mask trong " + module)
            result(bridge, "snapshot_apply", snapshot_id=snap["snapshot_id"])
            data[module + "_diff"] = diff(baseline, result(bridge, "dump_settings"))
            record_step("d3_diff", {"module": module, "diff": data[module + "_diff"]})
            data[module + "_observation"] = ask(
                "Ghi mask AI có hiện lại và có yêu cầu Update AI settings không"
            )
        data["restart_instruction"] = "Sau khi khởi động lại LR chạy d3 --resume SNAPSHOT_ID."
    elif name == "d6":
        ask("Chọn RAW có trời")
        data["created"] = []
        for subtype in ["subject", "sky", "background"]:
            for _ in range(2):
                try:
                    created = result(bridge, "mask_create_ai", subtype=subtype)
                except Exception as exc:
                    data["created"].append({"subtype": subtype, "error": str(exc)})
                    continue
                data["created"].append({"subtype": subtype, "result": created})
                if created.get("added") and created["added"].get("ID") is not None:
                    try:
                        result(
                            bridge,
                            "mask_set_local",
                            id=created["added"]["ID"],
                            values={"local_Exposure": 1, "local_Temperature": 10},
                        )
                    except Exception as exc:
                        data["created"][-1]["local_error"] = str(exc)
                data["created"][-1]["observation"] = ask(
                    "Quan sát panel, ghi giá trị local và khả năng đặt tên mask"
                )
        ids_before = [mask.get("ID") for mask in result(bridge, "masks_list")["masks"]]
        photo = result(bridge, "get_selected_photo")
        record_step("d6_ids", {"uuid": photo["uuid"], "ids": ids_before})
        result(bridge, "switch_module", module="library")
        result(bridge, "switch_module", module="develop")
        ids_after = [mask.get("ID") for mask in result(bridge, "masks_list")["masks"]]
        data["id_persistence"] = {
            "before": ids_before,
            "after": ids_after,
            "same": set(ids_before) == set(ids_after),
        }
        ask("Chọn ảnh trong nhà không có trời")
        start = time.monotonic()
        try:
            data["no_sky"] = bridge.call("mask_create_ai", subtype="sky")
        except Exception as exc:
            data["no_sky"] = {"error": str(exc), "elapsed_ms": getattr(exc, "request_elapsed_ms", None)}
        if data["no_sky"].get("elapsed_ms") is None:
            data["no_sky"]["elapsed_ms"] = (time.monotonic() - start) * 1000
        record_step("d6_no_sky", data["no_sky"])
    elif name == "d1":
        ask("Chọn ảnh có AI mask")
        original = result(bridge, "masks_read")
        data["original"] = original
        try:
            data["direct"] = result(bridge, "masks_write_raw", direct=True)
            direct = result(bridge, "masks_read")
            data["direct_diff"] = diff(original, direct)
        except Exception as exc:
            data["direct_error"] = str(exc)
        try:
            data["json_roundtrip"] = result(
                bridge,
                "masks_write_raw",
                corrections=json.loads(json.dumps(original["corrections"], ensure_ascii=False)),
            )
            data["json_diff"] = diff(original, result(bridge, "masks_read"))
        except Exception as exc:
            data["json_error"] = str(exc)
        data["visual"] = ask(
            "Quan sát AI mask sau mỗi lần ghi; ghi có render đúng và có hộp thoại không"
        )
        try:
            data["radial_tool"] = result(bridge, "mask_create_ai", kind="radialGradient")
        except Exception as exc:
            data["radial_tool"] = {"error": str(exc)}
        data["tool_observation"] = ask("Ghi radial tool có được thêm mà không kéo chuột không")
        data["gradients"] = []
        for label in ["ảnh thường", "ảnh đã crop", "ảnh dọc"]:
            for shape in ["radial", "linear"]:
                ask("Chọn bản sao " + label + " để thử " + shape + "; dùng ảnh phẳng nếu có")
                try:
                    data["gradients"].append(
                        {"photo": label, "shape": shape, "result": gradient_probe(bridge, shape, label)}
                    )
                except Exception as exc:
                    data["gradients"].append({"photo": label, "shape": shape, "error": str(exc)})
                record_step("d1_gradient", data["gradients"][-1])
    return data


def main():
    global EXPERIMENT, NO_STEPS, CATALOG_PATH
    if sys.argv[1:] in (["--reconnect-child"], ["--verify-reconnect-child"]):
        config_path = Path(os.environ["APPDATA"]) / "lr-style-mcp" / "bridge.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))
        client = Bridge(config).__enter__()
        print(json.dumps(client.call("ping")), flush=True)  # ASCII-safe: child stdout may be cp1252
        if sys.argv[1:] == ["--verify-reconnect-child"]:
            while True:
                time.sleep(1)
        os._exit(0)
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "experiment",
        choices=["guard", "d10", "d9", "d2", "d8", "d7", "d5", "d3", "d6", "d1", "verify-plugin",
                 "r1", "r2", "r3", "r4"],
    )
    parser.add_argument("--no-steps", action="store_true", help="d9: skip step probing")
    parser.add_argument("--resume", nargs="?", const="latest", help="D3 snapshot ID or D6 latest IDs")
    parser.add_argument("--only", action="append", help="verify-plugin: chỉ chạy check có chứa chuỗi này")
    parser.add_argument("--refs", help="thư mục JPEG mẫu cho R2–R4")
    parser.add_argument("--guard", action="store_true", help="R2: thử catalog ngoài allowlist")
    parser.add_argument("--kill", action="store_true", help="R3: để lại selection nhằm thử khôi phục")
    parser.add_argument("--click", action="store_true", help="R3: bấm ảnh khác khi đang chọn ảnh mẫu")
    args = parser.parse_args()
    if args.experiment in ('r2', 'r4') or (args.experiment == 'r3' and not args.resume):
        if not args.refs:
            parser.error('cần --refs cho phép thử này')
    if args.guard and args.experiment != 'r2':
        parser.error('--guard chỉ dùng với r2')
    if (args.kill or args.click) and (args.experiment != 'r3' or args.kill and args.click or args.resume):
        parser.error('--kill và --click chỉ dùng riêng lẻ với r3')
    OUT.mkdir(parents=True, exist_ok=True)
    if args.experiment == "verify-plugin":
        from verify_plugin import verify_plugin

        return verify_plugin(args.only)
    if args.only:
        parser.error("--only chỉ dùng với verify-plugin")
    EXPERIMENT = args.experiment
    CATALOG_PATH = None
    NO_STEPS = args.no_steps
    config = json.loads(
        (Path(os.environ["APPDATA"]) / "lr-style-mcp" / "bridge.json").read_text(encoding="utf-8")
    )
    record = {"experiment": args.experiment}
    try:
        with Bridge(config, timeout=600 if args.experiment in ('r1', 'r4') else TIMEOUT) as bridge:
            if args.experiment in ('r1', 'r2', 'r3', 'r4'):
                sys.modules.setdefault('run_spike', sys.modules[__name__])
                import ref_spike
                record = ref_spike.run(bridge, args, OUT)
            elif args.experiment == "d3" and args.resume:
                ask("Chọn lại ảnh D3 sau khi khởi động lại Lightroom")
                records = [
                    json.loads(line)
                    for line in (OUT / "results.jsonl").read_text(encoding="utf-8").splitlines()
                ]
                prior = next(
                    (
                        record
                        for record in reversed(records)
                        if record.get("step") == "d3_snapshot"
                        and record.get("value", {}).get("snapshot", {}).get("snapshot_id") == args.resume
                    ),
                    None,
                )
                if prior is None:
                    raise ValueError("Không tìm thấy snapshot ID trong results.jsonl: " + args.resume)
                ping = result(bridge, "ping")
                result(bridge, "snapshot_apply", snapshot_id=args.resume)
                record = {
                    "experiment": "d3_resume",
                    "ping": ping,
                    "snapshot_id": args.resume,
                    "diff": diff(prior["value"]["baseline"], result(bridge, "dump_settings")),
                    "observation": ask("Ghi trạng thái mask AI và thông báo Update AI settings"),
                }
            elif args.experiment == "d6" and args.resume:
                ask("Chọn lại ảnh D6 sau khi khởi động lại Lightroom")
                photo = result(bridge, "get_selected_photo")
                records = [
                    json.loads(line)
                    for line in (OUT / "results.jsonl").read_text(encoding="utf-8").splitlines()
                ]
                prior = next(
                    (
                        item["value"]
                        for item in reversed(records)
                        if item.get("step") == "d6_ids"
                        and item.get("value", {}).get("uuid") == photo["uuid"]
                    ),
                    None,
                )
                if prior is None:
                    raise ValueError("Không tìm thấy ID mask đã lưu cho ảnh này")
                after = [mask.get("ID") for mask in result(bridge, "masks_list")["masks"]]
                record = {
                    "experiment": "d6_resume",
                    "before": prior["ids"],
                    "after": after,
                    "same": set(prior["ids"]) == set(after),
                }
                record_step("d6_resume", record)
            else:
                record = experiment(bridge, args.experiment)
    except Exception as exc:
        record["error"] = str(exc)
        if CATALOG_PATH is not None:
            record['catalog_path'] = CATALOG_PATH
    print(json.dumps(record, ensure_ascii=False, indent=2))
    with (OUT / "results.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    if args.experiment in ('r1', 'r2', 'r3', 'r4') and record.get('error'):
        return 1


def test_handshake_retries_entire_connection(monkeypatch):
    attempts = []
    bridge = Bridge({"recv_port": 1, "send_port": 2, "token": "test"})

    def connect_once():
        attempts.append(1)
        if len(attempts) == 1:
            raise ConnectionError("first handshake failed")
        return bridge

    monkeypatch.setattr(bridge, "_connect_once", connect_once)
    assert bridge.__enter__() is bridge and len(attempts) == 2


def test_handshake_retries_refused_request_socket(monkeypatch):
    sent = []
    attempts = []

    class FakeRequest:
        def sendall(self, payload):
            sent.append(json.loads(payload))

        def close(self):
            pass

    class FakeResponse:
        def settimeout(self, timeout):
            pass

        def makefile(self, mode):
            return self

        def readline(self):
            return (json.dumps({'id': sent[-1]['id'], 'ok': True, 'result': {}}) + '\n').encode()

        def close(self):
            pass

    def connect(address, timeout):
        if address[1] == 1:
            attempts.append(1)
            if len(attempts) < 3:
                raise ConnectionRefusedError('not listening yet')
            return FakeRequest()
        return FakeResponse()

    monkeypatch.setattr(socket, 'create_connection', connect)
    monkeypatch.setattr(time, 'sleep', lambda seconds: None)
    with Bridge({'recv_port': 1, 'send_port': 2, 'token': 'test'}, timeout=1):
        assert len(attempts) == 3 and sent


def test_verify_only_cli_is_repeatable(monkeypatch, tmp_path):
    import verify_plugin

    observed = []
    monkeypatch.setattr(sys, "argv", ["run_spike.py", "verify-plugin", "--only", "29 key", "--only", "offline"])
    monkeypatch.setattr(verify_plugin, "verify_plugin", lambda only: observed.extend(only) or 0)
    monkeypatch.setattr(sys.modules[__name__], "OUT", tmp_path)
    assert main() == 0
    assert observed == ["29 key", "offline"]


if __name__ == "__main__":
    sys.exit(main() or 0)
