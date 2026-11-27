from __future__ import annotations

import asyncio
import json
import math
import os
import time
import uuid
from pathlib import Path


class BridgeError(Exception):
    def __init__(self, code, message='', hint='', **details):
        self.code, self.message, self.hint = code, message or code, hint
        self.details = details
        super().__init__(self.message)

    def as_dict(self):
        return {'code': self.code, 'message': self.message, 'hint': self.hint, **self.details}


class Bridge:
    def __init__(self, path=None):
        self._path = Path(path) if path else None
        self.writer = self.response_writer = self.reader = self.request_reader = None
        self.config = self.keys = None
        self.lock = asyncio.Lock()

    @property
    def path(self):
        return self._path or Path(os.environ.get('LRSM_BRIDGE_FILE') or
                                  Path(os.environ.get('APPDATA', Path.home())) /
                                  'lr-style-mcp' / 'bridge.json')

    async def close(self):
        writers = (self.writer, self.response_writer)
        for writer in writers:
            if writer:
                writer.close()
        self.writer = self.response_writer = self.reader = self.request_reader = None
        self.keys = None
        for writer in writers:
            if writer:
                try:
                    await writer.wait_closed()
                except (OSError, RuntimeError):
                    pass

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
                        raise BridgeError(code, error.get('message', ''), error.get('hint', ''),
                                          **{k: v for k, v in error.items() if k not in ('code', 'message', 'hint')})
                    return reply['result']

    async def _connect(self, timeout):
        # After any client leaves, LrSocket re-listens both ports and refuses connections for ~2 s,
        # so every extra connection we open makes things worse: keep the request socket and only
        # replace it when writing to it fails (a listener it was queued on has gone away).
        started = time.monotonic()
        deadline = started + min(timeout, 15)
        connected = False
        if not await _lightroom_running():  # a refused connect alone costs ~2 s on Windows
            raise BridgeError('LR_NOT_CONNECTED', hint='Mở Lightroom và bật plugin Style Match.')
        while time.monotonic() < deadline:
            try:
                self.config = json.loads(self.path.read_text(encoding='utf-8'))
                port = self.config['recv_port']
                self.config['send_port'], self.config['token']
            except (OSError, ValueError, KeyError) as exc:
                raise BridgeError('LR_NOT_CONNECTED', str(exc), 'Mở Lightroom và bật plugin Style Match.') from exc
            if not self.writer:
                try:
                    self.request_reader, self.writer = await asyncio.wait_for(
                        asyncio.open_connection('127.0.0.1', port),
                        min(2.5, max(0.001, deadline - time.monotonic())))
                except (OSError, TimeoutError):
                    if time.monotonic() - started >= 1.0 and not await _lightroom_running():
                        raise BridgeError('LR_NOT_CONNECTED', hint='Mở Lightroom và bật plugin Style Match.')
                    await asyncio.sleep(min(0.2, max(0, deadline - time.monotonic())))
                    continue
                connected = True
                await asyncio.sleep(min(0.25, max(0, deadline - time.monotonic())))
            try:
                self.reader, self.response_writer = await asyncio.wait_for(
                    asyncio.open_connection('127.0.0.1', self.config['send_port'], limit=1024 * 1024),
                    min(2.5, max(0.001, deadline - time.monotonic())))
                info = await self._exchange('ping', {}, min(1.0, max(0.001, deadline - time.monotonic())))
                self.keys = info['keys']
                return
            except BridgeError:
                await self.close()
                raise
            except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
                await self.close()  # the request socket died; open a fresh one
            except (OSError, TimeoutError, ConnectionError, ValueError, KeyError):
                if self.response_writer:
                    self.response_writer.close()
                self.reader = self.response_writer = None
                if self.writer and self.writer.is_closing():
                    await self.close()
            await asyncio.sleep(min(0.1, max(0, deadline - time.monotonic())))
        await self.close()
        if not connected:
            raise BridgeError('LR_NOT_CONNECTED', hint='Mở Lightroom và bật plugin Style Match.')
        raise BridgeError('LR_BUSY', hint='Chỉ chạy một client MCP một lúc, và đóng hộp thoại đang mở '
                                          'trong Lightroom nếu có.')

    async def call(self, command, *, timeout=None, **args):
        default = 60 if command == 'region_render' else (
            45 if command.startswith('mask') else 30 if command == 'render_preview' else 10)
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


async def _lightroom_running():
    """Cheap check that tells 'Lightroom closed' apart from 'plugin is re-listening'.

    When unsure (tasklist failed or is unavailable) assume it runs, so we never report a false
    LR_NOT_CONNECTED; the 15 s handshake deadline still ends the wait.
    """
    if os.name != 'nt':
        return True
    process = None
    try:
        process = await asyncio.create_subprocess_exec(
            'tasklist', '/FI', 'IMAGENAME eq Lightroom.exe', '/NH',
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, creationflags=0x08000000)  # CREATE_NO_WINDOW
        output, _ = await asyncio.wait_for(process.communicate(), 3)
    except Exception:
        if process and process.returncode is None:
            process.kill()
        return True
    if process.returncode != 0:
        return True
    return b'lightroom.exe' in output.lower()
