from __future__ import annotations

import io

import numpy as np
import pytest
from PIL import Image, ImageCms

from lr_style_mcp import ReferenceImageError, analyze_image, load_image, read_crs_xmp, srgb_to_lab
from lr_style_mcp.imaging import LOW_CONFIDENCE_WARNING


def test_invalid_reference_paths_have_stable_error_codes(tmp_path, monkeypatch):
    with pytest.raises(ReferenceImageError) as missing:
        load_image(tmp_path / "missing.jpg")
    assert missing.value.code == "REF_NOT_FOUND"
    with pytest.raises(ReferenceImageError) as directory:
        load_image(tmp_path)
    assert directory.value.code == "REF_IS_DIRECTORY"
    invalid = tmp_path / "notes.txt"
    invalid.write_text("not an image", encoding="utf-8")
    with pytest.raises(ReferenceImageError) as not_image:
        load_image(invalid)
    assert not_image.value.code == "REF_NOT_IMAGE"
    path = tmp_path / "oversized.png"
    Image.new("RGB", (50, 50)).save(path)
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 100)
    with pytest.raises(ReferenceImageError) as bomb:
        load_image(path)
    assert bomb.value.code == "REF_NOT_IMAGE"


def test_png_alpha_is_dropped_and_large_images_are_downscaled(tmp_path):
    pixels = np.zeros((400, 800, 4), dtype=np.uint8)
    pixels[..., :3] = (45, 120, 200)
    pixels[..., 3] = np.arange(800, dtype=np.uint8)[None, :]
    path = tmp_path / "alpha.png"
    Image.fromarray(pixels, "RGBA").save(path)
    loaded = load_image(path)
    assert loaded.rgb.shape == (256, 512, 3)
    assert not loaded.grayscale and loaded.warnings == ()
    assert np.allclose(loaded.rgb[100, 100], np.array([45, 120, 200]) / 255, atol=0.01)


def test_cmyk_and_non_srgb_icc_images_convert_to_srgb(tmp_path):
    cmyk_path = tmp_path / "cmyk.jpg"
    Image.new("CMYK", (32, 24), (0, 255, 255, 0)).save(cmyk_path, quality=100)
    cmyk = load_image(cmyk_path)
    assert cmyk.rgb[12, 16, 0] > 0.9
    assert np.all(cmyk.rgb[12, 16, 1:] < 0.1)
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("LAB")).tobytes()
    path = tmp_path / "profiled.tiff"
    Image.new("LAB", (20, 20), (180, 128, 128)).save(path, icc_profile=profile)
    loaded = load_image(path)
    with Image.open(path) as image:
        expected = ImageCms.profileToProfile(image, ImageCms.ImageCmsProfile(io.BytesIO(profile)), ImageCms.createProfile("sRGB"), outputMode="RGB")
    assert np.allclose(loaded.rgb[0, 0], np.asarray(expected)[0, 0] / 255, atol=1 / 255)
    assert not np.allclose(loaded.rgb[0, 0], np.array([180, 128, 128]) / 255, atol=0.02)


def test_icc_conversion_failure_falls_back_with_warning(tmp_path):
    path = tmp_path / "bad-icc.png"
    Image.new("RGB", (24, 24), (70, 120, 190)).save(path, icc_profile=b"not a profile")
    loaded = load_image(path)
    assert np.allclose(loaded.rgb[0, 0], np.array([70, 120, 190]) / 255, atol=1 / 255)
    assert any("ICC_CONVERSION_FAILED" in warning for warning in loaded.warnings)


def test_grayscale_and_small_image_flag_warning(tmp_path):
    path = tmp_path / "gray.png"
    Image.fromarray(np.full((80, 100), 127, dtype=np.uint8), "L").save(path)
    gray = load_image(path)
    assert gray.grayscale and gray.rgb.shape == (80, 100, 3)
    assert LOW_CONFIDENCE_WARNING in gray.warnings
    assert analyze_image(path).grayscale
    pixels = np.full((80, 100, 3), 127, dtype=np.uint8)
    pixels[0, 0] = (255, 0, 0)
    Image.fromarray(pixels, "RGB").save(path)
    assert load_image(path).grayscale
    Image.new("RGB", (120, 100), (170, 100, 60)).save(path)
    color = load_image(path)
    assert not color.grayscale and LOW_CONFIDENCE_WARNING in color.warnings


def test_high_depth_grayscale_is_scaled(tmp_path):
    values = np.array([[0, 32768, 65535]], dtype=np.uint16)
    for mode, name, pixels in (("I;16", "gray.png", values), ("I", "gray.tiff", values.astype(np.int32)), ("F", "float.tiff", np.array([[0.0, 0.5, 1.0]], dtype=np.float32))):
        path = tmp_path / name
        Image.fromarray(pixels).save(path)
        image = load_image(path)
        assert image.grayscale
        assert np.allclose(image.rgb[0, :, 0], [0, 0.5, 1], atol=1 / 255)


