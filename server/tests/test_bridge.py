import asyncio
import pytest

from lr_style_mcp.bridge import Bridge, BridgeError


def test_roundtrip_rounding_and_restart(backend):
    async def run():
        bridge = Bridge(backend.path)
        photo = await bridge.call('get_selected_photo')
        result = await bridge.set_settings(photo['photo_id'], {'Exposure2012': 0.123456,
                                            'ToneCurvePV2012': [0.1, 0.2, 254.8, 255.1]})
        assert result['readback']['Exposure2012'] == 0.12
        assert result['readback']['ToneCurvePV2012'] == [0, 0, 255, 255]
        await bridge.close()
        backend.restart()
        assert (await bridge.call('ping'))['catalog_allowed']
        await bridge.close()
    asyncio.run(run())


def test_wrong_token_and_catalog(backend):
    async def run():
        backend.wrong_token = True
        backend.restart()
        bridge = Bridge(backend.path)
        with pytest.raises(BridgeError, match='Unauthorized|UNAUTHORIZED') as exc:
            await bridge.call('ping')
        assert exc.value.code == 'UNAUTHORIZED'
        assert backend.settings['Exposure2012'] == 0
        backend.wrong_token = False
        backend.catalog_not_allowed = True
        backend.restart()
        with pytest.raises(BridgeError) as exc:
            await bridge.set_settings('photo-1', {'Exposure2012': 1})
        assert exc.value.code == 'CATALOG_NOT_ALLOWED'
        await bridge.close()
    asyncio.run(run())


@pytest.mark.lr
def test_real_ping():
    async def run():
        bridge = Bridge()
        assert (await bridge.call('ping'))['plugin_version']
        await bridge.close()
    asyncio.run(run())


def test_reconnect_after_plugin_restart(backend):
    async def run():
        bridge = Bridge(backend.path)
        await bridge.call('ping')
        backend.restart()
        await asyncio.sleep(0.1)
        assert (await bridge.call('ping'))['plugin_version'] == '0.4.0'
        await bridge.close()
    asyncio.run(run())


def test_missing_plugin_has_hint(tmp_path):
    async def run():
        bridge = Bridge(tmp_path / 'missing.json')
        with pytest.raises(BridgeError) as exc:
            await bridge.call('ping')
        assert exc.value.code == 'LR_NOT_CONNECTED' and exc.value.hint
    asyncio.run(run())


def test_second_client_does_not_interrupt_render(backend, tmp_path):
    async def run():
        first, second = Bridge(backend.path), Bridge(backend.path)
        await first.call('ping')
        backend.render_delay_s = 2
        render = asyncio.create_task(first.call('render_preview', photo_id='photo-1', long_edge=1024,
                                               out_dir=str(tmp_path)))
        await asyncio.sleep(0.2)
        with pytest.raises(BridgeError) as exc:
            await second.call('ping', timeout=1)
        assert exc.value.code == 'LR_BUSY'
        assert __import__('pathlib').Path((await render)['path']).is_file()
        await first.close()
        await second.close()
    asyncio.run(run())


def test_occupied_port_uses_bridge_file(backend):
    async def run():
        backend.port_taken = True
        backend.restart()
        bridge = Bridge(backend.path)
        assert (await bridge.call('ping'))['plugin_version']
        assert bridge.config['recv_port'] != backend.occupied_port
        await bridge.close()
    asyncio.run(run())


@pytest.mark.lr
def test_real_phase04_verification(request):
    import sys
    from pathlib import Path
    if request.config.getoption('capture') != 'no' or not sys.stdin.isatty():
        pytest.skip('Interactive verification requires a terminal and pytest -m lr -s')
    print('Interactive phase 04 verification: pytest -m lr -s is required.', flush=True)
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'spike'))
    try:
        from verify_plugin import verify_plugin
        assert verify_plugin() == 0
    finally:
        sys.path.pop(0)


def test_handshake_survives_response_rebind(backend):
    async def run():
        bridge = Bridge(backend.path)
        assert (await bridge.call('ping', timeout=2.5))['plugin_version'] == '0.4.0'
        await bridge.close()
    asyncio.run(run())


