from __future__ import annotations

import asyncio
import json
import math
import uuid
import zipfile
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
from .match import match, load_gains, match_params
from . import session, refs

TEMP = Path(tempfile.gettempdir()) / 'lr-style-mcp'
TEMP.mkdir(parents=True, exist_ok=True)
for old in TEMP.iterdir():
    try:
        if old.is_file() and old.stat().st_mtime < time.time() - 3600:
            old.unlink()
    except OSError:
        pass

WORKFLOW = """Workflow: compare, then choose brightness (keep or match), then match_style.
match_style matches white balance and colour grading and applies the reference's crs: XMP settings itself.
After compare, read hints and inspect the image: tone, saturation, fade and HSL are the AI's job,
using lr_set_settings. If no_comparable_bins, adjust by eye using compare and lr_set_settings.
Compare again, decide whether masks or light are needed, use mask_* / add_light, then compare and repeat.
AI masks use IDs; people masks are UNSUPPORTED. Mention revert_last if the user dislikes the result.
Call revert_last only when the user asks to undo. If it returns NEEDS_CONFIRM, show the fields to the user.
Call revert_last(confirm=true) only after the user explicitly agrees."""

server = MCPServer('lightroom-style-match', instructions=WORKFLOW)


@server.prompt(description='Style match workflow for Lightroom')
def style_match_workflow() -> str:
    return WORKFLOW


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
    detail = {'code': getattr(exc, 'code', 'INTERNAL_ERROR'), 'message': str(exc)}
    if getattr(exc, 'hint', None):
        detail['hint'] = exc.hint
    return {'error': detail}


async def selected(timeout=None):
    photo = await bridge.call('get_selected_photo', timeout=timeout)
    if refs.is_reference(photo.get('path')):
        raise BridgeError('REFERENCE_PHOTO',
                          hint='Chọn ảnh của bạn, không chọn ảnh trong collection Style Match – references')
    return photo


async def ensure_reference(path):
    """Caller holds operation_lock."""
    sha1, copy_path = await asyncio.to_thread(refs.ref_copy, path)
    if not (await bridge.call('ping'))['catalog_allowed']:
        raise BridgeError('CATALOG_NOT_ALLOWED')
    photo = await bridge.call('ref_import', path=str(copy_path), refs_dir=str(refs.refs_dir()))
    return sha1, photo['photo_id']


async def render_regions(photo_id, user_photo_id, regions=None, keep_masks=False):
    """Caller must hold operation_lock; user_photo_id must come from selected()."""
    return await bridge.call('region_render', photo_id=photo_id, user_photo_id=user_photo_id,
                             regions=regions or ['subject'], keep_masks=keep_masks,
                             out_dir=str(TEMP), long_edge=512, refs_dir=str(refs.refs_dir()))


def mask_budget(data, adding):
    if len(data.get('tool_masks', [])) + adding > 4:
        raise BridgeError('MASK_LIMIT', 'A style session may contain at most four tool masks')


async def user_regions(photo, session_path, data, regions):
    """Caller holds operation_lock and supplies the round 0 style session."""
    mask_budget(data, len(regions))
    data['masks_touched'] = True
    save_session(session_path, data)
    try:
        rendered = await render_regions(photo['photo_id'], photo['photo_id'], regions, keep_masks=True)
    except BridgeError as exc:
        data.setdefault('tool_masks', []).extend(exc.details.get('remaining_mask_ids') or [])
        save_session(session_path, data)
        try:
            data['last_written_settings'] = await stable_settings(photo['photo_id'])
            save_session(session_path, data)
        except BridgeError:
            pass
        raise
    ids = rendered['mask_ids']
    data.setdefault('tool_masks', []).extend(ids.values())
    save_session(session_path, data)
    try:
        data['last_written_settings'] = await stable_settings(photo['photo_id'])
        save_session(session_path, data)
    except BaseException:
        for render_path in rendered['renders'].values():
            Path(render_path).unlink(missing_ok=True)
        raise
    result = refs.regions_from_render(rendered, regions)
    result['region_mask_ids'] = ids
    region_path = Path(session_path).with_suffix('.regions.npz')
    refs.save_regions(region_path, result)
    data['regions_path'] = str(region_path)
    save_session(session_path, data)
    return result


