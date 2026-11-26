from __future__ import annotations

import asyncio
import json
import threading
import anyio
import tempfile
import time
from dataclasses import asdict
from io import BytesIO
from pathlib import Path

import numpy as np
from mcp.server.mcpserver import MCPServer, Image
from mcp.types import TextContent
from PIL import Image as PILImage, ImageOps

from .bridge import Bridge, BridgeError
from .fingerprint import analyze, hints
from .imaging import compose_side_by_side, load_image, read_crs_xmp
from .match import match, load_gains
from . import session

TEMP = Path(tempfile.gettempdir()) / 'lr-style-mcp'
TEMP.mkdir(parents=True, exist_ok=True)
for old in TEMP.iterdir():
    try:
        if old.is_file() and old.stat().st_mtime < time.time() - 3600:
            old.unlink()
    except OSError:
        pass

server = MCPServer('lightroom-style-match')
bridge = Bridge()
operation_lock = asyncio.Lock()
pending_render = None


def report(fp):
    result = asdict(fp)
    for key, value in result.items():
        if isinstance(value, np.ndarray):
            result[key] = value.tolist()
    result['tint_zones'] = {
        name: {'L': int(level), 'ab': fp.tint[index].tolist(),
               'valid': bool(fp.tint_valid[index]), 'neutral_support': float(fp.neutral_support[index])}
        for index, (name, level) in enumerate((('dark_15', 15), ('dark_30', 30), ('mid_45', 45),
                                                ('mid_60', 60), ('highlight_75', 75), ('highlight_90', 90)))
    }
    result['hints'] = {'note': 'Content-dependent hints for reference only', 'tone': fp.tone,
                       'chroma_mean': fp.chroma_mean, 'chroma_p90': fp.chroma_p90,
                       'bands': {key: asdict(value) for key, value in fp.bands.items()}}
    return result


def error(exc):
    if isinstance(exc, BridgeError):
        return {'error': exc.as_dict()}
    return {'error': {'code': getattr(exc, 'code', 'INTERNAL_ERROR'), 'message': str(exc)}}


async def selected():
    return await bridge.call('get_selected_photo')


async def preview(photo):
    global pending_render
    task = asyncio.create_task(bridge.call('render_preview', photo_id=photo['photo_id'],
                                           long_edge=1024, out_dir=str(TEMP)))
    try:
        result = await asyncio.shield(task)
    except asyncio.CancelledError:
        pending_render = task

        def remove_when_finished(render):
            global pending_render
            pending_render = None
            try:
                Path(render.result()['path']).unlink(missing_ok=True)
            except (Exception, asyncio.CancelledError):
                pass
        task.add_done_callback(remove_when_finished)
        raise
    return Path(result['path'])


def jpeg(path):
    with PILImage.open(path) as image:
        image = ImageOps.exif_transpose(image).convert('RGB')
        image.thumbnail((1024, 1024), PILImage.Resampling.LANCZOS)
        output = BytesIO()
        image.save(output, 'JPEG', quality=80, optimize=True)
        return output.getvalue()


@server.tool()
async def lr_status() -> dict:
    """Report Lightroom connection, catalog and selected photo."""
    try:
        info = await bridge.call('ping')
        info.pop('keys', None)
        try:
            info['selected_photo'] = await selected()
        except BridgeError as exc:
            if exc.code in ('LR_NOT_CONNECTED', 'LR_BUSY', 'LR_BLOCKED'):
                raise
            info['selected_photo'] = None
            info['selection_error'] = exc.as_dict()
        info['connected'] = True
        info['latest_session'] = session.latest_in_catalog(info['catalog_path'])
        return info
    except BridgeError as exc:
        return error(exc)


@server.tool()
async def lr_get_settings() -> dict:
    """Read develop settings for the selected photo."""
    try:
        photo = await selected()
        return {'photo': photo, 'settings': await bridge.call('get_settings', photo_id=photo['photo_id'])}
    except BridgeError as exc:
        return error(exc)


def save_session(path, data):
    try:
        session.save(path, data)
    except (OSError, ValueError) as exc:
        raise BridgeError('RECOVERY_WRITE_FAILED', str(exc)) from exc


