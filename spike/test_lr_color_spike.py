import asyncio
import json
from types import SimpleNamespace

import pytest
import lr_color_spike as spike


class FakeBridge:
    def __init__(self, curve=True, fail=False):
        entry = {'CorrectionID': 'one', 'RedCurve': ['0,0', '255,255'], 'ExtendedRedCurve': ['0,0', '255,255']} if curve else {'CorrectionID': 'one'}
        self.settings = {'MaskGroupBasedCorrections': [entry], 'Exposure2012': 0}
        self.fail = fail
        self.writes = 0

    async def call(self, command, **kwargs):
        import copy
        if command == 'ping':
            return {'catalog_path': 'test.lrcat'}
        if command == 'get_settings':
            return copy.deepcopy(self.settings)
        if command == 'masks_write':
            self.writes += 1
            self.settings['MaskGroupBasedCorrections'] = copy.deepcopy(kwargs['replace'])
            if self.fail and self.writes == 1:
                raise RuntimeError('render error')
            return {}
        raise AssertionError(command)

    async def close(self):
        pass


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(spike, 'OUT', tmp_path)
    monkeypatch.setenv('LRSM_TEST_ALLOW_WRITES', '1')
    async def selected():
        return {'photo_id': 'photo', 'file_name': 'd14_1.jpg'}
    monkeypatch.setattr(spike.app, 'selected', selected)
    return tmp_path


def test_parser_and_guard(setup, monkeypatch):
    args = spike.parser().parse_args(['s1', 'write', '--yes'])
    monkeypatch.delenv('LRSM_TEST_ALLOW_WRITES')
    with pytest.raises(SystemExit, match='LRSM_TEST_ALLOW_WRITES'):
        asyncio.run(spike.run_s1(args))


def test_s1_write_and_restore(setup, monkeypatch):
    bridge = FakeBridge()
    monkeypatch.setattr(spike.app, 'bridge', bridge)
    async def stable(pid, before=None):
        return await bridge.call('get_settings', photo_id=pid)
    monkeypatch.setattr(spike.app, 'stable_settings', stable)
    asyncio.run(spike.run_s1(SimpleNamespace(action='write', yes=True)))
    rows = [json.loads(line) for line in (setup / 's1.jsonl').read_text(encoding='utf-8').splitlines()]
    assert all(set(row) == {'timestamp', 'step', 'values', 'timings_ms'} for row in rows)
    assert [r['values']['match_pct'] for r in rows if r['step'] == 'write'] == [100, 100]
    assert rows[-1]['values']['restored_exact']
    assert bridge.settings['MaskGroupBasedCorrections'][0]['RedCurve'] == ['0,0', '255,255']


def test_s1_missing_curve(setup, monkeypatch, capsys):
    bridge = FakeBridge(curve=False)
    monkeypatch.setattr(spike.app, 'bridge', bridge)
    asyncio.run(spike.run_s1(SimpleNamespace(action='write', yes=True)))
    assert bridge.writes == 0
    assert 'không có' in capsys.readouterr().out


def test_s1_restores_after_error(setup, monkeypatch):
    bridge = FakeBridge(fail=True)
    monkeypatch.setattr(spike.app, 'bridge', bridge)
    async def stable(pid, before=None):
        return await bridge.call('get_settings', photo_id=pid)
    monkeypatch.setattr(spike.app, 'stable_settings', stable)
    with pytest.raises(RuntimeError, match='render error'):
        asyncio.run(spike.run_s1(SimpleNamespace(action='write', yes=True)))
    assert bridge.writes == 2
    assert json.loads((setup / 's1.jsonl').read_text(encoding='utf-8').splitlines()[-1])['values']['restored_exact']