def current_regions(data):
    """Return regions and confidence as a per-kind dict, including when regions are unavailable."""
    missing = {'regions': None, 'confidence': {'subject': 'none', 'sky': 'none'}}
    path = data.get('regions_path')
    if not path or not Path(path).exists():
        return missing
    try:
        result = refs.load_regions(path)
        if not set(result['region_mask_ids'].values()) <= set(data.get('tool_masks', [])):
            return {**missing, 'hint': 'region masks changed; start a new round 0 (restart=true)'
                    ' if regions are needed'}
    except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile):
        return missing
    return result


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
            info['selected_photo'].pop('path', None)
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
        photo.pop('path', None)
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


COMPARE_DOC = 'Compare reference (left) and current photo; hints depend on image content.'


@server.tool(description=COMPARE_DOC + '\n\n' + WORKFLOW)
async def compare(reference_path: str):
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


MATCH_DOC = 'Match the selected photo to a reference, retaining a recoverable global-settings session.'


@server.tool(description=MATCH_DOC + '\n\n' + WORKFLOW)
async def match_style(reference_path: str, brightness: str = 'keep', time_budget_s: float = 45) -> dict:
    global pending_render
    started = time.monotonic()
    if (isinstance(time_budget_s, bool) or not isinstance(time_budget_s, (float, int))
            or not 10 <= time_budget_s <= 100 or brightness not in ('keep', 'match')):
        return error(BridgeError('INVALID_ARGUMENT'))
    if operation_lock.locked() or pending_render is not None:
        return error(BridgeError('BUSY'))
    async with operation_lock:
        try:
            try:
                match_params()
            except ValueError as exc:
                raise BridgeError('INVALID_ARGUMENT', str(exc)) from exc
            info = await bridge.call('ping', timeout=time_budget_s)
            photo = await selected(timeout=max(0, started + time_budget_s - time.monotonic()))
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


LOCAL_PARAMS = {
    'Exposure': ('local_Exposure', -4, 4), 'Contrast': ('local_Contrast', -100, 100),
    'Highlights': ('local_Highlights', -100, 100), 'Shadows': ('local_Shadows', -100, 100),
    'Temp': ('local_Temperature', -100, 100), 'Tint': ('local_Tint', -100, 100),
    'Saturation': ('local_Saturation', -100, 100), 'Clarity': ('local_Clarity', -100, 100),
    'Dehaze': ('local_Dehaze', -100, 100), 'Hue': ('local_Hue', -180, 180),
    'Whites': ('local_Whites', -100, 100), 'Blacks': ('local_Blacks', -100, 100),
    'Texture': ('local_Texture', -100, 100), 'Amount': ('local_Amount', 0, 200),
}


def number_in(value, lo, hi):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and lo <= value <= hi)


def is_open_style(data):
    return data.get('style') is not None and data.get('status') == 'open'


def check_mask_budget(found):
    if found and is_open_style(found[1]):
        mask_budget(found[1], 1)


async def mask_session(photo, catalog, found=None):
    if found is None:
        found = session.latest(catalog, photo['photo_id'])
    current = await bridge.call('get_settings', photo_id=photo['photo_id'])
    changes = session.differences(current, found[1]['last_written_settings'], bridge.keys) if found else []
    opened = False
    if found and is_open_style(found[1]) and changes:
        path, data = found
        data['written_keys'] = sorted(set(data['written_keys']) | (set(changes) & set(bridge.keys['keys'])))
        if 'MaskGroupBasedCorrections' in changes:
            data['masks_touched'] = True
        data['last_written_settings'] = current
        save_session(path, data)
    elif not found or changes:
        found = await open_session(catalog, photo, current)
        opened = True
    if not opened and not found[1].get('snapshot_id'):
        path, data = found
        result = await bridge.call('snapshot_create', photo_id=photo['photo_id'],
                                   name=f"StyleMatch {data['started_at']}")
        data['snapshot_id'] = result['snapshot_id']
        save_session(path, data)
    if not found[1].get('snapshot_id'):
        raise BridgeError('SNAPSHOT_FAILED', 'A snapshot is required before editing masks')
    return found