async def open_session(catalog, photo, settings, timeout=None):
    try:
        path, data = session.create(catalog, photo, settings)
    except (OSError, ValueError) as exc:
        raise BridgeError('RECOVERY_WRITE_FAILED', str(exc)) from exc
    try:
        result = await bridge.call('snapshot_create', photo_id=photo['photo_id'],
                                   name=f"StyleMatch {data['started_at']}", timeout=timeout)
        data['snapshot_id'] = result['snapshot_id']
        save_session(path, data)
    except BridgeError as exc:
        if exc.code == 'RECOVERY_WRITE_FAILED':
            raise
    except asyncio.CancelledError:
        with anyio.CancelScope(shield=True):
            data['status'], data['report'] = 'done', {'stop_reason': 'cancelled', 'snapshot': False}
            save_session(path, data)
        raise
    return path, data


async def journaled_set(path, data, photo_id, values, **kwargs):
    data['written_keys'] = sorted(set(data['written_keys']) | set(values))
    save_session(path, data)
    result = await bridge.set_settings(photo_id, values, **kwargs)
    data['last_written_settings'] = result['readback']
    save_session(path, data)
    if result.get('failed'):
        raise BridgeError('SET_FAILED', json.dumps(result['failed'], ensure_ascii=False))
    return result


@server.tool()
async def lr_set_settings(settings: dict) -> dict:
    """Apply supported global develop settings and return the actual readback."""
    if 'MaskGroupBasedCorrections' in settings:
        return error(BridgeError('UNKNOWN_KEY', 'MaskGroupBasedCorrections'))
    if operation_lock.locked() or pending_render is not None:
        return error(BridgeError('BUSY'))
    async with operation_lock:
        try:
            info = await bridge.call('ping')
            photo = await selected()
            if photo.get('process_version') not in bridge.keys['process_versions_accepted']:
                raise BridgeError('OLD_PROCESS_VERSION', hint='Nâng cấp Process Version trong Lightroom.')
            unknown = set(settings) - set(bridge.keys['keys'])
            if unknown:
                raise BridgeError('UNKNOWN_KEY', ', '.join(sorted(unknown)))
            current = await bridge.call('get_settings', photo_id=photo['photo_id'])
            found = session.latest(info['catalog_path'], photo['photo_id'])
            if not found or session.differences(current, found[1]['last_written_settings'], bridge.keys):
                found = await open_session(info['catalog_path'], photo, current)
            path, data = found
            # Return partial failures to preserve the existing public contract.
            data['written_keys'] = sorted(set(data['written_keys']) | set(settings))
            save_session(path, data)
            result = await bridge.set_settings(photo['photo_id'], settings)
            data['last_written_settings'] = result['readback']
            save_session(path, data)
            return result
        except BridgeError as exc:
            return error(exc)


@server.tool()
async def analyze_image(path: str) -> dict:
    """Analyze a reference image; tone and HSL hints depend on image content."""
    try:
        return report(analyze(load_image(path)))
    except (ValueError, OSError) as exc:
        return error(exc)


@server.tool()
async def analyze_current() -> dict:
    """Analyze the currently selected Lightroom photo."""
    if operation_lock.locked() or pending_render is not None:
        return error(BridgeError('BUSY'))
    async with operation_lock:
        path = None
        try:
            path = await preview(await selected())
            return report(analyze(load_image(path)))
        except (BridgeError, ValueError, OSError) as exc:
            return error(exc)
        finally:
            if path:
                path.unlink(missing_ok=True)


@server.tool()
async def view_current() -> Image | dict:
    """Render the current photo as a JPEG."""
    if operation_lock.locked() or pending_render is not None:
        return error(BridgeError('BUSY'))
    async with operation_lock:
        path = None
        try:
            path = await preview(await selected())
            return Image(data=jpeg(path), format='jpeg')
        except (BridgeError, ValueError, OSError) as exc:
            return error(exc)
        finally:
            if path:
                path.unlink(missing_ok=True)


@server.tool()
async def compare(reference_path: str):
    """Compare reference (left) and current photo; hints depend on image content."""
    if operation_lock.locked() or pending_render is not None:
        return error(BridgeError('BUSY'))
    async with operation_lock:
        path = None
        try:
            ref = analyze(load_image(reference_path))
            path = await preview(await selected())
            cur = analyze(load_image(path))
            data = {'reference': report(ref), 'current': report(cur), 'hints': hints(ref, cur),
                    'tint_delta': (cur.tint - ref.tint).tolist(), 'median_l_delta': cur.median_l - ref.median_l}
            return [Image(data=compose_side_by_side(reference_path, path), format='jpeg').to_image_content(),
                    TextContent(type='text', text=json.dumps(data, ensure_ascii=False))]
        except (BridgeError, ValueError, OSError) as exc:
            return error(exc)
        finally:
            if path:
                path.unlink(missing_ok=True)