def test_s2_guard_and_fields(setup, monkeypatch):
    args = spike.parser().parse_args(['s2', '--yes'])
    monkeypatch.delenv('LRSM_TEST_ALLOW_WRITES')
    with pytest.raises(SystemExit, match='LRSM_TEST_ALLOW_WRITES'):
        asyncio.run(spike.run_s2(args))
    assert spike.crop_fields({'CropAngle': 2, 'PerspectiveUpright': 1, 'Exposure2012': 4}) == {
        'CropAngle': 2, 'PerspectiveUpright': 1}


def test_s2_restores_snapshot_after_error(setup, monkeypatch):
    bridge = FakeBridge()
    calls = []
    original = bridge.call
    async def call(command, **kwargs):
        if command == 'snapshot_restore':
            calls.append(kwargs['snapshot_id'])
            return {}
        return await original(command, **kwargs)
    bridge.call = call
    monkeypatch.setattr(spike.app, 'bridge', bridge)
    monkeypatch.setattr(spike.app.session, 'latest_style_open', lambda *args: None)
    async def open_session(*args):
        return setup / 'session.json', {'snapshot_id': 'snapshot'}
    async def set_settings(*args):
        raise RuntimeError('write failed')
    async def stable(pid):
        return await bridge.call('get_settings', photo_id=pid)
    monkeypatch.setattr(spike.app, 'open_session', open_session)
    monkeypatch.setattr(spike.app, 'lr_set_settings', set_settings)
    monkeypatch.setattr(spike.app, 'stable_settings', stable)
    monkeypatch.setattr(spike.app, 'save_session', lambda *args: None)
    with pytest.raises(RuntimeError, match='write failed'):
        asyncio.run(spike.run_s2(SimpleNamespace(yes=True)))
    assert calls == ['snapshot']
    row = json.loads((setup / 's2.jsonl').read_text(encoding='utf-8').splitlines()[-1])
    assert row['step'] == 'restore' and row['values']['restored_exact']


def test_s2_records_all_steps_and_restores(setup, monkeypatch):
    import numpy as np
    bridge = FakeBridge()
    original = bridge.call
    async def call(command, **kwargs):
        if command == 'snapshot_restore':
            return {}
        return await original(command, **kwargs)
    bridge.call = call
    monkeypatch.setattr(spike.app, 'bridge', bridge)
    monkeypatch.setattr(spike.app.session, 'latest_style_open', lambda *args: None)
    async def open_session(*args):
        return setup / 'session.json', {'snapshot_id': 'snapshot'}
    async def set_settings(values):
        return {'readback': values}
    async def stable(pid):
        return await bridge.call('get_settings', photo_id=pid)
    async def render(photo, name):
        (setup / 's2').mkdir(exist_ok=True)
        return np.ones((4, 4, 3))
    async def light(*args, **kwargs):
        return {'mask_id': 'mask'}
    monkeypatch.setattr(spike.app, 'open_session', open_session)
    monkeypatch.setattr(spike.app, 'lr_set_settings', set_settings)
    monkeypatch.setattr(spike.app, 'stable_settings', stable)
    monkeypatch.setattr(spike.app, 'save_session', lambda *args: None)
    monkeypatch.setattr(spike.app, 'add_light', light)
    monkeypatch.setattr(spike, 'render_png', render)
    monkeypatch.setattr(spike, 'region_alpha', lambda *args: (np.full((4, 4), .5), {'area': .5}))
    asyncio.run(spike.run_s2(SimpleNamespace(yes=True)))
    rows = [json.loads(line) for line in (setup / 's2.jsonl').read_text(encoding='utf-8').splitlines()]
    settings = [r['values'] for r in rows if r['step'] == 'setting']
    assert [(s['key'], s['value']) for s in settings] == [
        ('CropAngle', 2), ('CropAngle', -2), ('CropAngle', 0), ('PerspectiveUpright', 1), ('PerspectiveUpright', 2),
        ('PerspectiveUpright', 3), ('PerspectiveUpright', 4), ('PerspectiveUpright', 5),
        ('PerspectiveUpright', 0), ('CropAngle', 2)]
    assert settings[-1]['gradient_midpoint_xy'] == [.5, .5]
    assert rows[-1]['values']['restored_exact']


