from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import uuid
import zipfile
import threading
import anyio
import tempfile
import sys
import time
from dataclasses import asdict
from io import BytesIO
from pathlib import Path

import numpy as np
from mcp.server.mcpserver import MCPServer, Image
from mcp.types import TextContent
from PIL import Image as PILImage, ImageOps

from .bridge import Bridge, BridgeError
from .fingerprint import analyze, hints, L_BINS
from .imaging import (ReferenceImageError, compose_side_by_side, compose_panels, load_image, read_crs_xmp,
                      srgb_to_lab, lab_to_srgb)
from .match import match, load_gains, match_params, draft_settings, draft_tone_hsl, SKIN_RISKY_KEYS
from . import session, refs, style, target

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

REF_STYLE_WORKFLOW = """For any exported reference: do not touch Lightroom during style_compare round 0.
Look at the composite image style_compare returns on every round before deciding; if you call tools
from code, display that image (e.g. image(...)) instead of printing only the JSON text.
Run style_compare, write a style card and plan, optionally style_draft, then adjust globally and compare.
Adjust background/sky/subject masks, compare, then harmonise the subject; repeat until stop_suggested.
Do not report completion while qc_blocking is nonempty. Use skin_check only after inspecting the composite;
it records a visual skin check for that round and only clears skin_qc_unavailable.
Report the result, then only on user feedback call style_feedback and continue. Use match_style only when
the reference has a neutral grey area. Judge the composite; never restore solely for rising metrics.
Restore only for failed skin or subject QC, or when the user dislikes the result.
Use restart=true only when the user requests a new round 0."""
WORKFLOW += '\n\n' + REF_STYLE_WORKFLOW
RULEBOOK = Path(__file__).with_name('rulebook.md').read_text(encoding='utf-8')

server = MCPServer('lightroom-style-match', instructions=WORKFLOW)


@server.prompt(description='Style match workflow for Lightroom')
def style_match_workflow() -> str:
    return WORKFLOW


@server.prompt(description='Colour blending rulebook for reference style matching')
def ref_style_rulebook() -> str:
    return RULEBOOK


@server.resource('lightroom://ref-style/rulebook', mime_type='text/markdown')
def ref_style_rulebook_resource() -> str:
    return RULEBOOK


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
    if data.get('style', {}).get('in_progress'):
        data['style']['region_uncertain'] = True
    save_session(session_path, data)
    try:
        rendered = await render_regions(photo['photo_id'], photo['photo_id'], regions, keep_masks=True)
    except BridgeError as exc:
        remaining = exc.details.get('remaining_mask_ids') or []
        data.setdefault('tool_masks', []).extend(remaining)
        if data.get('style', {}).get('in_progress'):
            data['style']['region_mask_ids'].update({f'unknown-{ident}': ident for ident in remaining})
            if exc.code not in ('LR_BLOCKED', 'LR_NOT_CONNECTED'):
                data['style'].pop('region_uncertain', None)
        save_session(session_path, data)
        try:
            data['last_written_settings'] = await stable_settings(photo['photo_id'])
            save_session(session_path, data)
        except BridgeError:
            pass
        raise
    ids = rendered['mask_ids']
    data.setdefault('tool_masks', []).extend(ids.values())
    data['pending_region_mask_ids'] = ids
    if data.get('style', {}).get('in_progress'):
        data['style']['region_mask_ids'].update(ids)
        data['style'].pop('region_uncertain', None)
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
    data.pop('pending_region_mask_ids', None)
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


async def preview(photo, long_edge=1024):
    global pending_render
    task = asyncio.create_task(bridge.call('render_preview', photo_id=photo['photo_id'],
                                           long_edge=long_edge, out_dir=str(TEMP)))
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
        if data.get('style') is not None and data.get('status') == 'open':
            data['style']['last_activity_at'] = time.time()
        session.save(path, data)
    except (OSError, ValueError) as exc:
        raise BridgeError('RECOVERY_WRITE_FAILED', str(exc)) from exc


def usable_regions(maps, shape):
    """Region maps that fit this image (off-by-one sizes are resized), else None = whole frame."""
    try:
        style.region_weights(maps, shape)
        return maps
    except ValueError:
        return None


def check_style_pin(info, photo):
    now = time.time()
    live = [item for item in session.open_styles(info['catalog_path']) if session.live_style(item[1], now)]
    if live:
        data = max(live, key=lambda item: item[1]['style'].get('last_compare_at', 0))[1]
        if data['style'].get('style_photo_id', data['photo_id']) != photo['photo_id']:
            raise BridgeError('TARGET_CHANGED', hint=(
                f"Đang có phiên chép phong cách trên ảnh {data['file_name']}; chọn lại ảnh đó, "
                "hoặc hoàn tác / bắt đầu lại khi người dùng yêu cầu"))
    own = session.latest_style_open(info['catalog_path'], photo['photo_id'])
    if own and own[1]['style'].get('region_uncertain'):
        raise BridgeError('LR_BLOCKED', hint='Chờ Lightroom hoàn tất rồi hoàn tác phiên trước khi tiếp tục.')


def adopt_drift(path, data, current):
    changes = session.differences(current, data['last_written_settings'], bridge.keys)
    data['written_keys'] = sorted(set(data['written_keys']) | (set(changes) & set(bridge.keys['keys'])))
    if 'MaskGroupBasedCorrections' in changes:
        data['masks_touched'] = True
    data['last_written_settings'] = current
    save_session(path, data)


def soft_rounds(round_seconds):
    return max(6, min(12, math.floor(540 / round_seconds)))


# Codex E2E 2026-11-29: 6 rounds in 4.5 min (~45 s/round); the 570 s stage clock stays the main budget.
SOFT_ROUNDS = soft_rounds(45)


def check_round_limit(data):
    if session.live_style(data, time.time()):
        state = data['style']
        elapsed = time.time() - state.get('stage_started_at', state.get('started_at', time.time()))
        if elapsed >= 570 or state.get('round', 0) >= SOFT_ROUNDS + 2:
            reason = (f'stage time {elapsed:.0f}s >= 570s' if elapsed >= 570
                      else f"round {state.get('round', 0)} >= hard cap {SOFT_ROUNDS + 2}")
            raise BridgeError('ROUND_LIMIT', hint=f'Hard stop ({reason}): report to the user and wait for '
                              'feedback; style_feedback starts a new stage. stop_suggested=round_cap is only advice.')


def first_round(state):
    """The first edits of a stage may be decisive; later rounds only refine (E2E: tiny steps looked unedited)."""
    return len([r for r in state.get('rounds', []) if r.get('stage') == state.get('stage')]) <= 1


def step_size(key, first=False):
    if key in ('Temperature', 'IncrementalTemperature'):
        return 25 if first else 10
    if key in ('Tint', 'IncrementalTint'):
        return 20 if first else 8
    if key == 'Exposure2012':
        return .3
    if key.startswith(('ColorGrade', 'SplitToning')):
        return (40 if first else 20) if 'Hue' in key or 'Balance' in key else (25 if first else 10)
    if key.startswith(('HueAdjustment', 'SaturationAdjustment', 'LuminanceAdjustment')) or key in (
            'ShadowTint', 'RedHue', 'RedSaturation', 'GreenHue', 'GreenSaturation', 'BlueHue', 'BlueSaturation'):
        return 40 if first else 15
    if key in ('Contrast2012', 'Highlights2012', 'Shadows2012', 'Whites2012', 'Blacks2012',
               'Saturation', 'Vibrance'):
        return 25 if first else 10
    return None


def grade_saturation_key(key):
    if key.startswith(('ColorGrade', 'SplitToning')) and key.endswith('Hue'):
        return key[:-3] + ('Saturation' if key.startswith('SplitToning') else 'Sat')
    return None


def check_steps(data, values, current):
    if not session.live_style(data, time.time()):
        return
    check_round_limit(data)
    state = data['style']
    if 'Exposure2012' in values and state.get('brightness', 'keep') != 'match':
        raise BridgeError('BRIGHTNESS_LOCKED')
    if len(set(data['written_keys']) | set(values)) > 25:
        raise BridgeError('TOO_MANY_SLIDERS')
    rounds = [r for r in state.get('rounds', []) if r.get('stage') == state.get('stage')]
    baseline = state.get('compare_settings', current)
    allowed = {}
    for key, value in values.items():
        limit = step_size(key, first_round(state))
        if limit is None or not isinstance(value, (int, float)):
            continue
        base = baseline.get(key, current.get(key, 0))
        if not isinstance(base, (int, float)):
            continue
        sat_key = grade_saturation_key(key)
        if sat_key:
            # A grading wheel's hue does nothing at zero saturation, and hue wraps around 360.
            if baseline.get(sat_key, current.get(sat_key, 0)) < 5:
                continue
            value = base + ((value - base + 180) % 360 - 180)
        raw_temp = key == 'Temperature' and base > 1000
        kelvin = 1000 if first_round(state) else 400
        lo, hi = (base - kelvin, base + kelvin) if raw_temp else (base - limit, base + limit)
        if len(rounds) >= 2:
            prev = rounds[-2].get('settings', {}).get(key, data['start_settings'].get(key, base))
            if sat_key and isinstance(prev, (int, float)):
                prev = base + ((prev - base + 180) % 360 - 180)
            if isinstance(prev, (int, float)) and (base - prev) * (value - base) < 0:
                step = bridge.keys['keys'][key].get('step', 1)
                if raw_temp and prev > 0:
                    mired = 1e6 / base
                    half = abs(mired - 1e6 / prev) / 2
                    if value > base:
                        hi = min(hi, max(base + step, 1e6 / max(mired - half, 1e-9)))
                    else:
                        lo = max(lo, min(base - step, 1e6 / (mired + half)))
                else:
                    limit = max(step, min(limit, abs(base - prev) / 2))
                    lo, hi = base - limit, base + limit
        if value < lo - 1e-9 or value > hi + 1e-9:
            allowed[key] = [lo, hi]
    if allowed:
        raise BridgeError('STEP_LIMIT', allowed=allowed)