async def stable_settings(photo_id, before=None):
    # LrDevelopController edits reach getDevelopSettings ~2-3 s later (measured on LrC 13); pass `before`
    # to wait for that commit, else a later masks_write appends to a stale array and LR's commit drops it.
    deadline = time.monotonic() + 8
    previous = None
    while time.monotonic() < deadline:
        try:
            current = await bridge.call('get_settings', photo_id=photo_id,
                                        timeout=max(0, deadline - time.monotonic()))
        except BridgeError as exc:
            if exc.code == 'LR_BLOCKED':
                raise BridgeError('READBACK_TIMEOUT', 'Mask settings did not become stable') from exc
            raise
        if current == previous and current != before:
            return current
        previous = current
        await asyncio.sleep(min(.1, max(0, deadline - time.monotonic())))
    raise BridgeError('READBACK_TIMEOUT', 'Mask settings did not become stable')


async def mask_operation(command, args, write=True, owned=False):
    if operation_lock.locked() or pending_render is not None:
        return error(BridgeError('BUSY'))
    async with operation_lock:
        try:
            info = await bridge.call('ping')
            if not info.get('catalog_allowed'):
                raise BridgeError('CATALOG_NOT_ALLOWED')
            photo = await selected()
            if not write:
                return await bridge.call(command, photo_id=photo['photo_id'], **args)
            found = session.latest(info['catalog_path'], photo['photo_id'])
            if owned and (not found or args['mask_id'] not in found[1].get('tool_masks', [])):
                raise BridgeError('NOT_OWNED')
            if command == 'mask_create':
                check_mask_budget(found)
            path, data = await mask_session(photo, info['catalog_path'], found)
            if owned and args['mask_id'] not in data.get('tool_masks', []):
                raise BridgeError('NOT_OWNED')
            touched = data.get('masks_touched', False)
            data['masks_touched'] = True
            save_session(path, data)
            before = None
            if command in ('mask_create', 'mask_set', 'mask_delete'):
                before = await bridge.call('get_settings', photo_id=photo['photo_id'])
            try:
                result = await bridge.call(command, photo_id=photo['photo_id'], **args)
            except BridgeError as exc:
                if exc.code in ('MASK_NOT_FOUND', 'TARGET_CHANGED'):  # rejected before any write
                    data['masks_touched'] = touched
                    save_session(path, data)
                raise
            if command == 'mask_create':
                data.setdefault('tool_masks', []).append(result['mask_id'])
                save_session(path, data)
            if not result.get('changed', True):
                before = None
            data['last_written_settings'] = await stable_settings(photo['photo_id'], before)
            if command == 'mask_delete':
                data['tool_masks'].remove(args['mask_id'])
            save_session(path, data)
            return result
        except (BridgeError, ValueError, OSError) as exc:
            return error(exc)


@server.tool()
async def mask_create(kind: str) -> dict:
    """Create an AI subject, sky or background mask on the selected photo."""
    if kind not in ('subject', 'sky', 'background'):
        return error(BridgeError('UNSUPPORTED', 'Supported kinds: subject, sky, background'))
    return await mask_operation('mask_create', {'kind': kind})


@server.tool()
async def mask_set(mask_id: str, params: dict) -> dict:
    """Set local adjustments on a mask. params keys: Exposure (±4); Contrast, Highlights, Shadows, Temp,
    Tint, Saturation, Clarity, Dehaze, Whites, Blacks, Texture (±100); Hue (±180); Amount (0–200).
    Values outside the range are rejected, never clamped."""
    if not isinstance(params, dict) or any(k not in LOCAL_PARAMS or not number_in(v, LOCAL_PARAMS[k][1],
                                                                               LOCAL_PARAMS[k][2])
                                           for k, v in params.items()):
        return error(BridgeError('INVALID_ARGUMENT', 'Invalid mask parameter or range'))
    return await mask_operation('mask_set', {'mask_id': mask_id,
                                              'params': {LOCAL_PARAMS[k][0]: v for k, v in params.items()}})


@server.tool()
async def mask_list() -> dict:
    """List all masks on the selected photo."""
    return await mask_operation('mask_list', {}, write=False)


@server.tool()
async def mask_delete(mask_id: str) -> dict:
    """Delete a mask created in the current session."""
    return await mask_operation('mask_delete', {'mask_id': mask_id}, owned=True)


