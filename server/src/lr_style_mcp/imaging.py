from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms, ImageOps, UnidentifiedImageError


LOW_CONFIDENCE_WARNING = "LOW_CONFIDENCE: image long edge is below 256 pixels"
_CRS_ATTRIBUTE = re.compile(rb'crs:([A-Za-z_][\w.-]*)\s*=\s*([\"\'])(.*?)\2', re.DOTALL)
_CRS_ELEMENT = re.compile(rb"<crs:([A-Za-z_][\w.-]*)\b[^>]*>(.*?)</crs:\1\s*>", re.DOTALL)
_CRS_NESTED = re.compile(rb"<crs:(Look|Parameters)\b[^>]*>.*?</crs:\1\s*>", re.DOTALL)


@dataclass(frozen=True)
class ImageData:
    rgb: np.ndarray
    grayscale: bool
    warnings: tuple[str, ...]
    source_size: tuple[int, int]


class ReferenceImageError(ValueError):
    def __init__(self, code: str, path: str | Path):
        self.code = code
        self.path = str(path)
        super().__init__(f"{code}: {self.path}")


def _as_srgb(image: Image.Image) -> tuple[Image.Image, bool]:
    profile = image.info.get("icc_profile")
    source = image.convert("RGBA" if image.mode == "PA" else "RGB") if image.mode in ("P", "PA") else image
    if profile:
        try:
            src_profile = ImageCms.ImageCmsProfile(io.BytesIO(profile))
            dst_profile = ImageCms.createProfile("sRGB")
            return ImageCms.profileToProfile(source, src_profile, dst_profile, outputMode="RGB"), False
        except (ImageCms.PyCMSError, OSError):
            return source.convert("RGB"), True
    return source.convert("RGB"), False


def open_srgb(path: str | Path):
    image_path = Path(path)
    if not image_path.exists():
        raise ReferenceImageError("REF_NOT_FOUND", path)
    if image_path.is_dir():
        raise ReferenceImageError("REF_IS_DIRECTORY", path)

    icc_warning = False
    float_warning = False
    try:
        with Image.open(image_path) as opened:
            source_size = opened.size
            was_gray = opened.mode in ("1", "L", "I", "I;16", "I;16B", "I;16L", "F")
            transposed = ImageOps.exif_transpose(opened)
            if transposed.mode in ("I", "I;16", "I;16B", "I;16L", "F"):
                gray = np.asarray(transposed, dtype=np.float32)
                maximum = float(np.max(gray)) if gray.size else 0.0
                divisor = 1.0 if transposed.mode == "F" else 65535.0
                float_warning = transposed.mode == "F" and (maximum > 1 or bool(np.any(gray < 0)))
                gray8 = Image.fromarray(np.rint(np.clip(gray / divisor, 0, 1) * 255).astype(np.uint8), "L")
                if transposed.info.get("icc_profile"):
                    gray8.info["icc_profile"] = transposed.info["icc_profile"]
                rgb_image, icc_warning = _as_srgb(gray8)
            else:
                rgb_image, icc_warning = _as_srgb(transposed)
            return rgb_image, source_size, was_gray, icc_warning, float_warning
    except (UnidentifiedImageError, OSError, ValueError, ImageCms.PyCMSError,
            Image.DecompressionBombError, MemoryError) as exc:
        raise ReferenceImageError("REF_NOT_IMAGE", path) from exc


def load_image(path: str | Path, max_edge: int | None = 512) -> ImageData:
    rgb_image, source_size, was_gray, icc_warning, float_warning = open_srgb(path)
    try:
        width, height = rgb_image.size
        long_edge = max(width, height)
        if max_edge and long_edge > max_edge:
            scale = max_edge / long_edge
            new_size = (max(1, round(width * scale)), max(1, round(height * scale)))
            rgb_image = rgb_image.resize(new_size, Image.Resampling.LANCZOS)
        rgb = np.asarray(rgb_image, dtype=np.float32) / 255.0
    except (OSError, ValueError, MemoryError) as exc:
        raise ReferenceImageError("REF_NOT_IMAGE", path) from exc

    lab = srgb_to_lab(rgb)
    grayscale = was_gray or is_grayscale(lab)
    warnings = []
    if max(source_size) < 256:
        warnings.append(LOW_CONFIDENCE_WARNING)
    if icc_warning:
        warnings.append("ICC_CONVERSION_FAILED: used Pillow RGB conversion")
    if float_warning:
        warnings.append("FLOAT_RANGE_CLIPPED: grayscale values clipped to [0,1]")
    return ImageData(rgb=rgb, grayscale=grayscale, warnings=tuple(warnings), source_size=source_size)


def is_grayscale(lab: np.ndarray) -> bool:
    return float(np.percentile(np.hypot(lab[..., 1], lab[..., 2]), 99)) < 2


