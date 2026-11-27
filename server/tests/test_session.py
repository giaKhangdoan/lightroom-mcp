import time

from lr_style_mcp import session


def test_session_round_trip_and_identity(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    path, data = session.create('one.lrcat', {'photo_id': 'a', 'file_name': 'same.jpg'}, {'Exposure2012': 0})
    data['written_keys'] = ['Exposure2012']
    data['last_written_settings'] = {'Exposure2012': 1}
    session.save(path, data)
    assert session.latest('one.lrcat', 'a') == (path, data)
    assert session.latest('other.lrcat', 'a') is None
    assert session.latest('one.lrcat', 'b') is None
    assert not session.differences({'Exposure2012': 1.004}, data['last_written_settings'],
                                   {'Exposure2012': {'step': 0.01}})
    assert session.differences({'Exposure2012': 1.006}, data['last_written_settings'],
                               {'Exposure2012': {'step': 0.01}}) == ['Exposure2012']
    data['status'] = 'reverted'
    session.save(path, data)
    assert session.latest('one.lrcat', 'a') is None


def test_match_revert_and_manual_edit(backend, monkeypatch, tmp_path):
    import asyncio
    import json
    from PIL import Image
    from lr_style_mcp import server as app
    from lr_style_mcp.bridge import Bridge
    from pathlib import Path

    async def run():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        monkeypatch.setattr(app, 'TEMP', tmp_path)
        gains = json.loads((Path(__file__).parent / 'data' / 'gains-toy.json').read_text(encoding='utf-8'))
        monkeypatch.setattr(app, 'load_gains', lambda pv: gains)
        ref = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (100, 110, 120)).save(ref)
        before = backend.settings.copy()
        result = await app.match_style(str(ref), time_budget_s=10)
        assert 'stop_reason' in result, result
        assert result['snapshot']
        assert (await app.lr_status())['latest_session']['status'] == 'done'
        backend.settings['Exposure2012'] = 0.8
        assert (await app.revert_last())['error']['code'] == 'NEEDS_CONFIRM'
        assert (await app.revert_last(True))['restored'] == '100%'
        for key in before:
            if key != 'Exposure2012':
                assert backend.settings[key] == before[key]
        await app.bridge.close()
    asyncio.run(run())


def setup_match(backend, monkeypatch, tmp_path):
    import json
    import numpy as np
    from PIL import Image
    from pathlib import Path
    from lr_style_mcp import server as app
    from lr_style_mcp.bridge import Bridge
    from toy_render import toy_render
    from scenes import make_scenes
    backend.scene = make_scenes(seed=41, size=256, include_real=False)['portrait']
    backend.is_raw = False
    monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
    monkeypatch.setattr(app, 'TEMP', tmp_path)
    gains = json.loads((Path(__file__).parent / 'data' / 'gains-toy.json').read_text(encoding='utf-8'))
    monkeypatch.setattr(app, 'load_gains', lambda pv: gains)
    ref = tmp_path / 'reference.jpg'
    Image.fromarray(np.uint8(np.clip(toy_render(backend.scene, {'IncrementalTemperature': 50, 'SplitToningHighlightHue': 60,
                                                  'SplitToningHighlightSaturation': 40}), 0, 1) * 255)).save(ref, quality=95)
    return app, ref



def trace_best(app, monkeypatch):
    import copy
    seen = []
    original = app.match
    def traced(*args, **kwargs):
        callback = kwargs['on_best']
        def on_best(settings, fp):
            seen.append(copy.deepcopy(settings))
            callback(settings, fp)
        kwargs['on_best'] = on_best
        return original(*args, **kwargs)
    monkeypatch.setattr(app, 'match', traced)
    return seen


def assert_best_applied(backend, best, photo_id):
    table = backend.keys['keys']
    expected = {key: value for key, value in best.items() if key in table}
    actual = {key: backend.photos[photo_id].get(key, table[key]['default']) for key in expected}
    assert not session.differences(actual, expected, table)

def test_invalid_budget_and_old_pv(backend, monkeypatch, tmp_path):
    import asyncio
    app, ref = setup_match(backend, monkeypatch, tmp_path)
    async def run():
        for budget in (5, 200):
            assert (await app.match_style(str(ref), time_budget_s=budget))['error']['code'] == 'INVALID_ARGUMENT'
        backend.old_pv = True
        assert (await app.match_style(str(ref)))['error']['code'] == 'OLD_PROCESS_VERSION'
        assert not [x for x in backend.commands if x[0] == 'set_settings']
        await app.bridge.close()
    asyncio.run(run())