def local_values(settings, ident):
    entry = next((m for m in settings.get('MaskGroupBasedCorrections', []) or []
                  if m.get('CorrectionID') == ident), {})
    result = {}
    for name, (sdk, _, _) in LOCAL_PARAMS.items():
        value = entry.get('params', {}).get(sdk)
        if value is None:
            key = {'Exposure': 'LocalExposure2012', 'Contrast': 'LocalContrast2012',
                   'Highlights': 'LocalHighlights2012', 'Shadows': 'LocalShadows2012',
                   'Whites': 'LocalWhites2012', 'Blacks': 'LocalBlacks2012',
                   'Clarity': 'LocalClarity2012', 'Temp': 'LocalTemperature',
                   'Amount': 'CorrectionAmount'}.get(name, 'Local' + name)
            value = entry.get(key, 1 if name == 'Amount' else 0)
            value *= 4 if name == 'Exposure' else 180 if name == 'Hue' else 100
        result[sdk] = value
    return result


def check_local(data, ident, values, current):
    if not session.live_style(data, time.time()):
        return
    state = data['style']
    if ident in state.get('new_masks', []):
        return
    baseline = state.get('local_baselines', {}).get(ident,
               local_values(state.get('compare_settings', current), ident))
    allowed = {}
    for key, value in values.items():
        first = first_round(state)
        limit = (.6 if first else .3) if key == 'local_Exposure' else (40 if first else 15)
        base = baseline[key]
        rounds = [r for r in state.get('rounds', []) if r.get('stage') == state.get('stage')]
        if len(rounds) >= 2:
            previous = local_values(rounds[-2].get('settings', {}), ident)[key]
            if (base - previous) * (value - base) < 0:
                limit = max(.01 if key == 'local_Exposure' else 1, min(limit, abs(base - previous) / 2))
        if abs(value - base) > limit + 1e-9:
            allowed[key] = [base - limit, base + limit]
    if allowed:
        raise BridgeError('STEP_LIMIT', allowed=allowed)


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
            check_style_pin(info, photo)
            if photo.get('process_version') not in bridge.keys['process_versions_accepted']:
                raise BridgeError('OLD_PROCESS_VERSION', hint='Nâng cấp Process Version trong Lightroom.')
            unknown = set(settings) - set(bridge.keys['keys'])
            if unknown:
                raise BridgeError('UNKNOWN_KEY', ', '.join(sorted(unknown)))
            current = await bridge.call('get_settings', photo_id=photo['photo_id'])
            found = session.latest_style_open(info['catalog_path'], photo['photo_id'])
            if found:
                adopt_drift(*found, current)
            else:
                found = session.latest(info['catalog_path'], photo['photo_id'])
                if not found or session.differences(current, found[1]['last_written_settings'], bridge.keys):
                    found = await open_session(info['catalog_path'], photo, current)
            path, data = found
            check_steps(data, settings, current)
            # Return partial failures to preserve the existing public contract.
            data['written_keys'] = sorted(set(data['written_keys']) | set(settings))
            save_session(path, data)
            result = await bridge.set_settings(photo['photo_id'], settings)
            data['last_written_settings'] = result['readback']
            save_session(path, data)
            state = data.get('style')
            if state and (state.get('skin_start') is not None or state.get('qc_skin_present')):
                risky = sorted(settings.keys() & SKIN_RISKY_KEYS)
                if risky:
                    result['skin_risky_keys'] = risky
                    result['hint'] = 'These global colour keys can affect skin; compare skin QC after this edit.'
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
            check_style_pin(info, photo)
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
    style_found = session.latest_style_open(catalog, photo['photo_id'])
    if style_found:
        found = style_found
    elif found is None:
        found = session.latest(catalog, photo['photo_id'])
    current = await bridge.call('get_settings', photo_id=photo['photo_id'])
    changes = session.differences(current, found[1]['last_written_settings'], bridge.keys) if found else []
    opened = False
    if style_found:
        if changes:
            adopt_drift(*found, current)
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


def mask_owned(data, ident):
    """Tool masks, plus masks created after the session started (e.g. by the UI); never the user's earlier ones.
    revert_last restores the start mask array, so adopting them keeps undo complete."""
    start_ids = {m.get('CorrectionID') for m in data.get('start_settings', {}).get('MaskGroupBasedCorrections') or []}
    return ident in data.get('tool_masks', []) or ident not in start_ids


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
            check_style_pin(info, photo)
            found = (session.latest_style_open(info['catalog_path'], photo['photo_id']) or
                     session.latest(info['catalog_path'], photo['photo_id']))
            if found:
                check_round_limit(found[1])
            if owned and (not found or not mask_owned(found[1], args['mask_id'])):
                raise BridgeError('NOT_OWNED')
            if command == 'mask_create':
                check_mask_budget(found)
            path, data = await mask_session(photo, info['catalog_path'], found)
            if owned and not mask_owned(data, args['mask_id']):
                raise BridgeError('NOT_OWNED')
            if owned and args['mask_id'] not in data.setdefault('tool_masks', []):
                # Made in the LR UI during this session (People parts, eyedropper Color Range): adopt it.
                data['tool_masks'].append(args['mask_id'])
            if command == 'mask_set':
                check_local(data, args['mask_id'], args['params'], data['last_written_settings'])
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
                if session.live_style(data, time.time()):
                    data['style'].setdefault('new_masks', []).append(result['mask_id'])
                save_session(path, data)
            if not result.get('changed', True):
                before = None
            data['last_written_settings'] = await stable_settings(photo['photo_id'], before)
            if command == 'mask_set' and data.get('style'):
                state = data['style']
                if args['mask_id'] in state.get('new_masks', []):
                    state['new_masks'].remove(args['mask_id'])
                    state.setdefault('local_baselines', {})[args['mask_id']] = local_values(
                        data['last_written_settings'], args['mask_id'])
            if command == 'mask_delete':
                if data.get('style'):
                    data['style'].setdefault('all_tool_masks', []).append(args['mask_id'])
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


def gradient_component(kind, x, y, size, angle, feather, settings):
    sx, sy = sensor_point(x, y, settings)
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
    return component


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
            check_style_pin(info, photo)
            found = (session.latest_style_open(info['catalog_path'], photo['photo_id']) or
                     session.latest(info['catalog_path'], photo['photo_id']))
            check_mask_budget(found)
            if found:
                check_round_limit(found[1])
            path, data = await mask_session(photo, info['catalog_path'], found)
            settings = data['last_written_settings']
            sx, sy = sensor_point(x, y, settings)
            ident = str(uuid.uuid4()).upper()
            component = gradient_component(kind, x, y, size, angle, feather, settings)
            entry = {'What': 'Correction', 'CorrectionID': ident, 'CorrectionSyncID': uuid.uuid4().hex.upper(),
                     'CorrectionName': 'Light', 'CorrectionActive': True, 'CorrectionAmount': 1,
                     'CorrectionMasks': [component]}
            # Lightroom drops zero-valued local keys, so sending them would fail the readback (smoke 2026-11-26).
            local = {'LocalExposure2012': exposure/4, 'LocalTemperature': temp/100, 'LocalTint': tint/100}
            entry.update({key: value for key, value in local.items() if value})
            data['masks_touched'] = True
            save_session(path, data)
            before = await bridge.call('get_settings', photo_id=photo['photo_id'])
            await bridge.call('masks_write', photo_id=photo['photo_id'], append=entry)
            data.setdefault('tool_masks', []).append(ident)
            if session.live_style(data, time.time()):
                data['style'].setdefault('new_masks', []).append(ident)
            save_session(path, data)
            data['last_written_settings'] = await stable_settings(photo['photo_id'], before)
            save_session(path, data)
            return {'mask_id': ident, 'sensor_point': [sx, sy],
                    'warning': 'CropAngle conversion is unverified on Lightroom' if settings.get('CropAngle') else None}
        except (BridgeError, ValueError, OSError, TypeError) as exc:
            return error(exc)



def range_sample(lab):
    """Lab of a rendered colour -> Color Range PointModels numbers (fit on the calibration chart, spike
    2026-11-29, rmse ~0.03; the chart has no colours darker than L* 30, hence the coverage check)."""
    light, a, b = (float(v) for v in lab)
    return [float(np.clip(v, 0, 1)) for v in (.0119 * light - .078, .535 + .01066 * a,
                                              .458 + .01082 * b + .00134 * light)]