@pytest.mark.parametrize('backend', [pytest.param('fake', id='fake'),
                                     pytest.param('real', id='real', marks=pytest.mark.lr)], indirect=True)
def test_shared_read_protocol(backend):
    async def run():
        bridge = Bridge(backend.path)
        ping = await bridge.call('ping')
        photo = await bridge.call('get_selected_photo')
        settings = await bridge.call('get_settings', photo_id=photo['photo_id'])
        assert ping['keys']['keys'] and photo['photo_id'] and settings['ProcessVersion']
        await bridge.close()
    asyncio.run(run())


def test_readback_tolerance_per_element(backend):
    async def run():
        bridge = Bridge(backend.path)
        values = {'Exposure2012': 0.12, 'ToneCurvePV2012': [0, 0, 255, 255]}
        backend.readback_offset = 0.004
        result = await bridge.set_settings('photo-1', values)
        assert set(result['applied']) == set(values)
        backend.readback_offset = 0.51
        result = await bridge.set_settings('photo-1', values)
        assert not result['applied']
        assert {item['key'] for item in result['failed']} == set(values)
        await bridge.close()
    asyncio.run(run())


@pytest.mark.parametrize('flag,code', [('needs_develop', 'NEEDS_DEVELOP'),
                                     ('snapshot_not_found', 'SNAPSHOT_NOT_FOUND')])
def test_snapshot_errors(backend, flag, code):
    async def run():
        bridge = Bridge(backend.path)
        setattr(backend, flag, True)
        with pytest.raises(BridgeError) as exc:
            await bridge.call('snapshot_restore', photo_id='photo-1', snapshot_id='snapshot-1')
        assert exc.value.code == code
        await bridge.close()
    asyncio.run(run())


def test_caller_deadline_includes_lock_wait():
    async def run():
        bridge = Bridge()
        await bridge.lock.acquire()
        start = __import__('time').monotonic()
        try:
            with pytest.raises(BridgeError) as exc:
                await bridge.call('ping', timeout=0.05)
            assert exc.value.code == 'LR_BLOCKED'
            assert __import__('time').monotonic() - start < 0.25
        finally:
            bridge.lock.release()
    asyncio.run(run())


def test_mid_request_eof_reports_not_connected(backend):
    async def run():
        bridge = Bridge(backend.path)
        await bridge.call('ping')
        backend.disconnect_command = 'get_selected_photo'
        with pytest.raises(BridgeError) as exc:
            await bridge.call('get_selected_photo')
        assert exc.value.code == 'LR_NOT_CONNECTED'
        await bridge.close()
    asyncio.run(run())


def test_fake_honours_render_long_edge(backend, tmp_path):
    async def run():
        from PIL import Image
        bridge = Bridge(backend.path)
        result = await bridge.call('render_preview', photo_id='photo-1', long_edge=64, out_dir=str(tmp_path))
        with Image.open(result['path']) as image:
            assert max(image.size) == 64
        await bridge.close()
    asyncio.run(run())


def test_set_settings_deadline_covers_initial_ping():
    import time
    async def run():
        bridge = Bridge()
        async def delayed_ping(command, *, timeout=None, **kwargs):
            assert timeout == 0.05
            await asyncio.sleep(timeout)
            raise BridgeError('LR_BLOCKED')
        bridge.call = delayed_ping
        start = time.monotonic()
        with pytest.raises(BridgeError) as exc:
            await bridge.set_settings('photo-1', {'Exposure2012': 1}, timeout=0.05)
        assert exc.value.code == 'LR_BLOCKED' and time.monotonic() - start < 0.25
    asyncio.run(run())


@pytest.mark.parametrize('backend', [pytest.param('fake', id='fake'),
                                     pytest.param('real', id='real', marks=pytest.mark.lr)], indirect=True)