@server.tool()
async def match_style(reference_path: str, brightness: str = 'keep', time_budget_s: float = 45) -> dict:
    """Match the selected photo to a reference, retaining a recoverable global-settings session."""
    global pending_render
    started = time.monotonic()
    if (isinstance(time_budget_s, bool) or not isinstance(time_budget_s, (float, int))
            or not 10 <= time_budget_s <= 100 or brightness not in ('keep', 'match')):
        return error(BridgeError('INVALID_ARGUMENT'))
    if operation_lock.locked() or pending_render is not None:
        return error(BridgeError('BUSY'))
    async with operation_lock:
        try:
            info = await bridge.call('ping', timeout=time_budget_s)
            photo = await bridge.call('get_selected_photo', timeout=max(0, started + time_budget_s - time.monotonic()))
            if photo.get('process_version') not in bridge.keys['process_versions_accepted']:
                raise BridgeError('OLD_PROCESS_VERSION')
            if photo.get('source_missing') and photo.get('has_smart_preview') is False:
                raise BridgeError('SOURCE_MISSING')
            if photo.get('source_missing') and photo.get('has_smart_preview') is None:
                probe = await bridge.call('render_preview', photo_id=photo['photo_id'], long_edge=512,
                                          out_dir=str(TEMP), timeout=max(0, started + time_budget_s -
                                                                         time.monotonic()))
                Path(probe['path']).unlink(missing_ok=True)
            gains = load_gains(photo['process_version'])
            reference = analyze(load_image(reference_path))
            crs = read_crs_xmp(reference_path)
            original = await bridge.call('get_settings', photo_id=photo['photo_id'],
                                         timeout=max(0, started + time_budget_s - time.monotonic()))
            path, data = await open_session(info['catalog_path'], photo, original,
                                            timeout=max(0, started + time_budget_s -
                                                        (gains['finalize_p95'] + 1) - time.monotonic()))
        except (BridgeError, ValueError, OSError) as exc:
            return error(exc)

        deadline = started + time_budget_s - (gains['finalize_p95'] + 1)
        end = started + time_budget_s
        table = bridge.keys['keys']
        family = 'raw' if photo['is_raw'] else 'jpeg'
        stop = threading.Event()
        loop = asyncio.get_running_loop()
        best = {'settings': dict(original), 'fp': None}
        failure = None
        result_report = None
        cancelled = False

        def remaining(limit):
            return max(0, limit - time.monotonic())

        async def evaluate_async(settings):
            nonlocal failure
            if stop.is_set():
                raise BridgeError('CANCELLED')
            values = {key: settings.get(key, original.get(key, table[key]['default']))
                      for key in (set(data['written_keys']) | set(settings))
                      if key in table and table[key].get('format', 'both') in ('both', family)
                      and (key in data['written_keys'] or settings.get(key) != original.get(key, table[key]['default']))}
            try:
                if values:
                    await journaled_set(path, data, photo['photo_id'], values, timeout=remaining(deadline),
                                        history_name='Style match')
                if stop.is_set():
                    raise BridgeError('CANCELLED')
                rendered = await bridge.call('render_preview', photo_id=photo['photo_id'], long_edge=512,
                                             out_dir=str(TEMP), timeout=remaining(deadline))
                preview_path = Path(rendered['path'])
                try:
                    return await asyncio.to_thread(lambda: analyze(load_image(preview_path)))
                finally:
                    preview_path.unlink(missing_ok=True)
            except BridgeError as exc:
                failure = exc
                raise

        def evaluate(settings):
            if stop.is_set():
                raise BridgeError('CANCELLED')
            return asyncio.run_coroutine_threadsafe(evaluate_async(settings), loop).result()

        def on_best(settings, fp):
            best['settings'], best['fp'] = settings, fp

        def run_match():
            return match(reference, evaluate, original, gains, bridge.keys, brightness, deadline,
                         'raw' if photo['is_raw'] else 'non-raw', gains['t_eval_p95'], crs=crs,
                         on_best=on_best)

        task = asyncio.create_task(asyncio.to_thread(run_match))
        try:
            _, result_report = await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
            stop.set()
        except Exception as exc:
            failure = BridgeError('MATCH_FAILED', str(exc))
        finally:
            with anyio.CancelScope(shield=True):
                with anyio.move_on_after(remaining(end)) as final_timeout:
                    try:
                        try:
                            if not task.done():
                                _, result_report = await asyncio.shield(task)
                            elif result_report is None and not failure:
                                _, result_report = task.result()
                        except Exception as exc:
                            failure = BridgeError('MATCH_FAILED', str(exc))
                        if result_report is None:
                            result_report = {}
                        if cancelled:
                            result_report['stop_reason'] = 'cancelled'
                        elif failure:
                            result_report['stop_reason'] = ('TARGET_CHANGED' if failure.code == 'TARGET_CHANGED'
                                                            else 'export_failed' if failure.code == 'EXPORT_FAILED'
                                                            else 'time_budget' if failure.code == 'LR_BLOCKED'
                                                            else failure.code)
                        desired = {key: best['settings'].get(key, original.get(key, table[key]['default']))
                                   for key in data['written_keys']}
                        if desired and (cancelled or failure or session.differences(
                                {k: data['last_written_settings'].get(k, table[k]['default']) for k in desired},
                                desired, table)):
                            await journaled_set(path, data, photo['photo_id'], desired, finalize=True,
                                                history_name='Style match (kết quả)', timeout=remaining(end))
                        result_report['snapshot'] = bool(data['snapshot_id'])
                        result_report['elapsed'] = time.monotonic() - started
                        for key, change in result_report.get('changed', {}).items():
                            change['overridden'] = original.get(key, table[key]['default']) != table[key]['default']
                        if best['fp'] is not None:
                            result_report['highlight_tint'] = {
                                label: {'ab': fp.tint[4].tolist(), 'confidence': float(fp.tint_confidence[4]),
                                        'valid': bool(fp.tint_valid[4]),
                                        'bin90': {'ab': fp.tint[5].tolist(),
                                                  'confidence': float(fp.tint_confidence[5])}}
                                for label, fp in (('reference', reference), ('result', best['fp']))}
                        data['status'], data['report'] = 'done', result_report
                        save_session(path, data)
                    except (BridgeError, OSError, ValueError) as exc:
                        result_report = error(exc)
                if final_timeout.cancel_called:
                    stop.set()
                    if not task.done():
                        pending_render = task
                        def clear_pending(finished):
                            global pending_render
                            pending_render = None
                            if not finished.cancelled():
                                finished.exception()
                        task.add_done_callback(clear_pending)
                    result_report = error(BridgeError('FINALIZE_TIMEOUT'))
        if cancelled:
            raise asyncio.CancelledError
        return result_report or error(BridgeError('FINALIZE_TIMEOUT'))


