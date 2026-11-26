import asyncio
import base64
import json
from io import BytesIO

import pytest
from PIL import Image
from lr_style_mcp.bridge import Bridge
from lr_style_mcp import server as app


def test_mcp_tools(backend, monkeypatch, tmp_path):
    async def run():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        status = await app.server.call_tool('lr_status', {})
        assert json.loads(status.content[0].text)['connected']
        result = await app.server.call_tool('lr_set_settings', {'settings': {'Exposure2012': 0.123}})
        assert json.loads(result.content[0].text)['readback']['Exposure2012'] == 0.12
        backend.is_raw = False
        result = await app.server.call_tool('lr_set_settings', {'settings': {'Temperature': 5500}})
        assert json.loads(result.content[0].text)['failed'][0]['reason'] == 'WRONG_KEY_FAMILY'
        backend.old_pv = True
        result = await app.server.call_tool('lr_set_settings', {'settings': {'Exposure2012': 1}})
        assert json.loads(result.content[0].text)['error']['code'] == 'OLD_PROCESS_VERSION'
        backend.old_pv = False
        ref = tmp_path / 'ảnh mẫu.jpg'
        Image.new('RGB', (300, 200), (100, 110, 120)).save(ref)
        result = await app.server.call_tool('compare', {'reference_path': str(ref)})
        assert [block.type for block in result.content] == ['image', 'text']
        raw = base64.b64decode(result.content[0].data)
        assert len(raw) <= 200_000 and max(Image.open(BytesIO(raw)).size) <= 1024
        assert 'hints' in json.loads(result.content[1].text)
        await app.bridge.close()
    asyncio.run(run())


def test_unknown_mask_never_reaches_backend(backend, monkeypatch):
    async def run():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        result = await app.lr_set_settings({'MaskGroupBasedCorrections': []})
        assert result['error']['code'] == 'UNKNOWN_KEY'
        assert not backend.commands
    asyncio.run(run())


@pytest.mark.lr
def test_real_status_view_compare(tmp_path, monkeypatch):
    async def run():
        import time
        monkeypatch.setattr(app, 'bridge', Bridge())
        start = time.monotonic()
        status = await app.lr_status()
        assert status.get('connected') is True, f'Lightroom status: {status}'
        assert time.monotonic() - start <= 5
        start = time.monotonic()
        image = await app.view_current()
        assert time.monotonic() - start <= 5
        assert hasattr(image, 'data')
        path = tmp_path / 'reference.jpg'
        path.write_bytes(image.data)
        start = time.monotonic()
        result = await app.compare(str(path))
        assert time.monotonic() - start <= 5
        assert len(result) == 2
        await app.bridge.close()
    asyncio.run(run())


def test_readback_and_busy(backend, monkeypatch):
    async def run():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        backend.delay_readback_s = 2
        first = asyncio.create_task(app.lr_set_settings({'Exposure2012': 0.3}))
        await asyncio.sleep(0.5)
        assert (await app.lr_set_settings({'Exposure2012': 0.4}))['error']['code'] == 'BUSY'
        assert (await first)['readback']['Exposure2012'] == 0.3
        backend.delay_readback_s = 4
        result = await app.lr_set_settings({'Exposure2012': 0.5})
        assert result['failed'][0]['reason'] == 'READBACK_TIMEOUT'
        assert result['readback']['Exposure2012'] == 0.3
        await app.bridge.close()
    asyncio.run(run())


def test_partial_readback_and_pv(backend, monkeypatch):
    async def run():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        backend.partial_apply = True
        result = await app.lr_set_settings({'Exposure2012': 0.4, 'Contrast2012': 20})
        assert result['applied'] == ['Exposure2012']
        assert result['failed'] == [{'key': 'Contrast2012', 'reason': 'READBACK_TIMEOUT'}]
        assert result['readback']['Exposure2012'] == 0.4 and result['readback']['Contrast2012'] == 0
        for pv in ('10.0', 'unexpected'):
            backend.settings['ProcessVersion'] = pv
            before = len([c for c, _ in backend.commands if c == 'set_settings'])
            assert (await app.lr_set_settings({'Exposure2012': 1}))['error']['code'] == 'OLD_PROCESS_VERSION'
            assert len([c for c, _ in backend.commands if c == 'set_settings']) == before
        await app.bridge.close()
    asyncio.run(run())


