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
    import base64

    from lr_style_mcp.imaging import lab_to_srgb, load_image
    from lr_style_mcp.match import SKIN_RISKY_KEYS

    root = os.environ.get('LRSM_REF_DIR')
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1' or not root:
        pytest.skip('Set LRSM_TEST_ALLOW_WRITES=1 and LRSM_REF_DIR')
    reference = Path(root) / '14.jpg'
    assert reference.is_file(), reference

    async def check():
        snapshot, photo, baseline, selection = None, None, None, None
        verified, began = False, time.time()
        out = Path(__file__).resolve().parents[2] / 'spike/out/lr-color/phase24'
        try:
            info = await app.bridge.call('ping')
            assert info.get('catalog_allowed'), info
            assert app.refs.normalized(info['catalog_path']) == app.refs.normalized(
                r'E:\lr-test\StyleMatchTest\StyleMatchTest.lrcat'), info
            photo = await app.selected()
            assert photo['file_name'].lower() == 'd14_1.jpg', photo
            assert not session.open_styles(info['catalog_path']), 'Finish the existing style session first'
            assert not app.operation_lock.locked() and app.pending_render is None
            selection = await app.bridge.call('selection_state')
            assert selection['module'] == 'develop' and selection['photos'] == [photo['photo_id']], selection
            baseline = await app.stable_settings(photo['photo_id'])
            async with app.operation_lock:
                snapshot = await app.bridge.call('snapshot_create', photo_id=photo['photo_id'],
                                                 name='Phase 24 draft safety')
                assert snapshot.get('snapshot_id'), snapshot
            compared = await app.style_compare(str(reference), detail=True)
            assert isinstance(compared, list), compared
            assert json.loads(compared[1].text)['round'] == 0
            path, data = session.latest_style_open(info['catalog_path'], photo['photo_id'])
            assert data['started_at'] >= began and data['start_settings'] == baseline
            before = np.load(path.with_suffix('.current.npy'), allow_pickle=False)
            maps = app.current_regions(data)['regions']
            assert maps and 'subject' in maps, 'Subject is required for the skin acceptance measurement'
            subject = app.style.region_weights(maps, before.shape[:2])['subject']
            skin = app.style._skin(before) & (subject > .5)
            assert skin.sum() >= 200, 'Not enough baseline skin pixels inside Subject'
            assert data['style']['skin_start'] is not None
            out.mkdir(parents=True, exist_ok=True)
            (out / 'round0.jpg').write_bytes(base64.b64decode(compared[0].data))
            Image.fromarray(np.uint8(np.clip(lab_to_srgb(before), 0, 1) * 255)).save(out / 'before.png')
            started = time.monotonic()
            result = await app.style_draft()
            elapsed = time.monotonic() - started
            print('draft:', elapsed, result, flush=True)
            assert 'error' not in result, result
            assert elapsed <= 10
            assert not result['kept'] or result['zone_distance']['after'] < result['zone_distance']['before']
            assert not SKIN_RISKY_KEYS.intersection(result['settings'])
            for key in ('IncrementalTemperature', 'IncrementalTint'):
                if key in result['settings']:
                    assert abs(result['settings'][key] - baseline.get(key, 0)) <= 8
            rendered = await app.preview(photo)
            try:
                after_rgb = load_image(rendered).rgb
            finally:
                rendered.unlink(missing_ok=True)
            after = srgb_to_lab(after_rgb)
            assert after.shape == before.shape
            before_c = np.hypot(before[..., 1], before[..., 2])
            after_c = np.hypot(after[..., 1], after[..., 2])
            chroma_pct = float(np.median((after_c[skin] / before_c[skin] - 1) * 100))
            before_h = np.degrees(np.arctan2(before[..., 2], before[..., 1]))
            after_h = np.degrees(np.arctan2(after[..., 2], after[..., 1]))
            hue_delta = float(np.median((after_h[skin] - before_h[skin] + 180) % 360 - 180))
            with np.load(path.with_suffix('.style.npz'), allow_pickle=False) as archive:
                goal_rgb = lab_to_srgb(archive['target'])
            Image.fromarray(np.uint8(np.clip(after_rgb, 0, 1) * 255)).save(out / 'after.png')
            composite = app.compose_panels([lab_to_srgb(before), after_rgb, goal_rgb])
            (out / 'composite.jpg').write_bytes(composite)
            metrics = {'skin_pixels': int(skin.sum()), 'skin_chroma_pct': chroma_pct,
                       'skin_hue_delta': hue_delta, 'kept': result['kept'], 'draft_seconds': elapsed}
            (out / 'metrics.json').write_text(json.dumps(metrics, indent=2), encoding='utf-8')
            print('phase24 skin:', metrics, 'composite:', out / 'composite.jpg', flush=True)
            assert chroma_pct >= -10
            assert abs(hue_delta) <= 3
            input('Xem da ở ảnh before/after và Lightroom; nhấn Enter để hoàn tác phiên thử: ')
            # This opt-in test only undoes the session it just created.
            reverted = await app.revert_last(confirm=True)
            assert reverted.get('restored') == '100%' and reverted.get('masks_restored') == '100%', reverted
            assert await app.stable_settings(photo['photo_id']) == baseline
            assert await app.bridge.call('selection_state') == selection
            verified = True
            print('phase24 summary:', metrics, 'revert:', reverted,
                  'selection_ok=true exact=true', flush=True)
        finally:
            try:
                if snapshot and snapshot.get('snapshot_id') and not verified:
                    await app.bridge.call('selection_restore')
                    selected = await app.selected()
                    assert selected['photo_id'] == photo['photo_id'], 'Select d14_1 before recovery'
                    restored = await app.bridge.call('snapshot_restore', photo_id=photo['photo_id'],
                                                    snapshot_id=snapshot['snapshot_id'])
                    assert 'error' not in restored, restored
                    assert await app.stable_settings(photo['photo_id']) == baseline
                    assert await app.bridge.call('selection_state') == selection
                    found = session.latest_style_open(info['catalog_path'], photo['photo_id'])
                    if found and found[1]['started_at'] >= began:
                        found[1]['status'] = 'reverted'
                        app.save_session(*found)
                    print('phase24 safety snapshot restored; acceptance still failed', flush=True)
            finally:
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