def range_component(kind, lab, sx, sy, refine, light=None):
    component = {'What': 'Mask/RangeMask', 'MaskID': str(uuid.uuid4()).upper(),
                 'MaskSyncID': uuid.uuid4().hex.upper(), 'MaskActive': True, 'MaskInverted': False,
                 'MaskValue': 1, 'MaskBlendMode': 0}
    if kind == 'color':
        c1, c2, c3 = range_sample(lab)
        component.update(MaskName='Color Range', CorrectionRangeMask={
            'Type': 1, 'Version': 3, 'SampleType': 0, 'Invert': False, 'ColorAmount': refine / 100,
            'PointModels': [f'{min(max(c1 if light is None else light, 0), 1):.6f} {c2:.6f} {c3:.6f} '
                            f'{sx:.6f} {sy:.6f} 0']})
    else:
        centre = float(np.clip(lab[0] / 100 if light is None else light, 0, 1))
        # LumRange is L*/100 (chart spike 2026-11-29); refine 50 selects about +-10 L* around the sample.
        full, soft = .05 * max(refine, 1) / 50, .05 * max(refine, 1) / 50
        points = [centre - full - soft, centre - full, centre + full, centre + full + soft]
        component.update(MaskName='Luminance Range', CorrectionRangeMask={
            'Type': 2, 'Version': 3, 'SampleType': 0, 'Invert': False,
            'LumRange': ' '.join(f'{min(max(v, 0), 1):.6f}' for v in points),
            'LuminanceDepthSampleInfo': f'0 {sx:.6f} {sy:.6f}'})
    return component


@server.tool()
async def mask_range(kind: str, x: float, y: float, refine: float = 50, within: dict | None = None):
    """Create a Color Range or Luminance Range mask sampled at display point (x, y), e.g. the floor, then set
    its look with mask_set. Objects of the same colour are selected together; to keep only one area pass
    within={'kind': 'linear'|'radial', 'x', 'y', 'size', 'angle', 'feather'} (linear: the full side is opposite
    the angle, so angle -90 keeps what is below y). Returns a red overlay of the selection: look at it."""
    within = dict(within or {})
    region = within and {'kind': within.get('kind'), 'x': within.get('x'), 'y': within.get('y'),
                         'size': within.get('size', .4), 'angle': within.get('angle', -90),
                         'feather': within.get('feather', 50)}
    if (kind not in ('color', 'luminance') or not number_in(x, 0, 1) or not number_in(y, 0, 1)
            or not number_in(refine, 0, 100)
            or region and (region['kind'] not in ('linear', 'radial') or not number_in(region['x'], 0, 1)
                           or not number_in(region['y'], 0, 1) or not number_in(region['size'], .001, 2)
                           or not number_in(region['angle'], -360, 360)
                           or not number_in(region['feather'], 0, 100))):
        return error(BridgeError('INVALID_ARGUMENT', 'kind color|luminance, x/y 0..1, refine 0..100, '
                                 'within {kind linear|radial, x, y, size, angle, feather}'))
    if operation_lock.locked() or pending_render is not None:
        return error(BridgeError('BUSY'))
    async with operation_lock:
        render_paths = []
        try:
            info = await bridge.call('ping')
            if not info.get('catalog_allowed'):
                raise BridgeError('CATALOG_NOT_ALLOWED')
            photo = await selected()
            check_style_pin(info, photo)
            found = (session.latest_style_open(info['catalog_path'], photo['photo_id']) or
                     session.latest(info['catalog_path'], photo['photo_id']))
            check_mask_budget(found)
            if found:
                check_round_limit(found[1])
            path, data = await mask_session(photo, info['catalog_path'], found)
            render_paths.append(await preview(photo, 512))  # probes only need coverage, not detail
            base = load_image(render_paths[-1]).rgb
            h, w = base.shape[:2]
            px, py, r = int(x * (w - 1)), int(y * (h - 1)), max(2, int(.01 * max(h, w)))
            window = srgb_to_lab(base[max(0, py - r):py + r + 1, max(0, px - r):px + r + 1])
            lab = np.median(window.reshape(-1, 3), axis=0)
            sx, sy = sensor_point(x, y, data['last_written_settings'])
            ident = str(uuid.uuid4()).upper()
            data['masks_touched'] = True
            save_session(path, data)

            limit = None
            if region:
                # LR has no intersect mode: A within B is stored as A minus inverted B (spike 2026-11-29).
                limit = gradient_component(region['kind'], region['x'], region['y'], region['size'],
                                           region['angle'], region['feather'], data['last_written_settings'])
                limit.update(MaskBlendMode=1, MaskValue=0, MaskInverted=True)

            def entry(component, probe):
                # A strong temporary darkening makes the selection measurable; it is removed before returning.
                value = {'What': 'Correction', 'CorrectionID': ident, 'CorrectionSyncID': uuid.uuid4().hex.upper(),
                         'CorrectionName': component['MaskName'], 'CorrectionActive': True, 'CorrectionAmount': 1,
                         'CorrectionReferenceX': sx, 'CorrectionReferenceY': sy,
                         'CorrectionMasks': [component] + ([limit] if limit else [])}
                if probe:
                    value['LocalExposure2012'] = -.5
                return value

            def luma(rgb):
                return (np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)
                        @ np.array([.2126, .7152, .0722]))

            before = await bridge.call('get_settings', photo_id=photo['photo_id'])
            others = before.get('MaskGroupBasedCorrections') or []
            best = None

            appended = False

            async def write(component, probe):
                # LR's own entries read back exactly; a new entry may gain keys, so it is appended, never replaced.
                nonlocal appended
                if appended:
                    await bridge.call('masks_write', photo_id=photo['photo_id'], replace=others, timeout=45)
                appended = True
                await bridge.call('masks_write', photo_id=photo['photo_id'], append=entry(component, probe),
                                  timeout=45)

            data.setdefault('tool_masks', []).append(ident)
            if session.live_style(data, time.time()):
                data['style'].setdefault('new_masks', []).append(ident)
            save_session(path, data)
            try:
                base_l = srgb_to_lab(base)[..., 0]
                light = range_sample(lab)[0] if kind == 'color' else lab[0] / 100
                async def probe(component):
                    await write(component, True)
                    render_paths.append(await preview(photo, 512))
                    after = load_image(render_paths[-1]).rgb
                    selected = np.clip((1 - luma(after) / np.maximum(luma(base), 1e-4)) / .75, 0, 1)
                    point = float(selected[max(0, py - r):py + r + 1, max(0, px - r):px + r + 1].mean())
                    return {'at_point': round(point, 2), 'selected_pct': round(float((selected > .5).mean()) * 100, 1),
                            'refine': refine_used}, selected

                refine_used = refine
                for _ in range(3):
                    component = range_component(kind, lab, sx, sy, refine, light)
                    result, selected_map = await probe(component)
                    at_point = result['at_point']
                    if best is None or at_point > best[1]['at_point']:
                        best = (component, result, selected_map)
                    if at_point >= .6 or not (selected_map > .5).any():
                        break
                    # LR measures lightness relative to the photo's own range (eval 2026-11-29: a dark photo asked
                    # for L 60 got L 30), so rescale by what was actually selected and try again.
                    realised = float(np.median(base_l[selected_map > .5]))
                    if kind == 'color':
                        light = float(np.clip(light * max(lab[0], 1) / max(realised, 1), .02, 1))
                    else:
                        # Luminance Range follows the photo's brightness ranking more than L*: shift by rank gap.
                        light = float(np.clip(light + (base_l < lab[0]).mean() - (base_l < realised).mean(), .02, 1))
                if kind == 'color' and best[1]['at_point'] >= .6 and best[1]['selected_pct'] > 30:
                    # Same-colour areas merge at the default refine; keep a narrower mask if the point still holds.
                    refine_used = max(refine * .65, 5)
                    narrow = range_component(kind, lab, sx, sy, refine_used,
                                             float(best[0]['CorrectionRangeMask']['PointModels'][0].split()[0]))
                    result, narrow_map = await probe(narrow)
                    if result['at_point'] >= .6:
                        best = (narrow, result, narrow_map)
                component, coverage, selected_map = best
                await write(component, False)
            except BaseException:
                with anyio.CancelScope(shield=True):
                    await bridge.call('masks_write', photo_id=photo['photo_id'], replace=others, timeout=45)
                    data['tool_masks'].remove(ident)
                    save_session(path, data)
                raise
            data['last_written_settings'] = await stable_settings(photo['photo_id'], before)
            save_session(path, data)
            result = {'mask_id': ident, 'kind': kind, 'sample_lab': [round(float(v), 1) for v in lab], **coverage,
                      'hint': None if coverage['at_point'] >= .6 else
                      'The sampled point is weakly selected; try another point or a higher refine.'}
            tint = .65 * selected_map[..., None]
            overlay = PILImage.fromarray(np.uint8(np.clip(base * (1 - tint) + tint * [1, .1, .1], 0, 1) * 255))
            overlay.thumbnail((640, 640))
            stream = BytesIO()
            overlay.save(stream, format='JPEG', quality=80)
            return [Image(data=stream.getvalue(), format='jpeg').to_image_content(),
                    TextContent(type='text', text=json.dumps(result, ensure_ascii=False))]
        except (BridgeError, ValueError, OSError, TypeError) as exc:
            return error(exc)
        finally:
            for render_path in render_paths:
                render_path.unlink(missing_ok=True)



# MaskSubCategoryID of LR People part masks (spike/people_*_spike.py on LrC 13.0.1, 2026-11-29).
PERSON_PARTS = {'facial_skin': 2, 'eyebrows': 3, 'body_skin': 4, 'hair': 5, 'lips': 6, 'eye_sclera': 8,
                'iris_pupil': 9, 'clothes': 11}


def ai_pending(settings):
    """AI mask components LR still has to build (no MaskDigest yet): the user must click Update on LrC < 13.3."""
    return sum(1 for entry in settings.get('MaskGroupBasedCorrections') or []
               for part in entry.get('CorrectionMasks') or []
               if part.get('What') == 'Mask/Image' and not part.get('MaskDigest'))