def test_s2_stops_when_selection_changes(setup, monkeypatch):
    bridge = FakeBridge()
    writes = []
    original = bridge.call
    async def call(command, **kwargs):
        return {} if command == 'snapshot_restore' else await original(command, **kwargs)
    bridge.call = call
    monkeypatch.setattr(spike.app, 'bridge', bridge)
    monkeypatch.setattr(spike.app.session, 'latest_style_open', lambda *args: None)
    picks = iter([{'photo_id': 'photo', 'file_name': 'd14_1.jpg'}, {'photo_id': 'other', 'file_name': 'x'}])
    async def selected():
        return next(picks)
    async def open_session(*args):
        return setup / 'session.json', {'snapshot_id': 'snapshot'}
    async def set_settings(values):
        writes.append(values)
        return {}
    async def stable(pid):
        return await bridge.call('get_settings', photo_id=pid)
    monkeypatch.setattr(spike.app, 'selected', selected)
    monkeypatch.setattr(spike.app, 'open_session', open_session)
    monkeypatch.setattr(spike.app, 'lr_set_settings', set_settings)
    monkeypatch.setattr(spike.app, 'stable_settings', stable)
    monkeypatch.setattr(spike.app, 'save_session', lambda *args: None)
    monkeypatch.setattr(spike, 'INTERACTIVE', False)
    with pytest.raises(RuntimeError, match='TARGET_CHANGED'):
        asyncio.run(spike.run_s2(SimpleNamespace(yes=True)))
    assert writes == []


def test_gradient_band_angle():
    import numpy as np
    alpha = np.zeros((50, 50))
    for x in range(50):
        alpha[25 + round(x * np.tan(np.radians(10))) - 4, x] = .5
    band = spike.gradient_band(alpha)
    assert band['gradient_band_angle_deg'] == pytest.approx(10, abs=1)
    assert spike.gradient_band(np.zeros((4, 4)))['gradient_midpoint_xy'] is None


def test_restore_retries_after_reselect(setup, monkeypatch):
    calls = []
    async def call(command, **kwargs):
        calls.append(command)
        if command == 'snapshot_restore' and calls.count(command) == 1:
            raise spike.BridgeError('TARGET_CHANGED', 'other photo')
        return {}
    monkeypatch.setattr(spike.app, 'bridge', SimpleNamespace(call=call))
    async def stable(pid):
        return {}
    monkeypatch.setattr(spike.app, 'stable_settings', stable)
    monkeypatch.setattr('builtins.input', lambda prompt: '')
    asyncio.run(spike.spike_restore('s2', {'photo_id': 'p', 'file_name': 'a.jpg'}, {}, setup / 'x.json',
                                    {'snapshot_id': 's'}, final=False))
    assert calls.count('snapshot_restore') == 2
    monkeypatch.setattr(spike, 'INTERACTIVE', False)
    calls.clear()
    with pytest.raises(spike.BridgeError):
        asyncio.run(spike.spike_restore('s2', {'photo_id': 'p', 'file_name': 'a.jpg'}, {}, setup / 'x.json',
                                        {'snapshot_id': 's'}, final=False))
    row = json.loads((setup / 's2.jsonl').read_text(encoding='utf-8').splitlines()[-1])
    assert row['values']['restored_exact'] is False and 'error' in row['values']


def test_close_sessions_marks_later_sessions(setup, monkeypatch):
    saved = {}
    monkeypatch.setattr(spike.app, 'save_session', lambda path, data: saved.__setitem__(str(path), dict(data)))
    monkeypatch.setattr(spike.app.session, 'sessions_after',
                        lambda catalog, pid, started: [(setup / 'later.json', {'status': 'open'})])
    (setup / 'own.json').write_text(json.dumps({'status': 'open', 'extra': 1}), encoding='utf-8')
    data = {'catalog_path': 'c', 'photo_id': 'p', 'started_at': 1, 'spike': 's2'}
    spike.close_sessions(setup / 'own.json', data, exact=False)
    assert saved[str(setup / 'own.json')] == {'status': 'done', 'extra': 1, 'spike': 's2'}
    assert saved[str(setup / 'later.json')]['status'] == 'reverted'


