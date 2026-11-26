"""Interactive phase-04 checks; use only a test catalog and copies of photos."""

import json
import os
import socket
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from run_spike import Bridge, ask, lab


CONFIG = Path(os.environ.get('APPDATA', '')) / 'lr-style-mcp' / 'bridge.json'
OUT = Path(os.environ.get('TEMP', '.')) / 'lr-style-mcp' / 'Ảnh thử'


def config():
    return json.loads(CONFIG.read_text(encoding='utf-8'))


def call(client, command, **args):
    reply = client.call(command, **args)
    if not reply.get('ok'):
        raise AssertionError(reply.get('error'))
    return reply['result']


def code(client, command, **args):
    reply = client.call(command, **args)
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
        call(client, 'snapshot_restore', photo_id=photo_id, snapshot_id=snapshot)


def verify_plugin():
    failures = []
    rows = []
    log_path = Path(__file__).resolve().parent / 'out' / 'verify-plugin.jsonl'
    log_path.parent.mkdir(parents=True, exist_ok=True)

    def check(label, action):
        detail = ''
        try:
            action()
            status = 'PASS'
        except Exception as exc:
            failures.append(label)
            status, detail = 'FAIL', str(exc)
        rows.append(label)
        print(status + ' ' + label + (': ' + detail if detail else ''), flush=True)
        with log_path.open('a', encoding='utf-8') as log:
            entry = {'check': label, 'status': status, 'detail': detail}
            log.write(json.dumps(entry, ensure_ascii=False) + '\n')

    print('Chuẩn bị: catalog thử, bản sao RAW và JPEG, ảnh A và B, ảnh offline không có Smart Preview,\n'
          'ảnh offline có Smart Preview và ảnh lớn để xuất 4096 px. Tắt ghi XMP tự động.\n'
          'Gỡ plugin cũ, thêm lại plugin trong Plug-in Manager và khởi động lại Lightroom.\n'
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
        ask('Mở catalog KHÔNG có trong allowed_catalogs.json, chọn một ảnh; chờ plugin khởi động')
        with Bridge(config()) as client:
            assert call(client, 'ping')['catalog_allowed'] is False
            photo = selected(client)
            before = settings(client, photo)
            assert code(client, 'set_settings', photo_id=photo,
                        settings={'Exposure2012': 2}) == 'CATALOG_NOT_ALLOWED'
            assert code(client, 'snapshot_create', photo_id=photo, name='guard') == 'CATALOG_NOT_ALLOWED'
            assert settings(client, photo) == before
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
                assert reply['id'] == request_id and reply['error']['code'] == 'UNAUTHORIZED'
            finally:
                client.config['token'] = token
            assert settings(client, photo) == before
    check('Token sai hoặc thiếu không thay đổi ảnh', unauthorized)

    def selection():
        with Bridge(config()) as client:
            ask('Bỏ chọn tất cả ảnh')
            assert code(client, 'get_selected_photo') == 'NO_PHOTO'
            ask('Chọn đúng hai ảnh')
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
            reply = client.call('render_preview', photo_id=selected(client), long_edge=512, out_dir=str(OUT))
            assert reply['error']['code'] == 'SOURCE_MISSING' and reply['error'].get('hint')
    check('Ảnh offline trả SOURCE_MISSING và hint', missing_source)

    def smart_preview():
        ask('Chọn ảnh offline CÓ Smart Preview')
        with Bridge(config()) as client:
            info = call(client, 'get_selected_photo')
            print('has_smart_preview:', info['has_smart_preview'], flush=True)
            assert info['has_smart_preview'] is True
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
                reply = client.call('snapshot_restore', photo_id=photo, snapshot_id=snap)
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
            thread = threading.Thread(target=lambda: response.append(first.call(
                'render_preview', photo_id=photo, long_edge=4096, out_dir=str(OUT))))
            thread.start()
            time.sleep(0.1)
            assert thread.is_alive(), 'Render kết thúc quá nhanh; dùng ảnh lớn hơn để thử lại'
            second_result = None
            try:
                with Bridge(config(), timeout=2) as second:
                    second_result = second.call('ping', _reconnect=False)
            except (OSError, TimeoutError, ConnectionError):
                pass
            thread.join(60)
            assert not thread.is_alive() and response and response[0].get('ok'), response
            assert second_result is None or second_result.get('error', {}).get('code') == 'BUSY'
    check('Client thứ hai không cắt render của client đầu', busy)

    def handler_error():
        with Bridge(config()) as client:
            reply = client.call('set_settings', photo_id=selected(client), settings='invalid')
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

    print(f'Kết quả: {len(rows) - len(failures)}/{len(rows)} PASS', flush=True)
    return 1 if failures else 0