def sensor_point(x, y, settings):
    orientation = settings.get('orientation') or 'AB'
    transforms = {'AB': (x, y), 'BA': (1-x, y), 'CD': (1-x, 1-y), 'DC': (x, 1-y),
                  'CB': (y, x), 'BC': (y, 1-x), 'AD': (1-y, 1-x), 'DA': (1-y, x)}
    if orientation not in transforms:
        raise BridgeError('UNSUPPORTED', 'Unknown orientation')
    x, y = transforms[orientation]
    left, top = settings.get('CropLeft', 0), settings.get('CropTop', 0)
    right, bottom = settings.get('CropRight', 1), settings.get('CropBottom', 1)
    x, y = left + x * (right-left), top + y * (bottom-top)
    angle = math.radians(settings.get('CropAngle') or 0)
    cx, cy = (left+right)/2, (top+bottom)/2
    return (cx + (x-cx)*math.cos(angle) - (y-cy)*math.sin(angle),
            cy + (x-cx)*math.sin(angle) + (y-cy)*math.cos(angle))


@server.tool()
async def add_light(kind: str, x: float, y: float, size: float = .2, angle: float = 0,
                    feather: float = 50, exposure: float = 0, temp: float = 0, tint: float = 0) -> dict:
    """Add a radial or linear gradient at display coordinates."""
    if (kind not in ('radial', 'linear') or not number_in(x, 0, 1) or not number_in(y, 0, 1)
            or not number_in(size, .001, 2) or not number_in(angle, -360, 360)
            or not number_in(feather, 0, 100) or not number_in(exposure, -4, 4)
            or not number_in(temp, -100, 100) or not number_in(tint, -100, 100)):
        return error(BridgeError('INVALID_ARGUMENT', 'Invalid gradient schema'))
    if operation_lock.locked() or pending_render is not None:
        return error(BridgeError('BUSY'))
    async with operation_lock:
        try:
            info = await bridge.call('ping')
            if not info.get('catalog_allowed'):
                raise BridgeError('CATALOG_NOT_ALLOWED')
            photo = await selected()
            found = session.latest(info['catalog_path'], photo['photo_id'])
            check_mask_budget(found)
            path, data = await mask_session(photo, info['catalog_path'], found)
            settings = data['last_written_settings']
            sx, sy = sensor_point(x, y, settings)
            ident = str(uuid.uuid4()).upper()
            component = {'MaskID': str(uuid.uuid4()).upper(), 'MaskSyncID': uuid.uuid4().hex.upper(),
                         'MaskName': 'Gradient', 'MaskActive': True, 'MaskInverted': False,
                         'MaskValue': 1, 'MaskBlendMode': 0}
            radians = math.radians(angle)
            dx, dy = math.cos(radians), math.sin(radians)
            if kind == 'radial' and not settings.get('CropAngle'):
                # Axis-aligned box with Angle=0 is the form spike D1 proved; orientation/crop map axes onto axes.
                xs, ys = zip(*(sensor_point(px, py, settings) for px, py in
                               ((x - size/2, y), (x + size/2, y), (x, y - size/2), (x, y + size/2))))
                component.update(What='Mask/CircularGradient', Left=min(xs), Right=max(xs), Top=min(ys),
                                 Bottom=max(ys), Angle=0, Feather=feather, Midpoint=50, Roundness=0,
                                 Flipped=False, Version=2)
            elif kind == 'radial':
                ax, ay = sensor_point(x + dx*size/2, y + dy*size/2, settings)
                bx, by = sensor_point(x - dy*size/2, y + dx*size/2, settings)
                a = np.array([[ax-sx, bx-sx], [ay-sy, by-sy]])
                eigenvalues, vectors = np.linalg.eigh(a @ a.T)
                radius_y, radius_x = np.sqrt(np.maximum(eigenvalues, 0))
                theta = math.degrees(math.atan2(vectors[1, 1], vectors[0, 1]))
                component.update(What='Mask/CircularGradient', Left=sx-radius_x, Right=sx+radius_x,
                                 Top=sy-radius_y, Bottom=sy+radius_y, Angle=theta, Feather=feather,
                                 Midpoint=50, Roundness=0, Flipped=False, Version=2)
            else:
                width = size * max(feather / 100, .01)
                full_x, full_y = sensor_point(x-dx*width/2, y-dy*width/2, settings)
                zero_x, zero_y = sensor_point(x+dx*width/2, y+dy*width/2, settings)
                component.update(What='Mask/Gradient', FullX=full_x, FullY=full_y, ZeroX=zero_x, ZeroY=zero_y)
            entry = {'What': 'Correction', 'CorrectionID': ident, 'CorrectionSyncID': uuid.uuid4().hex.upper(),
                     'CorrectionName': 'Light', 'CorrectionActive': True, 'CorrectionAmount': 1,
                     'CorrectionMasks': [component]}
            # Lightroom drops zero-valued local keys, so sending them would fail the readback (smoke 2026-11-26).
            local = {'LocalExposure2012': exposure/4, 'LocalTemperature': temp/100, 'LocalTint': tint/100}
            entry.update({key: value for key, value in local.items() if value})
            data['masks_touched'] = True
            save_session(path, data)
            await bridge.call('masks_write', photo_id=photo['photo_id'], append=entry)
            data.setdefault('tool_masks', []).append(ident)
            save_session(path, data)
            data['last_written_settings'] = await stable_settings(photo['photo_id'])
            save_session(path, data)
            return {'mask_id': ident, 'sensor_point': [sx, sy],
                    'warning': 'CropAngle conversion is unverified on Lightroom' if settings.get('CropAngle') else None}
        except (BridgeError, ValueError, OSError, TypeError) as exc:
            return error(exc)