def press_update_ai_settings():
    """Ctrl+Alt+U = Update AI Settings (LrC 13.0.1 has no SDK call for it). Keys are sent only when the Lightroom
    window really is in front, so they can never land in another app. Returns whether they were sent."""
    if sys.platform != 'win32':
        return False
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found = []

    def visit(hwnd, _):
        length = user32.GetWindowTextLengthW(hwnd)
        title = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title, length + 1)
        if user32.IsWindowVisible(hwnd) and 'Lightroom Classic' in title.value:
            found.append(hwnd)
        return True
    user32.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(visit), 0)
    if not found:
        return False
    # A background process (the MCP server under Codex) may not raise another window; joining the input of the
    # window that is in front lifts that lock for this call (E2E 2026-11-29: the plain call was refused).
    kernel32 = ctypes.windll.kernel32
    front = user32.GetForegroundWindow()
    mine, theirs = kernel32.GetCurrentThreadId(), user32.GetWindowThreadProcessId(front, None)
    attached = theirs and theirs != mine and user32.AttachThreadInput(mine, theirs, True)
    try:
        if user32.IsIconic(found[0]):
            user32.ShowWindow(found[0], 9)  # SW_RESTORE
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        user32.BringWindowToTop(found[0])
        user32.SetForegroundWindow(found[0])
    finally:
        if attached:
            user32.AttachThreadInput(mine, theirs, False)
    time.sleep(.3)
    if user32.GetForegroundWindow() != found[0]:
        return False
    for key in (0x11, 0x12, 0x55):  # Ctrl, Alt, U
        user32.keybd_event(key, 0, 0, 0)
    for key in (0x55, 0x12, 0x11):
        user32.keybd_event(key, 0, 2, 0)
    return True


@server.tool()
async def mask_person(parts: list[str]) -> dict:
    """Create Lightroom People part masks for the main person: facial_skin, eyebrows, body_skin, hair, lips,
    eye_sclera, iris_pupil, clothes. Returns {part: mask_id}; set each with mask_set. The server presses
    Ctrl+Alt+U (Update AI Settings) in Lightroom; if ai_masks_pending stays > 0, ask the user to press it once."""
    if (not isinstance(parts, list) or not parts or len(set(parts)) != len(parts)
            or any(part not in PERSON_PARTS for part in parts)):
        return error(BridgeError('INVALID_ARGUMENT', 'parts: ' + ', '.join(PERSON_PARTS)))
    if operation_lock.locked() or pending_render is not None:
        return error(BridgeError('BUSY'))
    async with operation_lock:
        try:
            info = await bridge.call('ping')
            if not info.get('catalog_allowed'):
                raise BridgeError('CATALOG_NOT_ALLOWED')
            photo = await selected()
            check_style_pin(info, photo)
            found = (session.latest_style_open(info['catalog_path'], photo['photo_id']) or
                     session.latest(info['catalog_path'], photo['photo_id']))
            if found and is_open_style(found[1]):
                mask_budget(found[1], len(parts))
            if found:
                check_round_limit(found[1])
            path, data = await mask_session(photo, info['catalog_path'], found)
            before = await bridge.call('get_settings', photo_id=photo['photo_id'])
            others = before.get('MaskGroupBasedCorrections') or []
            data['masks_touched'] = True
            save_session(path, data)
            # The SDK cannot create People masks (it opens the person picker), but a Subject mask carries the same
            # image detection, so its component is turned into People parts.
            subject_id = (await bridge.call('mask_create', photo_id=photo['photo_id'], kind='subject'))['mask_id']
            current = (await bridge.call('get_settings', photo_id=photo['photo_id'])).get(
                'MaskGroupBasedCorrections') or []
            subject = next((m for m in current if m.get('CorrectionID') == subject_id), None)
            template = ((subject or {}).get('CorrectionMasks') or [{}])[0]
            entries, ids = [], {}
            try:
                if template.get('What') != 'Mask/Image':
                    raise BridgeError('UNSUPPORTED', 'Subject mask has no AI image component')
                for name in parts:
                    part = {k: v for k, v in template.items() if k not in ('MaskDigest', 'ModelVersion')}
                    part.update(MaskID=str(uuid.uuid4()).upper(), MaskSyncID=uuid.uuid4().hex.upper(), MaskSubType=0,
                                MaskSubCategoryID=PERSON_PARTS[name],
                                MaskName='Person 1 - ' + name.replace('_', ' ').title())
                    ids[name] = str(uuid.uuid4()).upper()
                    entries.append({'What': 'Correction', 'CorrectionID': ids[name],
                                    'CorrectionSyncID': uuid.uuid4().hex.upper(), 'CorrectionName': part['MaskName'],
                                    'CorrectionActive': True, 'CorrectionAmount': 1, 'CorrectionReferenceX': .5,
                                    'CorrectionReferenceY': .5, 'CorrectionMasks': [part]})
                data.setdefault('tool_masks', []).extend(ids.values())
                if session.live_style(data, time.time()):
                    data['style'].setdefault('new_masks', []).extend(ids.values())
                save_session(path, data)
                version = info.get('lr_version') or {}
                rebuilds = (version.get('major', 0), version.get('minor', 0)) >= (13, 3)
                # Drop the temporary subject; LR rewrites AI parts it must build, so only ids are checked.
                await bridge.call('masks_write', photo_id=photo['photo_id'], replace=others + ([] if rebuilds else
                                  entries), loose=True, timeout=45)
                if rebuilds:
                    await bridge.call('masks_preset', photo_id=photo['photo_id'], value=entries, timeout=120)
            except BaseException:
                with anyio.CancelScope(shield=True):
                    await bridge.call('masks_write', photo_id=photo['photo_id'], replace=others, loose=True, timeout=45)
                    data['tool_masks'] = [m for m in data.get('tool_masks', []) if m not in ids.values()]
                    save_session(path, data)
                raise
            data['last_written_settings'] = await stable_settings(photo['photo_id'], before)
            save_session(path, data)
            pending = ai_pending(data['last_written_settings'])
            sent = None
            if pending:
                # The plugin runs with Lightroom's privileges; a sandboxed server may not send it input (UIPI).
                try:
                    sent = (await bridge.call('ai_update', timeout=30)).get('sent')
                except BridgeError:
                    sent = False
                sent = sent or await asyncio.to_thread(press_update_ai_settings)
            if sent:
                for _ in range(30):  # AI part masks take a few seconds each
                    await asyncio.sleep(1)
                    settings = await bridge.call('get_settings', photo_id=photo['photo_id'])
                    pending = ai_pending(settings)
                    if not pending:
                        break
                data['last_written_settings'] = await stable_settings(photo['photo_id'])
                save_session(path, data)
                if pending:
                    # Update ran but LR found no person (phase 22 p2: "Unable to select facial skin in this photo",
                    # even by hand): remove the empty parts instead of leaving warning masks behind.
                    keep = [m for m in data['last_written_settings'].get('MaskGroupBasedCorrections') or []
                            if m.get('CorrectionID') not in ids.values()]
                    await bridge.call('masks_write', photo_id=photo['photo_id'], replace=keep, loose=True, timeout=45)
                    data['tool_masks'] = [m for m in data.get('tool_masks', []) if m not in ids.values()]
                    data['last_written_settings'] = await stable_settings(photo['photo_id'])
                    save_session(path, data)
                    raise BridgeError('PEOPLE_UNAVAILABLE', 'Lightroom found no person for these part masks',
                                      hint='Use mask_range sampled on the skin with a radial within around the face.')
            return {'masks': ids, 'ai_masks_pending': pending,
                    'hint': 'Ask the user to click "Update" on "Some AI masks need to be updated" in Lightroom, '
                            'then compare.' if pending else None}
        except (BridgeError, ValueError, OSError, TypeError, KeyError) as exc:
            return error(exc)

def style_archive(path, arrays):
    name = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix='.tmp', delete=False) as stream:
            name = stream.name
            np.savez_compressed(stream, **arrays)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path.with_suffix('.style.npz'))
    finally:
        if name:
            Path(name).unlink(missing_ok=True)


def style_differences(current, goal):
    cells, weighted, total = {}, 0.0, 0.0
    for name, region in current['zones'].items():
        if name not in goal['zones']:
            continue
        cells[name] = {}
        for zone, cell in region['zones'].items():
            other = goal['zones'][name]['zones'][zone]
            if not cell['valid'] or not other['valid']:
                continue
            delta = np.array(cell['mean_ab']) - other['mean_ab']
            ratio = cell['chroma_median'] / max(other['chroma_median'], 1e-6)
            cells[name][zone] = {'dab': np.round(delta, 1).tolist(), 'chroma_ratio': round(ratio, 2)}
            weighted += float(np.linalg.norm(delta)) * cell['area_pct']
            total += cell['area_pct']
    return cells, weighted / total if total else 0.0


def skin_ok(hue, start):
    if hue is None:
        return None
    if 45 <= hue <= 55:
        return True
    if start is None:
        return None
    distance = lambda h: max(45 - h, 0, h - 55)
    return distance(hue) <= distance(start) + 4


def short_palette(rows):
    return [[round(row['lch'][2], 1), round(row['lch'][1], 1), round(row['area_pct'], 1)] for row in rows]