@server.tool()
async def revert_last(confirm: bool = False) -> dict:
    """Restore the last session's global settings. Pass confirm=true only after the user explicitly agrees."""
    if operation_lock.locked() or pending_render is not None:
        return error(BridgeError('BUSY'))
    async with operation_lock:
        try:
            info = await bridge.call('ping')
            photo = await selected()
            found = session.latest(info['catalog_path'], photo['photo_id'])
            if not found:
                raise BridgeError('NO_SESSION')
            path, data = found
            current = await bridge.call('get_settings', photo_id=photo['photo_id'])
            diff = session.differences(current, data['last_written_settings'], bridge.keys)
            if diff and not confirm:
                return {'error': {'code': 'NEEDS_CONFIRM', 'message': 'Settings changed since the session.',
                                  'fields': diff}}
            table = bridge.keys['keys']
            values = {key: data['start_settings'].get(key, table[key]['default']) for key in data['written_keys']}
            if values:
                result = await bridge.set_settings(photo['photo_id'], values, history_name='Revert style match')
                if result.get('failed'):
                    raise BridgeError('SET_FAILED', str(result['failed']))
            current = await bridge.call('get_settings', photo_id=photo['photo_id'])
            actual = {key: current.get(key, table[key]['default']) for key in values}
            diff = session.differences(actual, values, table)
            if not diff:
                data['status'] = 'reverted'
                save_session(path, data)
            return {'restored': '100%' if not diff else None, 'differences': diff}
        except (BridgeError, OSError, ValueError) as exc:
            return error(exc)
