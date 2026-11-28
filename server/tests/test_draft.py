import asyncio
import json
import os
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from lr_style_mcp import server as app, session
from lr_style_mcp.bridge import Bridge
from lr_style_mcp.imaging import srgb_to_lab
from toy_render import toy_render


@pytest.fixture
def toy_gains(tmp_path, monkeypatch):
    gains = json.loads((Path(__file__).parent / 'data' / 'gains-toy.json').read_text(encoding='utf-8'))
    gains['process_version'] = '15.4'
    path = tmp_path / 'gains.json'
    path.write_text(json.dumps(gains), encoding='utf-8')
    monkeypatch.setenv('LRSM_GAINS', str(path))


def test_draft_keep_reject_and_revert(backend, monkeypatch, tmp_path, toy_gains):
    async def check():
        backend.is_raw = False
        backend.settings['IncrementalTemperature'] = -15
        original = backend.settings.copy()
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        assert (await app.style_draft())['error']['code'] == 'NO_STYLE_SESSION'
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (180, 130, 90)).save(reference)
        assert isinstance(await app.style_compare(str(reference)), list)
        path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        with np.load(path.with_suffix('.style.npz')) as archive:
            arrays = {key: archive[key] for key in archive.files}
        rgb = toy_render(backend.scene, {**backend.settings, 'IncrementalTemperature': 0})
        target_path = tmp_path / 'target.jpg'
        Image.fromarray(np.uint8(np.clip(rgb, 0, 1) * 255)).save(target_path, quality=85)
        arrays['target'] = srgb_to_lab(np.asarray(Image.open(target_path)) / 255.0)
        app.style_archive(path, arrays)
        count = backend.render_count
        commands = len(backend.commands)
        result = await app.style_draft()
        assert result['kept'], result
        assert result['zone_distance']['after'] <= .7 * result['zone_distance']['before'], result
        assert backend.render_count == count + 1
        writes = [args['settings'] for cmd, args in backend.commands[commands:] if cmd == 'set_settings']
        assert writes and all('Exposure2012' not in values for values in writes)
        assert len(result['settings']) <= 25 and 'Exposure2012' not in result['settings']
        assert abs(backend.settings['IncrementalTemperature'] - original['IncrementalTemperature']) <= 15
        assert abs(backend.settings['IncrementalTint'] - original['IncrementalTint']) <= 12
        assert (await app.style_draft())['error']['code'] == 'DRAFT_ALREADY_DONE'
        assert (await app.revert_last(confirm=True))['restored'] == '100%'
        assert {k: v for k, v in backend.settings.items() if k in original} == original
        assert backend.settings.get("MaskGroupBasedCorrections", []) == []
        await app.bridge.close()
    asyncio.run(check())


def test_rejected_draft_restores(backend, monkeypatch, tmp_path, toy_gains):
    async def check():
        backend.is_raw = False
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (180, 130, 90)).save(reference)
        assert isinstance(await app.style_compare(str(reference)), list)
        original = backend.settings.copy()
        monkeypatch.setattr(app, 'draft_settings', lambda *args: {'IncrementalTemperature': 15})
        monkeypatch.setattr(app.target, 'chroma_delta_e', lambda *args: {'all': 1.0})
        monkeypatch.setattr(app, 'style_differences', lambda *args: ({}, 1.0))
        result = await app.style_draft()
        assert result['kept'] is False and result['status'] == 'draft_rejected', result
        assert backend.settings == original
        assert (await app.revert_last(confirm=True))['restored'] == '100%'
        await app.bridge.close()
    asyncio.run(check())


def test_pin_and_missing_gains(backend, monkeypatch, tmp_path):
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (180, 130, 90)).save(reference)
        assert isinstance(await app.style_compare(str(reference)), list)
        monkeypatch.setenv('LRSM_GAINS', str(tmp_path / 'missing.json'))
        assert (await app.style_draft())['error']['code'] == 'NOT_CALIBRATED'
        backend.photo_id = 'photo-2'
        assert (await app.style_draft())['error']['code'] == 'TARGET_CHANGED'
        backend.photo_id = 'photo-1'
        assert (await app.revert_last(confirm=True))['restored'] == '100%'
        await app.bridge.close()
    asyncio.run(check())


def test_draft_bounds_and_session_gains():
    from lr_style_mcp.match import draft_settings
    from fake_plugin import KEYS
    table = json.loads(KEYS.read_text(encoding='utf-8'))
    gains = json.loads((Path(__file__).parent / 'data' / 'gains-toy.json').read_text(encoding='utf-8'))
    start = {key: item['default'] for key, item in table['keys'].items()}
    gains['sliders']['IncrementalTint']['in_session'] = True
    result = draft_settings(np.full((6, 2), 1000.0), gains, table, start, 'non-raw')
    assert 'IncrementalTint' not in result and 'Exposure2012' not in result
    assert abs(result.get('IncrementalTemperature', 0) - start['IncrementalTemperature']) <= 15
    for key, value in result.items():
        if key.endswith(('Sat', 'Saturation')):
            assert value <= 25
        assert table['keys'][key]['min'] <= value <= table['keys'][key]['max']



@pytest.mark.lr
def test_real_draft():
    root = os.environ.get('LRSM_REF_DIR')
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1' or not root:
        pytest.skip('Set LRSM_TEST_ALLOW_WRITES=1 and LRSM_REF_DIR')

    async def check():
        try:
            result = await app.style_compare(str(Path(root) / '14.jpg'), restart=True)
            assert isinstance(result, list), result
            started = time.monotonic()
            result = await app.style_draft()
            elapsed = time.monotonic() - started
            print('draft:', elapsed, result, flush=True)
            assert 'error' not in result, result
            assert elapsed <= 10
            assert not result['kept'] or result['zone_distance']['after'] < result['zone_distance']['before']
        finally:
            result = await app.revert_last(confirm=True)
            assert result['restored'] == '100%' and result['masks_restored'] == '100%'
            await app.bridge.close()
    asyncio.run(check())


