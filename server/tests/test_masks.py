import asyncio
import copy
import json
import math
import os
import time
from pathlib import Path

import pytest

from lr_style_mcp import server as app, session
from lr_style_mcp.bridge import Bridge, BridgeError


def run(coro):
    return asyncio.run(coro)


def setup(backend, monkeypatch):
    monkeypatch.setattr(app, 'bridge', Bridge(backend.path))


def test_invalid_schemas_send_nothing(backend, monkeypatch):
    async def check():
        setup(backend, monkeypatch)
        for args in ({'kind': 'radial', 'x': 1.5, 'y': .5},
                     {'kind': 'linear', 'x': .5, 'y': .5, 'feather': -1},
                     {'kind': 'spot', 'x': .5, 'y': .5}):
            assert (await app.add_light(**args))['error']['code'] == 'INVALID_ARGUMENT'
        assert (await app.mask_set('x', {'Exposure': 4.1}))['error']['code'] == 'INVALID_ARGUMENT'
        assert (await app.mask_set('x', {'Temp': float('nan')}))['error']['code'] == 'INVALID_ARGUMENT'
        assert (await app.mask_create('people'))['error']['code'] == 'UNSUPPORTED'
        assert backend.commands == []
    run(check())


def test_masks_session_and_ownership(backend, monkeypatch):
    async def check():
        setup(backend, monkeypatch)
        backend.settings['MaskGroupBasedCorrections'] = [
            {'CorrectionID': f'user-{i}', 'params': {}} for i in range(20)]
        result = await app.mask_create('subject')
        assert 'mask_id' in result, result
        ident = result['mask_id']
        assert len((await app.mask_list())['masks']) == 21
        assert (await app.mask_delete('user-0'))['error']['code'] == 'NOT_OWNED'
        result = await app.mask_set(ident, {'Exposure': 1, 'Temp': 10, 'Saturation': -20})
        assert result['values']['local_Exposure'] == 1
        _, data = session.latest(backend.catalog_path, backend.photo_id)
        assert ident in data['tool_masks']
        assert data['last_written_settings'] == backend.settings
        assert (await app.mask_delete(ident))['deleted'] == ident
        assert len((await app.mask_list())['masks']) == 20
        # A mask made in the LR UI during the session (People part, eyedropper range) can be adjusted and undone;
        # the user's earlier masks stay protected from deletion.
        backend.settings['MaskGroupBasedCorrections'].append({'CorrectionID': 'ui-face-skin', 'params': {}})
        result = await app.mask_set('ui-face-skin', {'Temp': -10})
        assert not result.get('error'), result
        assert (await app.mask_delete('user-1'))['error']['code'] == 'NOT_OWNED'
        # Outside a style session a UI edit between tool calls starts a new session, so it becomes the baseline.
        assert (await app.revert_last(confirm=True))['masks_restored'] == '100%'
        await app.bridge.close()
    run(check())


def test_catalog_and_target_guard(backend, monkeypatch):
    async def check():
        setup(backend, monkeypatch)
        backend.catalog_not_allowed = True
        for result in (await app.mask_create('subject'), await app.mask_set('x', {'Exposure': 1}),
                       await app.add_light('radial', .25, .25)):
            assert result['error']['code'] == 'CATALOG_NOT_ALLOWED'
        backend.catalog_not_allowed = False
        ident = (await app.mask_create('subject'))['mask_id']
        other = copy.deepcopy(backend.photos['photo-2'])
        backend.switch_target_after_n = len(backend.commands) + 2
        assert (await app.mask_set(ident, {'Exposure': 1}))['error']['code'] == 'TARGET_CHANGED'
        assert backend.photos['photo-2'] == other
        await app.bridge.close()
    run(check())


@pytest.mark.parametrize('orientation,expected', [('AB', (.25, .25)), ('BC', (.25, .75)),
                                                   ('CD', (.75, .75)), ('DA', (.75, .25))])
@pytest.mark.parametrize('crop', [False, True])
def test_sensor_coordinates(orientation, expected, crop):
    settings = {'orientation': orientation}
    if crop:
        settings.update(CropLeft=.1, CropTop=.2, CropRight=.9, CropBottom=.8)
        expected = (.1 + expected[0] * .8, .2 + expected[1] * .6)
    assert app.sensor_point(.25, .25, settings) == pytest.approx(expected)


