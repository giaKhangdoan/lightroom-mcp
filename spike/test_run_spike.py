import json
import socket
import threading
import time

import pytest
import numpy as np
import run_spike
from run_spike import Bridge


def test_verify_plugin_records_each_result(tmp_path, monkeypatch):
    import verify_plugin

    monkeypatch.setattr(verify_plugin, '__file__', str(tmp_path / 'verify_plugin.py'))
    def unavailable(*args, **kwargs):
        raise RuntimeError('Lightroom unavailable')
    monkeypatch.setattr(verify_plugin, 'ask', unavailable)
    monkeypatch.setattr(verify_plugin, 'config', unavailable)
    assert verify_plugin.verify_plugin() == 1
    rows = [json.loads(line) for line in (tmp_path / 'out' / 'verify-plugin.jsonl').read_text(
        encoding='utf-8').splitlines()]
    assert len(rows) == 16 and all(row['status'] == 'FAIL' for row in rows)

@pytest.fixture
def fake_server():
    listeners=[]
    for _ in range(2):
        s=socket.socket(); s.bind(('127.0.0.1',0)); s.listen(); listeners.append(s)
    config={'receive_port':listeners[0].getsockname()[1], 'send_port':listeners[1].getsockname()[1], 'token':'test-token'}
    seen=[]
    def serve():
        try:
            req,_=listeners[0].accept(); resp,_=listeners[1].accept()
            with req, resp, req.makefile('rb') as reader:
                for line in reader:
                    msg=json.loads(line); seen.append(msg)
                    if msg['command']=='timeout': time.sleep(.3); break
                    wrong={'id':'wrong', 'result':'ignored'}
                    answer={'id':msg['id'], 'result':msg['args']}
                    resp.sendall((json.dumps(wrong)+'\n'+json.dumps(answer)+'\n').encode())
        except OSError: pass
    thread=threading.Thread(target=serve,daemon=True); thread.start()
    yield config,seen
    for s in listeners: s.close()
    thread.join(timeout=1)

def test_ids_token_and_large_line(fake_server):
    config,seen=fake_server
    with Bridge(config,timeout=1) as bridge:
        payload='é' * 50000
        response=bridge.call('echo',value=payload)
    assert response['result']['value']==payload
    assert seen[0]['token']=='test-token'
    assert response['id']==seen[-1]['id']

def test_timeout(fake_server):
    config,_=fake_server
    with Bridge(config,timeout=.1) as bridge:
        with pytest.raises(TimeoutError,match='bấm OK'):
            bridge.call('timeout')


def test_step_probe_restores_original_after_failure():
    class FakeBridge:
        def __init__(self):
            self.values = []

        def call(self, command, **args):
            value = args['settings']['Contrast2012']
            self.values.append(value)
            if len(self.values) == 2:
                return {'error': 'readback failed'}
            return {'result': {'settings': {'Contrast2012': round(value)}}}

    bridge = FakeBridge()
    with pytest.raises(RuntimeError, match='readback failed'):
        run_spike.observe_step(bridge, 'Contrast2012', -7)
    assert bridge.values[-1] == -7


def test_raw_tint_sets_and_restores_white_balance():
    class FakeBridge:
        def __init__(self):
            self.writes = []

        def call(self, command, **args):
            settings = args['settings']
            self.writes.append(settings)
            return {'result': {'settings': settings, 'changed': True}}

    bridge = FakeBridge()
    run_spike.observe_step(bridge, 'Tint', 5, white_balance='As Shot', raw=True)
    assert all(entry.get('WhiteBalance') == 'Custom' for entry in bridge.writes[:-2])
    assert bridge.writes[-2] == {'Tint': 5}
    assert bridge.writes[-1] == {'WhiteBalance': 'As Shot'}
    assert run_spike.controller_name('IncrementalTint') == 'Tint'
    assert run_spike.controller_name('IncrementalTemperature') == 'Temperature'


def test_each_completed_request_is_persisted(fake_server, tmp_path, monkeypatch):
    config, _ = fake_server
    monkeypatch.setattr(run_spike, 'OUT', tmp_path)
    monkeypatch.setattr(run_spike, 'EXPERIMENT', 'd2')
    with Bridge(config, timeout=1) as bridge:
        bridge.call('echo', sample=42)
    entry = json.loads((tmp_path / 'results.jsonl').read_text(encoding='utf-8').splitlines()[-1])
    assert entry['experiment'] == 'd2'
    assert entry['value']['response']['result']['sample'] == 42