async def delete_region_masks(photo, path, data, deleted):
    ids = dict(data['style'].get('region_mask_ids', {}))
    for kind, ident in ids.items():
        if ident not in data.get('tool_masks', []):
            continue
        before = await bridge.call('get_settings', photo_id=photo['photo_id'])
        entry = next((m for m in before.get('MaskGroupBasedCorrections', [])
                      if m.get('CorrectionID') == ident), None)
        pending = data.setdefault('pending_region_deletions', {})
        if entry is None:
            # Deleted earlier by us (reply lost) or by hand in Lightroom: nothing left to remove.
            record = pending.pop(ident, None) or {'mask_id': ident, 'kind': kind, 'params': {}}
            deleted.append(record)
            data.setdefault('restart_pending', []).append(record)
            data['tool_masks'].remove(ident)
            data['style']['region_mask_ids'].pop(kind, None)
            data['last_written_settings'] = before
            save_session(path, data)
            continue
        params = {}
        for name, (sdk, _, _) in LOCAL_PARAMS.items():
            value = entry.get('params', {}).get(sdk)
            if value is None:
                key = {'Exposure': 'LocalExposure2012', 'Contrast': 'LocalContrast2012',
                       'Highlights': 'LocalHighlights2012', 'Shadows': 'LocalShadows2012',
                       'Whites': 'LocalWhites2012', 'Blacks': 'LocalBlacks2012',
                       'Clarity': 'LocalClarity2012', 'Temp': 'LocalTemperature',
                       'Amount': 'CorrectionAmount'}.get(name, 'Local' + name)
                value = entry.get(key, 0)
                if value:
                    value *= 4 if name == 'Exposure' else 180 if name == 'Hue' else 100
            if value and not (name == 'Amount' and value == 100):
                params[name] = value
        record = {'mask_id': ident, 'kind': kind, 'params': params}
        pending[ident] = record
        save_session(path, data)
        await bridge.call('mask_delete', photo_id=photo['photo_id'], mask_id=ident)
        deleted.append(record)
        data.setdefault('restart_pending', []).append(record)
        data['tool_masks'].remove(ident)
        data['style']['region_mask_ids'].pop(kind, None)
        pending.pop(ident, None)
        save_session(path, data)
        data['last_written_settings'] = await stable_settings(photo['photo_id'], before)
        save_session(path, data)
    return deleted


def compact_target_info(info):
    """Round 0 output is read by Codex: keep it small (no singular values)."""
    return {'skipped': info['skipped'], 'clipped_pct': round(info['clipped_pct'], 1),
            'chroma_strength': info['chroma_strength'],
            'l_quantiles': {k: {kk: [round(x, 1) for x in vv] for kk, vv in v.items()}
                            for k, v in info['l_quantiles'].items()}}


def measure_subject_qc(start, current, alpha):
    subject = style.region_weights(alpha, current.shape[:2]).get('subject')
    return style.subject_qc(start, current, subject)


def qc_archive_arrays(masks):
    shape = masks['neutral'].shape
    arrays = {'qc_skin_source': np.asarray(masks['skin_source'])}
    for name in ('skin', 'neutral', 'scene', 'subject'):
        mask = masks[name]
        arrays['qc_' + name] = np.asarray(mask, dtype=bool) if mask is not None else np.zeros(shape, bool)
        if name in ('skin', 'subject'):
            arrays['qc_' + name + '_present'] = np.asarray(mask is not None)
    return arrays


def archive_qc_masks(archive, start):
    if 'qc_skin_source' in archive:
        masks = {'skin_source': str(archive['qc_skin_source'])}
        for name in ('skin', 'neutral', 'scene', 'subject'):
            present = name not in ('skin', 'subject') or bool(archive['qc_' + name + '_present'])
            masks[name] = archive['qc_' + name].astype(bool) if present else None
        return masks
    alpha = archive['cur_subject'] if 'cur_subject' in archive else None
    if alpha is not None:
        alpha = style.region_weights({'subject': alpha}, start.shape[:2])['subject']
    return style.qc_masks(start, alpha)


def style_qc(start, now, masks, settings, skin_check=None):
    measured = style.qc_flags(start, now, masks, settings)
    blocking = list(measured['blocking'])
    if skin_check and 'skin_qc_unavailable' in blocking:
        blocking.remove('skin_qc_unavailable')
    skin = measured['skin']
    compact_skin = ({name: {key: round(value, 1) for key, value in skin[name].items()}
                     for name in ('start', 'now')} if skin['start'] is not None else None)
    compact = {'skin': compact_skin, 'skin_source': measured['skin_source'],
               'neutral_cast': [round(value, 1) for value in measured['neutral_cast']['delta_ab']],
               'subject_offtone': measured['subject_offtone']['flag'], 'subject': measured['subject']}
    return compact, blocking, measured['advisory']