def test_s7_skips_spike_sessions(setup, monkeypatch):
    monkeypatch.setattr(spike.app.session, 'directory', lambda: setup)
    data = {'catalog_path': 'test.lrcat', 'file_name': 'd14_1.jpg', 'started_at': 12, 'spike': 's6',
            'style': {'rounds': [{'settings': {'Exposure2012': .2}}]}}
    (setup / 'spike.json').write_text(json.dumps(data), encoding='utf-8')
    assert spike.last_phase22_session('test.lrcat', 'd14_1.jpg') is None


def test_s7_session_and_missing(setup, monkeypatch):
    monkeypatch.setattr(spike.app.session, 'directory', lambda: setup)
    data = {'catalog_path': 'test.lrcat', 'file_name': 'd14_1.jpg', 'started_at': 12,
            'style': {'rounds': [{'settings': {'Exposure2012': .2, 'MaskGroupBasedCorrections': []}}]}}
    (setup / 'sample.json').write_text(json.dumps(data), encoding='utf-8')
    found = spike.last_phase22_session('test.lrcat', 'd14_1.jpg')
    assert found[2]['Exposure2012'] == .2
    assert spike.last_phase22_session('test.lrcat', 'not-found.jpg') is None
    bridge = FakeBridge()
    monkeypatch.setattr(spike.app, 'bridge', bridge)
    monkeypatch.setattr(spike, 'last_phase22_session', lambda *args: None)
    asyncio.run(spike.run_s7(SimpleNamespace(yes=True)))
    rows = [json.loads(line) for line in (setup / 's7.jsonl').read_text(encoding='utf-8').splitlines()]
    assert len(rows) == 5 and all(row['values']['error'] == 'file phiên đã bị xoá' for row in rows)


def test_s7_replays_and_restores(setup, monkeypatch):
    import copy
    import numpy as np
    bridge = FakeBridge()
    bridge.keys = {'keys': {'Exposure2012': {}}}
    before = copy.deepcopy(bridge.settings)
    original = bridge.call
    async def call(command, **kwargs):
        if command == 'snapshot_restore':
            bridge.settings = copy.deepcopy(before)
            return {}
        return await original(command, **kwargs)
    async def set_settings(pid, values):
        bridge.settings.update(values)
        return {'failed': []}
    bridge.call, bridge.set_settings = call, set_settings
    monkeypatch.setattr(spike.app, 'bridge', bridge)
    monkeypatch.setattr(spike.app.session, 'latest_style_open', lambda *args: None)
    monkeypatch.setattr(spike, 'last_phase22_session', lambda catalog, name: (
        (12, setup / 'old.json', {'Exposure2012': .2, 'MaskGroupBasedCorrections': []})
        if name == 'd14_1.jpg' else None))
    async def open_session(*args):
        return setup / 'new.json', {'snapshot_id': 'snapshot'}
    async def stable(pid):
        return await bridge.call('get_settings', photo_id=pid)
    async def preview(*args):
        path = setup / 'preview.png'
        spike.Image.fromarray(np.full((4, 4, 3), 128, dtype=np.uint8)).save(path)
        return path
    monkeypatch.setattr(spike.app, 'open_session', open_session)
    monkeypatch.setattr(spike.app, 'stable_settings', stable)
    monkeypatch.setattr(spike.app, 'save_session', lambda *args: None)
    monkeypatch.setattr(spike.app, 'preview', preview)
    asyncio.run(spike.run_s7(SimpleNamespace(yes=True)))
    with np.load(setup / 's7' / 'p1.npz') as archive:
        assert archive['start_lab'].shape == (4, 4, 3)
        assert archive['final_lab'].shape == (4, 4, 3)
    rows = [json.loads(line) for line in (setup / 's7.jsonl').read_text(encoding='utf-8').splitlines()]
    assert any(row['step'] == 'restore' and row['values']['restored_exact'] for row in rows)
    assert bridge.settings == before