def test_gradient_append_rollback_and_replace(backend, monkeypatch):
    async def check():
        setup(backend, monkeypatch)
        original = [{'CorrectionID': 'user', 'nested': {'x': [1, 2, 3]}}]
        backend.settings['MaskGroupBasedCorrections'] = copy.deepcopy(original)
        result = await app.add_light('radial', .25, .25, exposure=1)
        assert 'mask_id' in result, result
        assert backend.settings['MaskGroupBasedCorrections'][0] == original[0]
        calls = [args for name, args in backend.commands if name == 'masks_write']
        assert len(calls) == 1 and 'append' in calls[0] and 'replace' not in calls[0]
        assert calls[0]['append']['CorrectionMasks'][0]['Flipped'] is False
        assert backend.settings['MaskGroupBasedCorrections'][-1]['CorrectionMasks'][0]['Flipped'] is True
        before = copy.deepcopy(backend.settings['MaskGroupBasedCorrections'])
        backend.gradient_write_fails = True
        assert (await app.add_light('linear', .5, .5))['error']['code'] == 'GRADIENT_WRITE_FAILED'
        assert backend.settings['MaskGroupBasedCorrections'] == before
        backend.gradient_write_fails = False
        result = await app.revert_last()
        assert result['masks_restored'] == '100%', result
        assert backend.settings['MaskGroupBasedCorrections'] == original
        assert 'replace' in [a for c, a in backend.commands if c == 'masks_write'][-1]
        index = max(i for i, (c, _) in enumerate(backend.commands) if c == 'masks_write')
        assert [c for c, _ in backend.commands[index + 1:index + 3]] == ['get_settings', 'get_settings']
        await app.bridge.close()
    run(check())


@pytest.mark.parametrize('mode', ['snapshot', 'partial', 'needs_develop'])
def test_revert_fallback(backend, monkeypatch, mode):
    async def check():
        setup(backend, monkeypatch)
        backend.settings['MaskGroupBasedCorrections'] = [{'CorrectionID': 'user'}]
        assert 'mask_id' in await app.mask_create('subject')
        backend.replace_mismatch = True
        backend.snapshot_not_found = mode == 'partial'
        backend.needs_develop = mode == 'needs_develop'
        result = await app.revert_last()
        if mode == 'needs_develop':
            assert result['error']['code'] == 'NEEDS_DEVELOP'
        else:
            assert result['masks_restored'] == ('partial' if mode == 'partial' else '100%'), result
            assert backend.settings['MaskGroupBasedCorrections'] == [{'CorrectionID': 'user'}]
            if mode == 'partial':
                assert session.latest(backend.catalog_path, 'photo-1')[1]['status'] == 'open'
        await app.bridge.close()
    run(check())


def test_no_detection_ten_seconds(backend, monkeypatch):
    async def check():
        setup(backend, monkeypatch)
        backend.no_detection.add('sky')
        start = time.monotonic()
        result = await app.mask_create('sky')
        assert result['error']['code'] == 'NO_DETECTION'
        assert result['error']['hint']
        assert 10 <= time.monotonic() - start < 15
        await app.bridge.close()
    run(check())


def test_mask_key_not_sent_by_public_global_set(backend, monkeypatch):
    async def check():
        setup(backend, monkeypatch)
        assert (await app.lr_set_settings({'MaskGroupBasedCorrections': []}))['error']['code'] == 'UNKNOWN_KEY'
        with pytest.raises(BridgeError):
            await app.bridge.set_settings('photo-1', {'MaskGroupBasedCorrections': []})
        assert not any('MaskGroupBasedCorrections' in args.get('settings', {}) for _, args in backend.commands)
        await app.bridge.close()
    run(check())


@pytest.mark.lr
def test_real_masks_light_and_revert(monkeypatch):
    reference = os.environ.get('LRSM_TEST_REFERENCE')
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1' or not reference:
        pytest.skip('Set LRSM_TEST_ALLOW_WRITES=1 and LRSM_TEST_REFERENCE')
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge())
        print('Select one outdoor photo in Develop; inspect Masking panel after each operation.')
        async def compare_fast():
            start = time.monotonic()
            assert isinstance(await app.compare(reference), list)
            assert time.monotonic() - start <= 5
        for index, kind in enumerate(('subject', 'sky', 'background')):
            start = time.monotonic()
            result = await app.mask_create(kind)
            assert 'mask_id' in result, result
            assert time.monotonic() - start <= (30 if index == 0 else 5 if index == 1 else 30)
            await compare_fast()
            result = await app.mask_set(result['mask_id'], {'Exposure': 1, 'Temp': 10, 'Saturation': 10})
            assert 'error' not in result, result
            await compare_fast()
        result = await app.add_light('radial', .25, .25, exposure=1)
        assert 'mask_id' in result, result
        await compare_fast()
        input('Check the 3 AI masks and the radial centre at 25% from top/left, then press Enter to revert: ')
        result = await app.revert_last()
        assert result['masks_restored'] == '100%', result
        await app.bridge.close()
    run(check())


