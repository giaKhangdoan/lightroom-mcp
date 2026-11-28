"""Spike (direction B): can the plugin write Point Color and Range masks on LrC 13.0.1?

Run on the test catalog with the photo selected in Develop and LRSM_TEST_ALLOW_WRITES=1.
The human first creates one of each by hand; the script dumps their structure, then tries to
modify them and to create them from scratch through the plugin, rendering after each write.
Everything is put back at the end.
"""
import asyncio
import copy
import json
import os
import re
import sys
import uuid
from pathlib import Path

import numpy as np

from lr_style_mcp import server as app
from lr_style_mcp.imaging import load_image

OUT = Path(__file__).with_name('out')


def brief(value, depth=0):
    """Mask/point-colour structure without the large pixel/stroke arrays."""
    if isinstance(value, dict):
        return {k: (f'<{len(v)} items>' if isinstance(v, list) and len(v) > 12 else brief(v, depth + 1))
                for k, v in value.items()}
    if isinstance(value, list):
        return [brief(v, depth + 1) for v in value[:6]]
    return value


# LocalPointColors strings: SrcHue, SrcSat, SrcLum, HueShift, SatScale, LumScale, RangeAmount, then Hue/Sat/Lum
# ranges (LowerNone, LowerFull, UpperFull, UpperNone). Shifts are stored on -1..1 (UI +30 -> ~0.30).
POINT_FIELDS = ['SrcHue', 'SrcSat', 'SrcLum', 'HueShift', 'SatScale', 'LumScale', 'RangeAmount']


def shift(entry, field, amount):
    """Change a Point Color field (internal -1..1 units), whether LR gives a dict or a comma string."""
    if isinstance(entry, dict):
        entry = dict(entry)
        entry[field] = max(-1.0, min(1.0, entry.get(field, 0) + amount))
        return entry
    values = [float(v) for v in entry.split(',')]
    index = POINT_FIELDS.index(field)
    values[index] = max(-1.0, min(1.0, values[index] + amount))
    return ', '.join(f'{v:.6f}' for v in values)


async def render(photo):
    path = await app.preview(photo)
    try:
        return load_image(path).rgb
    finally:
        path.unlink(missing_ok=True)


def diff(a, b):
    return round(float(np.abs(np.asarray(a, float) - np.asarray(b, float)).mean() * 255), 2)