def test_snapshot_failure_and_unwritable_recovery(backend, monkeypatch, tmp_path):
    import asyncio
    from lr_style_mcp import session
    app, ref = setup_match(backend, monkeypatch, tmp_path)
    backend.snapshot_fails = True
    async def run():
        result = await app.match_style(str(ref), time_budget_s=10)
        assert result['snapshot'] is False, result
        before = len([x for x in backend.commands if x[0] == 'set_settings'])
        def fail(*args):
            raise OSError('disk full')
        monkeypatch.setattr(session, 'create', fail)
        assert (await app.match_style(str(ref), time_budget_s=10))['error']['code'] == 'RECOVERY_WRITE_FAILED'
        assert len([x for x in backend.commands if x[0] == 'set_settings']) == before
        await app.bridge.close()
    asyncio.run(run())


def test_revert_keys_defaults_and_identity(backend, monkeypatch, tmp_path):
    import asyncio
    import copy
    from lr_style_mcp import session
    app, _ = setup_match(backend, monkeypatch, tmp_path)
    async def run():
        await app.bridge.call('ping')
        start = backend.settings.copy()
        start.pop('Exposure2012')
        path, data = session.create('test.lrcat', {'photo_id': 'photo-1', 'file_name': 'same.jpg'}, start)
        data['written_keys'] = ['Exposure2012', 'Contrast2012', 'Shadows2012', 'Whites2012', 'Blacks2012']
        backend.settings.update(Exposure2012=1, Contrast2012=15, Shadows2012=12, Whites2012=8,
                                Blacks2012=-7, Highlights2012=40)
        untouched = copy.deepcopy({k: v for k, v in backend.settings.items() if k not in data['written_keys']})
        data['last_written_settings'] = backend.settings.copy()
        session.save(path, data)
        backend.catalog_path = 'different.lrcat'
        assert (await app.revert_last())['error']['code'] == 'NO_SESSION'
        backend.catalog_path = 'test.lrcat'
        backend.photo_id = 'photo-2'
        backend.settings = backend.photos['photo-2']
        assert (await app.revert_last())['error']['code'] == 'NO_SESSION'
        backend.photo_id = 'photo-1'
        backend.settings = backend.photos['photo-1']
        result = await app.revert_last()
        assert result['restored'] == '100%', result
        writes = [args for cmd, args in backend.commands if cmd == 'set_settings']
        assert writes[-1]['settings'] == {key: start.get(key, backend.keys['keys'][key]['default'])
                                          for key in data['written_keys']}
        assert {k: v for k, v in backend.settings.items() if k not in data['written_keys']} == untouched
        await app.bridge.close()
    asyncio.run(run())


def test_manual_edit_creates_new_write_session(backend, monkeypatch, tmp_path):
    import asyncio
    from lr_style_mcp import session
    app, ref = setup_match(backend, monkeypatch, tmp_path)
    async def run():
        assert (await app.match_style(str(ref), time_budget_s=10)).get('error') is None
        old_path, old = session.latest('test.lrcat', 'photo-1')
        backend.settings['Contrast2012'] = 20
        assert 'error' not in await app.lr_set_settings({'Exposure2012': 2})
        new_path, new = session.latest('test.lrcat', 'photo-1')
        assert new_path != old_path and new['start_settings']['Contrast2012'] == 20
        assert len([cmd for cmd, _ in backend.commands if cmd == 'snapshot_create']) == 2
        assert old['start_settings']['Contrast2012'] == 0
        await app.bridge.close()
    asyncio.run(run())


def test_target_changed_does_not_write_new_photo(backend, monkeypatch, tmp_path):
    import asyncio
    app, ref = setup_match(backend, monkeypatch, tmp_path)
    backend.switch_target_after_n = 10
    best = trace_best(app, monkeypatch)
    async def run():
        result = await app.match_style(str(ref), time_budget_s=10)
        assert result['stop_reason'] == 'TARGET_CHANGED', result
        status = await app.lr_status()
        assert status['selected_photo']['photo_id'] == 'photo-2'
        assert status['latest_session']['report']['stop_reason'] == 'TARGET_CHANGED'
        assert all(args['photo_id'] == 'photo-1' for cmd, args in backend.commands if cmd == 'set_settings')
        assert best
        assert_best_applied(backend, best[-1], 'photo-1')
        await app.bridge.close()
    asyncio.run(run())