def test_every_mcp_tool_respects_mask_write_boundary(backend, monkeypatch, tmp_path):
    import json
    from PIL import Image

    async def check():
        setup(backend, monkeypatch)
        path = tmp_path / 'reference.jpg'
        Image.new('RGB', (256, 256), (120, 110, 100)).save(path)
        gains_path = Path(__file__).parent / 'data' / 'gains-toy.json'
        gains = json.loads(gains_path.read_text(encoding='utf-8'))
        monkeypatch.setattr(app, 'load_gains', lambda pv: gains)
        def quick_match(reference, evaluate, original, gains, keys, brightness, deadline, *args, **kwargs):
            settings = {'Exposure2012': .2}
            fp = evaluate(settings)
            kwargs['on_best'](settings, fp)
            return settings, {'changed': {}, 'stop_reason': 'test'}
        monkeypatch.setattr(app, 'match', quick_match)
        calls = {
            'lr_status': {}, 'lr_get_settings': {}, 'lr_set_settings': {'settings': {'Exposure2012': .1}},
            'analyze_image': {'path': str(path)}, 'analyze_current': {}, 'view_current': {},
            'compare': {'reference_path': str(path)},
            'match_style': {'reference_path': str(path), 'time_budget_s': 10},
            'mask_create': {'kind': 'subject'}, 'mask_list': {},
        }
        for name, args in calls.items():
            result = await app.server.call_tool(name, args)
            if name == 'match_style':
                assert json.loads(result.content[0].text)['stop_reason'] == 'test'
            if name == 'mask_create':
                ident = json.loads(result.content[0].text)['mask_id']
        await app.server.call_tool('mask_set', {'mask_id': ident, 'params': {'Exposure': 1}})
        await app.server.call_tool('mask_delete', {'mask_id': ident})
        await app.server.call_tool('add_light', {'kind': 'radial', 'x': .25, 'y': .25})
        await app.server.call_tool('revert_last', {})
        names = set(calls) | {'mask_set', 'mask_delete', 'add_light', 'revert_last', 'style_compare',
                              'style_draft', 'style_feedback', 'style_restore_round', 'mask_range', 'mask_person'}
        assert {tool.name for tool in await app.server.list_tools()} == names
        writes = [(cmd, args) for cmd, args in backend.commands if cmd == 'masks_write']
        assert len(writes) == 2 and 'append' in writes[0][1] and 'replace' in writes[1][1]
        result = await app.server.call_tool('style_compare', {'reference_path': str(path)})
        assert not result.is_error and result.content[0].type == 'image'
        result = await app.server.call_tool('style_draft', {})
        assert 'error' not in json.loads(result.content[0].text)
        for cmd, args in backend.commands:
            assert 'MaskGroupBasedCorrections' not in args.get('settings', {})
            if cmd == 'masks_write':
                assert set(args) in ({'photo_id', 'append'}, {'photo_id', 'replace'})
        await app.bridge.close()
    run(check())


@pytest.mark.lr
def test_real_indoor_sky(monkeypatch):
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1':
        pytest.skip('Set LRSM_TEST_ALLOW_WRITES=1 in a disposable test catalog')
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge())
        input('Select the indoor photo with no sky in Develop, then press Enter: ')
        start = time.monotonic()
        result = await app.mask_create('sky')
        assert result['error']['code'] == 'NO_DETECTION', result
        assert time.monotonic() - start <= 35
        assert 'masks' in await app.mask_list()
        await app.bridge.close()
    run(check())