async def main():
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1':
        sys.exit('Set LRSM_TEST_ALLOW_WRITES=1')
    OUT.mkdir(exist_ok=True)
    info = await app.bridge.call('ping')
    print('plugin', info.get('plugin_version'), flush=True)
    photo = await app.selected()
    pid = photo['photo_id']
    start = await app.bridge.call('get_settings', photo_id=pid)
    start_masks = start.get('MaskGroupBasedCorrections') or []
    start_points = start.get('PointColors') or []
    input('\nTrong Lightroom (Develop, ảnh đang chọn), làm tay 3 việc rồi nhấn Enter:\n'
          '  1. Color Mixer → Point Color: bấm ống hút, chấm vào sàn gạch đỏ, kéo Hue Shift = +30.\n'
          '  2. Masking → Create New Mask → Range → Color Range: chấm vào một cây cột gỗ;\n'
          '     trong mask đó kéo Saturation = -50, rồi ở mục Point Color của mask chấm vào cột, Hue Shift = -20.\n'
          '  3. Masking → Create New Mask (mask MỚI, không Add vào mask cũ) → Range → Luminance Range\n'
          '     (giữ mặc định), kéo Exposure = -0.50. Panel Masks phải có 2 mask.\n'
          'Nhấn Enter khi xong: ')
    manual = await app.bridge.call('get_settings', photo_id=pid)
    (OUT / 'point_color_manual.json').write_text(json.dumps(manual, ensure_ascii=False, indent=1), encoding='utf-8')
    points = manual.get('PointColors') or []
    masks = manual.get('MaskGroupBasedCorrections') or []
    print('\nPointColors:', json.dumps(points, ensure_ascii=False)[:600])
    keys = sorted(k for k in manual if re.search(r'point|range', k, re.I))
    print('keys with point/range:', keys)
    for i, entry in enumerate(masks):
        print(f'\nmask[{i}]:', json.dumps(brief(entry), ensure_ascii=False)[:1500])
    results = {}
    base = await render(photo)
    try:
        # W1: change the global Point Color written by hand.
        if points:
            changed = [shift(points[0], 'HueShift', -.4)] + list(points[1:])
            result = await app.bridge.call('point_colors_write', photo_id=pid, value=changed)
            results['W1 global point colour edit'] = {**result, 'render_change': diff(base, await render(photo))}
            # W4: global Point Color from scratch (clear, then write the entry back).
            await app.bridge.call('point_colors_write', photo_id=pid, value=[])
            cleared = await render(photo)
            result = await app.bridge.call('point_colors_write', photo_id=pid, value=points)
            results['W4 global point colour from scratch'] = {**result,
                                                               'render_change': diff(cleared, await render(photo))}
        else:
            results['W1 global point colour edit'] = 'no PointColors key after the manual step'
        new_masks = [m for m in masks if m.get('CorrectionID') not in {x.get('CorrectionID') for x in start_masks}]
        if new_masks:
            # W2: edit the hand-made range masks (local Saturation/Exposure and their point colours).
            edited = copy.deepcopy(masks)
            for entry in edited:
                if entry in start_masks:
                    continue
                for key in list(entry):
                    if key in ('LocalSaturation', 'CorrectionSaturation') and isinstance(entry[key], (int, float)):
                        entry[key] = -entry[key]
                    if key in ('LocalExposure2012', 'LocalExposure') and isinstance(entry[key], (int, float)):
                        entry[key] = -entry[key]
                    if re.search('point', key, re.I) and isinstance(entry[key], list) and entry[key]:
                        entry[key] = [shift(entry[key][0], 'HueShift', .4)] + entry[key][1:]
            before = await render(photo)
            result = await app.bridge.call('masks_write', photo_id=pid, replace=edited, timeout=45)
            after = await app.bridge.call('get_settings', photo_id=pid)
            results['W2 edit range masks'] = {**result, 'render_change': diff(before, await render(photo)),
                                              'readback_equal': after.get('MaskGroupBasedCorrections') == edited}
            input('\nKiểm tra panel Masking: Saturation/Exposure của 2 mask Range đã đổi dấu, Point Color của mask màu '
                  'đổi Hue Shift. Nhấn Enter: ')
            # W3: create range masks from scratch: start array + clones of the hand-made ones with new ids.
            await app.bridge.call('masks_write', photo_id=pid, replace=start_masks, timeout=45)
            empty = await render(photo)
            clones = copy.deepcopy(new_masks)
            for entry in clones:
                entry['CorrectionID'] = str(uuid.uuid4()).upper()
            result = await app.bridge.call('masks_write', photo_id=pid, replace=start_masks + clones, timeout=45)
            results['W3 create range masks from scratch'] = {**result, 'render_change': diff(empty, await render(photo))}
            input('\nKiểm tra panel Masking: có lại 2 mask Range (do script tạo, id mới) và ảnh đổi như lúc làm tay. '
                  'Nhấn Enter: ')
        else:
            results['W2/W3'] = 'no new masks after the manual step'
    finally:
        await app.bridge.call('masks_write', photo_id=pid, replace=start_masks, timeout=45)
        await app.bridge.call('point_colors_write', photo_id=pid, value=start_points)
        end = await app.bridge.call('get_settings', photo_id=pid)
        results['restored'] = ((end.get('MaskGroupBasedCorrections') or []) == start_masks
                               and (end.get('PointColors') or []) == start_points)
        print('\nRESULTS', json.dumps(results, ensure_ascii=False, indent=1), flush=True)
        (OUT / 'point_color_results.json').write_text(json.dumps(results, ensure_ascii=False, indent=1),
                                                     encoding='utf-8')
        await app.bridge.close()


if __name__ == '__main__':
    asyncio.run(main())
