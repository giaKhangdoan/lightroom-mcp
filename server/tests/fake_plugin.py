"""Small TCP implementation of the phase 04 plugin protocol for tests."""
import json
import copy
import math
import select
import socket
import struct
import threading
import time
import uuid
from pathlib import Path

import numpy as np
from PIL import Image
from scenes import make_scenes
from toy_render import toy_render

KEYS = Path(__file__).resolve().parents[2] / 'plugin' / 'StyleMatch.lrplugin' / 'keys.json'



# Fake plugins currently 'running Lightroom'; tests use this instead of looking for Lightroom.exe.
LIVE = set()

class FakePlugin:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.path = self.directory / 'bridge.json'
        self.keys = json.loads(KEYS.read_text(encoding='utf-8'))
        self.settings = {k: v['default'] for k, v in self.keys['keys'].items()}
        self.settings.update(ProcessVersion='15.4', WhiteBalance='Custom', ToneCurveName2012='Custom')
        self.scene = next(iter(make_scenes(size=256, include_real=False).values()))
        self.wrong_token = self.partial_apply = self.old_pv = self.catalog_not_allowed = False
        self.is_raw = True
        self.delay_readback_s = self.render_delay_s = 0
        self.switch_target_after_n = None
        self.catalog_path = 'test.lrcat'
        self.render_count = 0
        self.render_times = []
        self.render_delays_s = []
        self.render_delay_after = False
        self.export_fails_on = None
        self.photos = {'photo-1': self.settings, 'photo-2': self.settings.copy()}
        self.port_taken = self.snapshot_fails = self.export_fails = False
        self.no_photo = self.multiple_photos = self.source_missing = False
        self.needs_develop = self.snapshot_not_found = False
        self.readback_offset = 0
        self.no_detection = set()
        self.gradient_write_fails = False
        self.replace_mismatch = False
        self.mask_delete_fails = False
        self.commit_lag_s = 0  # real LR commits controller edits to develop settings ~2-3 s late
        self.pending_commit = None
        self.disconnect_command = None
        self.rebind_on_disconnect = True
        self.dead_connections = 0
        self.rebind_started = threading.Event()
        self.commands = []
        self.region_render_count = 0
        self.photo_id = 'photo-1'
        self.photo_path = None
        self.references = {}
        self.ref_collection = set()
        self.file_name = 'Ảnh.jpg'
        self.start()

    def start(self):
        LIVE.add(self)
        self.stopped = False
        self.token = uuid.uuid4().hex
        self.sockets = []
        occupied = None
        if self.port_taken:
            occupied = socket.socket()
            occupied.bind(('127.0.0.1', 0))
            occupied.listen()
            self.occupied_port = occupied.getsockname()[1]
        for index in range(2):
            sock = socket.socket()
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(('127.0.0.1', self.occupied_port if occupied and index == 0 else 0))
            except OSError:
                sock.bind(('127.0.0.1', 0))
            sock.listen(2)
            sock.settimeout(0.2)
            self.sockets.append(sock)
        if occupied:
            occupied.close()
        self.path.write_text(json.dumps({'recv_port': self.sockets[0].getsockname()[1],
                                         'send_port': self.sockets[1].getsockname()[1],
                                         'token': 'wrong' if self.wrong_token else self.token,
                                         'plugin_version': '0.4.0', 'started_at': int(time.time())}),
                             encoding='utf-8')
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def stop(self):
        LIVE.discard(self)
        self.stopped = True
        for sock in self.sockets:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()
        for conn in getattr(self, 'connections', []):
            try:
                conn.shutdown(socket.SHUT_RDWR)
                conn.close()
            except OSError:
                pass
        self.thread.join(timeout=5)
        if self.thread.is_alive():
            raise RuntimeError('fake plugin thread did not stop')

    def restart(self):
        self.stop()
        self.start()

    def serve(self):
        while not self.stopped:
            self.connections = []
            try:
                try:
                    request, _ = self.sockets[0].accept()
                except socket.timeout:
                    continue
                self.connections.append(request)
                # A request connection invalidates the current send listener and connection.
                try:
                    self.sockets[1].settimeout(0.05)
                    response, _ = self.sockets[1].accept()
                    response.shutdown(socket.SHUT_RDWR)
                    response.close()
                except (socket.timeout, OSError):
                    pass
                port = self.sockets[1].getsockname()[1]
                self.sockets[1].close()
                time.sleep(0.1)
                if self.stopped:
                    break
                sender = socket.socket()
                sender.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sender.bind(('127.0.0.1', port))
                sender.listen(2)
                sender.settimeout(0.2)
                self.sockets[1] = sender
                pending = b''
                while not self.stopped:
                    ready, _, _ = select.select([request], [], [], 0.1)
                    if not ready:
                        continue
                    chunk = request.recv(65536)
                    if not chunk:
                        break
                    pending += chunk
                    while b'\n' in pending:
                        line, pending = pending.split(b'\n', 1)
                        msg = json.loads(line)
                        try:
                            result = self.dispatch(msg)
                            reply = {'id': msg['id'], 'ok': True, 'result': result}
                        except FakeError as exc:
                            reply = {'id': msg['id'], 'ok': False,
                                     'error': {'code': str(exc), 'message': str(exc),
                                               'hint': 'B?m OK trong Lightroom n?u c? h?p tho?i.'
                                               if str(exc) == 'NO_DETECTION' else '', **exc.details}}
                        if len(self.connections) > 1:
                            ready, _, _ = select.select([self.connections[1]], [], [], 0)
                            if ready and not self.connections[1].recv(1, socket.MSG_PEEK):
                                self.connections.pop().close()
                        if len(self.connections) == 1:
                            while not self.stopped:
                                try:
                                    response, _ = sender.accept()
                                    self.connections.append(response)
                                    break
                                except socket.timeout:
                                    continue
                        if self.stopped:
                            break
                        try:
                            self.connections[1].sendall(
                                (json.dumps(reply, ensure_ascii=False) + '\n').encode('utf-8'))
                        except OSError:
                            self.connections.pop().close()
            except (OSError, ValueError):
                pass
            finally:
                for conn in self.connections:
                    conn.close()
                if self.connections and not self.stopped and self.rebind_on_disconnect:
                    self.rebind_listeners()

    def rebind_listeners(self):
        try:
            ports = [sock.getsockname()[1] for sock in self.sockets]
            self.rebind_started.set()
            ready, _, _ = select.select([self.sockets[0]], [], [], 0.15)
            if ready:
                dead, _ = self.sockets[0].accept()
                self.dead_connections += 1
                self.sockets[0].close()
                # Windows resets connections queued on a listener that goes away; mimic that.
                dead.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('hh', 1, 0))
                dead.close()
            for sock in self.sockets:
                sock.close()
            time.sleep(0.12)
            if self.stopped:
                return
            for index, port in enumerate(ports):
                sock = socket.socket()
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(('127.0.0.1', port))
                sock.listen(2)
                sock.settimeout(0.2)
                self.sockets[index] = sock
        except (OSError, ValueError):
            if not self.stopped:
                raise
        finally:
            self.rebind_started.clear()

    def dispatch(self, msg):
        if msg.get('token') != self.token:
            raise FakeError('UNAUTHORIZED')
        cmd, args = msg['cmd'], msg.get('args', {})
        self.commands.append((cmd, args))
        if self.pending_commit and time.monotonic() >= self.pending_commit[0]:
            _, photo_id, masks = self.pending_commit
            self.photos[photo_id]['MaskGroupBasedCorrections'] = masks  # overwrites any write made meanwhile
            self.pending_commit = None
        if cmd == self.disconnect_command:
            for conn in self.connections:
                conn.shutdown(socket.SHUT_RDWR)
            raise ConnectionError('simulated disconnect')
        if self.switch_target_after_n is not None and len(self.commands) > self.switch_target_after_n:
            self.photo_id = 'photo-2'
            self.settings = self.photos['photo-2']
            self.switch_target_after_n = None
        self.settings = self.photos[self.photo_id]
        if cmd not in ('ping', 'get_selected_photo', 'get_settings', 'render_preview') and self.catalog_not_allowed:
            raise FakeError('CATALOG_NOT_ALLOWED')
        if cmd == 'ping':
            return {'lr_version': {'major': 13}, 'plugin_version': '0.4.0', 'catalog_path': self.catalog_path,
                    'catalog_allowed': not self.catalog_not_allowed, 'keys': self.keys, 'has_mask_api': True}
        if cmd == 'get_selected_photo':
            self.settings = self.photos[self.photo_id]
            if self.no_photo:
                raise FakeError('NO_PHOTO')
            if self.multiple_photos:
                raise FakeError('MULTIPLE_PHOTOS')
            return {'photo_id': self.photo_id, 'file_name': self.file_name, 'is_raw': self.is_raw,
                    'process_version': '10.0' if self.old_pv else self.settings['ProcessVersion'],
                    'crop': {'left': 0, 'top': 0, 'right': 1, 'bottom': 1, 'angle': 0},
                    'orientation': 'AB', 'source_missing': self.source_missing, 'has_smart_preview': None,
                    'path': self.photo_path}
        if cmd == 'ref_import':
            from lr_style_mcp import refs
            path = args.get('path', '')
            if not refs.is_reference(path) or str(refs.refs_dir()) != args.get('refs_dir'):
                raise FakeError('INVALID_ARGUMENT')
            reused = path in self.references
            if not reused:
                self.references[path] = str(uuid.uuid4())
            self.ref_collection.add(self.references[path])
            self.photos.setdefault(self.references[path], copy.deepcopy(self.photos['photo-1']))
            return {'photo_id': self.references[path], 'reused': reused}
        if cmd == 'region_render':
            self.region_render_count += 1
            photo, user = args['photo_id'], args['user_photo_id']
            if user in self.ref_collection:
                raise FakeError('REFERENCE_PHOTO')
            if self.photo_id != user:
                raise FakeError('TARGET_CHANGED')
            reference = photo != user
            if reference and photo not in self.ref_collection:
                raise FakeError('PHOTO_NOT_FOUND')
            if photo not in self.photos:
                raise FakeError('PHOTO_NOT_FOUND')
            regions = args.get('regions', ['subject'])
            if not regions or len(set(regions)) != len(regions) or any(x not in ('subject', 'sky') for x in regions):
                raise FakeError('INVALID_ARGUMENT')
            created, detected, renders, mask_ids = [], {}, {}, {}
            start = time.monotonic()
            self.photo_id = photo
            self.settings = self.photos[photo]
            def call(command, **kwargs):
                return self.dispatch({'token': self.token, 'cmd': command, 'args': {'photo_id': photo, **kwargs}})
            def inject(step):
                if args.get('fail_after') == step:
                    raise FakeError('INJECTED_FAILURE')
            try:
                inject('select')
                if reference and self.photos[photo].get('MaskGroupBasedCorrections'):
                    call('masks_write', replace=[])
                render_args = {'out_dir': args['out_dir'], 'long_edge': args.get('long_edge', 512)}
                renders['base'] = call('render_preview', **render_args)['path']
                for kind in regions:
                    if kind in self.no_detection:
                        detected[kind] = False
                        continue
                    mask_id = call('mask_create', kind=kind)['mask_id']
                    created.append(mask_id)
                    mask_ids[kind], detected[kind] = mask_id, True
                    inject('mask')
                    call('mask_set', mask_id=mask_id, params={'local_Exposure': -4})
                    if self.commit_lag_s:
                        time.sleep(self.commit_lag_s)
                    renders[kind] = call('render_preview', **render_args)['path']
                    inject('render')
                    if not reference or kind != regions[-1]:
                        call('mask_set', mask_id=mask_id, params={'local_Exposure': 0})
                        if self.commit_lag_s:
                            time.sleep(self.commit_lag_s)
                            call('get_settings')
                if reference or not args.get('keep_masks'):
                    current = self.photos[photo].get('MaskGroupBasedCorrections', [])
                    call('masks_write', replace=[] if reference else [m for m in current
                         if m['CorrectionID'] not in created])
                return {'renders': renders, 'detected': detected, 'mask_ids': mask_ids,
                        'timings_ms': {'total': (time.monotonic() - start) * 1000}, 'restored': True}
            except FakeError as exc:
                current = self.photos[photo].get('MaskGroupBasedCorrections', [])
                try:
                    if self.mask_delete_fails:
                        raise FakeError('MASK_DELETE_FAILED')
                    call('masks_write', replace=[] if reference else [m for m in current
                         if m['CorrectionID'] not in created], cleanup=True)
                except FakeError:
                    if reference:
                        exc = FakeError('REF_RESTORE_FAILED')
                if not reference:
                    current = self.photos[photo].get('MaskGroupBasedCorrections', [])
                    exc.details = {'created_mask_ids': created, 'remaining_mask_ids': [x for x in created
                                   if any(m['CorrectionID'] == x for m in current)]}
                raise exc
            finally:
                self.photo_id = user
                self.settings = self.photos[user]
        if args.get('photo_id') not in self.photos:
            raise FakeError('PHOTO_NOT_FOUND')
        if cmd in ('set_settings', 'render_preview', 'snapshot_create', 'snapshot_restore',
                   'mask_create', 'mask_set', 'mask_list', 'mask_delete', 'masks_write'):
            if args['photo_id'] != self.photo_id and not (cmd == 'set_settings' and args.get('finalize')) \
                    and not (cmd == 'masks_write' and args.get('cleanup')):
                raise FakeError('TARGET_CHANGED')
        if cmd == 'get_settings':
            return copy.deepcopy(self.photos[args['photo_id']])
        if cmd in ('mask_create', 'mask_set', 'mask_list', 'mask_delete', 'masks_write'):
            settings = self.photos[args['photo_id']]
            masks = settings.setdefault('MaskGroupBasedCorrections', [])
            if cmd != 'masks_write' and self.needs_develop:
                raise FakeError('NEEDS_DEVELOP')
            if cmd == 'mask_list':
                return {'masks': [{'mask_id': m['CorrectionID'], 'kind': m.get('kind'),
                                   'name': m.get('CorrectionName')} for m in masks]}
            if cmd == 'mask_create':
                if args['kind'] not in ('subject', 'sky', 'background'):
                    raise FakeError('UNSUPPORTED')
                if args['kind'] in self.no_detection:
                    time.sleep(10)
                    raise FakeError('NO_DETECTION')
                ident = str(uuid.uuid4()).upper()
                masks.append({'CorrectionID': ident, 'kind': args['kind'], 'params': {}, 'CorrectionMasks': [
                    {'What': 'Mask/Image', 'MaskSubType': 1, 'MaskDigest': 'D' + ident[:8], 'ModelVersion': 1,
                     'InputDigest': 'photo', 'MaskName': args['kind'].title() + ' 1'}]})
                return {'mask_id': ident}
            if cmd == 'mask_set':
                from lr_style_mcp.server import LOCAL_PARAMS, number_in
                limits = {sdk: (lo, hi) for sdk, lo, hi in LOCAL_PARAMS.values()}
                if any(k not in limits or not number_in(v, *limits[k]) for k, v in args['params'].items()):
                    raise FakeError('INVALID_ARGUMENT')
                mask = next((m for m in masks if m['CorrectionID'] == args['mask_id']), None)
                if mask is None:
                    raise FakeError('MASK_NOT_FOUND')
                params = mask.setdefault('params', {})
                values = {k: round(v * 50) / 50 if k in (
                    'local_Hue', 'local_Whites', 'local_Blacks', 'local_Texture', 'local_Amount'
                ) else v for k, v in args['params'].items()}
                changed = any(params.get(k) != v for k, v in values.items())
                if self.commit_lag_s:
                    pending = copy.deepcopy(masks)
                    next(m for m in pending if m['CorrectionID'] == args['mask_id'])['params'].update(values)
                    self.pending_commit = (time.monotonic() + self.commit_lag_s, args['photo_id'], pending)
                    return {'values': dict(params, **values), 'changed': changed}
                params.update(values)
                return {'values': copy.deepcopy(params), 'changed': changed}
            if cmd == 'mask_delete':
                if not any(m['CorrectionID'] == args['mask_id'] for m in masks):
                    raise FakeError('MASK_NOT_FOUND')
                if self.mask_delete_fails:
                    raise FakeError('MASK_DELETE_FAILED')
                masks[:] = [m for m in masks if m['CorrectionID'] != args['mask_id']]
                return {'deleted': args['mask_id']}
            if self.gradient_write_fails:
                old = copy.deepcopy(masks)
                masks.append({'CorrectionID': 'corrupt'})
                settings['MaskGroupBasedCorrections'] = old
                raise FakeError('GRADIENT_WRITE_FAILED')
            if 'append' in args:
                entry = copy.deepcopy(args['append'])
                # Real LR drops zero-valued Local* keys, so the plugin's subset readback check fails on them.
                if any(key.startswith('Local') and value == 0 for key, value in entry.items()):
                    raise FakeError('GRADIENT_WRITE_FAILED')
                for component in entry.get('CorrectionMasks', []):
                    if component.get('What') == 'Mask/CircularGradient':
                        component['Flipped'] = True
                masks.append(entry)
            elif not self.replace_mismatch:
                settings['MaskGroupBasedCorrections'] = copy.deepcopy(args['replace'])
            return {'ok': True}

        if cmd == 'set_settings':
            settings = self.photos[args['photo_id']]
            applied, failed, clamped = [], [], []
            if self.delay_readback_s:
                time.sleep(min(3, self.delay_readback_s))
            for key, value in args['settings'].items():
                spec = self.keys['keys'].get(key)
                if not spec:
                    failed.append({'key': key, 'reason': 'UNKNOWN_KEY'})
                elif spec['format'] not in ('both', 'raw' if self.is_raw else 'jpeg'):
                    failed.append({'key': key, 'reason': 'WRONG_KEY_FAMILY'})
                elif (spec.get('type') == 'array' and (not isinstance(value, list) or len(value) < 4
                      or len(value) % 2 or any(not isinstance(n, (float, int)) or isinstance(n, bool)
                                                or not math.isfinite(n) for n in value))) or (
                      spec.get('type') != 'array' and (not isinstance(value, (int, float))
                      or isinstance(value, bool) or not math.isfinite(value))):
                    failed.append({'key': key, 'reason': 'INVALID_VALUE'})
                elif (self.partial_apply and applied) or self.delay_readback_s > 3:
                    failed.append({'key': key, 'reason': 'READBACK_TIMEOUT'})
                else:
                    def norm(n):
                        return max(spec['min'], min(spec['max'], math.floor(n / spec['step'] + .5) * spec['step']))
                    val = [norm(n) for n in value] if isinstance(value, list) else norm(value)
                    numbers = value if isinstance(value, list) else [value]
                    if any(n < spec['min'] or n > spec['max'] for n in numbers):
                        clamped.append({'key': key, 'from': value, 'to': val})
                    if isinstance(val, list) and any(val[i] <= val[i - 2] for i in range(2, len(val), 2)):
                        failed.append({'key': key, 'reason': 'INVALID_VALUE'})
                        continue
                    observed = [n + self.readback_offset for n in val] if isinstance(val, list) else (
                        val + self.readback_offset)
                    settings[key] = observed
                    if self.is_raw and key in ('Temperature', 'Tint'):
                        settings['WhiteBalance'] = 'Custom'
                    if isinstance(val, list):
                        settings['ToneCurveName2012'] = 'Custom'
                    pairs = zip(observed, val) if isinstance(val, list) else [(observed, val)]
                    if all(abs(actual - expected) <= spec['step'] / 2 + 1e-9 for actual, expected in pairs):
                        applied.append(key)
                    else:
                        failed.append({'key': key, 'reason': 'READBACK_TIMEOUT'})
            return {'applied': applied, 'failed': failed, 'clamped': clamped, 'readback': settings.copy()}
        if cmd == 'render_preview':
            if self.source_missing:
                raise FakeError('SOURCE_MISSING')
            self.render_count += 1
            if self.export_fails or self.render_count == self.export_fails_on:
                raise FakeError('EXPORT_FAILED')
            render_start = time.monotonic()
            delay = (self.render_delays_s[self.render_count - 1]
                     if self.render_count <= len(self.render_delays_s) else self.render_delay_s)
            if not self.render_delay_after:
                time.sleep(delay)
            output = Path(args['out_dir'])
            output.mkdir(parents=True, exist_ok=True)
            path = output / (uuid.uuid4().hex + '.jpg')
            rgb = toy_render(self.scene, self.settings)
            for mask in self.settings.get('MaskGroupBasedCorrections', []):
                if mask.get('params', {}).get('local_Exposure') == -4:
                    rgb = rgb.copy()
                    rgb[:, :rgb.shape[1] // 2] *= 0.25
            image = Image.fromarray(np.uint8(np.clip(rgb, 0, 1) * 255))
            image.thumbnail((args['long_edge'], args['long_edge']), Image.Resampling.LANCZOS)
            image.save(path, 'JPEG', quality=85)
            if self.render_delay_after:
                time.sleep(delay() if callable(delay) else delay)
            self.render_times.append((render_start, time.monotonic()))
            return {'path': str(path), 'ms': 0}
        if cmd == 'snapshot_create':
            if self.snapshot_fails:
                raise FakeError('SNAPSHOT_FAILED')
            self.snapshot = copy.deepcopy(self.settings)
            return {'snapshot_id': 'snapshot-1'}
        if cmd == 'snapshot_restore':
            if self.needs_develop:
                raise FakeError('NEEDS_DEVELOP')
            if self.snapshot_not_found or args.get('snapshot_id') != 'snapshot-1' or not hasattr(self, 'snapshot'):
                raise FakeError('SNAPSHOT_NOT_FOUND')
            self.settings.clear()
            self.settings.update(copy.deepcopy(self.snapshot))
            return {'readback': self.settings.copy()}
        raise FakeError('UNKNOWN_COMMAND')


class FakeError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.details = {}