@pytest.mark.lr
def test_real_match_mask_light_restart_revert(monkeypatch):
    reference = os.environ.get('LRSM_TEST_REFERENCE')
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1' or not reference:
        pytest.skip('Set LRSM_TEST_ALLOW_WRITES=1 and LRSM_TEST_REFERENCE')
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge())
        for attempt in range(3):
            input(f'Pass {attempt + 1}: select a disposable photo match_style can change with this reference '
                  '(test catalog: 04_crop with 03_trong_nha) in Develop, then press Enter: ')
            result = await app.match_style(reference)
            # the report always carries 'error' (None on success); an empty change set makes revert trivial
            assert not result.get('error') and result.get('changed'), result
            created = await app.mask_create('subject')
            assert 'mask_id' in created, created
            assert 'error' not in await app.mask_set(created['mask_id'], {'Exposure': 1, 'Temp': 10})
            assert 'mask_id' in await app.add_light('radial', .25, .25, exposure=1)
            print('Check the AI mask, slider values and radial centre at 25% in the Masking panel.')
            await app.bridge.close()
            input('Restart Lightroom, enable the plugin, select the same photo, then press Enter: ')
            result = await app.revert_last()
            assert result['restored'] == '100%' and result['masks_restored'] == '100%', result
            print('Confirm the original masks and global adjustments are restored.')
        await app.bridge.close()
    run(check())


def test_busy_and_snapshot_required(backend, monkeypatch):
    async def check():
        setup(backend, monkeypatch)
        async with app.operation_lock:
            assert (await app.mask_create('subject'))['error']['code'] == 'BUSY'
            assert (await app.add_light('radial', .5, .5))['error']['code'] == 'BUSY'
        backend.snapshot_fails = True
        assert (await app.mask_create('subject'))['error']['code'] == 'SNAPSHOT_FAILED'
        assert not any(cmd in ('mask_create', 'masks_write') for cmd, _ in backend.commands)
        await app.bridge.close()
    run(check())


@pytest.mark.lr
@pytest.mark.parametrize('description', ['uncropped landscape', 'cropped photo', 'portrait orientation'])
def test_real_radial_location_and_compare(monkeypatch, description):
    reference = os.environ.get('LRSM_TEST_REFERENCE')
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1' or not reference:
        pytest.skip('Set LRSM_TEST_ALLOW_WRITES=1 and LRSM_TEST_REFERENCE')
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge())
        input(f'Select one {description} in Develop and press Enter: ')
        result = await app.add_light('radial', .25, .25, exposure=1)
        assert 'mask_id' in result, result
        start = time.monotonic()
        compared = await app.compare(reference)
        assert isinstance(compared, list) and time.monotonic() - start <= 5
        input('Check the gradient centre is at 25% from left and top, then press Enter to revert it: ')
        assert (await app.revert_last())['masks_restored'] == '100%'
        await app.bridge.close()
    run(check())


def test_crop_angle_rotation_is_reported(backend, monkeypatch):
    async def check():
        setup(backend, monkeypatch)
        backend.settings.update(orientation='AB', CropAngle=90)
        assert app.sensor_point(.25, .25, backend.settings) == pytest.approx((.75, .25))
        result = await app.add_light('radial', .25, .25)
        assert result['warning'] and 'CropAngle' in result['warning']
        await app.bridge.close()
    run(check())


def test_revert_preserves_manual_masks_after_match(backend, monkeypatch, tmp_path):
    import json
    from PIL import Image
    async def check():
        setup(backend, monkeypatch)
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (120, 110, 100)).save(reference)
        gains = json.loads((Path(__file__).parent / 'data' / 'gains-toy.json').read_text(encoding='utf-8'))
        monkeypatch.setattr(app, 'load_gains', lambda pv: gains)
        def quick_match(reference, evaluate, original, gains, keys, brightness, deadline, *args, **kwargs):
            settings = {'Exposure2012': .5}
            fp = evaluate(settings)
            kwargs['on_best'](settings, fp)
            return settings, {'changed': {}, 'stop_reason': 'test'}
        monkeypatch.setattr(app, 'match', quick_match)
        backend.settings['MaskGroupBasedCorrections'] = [{'CorrectionID': 'original'}]
        assert (await app.match_style(str(reference), time_budget_s=10))['stop_reason'] == 'test' 
        backend.settings['MaskGroupBasedCorrections'].append({'CorrectionID': 'manual'})
        result = await app.revert_last()
        assert result['restored'] == '100%'
        assert backend.settings['MaskGroupBasedCorrections'] == [
            {'CorrectionID': 'original'}, {'CorrectionID': 'manual'}]
        assert not any(cmd == 'masks_write' for cmd, _ in backend.commands)
        await app.bridge.close()
    run(check())


