"""Real-Lightroom colour probes; write probes require an explicit environment guard."""
import argparse
import asyncio
import copy
import json
import os
import time
import statistics
import uuid
from datetime import datetime, timezone
from pathlib import Path

from lr_style_mcp import server as app
from lr_style_mcp.bridge import BridgeError
from lr_style_mcp.imaging import load_image, srgb_to_lab
from lr_style_mcp.style import region_alpha
import numpy as np
from PIL import Image

OUT = Path(__file__).parent / 'out' / 'lr-color'
CURVE = ['0,0', '64,58', '128,128', '192,198', '255,255']  # LrC 13 mask curves: "x,y" strings
INTERACTIVE = True  # main() turns this off with --yes
RESELECT = ('TARGET_CHANGED', 'NEEDS_DEVELOP', 'PHOTO_NOT_SELECTED')


async def retry_lr(call, file_name):
    # Restores need the photo selected in Develop; ask the human instead of leaving edits behind.
    for attempt in range(3):
        try:
            return await call()
        except BridgeError as exc:
            if exc.code not in RESELECT or not INTERACTIVE or attempt == 2:
                raise
            input(f'Chọn lại {file_name} trong Develop rồi nhấn Enter: ')


async def ensure_selected(photo):
    while (await app.selected())['photo_id'] != photo['photo_id']:
        if not INTERACTIVE:
            raise RuntimeError('TARGET_CHANGED: ' + photo['file_name'])
        input(f"Chọn lại {photo['file_name']} rồi nhấn Enter: ")


def jsonable(result):
    # style_compare returns MCP content blocks on success.
    if isinstance(result, list):
        return [getattr(item, 'text', type(item).__name__) for item in result]
    return result


def parser():
    root = argparse.ArgumentParser(description=__doc__)
    sub = root.add_subparsers(dest='spike', required=True)
    s1 = sub.add_parser('s1')
    s1.add_argument('action', choices=('dump', 'write'))
    s1.add_argument('--yes', action='store_true')
    s2 = sub.add_parser('s2')
    s2.add_argument('--yes', action='store_true')
    for name in ('s3', 's4', 's5', 's6'):
        sub.add_parser(name).add_argument('--yes', action='store_true')
    s7 = sub.add_parser('s7')
    s7.add_argument('--yes', action='store_true')
    return root


def record(step, values, timings_ms=None, spike='s1'):
    OUT.mkdir(parents=True, exist_ok=True)
    row = {'timestamp': datetime.now(timezone.utc).isoformat(), 'step': step, 'values': values,
           'timings_ms': timings_ms or {}}
    with (OUT / f'{spike}.jsonl').open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + '\n')


def curves(value, path=()):
    if isinstance(value, dict):
        for key, item in value.items():
            if 'curve' in key.lower() and 'red' in key.lower() and isinstance(item, list):
                yield path + (key,), item
            yield from curves(item, path + (key,))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from curves(item, path + (index,))


def at_path(value, path):
    for key in path:
        value = value[key]
    return value


def non_default(value):
    if isinstance(value, dict):
        return {key: non_default(item) for key, item in value.items()
                if item is not None and item is not False and item != 0 and item != '' and item != []}
    if isinstance(value, list):
        return [non_default(item) for item in value]
    return value