def test_export_failure_preserves_best(backend, monkeypatch, tmp_path):
    import asyncio
    app, ref = setup_match(backend, monkeypatch, tmp_path)
    backend.export_fails_on = 5
    best = trace_best(app, monkeypatch)
    async def run():
        result = await app.match_style(str(ref), time_budget_s=20)
        assert result['stop_reason'] == 'export_failed', result
        assert backend.render_count == 5
        assert result['evaluations'] == 4
        assert best
        assert_best_applied(backend, best[-1], 'photo-1')
        assert (await app.lr_status())['latest_session']['status'] == 'done'
        await app.bridge.close()
    asyncio.run(run())


def test_busy_and_cancel_notification(backend, monkeypatch, tmp_path):
    import anyio
    from mcp import ClientSession, types
    from mcp.shared.memory import create_client_server_memory_streams
    from lr_style_mcp import session
    app, ref = setup_match(backend, monkeypatch, tmp_path)
    backend.render_delay_s = 0.25
    async def run():
        async with create_client_server_memory_streams() as (client_streams, server_streams):
            async with anyio.create_task_group() as group:
                low = app.server._lowlevel_server
                group.start_soon(low.run, *server_streams, low.create_initialization_options())
                async with ClientSession(*client_streams) as client:
                    await client.initialize()
                    async def call():
                        try:
                            await client._dispatcher.send_raw_request('tools/call',
                                {'name': 'match_style', 'arguments': {'reference_path': str(ref)}},
                                {'request_id': 'match-cancel'})
                        except Exception:
                            pass
                    group.start_soon(call)
                    with anyio.fail_after(15):
                        while not any(cmd == 'render_preview' for cmd, _ in backend.commands):
                            await anyio.sleep(0.02)
                    assert (await app.lr_set_settings({'Exposure2012': 1}))['error']['code'] == 'BUSY'
                    await client.send_notification(types.CancelledNotification(
                        params=types.CancelledNotificationParams(requestId='match-cancel')))
                    with anyio.fail_after(2):
                        while app.operation_lock.locked():
                            await anyio.sleep(0.02)
                    path, data = session.latest('test.lrcat', 'photo-1')
                    assert data['status'] == 'done' and data['report']['stop_reason'] == 'cancelled'
                    count = len(backend.commands)
                    await anyio.sleep(0.3)
                    assert len(backend.commands) == count
                group.cancel_scope.cancel()
        await app.bridge.close()
    anyio.run(run)


def test_t4_through_fake(backend, monkeypatch, tmp_path):
    import asyncio
    import numpy as np
    from PIL import Image
    from scenes import make_scenes, gray_patch_masks
    from toy_render import toy_render, _lab_to_srgb
    from lr_style_mcp.imaging import srgb_to_lab, load_image
    app, ref_path = setup_match(backend, monkeypatch, tmp_path)
    scenes = make_scenes(seed=41, size=256, include_real=False)
    reference = toy_render(scenes['sky'], {'IncrementalTemperature': 50, 'SplitToningHighlightHue': 60,
                                           'SplitToningHighlightSaturation': 40})
    Image.fromarray(np.uint8(reference * 255)).save(ref_path, quality=100)
    linear = scenes['portrait']
    srgb = np.where(linear <= 0.0031308, linear * 12.92, 1.055 * linear ** (1 / 2.4) - 0.055)
    lab = srgb_to_lab(srgb)
    lab[..., 2] += 3
    srgb = _lab_to_srgb(lab)
    backend.scene = np.where(srgb <= 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055) ** 2.4)
    async def run():
        start = app.analyze(load_image_from_rgb(toy_render(backend.scene, backend.settings)))
        result = await app.match_style(str(ref_path))
        assert result.get('error') is None, result
        actual = toy_render(backend.scene, backend.settings)
        mask = gray_patch_masks(actual.shape[:2])[4]
        error_b = abs(float(np.median(srgb_to_lab(actual)[mask, 2]) -
                            np.median(srgb_to_lab(reference)[mask, 2])))
        final = app.analyze(load_image_from_rgb(actual))
        assert error_b <= 3, error_b
        assert abs(final.median_l - start.median_l) <= 5
        assert result['highlight_tint']['reference']['confidence'] >= 0
        assert result['highlight_tint']['result']['confidence'] >= 0
        assert all(k in result for k in ('changed', 'slider_count', 'before', 'after', 'evaluations',
                                          'elapsed', 'stop_reason', 'bounds_hit', 'brightness_limit_hit'))
        await app.bridge.close()
    asyncio.run(run())


