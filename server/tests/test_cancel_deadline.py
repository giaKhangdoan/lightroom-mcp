import time

import anyio
from mcp import ClientSession, types
from mcp.shared.memory import create_client_server_memory_streams

from lr_style_mcp import session
from test_session import setup_match, trace_best, assert_best_applied


def test_cancel_during_slow_second_render(backend, monkeypatch, tmp_path):
    app, ref = setup_match(backend, monkeypatch, tmp_path)
    best = trace_best(app, monkeypatch)
    backend.render_delay_s = 3

    async def run():
        async with create_client_server_memory_streams() as (clients, servers):
            async with anyio.create_task_group() as group:
                low = app.server._lowlevel_server
                group.start_soon(low.run, *servers, low.create_initialization_options())
                async with ClientSession(*clients) as client:
                    await client.initialize()
                    async def call():
                        try:
                            await client._dispatcher.send_raw_request(
                                'tools/call', {'name': 'match_style', 'arguments': {'reference_path': str(ref)}},
                                {'request_id': 'slow-cancel'})
                        except Exception:
                            pass
                    group.start_soon(call)
                    with anyio.fail_after(20):
                        while backend.render_count < 2:
                            await anyio.sleep(.01)
                    cancel_time = time.monotonic()
                    cancel_index = len(backend.commands)
                    await client.send_notification(types.CancelledNotification(
                        params=types.CancelledNotificationParams(requestId='slow-cancel')))
                    with anyio.fail_after(6):
                        while True:
                            found = session.latest('test.lrcat', 'photo-1')
                            if found and found[1]['status'] == 'done':
                                finished = time.monotonic()
                                break
                            await anyio.sleep(.01)
                    assert len(backend.render_times) == 2
                    render_end = backend.render_times[1][1]
                    assert cancel_time < render_end <= finished <= render_end + 2
                    assert found[1]['report']['stop_reason'] == 'cancelled'
                    later = [(cmd, args) for cmd, args in backend.commands[cancel_index:]
                             if cmd in ('set_settings', 'render_preview')]
                    assert all(cmd == 'set_settings' and args.get('finalize') for cmd, args in later), later
                    assert any(args.get('finalize') for cmd, args in later if cmd == 'set_settings')
                    assert_best_applied(backend, best[-1], 'photo-1')
                    group.cancel_scope.cancel()
        await app.bridge.close()
    anyio.run(run)