def test_spike_math():
    import numpy as np
    subject = np.array([[1, 1], [0, 0]])
    selected = np.array([[1, 0], [1, 1]])
    assert spike.coverage(selected, subject) == {'person_pct': 50, 'background_pct': 100}
    start = np.zeros((2, 2, 3)); start[..., 1] = 3; start[..., 2] = 4
    end = start + [2, 0, 1]
    result = spike.gain(start, end, subject.astype(bool), 2)
    assert result['delta_lab_c'][:3] == [2, 0, 1]
    assert result['gain_lab_c'][:3] == [1, 0, .5]
    assert result['delta_lab_c'][3] == pytest.approx(34 ** .5 - 5)
    assert spike.gain(start, end, np.zeros((2, 2), bool), 2) is None
    rows = [{'n': n, 'median_ms': {'a': ms, 'b': 1000}} for n, ms in [(4, 100), (6, 14000), (8, 15000)]]
    assert spike.mask_limit(rows) == 6
    assert spike.mask_limit([]) is None
    noisy = [{'n': n, 'median_ms': {'a': ms}} for n, ms in [(4, 100), (6, 16000), (8, 14000)]]
    assert spike.mask_limit(noisy) == 4


@pytest.fixture
def new_spikes(setup, monkeypatch):
    import copy
    import numpy as np
    bridge = FakeBridge()
    before = copy.deepcopy(bridge.settings)
    original = bridge.call
    counter = iter(range(100))
    async def call(command, **kwargs):
        if command == 'snapshot_restore':
            bridge.settings = copy.deepcopy(before)
            return {}
        if command == 'selection_state':
            return {'sources': ['test collection'], 'photo_id': 'photo'}
        if command == 'mask_create':
            ident = f'subject{next(counter)}'
            bridge.settings['MaskGroupBasedCorrections'].append(
                {'CorrectionID': ident, 'CorrectionMasks': [{'What': 'Mask/Image', 'MaskDigest': 'digest'}]})
            return {'mask_id': ident}
        return await original(command, **kwargs)
    bridge.call = call
    async def set_settings(pid, values):
        bridge.settings.update(values)
        return {'failed': []}
    bridge.set_settings = set_settings
    monkeypatch.setattr(spike.app, 'bridge', bridge)
    monkeypatch.setattr(spike.app.session, 'latest_style_open', lambda *args: None)
    async def open_session(*args):
        return setup / 'session.json', {'snapshot_id': 'snapshot'}
    async def stable(pid, before=None):
        return await bridge.call('get_settings', photo_id=pid)
    async def image(*args):
        target = setup / args[2]
        target.mkdir(parents=True, exist_ok=True)
        return np.full((4, 4, 3), .5)
    async def person(parts):
        ids = {}
        for part in parts:
            ident = f'{part}{next(counter)}'; ids[part] = ident
            bridge.settings['MaskGroupBasedCorrections'].append({'CorrectionID': ident, 'CorrectionMasks': []})
        return {'masks': ids, 'ai_masks_pending': 0}
    async def mask_range(*args, **kwargs):
        ident = f'range{next(counter)}'
        bridge.settings['MaskGroupBasedCorrections'].append({'CorrectionID': ident, 'CorrectionMasks': []})
        return {'mask_id': ident}
    monkeypatch.setattr(spike.app, 'open_session', open_session)
    monkeypatch.setattr(spike.app, 'stable_settings', stable)
    monkeypatch.setattr(spike.app, 'save_session', lambda *args: None)
    monkeypatch.setattr(spike.app, 'mask_person', person)
    monkeypatch.setattr(spike.app, 'mask_range', mask_range)
    async def mask_set(ident, params):
        return {'mask_id': ident, 'params': params}
    monkeypatch.setattr(spike.app, 'mask_set', mask_set)
    monkeypatch.setattr(spike.app, 'ai_pending', lambda x: 0)
    monkeypatch.setattr(spike, 'image', image)
    async def preview(*args):
        target = setup / 'preview.png'
        spike.Image.fromarray(np.full((4, 4, 3), 128, dtype=np.uint8)).save(target)
        return target
    monkeypatch.setattr(spike.app, 'preview', preview)
    monkeypatch.setattr(spike, 'region_alpha', lambda *args: (np.ones((4, 4)), {'area': 1.0}))
    monkeypatch.setattr(spike.app.style, '_skin', lambda lab: np.ones(lab.shape[:2], dtype=bool))
    return bridge, before