@server.tool(description='Compare colour and a frozen target.\n\n' + REF_STYLE_WORKFLOW)
async def style_compare(reference_path: str, regions: list[str] = ['subject'], detail: bool = False,
                        restart: bool = False, brightness: str = 'keep', skin_check: str | None = None):
    """Compare colour and a frozen target. Use restart only when the user asks to start over."""
    if (not isinstance(regions, list) or not regions
            or any(kind not in ('subject', 'sky') for kind in regions) or len(set(regions)) != len(regions)
            or brightness not in ('keep', 'match')
            or (skin_check is not None and (not isinstance(skin_check, str) or len(skin_check.strip()) < 20))):
        return error(BridgeError('INVALID_ARGUMENT'))
    skin_check = skin_check.strip() if skin_check is not None else None
    if operation_lock.locked() or pending_render is not None:
        return error(BridgeError('BUSY'))
    started, render_path, deleted = time.monotonic(), None, []
    async with operation_lock:
        try:
            info = await bridge.call('ping')
            photo = await selected()
            if not restart:  # restart is how the user releases the pin (phase 18)
                check_style_pin(info, photo)
            if not info.get('catalog_allowed'):
                raise BridgeError('CATALOG_NOT_ALLOWED')
            if not Path(reference_path).exists():
                raise ReferenceImageError('REF_NOT_FOUND', reference_path)
            if Path(reference_path).is_dir():
                raise ReferenceImageError('REF_IS_DIRECTORY', reference_path)
            with open(reference_path, 'rb') as source:
                sha = hashlib.file_digest(source, 'sha1').hexdigest()
            found = session.latest_style_open(info['catalog_path'], photo['photo_id'])
            if found and found[1]['style'].get('region_uncertain'):
                raise BridgeError('LR_BLOCKED', hint='Chờ Lightroom hoàn tất rồi hoàn tác phiên trước khi tiếp tục.')
            if found and not restart and found[1]['style']['ref_sha1'] != sha:
                raise BridgeError('INVALID_ARGUMENT', hint='Đang có phiên với ảnh mẫu khác; chỉ restart=true '
                                  'khi người dùng yêu cầu')
            current = await bridge.call('get_settings', photo_id=photo['photo_id'])
            rulebook_sent = bool(found and found[1]['style'].get('rulebook_sent'))
            recovering = bool(found and found[1]['style'].get('in_progress'))
            first = not found or restart or recovering
            if found:
                path, data = found
                if session.differences(current, data['last_written_settings'], bridge.keys):
                    adopt_drift(path, data, current)
            else:
                path, data = await open_session(info['catalog_path'], photo, current)
                # A new photo's round 0 ends every other open style session so the pin can't revive them.
                for other_path, other in session.open_styles(info['catalog_path']):
                    if other['photo_id'] != photo['photo_id']:
                        try:
                            other_settings = await bridge.call('get_settings', photo_id=other['photo_id'])
                        except BridgeError as exc:
                            if exc.code != 'PHOTO_NOT_FOUND':
                                raise
                        else:
                            adopt_drift(other_path, other, other_settings)
                        other['status'] = 'done'
                        save_session(other_path, other)
            if first and not data.get('snapshot_id'):
                raise BridgeError('SNAPSHOT_FAILED', 'A snapshot is required before creating region masks')
            if first:
                sha, ref_id = await ensure_reference(reference_path)
                ref_path = refs.refs_dir() / (sha + '.jpg')
                reference = load_image(ref_path)
                try:
                    ref_regions = await refs.reference_regions(sha, ref_id, photo['photo_id'], regions,
                                                               render_regions)
                except BridgeError as exc:
                    if exc.code not in ('NO_DETECTION', 'UNSUPPORTED', 'EXPORT_FAILED'):
                        raise
                    ref_regions = {'regions': None, 'confidence': {k: 'none' for k in regions},
                                   'reason': exc.code}
                except (OSError, ValueError) as exc:
                    ref_regions = {'regions': None, 'confidence': {k: 'none' for k in regions},
                                   'reason': str(exc)}
                if restart or recovering:
                    previous = session.latest_style_open(info['catalog_path'])
                    if previous and previous[0] != path:
                        try:
                            previous_settings = await bridge.call('get_settings', photo_id=previous[1]['photo_id'])
                        except BridgeError as exc:
                            if exc.code != 'PHOTO_NOT_FOUND':
                                raise
                        else:
                            adopt_drift(*previous, previous_settings)
                        previous[1]['status'] = 'done'
                        save_session(*previous)
                    if found:
                        deleted.extend(data.get('restart_pending', []))
                        data.setdefault('restart_pending', [])
                        data['style']['in_progress'] = True
                        save_session(path, data)
                        await delete_region_masks(photo, path, data, deleted)
                        path.with_suffix('.style.npz').unlink(missing_ok=True)
                        path.with_suffix('.current.npy').unlink(missing_ok=True)
                        path.with_suffix('.regions.npz').unlink(missing_ok=True)
                        data.pop('regions_path', None)
                        save_session(path, data)
                now = time.time()
                data['style'] = {'style_photo_id': photo['photo_id'], 'ref_sha1': sha,
                                 'ref_path': str(ref_path), 'regions': regions, 'brightness': brightness,
                                 'round': 0, 'stage': 1, 'started_at': now, 'last_compare_at': now,
                                 'rounds': [], 'region_mask_ids': {}, 'in_progress': True,
                                 'rulebook_sent': rulebook_sent}
                save_session(path, data)
                try:
                    task = asyncio.create_task(user_regions(photo, path, data, regions))
                    try:
                        cur_regions = await asyncio.shield(task)
                    except asyncio.CancelledError:
                        with anyio.CancelScope(shield=True):
                            try:
                                await task
                            except (Exception, asyncio.CancelledError):
                                pass
                        raise
                except BridgeError as exc:
                    if (exc.code not in ('NO_DETECTION', 'UNSUPPORTED', 'EXPORT_FAILED')
                            or exc.details.get('remaining_mask_ids')):
                        raise
                    cur_regions = {'regions': None, 'confidence': {k: 'none' for k in regions},
                                   'reason': exc.code}
                except (OSError, ValueError) as exc:
                    cur_regions = {'regions': None, 'confidence': {k: 'none' for k in regions},
                                   'reason': str(exc), 'region_mask_ids': data.pop('pending_region_mask_ids', {})}
                for region_result in (ref_regions, cur_regions):
                    if any(value == 'none' for value in region_result.get('confidence', {}).values()):
                        region_result.setdefault('reason', 'NO_DETECTION')
                render_path = await preview(photo)
                current_image = load_image(render_path)
                cur_lab, ref_lab = srgb_to_lab(current_image.rgb), srgb_to_lab(reference.rgb)
                for regions_result, shape in ((cur_regions, cur_lab.shape[:2]), (ref_regions, ref_lab.shape[:2])):
                    if regions_result['regions'] and usable_regions(regions_result['regions'], shape) is None:
                        regions_result['regions'] = None
                        regions_result['confidence'] = {k: 'none' for k in regions}
                        regions_result['reason'] = 'REGION_SHAPE'
                goal, target_info = target.build_target(cur_lab, ref_lab, cur_regions['regions'],
                                                        ref_regions['regions'], brightness=brightness)
                arrays = {'reference': reference.rgb, 'start': cur_lab, 'target': goal}
                for prefix, mapping in (('ref_', ref_regions['regions']), ('cur_', cur_regions['regions'])):
                    arrays.update({prefix + k: v for k, v in (mapping or {}).items()})
                subject = style.region_weights(cur_regions['regions'], cur_lab.shape[:2]).get('subject')
                arrays.update(qc_archive_arrays(style.qc_masks(cur_lab, subject)))
                style_archive(path, arrays)
                now = time.time()
                data['style'] = {'style_photo_id': photo['photo_id'], 'ref_sha1': sha,
                                 'ref_path': str(ref_path), 'regions': regions, 'brightness': brightness,
                                 'round': 0, 'stage': 1, 'started_at': now, 'last_compare_at': now,
                                 'rounds': [], 'rulebook_sent': rulebook_sent,
                                 'new_masks': list(cur_regions.get('region_mask_ids', {}).values()),
                                 'region_mask_ids': cur_regions.get('region_mask_ids', {}),
                                 'confidence': {name: {k: round(v, 2) if isinstance(v, float) else v
                                                       for k, v in (result.get('confidence') or {}).items()}
                                                for name, result in (('reference', ref_regions),
                                                                     ('current', cur_regions))},
                                 'region_reasons': {'reference': ref_regions.get('reason'),
                                                    'current': cur_regions.get('reason')},
                                 'target_info': compact_target_info(target_info)}
            else:
                render_path = await preview(photo)
                current_image = load_image(render_path)
                cur_lab = srgb_to_lab(current_image.rgb)
                data['style']['round'] += 1
                data['style']['last_compare_at'] = time.time()
            with np.load(path.with_suffix('.style.npz'), allow_pickle=False) as archive:
                reference_rgb, start_lab, goal = archive['reference'], archive['start'], archive['target']
                ref_alpha = {k[4:]: archive[k] for k in archive.files if k.startswith('ref_')} or None
                qc_masks = archive_qc_masks(archive, start_lab)
                migrated = ({key: archive[key] for key in archive.files}
                            if 'qc_skin_source' not in archive else None)
            if migrated is not None:
                migrated.update(qc_archive_arrays(qc_masks))
                style_archive(path, migrated)
            # Kept apart from the compressed archive: rewriting that every round cost ~3 s.
            np.save(path.with_suffix('.current.npy'), cur_lab.astype(np.float32))
            current_alpha = usable_regions(current_regions(data)['regions'], cur_lab.shape[:2])
            ref_alpha = usable_regions(ref_alpha, reference_rgb.shape[:2])
            if cur_lab.shape != goal.shape:
                raise BridgeError('INVALID_ARGUMENT', 'Image dimensions changed; restart the style session')
            ref_measure = style.measure(reference_rgb, ref_alpha)
            cur_measure = style.measure(current_image, current_alpha)
            goal_rgb = lab_to_srgb(goal)
            goal_measure = style.measure(goal_rgb, current_alpha)
            cells, zone_distance = style_differences(cur_measure, goal_measure)
            de = target.chroma_delta_e(cur_lab, goal, current_alpha)
            previous_rounds = data['style']['rounds']
            hue = cur_measure['skin']['hue']
            if first:
                data['style']['skin_start'] = hue
            start_hue = data['style'].get('skin_start')
            ok = skin_ok(hue, start_hue)
            median_shift = float(np.median(cur_lab[..., 0]) - np.median(start_lab[..., 0]))
            current = await bridge.call('get_settings', photo_id=photo['photo_id'])
            if session.differences(current, data['last_written_settings'], bridge.keys):
                adopt_drift(path, data, current)
            qc, qc_blocking, qc_advisory = style_qc(start_lab, cur_lab, qc_masks, current, skin_check)
            data['style']['qc_skin_present'] = qc_masks['skin'] is not None
            keys = set(data['written_keys']) | {'MaskGroupBasedCorrections'}
            history = {'round': data['style']['round'], 'stage': data['style']['stage'], 't': time.time(),
                       'chroma_de': de, 'zone_distance': zone_distance, 'skin_hue': hue, 'skin_ok': ok,
                       'qc_blocking': qc_blocking, 'qc_advisory': qc_advisory,
                       'median_l_shift': median_shift, 'settings': {k: current.get(k) for k in keys}}
            if skin_check:
                history['skin_check'] = skin_check
            stage_rounds = [r for r in previous_rounds if r.get('stage') == data['style']['stage']] + [history]
            eligible = [r for r in stage_rounds
                        if r.get('qc_blocking') == [] and r.get('zone_distance') is not None]
            best = min(eligible, key=lambda r: r['zone_distance'])['round'] if eligible else None
            stop = None
            if time.time() - data['style'].get('stage_started_at', data['style']['started_at']) >= 510:
                stop = 'time'
            elif history['round'] >= SOFT_ROUNDS:
                stop = 'round_cap'
            elif len(stage_rounds) >= 3:
                recent = stage_rounds[-3:]
                if all((a['chroma_de']['all'] - b['chroma_de']['all'] < min(.3, .02 * a['chroma_de']['all'])
                        and a['zone_distance'] - b['zone_distance'] < min(.3, .02 * a['zone_distance']))
                       for a, b in zip(recent, recent[1:])):
                    stop = 'plateau'
            caps = {}
            if len(stage_rounds) >= 2:
                prior = stage_rounds[-2].get('settings', {})
                for key, value in history['settings'].items():
                    raw_temp = key == 'Temperature' and isinstance(value, (int, float)) and value > 1000
                    limit = 400 if raw_temp else step_size(key)
                    old = prior.get(key, data['start_settings'].get(key))
                    if limit is not None and isinstance(value, (int, float)) and isinstance(old, (int, float)):
                        delta = value - old
                        step = bridge.keys['keys'][key].get('step', 1)
                        if delta and max(step, abs(delta) / 2) < limit:
                            caps[key] = max(step, abs(delta) / 2)
            weights = style.region_weights(current_alpha, cur_lab.shape[:2])
            outside = style.out_of_gamut(cur_lab, current_image.rgb, weights, ref_measure['gamut'])
            compact_outside = [{k: ([round(n, 1) for n in v] if isinstance(v, list) else
                                    round(v, 1) if isinstance(v, float) else v)
                                for k, v in row.items()} for row in outside]
            if not first:
                compact_outside = [{k: v for k, v in row.items()
                                    if k in ('band', 'region', 'area_pct', 'mean_excess_C')}
                                   for row in compact_outside]
            result = {'round': history['round'], 'elapsed_s': round(time.monotonic() - started, 1),
                      'zones': cells, 'chroma_de': {k: round(v, 1) for k, v in de.items()},
                      'chroma_de_change': {k: round(v - previous_rounds[-1]['chroma_de'].get(k, v), 1)
                                           for k, v in de.items()} if previous_rounds else {},
                      'skin': {'hue': round(hue, 1) if hue is not None else None,
                               'start': round(start_hue, 1) if start_hue is not None else None, 'ok': ok},
                      'out_of_gamut': compact_outside[:6 if first else 3],
                      'median_l_shift': round(median_shift, 1), 'subject_qc': qc['subject'],
                      'qc': qc, 'qc_blocking': qc_blocking, 'qc_advisory': qc_advisory,
                      'masks': f"{len(data['tool_masks'])}/4", 'ai_masks_pending': ai_pending(current) or None,
                      'sliders': f"{len(data['written_keys'])}/25", 
                      'best_round': best, 'caps_hint': caps, 'stop_suggested': stop}
            state = data['style']
            if not first and (stop == 'time' or state.get('round', 0) >= SOFT_ROUNDS + 2):
                # A new request can land on a live session left by an earlier one (E2E 2026-11-29: round 15, writes
                # blocked, nothing changed); the user must choose instead of Codex stopping silently.
                begun = state.get('stage_started_at') or state.get('started_at')
                begun = time.strftime('%H:%M', time.localtime(begun)) if isinstance(begun, (int, float)) else '?'
                result['session_note'] = (f'This continues a style session started at {begun} (stage '
                                          f"{state.get('stage')}, round {state.get('round')}); its budget is used up "
                                          'and edits are blocked. Ask the user: give feedback (style_feedback starts a '
                                          'new stage), undo it (revert_last), or start over (restart=true).')
            if first:
                result.update(palette={'reference': short_palette(ref_measure['palette']),
                                       'current': short_palette(cur_measure['palette']),
                                       'target': short_palette(goal_measure['palette'])},
                              confidence=data['style']['confidence'],
                              region_reasons=data['style']['region_reasons'],
                              target_info=data['style']['target_info'], deleted_region_masks=deleted)
            if detail and first:
                result['zone_stats'] = {'reference': ref_measure['zones'], 'current': cur_measure['zones'],
                                        'target': goal_measure['zones']}
                result['palette_detail'] = {'reference': ref_measure['palette'],
                                            'current': cur_measure['palette'], 'target': goal_measure['palette']}
                result['gamut'] = ref_measure['gamut']
            elif detail:
                result['detail_note'] = 'Full detail is available only on round 0.'
            chroma = np.hypot(cur_lab[..., 1], cur_lab[..., 2])
            hue_sectors = ((np.degrees(np.arctan2(cur_lab[..., 2], cur_lab[..., 1])) % 360) / 15).astype(int)
            outlier_pixels = chroma > np.asarray(ref_measure['gamut'])[hue_sectors % 24] + 4
            rgb_hue = style._hue_degrees(current_image.rgb.reshape(-1, 3)).reshape(chroma.shape)
            bands = np.stack([style._band_weights(rgb_hue, i) for i in range(len(style.HSL_BANDS))], axis=-1)
            bands = bands.argmax(axis=-1)
            points = []
            for row in outside:
                band = next(i for i, item in enumerate(style.HSL_BANDS) if item[0] == row['band'])
                yy, xx = np.nonzero(outlier_pixels & (weights[row['region']] > 0) & (bands == band))
                if len(xx):
                    x, y = row['centroid_xy']
                    index = np.argmin((xx - x) ** 2 + (yy - y) ** 2)
                    points.append(cur_lab[yy[index], xx[index], 1:3].tolist())
            composite = compose_panels([reference_rgb, current_image.rgb, goal_rgb],
                                       [ref_measure['palette'], cur_measure['palette'], goal_measure['palette']],
                                       {'gamut': ref_measure['gamut'], 'points': points})
            result['elapsed_s'] = round(time.monotonic() - started, 1)
            data['style']['last_compare_at'] = time.time()
            data['style']['rounds'].append(history)
            data['style']['compare_settings'] = current
            if not first:
                data['style']['new_masks'] = []
                data['style']['local_baselines'] = {}
            if first and data.get('restart_pending'):
                data.setdefault('deleted_region_masks_log', []).extend(data.pop('restart_pending'))
            payload = json.dumps(result, ensure_ascii=False, separators=(',', ':'))
            if not first:
                # QC and warnings take priority over optional comparison/step hints.
                for key in ('caps_hint', 'out_of_gamut', 'zones'):
                    while len(payload) > 2000 and result[key]:
                        if isinstance(result[key], dict):
                            result[key].popitem()
                        else:
                            result[key].pop()
                        omitted = key + '_omitted'
                        result[omitted] = result.get(omitted, 0) + 1
                        payload = json.dumps(result, ensure_ascii=False, separators=(',', ':'))
            output = [Image(data=composite, format='jpeg').to_image_content(),
                      TextContent(type='text', text=payload)]
            if first and not data['style'].get('rulebook_sent'):
                output.append(TextContent(type='text', text=RULEBOOK))
                data['style']['rulebook_sent'] = True
            save_session(path, data)
            return output
        except (BridgeError, ValueError, OSError, KeyError) as exc:
            result = error(exc)
            if deleted:
                result['error']['deleted_region_masks'] = deleted
            return result
        finally:
            if render_path:
                render_path.unlink(missing_ok=True)


