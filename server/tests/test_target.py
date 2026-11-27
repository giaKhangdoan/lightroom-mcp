import time

import numpy as np
import pytest

from lr_style_mcp.target import build_target, chroma_delta_e


def test_identity_and_luminance():
    rng = np.random.default_rng(5)
    cur = rng.normal([65, 2, 4], [8, 8, 8], (100, 100, 3)).astype(np.float32)
    assert np.allclose(build_target(cur, cur, None, None, 0)[0], cur, atol=1e-4)
    target, info = build_target(cur, cur, None, None)
    assert chroma_delta_e(cur, target, None)['all'] <= .5
    assert np.array_equal(target[..., 0], cur[..., 0])
    assert all(.6 - 1e-9 <= v <= 1.5 + 1e-9 for pair in info['singular_values'].values() for v in pair)
    brighter = cur.copy()
    brighter[..., 0] += 20
    assert chroma_delta_e(cur, brighter, None)['all'] == pytest.approx(0, abs=1e-8)


def test_skin_and_reference_extremes():
    cur = np.empty((100, 100, 3), dtype=np.float32)
    cur[:] = [65, -20, 20]
    cur[:, :40] = [65, 15, 20]
    ref = np.empty_like(cur)
    ref[:] = [25, 0, 0]
    ref[:, :60] = [25, 15, 65]
    subject = np.zeros((100, 100), dtype=np.float32)
    subject[:, :40] = 1
    target, info = build_target(cur, ref, {'subject': subject}, None)
    assert np.array_equal(target[..., 0], cur[..., 0])
    assert abs(info['skin_hue_after'] - info['skin_hue_before']) <= 4.001
    assert (target[:, :40, 2] - cur[:, :40, 2]).mean() <= 3
    assert np.isfinite(target).all()
    ref[:] = [25, 0, 0]
    assert np.isfinite(build_target(cur, ref, {'subject': subject}, None)[0]).all()
    ref[:] = [25, -20, 0]
    target, _ = build_target(cur, ref, {'subject': subject}, None)
    change = (target[:, 40:, 2] - cur[:, 40:, 2]).mean()
    assert -(0.6 * 20 + 1) <= change < 0


@pytest.mark.slow
def test_target_speed():
    rng = np.random.default_rng(2)
    cur = rng.normal([55, 0, 0], [15, 15, 15], (512, 512, 3)).astype(np.float32)
    ref = cur.copy()
    ref[..., 2] -= 4
    masks = {'subject': np.full((512, 512), .3), 'sky': np.full((512, 512), .3)}
    times = []
    for _ in range(5):
        start = time.perf_counter()
        target, _ = build_target(cur, ref, masks, masks)
        chroma_delta_e(cur, target, masks)
        times.append((time.perf_counter() - start) * 1000)
    median = np.median(times)
    print(f'target median={median:.1f} ms samples={times}')
    assert median <= 1000


def test_black_pixels_and_visible_clipping():
    cur = np.zeros((100, 100, 3), dtype=np.float32)
    cur[80:] = [50, 0, 0]
    ref = np.full_like(cur, [50, 30, 30])
    target, info = build_target(cur, ref, None, None)
    assert np.array_equal(target[:80], cur[:80])
    assert info['clipped_pct'] < 1
    assert info['fallback'] == []