def load_image_from_rgb(rgb):
    from lr_style_mcp.imaging import ImageData
    return ImageData(rgb, False, (), rgb.shape[:2])


def test_readback_journaled_before_each_render(backend, monkeypatch, tmp_path):
    import asyncio
    from lr_style_mcp import session
    app, ref = setup_match(backend, monkeypatch, tmp_path)
    original = app.bridge.call
    checks = []
    async def call(command, **kwargs):
        if command == 'render_preview':
            _, data = session.latest('test.lrcat', 'photo-1')
            assert data['last_written_settings'] == backend.settings
            checks.append(True)
        return await original(command, **kwargs)
    monkeypatch.setattr(app.bridge, 'call', call)
    async def run():
        result = await app.match_style(str(ref), time_budget_s=20)
        assert len(checks) == result['evaluations'] and len(checks) > 1
        await app.bridge.close()
    asyncio.run(run())



def test_existing_masks_and_overridden_settings(backend, monkeypatch, tmp_path):
    import asyncio
    app, ref = setup_match(backend, monkeypatch, tmp_path)
    import json
    backend.settings['Contrast2012'] = 15
    backend.settings['SaturationAdjustmentRed'] = 20
    backend.settings['MaskGroupBasedCorrections'] = [{'id': 'mask-1'}, {'id': 'mask-2'}]
    masks = json.dumps(backend.settings['MaskGroupBasedCorrections'], ensure_ascii=False).encode()
    with ref.open('ab') as image:
        image.write(b'<x crs:SaturationAdjustmentRed="60"/>')
    async def run():
        result = await app.match_style(str(ref), time_budget_s=20)
        assert json.dumps(backend.settings['MaskGroupBasedCorrections'], ensure_ascii=False).encode() == masks
        assert result['changed']['SaturationAdjustmentRed'] == {'before': 20, 'after': 60, 'overridden': True}
        assert result['slider_count'] == len(result['changed'])
        assert 'Contrast2012' not in result['changed']
        assert all('MaskGroupBasedCorrections' not in args['settings']
                   for cmd, args in backend.commands if cmd == 'set_settings')
        await app.bridge.close()
    asyncio.run(run())


def test_deadline_with_slow_renders(backend, monkeypatch, tmp_path):
    import asyncio
    import time
    app, ref = setup_match(backend, monkeypatch, tmp_path)
    backend.render_delay_s = 3
    async def run():
        started = time.monotonic()
        result = await app.match_style(str(ref), time_budget_s=10)
        assert time.monotonic() - started <= 10
        assert result['stop_reason'] == 'time_budget', result
        await app.bridge.close()
    asyncio.run(run())


import pytest


@pytest.mark.lr
def test_real_match_and_revert(monkeypatch):
    import asyncio
    import os
    from pathlib import Path
    from lr_style_mcp import server as app
    from lr_style_mcp.bridge import Bridge
    reference = os.environ.get('LRSM_TEST_REFERENCE')
    if not reference or os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1':
        pytest.skip('Set LRSM_TEST_REFERENCE and LRSM_TEST_ALLOW_WRITES=1 for a test catalog')
    async def run():
        monkeypatch.setattr(app, 'bridge', Bridge())
        start = time.monotonic()
        result = await app.match_style(reference)
        assert result.get('error') is None, result
        assert time.monotonic() - start <= 45
        assert result['before'] is not None and result['after'] is not None
        assert (await app.revert_last())['restored'] == '100%'
        assert not list(Path(app.TEMP).glob('*.jpg'))
        await app.bridge.close()
    asyncio.run(run())