async def run_s1(args):
    if args.action == 'write' and os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1':
        raise SystemExit('Set LRSM_TEST_ALLOW_WRITES=1 to enable writes')
    if not args.yes:
        input('Chọn ảnh d14_1 và vẽ curve đỏ, xanh lam trên mask; nhấn Enter: ')
    info = await app.bridge.call('ping')
    photo = await app.selected()
    pid = photo['photo_id']
    start = await app.bridge.call('get_settings', photo_id=pid)
    masks = copy.deepcopy(start.get('MaskGroupBasedCorrections') or [])
    record('start', {'catalog_path': info['catalog_path'], 'photo': photo})
    if not masks:
        record('dump', {'error': 'không có mask'})
        print('không có mask')
        return
    entry = masks[-1]
    found = list(curves(entry))
    record('dump', {'entry': non_default(entry), 'red_curves': [list(path) for path, _ in found]})
    print(json.dumps(non_default(entry), ensure_ascii=False, indent=2))
    print('Curve đỏ:', [list(path) for path, _ in found] or 'không có')
    if args.action != 'write' or not found:
        return
    edited = copy.deepcopy(masks)
    for path, _ in found:  # RedCurve and ExtendedRedCurve carry the same points
        at_path(edited[-1], path[:-1])[path[-1]] = CURVE.copy()
    started = time.monotonic()
    try:
        try:
            await app.bridge.call('masks_write', photo_id=pid, replace=edited, timeout=45)
        except BridgeError as exc:
            if exc.code != 'GRADIENT_WRITE_FAILED' or 'readback did not match' not in exc.message:
                raise
            await app.bridge.call('masks_write', photo_id=pid, replace=edited, loose=True, timeout=45)
        current = await app.stable_settings(pid)
        for path, _ in found:
            actual = at_path(current['MaskGroupBasedCorrections'][-1], path)
            matches = sum(a == b for a, b in zip(actual, CURVE))
            pct = 100 * matches / max(len(actual), len(CURVE))
            record('write', {'curve_path': list(path), 'expected': CURVE, 'actual': actual, 'match_pct': pct},
                   {'elapsed': (time.monotonic() - started) * 1000})
            print(f'Curve readback {path[-1]}: {pct:.1f}%')
        if not args.yes:
            input('Nhìn curve Đỏ của mask và màu ảnh trong Lightroom (chụp màn hình), rồi nhấn Enter để khôi phục: ')
    finally:
        try:
            await retry_lr(lambda: app.bridge.call('masks_write', photo_id=pid, replace=masks, loose=True,
                                                   timeout=45), photo['file_name'])
            end = await app.stable_settings(pid)
        except Exception as exc:
            record('restore', {'restored_exact': False, 'error': str(exc)})
            print('KHÔNG khôi phục được mask, hãy xoá mask vừa ghi bằng tay:', exc)
            raise
        different = sorted(k for k in start.keys() | end.keys() if k not in start or k not in end
                           or start[k] != end[k])
        record('restore', {'restored_exact': not different, 'differing_keys': different})
        print('Khôi phục chính xác:', not different, different)


async def render_png(photo, name):
    path = await app.preview(photo, 512)
    try:
        rgb = load_image(path).rgb
        target = OUT / 's2' / f'{name}.png'
        target.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(np.uint8(np.clip(rgb * 255, 0, 255))).save(target)
        return rgb
    finally:
        path.unlink(missing_ok=True)


def crop_fields(settings):
    return {k: v for k, v in settings.items() if k in (
        'CropLeft', 'CropRight', 'CropTop', 'CropBottom', 'CropAngle', 'UprightVersion')
        or k.startswith('Perspective')}


async def run_s2(args):
    photo, start, path, data = await spike_start('s2')
    pid = photo['photo_id']
    # Upright runs with CropAngle back at 0; the gradient check runs last so no mask removal is needed.
    steps = [('CropAngle', 2), ('CropAngle', -2), ('CropAngle', 0)] + [
        ('PerspectiveUpright', n) for n in range(1, 6)] + [('PerspectiveUpright', 0), ('CropAngle', 2)]
    try:
        for index, (key, value) in enumerate(steps):
            started = time.monotonic()
            await ensure_selected(photo)
            result = await app.lr_set_settings({key: value})
            if result.get('error') or result.get('failed'):
                raise RuntimeError(str(result))
            current = await app.stable_settings(pid)
            base = await render_png(photo, f'{index}_{key}_{value}')
            values = {'key': key, 'value': value, 'settings': crop_fields(current)}
            if index == len(steps) - 1:
                await ensure_selected(photo)
                light = await app.add_light('linear', .5, .5, exposure=-4)
                if light.get('error'):
                    raise RuntimeError(str(light))
                alpha, quality = region_alpha(base, await render_png(photo, 'gradient'))
                values.update(gradient_band(alpha), gradient_alpha_quality=quality)
                Image.fromarray(np.uint8(np.clip(alpha * 255, 0, 255))).save(OUT / 's2' / 'gradient_alpha.png')
            record('setting', values, {'elapsed': (time.monotonic() - started) * 1000}, spike='s2')
            if not args.yes:
                input(f'Nhìn Lightroom sau {key} = {value}; nhấn Enter: ')
    finally:
        await spike_restore('s2', photo, start, path, data)