def test_qc_failure_after_kept_draft_rolls_back_and_allows_retry(
        backend, monkeypatch, tmp_path, toy_gains):
    import copy

    async def check():
        backend.is_raw = False
        original = copy.deepcopy(backend.settings)
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (180, 130, 90)).save(reference)
        try:
            assert isinstance(await app.style_compare(str(reference)), list)
            before = copy.deepcopy(backend.settings)
            path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
            written = list(data['written_keys'])
            round_before = data['style']['round']
            history_before = copy.deepcopy(data['style']['rounds'])
            proposed = before['IncrementalTemperature'] + 5
            monkeypatch.setattr(app, 'draft_settings', lambda *args: {'IncrementalTemperature': proposed})
            monkeypatch.setattr(app, 'draft_tone_hsl', lambda *args: {})

            def force_improvement():
                distances, errors = iter([2., 1.]), iter([2., 1.])
                monkeypatch.setattr(app, 'style_differences', lambda *args: ({}, next(distances)))
                monkeypatch.setattr(app.target, 'chroma_delta_e', lambda *args: {'all': next(errors)})

            real_qc = app.style_qc
            qc_calls = 0

            def fail_first_qc(*args, **kwargs):
                nonlocal qc_calls
                qc_calls += 1
                if qc_calls == 1:
                    raise ValueError('Injected QC failure after draft render')
                return real_qc(*args, **kwargs)

            monkeypatch.setattr(app, 'style_qc', fail_first_qc)
            force_improvement()
            failed = await app.style_draft()
            assert failed.get('error', {}).get('code') == 'INTERNAL_ERROR', failed
            assert 'Injected QC failure' in failed['error']['message'] and qc_calls == 1
            assert backend.settings == before
            _, saved = session.latest_style_open(backend.catalog_path, 'photo-1')
            assert saved['written_keys'] == written
            assert saved['last_written_settings'] == before
            assert saved['style']['round'] == round_before
            assert saved['style']['rounds'] == history_before
            assert 'draft_stage' not in saved['style']

            monkeypatch.setattr(app, 'style_qc', real_qc)
            force_improvement()
            retried = await app.style_draft()
            assert retried.get('kept') is True and 'qc' in retried, retried
            reverted = await app.revert_last(confirm=True)
            assert reverted['restored'] == reverted['masks_restored'] == '100%'
            assert {key: backend.settings.get(key) for key in original} == original
            assert not backend.settings.get('MaskGroupBasedCorrections')
        finally:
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



