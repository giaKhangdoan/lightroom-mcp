from __future__ import annotations

import asyncio
import json
import math
import os
import time
import uuid
from pathlib import Path


class BridgeError(Exception):
    def __init__(self, code, message='', hint=''):
        self.code, self.message, self.hint = code, message or code, hint
        super().__init__(self.message)

    def as_dict(self):
        return {'code': self.code, 'message': self.message, 'hint': self.hint}


class Bridge:
    def __init__(self, path=None):
        self._path = Path(path) if path else None
        self.writer = self.response_writer = self.reader = None
        self.config = self.keys = None
        self.lock = asyncio.Lock()

    @property
    def path(self):
        return self._path or Path(os.environ.get('LRSM_BRIDGE_FILE') or
                                  Path(os.environ.get('APPDATA', Path.home())) /
                                  'lr-style-mcp' / 'bridge.json')

    async def close(self):
        for writer in (self.writer, self.response_writer):
            if writer:
                writer.close()
        self.writer = self.response_writer = self.reader = None
        self.keys = None

    async def _exchange(self, command, args, timeout):
        request_id = uuid.uuid4().hex
        payload = {'id': request_id, 'token': self.config['token'], 'cmd': command, 'args': args}
        data = (json.dumps(payload, ensure_ascii=False, allow_nan=False) + '\n').encode('utf-8')
        async with asyncio.timeout(timeout):
            self.writer.write(data)
            await self.writer.drain()
            while True:
                line = await self.reader.readline()
                if not line:
                    raise ConnectionError('Lightroom closed the response socket')
                reply = json.loads(line)
                if reply.get('id') == request_id:
                    if not reply.get('ok'):
                        error = reply.get('error') or {}
                        code = error.get('code', 'INTERNAL_ERROR')
                        if code == 'BUSY':
                            raise BridgeError('LR_BUSY', hint='Chỉ chạy một client MCP một lúc.')
                        raise BridgeError(code, error.get('message', ''), error.get('hint', ''))
                    return reply['result']

    async def _connect(self, timeout):
        deadline = time.monotonic() + min(timeout, 15)
        connected = False
        for attempt in range(2):
            try:
                self.config = json.loads(self.path.read_text(encoding='utf-8'))
                port = self.config['recv_port']
                self.config['send_port'], self.config['token']
            except (OSError, ValueError, KeyError) as exc:
                raise BridgeError('LR_NOT_CONNECTED', str(exc), 'Mở Lightroom và bật plugin Style Match.') from exc
            started = time.monotonic()
            attempt_end = deadline if attempt else started + (deadline - started) / 2
            request_end = min(attempt_end, started + 0.7)
            while time.monotonic() < request_end:
                try:
                    _, self.writer = await asyncio.wait_for(
                        asyncio.open_connection('127.0.0.1', port), min(0.5, request_end - time.monotonic()))
                    connected = True
                    break
                except (OSError, TimeoutError):
                    await asyncio.sleep(min(0.1, max(0, request_end - time.monotonic())))
            if not self.writer:
                continue
            await asyncio.sleep(min(0.25, max(0, attempt_end - time.monotonic())))
            while time.monotonic() < attempt_end:
                try:
                    self.reader, self.response_writer = await asyncio.wait_for(
                        asyncio.open_connection('127.0.0.1', self.config['send_port']),
                        min(0.5, max(0.001, attempt_end - time.monotonic())))
                    info = await self._exchange('ping', {}, min(0.5, max(0.001, attempt_end - time.monotonic())))
                    if time.monotonic() - started < 0.25:
                        await asyncio.sleep(0.25 - (time.monotonic() - started))
                        info = await self._exchange('ping', {}, min(0.5, max(0.001, attempt_end - time.monotonic())))
                    self.keys = info['keys']
                    return
                except BridgeError:
                    await self.close()
                    raise
                except (OSError, TimeoutError, ConnectionError, ValueError, KeyError):
                    if self.response_writer:
                        self.response_writer.close()
                    self.reader = self.response_writer = None
                    await asyncio.sleep(min(0.05, max(0, attempt_end - time.monotonic())))
            await self.close()
        if not connected:
            raise BridgeError('LR_NOT_CONNECTED', hint='Mở Lightroom và bật plugin Style Match.')
        raise BridgeError('LR_BUSY', hint='Chỉ chạy một client MCP một lúc.')

    async def call(self, command, *, timeout=None, **args):
        default = 45 if command.startswith('mask') else 30 if command == 'render_preview' else 10
        deadline = time.monotonic() + timeout if timeout is not None else None
        try:
            if deadline is None:
                await self.lock.acquire()
            else:
                await asyncio.wait_for(self.lock.acquire(), max(0, deadline - time.monotonic()))
        except TimeoutError as exc:
            raise BridgeError('LR_BLOCKED', hint='Ki\u1ec3m tra h\u1ed9p tho\u1ea1i trong Lightroom.') from exc
        try:
            try:
                if self.reader and self.reader.at_eof():
                    await self.close()
                remaining = deadline - time.monotonic() if deadline is not None else None
                if remaining is not None and remaining <= 0:
                    raise TimeoutError()
                if not self.writer:
                    await self._connect(min(15, remaining) if remaining is not None else 15)
                remaining = deadline - time.monotonic() if deadline is not None else default
                if remaining <= 0:
                    raise TimeoutError()
                return await self._exchange(command, args, min(default, remaining))
            except TimeoutError as exc:
                await self.close()
                raise BridgeError('LR_BLOCKED', hint='Kiểm tra hộp thoại trong Lightroom.') from exc
            except (OSError, ConnectionError, ValueError) as exc:
                await self.close()
                raise BridgeError('LR_NOT_CONNECTED', str(exc), 'Mở Lightroom và bật plugin Style Match.') from exc
            except asyncio.CancelledError:
                await self.close()
                raise
        finally:
            self.lock.release()

    async def set_settings(self, photo_id, settings, **kwargs):
        timeout = kwargs.get('timeout')
        deadline = time.monotonic() + timeout if timeout is not None else None
        if not self.keys:
            await self.call('ping', timeout=timeout)
        table = self.keys['keys']
        unknown = [key for key in settings if key not in table or key == 'MaskGroupBasedCorrections']
        if unknown:
            raise BridgeError('UNKNOWN_KEY', ', '.join(unknown))

        def rounded(value, step):
            if isinstance(value, list):
                return [rounded(item, step) for item in value]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                return value
            return round(math.floor(value / step + 0.5) * step, 10)

        values = {key: rounded(value, table[key]['step']) for key, value in settings.items()}
        if deadline is not None:
            kwargs['timeout'] = max(0, deadline - time.monotonic())
        return await self.call('set_settings', photo_id=photo_id, settings=values, **kwargs)