def gradient_band(alpha):
    """Midpoint and tilt of the alpha 0.5 band; the tilt shows whether add_light follows CropAngle."""
    points = np.argwhere((alpha >= .45) & (alpha <= .55))
    if not len(points):
        return {'gradient_midpoint_xy': None, 'gradient_band_angle_deg': None}
    y, x = np.median(points, axis=0)
    out = {'gradient_midpoint_xy': [float(x / max(alpha.shape[1] - 1, 1)), float(y / max(alpha.shape[0] - 1, 1))],
           'gradient_band_angle_deg': None}
    if len(points) > 10:
        _, _, vt = np.linalg.svd(points - points.mean(axis=0), full_matrices=False)
        dy, dx = vt[0]
        out['gradient_band_angle_deg'] = (float(np.degrees(np.arctan2(dy, dx))) + 90) % 180 - 90
    return out


def last_phase22_session(catalog, filename):
    matches = []
    for path in app.session.directory().glob('*.json'):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            rounds = (data.get('style') or {}).get('rounds') or []
            if (data.get('catalog_path') == catalog and data.get('file_name', '').lower() == filename.lower()
                    and not data.get('spike') and rounds and isinstance(rounds[-1].get('settings'), dict)):
                matches.append((data.get('started_at', 0), path, rounds[-1]['settings']))
        except (OSError, ValueError, TypeError, KeyError):
            continue
    return max(matches, key=lambda item: item[0]) if matches else None


async def run_s7(args):
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1':
        raise SystemExit('Set LRSM_TEST_ALLOW_WRITES=1 to enable writes')
    pairs = json.loads((Path(__file__).resolve().parents[1] / 'eval' / 'ref_pairs.json').read_text(encoding='utf-8'))
    info = await app.bridge.call('ping')
    for pair in pairs:
        found = last_phase22_session(info['catalog_path'], pair['photo'])
        if not found:
            record('missing', {'catalog_path': info['catalog_path'], 'pair': pair['id'],
                               'photo': pair['photo'], 'error': 'file phiên đã bị xoá'}, spike='s7')
            continue
        if not args.yes:
            input(f"Chọn {pair['photo']} trong Lightroom, sau đó nhấn Enter: ")
        if (await app.selected()).get('file_name', '').lower() != pair['photo'].lower():
            raise RuntimeError(f"Ảnh đang chọn không phải {pair['photo']}")
        record('pair', {'pair': pair['id']}, spike='s7')
        photo, start, path, data = await spike_start('s7')
        pid = photo['photo_id']
        values = found[2]
        masks = values.get('MaskGroupBasedCorrections')
        settings = {key: value for key, value in values.items()
                    if key != 'MaskGroupBasedCorrections' and value is not None}
        unknown = set(settings) - set(app.bridge.keys['keys'])
        if unknown:
            raise RuntimeError(f"Không thể áp dụng key không hỗ trợ: {sorted(unknown)}")
        try:
            render = await app.preview(photo, 512)
            try:
                start_lab = srgb_to_lab(load_image(render).rgb)
            finally:
                render.unlink(missing_ok=True)
            if settings:
                result = await app.bridge.set_settings(pid, settings)
                if result.get('failed'):
                    raise RuntimeError(str(result['failed']))
            if masks is not None:
                await app.bridge.call('masks_write', photo_id=pid, replace=masks, loose=True, timeout=45)
            await app.stable_settings(pid)
            render = await app.preview(photo, 512)
            try:
                final_lab = srgb_to_lab(load_image(render).rgb)
            finally:
                render.unlink(missing_ok=True)
            target = OUT / 's7' / (pair['id'] + '.npz')
            target.parent.mkdir(parents=True, exist_ok=True)
            arrays = {'start_lab': start_lab, 'final_lab': final_lab}
            regions_path = found[1].with_suffix('.regions.npz')
            if regions_path.exists():
                try:
                    regions = app.refs.load_regions(regions_path).get('regions') or {}
                    alpha = regions.get('subject')
                    if alpha is not None and alpha.shape == start_lab.shape[:2]:
                        arrays['subject_alpha'] = alpha
                except (OSError, ValueError, KeyError):
                    pass
            np.savez_compressed(target, **arrays)
            record('replay', {'pair': pair['id'], 'session_file': str(found[1]), 'output': str(target),
                              'settings': sorted(settings), 'subject_alpha': 'subject_alpha' in arrays}, spike='s7')
        finally:
            await spike_restore('s7', photo, start, path, data)



def require_writes():
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1':
        raise SystemExit('Set LRSM_TEST_ALLOW_WRITES=1 to enable writes')