def test_draft_failure_rolls_back_and_allows_retry(backend, monkeypatch, tmp_path, toy_gains):
    async def check():
        backend.is_raw = False
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (180, 130, 90)).save(reference)
        assert isinstance(await app.style_compare(str(reference)), list)
        original = backend.settings.copy()
        path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        written = data['written_keys']
        monkeypatch.setattr(app, 'draft_settings', lambda *args: {'IncrementalTemperature': 15})

        async def busy(photo):
            raise app.BridgeError('LR_BUSY')
        real_preview = app.preview
        monkeypatch.setattr(app, 'preview', busy)
        assert (await app.style_draft())['error']['code'] == 'LR_BUSY'
        assert backend.settings == original
        path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        assert data['written_keys'] == written and 'draft_stage' not in data['style']
        monkeypatch.setattr(app, 'preview', real_preview)
        assert 'kept' in await app.style_draft()
        assert (await app.revert_last(confirm=True))['restored'] == '100%'
        await app.bridge.close()
    asyncio.run(check())


def test_draft_refuses_after_unseen_edit_and_reports_skipped(backend, monkeypatch, tmp_path):
    gains = json.loads((Path(__file__).parent / 'data' / 'gains-toy.json').read_text(encoding='utf-8'))
    gains['process_version'] = '15.4'
    gains['sliders']['IncrementalTint']['in_session'] = True
    (tmp_path / 'gains.json').write_text(json.dumps(gains), encoding='utf-8')
    monkeypatch.setenv('LRSM_GAINS', str(tmp_path / 'gains.json'))

    async def check():
        backend.is_raw = False
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (180, 130, 90)).save(reference)
        assert isinstance(await app.style_compare(str(reference)), list)
        backend.settings['Vibrance'] = 20
        assert (await app.style_draft())['error']['code'] == 'INVALID_ARGUMENT'
        assert isinstance(await app.style_compare(str(reference)), list)
        result = await app.style_draft()
        assert result['skipped'] == {'IncrementalTint': 'in_session'}, result
        assert 'IncrementalTint' not in result['settings']
        assert (await app.revert_last(confirm=True))['restored'] == '100%'
        await app.bridge.close()
    asyncio.run(check())


def test_tone_hsl_band_and_skin_limits():
    from lr_style_mcp.match import draft_tone_hsl
    from fake_plugin import KEYS
    table = json.loads(KEYS.read_text(encoding='utf-8'))
    cur = np.empty((100, 100, 3)); goal = np.empty_like(cur)
    cur[..., 0] = np.linspace(45, 75, 100)[:, None]
    cur[..., 1:] = [15, 20]
    goal[..., 0] = 60 + (cur[..., 0] - 60) * 1.8
    goal[..., 1:] = [30, 40]
    values = draft_tone_hsl(cur, goal, table, {}, 'keep')
    assert 'ToneCurvePV2012' in values
    assert any(k.startswith('SaturationAdjustment') for k in values)
    for band in ('Red', 'Orange'):
        assert abs(values.get('SaturationAdjustment' + band, 0)) <= 15
        assert abs(values.get('LuminanceAdjustment' + band, 0)) <= 10
    assert 'Exposure2012' not in values


def test_dense_draft_writes_curve_and_hsl(backend, monkeypatch, tmp_path, toy_gains):
    async def check():
        backend.is_raw = False
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (180, 130, 90)).save(reference)
        original = backend.settings.copy()
        assert isinstance(await app.style_compare(str(reference)), list)
        path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        with np.load(path.with_suffix('.style.npz')) as archive:
            arrays = {key: archive[key] for key in archive.files}
        goal = arrays['start'].copy()
        goal[..., 0] = 55 + 1.5 * (goal[..., 0] - 55)
        goal[..., 1:3] *= 1.6
        arrays['target'] = goal
        app.style_archive(path, arrays)
        result = await app.style_draft()
        assert result['kept'], result
        assert result['zone_distance']['after'] < result['zone_distance']['before']
        assert 'ToneCurvePV2012' in result['settings']
        assert any(key.startswith('SaturationAdjustment') for key in result['settings'])
        assert 'Exposure2012' not in result['settings']
        assert (await app.revert_last(confirm=True))['restored'] == '100%'
        assert {k: v for k, v in backend.settings.items() if k in original} == original
        await app.bridge.close()
    asyncio.run(check())


def test_tone_curve_points_are_anchored_and_gentle():
    from lr_style_mcp.match import tone_curve_points
    # Real LR draft on d14_1: these quantiles produced a curve without end points (whites capped at 210).
    points = tone_curve_points([3, 7, 29, 90, 201], [6, 14, 31, 83, 210])
    xs, ys = points[::2], points[1::2]
    assert xs[0] == 0 and xs[-1] == 255 and ys[-1] >= 215
    assert all(b - a >= 24 for a, b in zip(xs, xs[1:]))
    assert all(.6 <= (y1 - y0) / (x1 - x0) <= 1.6 for x0, y0, x1, y1 in zip(xs, ys, xs[1:], ys[1:]))
    assert tone_curve_points([3, 64, 128, 192, 250], [3, 64, 128, 192, 250]) == []