@server.tool()
async def revert_last(confirm: bool = False) -> dict:
    """Restore global settings and the tool's masks; confirm=true only after the user explicitly agrees."""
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
            masks_changed = (data.get('masks_touched') and
                             (current.get('MaskGroupBasedCorrections') or []) !=
                             (data['last_written_settings'].get('MaskGroupBasedCorrections') or []))
            if not data.get('masks_touched'):
                diff = [key for key in diff if key != 'MaskGroupBasedCorrections']
            if diff and not confirm:
                message = ('Masks added or changed since the session will be removed by revert.' if masks_changed
                           else 'Settings changed since the session.')
                return {'error': {'code': 'NEEDS_CONFIRM', 'message': message, 'fields': diff}}
            table = bridge.keys['keys']
            values = {key: data['start_settings'].get(key, table[key]['default']) for key in data['written_keys']}
            if values:
                result = await bridge.set_settings(photo['photo_id'], values, history_name='Revert style match')
                if result.get('failed'):
                    raise BridgeError('SET_FAILED', str(result['failed']))
            current = await bridge.call('get_settings', photo_id=photo['photo_id'])
            actual = {key: current.get(key, table[key]['default']) for key in values}
            diff = session.differences(actual, values, table)
            masks_restored, mask_differences = '100%', []
            expected = data['start_settings'].get('MaskGroupBasedCorrections') or []
            if data.get('masks_touched'):
                try:
                    await bridge.call('masks_write', photo_id=photo['photo_id'], replace=expected)
                except BridgeError as exc:
                    if exc.code != 'GRADIENT_WRITE_FAILED':
                        raise
                current = await stable_settings(photo['photo_id'])
                data['last_written_settings'] = current
                save_session(path, data)
                if (current.get('MaskGroupBasedCorrections') or []) != expected:
                    try:
                        if not data.get('snapshot_id'):
                            raise BridgeError('SNAPSHOT_NOT_FOUND')
                        await bridge.call('snapshot_restore', photo_id=photo['photo_id'],
                                          snapshot_id=data['snapshot_id'])
                    except BridgeError as exc:
                        if exc.code not in ('SNAPSHOT_NOT_FOUND', 'SNAPSHOT_FAILED', 'UNSUPPORTED'):
                            raise
                    current = await stable_settings(photo['photo_id'])
                    data['last_written_settings'] = current
                    save_session(path, data)
                    if (current.get('MaskGroupBasedCorrections') or []) != expected:
                        masks_restored = 'partial'
                        for ident in list(data.get('tool_masks', [])):
                            try:
                                await bridge.call('mask_delete', photo_id=photo['photo_id'], mask_id=ident)
                            except BridgeError as exc:
                                if exc.code != 'MASK_NOT_FOUND':  # already gone counts as deleted
                                    raise
                            current = await stable_settings(photo['photo_id'])
                            data['last_written_settings'] = current
                            data['tool_masks'].remove(ident)
                            save_session(path, data)
                        if (current.get('MaskGroupBasedCorrections') or []) != expected:
                            mask_differences = ['MaskGroupBasedCorrections']
            actual = {key: current.get(key, table[key]['default']) for key in values}
            diff = session.differences(actual, values, table)
            if not diff:
                data['status'] = 'reverted'
                save_session(path, data)
            return {'restored': '100%' if not diff else None, 'differences': diff,
                    'masks_restored': masks_restored, 'mask_differences': mask_differences}
        except (BridgeError, OSError, ValueError) as exc:
            return error(exc)