async def spike_start(name):
    require_writes()
    info, photo = await app.bridge.call('ping'), await app.selected()
    pid = photo['photo_id']
    start = await app.bridge.call('get_settings', photo_id=pid)
    record('start', {'catalog_path': info['catalog_path'], 'photo': photo}, spike=name)
    if app.session.latest_style_open(info['catalog_path'], pid):
        raise RuntimeError('Close the active style session before running the spike')
    path, data = await app.open_session(info['catalog_path'], photo, start)
    if not data.get('snapshot_id'):
        raise RuntimeError('A Lightroom snapshot is required')
    data.setdefault('catalog_path', info['catalog_path'])
    data['spike'] = name  # s7 must not replay spike sessions as phase-22 results
    app.save_session(path, data)
    return photo, start, path, data


async def spike_restore(name, photo, start, path, data, final=True):
    pid = photo['photo_id']
    try:
        await retry_lr(lambda: app.bridge.call('snapshot_restore', photo_id=pid, snapshot_id=data['snapshot_id']),
                       photo['file_name'])
        end = await app.stable_settings(pid)
    except Exception as exc:
        record('restore', {'restored_exact': False, 'error': str(exc), 'final': final}, spike=name)
        print(f"KHÔNG khôi phục được {photo['file_name']}: {exc}. Áp snapshot StyleMatch mới nhất bằng tay.")
        raise
    different = sorted(k for k in start.keys() | end.keys() if k not in start or k not in end or start[k] != end[k])
    if final:
        close_sessions(path, data, not different)
    record('restore', {'restored_exact': not different, 'differing_keys': different, 'final': final}, spike=name)
    print('Khôi phục chính xác:', not different, different)


def close_sessions(path, data, exact):
    # Tools may rewrite our session file and open newer ones (drift); none may stay revertable, or a later
    # revert_last would re-apply spike edits. Ours stays 'done' (snapshot revert possible) if inexact.
    try:
        fresh = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        fresh = data
    fresh.update(status='reverted' if exact else 'done', spike=data.get('spike', True))
    app.save_session(path, fresh)
    if 'started_at' in data:
        for later_path, later in app.session.sessions_after(data['catalog_path'], data['photo_id'],
                                                           data['started_at']):
            later.update(status='reverted', spike=data.get('spike', True))
            app.save_session(later_path, later)


async def image(photo, name, spike, size=512):
    path = await app.preview(photo, size)
    try:
        rgb = load_image(path).rgb
        target = OUT / spike / (name + '.png')
        target.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(np.uint8(np.clip(rgb * 255, 0, 255))).save(target)
        return rgb
    finally:
        path.unlink(missing_ok=True)


def correction(components, **local):
    return {'What': 'Correction', 'CorrectionID': str(uuid.uuid4()).upper(),
            'CorrectionSyncID': uuid.uuid4().hex.upper(), 'CorrectionName': 'Spike', 'CorrectionActive': True,
            'CorrectionAmount': 1, 'CorrectionMasks': components, **local}


async def write_masks(photo, masks):
    return await app.bridge.call('masks_write', photo_id=photo['photo_id'], replace=masks, loose=True, timeout=120)


async def subject_entry(photo):
    result = await app.bridge.call('mask_create', photo_id=photo['photo_id'], kind='subject')
    settings = await app.stable_settings(photo['photo_id'])
    return copy.deepcopy(next(m for m in settings['MaskGroupBasedCorrections']
                              if m['CorrectionID'] == result['mask_id']))


def coverage(selected, subject):
    selected, subject = np.asarray(selected) > .5, np.asarray(subject) > .5
    person, background = subject.sum(), (~subject).sum()
    return {'person_pct': float(100 * (selected & subject).sum() / person) if person else None,
            'background_pct': float(100 * (selected & ~subject).sum() / background) if background else None}


def gain(start, end, select, slider):
    if not np.any(select):
        return None
    delta = end - start
    chroma = np.hypot(end[..., 1], end[..., 2]) - np.hypot(start[..., 1], start[..., 2])
    values = [float(np.median(delta[..., i][select])) for i in range(3)] + [float(np.median(chroma[select]))]
    return {'delta_lab_c': values, 'gain_lab_c': [v / slider for v in values], 'pixels': int(np.sum(select))}


def mask_limit(rows):
    best = None
    for row in sorted(rows, key=lambda r: r['n']):
        if sum(row['median_ms'].values()) > 15000:
            break
        best = row['n']
    return best