def test_stdio_initialize_is_json(tmp_path):
    import os
    import subprocess
    import sys
    request = {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
        'protocolVersion': '2025-03-26', 'capabilities': {},
        'clientInfo': {'name': 'test', 'version': '1'}}}
    env = os.environ.copy()
    env['PYTHONPATH'] = str(__import__('pathlib').Path(__file__).resolve().parents[1] / 'src')
    proc = subprocess.run([sys.executable, '-m', 'lr_style_mcp'], input=json.dumps(request) + '\n',
                          capture_output=True, text=True, env=env, timeout=20)
    lines = proc.stdout.splitlines()
    assert lines and all(json.loads(line)['jsonrpc'] == '2.0' for line in lines)
    assert any(json.loads(line).get('id') == 1 for line in lines)


def test_unicode_preview_path_and_view(backend, monkeypatch, tmp_path):
    async def run():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        directory = tmp_path / 'Ảnh thử'
        directory.mkdir()
        monkeypatch.setattr(app, 'TEMP', directory)
        result = await app.server.call_tool('view_current', {})
        assert len(result.content) == 1 and result.content[0].type == 'image'
        args = [args for cmd, args in backend.commands if cmd == 'render_preview'][-1]
        assert args['out_dir'] == str(directory)
        assert not list(directory.iterdir())
        await app.bridge.close()
    asyncio.run(run())


def test_startup_removes_old_preview(tmp_path):
    import os
    import subprocess
    import sys
    import time
    directory = tmp_path / 'lr-style-mcp'
    directory.mkdir()
    old = directory / 'old.jpg'
    recent = directory / 'new.jpg'
    old.write_bytes(b'old')
    recent.write_bytes(b'new')
    os.utime(old, (time.time() - 3700, time.time() - 3700))
    env = os.environ.copy()
    env['TEMP'] = env['TMP'] = str(tmp_path)
    env['PYTHONPATH'] = str(__import__('pathlib').Path(__file__).resolve().parents[1] / 'src')
    subprocess.run([sys.executable, '-c', 'import lr_style_mcp.server'], env=env, check=True, timeout=20)
    assert not old.exists() and recent.exists()


def test_inprocess_mcp_client(backend, monkeypatch, tmp_path):
    import anyio
    from mcp import ClientSession
    from mcp.shared.memory import create_client_server_memory_streams

    async def run():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        ref = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (100, 110, 120)).save(ref)
        async with create_client_server_memory_streams() as (client_streams, server_streams):
            async with anyio.create_task_group() as group:
                low = app.server._lowlevel_server
                group.start_soon(low.run, *server_streams, low.create_initialization_options())
                async with ClientSession(*client_streams) as client:
                    await client.initialize()
                    result = await client.call_tool('compare', {'reference_path': str(ref)})
                    assert [item.type for item in result.content] == ['image', 'text']
                group.cancel_scope.cancel()
        await app.bridge.close()
    anyio.run(run)


