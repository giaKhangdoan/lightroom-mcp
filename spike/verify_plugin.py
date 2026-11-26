"""Interactive phase-04 checks; use only a test catalog and copies of photos."""

import json
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
import uuid
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from run_spike import Bridge, ask, lab


CONFIG = Path(os.environ.get('APPDATA', '')) / 'lr-style-mcp' / 'bridge.json'
OUT = Path(os.environ.get('TEMP', '.')) / 'lr-style-mcp' / 'Ảnh thử'
TEST_CATALOG = r'E:\lr-test\StyleMatchTest\StyleMatchTest.lrcat'
_trace = None


def config():
    return json.loads(CONFIG.read_text(encoding='utf-8'))


def request(client, command, **args):
    try:
        reply = client.call(command, **args)
    except Exception as exc:
        if _trace is not None:
            failure = {'exception': f'{type(exc).__name__}: {exc}'}
            _trace['response'] = failure
            if command == 'get_selected_photo':
                _trace['selection_response'] = failure
                _trace['selections'].append(failure)
        if command == 'get_selected_photo':
            print('Không đọc được ảnh đang chọn:', exc, flush=True)
        raise
    if _trace is not None:
        _trace['response'] = reply
    if command == 'get_selected_photo':
        info = reply.get('result') if reply.get('ok') else None
        if info is not None:
            print(f"Ảnh đang chọn: {info.get('file_name')} (is_raw={info.get('is_raw')}, "
                  f"source_missing={info.get('source_missing')})", flush=True)
        else:
            print('Không đọc được ảnh đang chọn:', reply, flush=True)
        if _trace is not None:
            _trace['selections'].append(reply)
            _trace['selection_response'] = reply
            _trace['selected_file_name'] = info.get('file_name') if info else None
    return reply


def call(client, command, **args):
    reply = request(client, command, **args)
    if not reply.get('ok'):
        raise AssertionError(reply.get('error'))
    return reply['result']


def code(client, command, **args):
    reply = request(client, command, **args)
    assert reply.get('ok') is False, reply
    return reply['error']['code']


def selected(client):
    return call(client, 'get_selected_photo')['photo_id']


def settings(client, photo_id):
    return call(client, 'get_settings', photo_id=photo_id)


def set_values(client, photo_id, values, **extra):
    return call(client, 'set_settings', photo_id=photo_id, settings=values,
                history_name='Style Match verification', **extra)


@contextmanager
def preserved(client, photo_id):
    snapshot = call(client, 'snapshot_create', photo_id=photo_id, name='Verification backup')['snapshot_id']
    try:
        yield
    finally:
        try:
            target = selected(client)
        except Exception:
            target = None
        if target != photo_id:
            ask('Chọn lại ảnh thử ban đầu và bấm D trong Lightroom để khôi phục')
            assert selected(client) == photo_id, 'Ảnh đã chọn không phải ảnh thử ban đầu'
        call(client, 'snapshot_restore', photo_id=photo_id, snapshot_id=snapshot)