def test_skin_risky_keys_cover_grading_hsl_and_red_calibration():
    from lr_style_mcp.match import SKIN_RISKY_KEYS
    expected = {f'ColorGrade{zone}{part}' for zone in ('Midtone', 'Highlight', 'Global')
                for part in ('Hue', 'Sat', 'Lum')}
    expected |= {prefix + band for prefix in ('HueAdjustment', 'SaturationAdjustment',
                                            'LuminanceAdjustment') for band in ('Red', 'Orange', 'Yellow')}
    expected |= {'SplitToningHighlightHue', 'SplitToningHighlightSaturation', 'RedHue', 'RedSaturation'}
    assert SKIN_RISKY_KEYS == expected


@pytest.mark.parametrize('skin_hue', [0., None], ids=['skin', 'no-skin'])
@pytest.mark.parametrize('sign', [-1, 1])
def test_draft_filters_skin_risks_before_writes_and_caps_incremental_wb(
        backend, monkeypatch, tmp_path, toy_gains, skin_hue, sign):
    async def check():
        backend.is_raw = False
        backend.settings.update(IncrementalTemperature=5, IncrementalTint=-3)
        original = backend.settings.copy()
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (180, 130, 90)).save(reference)
        assert isinstance(await app.style_compare(str(reference)), list)
        path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        data['style']['skin_start'] = skin_hue
        app.save_session(path, data)
        risky = {key for key in backend.keys['keys'] if
                 key.startswith(('ColorGradeMidtone', 'ColorGradeHighlight', 'ColorGradeGlobal',
                                 'SplitToningHighlight')) or key in ('RedHue', 'RedSaturation') or
                 any(key == prefix + band for prefix in ('HueAdjustment', 'SaturationAdjustment',
                                                        'LuminanceAdjustment')
                     for band in ('Red', 'Orange', 'Yellow'))}
        proposals = {key: 10 for key in risky}
        proposals.update(IncrementalTemperature=5 + sign * 20, IncrementalTint=-3 + sign * 20,
                         SaturationAdjustmentGreen=12)
        if skin_hue is not None:
            proposals.update(ColorGradeShadowLum=10, Shadows2012=5, Blacks2012=5, Vibrance=5)
            assert len(proposals) > 25
        monkeypatch.setattr(app, 'draft_settings', lambda *args: proposals.copy())
        monkeypatch.setattr(app, 'draft_tone_hsl', lambda *args: {})
        distances, errors = iter([2., 1.]), iter([2., 1.])
        monkeypatch.setattr(app, 'style_differences', lambda *args: ({}, next(distances)))
        monkeypatch.setattr(app.target, 'chroma_delta_e', lambda *args: {'all': next(errors)})
        offset = len(backend.commands)
        result = await app.style_draft()
        assert result.get('kept') is True, result
        written = [args['settings'] for command, args in backend.commands[offset:]
                   if command == 'set_settings']
        assert written and result['settings']['SaturationAdjustmentGreen'] == 12
        if skin_hue is not None:
            assert not risky.intersection(result['settings'])
            assert all(not risky.intersection(values) for values in written)
            assert all(result['skipped'][key] == 'skin_risky' for key in risky)
            assert abs(result['settings']['IncrementalTemperature'] - 5) <= 8
            assert abs(result['settings']['IncrementalTint'] + 3) <= 8
        else:
            assert risky <= result['settings'].keys()
            assert result['settings']['IncrementalTemperature'] == 5 + sign * 20
            assert result['settings']['IncrementalTint'] == -3 + sign * 20
        reverted = await app.revert_last(confirm=True)
        assert reverted['restored'] == '100%' and reverted['masks_restored'] == '100%'
        assert {key: backend.settings.get(key) for key in original} == original
        await app.bridge.close()
    asyncio.run(check())