def srgb_to_lab(srgb: np.ndarray) -> np.ndarray:
    rgb = np.asarray(srgb, dtype=np.float32)
    linear = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    xyz = linear @ np.array(
        [[0.4124564, 0.3575761, 0.1804375],
         [0.2126729, 0.7151522, 0.0721750],
         [0.0193339, 0.1191920, 0.9503041]],
        dtype=np.float32,
    ).T
    xyz /= np.array([0.95047, 1.0, 1.08883], dtype=np.float32)
    f = np.where(xyz > 0.0088564517, np.cbrt(xyz), 7.787037 * xyz + np.float32(16 / 116))
    x, y, z = f[..., 0], f[..., 1], f[..., 2]
    return np.stack((116 * y - 16, 500 * (x - y), 200 * (y - z)), axis=-1)



def _lab_to_srgb_unclipped(lab: np.ndarray) -> np.ndarray:
    lab = np.asarray(lab, dtype=np.float32)
    fy = (lab[..., 0] + 16) / 116
    f = np.stack((fy + lab[..., 1] / 500, fy, fy - lab[..., 2] / 200), axis=-1)
    xyz = np.where(f ** 3 > 0.0088564517, f ** 3, (f - 16 / 116) / 7.787037)
    xyz *= np.array([0.95047, 1.0, 1.08883], dtype=np.float32)
    linear = xyz @ np.array([[3.2404542, -1.5371385, -0.4985314],
                             [-0.9692660, 1.8760108, 0.0415560],
                             [0.0556434, -0.2040259, 1.0572252]], dtype=np.float32).T
    return np.where(linear <= 0.0031308, linear * 12.92,
                    1.055 * np.maximum(linear, 0) ** (1 / 2.4) - 0.055)


def lab_to_srgb(lab: np.ndarray) -> np.ndarray:
    return np.clip(_lab_to_srgb_unclipped(lab), 0, 1)


def delta_e2000(lab1, lab2, chroma_only=False):
    l1, a1, b1 = np.moveaxis(np.asarray(lab1, dtype=float), -1, 0)
    l2, a2, b2 = np.moveaxis(np.asarray(lab2, dtype=float), -1, 0)
    if chroma_only:
        l2 = l1
    c1, c2 = np.hypot(a1, b1), np.hypot(a2, b2)
    cb = (c1 + c2) / 2
    g = 0.5 * (1 - np.sqrt(cb**7 / (cb**7 + 25**7)))
    ap1, ap2 = (1 + g) * a1, (1 + g) * a2
    cp1, cp2 = np.hypot(ap1, b1), np.hypot(ap2, b2)
    h1, h2 = np.degrees(np.arctan2(b1, ap1)) % 360, np.degrees(np.arctan2(b2, ap2)) % 360
    dh = h2 - h1
    dh = np.where(cp1 * cp2 == 0, 0, np.where(dh > 180, dh - 360, np.where(dh < -180, dh + 360, dh)))
    dl, dc = l2 - l1, cp2 - cp1
    d_h = 2 * np.sqrt(cp1 * cp2) * np.sin(np.radians(dh / 2))
    lb, cb = (l1 + l2) / 2, (cp1 + cp2) / 2
    hb = np.where(cp1 * cp2 == 0, h1 + h2,
                  np.where(abs(h1 - h2) <= 180, (h1 + h2) / 2,
                           np.where(h1 + h2 < 360, (h1 + h2 + 360) / 2, (h1 + h2 - 360) / 2)))
    t = (1 - 0.17 * np.cos(np.radians(hb - 30)) + 0.24 * np.cos(np.radians(2 * hb)) +
         0.32 * np.cos(np.radians(3 * hb + 6)) - 0.20 * np.cos(np.radians(4 * hb - 63)))
    sl = 1 + 0.015 * (lb - 50)**2 / np.sqrt(20 + (lb - 50)**2)
    sc, sh = 1 + 0.045 * cb, 1 + 0.015 * cb * t
    rt = -2 * np.sqrt(cb**7 / (cb**7 + 25**7)) * np.sin(np.radians(60 * np.exp(-((hb - 275) / 25)**2)))
    x, y, z = dl / sl, dc / sc, d_h / sh
    return np.sqrt(x*x + y*y + z*z + rt*y*z)