@server.tool()
async def style_draft() -> dict:
    """Apply one bounded draft toward the frozen target, skipping risky color keys when skin is present."""
    if operation_lock.locked() or pending_render is not None:
        return error(BridgeError('BUSY'))
    render_path = None
    async with operation_lock:
        try:
            info = await bridge.call('ping')
            photo = await selected()
            check_style_pin(info, photo)
            if not info.get('catalog_allowed'):
                raise BridgeError('CATALOG_NOT_ALLOWED')
            found = session.latest_style_open(info['catalog_path'], photo['photo_id'])
            if not found or not session.live_style(found[1], time.time()) or found[1]['style'].get('in_progress'):
                raise BridgeError('NO_STYLE_SESSION')
            path, data = found
            state = data['style']
            check_round_limit(data)
            if state.get('draft_stage') == state['stage']:
                raise BridgeError('DRAFT_ALREADY_DONE')
            if state['round'] not in (0, 1):
                raise BridgeError('INVALID_ARGUMENT', hint='style_draft only runs right after round 0 or 1.')
            if not any(r.get('stage') == state['stage'] for r in state['rounds']) and state['stage'] > 1:
                raise BridgeError('INVALID_ARGUMENT', hint='Run style_compare in this stage before drafting.')
            current = await bridge.call('get_settings', photo_id=photo['photo_id'])
            if session.differences(current, state.get('compare_settings', {}), bridge.keys):
                adopt_drift(path, data, current)
                raise BridgeError('INVALID_ARGUMENT', hint='Run style_compare after editing the photo before drafting.')
            gains = load_gains(photo.get('process_version'))
            cur_lab = np.load(path.with_suffix('.current.npy'), allow_pickle=False)
            with np.load(path.with_suffix('.style.npz'), allow_pickle=False) as archive:
                goal = archive['target']
                qc_start = archive['start']
                qc_masks = archive_qc_masks(archive, qc_start)
            alpha = usable_regions(current_regions(data)['regions'], cur_lab.shape[:2])
            regions = style.region_weights(alpha, cur_lab.shape[:2])
            weight = (regions.get('all', 0) + regions.get('background', 0) + regions.get('sky', 0)
                      + .3 * regions.get('subject', 0)) * ~style._skin(cur_lab)
            difference = goal[..., 1:3] - cur_lab[..., 1:3]
            delta, mass = [], []
            for lightness in L_BINS:
                w = weight * np.exp(-.5 * ((cur_lab[..., 0] - lightness) / 8) ** 2)
                delta.append((difference * w[..., None]).sum(axis=(0, 1)) / max(w.sum(), 1e-12))
                mass.append(w.sum())
            # Tones the photo lacks must not pull the fit toward "no change"; uniform tones give weight 1.
            bin_weights = np.repeat(np.sqrt(len(mass) * np.asarray(mass) / max(sum(mass), 1e-12)), 2)
            kind = 'raw' if photo['is_raw'] else 'non-raw'
            values = draft_settings(delta, gains, bridge.keys, current, kind, bin_weights)
            values.update(draft_tone_hsl(cur_lab, goal, bridge.keys, current, state.get('brightness', 'keep')))
            section = gains.get('raw' if photo['is_raw'] else 'non_raw', gains.get('sliders', {}))
            skipped = {key: 'in_session' for key, entry in section.items() if entry.get('in_session')}
            if state.get('skin_start') is not None:
                for key in values.keys() & SKIN_RISKY_KEYS:
                    values.pop(key)
                    skipped[key] = 'skin_risky'
                for key in ('IncrementalTemperature', 'IncrementalTint'):
                    if key in values:
                        item = bridge.keys['keys'][key]
                        origin = current.get(key, item['default'])
                        # Round bounds inward so bridge quantization cannot exceed the skin limit.
                        low = item['min'] + math.ceil((origin - 8 - item['min']) / item['step']) * item['step']
                        high = item['min'] + math.floor((origin + 8 - item['min']) / item['step']) * item['step']
                        values[key] = float(np.clip(values[key], max(item['min'], low), min(item['max'], high)))
            try:
                check_steps(data, values, current)
            except BridgeError as exc:
                if exc.code != 'STEP_LIMIT':
                    raise
                for key, (low, high) in exc.details['allowed'].items():
                    value = float(np.clip(values[key], low, high))
                    values[key] = value % 360 if grade_saturation_key(key) else value
            if not values:
                return {'settings': {}, 'kept': False, 'status': 'draft_empty', 'skipped': skipped}
            if len(set(data['written_keys']) | set(values)) > 25:
                raise BridgeError('TOO_MANY_SLIDERS', hint='The draft would exceed 25 session sliders.')
            def zone_measure(lab):
                rgb = lab_to_srgb(lab)
                lab = srgb_to_lab(rgb)
                step = 2 if min(lab.shape[:2]) >= 256 else 1
                weights = style.region_weights(alpha, lab.shape[:2])
                return {'zones': style.zone_stats(lab[::step, ::step],
                        {k: v[::step, ::step] for k, v in weights.items()}, step * step)}
            goal_measure = zone_measure(goal)
            before_zone = style_differences(zone_measure(cur_lab), goal_measure)[1]
            before_de = target.chroma_delta_e(cur_lab, goal, alpha)
            previous = {key: current.get(key, bridge.keys['keys'][key]['default']) for key in values}
            written = list(data['written_keys'])
            state['draft_stage'] = state['stage']
            save_session(path, data)
            try:
                await journaled_set(path, data, photo['photo_id'], values)
                render_path = await preview(photo)
                after_lab = srgb_to_lab(load_image(render_path).rgb)
                if after_lab.shape != goal.shape:
                    raise BridgeError('INVALID_ARGUMENT', 'Image dimensions changed; restart the style session')
                after_zone = style_differences(zone_measure(after_lab), goal_measure)[1]
                after_de = target.chroma_delta_e(after_lab, goal, alpha)
                kept = bool(after_zone < before_zone and (after_de['all'] < before_de['all'] or
                            (after_zone <= .9 * before_zone and after_de['all'] <= before_de['all'] + .5)))
                if not kept:
                    await journaled_set(path, data, photo['photo_id'], previous)
                    data['written_keys'] = written
                draft_hue = (style.measure(lab_to_srgb(after_lab), alpha)['skin']['hue'] if kept
                             else state['rounds'][-1].get('skin_hue'))
                qc, qc_blocking, qc_advisory = style_qc(qc_start, after_lab if kept else cur_lab, qc_masks,
                                                      data['last_written_settings'])
            except BaseException:
                with anyio.CancelScope(shield=True):
                    await journaled_set(path, data, photo['photo_id'], previous)
                    # A clean rollback leaves nothing drafted, so a transient failure may retry the draft.
                    data['written_keys'] = written
                    state.pop('draft_stage', None)
                    save_session(path, data)
                raise
            state['round'] += 1
            history = {'round': state['round'], 'stage': state['stage'], 't': time.time(),
                       'chroma_de': after_de if kept else before_de,
                       'zone_distance': after_zone if kept else before_zone,
                       'skin_hue': draft_hue, 'skin_ok': skin_ok(draft_hue, state.get('skin_start')),
                       'qc_blocking': qc_blocking, 'qc_advisory': qc_advisory,
                       'settings': {k: data['last_written_settings'].get(k) for k in
                                    set(data['written_keys']) | {'MaskGroupBasedCorrections'}}}
            state['rounds'].append(history)
            state['compare_settings'] = data['last_written_settings']
            state['new_masks'], state['local_baselines'] = [], {}
            save_session(path, data)
            return {'settings': values, 'zone_distance': {'before': before_zone, 'after': after_zone},
                    'chroma_de': {'before': before_de, 'after': after_de}, 'kept': kept,
                    'qc': qc, 'qc_blocking': qc_blocking, 'qc_advisory': qc_advisory,
                    'status': 'draft_kept' if kept else 'draft_rejected', 'skipped': skipped}
        except (BridgeError, ValueError, OSError, KeyError) as exc:
            return error(exc)
        finally:
            if render_path:
                render_path.unlink(missing_ok=True)