def test_mcp_cancel_notification(backend, monkeypatch, tmp_path):
    import anyio
    from mcp import ClientSession, types
    from mcp.shared.memory import create_client_server_memory_streams

    async def run():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        backend.render_delay_s = 2
        monkeypatch.setattr(app, 'TEMP', tmp_path)
        async with create_client_server_memory_streams() as (client_streams, server_streams):
            async with anyio.create_task_group() as group:
                low = app.server._lowlevel_server
                group.start_soon(low.run, *server_streams, low.create_initialization_options())
                async with ClientSession(*client_streams) as client:
                    await client.initialize()
                    async def call():
                        try:
                            await client._dispatcher.send_raw_request('tools/call',
                                {'name': 'view_current', 'arguments': {}}, {'request_id': 'render-test'})
                        except Exception:
                            pass
                    group.start_soon(call)
                    with anyio.fail_after(5):
                        while not any(cmd == 'render_preview' for cmd, _ in backend.commands):
                            await anyio.sleep(0.05)
                    await client.send_notification(types.CancelledNotification(
                        params=types.CancelledNotificationParams(requestId='render-test')))
                    with anyio.fail_after(2):
                        while app.operation_lock.locked():
                            await anyio.sleep(0.05)
                    assert (await app.lr_set_settings({'Exposure2012': 1}))['error']['code'] == 'BUSY'
                    await anyio.sleep(2.5)
                    assert not list(tmp_path.glob('*.jpg'))
                group.cancel_scope.cancel()
        await app.bridge.close()
    anyio.run(run)


def test_guard_applies_to_imported_server_bridge(backend):
    async def run():
        assert app.bridge.path == backend.path
        assert (await app.lr_status())['connected']
        await app.bridge.close()
    asyncio.run(run())


def test_closed_plugin_reports_not_connected(backend, monkeypatch):
    import time
    async def run():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        assert (await app.lr_status())['connected']
        backend.stop()
        for _ in range(2):
            start = time.monotonic()
            result = await app.lr_status()
            assert result['error']['code'] == 'LR_NOT_CONNECTED'
            assert time.monotonic() - start < 2
    asyncio.run(run())


def test_stale_bridge_reports_not_connected(backend, monkeypatch):
    import time
    async def run():
        backend.stop()
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        start = time.monotonic()
        assert (await app.lr_status())['error']['code'] == 'LR_NOT_CONNECTED'
        assert time.monotonic() - start < 2
    asyncio.run(run())


@pytest.mark.parametrize('flag,code', [('no_photo', 'NO_PHOTO'), ('multiple_photos', 'MULTIPLE_PHOTOS'),
                                     ('source_missing', 'SOURCE_MISSING')])
def test_selection_and_render_errors(backend, monkeypatch, flag, code):
    async def run():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        setattr(backend, flag, True)
        result = await app.view_current()
        assert result['error']['code'] == code
        await app.bridge.close()
    asyncio.run(run())


def test_large_noisy_comparison(backend, monkeypatch, tmp_path):
    import numpy as np
    async def run():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        rng = np.random.default_rng(42)
        ref = tmp_path / 'noise.png'
        Image.fromarray(rng.integers(0, 256, (3000, 4000, 3), dtype=np.uint8)).save(ref)
        backend.scene = rng.random((1024, 1024, 3), dtype=np.float32)
        result = await app.server.call_tool('compare', {'reference_path': str(ref)})
        raw = base64.b64decode(result.content[0].data)
        assert len(raw) <= 200_000 and max(Image.open(BytesIO(raw)).size) <= 1024
        await app.bridge.close()
    asyncio.run(run())


def test_status_reports_disconnect_during_selection(backend, monkeypatch):
    async def run():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        backend.disconnect_command = 'get_selected_photo'
        assert (await app.lr_status())['error']['code'] == 'LR_NOT_CONNECTED'
        await app.bridge.close()
    asyncio.run(run())


def test_mcp_write_rejects_wrong_token_and_catalog(backend, monkeypatch):
    async def run():
        before = backend.settings.copy()
        backend.wrong_token = True
        backend.restart()
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        result = await app.lr_set_settings({'Exposure2012': 1})
        assert result['error']['code'] == 'UNAUTHORIZED' and backend.settings == before
        backend.wrong_token = False
        backend.catalog_not_allowed = True
        backend.restart()
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        result = await app.lr_set_settings({'Exposure2012': 1})
        assert result['error']['code'] == 'CATALOG_NOT_ALLOWED' and backend.settings == before
        await app.bridge.close()
    asyncio.run(run())