def test_stable_readback_timeout(monkeypatch):
    class SlowBridge:
        async def call(self, command, **kwargs):
            assert 0 <= kwargs['timeout'] <= 8
            raise BridgeError('LR_BLOCKED')
    async def check():
        monkeypatch.setattr(app, 'bridge', SlowBridge())
        with pytest.raises(BridgeError) as exc:
            await app.stable_settings('photo-1')
        assert exc.value.code == 'READBACK_TIMEOUT'
    run(check())


@pytest.mark.parametrize('orientation', ['AB', 'BA', 'CD', 'DC', 'CB', 'BC', 'AD', 'DA'])
@pytest.mark.parametrize('crop', [False, True])
def test_sensor_display_round_trip(orientation, crop):
    settings = {'orientation': orientation}
    if crop:
        settings.update(CropLeft=.1, CropTop=.2, CropRight=.9, CropBottom=.7)
    def displayed(point):
        x = (point[0] - settings.get('CropLeft', 0)) / (settings.get('CropRight', 1) - settings.get('CropLeft', 0))
        y = (point[1] - settings.get('CropTop', 0)) / (settings.get('CropBottom', 1) - settings.get('CropTop', 0))
        return {'AB': (x, y), 'BA': (1-x, y), 'CD': (1-x, 1-y), 'DC': (x, 1-y),
                'CB': (y, x), 'BC': (1-y, x), 'AD': (1-y, 1-x), 'DA': (y, 1-x)}[orientation]
    for point in ((.25, .75), (.75, .25), (.31, .42)):
        assert displayed(app.sensor_point(*point, settings)) == pytest.approx(point)
    if not crop and orientation in ('BC', 'DA'):
        point = (.75, .25) if orientation == 'BC' else (.25, .75)
        assert app.sensor_point(*point, settings) == pytest.approx((.25, .25))


def test_mask_change_confirmation_warns_of_removal(backend, monkeypatch):
    async def check():
        setup(backend, monkeypatch)
        assert 'mask_id' in await app.mask_create('subject')
        backend.settings['MaskGroupBasedCorrections'].append({'CorrectionID': 'user-new'})
        response = await app.revert_last()
        assert response['error']['code'] == 'NEEDS_CONFIRM'
        assert 'removed' in response['error']['message'] and 'Masks' in response['error']['message']
        assert not any(cmd == 'masks_write' for cmd, _ in backend.commands)
        await app.bridge.close()
    run(check())


def test_snapshot_retry_on_next_mask_write(backend, monkeypatch):
    async def check():
        setup(backend, monkeypatch)
        backend.snapshot_fails = True
        assert (await app.mask_create('subject'))['error']['code'] == 'SNAPSHOT_FAILED'
        backend.snapshot_fails = False
        assert 'mask_id' in await app.mask_create('subject')
        assert len([c for c, _ in backend.commands if c == 'snapshot_create']) == 2
        await app.bridge.close()
    run(check())


def test_selected_photo_session_owns_its_masks(backend, monkeypatch):
    async def check():
        setup(backend, monkeypatch)
        first = (await app.mask_create('subject'))['mask_id']
        backend.photo_id = 'photo-2'
        assert 'mask_id' in await app.mask_create('sky')
        backend.photo_id = 'photo-1'
        assert 'error' not in await app.mask_set(first, {'Exposure': .123})
        assert (await app.mask_delete(first))['deleted'] == first
        await app.bridge.close()
    run(check())


@pytest.mark.parametrize('orientation', ['AB', 'BC', 'CD', 'DA'])
@pytest.mark.parametrize('angle', [0, 37])
def test_gradient_geometry_transforms(backend, monkeypatch, orientation, angle):
    async def check():
        setup(backend, monkeypatch)
        backend.settings.update(orientation=orientation, CropLeft=.1, CropTop=.2, CropRight=.9, CropBottom=.7)
        result = await app.add_light('linear', .4, .5, size=.4, angle=angle, feather=0)
        assert 'mask_id' in result, result
        component = backend.settings['MaskGroupBasedCorrections'][-1]['CorrectionMasks'][0]
        dx, dy = .002 * math.cos(math.radians(angle)), .002 * math.sin(math.radians(angle))
        full = app.sensor_point(.4-dx, .5-dy, backend.settings)
        zero = app.sensor_point(.4+dx, .5+dy, backend.settings)
        assert (component['FullX'], component['FullY']) == pytest.approx(full)
        assert (component['ZeroX'], component['ZeroY']) == pytest.approx(zero)
        assert full != zero
        result = await app.add_light('radial', .4, .5, size=.4, angle=37)
        assert 'mask_id' in result, result
        component = backend.settings['MaskGroupBasedCorrections'][-1]['CorrectionMasks'][0]
        widths = sorted([component['Right'] - component['Left'], component['Bottom'] - component['Top']])
        assert widths == pytest.approx([.4 * .5, .4 * .8])
        assert component['Angle'] == 0
        await app.bridge.close()
    run(check())