def verify_plugin(only=None):
    global _trace
    failures = []
    rows = []
    log_path = Path(__file__).resolve().parent / 'out' / 'verify-plugin.jsonl'
    log_path.parent.mkdir(parents=True, exist_ok=True)

    def check(label, action):
        global _trace
        if only and not any(part.casefold() in label.casefold() for part in only):
            return
        _trace = {'selected_file_name': None, 'selection_response': None, 'selections': [], 'response': None}
        detail = ''
        try:
            action()
            status = 'PASS'
        except Exception as exc:
            failures.append(label)
            status = 'FAIL'
            frame = traceback.extract_tb(exc.__traceback__)[-1]
            cause = str(exc).strip() or frame.line or 'Không có chi tiết lỗi'
            detail = f'{type(exc).__name__}: {cause} ({Path(frame.filename).name}:{frame.lineno})'
            if _trace['response'] is None:
                _trace['response'] = {'exception': detail}
        rows.append(label)
        print(status + ' ' + label + (': ' + detail if detail else ''), flush=True)
        with log_path.open('a', encoding='utf-8') as log:
            entry = {'check': label, 'status': status, 'detail': detail, **_trace}
            log.write(json.dumps(entry, ensure_ascii=False) + '\n')
        _trace = None

    print('Chuẩn bị: catalog thử, bản sao RAW và JPEG, ảnh A và B, ảnh offline không có Smart Preview,\n'
          'ảnh offline có Smart Preview và ảnh lớn để xuất 4096 px. Tắt ghi XMP tự động.\n'
          'Nếu plugin đã cài, không cần khởi động lại Lightroom để chạy script này.\n'
          'Nếu chưa chạy, bấm Library → Plug-in Extras → Style Match: status.', flush=True)

    def port_fallback():
        ask('Thoát Lightroom hoàn toàn')
        with socket.socket() as occupied:
            occupied.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            occupied.bind(('127.0.0.1', 58790))
            occupied.listen()
            ask('Mở Lightroom với catalog thử; nếu chưa chạy, bấm Library → Plug-in Extras → '
                'Style Match: status')
            cfg = config()
            assert (cfg['recv_port'], cfg['send_port']) == (58792, 58793), cfg
            with Bridge(cfg) as client:
                call(client, 'ping')
    check('Cổng dự phòng và bridge.json', port_fallback)

    def catalog_guard():
        ask('Mở catalog KHÔNG có trong allowed_catalogs.json, chọn một ảnh; nếu cần, bấm Library → '
            'Plug-in Extras → Style Match: status')
        deadline = time.monotonic() + 30
        seen = []
        _trace['catalog_observations'] = seen
        while time.monotonic() < deadline:
            remaining = deadline - time.monotonic()
            try:
                with Bridge(config(), timeout=min(15, remaining / 2)) as client:
                    client.timeout = max(0.1, min(15, deadline - time.monotonic()))
                    ping = call(client, 'ping', _reconnect=False)
                    path = ping['catalog_path']
                    seen.append(ping)
                    print('Catalog hiện tại:', path, 'được phép:', ping['catalog_allowed'], flush=True)
                    if path.replace('/', '\\').casefold() == TEST_CATALOG.casefold():
                        time.sleep(min(1, max(0, deadline - time.monotonic())))
                        continue
                    assert ping['catalog_allowed'] is False, ping
                    # The other catalog may be empty; the guard runs before photo lookup, so a fake id
                    # must still be refused with CATALOG_NOT_ALLOWED.
                    photo = request(client, 'get_selected_photo').get('result', {}).get('photo_id')
                    before = settings(client, photo) if photo else None
                    target = photo or 'guard-test-no-photo'
                    assert code(client, 'set_settings', photo_id=target,
                                settings={'Exposure2012': 2}) == 'CATALOG_NOT_ALLOWED'
                    assert code(client, 'snapshot_create', photo_id=target, name='guard') == 'CATALOG_NOT_ALLOWED'
                    if photo:
                        assert settings(client, photo) == before
                    break
            except (OSError, TimeoutError) as exc:
                seen.append({'exception': f'{type(exc).__name__}: {exc}'})
                print('Chưa kết nối được catalog:', exc, flush=True)
                time.sleep(min(1, max(0, deadline - time.monotonic())))
        else:
            raise TimeoutError(f'Không thấy catalog khác trong 30 giây; đã thấy: {seen}')
        ask('Mở lại catalog thử được phép, chọn một ảnh thử và bấm D')
    check('Chặn catalog không được phép', catalog_guard)

    def unauthorized():
        with Bridge(config()) as client:
            photo = selected(client)
            before = settings(client, photo)
            token = client.config['token']
            try:
                client.config['token'] = 'wrong-token'
                assert code(client, 'set_settings', photo_id=photo,
                            settings={'Exposure2012': 2}) == 'UNAUTHORIZED'
                request_id = uuid.uuid4().hex
                request = {'id': request_id, 'cmd': 'set_settings',
                           'args': {'photo_id': photo, 'settings': {'Exposure2012': 2}}}
                client.request.sendall((json.dumps(request) + '\n').encode())
                reply = json.loads(client.reader.readline())
                _trace['response'] = reply
                assert reply['id'] == request_id and reply['error']['code'] == 'UNAUTHORIZED'
            finally:
                client.config['token'] = token
            assert settings(client, photo) == before
    check('Token sai hoặc thiếu không thay đổi ảnh', unauthorized)

    def selection():
        with Bridge(config()) as client:
            ask('Bỏ chọn tất cả ảnh')
            assert code(client, 'get_selected_photo') == 'NO_PHOTO'
            ask('Bấm G để vào Library dạng lưới, giữ Ctrl và bấm chọn đúng 2 ảnh')
            assert code(client, 'get_selected_photo') == 'MULTIPLE_PHOTOS'
            ask('Chọn một ảnh thử và bấm D')
    check('Không chọn ảnh và chọn nhiều ảnh', selection)

    def target_changed():
        ask('Chọn ảnh thử A và bấm D')
        with Bridge(config()) as client:
            a = selected(client)
            original = settings(client, a)['Exposure2012']
            with preserved(client, a):
                ask('Chọn ảnh thử B khác A')
                b = selected(client)
                assert a != b
                before = settings(client, b)
                assert code(client, 'set_settings', photo_id=a,
                            settings={'Exposure2012': original + 1}) == 'TARGET_CHANGED'
                assert settings(client, b) == before
                changed = set_values(client, a, {'Exposure2012': original + 1}, finalize=True)
                assert 'Exposure2012' in changed['applied'] and settings(client, b) == before
                assert abs(settings(client, a)['Exposure2012'] - original) > 0.1
    check('Đổi ảnh và finalize chỉ ghi ảnh A', target_changed)

    def allow_keys():
        ask('Chọn một ảnh thử và bấm D')
        with Bridge(config()) as client:
            photo = selected(client)
            info = call(client, 'get_selected_photo')
            table = call(client, 'ping')['keys']['keys']
            before = settings(client, photo)
            keys = [k for k, spec in table.items() if k in before and
                    (spec['format'] == 'both' or spec['format'] == ('raw' if info['is_raw'] else 'jpeg'))]
            assert len(keys) >= 29
            values = {k: before[k] for k in keys[:29]}
            values['NotAStyleMatchKey'] = 1
            with preserved(client, photo):
                result = set_values(client, photo, values)
                assert len(result['applied']) == 29 and result['failed'] == [
                    {'key': 'NotAStyleMatchKey', 'reason': 'UNKNOWN_KEY'}], result
                assert 'NotAStyleMatchKey' not in result['readback']
                result = set_values(client, photo, {'MaskGroupBasedCorrections': []})
                assert result['failed'][0]['reason'] == 'UNKNOWN_KEY'
    check('29 key hợp lệ, key lạ và mask bị chặn', allow_keys)

    def jpeg_family():
        ask('Chọn ảnh JPEG thử và bấm D')
        with Bridge(config()) as client:
            info = call(client, 'get_selected_photo')
            assert not info['is_raw']
            photo = info['photo_id']
            with preserved(client, photo):
                result = set_values(client, photo, {'Temperature': 5500, 'IncrementalTemperature': 150})
                assert {'key': 'Temperature', 'reason': 'WRONG_KEY_FAMILY'} in result['failed']
                assert any(x['key'] == 'IncrementalTemperature' and x['to'] == 100 for x in result['clamped'])
                assert result['readback']['IncrementalTemperature'] == 100
    check('Họ white balance JPEG và cắt biên', jpeg_family)

    def raw_white_balance():
        ask('Chọn bản sao ảnh RAW còn file gốc và bấm D')
        OUT.mkdir(parents=True, exist_ok=True)
        with Bridge(config()) as client:
            info = call(client, 'get_selected_photo')
            assert info['is_raw'], 'Cần chọn ảnh RAW'
            photo = info['photo_id']
            original = settings(client, photo)['Temperature']
            assert original <= 49000, 'Nhiệt độ phải không lớn hơn 49000 K'
            with preserved(client, photo):
                before = call(client, 'render_preview', photo_id=photo, long_edge=512, out_dir=str(OUT))
                result = set_values(client, photo, {'Temperature': original + 1000})
                assert 'Temperature' in result['applied'] and not result['failed'], result
                after = call(client, 'render_preview', photo_id=photo, long_edge=512, out_dir=str(OUT))
                assert np.mean(lab(after['path'])[:, :, 2]) > np.mean(lab(before['path'])[:, :, 2])
    check('RAW tăng 1000 K làm tăng b* trung bình', raw_white_balance)

    def preview_fresh():
        ask('Chọn ảnh thử có thể xuất và bấm D')
        OUT.mkdir(parents=True, exist_ok=True)
        with Bridge(config()) as client:
            photo = selected(client)
            original = settings(client, photo)['Exposure2012']
            assert original <= 3
            with preserved(client, photo):
                for _ in range(10):
                    assert not set_values(client, photo, {'Exposure2012': original})['failed']
                    before = call(client, 'render_preview', photo_id=photo, long_edge=512, out_dir=str(OUT))
                    write = set_values(client, photo, {'Exposure2012': original + 2})
                    assert not write['failed'] and 'Exposure2012' in write['applied']
                    after = call(client, 'render_preview', photo_id=photo, long_edge=512, out_dir=str(OUT))
                    assert np.mean(lab(after['path'])[:, :, 0]) > np.mean(lab(before['path'])[:, :, 0])
    check('Readback và preview mới 10/10', preview_fresh)

    def missing_source():
        ask('Chọn ảnh offline KHÔNG có Smart Preview')
        with Bridge(config()) as client:
            info = call(client, 'get_selected_photo')
            while info.get('source_missing') is False:
                print('CẢNH BÁO: Ảnh đang chọn vẫn có file gốc; hãy chọn lại ảnh offline.', flush=True)
                ask('Chọn lại ảnh offline KHÔNG có Smart Preview')
                info = call(client, 'get_selected_photo')
            reply = request(client, 'render_preview', photo_id=info['photo_id'], long_edge=512, out_dir=str(OUT))
            assert reply.get('error', {}).get('code') == 'SOURCE_MISSING' and reply['error'].get('hint'), reply
    check('Ảnh offline trả SOURCE_MISSING và hint', missing_source)

    def smart_preview():
        ask('Chọn ảnh offline CÓ Smart Preview')
        with Bridge(config()) as client:
            info = call(client, 'get_selected_photo')
            # LrC 13 exposes no smart-preview metadata (always null); a successful export of an
            # offline photo is the proof that its Smart Preview works (spike D10).
            print('has_smart_preview:', info['has_smart_preview'], flush=True)
            assert info['source_missing'] is True, 'ảnh này không offline'
            result = call(client, 'render_preview', photo_id=info['photo_id'],
                          long_edge=512, out_dir=str(OUT))
            assert Path(result['path']).is_file()
    check('Ảnh offline có Smart Preview', smart_preview)

    def unicode_path():
        ask('Chọn ảnh thử có thể xuất')
        OUT.mkdir(parents=True, exist_ok=True)
        with Bridge(config()) as client:
            result = call(client, 'render_preview', photo_id=selected(client),
                          long_edge=512, out_dir=str(OUT))
            assert Path(result['path']).is_file() and Path(result['path']).parent == OUT
    check('Export vào thư mục Unicode', unicode_path)

    def snapshot():
        ask('Chọn ảnh thử và bấm D')
        with Bridge(config()) as client:
            photo = selected(client)
            before = settings(client, photo)
            keys = call(client, 'ping')['keys']['keys']
            candidates = [k for k in keys if k in before and keys[k]['format'] == 'both'
                          and keys[k].get('type') != 'array'][:10]
            assert len(candidates) == 10
            with preserved(client, photo):
                snap = call(client, 'snapshot_create', photo_id=photo, name='Verification')['snapshot_id']
                changes = {k: keys[k]['max'] if before[k] != keys[k]['max'] else keys[k]['min']
                           for k in candidates}
                assert not set_values(client, photo, changes)['failed']
                ask('Chuyển sang Library bằng phím G')
                reply = request(client, 'snapshot_restore', photo_id=photo, snapshot_id=snap)
                assert reply.get('error', {}).get('code') == 'NEEDS_DEVELOP'
                assert reply['error'].get('hint')
                ask('Bấm D để trở lại Develop')
                restored = call(client, 'snapshot_restore', photo_id=photo, snapshot_id=snap)['readback']
                assert restored.keys() == before.keys()
                for key, value in before.items():
                    actual = restored.get(key)
                    if key in keys and isinstance(value, (int, float)) and not isinstance(value, bool):
                        assert isinstance(actual, (int, float))
                        assert abs(value - actual) <= keys[key]['step'] / 2
                    else:
                        assert value == actual, key
    check('Snapshot khôi phục mọi trường', snapshot)

    def busy():
        ask('Chọn ảnh thử có thể xuất; không thao tác Lightroom trong phép thử')
        with Bridge(config()) as first:
            photo = selected(first)
            response = []
            thread = threading.Thread(target=lambda: response.append(request(
                first, 'render_preview', photo_id=photo, long_edge=4096, out_dir=str(OUT))))
            thread.start()
            time.sleep(0.1)
            assert thread.is_alive(), 'Render kết thúc quá nhanh; dùng ảnh lớn hơn để thử lại'
            second_result = None
            try:
                with Bridge(config(), timeout=2) as second:
                    second_result = request(second, 'ping', _reconnect=False)
            except (OSError, TimeoutError, ConnectionError):
                pass
            thread.join(60)
            assert not thread.is_alive() and response and response[0].get('ok'), response
            assert second_result is None or second_result.get('error', {}).get('code') == 'BUSY'
    check('Client thứ hai không cắt render của client đầu', busy)

    def handler_error():
        with Bridge(config()) as client:
            reply = request(client, 'set_settings', photo_id=selected(client), settings='invalid')
            assert reply.get('error', {}).get('code') == 'INTERNAL_ERROR', reply
            assert call(client, 'ping')['catalog_path']
    check('Lỗi handler không làm chết bridge', handler_error)

    def reconnect():
        for _ in range(3):
            child = subprocess.Popen(
                [sys.executable, str(Path(__file__).with_name('run_spike.py')), '--verify-reconnect-child'],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                line = child.stdout.readline()
                assert line, child.stderr.read().decode(errors='replace')
            finally:
                child.kill()
                child.wait(timeout=5)
        with Bridge(config()) as client:
            call(client, 'ping')
    check('Ba client bị kill, client thứ tư ping được', reconnect)

    if not rows:
        print('Không có check nào khớp --only:', only, flush=True)
        return 1
    print(f'Kết quả: {len(rows) - len(failures)}/{len(rows)} PASS', flush=True)
    return 1 if failures else 0


def test_only_filters_checks_and_records_failure_details(monkeypatch, tmp_path):
    monkeypatch.setattr('verify_plugin.__file__', str(tmp_path / 'verify_plugin.py'))

    def unavailable(*args, **kwargs):
        raise AssertionError()

    monkeypatch.setattr('verify_plugin.ask', unavailable)
    assert verify_plugin(['29 key', 'ảnh offline']) == 1
    log_path = tmp_path / 'out' / 'verify-plugin.jsonl'
    rows = [json.loads(line) for line in log_path.read_text(encoding='utf-8').splitlines()]
    assert len(rows) == 3
    assert all(row['status'] == 'FAIL' and row['detail'] and row['response'] for row in rows)
    assert all('selected_file_name' in row and 'selection_response' in row for row in rows)


def test_offline_selection_is_rechecked_and_recorded(monkeypatch, tmp_path):
    monkeypatch.setattr('verify_plugin.__file__', str(tmp_path / 'verify_plugin.py'))
    monkeypatch.setattr('verify_plugin.config', lambda: {})
    prompts = []
    monkeypatch.setattr('verify_plugin.ask', prompts.append)

    class FakeBridge:
        def __init__(self, cfg):
            self.photos = iter([('online.jpg', False), ('offline.raw', True)])

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def call(self, command, **kwargs):
            if command == 'get_selected_photo':
                name, missing = next(self.photos)
                return {'ok': True, 'result': {'file_name': name, 'source_missing': missing,
                                               'is_raw': missing, 'photo_id': name}}
            assert kwargs['photo_id'] == 'offline.raw'
            return {'ok': False, 'error': {'code': 'SOURCE_MISSING', 'hint': 'Reattach'}}

    monkeypatch.setattr('verify_plugin.Bridge', FakeBridge)
    assert verify_plugin(['offline trả SOURCE_MISSING']) == 0
    row = json.loads((tmp_path / 'out' / 'verify-plugin.jsonl').read_text(encoding='utf-8'))
    assert row['selected_file_name'] == 'offline.raw' and len(row['selections']) == 2
    assert row['response']['error']['code'] == 'SOURCE_MISSING' and len(prompts) == 2