def test_float_out_of_range_is_clipped_with_warning(tmp_path):
    path = tmp_path / "float.tiff"
    Image.fromarray(np.array([[-0.25, 0.5, 2.0]], dtype=np.float32)).save(path)
    image = load_image(path)
    assert np.allclose(image.rgb[0, :, 0], [0, 0.5, 1], atol=1 / 255)
    assert any("FLOAT_RANGE_CLIPPED" in warning for warning in image.warnings)


def test_palette_icc_profile_is_converted_as_rgb(tmp_path):
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    image = Image.new("P", (16, 16))
    image.putpalette([70, 120, 190] + [0] * 765)
    path = tmp_path / "palette.png"
    image.save(path, icc_profile=profile)
    result = load_image(path)
    assert np.allclose(result.rgb[0, 0], [70 / 255, 120 / 255, 190 / 255], atol=1 / 255)
    assert not any("ICC_CONVERSION_FAILED" in warning for warning in result.warnings)


def test_exif_orientation_is_applied(tmp_path):
    path = tmp_path / "oriented.jpg"
    image = Image.new("RGB", (40, 20), (100, 140, 180))
    exif = Image.Exif()
    exif[274] = 6
    image.save(path, exif=exif)
    assert load_image(path).rgb.shape[:2] == (40, 20)


def test_unicode_path_with_spaces_and_vietnamese_characters(tmp_path):
    directory = tmp_path / "Ảnh mẫu"
    directory.mkdir()
    path = directory / "nắng vàng.jpg"
    Image.new("RGB", (48, 32), (180, 145, 90)).save(path)
    loaded = load_image(path)
    assert loaded.rgb.shape == (32, 48, 3) and not loaded.grayscale


def test_read_crs_xmp_from_jpeg_and_empty_when_absent(tmp_path):
    buffer = io.BytesIO()
    Image.new("RGB", (24, 24), (120, 100, 80)).save(buffer, format="JPEG")
    data = buffer.getvalue()
    xml = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/" xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
           b'xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/"><rdf:RDF>'
           b'<rdf:Description crs:Exposure2012="0.50" crs:Contrast2012="12" crs:Temperature="5600" '
           b'crs:Tint="4" crs:Vibrance="18" crs:Saturation="-3" crs:HueAdjustmentBlue="-9">'
           b'<crs:Look crs:Name="nested"><crs:SomeKey>bad</crs:SomeKey></crs:Look>'
           b'<crs:Parameters crs:Name="nested"><crs:OtherKey>bad</crs:OtherKey></crs:Parameters>'
           b'</rdf:Description></rdf:RDF></x:xmpmeta>')
    payload = b"http://ns.adobe.com/xap/1.0/\x00" + xml
    segment = b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload
    with_xmp, without_xmp = tmp_path / "with.jpg", tmp_path / "without.jpg"
    with_xmp.write_bytes(data[:2] + segment + data[2:])
    without_xmp.write_bytes(data)
    settings = read_crs_xmp(with_xmp)
    assert len(settings) >= 5
    assert settings["crs:Exposure2012"] == "0.50" and settings["crs:HueAdjustmentBlue"] == "-9"
    assert not {"crs:Name", "crs:SomeKey", "crs:OtherKey"} & settings.keys()
    assert read_crs_xmp(without_xmp) == {}


def test_srgb_to_lab_uses_d65_reference_values():
    lab = srgb_to_lab(np.array([[1.0, 1.0, 1.0], [0.0, 0.0, 0.0], [1.0, 0.0, 0.0]]))
    assert np.allclose(lab[0], (100, 0, 0), atol=0.01)
    assert np.allclose(lab[1], (0, 0, 0), atol=0.01)
    assert np.allclose(lab[2], (53.24, 80.09, 67.20), atol=0.2)


def test_composite_color_and_quality_loop(tmp_path, monkeypatch):
    import numpy as np
    from PIL import Image
    from lr_style_mcp.imaging import compose_side_by_side, load_image
    from io import BytesIO

    rng = np.random.default_rng(2026)
    noise = Image.fromarray(rng.integers(0, 256, (384, 512, 3), dtype=np.uint8))
    large = tmp_path / 'large.png'
    noise.resize((4000, 3000), Image.Resampling.NEAREST).save(large)
    current = tmp_path / 'current.png'
    noise.save(current)
    attempts = []
    save = Image.Image.save

    def tracked(image, fp, format=None, **kwargs):
        result = save(image, fp, format=format, **kwargs)
        if format == 'JPEG':
            attempts.append(fp.tell())
        return result

    monkeypatch.setattr(Image.Image, 'save', tracked)
    result = compose_side_by_side(large, current)
    assert attempts[0] > 200_000 and len(attempts) > 1
    assert len(result) <= 200_000 and max(Image.open(BytesIO(result)).size) <= 1024
    gray = tmp_path / 'gray16.png'
    Image.fromarray(np.full((300, 300), 32768, dtype=np.uint16)).save(gray)
    converted = load_image(gray).rgb[0, 0, 0]
    composite = Image.open(BytesIO(compose_side_by_side(gray, gray)))
    assert abs(np.asarray(composite)[50, 50, 0] / 255 - converted) < 0.02