def test_failed_delete_keeps_ownership(backend, monkeypatch):
    async def check():
        setup(backend, monkeypatch)
        ident = (await app.mask_create('subject'))['mask_id']
        backend.mask_delete_fails = True
        assert (await app.mask_delete(ident))['error']['code'] == 'MASK_DELETE_FAILED'
        assert ident in session.latest(backend.catalog_path, backend.photo_id)[1]['tool_masks']
        assert any(mask['CorrectionID'] == ident for mask in backend.settings['MaskGroupBasedCorrections'])
        await app.bridge.close()
    run(check())


def test_default_radial_is_axis_aligned_box(backend, monkeypatch):
    async def check():
        setup(backend, monkeypatch)
        backend.settings.update(orientation='AB')
        assert 'mask_id' in await app.add_light('radial', .25, .25, size=.2)
        component = backend.settings['MaskGroupBasedCorrections'][-1]['CorrectionMasks'][0]
        assert component['Angle'] == 0
        box = [component[k] for k in ('Left', 'Right', 'Top', 'Bottom')]
        assert box == pytest.approx([.15, .35, .15, .35])
        entry = backend.settings['MaskGroupBasedCorrections'][-1]
        assert 'LocalTemperature' not in entry and 'LocalTint' not in entry and 'LocalExposure2012' not in entry
        await app.bridge.close()
    run(check())


def test_rejected_mask_set_does_not_mark_masks_touched(backend, monkeypatch):
    async def check():
        setup(backend, monkeypatch)
        result = await app.mask_set('missing-mask', {'Exposure': .5})
        assert result['error']['code'] == 'MASK_NOT_FOUND'
        found = session.latest(backend.catalog_path, backend.photo_id)
        assert not found or not found[1].get('masks_touched')
        await app.bridge.close()
    run(check())


def test_mask_set_waits_for_lr_commit_before_light(backend, monkeypatch):
    # Real LrC 13: controller edits land in develop settings ~2-3 s late and overwrite masks written meanwhile
    async def check():
        setup(backend, monkeypatch)
        backend.commit_lag_s = .5
        ident = (await app.mask_create('subject'))['mask_id']
        result = await app.mask_set(ident, {'Exposure': 1, 'Hue': 12.247})
        assert result['values']['local_Hue'] == 12.24
        assert 'mask_id' in await app.add_light('radial', .25, .25, exposure=1)
        await asyncio.sleep(.6)
        masks = (await app.bridge.call('get_settings', photo_id=backend.photo_id))['MaskGroupBasedCorrections']
        assert len(masks) == 2 and masks[0]['params'] == {'local_Exposure': 1, 'local_Hue': 12.24}
        assert (await app.revert_last())['masks_restored'] == '100%'
        await app.bridge.close()
    run(check())


@pytest.mark.parametrize('name,lo,hi', [
    ('Hue', -180, 180), ('Whites', -100, 100), ('Blacks', -100, 100),
    ('Texture', -100, 100), ('Amount', 0, 200),
])
def test_new_local_params(backend, monkeypatch, name, lo, hi):
    async def check():
        setup(backend, monkeypatch)
        ident = (await app.mask_create('subject'))['mask_id']
        for value in (lo, hi, 12.247):
            result = await app.mask_set(ident, {name: value})
            assert abs(result['values'][app.LOCAL_PARAMS[name][0]] - value) <= .01
        count = len(backend.commands)
        for value in (lo - 1, hi + 1, float('nan'), True):
            assert (await app.mask_set(ident, {name: value}))['error']['code'] == 'INVALID_ARGUMENT'
        assert (await app.mask_set(ident, {'unknown': 1}))['error']['code'] == 'INVALID_ARGUMENT'
        assert len(backend.commands) == count
        await app.bridge.close()
    run(check())