@server.tool()
async def style_feedback(note: str, strength: float | None = None, brightness: str | None = None,
                         confirm: bool = False) -> dict:
    """Continue the same session only after the user provides feedback; confirm manual edits explicitly."""
    if (not isinstance(note, str) or not note.strip() or
            (strength is not None and not number_in(strength, .2, 1)) or
            (brightness is not None and brightness not in ('keep', 'match'))):
        return error(BridgeError('INVALID_ARGUMENT'))
    if operation_lock.locked() or pending_render is not None:
        return error(BridgeError('BUSY'))
    async with operation_lock:
        try:
            info = await bridge.call('ping')
            photo = await selected()
            check_style_pin(info, photo)
            found = session.latest_style_open(info['catalog_path'], photo['photo_id'])
            if not found:
                raise BridgeError('NO_STYLE_SESSION')
            path, data = found
            current = await bridge.call('get_settings', photo_id=photo['photo_id'])
            changes = session.differences(current, data['last_written_settings'], bridge.keys)
            if changes and not confirm:
                raise BridgeError('NEEDS_CONFIRM', fields=changes)
            if changes:
                adopt_drift(path, data, current)
            state = data['style']
            if strength is not None or brightness is not None:
                with np.load(path.with_suffix('.style.npz'), allow_pickle=False) as archive:
                    arrays = {k: archive[k] for k in archive.files}
                ca = {k[4:]: v for k, v in arrays.items() if k.startswith('cur_')} or None
                ra = {k[4:]: v for k, v in arrays.items() if k.startswith('ref_')} or None
                arrays['target'], info = target.build_target(
                                                          arrays['start'], srgb_to_lab(arrays['reference']),
                                                          ca, ra, strength=strength if strength is not None
                                                          else state.get('strength', target.STRENGTH),
                                                          brightness=brightness or state.get('brightness', 'keep'))
                state['target_info'] = compact_target_info(info)
                style_archive(path, arrays)
            if strength is not None:
                state['strength'] = strength
            if brightness is not None:
                state['brightness'] = brightness
            state.update(stage=state['stage'] + 1, round=0, stage_started_at=time.time(),
                         last_compare_at=time.time(), note=note, compare_settings=current,
                         new_masks=[], local_baselines={})
            save_session(path, data)
            return {'stage': state['stage'], 'round': 0}
        except (BridgeError, ValueError, OSError, KeyError) as exc:
            return error(exc)


@server.tool()
async def style_restore_round(round: int) -> dict:
    """Restore only for failed skin or subject QC, or user dislike; never solely for rising metrics."""
    if not isinstance(round, int) or isinstance(round, bool) or round < 0:
        return error(BridgeError('INVALID_ARGUMENT'))
    if operation_lock.locked() or pending_render is not None:
        return error(BridgeError('BUSY'))
    async with operation_lock:
        try:
            info = await bridge.call('ping')
            photo = await selected()
            check_style_pin(info, photo)
            found = session.latest_style_open(info['catalog_path'], photo['photo_id'])
            if not found:
                raise BridgeError('NO_STYLE_SESSION')
            path, data = found
            rows = [r for r in data['style']['rounds']
                    if r['stage'] == data['style']['stage'] and r['round'] == round]
            if not rows:
                raise BridgeError('INVALID_ARGUMENT')
            before = await bridge.call('get_settings', photo_id=photo['photo_id'])
            if session.differences(before, data['last_written_settings'], bridge.keys):
                adopt_drift(path, data, before)  # so revert_last still undoes the user's own edits
            settings = rows[-1]['settings']
            masks = settings.get('MaskGroupBasedCorrections') or []
            known = set(data['tool_masks']) | set(data['style'].get('all_tool_masks', []))
            if sum(m.get('CorrectionID') in known for m in masks) > 4:
                raise BridgeError('MASK_LIMIT')
            table = bridge.keys['keys']
            values = {k: settings.get(k, data['start_settings'].get(k, table[k]['default']))
                      for k in data['written_keys']}
            if values:
                await journaled_set(path, data, photo['photo_id'], values)
            before = await bridge.call('get_settings', photo_id=photo['photo_id'])
            if (before.get('MaskGroupBasedCorrections') or []) != masks:
                data['masks_touched'] = True
                save_session(path, data)
                await bridge.call('masks_write', photo_id=photo['photo_id'], replace=masks)
                current = await stable_settings(photo['photo_id'], before)
            else:
                current = before
            state = data['style']
            state['all_tool_masks'] = sorted(set(state.get('all_tool_masks', [])) | set(data['tool_masks']))
            data['tool_masks'] = [m['CorrectionID'] for m in masks if m.get('CorrectionID') in known]
            data['last_written_settings'] = current
            # Step limits count from the restored state, not the one just left.
            state['compare_settings'] = current
            state['new_masks'], state['local_baselines'] = [], {}
            save_session(path, data)
            return {'round': round, 'settings': current}
        except (BridgeError, ValueError, OSError, KeyError) as exc:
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
            style_found = session.latest_style_revert(info['catalog_path'], photo['photo_id'])
            empty_session = (found and not found[1].get('style') and not found[1].get('written_keys')
                             and not found[1].get('masks_touched'))
            # Later sessions inherit style edits; prefer the encompassing undo on the same clock tick.
            if style_found and (not found or empty_session or style_found[1]['style'].get('last_activity_at',
                                   style_found[1]['style'].get('last_compare_at', 0)) >= found[1]['started_at']):
                found = style_found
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
                before = current if (current.get('MaskGroupBasedCorrections') or []) != expected else None
                try:
                    await bridge.call('masks_write', photo_id=photo['photo_id'], replace=expected)
                except BridgeError as exc:
                    if exc.code != 'GRADIENT_WRITE_FAILED':
                        raise
                try:
                    current = await stable_settings(photo['photo_id'], before)
                except BridgeError as exc:
                    if exc.code != 'READBACK_TIMEOUT':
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
            if not diff and masks_restored == '100%':
                data['status'] = 'reverted'
                save_session(path, data)
                if data.get('style') is not None:
                    # Later sessions on this photo started from style edits; the style revert already
                    # restored the original, so a second revert_last must not re-apply those edits.
                    for other_path, other in session.sessions_after(info['catalog_path'], photo['photo_id'],
                                                                   data['started_at']):
                        other['status'] = 'reverted'
                        session.save(other_path, other)
            return {'restored': '100%' if not diff else None, 'differences': diff,
                    'masks_restored': masks_restored, 'mask_differences': mask_differences}
        except (BridgeError, OSError, ValueError) as exc:
            return error(exc)