def test_skin_risky_only_draft_does_not_write(backend, monkeypatch, tmp_path, toy_gains):
    async def check():
        backend.is_raw = False
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (180, 130, 90)).save(reference)
        assert isinstance(await app.style_compare(str(reference)), list)
        path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        data['style']['skin_start'] = 50.
        app.save_session(path, data)
        monkeypatch.setattr(app, 'draft_settings', lambda *args: {'ColorGradeMidtoneSat': 10})
        monkeypatch.setattr(app, 'draft_tone_hsl', lambda *args: {'SaturationAdjustmentOrange': 10})
        offset = len(backend.commands)
        result = await app.style_draft()
        assert result.get('status') == 'draft_empty', result
        assert result['skipped'] == {'ColorGradeMidtoneSat': 'skin_risky',
                                     'SaturationAdjustmentOrange': 'skin_risky'}
        assert not any(command == 'set_settings' for command, _ in backend.commands[offset:])
        assert (await app.revert_last(confirm=True))['masks_restored'] == '100%'
        await app.bridge.close()
    asyncio.run(check())



@pytest.mark.parametrize('temperature,tint,sign', [(4.5, -3.5, 1), (4.4, -3.4, -1)])
def test_skin_wb_cap_survives_bridge_quantization(
        backend, monkeypatch, tmp_path, toy_gains, temperature, tint, sign):
    async def check():
        backend.is_raw = False
        backend.settings.update(IncrementalTemperature=temperature, IncrementalTint=tint)
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        try:
            reference = tmp_path / 'ref.jpg'
            Image.new('RGB', (256, 256), (180, 130, 90)).save(reference)
            assert isinstance(await app.style_compare(str(reference)), list)
            path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
            data['style']['skin_start'] = 50.
            app.save_session(path, data)
            proposal = {'IncrementalTemperature': temperature + sign * 20,
                        'IncrementalTint': tint + sign * 20}
            monkeypatch.setattr(app, 'draft_settings', lambda *args: proposal.copy())
            monkeypatch.setattr(app, 'draft_tone_hsl', lambda *args: {})
            distances, errors = iter([2., 1.]), iter([2., 1.])
            monkeypatch.setattr(app, 'style_differences', lambda *args: ({}, next(distances)))
            monkeypatch.setattr(app.target, 'chroma_delta_e', lambda *args: {'all': next(errors)})
            offset = len(backend.commands)
            result = await app.style_draft()
            assert result.get('kept') is True, result
            writes = [args['settings'] for command, args in backend.commands[offset:]
                      if command == 'set_settings']
            assert writes
            for key, origin in (('IncrementalTemperature', temperature), ('IncrementalTint', tint)):
                assert abs(result['settings'][key] - origin) <= 8
                assert all(abs(values[key] - origin) <= 8 for values in writes)
                assert abs(backend.settings[key] - origin) <= 8
            assert (await app.revert_last(confirm=True))['restored'] == '100%'
        finally:
            await app.bridge.close()
    asyncio.run(check())