@pytest.mark.lr
def test_real_local_params(monkeypatch):
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1':
        pytest.skip('Set LRSM_TEST_ALLOW_WRITES=1 in a disposable test catalog')
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge())
        start = time.monotonic()
        ident = None
        try:
            photo = await app.selected()
            created = await app.mask_create('subject')
            assert 'mask_id' in created, created
            ident = created['mask_id']
            params = {'Hue': 12.24, 'Whites': 12.24, 'Blacks': -12.24, 'Texture': 12.24, 'Amount': 120.24}
            result = await app.mask_set(ident, params)
            assert 'error' not in result, result
            for name, value in params.items():
                assert abs(result['values'][app.LOCAL_PARAMS[name][0]] - value) <= .01 + 1e-9
            assert await app.stable_settings(photo['photo_id'])
            pause = time.monotonic()
            input('Kiểm tra panel Masking rồi nhấn Enter: ')
            start += time.monotonic() - pause
        finally:
            if ident:
                assert (await app.mask_delete(ident)).get('deleted') == ident
            await app.bridge.close()
        assert time.monotonic() - start <= 20
    run(check())


def test_mask_range_creates_owned_mask_without_probe(backend, monkeypatch):
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        assert (await app.mask_range('hue', .5, .5))['error']['code'] == 'INVALID_ARGUMENT'
        assert (await app.mask_range('color', 1.5, .5))['error']['code'] == 'INVALID_ARGUMENT'
        original = backend.settings.get('MaskGroupBasedCorrections', [])
        assert (await app.mask_range('color', .5, .5, within={'kind': 'oval', 'x': .5, 'y': .5})
                )['error']['code'] == 'INVALID_ARGUMENT'
        for kind, within in (('color', None), ('luminance', None),
                             ('color', {'kind': 'linear', 'x': .5, 'y': .7, 'angle': -90})):
            image, text = await app.mask_range(kind, .3, .7, within=within)
            result = json.loads(text.text)
            assert image.type == 'image' and result['mask_id'] and 'at_point' in result, result
            assert len(result['sample_lab']) == 3
        masks = backend.settings['MaskGroupBasedCorrections']
        ranges = [m for m in masks if m['CorrectionMasks'][0]['What'] == 'Mask/RangeMask']
        assert [m['CorrectionMasks'][0]['CorrectionRangeMask']['Type'] for m in ranges] == [1, 2, 1]
        # "within" is stored the way LR stores an intersection: subtract the inverted region.
        limit = ranges[2]['CorrectionMasks'][1]
        assert (limit['What'], limit['MaskBlendMode'], limit['MaskValue'], limit['MaskInverted']) == (
            'Mask/Gradient', 1, 0, True)
        # The temporary darkening used to measure coverage must not stay on the photo.
        assert all('LocalExposure2012' not in m for m in ranges)
        c1, c2, c3 = app.range_sample([55, 20, 10])
        assert .5 < c1 < .6 and c2 > .7 and c3 > .6
        assert (await app.revert_last(confirm=True))['masks_restored'] == '100%'
        assert backend.settings.get('MaskGroupBasedCorrections', []) == original
        await app.bridge.close()
    asyncio.run(check())


@pytest.mark.lr
def test_real_mask_range():
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1':
        pytest.skip('Set LRSM_TEST_ALLOW_WRITES=1')

    async def check():
        made = False
        try:
            name = (await app.selected()).get('file_name', '')
            if 'd14_1' not in name:
                pytest.skip(f'Chọn d14_1.jpg trong Develop (đang chọn {name})')
            # d14_1: brick floor bottom centre, wooden column left, bright doorway centre.
            for kind, x, y in (('color', .5, .93), ('color', .1, .55), ('luminance', .5, .45)):
                started = time.monotonic()
                result = await app.mask_range(kind, x, y)
                result = json.loads(result[1].text) if isinstance(result, list) else result
                made = made or 'mask_id' in result
                print(kind, (x, y), round(time.monotonic() - started, 1), 's', result, flush=True)
                assert 'mask_id' in result, result
            input('Xem panel Masking: 3 mask Range mới; bật Show Overlay từng mask, xem có đúng sàn / cột / vùng sáng '
                  'không. Nhấn Enter: ')
        finally:
            if made:
                reverted = await app.revert_last(confirm=True)
                print('Kết quả hoàn tác:', reverted, flush=True)
                assert reverted['masks_restored'] == '100%'
            await app.bridge.close()
    asyncio.run(check())