async def run_s3(args):
    photo, start, path, data = await spike_start('s3')
    try:
        base = start.get('MaskGroupBasedCorrections') or []
        subject = await subject_entry(photo)
        people = await app.mask_person(['facial_skin', 'body_skin'])
        current = await app.stable_settings(photo['photo_id'])
        ids = (people.get('masks') or {}).values()
        parts = [copy.deepcopy(m) for m in current.get('MaskGroupBasedCorrections', []) if m.get('CorrectionID') in ids]
        fallback = len(parts) != 2
        if fallback and 'PEOPLE_UNAVAILABLE' not in str(people):
            raise RuntimeError('People mask creation failed: ' + str(people))
        await write_masks(photo, base)
        ranges = []
        for kind, x in [('color', .5), ('luminance', .6)]:
            before = await app.bridge.call('get_settings', photo_id=photo['photo_id'])
            result = await app.mask_range(kind, x, .5)
            after = await app.stable_settings(photo['photo_id'])
            old = {m['CorrectionID'] for m in before.get('MaskGroupBasedCorrections') or []}
            made = [m for m in after.get('MaskGroupBasedCorrections') or [] if m['CorrectionID'] not in old]
            if not made:
                raise RuntimeError('Range mask creation failed: ' + str(result))
            ranges.append(copy.deepcopy(made[-1]))
        gradients = [correction([app.gradient_component('radial' if i % 2 else 'linear', .5, .5, .6, 0, 50, start)])
                     for i in range(7)]
        templates = [subject] + (gradients[:2] if fallback else parts) + ranges + gradients[2:]
        for m in templates:
            m['LocalExposure2012'] = -.1
        rows = []
        for n in (4, 6, 8, 10):
            samples = {'masks_write': [], 'render_preview': [], 'get_settings': []}
            masks = base + templates[:n]
            for run in range(3):
                for m in templates[:n]:
                    m['LocalExposure2012'] = -.1 - .01 * run  # a changed value each run defeats LR's cache
                tick = time.monotonic(); await write_masks(photo, masks)
                samples['masks_write'].append((time.monotonic() - tick) * 1000)
                tick = time.monotonic(); render = await app.preview(photo, 1024)
                samples['render_preview'].append((time.monotonic() - tick) * 1000)
                try:
                    target = OUT / 's3' / f'n{n}-{run}.png'
                    target.parent.mkdir(parents=True, exist_ok=True)
                    Image.fromarray(np.uint8(np.clip(load_image(render).rgb * 255, 0, 255))).save(target)
                finally:
                    render.unlink(missing_ok=True)
                tick = time.monotonic(); read = await app.bridge.call('get_settings', photo_id=photo['photo_id'])
                samples['get_settings'].append((time.monotonic() - tick) * 1000)
                record('run', {'n': n, 'run': run + 1}, {k: v[-1] for k, v in samples.items()}, spike='s3')
            row = {'n': n, 'median_ms': {k: statistics.median(v) for k, v in samples.items()},
                   'json_bytes': len(json.dumps(read.get('MaskGroupBasedCorrections') or [],
                                                ensure_ascii=False).encode('utf-8')), 'people_fallback': fallback}
            rows.append(row); record('measurement', row, row['median_ms'], spike='s3')
            await spike_restore('s3', photo, start, path, data, final=False)
        record('summary', {'MASK_LIMIT': mask_limit(rows), 'measurements': rows}, spike='s3')
        print('MASK_LIMIT:', mask_limit(rows), rows)
    finally:
        await spike_restore('s3', photo, start, path, data)