def test_shared_rounding_and_readback(backend):
    async def run():
        bridge = Bridge(backend.path)
        photo = await bridge.call('get_selected_photo')
        photo_id = photo['photo_id']
        ping = await bridge.call('ping')
        original = (await bridge.call('get_settings', photo_id=photo_id))['Exposure2012']
        spec = ping['keys']['keys']['Exposure2012']
        step = spec['step']
        rounded_original = __import__('math').floor(original / step + 0.5) * step
        if (not ping['catalog_allowed'] or photo['process_version'] not in
                ping['keys']['process_versions_accepted'] or abs(original - rounded_original) > 1e-9 or
                not spec['min'] <= original <= spec['max']):
            await bridge.close()
            pytest.skip('Test requires an allowed catalog, accepted PV and an on-step Exposure2012')
        target = original - 0.123456 if original > 4 else original + 0.123456
        try:
            result = await bridge.set_settings(photo_id, {'Exposure2012': target})
            assert 'Exposure2012' in result['applied']
            assert abs(result['readback']['Exposure2012'] - target) <= 0.005 + 1e-9
        finally:
            restored = await bridge.set_settings(photo_id, {'Exposure2012': original}, finalize=True)
            assert 'Exposure2012' in restored['applied']
            await bridge.close()
    asyncio.run(run())


@pytest.mark.parametrize('backend', [pytest.param('fake', id='fake'),
                                     pytest.param('real', id='real', marks=pytest.mark.lr)], indirect=True)
def test_shared_reconnect_after_close(backend):
    async def run():
        bridge = Bridge(backend.path)
        assert (await bridge.call('ping'))['plugin_version']
        await bridge.close()
        assert (await bridge.call('ping'))['plugin_version']
        await bridge.close()
    asyncio.run(run())


@pytest.mark.parametrize('backend', [pytest.param('fake', id='fake'),
                                     pytest.param('real', id='real', marks=pytest.mark.lr)], indirect=True)
def test_shared_second_client_busy(backend, tmp_path):
    async def run():
        first, second = Bridge(backend.path), Bridge(backend.path)
        if hasattr(backend, 'render_delay_s'):
            backend.render_delay_s = 2.5
        photo = await first.call('get_selected_photo')
        render = asyncio.create_task(first.call('render_preview', photo_id=photo['photo_id'], long_edge=4096,
                                               out_dir=str(tmp_path)))
        await asyncio.sleep(0.1)
        if render.done():
            await first.close()
            pytest.skip('Render finished too quickly to test a second client')
        try:
            with pytest.raises(BridgeError) as exc:
                await second.call('ping', timeout=1)
            assert exc.value.code == 'LR_BUSY'
            assert __import__('pathlib').Path((await render)['path']).is_file()
        finally:
            if not render.done():
                await render
            await first.close()
            await second.close()
    asyncio.run(run())


def test_sequential_disconnect_rebind_race(backend):
    import random
    import time

    async def run():
        gaps = [0, 0, 0.5, 2, 0] + [random.Random(724 + n).uniform(0, 0.15) for n in range(8)]
        for index, gap in enumerate(gaps):
            if index == 1:
                assert await asyncio.wait_for(asyncio.to_thread(backend.rebind_started.wait), 2)
            bridge = Bridge(backend.path)
            start = time.monotonic()
            try:
                await asyncio.wait_for(bridge.call('ping'), 2)
                assert time.monotonic() - start < 2
            finally:
                await bridge.close()
            await asyncio.sleep(gap)
        assert backend.dead_connections > 0
    asyncio.run(run())


# Captured at import, before conftest's autouse fixture swaps in the fake-plugin check.
from lr_style_mcp.bridge import _lightroom_running as REAL_LIGHTROOM_CHECK  # noqa: E402


@pytest.mark.parametrize(('returncode', 'output', 'expected'), [
    (0, b'Lightroom.exe  1234 Console', True), (0, b'INFO: No tasks are running', False),
    (1, b'ERROR: WMI', True)])
def test_lightroom_running_check(monkeypatch, returncode, output, expected):
    import lr_style_mcp.bridge as module
    if module.os.name != 'nt':
        pytest.skip('Windows only')
    class Process:
        def __init__(self):
            self.returncode = None
        async def communicate(self):
            self.returncode = returncode
            return output, b''
    async def fake_exec(*args, **kwargs):
        return Process()
    monkeypatch.setattr(module.asyncio, 'create_subprocess_exec', fake_exec)
    assert asyncio.run(REAL_LIGHTROOM_CHECK()) is expected