def test_cancel_over_stdio(backend, monkeypatch, tmp_path):
    import anyio
    import sys
    from pathlib import Path
    from mcp import ClientSession, types
    from mcp.client.stdio import stdio_client, StdioServerParameters
    from lr_style_mcp import session
    app, ref = setup_match(backend, monkeypatch, tmp_path)
    backend.render_delay_s = 0.25
    src = str(Path(__file__).resolve().parents[1] / 'src')
    gains = str(Path(__file__).parent / 'data' / 'gains-toy.json')
    script = ("import json\nfrom lr_style_mcp import bridge,server\n"
              "async def running(): return True\nbridge._lightroom_running=running\n"
              "server.load_gains=lambda pv: json.load(open(" + repr(gains) + ",encoding='utf8'))\n"
              "server.server.run(transport='stdio')\n")
    params = StdioServerParameters(command=sys.executable, args=['-c', script],
             env={'PYTHONPATH': src, 'LRSM_BRIDGE_FILE': str(backend.path), 'LOCALAPPDATA': str(tmp_path),
                  'TEMP': str(tmp_path), 'TMP': str(tmp_path)})
    async def run():
        async with stdio_client(params) as streams:
            async with ClientSession(*streams) as client:
                await client.initialize()
                async with anyio.create_task_group() as group:
                    async def call():
                        try:
                            await client._dispatcher.send_raw_request('tools/call',
                                {'name': 'match_style', 'arguments': {'reference_path': str(ref)}},
                                {'request_id': 'stdio-cancel'})
                        except Exception:
                            pass
                    group.start_soon(call)
                    with anyio.fail_after(20):
                        while not any(cmd == 'render_preview' for cmd, _ in backend.commands):
                            await anyio.sleep(.02)
                    await client.send_notification(types.CancelledNotification(
                        params=types.CancelledNotificationParams(requestId='stdio-cancel')))
                    with anyio.fail_after(2):
                        while True:
                            found = session.latest('test.lrcat', 'photo-1')
                            if found and found[1]['status'] == 'done':
                                break
                            await anyio.sleep(.02)
                    assert found[1]['report']['stop_reason'] == 'cancelled'
                    count = len(backend.commands)
                    await anyio.sleep(.3)
                    assert len(backend.commands) == count
                    group.cancel_scope.cancel()
    anyio.run(run)