@pytest.mark.parametrize('name', ['s3', 's4', 's5', 's6'])
def test_new_spikes_restore_on_error(new_spikes, setup, monkeypatch, name):
    bridge, before = new_spikes
    async def fail(*args, **kwargs):
        raise RuntimeError('probe failed')
    if name == 's6':
        async def selected():
            return {'photo_id': 'photo', 'file_name': 'p09_IMG_6420.png'}
        monkeypatch.setattr(spike.app, 'selected', selected)
        monkeypatch.setattr(spike.app, 'style_compare', fail)
    else:
        monkeypatch.setattr(spike, 'write_masks', fail)
    with pytest.raises(RuntimeError, match='probe failed'):
        asyncio.run(getattr(spike, 'run_' + name)(SimpleNamespace(yes=True)))
    rows = [json.loads(line) for line in (setup / (name + '.jsonl')).read_text(encoding='utf-8').splitlines()]
    assert all(set(row) == {'timestamp', 'step', 'values', 'timings_ms'} for row in rows)
    assert rows[-1]['step'] == 'restore' and rows[-1]['values']['restored_exact']
    assert bridge.settings == before


def test_s3_records_timing_table(new_spikes, setup):
    asyncio.run(spike.run_s3(SimpleNamespace(yes=True)))
    rows = [json.loads(line) for line in (setup / 's3.jsonl').read_text(encoding='utf-8').splitlines()]
    measures = [row['values'] for row in rows if row['step'] == 'measurement']
    assert [m['n'] for m in measures] == [4, 6, 8, 10]
    assert len([r for r in rows if r['step'] == 'run']) == 12
    assert all(set(m['median_ms']) == {'masks_write', 'render_preview', 'get_settings'} for m in measures)
    assert all(m['json_bytes'] > 0 for m in measures)
    assert rows[-2]['values']['MASK_LIMIT'] == 10
    assert rows[-1]['values']['restored_exact']


def test_s4_and_s5_record_measurements(new_spikes, setup):
    asyncio.run(spike.run_s4(SimpleNamespace(yes=True)))
    asyncio.run(spike.run_s5(SimpleNamespace(yes=True)))
    s4 = [json.loads(line) for line in (setup / 's4.jsonl').read_text(encoding='utf-8').splitlines()]
    s5 = [json.loads(line) for line in (setup / 's5.jsonl').read_text(encoding='utf-8').splitlines()]
    assert [r['values']['variant'] for r in s4 if r['step'] == 'variant'] == ['subtract', 'inverted']
    assert len([r for r in s5 if r['step'] == 'gain']) == 6
    assert any(r['step'] == 'coverage_drift' for r in s5)
    assert s4[-1]['values']['restored_exact'] and s5[-1]['values']['restored_exact']