async def run_s4(args):
    photo, start, path, data = await spike_start('s4')
    folder = 's4/' + Path(photo['file_name']).stem  # one folder per photo, no renaming between runs
    try:
        base_masks = start.get('MaskGroupBasedCorrections') or []
        subject = await subject_entry(photo)
        component = copy.deepcopy(subject['CorrectionMasks'][0])
        await write_masks(photo, base_masks)
        base = await image(photo, 'base', folder)
        subject['LocalExposure2012'] = -1
        await write_masks(photo, base_masks + [subject])
        subject_alpha, _ = region_alpha(base, await image(photo, 'subject', folder))
        for variant in ('subtract', 'inverted'):
            part = copy.deepcopy(component)
            part.update(MaskBlendMode=1, MaskValue=0, MaskInverted=False)
            if variant == 'inverted':
                part.update(MaskBlendMode=0, MaskValue=1, MaskInverted=True)
                components = [part]
            else:
                whole = app.gradient_component('linear', .5, .5, 1, 0, 100, start)
                whole.update(FullX=2., FullY=.5, ZeroX=3., ZeroY=.5)
                components = [whole, part]
            entry = correction(components, LocalExposure2012=-1)
            try:
                await write_masks(photo, base_masks + [entry])
            except BridgeError as exc:
                record('variant', {'variant': variant, 'accepted': False, 'error': exc.as_dict()}, spike='s4')
                await write_masks(photo, base_masks)
                continue
            read = await app.stable_settings(photo['photo_id'])
            found = next((m for m in read.get('MaskGroupBasedCorrections', [])
                          if m.get('CorrectionID') == entry['CorrectionID']), None)
            alpha, quality = region_alpha(base, await image(photo, variant, folder))
            Image.fromarray(np.uint8(alpha * 255)).save(OUT / folder / (variant + '_alpha.png'))
            record('variant', {'variant': variant, 'accepted': bool(found and all(
                       any(all(c.get(k) == part[k] for k in ('What', 'MaskBlendMode', 'MaskValue', 'MaskInverted'))
                           for c in found.get('CorrectionMasks', [])) for part in components)),
                   'readback': found, 'subject_has_digest': 'MaskDigest' in component,
                   'ai_masks_pending': app.ai_pending(read), 'quality': quality, **coverage(alpha, subject_alpha)},
                   spike='s4')
            print(variant, coverage(alpha, subject_alpha))
    finally:
        await spike_restore('s4', photo, start, path, data)


async def run_s5(args):
    photo, start, path, data = await spike_start('s5')
    folder = 's5/' + Path(photo['file_name']).stem
    try:
        base_masks = start.get('MaskGroupBasedCorrections') or []
        subject = await subject_entry(photo)
        await write_masks(photo, base_masks)
        base = await image(photo, 'base', folder)
        subject['LocalExposure2012'] = -1
        await write_masks(photo, base_masks + [subject])
        subject_alpha, _ = region_alpha(base, await image(photo, 'subject', folder))
        lab = srgb_to_lab(base)
        select = app.style._skin(lab) & (subject_alpha > .5)
        points = np.argwhere(select)
        if not len(points):
            raise RuntimeError('No skin pixels detected within Subject')
        centre = np.median(points, axis=0)
        y, x = points[np.argmin(((points - centre) ** 2).sum(axis=1))] / np.maximum(np.array(select.shape) - 1, 1)
        within = {'kind': 'radial', 'x': float(x), 'y': float(y), 'size': .6, 'feather': 50}
        await write_masks(photo, base_masks)
        result = await app.mask_range('color', float(x), float(y), within=within)
        read = await app.stable_settings(photo['photo_id'])
        old = {m['CorrectionID'] for m in base_masks}
        ranges = [copy.deepcopy(m) for m in read.get('MaskGroupBasedCorrections', []) if m['CorrectionID'] not in old]
        if not ranges:
            raise RuntimeError('Skin range creation failed: ' + str(result))
        skin_range = ranges[-1]
        people = await app.mask_person(['facial_skin', 'body_skin'])
        ids = list((people.get('masks') or {}).values())
        if len(ids) != 2 and 'PEOPLE_UNAVAILABLE' not in str(people):
            raise RuntimeError('People mask creation failed: ' + str(people))
        if len(ids) != 2:
            ids = [skin_range['CorrectionID']]
        record('skin_selection', {'method': 'people' if len(ids) == 2 else 'range',
                                  'sample_xy': [float(x), float(y)], 'people': people}, spike='s5')

        # mask_set is the production path (phase 29b); People entries rewritten raw stayed inert (run 1: all 0).
        async def apply(params, name=None):
            for ident in ids:
                answer = await app.mask_set(ident, params)
                if answer.get('error'):
                    raise RuntimeError(str(answer))
            return await image(photo, name, folder) if name else None
        cover = region_alpha(base, await apply({'Exposure': -1}, 'skin_mask_dark'))[0] > .5
        await apply({'Exposure': 0})
        covered = select & cover
        record('skin_coverage', {'skin_pixels': int(select.sum()), 'covered_pixels': int(covered.sum())}, spike='s5')
        if not covered.any():
            covered = select
        for key, value in [('Temp', 20), ('Temp', -20), ('Tint', 20), ('Tint', -20),
                           ('Saturation', -20), ('Exposure', .2)]:
            end = srgb_to_lab(await apply({key: value}, f'{key}_{value}'))
            await apply({key: 0})
            result = gain(lab, end, covered, value)
            record('gain', {'parameter': key, 'value': value, 'measurement': result}, spike='s5')
            print(key, value, result)
        async def range_area(label):
            await write_masks(photo, base_masks)
            plain = await image(photo, label + '_base', folder)
            probe = copy.deepcopy(skin_range); probe['LocalExposure2012'] = -1
            await write_masks(photo, base_masks + [probe])
            alpha, quality = region_alpha(plain, await image(photo, label + '_range', folder))
            Image.fromarray(np.uint8(alpha * 255)).save(OUT / folder / (label + '_alpha.png'))
            return float((alpha > .5).mean() * 100), quality
        before, q1 = await range_area('before')
        await write_masks(photo, base_masks)
        key = 'Temperature' if photo.get('is_raw') else 'IncrementalTemperature'
        value = (start.get(key) or 0) + 20
        response = await app.bridge.set_settings(photo['photo_id'], {key: value})
        if response.get('failed'):
            raise RuntimeError(str(response))
        await app.stable_settings(photo['photo_id'])
        after, q2 = await range_area('after')
        record('coverage_drift', {'before_pct': before, 'after_pct': after,
               'change_pct': (after - before) / before * 100 if before else None,
               'global_key': key, 'global_value': value, 'quality': [q1, q2]}, spike='s5')
        print('Coverage:', before, after)
    finally:
        await spike_restore('s5', photo, start, path, data)