def test_mask_owned_adopts_masks_made_after_the_session_started():
    data = {'tool_masks': ['tool-1'], 'start_settings': {'MaskGroupBasedCorrections': [{'CorrectionID': 'user-1'}]}}
    assert app.mask_owned(data, 'tool-1') and app.mask_owned(data, 'ui-face-skin')
    assert not app.mask_owned(data, 'user-1')


def test_mask_person_builds_people_parts_from_subject(backend, monkeypatch):
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        assert (await app.mask_person(['nose']))['error']['code'] == 'INVALID_ARGUMENT'
        assert (await app.mask_person([]))['error']['code'] == 'INVALID_ARGUMENT'
        original = copy.deepcopy(backend.settings.get('MaskGroupBasedCorrections', []))
        monkeypatch.setattr(app, 'press_update_ai_settings', lambda: False)  # LR window not in front
        result = await app.mask_person(['facial_skin', 'lips'])
        assert set(result['masks']) == {'facial_skin', 'lips'} and result['ai_masks_pending'] == 2, result
        assert 'Update' in result['hint']
        masks = backend.settings['MaskGroupBasedCorrections']
        parts = [m['CorrectionMasks'][0] for m in masks if m['CorrectionID'] in result['masks'].values()]
        # People parts: subject's image component, no digest (LR rebuilds it), category per part.
        assert [(p['MaskSubType'], p['MaskSubCategoryID'], 'MaskDigest' in p) for p in parts] == [
            (0, 2, False), (0, 6, False)]
        assert len(masks) == len(original) + 2  # the temporary subject mask is gone
        assert not (await app.mask_set(result['masks']['lips'], {'Saturation': -20})).get('error')
        assert (await app.revert_last(confirm=True))['masks_restored'] == '100%'
        assert backend.settings.get('MaskGroupBasedCorrections', []) == original

        def update():  # what Ctrl+Alt+U makes LR do: build every pending AI part
            for entry in backend.settings.get('MaskGroupBasedCorrections', []):
                for part in entry.get('CorrectionMasks') or []:
                    part.setdefault('MaskDigest', 'built')
            return True
        monkeypatch.setattr(app, 'press_update_ai_settings', update)
        result = await app.mask_person(['hair'])
        assert result['ai_masks_pending'] == 0 and result['hint'] is None, result
        assert (await app.revert_last(confirm=True))['masks_restored'] == '100%'
        # Update runs but LR finds no person: the empty parts are removed and the caller is told to fall back.
        monkeypatch.setattr(app, 'press_update_ai_settings', lambda: True)
        real_sleep = asyncio.sleep
        monkeypatch.setattr(app.asyncio, 'sleep', lambda *_: real_sleep(0))
        before = copy.deepcopy(backend.settings.get('MaskGroupBasedCorrections', []))
        result = await app.mask_person(['facial_skin'])
        assert result['error']['code'] == 'PEOPLE_UNAVAILABLE', result
        assert backend.settings.get('MaskGroupBasedCorrections', []) == before
        await app.bridge.close()
    asyncio.run(check())


@pytest.mark.lr
def test_real_mask_person():
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1':
        pytest.skip('Set LRSM_TEST_ALLOW_WRITES=1')

    async def check():
        made = False
        try:
            result = await app.mask_person(['facial_skin', 'lips', 'hair', 'clothes'])
            print('mask_person:', result, flush=True)
            made = 'masks' in result
            assert made, result
            assert result['ai_masks_pending'] == 0, 'Ctrl+Alt+U did not reach Lightroom'
            for part, ident in result['masks'].items():
                assert not (await app.mask_set(ident, {'Exposure': -1})).get('error'), part
            input('Kiểm tra da mặt, môi, tóc, áo đều tối đi (không cần bấm Update). Nhấn Enter: ')
            settings = await app.bridge.call('get_settings', photo_id=(await app.selected())['photo_id'])
            print('ai_masks_pending after Update:', app.ai_pending(settings), flush=True)
            assert app.ai_pending(settings) == 0
        finally:
            if made:
                reverted = await app.revert_last(confirm=True)
                print('Kết quả hoàn tác:', reverted, flush=True)
                assert reverted['masks_restored'] == '100%'
            await app.bridge.close()
    asyncio.run(check())