def test_restart_after_process_killed(backend, monkeypatch, tmp_path):
    import asyncio
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path
    from lr_style_mcp import session
    app, ref = setup_match(backend, monkeypatch, tmp_path)
    backend.render_delay_s = 1
    initial = backend.settings.copy()
    gains = str(Path(__file__).parent / 'data' / 'gains-toy.json')
    script = ("import json\nfrom lr_style_mcp import bridge,server\n"
              "async def running(): return True\nbridge._lightroom_running=running\n"
              "server.load_gains=lambda pv: json.load(open(" + repr(gains) + ",encoding='utf8'))\n"
              "server.server.run(transport='stdio')\n")
    env = os.environ.copy()
    env.update(PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'src'), LRSM_BRIDGE_FILE=str(backend.path),
               LOCALAPPDATA=str(tmp_path), TEMP=str(tmp_path), TMP=str(tmp_path))
    process = subprocess.Popen([sys.executable, '-c', script], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, env=env)
    def send(value):
        process.stdin.write((json.dumps(value) + '\n').encode())
        process.stdin.flush()
    try:
        send({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
            'protocolVersion': '2025-03-26', 'capabilities': {}, 'clientInfo': {'name': 'test', 'version': '1'}}})
        send({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        send({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
              'params': {'name': 'match_style', 'arguments': {'reference_path': str(ref)}}})
        limit = time.monotonic() + 25
        while time.monotonic() < limit:
            found = session.latest('test.lrcat', 'photo-1')
            if (backend.render_count >= 2 and found and found[1]['written_keys'] and
                    found[1]['last_written_settings'] == backend.settings):
                break
            time.sleep(.02)
        else:
            raise AssertionError('No saved evaluation before timeout')
    finally:
        process.kill()
        process.communicate(timeout=5)
    async def run():
        result = await app.revert_last()
        assert result['restored'] == '100%', result
        assert backend.settings == initial
        await app.bridge.close()
    asyncio.run(run())


def test_45_second_budget_with_three_second_renders(backend, monkeypatch, tmp_path):
    import asyncio
    import time
    app, ref = setup_match(backend, monkeypatch, tmp_path)
    backend.render_delay_s = 3
    async def run():
        started = time.monotonic()
        result = await app.match_style(str(ref), time_budget_s=45)
        assert time.monotonic() - started <= 45
        assert result['stop_reason'] == 'time_budget', result
        await app.bridge.close()
    asyncio.run(run())


def test_missing_reference_and_missing_source_do_not_write(backend, monkeypatch, tmp_path):
    import asyncio
    app, ref = setup_match(backend, monkeypatch, tmp_path)
    async def run():
        assert (await app.match_style(str(tmp_path / 'missing.jpg')))['error']['code'] == 'REF_NOT_FOUND'
        assert not any(cmd in ('set_settings', 'snapshot_create') for cmd, _ in backend.commands)
        backend.source_missing = True
        assert (await app.match_style(str(ref)))['error']['code'] == 'SOURCE_MISSING'
        assert not any(cmd in ('set_settings', 'snapshot_create') for cmd, _ in backend.commands)
        await app.bridge.close()
    asyncio.run(run())


def test_cleanup_old_sessions(tmp_path, monkeypatch):
    import os
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    photo = {'photo_id': 'a', 'file_name': 'a.jpg'}
    old, _ = session.create('catalog', photo, {})
    new, _ = session.create('catalog', photo, {})
    os.utime(old, (time.time() - 31 * 86400,) * 2)
    session.cleanup()
    assert not old.exists() and new.exists()


def test_end_to_end_exact_internal_deadline(backend, monkeypatch, tmp_path):
    import asyncio
    app, ref = setup_match(backend, monkeypatch, tmp_path)
    best = trace_best(app, monkeypatch)
    backend.render_delay_s = 3
    optimizer = app.match
    deadline, evaluation_ends, logical_time = [], [], []
    def capture(*args, **kwargs):
        deadline.append(args[6])
        def on_eval(settings):
            evaluation_ends.append(time.monotonic())
            if len(evaluation_ends) == 5:
                logical_time.append(deadline[0])
        kwargs['on_eval'] = on_eval
        kwargs['now'] = lambda: logical_time[0] if logical_time else time.monotonic()
        return optimizer(*args, **kwargs)
    monkeypatch.setattr(app, 'match', capture)
    dispatch = backend.dispatch
    def delay_last(message):
        if message['cmd'] == 'render_preview' and backend.render_count == 4:
            backend.render_delay_after = True
            backend.render_delay_s = lambda: max(0, deadline[0] - time.monotonic() - 0.24)
        return dispatch(message)
    backend.dispatch = delay_last
    async def run():
        start = time.monotonic()
        result = await app.match_style(str(ref), time_budget_s=45)
        elapsed = time.monotonic() - start
        assert result['stop_reason'] == 'time_budget', result
        assert elapsed <= 45
        assert len(backend.render_times) == 5
        assert len(evaluation_ends) == 5
        remaining = deadline[0] - evaluation_ends[-1]
        assert 0 <= remaining <= 0.25, remaining
        assert logical_time == deadline
        assert_best_applied(backend, best[-1], 'photo-1')
        await app.bridge.close()
    asyncio.run(run())


def test_growing_render_delays_respect_internal_deadline(backend, monkeypatch, tmp_path):
    import asyncio
    app, ref = setup_match(backend, monkeypatch, tmp_path)
    backend.render_delays_s = [0.1, 0.4, 1.8, 2.0]
    backend.render_delay_s = 2.0
    optimizer = app.match
    deadline, evaluation_ends = [], []
    def capture(*args, **kwargs):
        deadline.append(args[6])
        kwargs['on_eval'] = lambda settings: evaluation_ends.append(time.monotonic())
        return optimizer(*args, **kwargs)
    monkeypatch.setattr(app, 'match', capture)
    async def run():
        result = await app.match_style(str(ref), time_budget_s=10)
        assert result['stop_reason'] == 'time_budget', result
        assert len(backend.render_times) >= 3
        assert backend.render_times[2][1] - backend.render_times[2][0] > 1.61
        assert len(evaluation_ends) == result['evaluations']
        assert all(end <= deadline[0] for end in evaluation_ends)
        assert all(end <= deadline[0] for _, end in backend.render_times)
        await app.bridge.close()
    asyncio.run(run())


def test_invalid_match_params_before_session(backend, monkeypatch, tmp_path):
    import asyncio
    app, ref = setup_match(backend, monkeypatch, tmp_path)
    async def run():
        for raw in ('{"invalid": 1}', '{"skin_weight": ' + '9' * 400 + '}'):
            monkeypatch.setenv('LRSM_MATCH_PARAMS', raw)
            result = await app.match_style(str(ref))
            assert result['error']['code'] == 'INVALID_ARGUMENT'
            assert not backend.commands
        await app.bridge.close()
    asyncio.run(run())