async def run_s6(args):
    require_writes()
    pair = next(p for p in json.loads((Path(__file__).resolve().parents[1] / 'eval' / 'ref_pairs.json')
                                      .read_text(encoding='utf-8')) if p['id'] == 'p5')
    if not args.yes:
        input(f"Chọn {pair['photo']} trong Lightroom rồi nhấn Enter: ")
    photo, start, path, data = await spike_start('s6')
    original = app.bridge.call
    try:
        if photo.get('file_name', '').lower() != pair['photo'].lower():
            raise RuntimeError('Ảnh đang chọn không phải ' + pair['photo'])
        async def logged(command, **kwargs):
            if command != 'region_render':
                return await original(command, **kwargs)
            tick = time.monotonic()
            try:
                result = await original(command, **kwargs)
                record('region_render', {'request': kwargs, 'result': result},
                       {'elapsed': (time.monotonic() - tick) * 1000, **result.get('timings_ms', {})}, spike='s6')
                return result
            except BaseException as exc:
                record('region_render', {'request': kwargs, 'error': exc.as_dict() if isinstance(exc, BridgeError)
                                         else str(exc)}, {'elapsed': (time.monotonic() - tick) * 1000}, spike='s6')
                raise
        app.bridge.call = logged
        for attempt in range(1, 4):
            before = await original('selection_state')
            tick = time.monotonic()
            try:
                result = await app.style_compare(pair['reference'], regions=['subject'], detail=True)
            finally:
                after = await original('selection_state')
                record('selection', {'attempt': attempt, 'before': before, 'after': after,
                       'file_format_extension': Path(photo.get('path') or photo['file_name']).suffix.lower(),
                       'is_raw': photo.get('is_raw')}, {'elapsed': (time.monotonic() - tick) * 1000}, spike='s6')
            result = jsonable(result)
            record('attempt', {'attempt': attempt, 'result': result}, spike='s6')
            print('S6 attempt', attempt, result)
            if 'SELECTION_FAILED' in str(result):
                break
            # Each attempt must start at round zero, including after a successful comparison.
            active = app.session.latest_style_open(data['catalog_path'], photo['photo_id'])
            await spike_restore('s6', photo, start, path, data, final=False)
            if active:
                active[1]['status'] = 'reverted'
                app.save_session(*active)
    finally:
        app.bridge.call = original
        await spike_restore('s6', photo, start, path, data)


async def main(args):
    global INTERACTIVE
    INTERACTIVE = not args.yes
    try:
        await {'s1': run_s1, 's2': run_s2, 's3': run_s3, 's4': run_s4,
               's5': run_s5, 's6': run_s6, 's7': run_s7}[args.spike](args)
    finally:
        await app.bridge.close()


if __name__ == '__main__':
    asyncio.run(main(parser().parse_args()))