def test_s6_records_region_calls(new_spikes, setup, monkeypatch):
    bridge, _ = new_spikes
    original = bridge.call
    async def call(command, **kwargs):
        if command == 'region_render':
            return {'timings_ms': {'select': 42}, 'selected': {'error': None}}
        return await original(command, **kwargs)
    bridge.call = call
    async def selected():
        return {'photo_id': 'photo', 'file_name': 'p09_IMG_6420.png'}
    async def compare(*args, **kwargs):
        await bridge.call('region_render', photo_id='ref')
        return {'error': 'SELECTION_FAILED'}
    monkeypatch.setattr(spike.app, 'selected', selected)
    monkeypatch.setattr(spike.app, 'style_compare', compare)
    asyncio.run(spike.run_s6(SimpleNamespace(yes=True)))
    rows = [json.loads(line) for line in (setup / 's6.jsonl').read_text(encoding='utf-8').splitlines()]
    assert next(r for r in rows if r['step'] == 'region_render')['timings_ms']['select'] == 42
    assert next(r for r in rows if r['step'] == 'selection')['values']['before']['sources'] == ['test collection']
    assert rows[-1]['values']['restored_exact']


@pytest.mark.parametrize('name', ['s3', 's4', 's5', 's6'])
def test_new_spike_parser_and_guard(setup, monkeypatch, name):
    args = spike.parser().parse_args([name, '--yes'])
    monkeypatch.delenv('LRSM_TEST_ALLOW_WRITES')
    with pytest.raises(SystemExit, match='LRSM_TEST_ALLOW_WRITES'):
        asyncio.run(getattr(spike, 'run_' + name)(args))


def test_s6_three_round_zero_attempts(new_spikes, setup, monkeypatch):
    async def selected():
        return {'photo_id': 'photo', 'file_name': 'p09_IMG_6420.png'}
    async def compare(*args, **kwargs):
        return [SimpleNamespace(type='image'), SimpleNamespace(text='{"round": 0}')]  # MCP content on success
    monkeypatch.setattr(spike.app, 'selected', selected)
    monkeypatch.setattr(spike.app, 'style_compare', compare)
    asyncio.run(spike.run_s6(SimpleNamespace(yes=True)))
    rows = [json.loads(line) for line in (setup / 's6.jsonl').read_text(encoding='utf-8').splitlines()]
    attempts = [r for r in rows if r['step'] == 'attempt']
    assert len(attempts) == 3 and attempts[0]['values']['result'] == ['SimpleNamespace', '{"round": 0}']
    assert rows[-1]['values']['restored_exact']


def test_people_unavailable_uses_fallback(new_spikes, setup, monkeypatch):
    async def unavailable(parts):
        return {'error': {'code': 'PEOPLE_UNAVAILABLE'}}
    monkeypatch.setattr(spike.app, 'mask_person', unavailable)
    asyncio.run(spike.run_s3(SimpleNamespace(yes=True)))
    asyncio.run(spike.run_s5(SimpleNamespace(yes=True)))
    s3 = [json.loads(line) for line in (setup / 's3.jsonl').read_text(encoding='utf-8').splitlines()]
    s5 = [json.loads(line) for line in (setup / 's5.jsonl').read_text(encoding='utf-8').splitlines()]
    assert all(r['values']['people_fallback'] for r in s3 if r['step'] == 'measurement')
    assert next(r for r in s5 if r['step'] == 'skin_selection')['values']['method'] == 'range'


def test_s4_records_rejected_variant(new_spikes, setup, monkeypatch):
    original = spike.write_masks
    failed = False
    async def write(photo, masks):
        nonlocal failed
        if len(masks) > 1 and masks[-1].get('CorrectionName') == 'Spike' and not failed:
            failed = True
            raise spike.BridgeError('READBACK_FAILED', 'rejected')
        return await original(photo, masks)
    monkeypatch.setattr(spike, 'write_masks', write)
    asyncio.run(spike.run_s4(SimpleNamespace(yes=True)))
    rows = [json.loads(line) for line in (setup / 's4.jsonl').read_text(encoding='utf-8').splitlines()]
    variants = [r['values'] for r in rows if r['step'] == 'variant']
    assert variants[0]['error']['code'] == 'READBACK_FAILED'
    assert variants[1]['variant'] == 'inverted'
    assert rows[-1]['values']['restored_exact']
