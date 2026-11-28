import os
import time
from pathlib import Path

import numpy as np
import pytest

from lr_style_mcp.imaging import lab_to_srgb, load_image, srgb_to_lab
from lr_style_mcp.style import (gamut, measure, out_of_gamut, palette, region_alpha,
                                region_weights, zone_weights)


def test_weights_and_palette():
    light = np.arange(10000).reshape(100, 100)
    assert np.allclose(zone_weights(light), zone_weights(light * 2 + 30))
    masks = region_weights({'subject': np.full((100, 100), .4), 'sky': np.full((100, 100), .3)}, (100, 100))
    assert np.allclose(sum(masks.values()), 1)
    assert list(region_weights(None, (100, 100))) == ['all']
    rgb = np.zeros((100, 120, 3), dtype=np.float32)
    rgb[:, :40] = [1, 0, 0]
    rgb[:, 40:80] = [0, 1, 0]
    rgb[:, 80:] = [0, 0, 1]
    lab = srgb_to_lab(rgb)
    regions = region_weights(None, rgb.shape[:2])
    first = palette(lab, rgb, regions)
    assert first == palette(lab, rgb, regions)
    assert len(first) == 3


def test_gamut_and_outliers():
    reference = np.full((120, 120, 3), [.2, .35, .7], dtype=np.float32)
    current = reference.copy()
    current[20:80, 20:80] = [1, 0, 0]
    regions = region_weights({'subject': np.ones((120, 120))}, (120, 120))
    envelope = gamut(srgb_to_lab(reference))
    assert sum(v == 6 for v in envelope) >= 20
    rows = out_of_gamut(srgb_to_lab(current), current, regions, envelope)
    assert any(row['band'] == 'Red' and row['region'] == 'subject' and row['skin_overlap_pct'] == 0
               for row in rows)
    current[20:80, 20:80] = [.75, .48, .35]
    rows = out_of_gamut(srgb_to_lab(current), current, regions, envelope)
    assert any(row['skin_overlap_pct'] > 90 for row in rows)
    gray = np.full((120, 120, 3), .5, dtype=np.float32)
    result = measure(gray)
    assert result['grayscale'] and np.allclose(result['gamut'], 6)
    assert result['low_confidence']
    assert not result['zones']['all']['zones']['shadow']['valid']
    screenshot = gray.copy()
    screenshot[30:35, 20:100] = .1
    assert measure(screenshot)['zones']['all']['zones']['shadow']['valid'] is False


def test_region_alpha_fills_dark_pixels():
    base_lab = np.zeros((100, 100, 3), dtype=np.float32)
    base_lab[..., 0] = 60
    base_lab[:5, :, 0] = 1
    alpha = np.ones((100, 100), dtype=np.float32)
    alpha[:, :20] = 0
    alpha[:, 20:40] = .5
    masked = base_lab.copy()
    masked[..., 0] -= np.minimum(masked[..., 0], 30 * alpha)
    actual, confidence = region_alpha(lab_to_srgb(base_lab), lab_to_srgb(masked))
    assert np.mean(abs(actual[5:] - alpha[5:])) < .1
    assert confidence['filled_pct'] > 0


def test_region_alpha_nonlinear_highlight_clipping():
    n = 160
    linear = np.tile(np.linspace(.02, 1, n), (n, 1))
    mask = np.tile(np.r_[np.zeros(30), np.linspace(0, 1, 30), np.ones(100)][:, None], (1, n))
    def tone(value):
        return np.minimum(1, (value * 1.4) ** .65)
    base = tone(linear)
    masked = tone(linear * (1 - mask) + linear / 16 * mask)
    base = np.repeat(base[..., None], 3, axis=2)
    masked = np.repeat(masked[..., None], 3, axis=2)
    actual, _ = region_alpha(base, masked)
    assert np.mean(abs(actual - mask)) <= .1


def test_region_alpha_dithered_background():
    rng = np.random.default_rng(1)
    h, w = 384, 512
    linear = np.tile(np.linspace(.02, 1, w), (h, 1))
    subject = np.zeros((h, w), bool)
    subject[100:300, 40:120] = True
    base = np.repeat((linear ** (1 / 2.2))[..., None], 3, axis=2)
    masked = np.where(subject[..., None], base / (16 ** (1 / 2.2)), base)
    noise = (rng.random((h, w)) < .2) & ~subject
    masked[noise] -= 2 / 255
    alpha, _ = region_alpha(base, np.clip(masked, 0, 1))
    actual = alpha >= .5
    assert (actual & subject).sum() / (actual | subject).sum() >= .9


@pytest.mark.slow
def test_measure_speed():
    rgb = np.random.default_rng(4).random((512, 512, 3), dtype=np.float32)
    masks = {'subject': np.full((512, 512), .3), 'sky': np.full((512, 512), .3)}
    measure(rgb, masks)
    times = []
    for _ in range(5):
        start = time.perf_counter()
        measure(rgb, masks)
        times.append((time.perf_counter() - start) * 1000)
    median = np.median(times)
    print(f'measure median={median:.1f} ms samples={times}')
    assert median <= 300


@pytest.mark.parametrize('filename', ['14.jpg', '13.jpg'])
def test_real_images(filename):
    directory = os.environ.get('LRSM_REF_DIR')
    if not directory:
        pytest.skip('LRSM_REF_DIR is unset')
    result = measure(load_image(Path(directory) / filename))
    assert {'zones', 'palette', 'gamut', 'grayscale', 'low_confidence', 'skin'} <= result.keys()
    assert len(result['palette']) >= 3


def test_hue_sector_wrap_and_dark_percentiles():
    lab = np.full((100, 100, 3), [50, 50, -1e-7], dtype=np.float32)
    rgb = lab_to_srgb(lab)
    assert max(gamut(lab)) > 40
    assert out_of_gamut(lab, rgb, region_weights(None, (100, 100)), [6] * 24)
    base = np.zeros((100, 100, 3), dtype=np.float32)
    base[90:] = .5
    masked = base.copy()
    masked[90:] = .25
    alpha, _ = region_alpha(base, masked)
    assert alpha[95:].mean() > .9