def read_crs_xmp(path: str | Path) -> dict[str, str | list[float]]:
    result: dict[str, str | list[float]] = {}
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return result
    raw = _CRS_NESTED.sub(b"", raw)
    for match in _CRS_ATTRIBUTE.finditer(raw):
        name = match.group(1).decode("ascii")
        if name not in {"Look", "Parameters"}:
            result.setdefault("crs:" + name, match.group(3).decode("utf-8", "replace"))
    for match in _CRS_ELEMENT.finditer(raw):
        name = match.group(1).decode("ascii")
        if name not in {"Look", "Parameters"}:
            raw_value = match.group(2).decode("utf-8", "replace").strip()
            if name.startswith("ToneCurvePV2012"):
                parts = re.findall(r"<(?:\w+:)?li\b[^>]*>([^<]+)</(?:\w+:)?li\s*>", raw_value)
                if parts:
                    try:
                        result.setdefault("crs:" + name, [float(part) for part in
                                          " ".join(parts).replace(",", " ").split()])
                    except ValueError:
                        pass
                    continue
            result.setdefault("crs:" + name, raw_value)
    return result


def compose_side_by_side(reference, current):
    """Return a JPEG of two images at equal height and at most 1024 pixels long."""
    from io import BytesIO

    pictures = [Image.fromarray(np.rint(load_image(path).rgb * 255).astype(np.uint8), 'RGB')
                for path in (reference, current)]
    height = min(p.height for p in pictures)
    width = sum(p.width * height / p.height for p in pictures)
    scale = min(1, 1024 / max(width, height))
    height = max(1, int(height * scale))
    pictures = [p.resize((max(1, int(p.width * height / p.height)), height), Image.Resampling.LANCZOS)
                for p in pictures]
    canvas = Image.new('RGB', (sum(p.width for p in pictures), height))
    x = 0
    for picture in pictures:
        canvas.paste(picture, (x, 0))
        x += picture.width
    while True:
        for quality in (80, 70, 60, 50, 40, 30):
            output = BytesIO()
            canvas.save(output, format='JPEG', quality=quality, optimize=True)
            if output.tell() <= 200_000:
                return output.getvalue()
        canvas.thumbnail((max(1, int(canvas.width * .8)), max(1, int(canvas.height * .8))),
                         Image.Resampling.LANCZOS)

def compose_panels(arrays, strips=None, inset=None):
    """Compose equally high image panels with palette strips as a 4:4:4 JPEG."""
    from io import BytesIO
    from PIL import ImageDraw

    pictures = [Image.fromarray(np.uint8(np.rint(np.clip(a, 0, 1) * 255)), 'RGB') for a in arrays]
    height = min(p.height for p in pictures)
    width = sum(p.width * height / p.height for p in pictures) + 8 * (len(pictures) - 1)
    scale = min(1, (1024 - 8 * (len(pictures) - 1)) / max(1, width - 8 * (len(pictures) - 1)),
                1024 / (height + (24 if strips else 0)))
    height = max(1, int(height * scale))
    pictures = [p.resize((max(1, round(p.width * height / p.height)), height), Image.Resampling.LANCZOS)
                for p in pictures]
    strip_height = round(24 * scale) if strips else 0
    canvas = Image.new('RGB', (sum(p.width for p in pictures) + 8 * (len(pictures) - 1),
                               height + strip_height), (128, 128, 128))
    draw = ImageDraw.Draw(canvas)
    x = 0
    for i, picture in enumerate(pictures):
        canvas.paste(picture, (x, 0))
        if strips and strips[i]:
            left = x
            total = sum(row['area_pct'] for row in strips[i])
            for row in strips[i]:
                right = left + picture.width * row['area_pct'] / total
                rgb = lab_to_srgb(np.asarray(row['lab']))
                draw.rectangle((round(left), height, round(right), height + strip_height),
                               fill=tuple(np.uint8(np.rint(rgb * 255))))
                left = right
        x += picture.width + 8
    if inset:
        size = min(120, pictures[0].width, height)
        if size >= 16:
            ox, oy = 0, 0
            draw.rectangle((ox, oy, ox + size, oy + size), fill=(245, 245, 245), outline=(80, 80, 80))
            centre, radius = size / 2, size * .45
            envelope = inset['gamut']
            max_c = max(100, max(envelope), *(np.hypot(*point) for point in inset.get('points', [])))
            points = [(ox + centre + radius * c / max_c * np.cos(np.radians(i * 15)),
                       oy + centre - radius * c / max_c * np.sin(np.radians(i * 15)))
                      for i, c in enumerate(envelope)]
            draw.polygon(points, outline=(50, 50, 50))
            for row in inset.get('points', []):
                a, b = row
                px, py = ox + centre + radius * a / max_c, oy + centre - radius * b / max_c
                if ox <= px <= ox + size and oy <= py <= oy + size:
                    draw.ellipse((px-2, py-2, px+2, py+2), fill=(220, 40, 40))
    canvas.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
    while True:
        for quality in (80, 70):
            output = BytesIO()
            canvas.save(output, format='JPEG', quality=quality, subsampling=0, optimize=True)
            if output.tell() <= 200_000:
                return output.getvalue()
        canvas.thumbnail((max(1, int(canvas.width * .8)), max(1, int(canvas.height * .8))),
                         Image.Resampling.LANCZOS)
