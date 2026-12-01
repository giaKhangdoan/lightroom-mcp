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
    assert info['skipped'] == []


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



def test_missing_reference_subject_highlight_preserves_current_chroma():
    """Pre-phase-24 all_ref moved subject highlights by max |Δab| = 14.23024947."""
    cur = np.full((180, 180, 3), [50., -8., 0.])
    cur[:60, :, 0], cur[120:, :, 0] = 20, 80
    ref = np.full_like(cur, [80., 2., 30.])
    ref[:, :60] = [20, 5, 5]
    subject = np.zeros((180, 180)); subject[:, :60] = 1
    goal, info = build_target(cur, ref, {'subject': subject}, {'subject': subject})
    assert np.max(np.abs(goal[120:, :60, 1:] - cur[120:, :60, 1:])) < .01
    assert 'subject:highlight' in info['skipped']
    assert 'subject:highlight' not in info['singular_values']


@pytest.mark.parametrize('brightness', ['keep', 'match'])
def test_missing_reference_region_preserves_luminance_and_chroma(brightness):
    cur = np.full((180, 180, 3), [65., -8., 0.])
    ref = np.full_like(cur, [20., 8., 25.])
    subject = np.ones((180, 180))
    goal, info = build_target(cur, ref, {'subject': subject}, {'subject': np.zeros_like(subject)},
                              brightness=brightness)
    assert np.allclose(goal, cur, atol=.01)
    assert 'subject:mid' in info['skipped']


def test_no_reference_region_map_keeps_legacy_transfer():
    cur = np.full((180, 180, 3), [65., -8., 0.])
    ref = np.full_like(cur, [20., 8., 25.])
    goal, info = build_target(cur, ref, {'subject': np.ones((180, 180))}, None)
    assert np.max(np.abs(goal[..., 1:] - cur[..., 1:])) > 5
    assert info['skipped'] == []


def test_yellow_wall_background_baseline_until_phase_26b():
    """Whole-background MKL still raises median b* by 23.81060368; phase 26b must fix it."""
    cur = np.full((180, 180, 3), [60., -3., 0.])
    ref = np.full_like(cur, [60., 5., 25.])
    subject = np.zeros((180, 180)); subject[:, :54] = 1
    cur[:, :54, 1:] = ref[:, :54, 1:] = [15, 15]
    goal, _ = build_target(cur, ref, {'subject': subject}, {'subject': subject})
    assert np.median((goal - cur)[:, 54:, 2]) > 5


def test_compact_target_info_reports_skipped_cells():
    from lr_style_mcp.server import compact_target_info
    info = {'skipped': ['subject:highlight'], 'clipped_pct': .125,
            'chroma_strength': {'subject': .6}, 'l_quantiles': {}}
    compact = compact_target_info(info)
    assert compact['skipped'] == ['subject:highlight']
    assert 'fallback' not in compact



@pytest.mark.parametrize('size,count,skipped', [(180, 1999, True), (180, 2000, False),
                                              (400, 3199, True), (400, 3200, False)])
def test_reference_support_thresholds_apply_before_transfer(size, count, skipped):
    cur = np.full((size, size, 3), [65., -8., 0.])
    ref = np.full_like(cur, [20., 8., 25.])
    ref_subject = np.zeros((size, size))
    ref_subject.ravel()[:count] = 1
    goal, info = build_target(cur, ref, {'subject': np.ones((size, size))},
                              {'subject': ref_subject})
    assert ('subject:mid' in info['skipped']) is skipped
    if skipped:
        assert np.allclose(goal, cur, atol=.01)
    else:
        assert np.max(np.abs(goal[..., 1:] - cur[..., 1:])) > 5
