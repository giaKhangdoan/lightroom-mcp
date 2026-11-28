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
    assert np.max(np.abs(target[..., 0] - cur[..., 0])) <= 3
    assert abs(info['skin_hue_after'] - info['skin_hue_before']) <= 4.001
    assert (target[:, :40, 2] - cur[:, :40, 2]).mean() <= 3
    assert np.isfinite(target).all()
    ref[:] = [25, 0, 0]
    assert np.isfinite(build_target(cur, ref, {'subject': subject}, None)[0]).all()
    ref[:] = [25, -20, 0]
    target, _ = build_target(cur, ref, {'subject': subject}, None)
    change = (target[:, 40:, 2] - cur[:, 40:, 2]).mean()
    assert -(1.0 * 20 + 1) <= change < 0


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
    assert np.array_equal(target[:80, :, 1:], cur[:80, :, 1:])
    assert np.max(np.abs(target[:80, :, 0] - cur[:80, :, 0])) <= 3
    assert info['clipped_pct'] < 1
    assert info['fallback'] == []


def test_dense_reference_transfers_tone_and_chroma():
    rng = np.random.default_rng(42)
    cur = np.empty((120, 120, 3))
    ref = np.empty_like(cur)
    cur[..., 0] = rng.uniform(55, 75, (120, 120))
    cur[..., 1:] = [0, 2]
    ref[..., 0] = rng.uniform(15, 85, (120, 120))
    ref[..., 1:] = [12, 20]
    subject = np.zeros((120, 120)); subject[:, :30] = 1
    cur[:, :30, 1:] = [15, 20]
    regions = {'subject': subject}
    goal, info = build_target(cur, ref, regions, regions)
    bg = subject == 0
    assert chroma_delta_e(cur, goal, regions)['all'] >= 4
    iqr = lambda values: np.percentile(values, 75) - np.percentile(values, 25)
    assert iqr(goal[..., 0][bg]) - iqr(cur[..., 0][bg]) >= .5 * (iqr(ref[..., 0][bg]) - iqr(cur[..., 0][bg]))
    for mask in (bg, ~bg):
        assert abs(np.median(goal[..., 0][mask]) - np.median(cur[..., 0][mask])) <= 3.01
    assert np.max(np.abs(goal[:, :30, 0] - cur[:, :30, 0])) <= 3.001
    old = np.arctan2(cur[:, :30, 2], cur[:, :30, 1])
    new = np.arctan2(goal[:, :30, 2], goal[:, :30, 1])
    assert np.max(np.abs(np.degrees(new - old))) <= 4.001
    assert info['chroma_strength']['subject'] == .6
    match, _ = build_target(cur, ref, regions, regions, brightness='match')
    assert abs(np.median(match[..., 0][bg]) - np.median(cur[..., 0][bg])) > 3