def test_radial_gradient_centre():
    rows, columns = np.indices((100, 100))
    delta = np.exp(-((columns - 25) ** 2 + (rows - 25) ** 2) / 20)
    assert run_spike.gradient_centre(delta, 'radial') == pytest.approx([.25, .25], abs=.005)


def test_linear_gradient_half_max():
    profile = np.clip((.35 - (np.arange(1000) + .5) / 1000) / .2, 0, 1)
    delta = np.tile(profile, (30, 1))
    assert run_spike.gradient_centre(delta, 'linear')[0] == pytest.approx(.25, abs=.002)


def test_cropped_portrait_point():
    crop = {'CropLeft': .1, 'CropTop': .05, 'CropRight': .9, 'CropBottom': .85, 'CropAngle': 0}
    assert run_spike.displayed_point((.25, .25), crop, 'BC') == pytest.approx((.75, .1875))


def test_handshake_survives_response_rebind():
    request_listener = socket.socket()
    request_listener.bind(('127.0.0.1', 0))
    request_listener.listen()
    response_listener = socket.socket()
    response_listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    response_listener.bind(('127.0.0.1', 0))
    response_listener.listen()
    response_port = response_listener.getsockname()[1]
    config = {'receive_port': request_listener.getsockname()[1],
              'send_port': response_port, 'token': 'token'}
    accepted_requests = []
    failures = []

    def server():
        try:
            request, _ = request_listener.accept()
            accepted_requests.append(1)
            old_response, _ = response_listener.accept()
            time.sleep(.15)
            old_response.shutdown(socket.SHUT_RDWR)
            old_response.close()
            response_listener.close()
            fresh_listener = socket.socket()
            fresh_listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            fresh_listener.bind(('127.0.0.1', response_port))
            fresh_listener.listen()
            fresh_response, _ = fresh_listener.accept()
            with request, fresh_response, fresh_listener, request.makefile('rb') as reader:
                for line in reader:
                    message = json.loads(line)
                    reply = {'id': message['id'], 'result': message['args']}
                    fresh_response.sendall((json.dumps(reply) + '\n').encode())
        except OSError as exc:
            failures.append(str(exc))

    thread = threading.Thread(target=server, daemon=True)
    thread.start()
    try:
        started = time.monotonic()
        with Bridge(config, timeout=2) as bridge:
            assert bridge.call('echo', value=42)['result']['value'] == 42
        assert time.monotonic() - started < 5
        assert len(accepted_requests) == 1
        request_listener.settimeout(.1)
        with pytest.raises(socket.timeout):
            request_listener.accept()
    finally:
        request_listener.close()
        thread.join(timeout=2)
    assert not failures


def test_handshake_discards_late_ping_replies():
    request_listener = socket.socket()
    response_listener = socket.socket()
    request_listener.bind(('127.0.0.1', 0))
    response_listener.bind(('127.0.0.1', 0))
    request_listener.listen()
    response_listener.listen()
    response_listener.settimeout(3)
    config = {'recv_port': request_listener.getsockname()[1],
              'send_port': response_listener.getsockname()[1], 'token': 'token'}
    failures = []

    def server():
        try:
            request, _ = request_listener.accept()
            old_response, _ = response_listener.accept()
            with request, old_response, request.makefile('rb') as reader:
                first = json.loads(reader.readline())
                time.sleep(.6)
                response, _ = response_listener.accept()
                with response:
                    second = json.loads(reader.readline())
                    replies = [{'id': first['id'], 'ok': True, 'result': {'stale': True}},
                               {'id': second['id'], 'ok': True, 'result': {'handshake': True}}]
                    response.sendall(''.join(json.dumps(item) + '\n' for item in replies).encode())
                    command = json.loads(reader.readline())
                    replies = [{'id': second['id'], 'ok': True, 'result': {'stale': True}},
                               {'id': command['id'], 'ok': True, 'result': {'value': 42}}]
                    response.sendall(''.join(json.dumps(item) + '\n' for item in replies).encode())
        except Exception as exc:
            failures.append(exc)

    thread = threading.Thread(target=server, daemon=True)
    thread.start()
    try:
        with Bridge(config, timeout=3) as bridge:
            assert bridge.call('get_settings', photo_id='a')['result'] == {'value': 42}
    finally:
        request_listener.close()
        response_listener.close()
        thread.join(timeout=3)
    assert not thread.is_alive() and not failures
