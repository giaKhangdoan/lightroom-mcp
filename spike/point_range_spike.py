"""Spike: does global Point Color select by absolute HueRange/SatRange/LumRange (SrcHue ignored)?

Select calibration/chart.tif in Develop, LRSM_TEST_ALLOW_WRITES=1. ~20 renders, about a minute, restores at the end.
Each test keeps two of the three ranges wide open and sweeps a narrow band of the third; LumScale -1 darkens what is
selected. Raw data -> spike/out/point_range.json.
"""
import asyncio
import copy
import json
import os
import sys
from pathlib import Path

import numpy as np

from chart_decode_spike import band, luma, patch_means, patches
from lr_style_mcp import server as app
from lr_style_mcp.imaging import load_image, srgb_to_lab

OUT = Path(__file__).with_name('out')
WIDE = {'LowerNone': 0., 'LowerFull': 0., 'UpperFull': 1., 'UpperNone': 1.}


async def render(photo):
    path = await app.preview(photo)
    try:
        return load_image(path).rgb.astype(np.float64)
    finally:
        path.unlink(missing_ok=True)


async def main():
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1':
        sys.exit('Set LRSM_TEST_ALLOW_WRITES=1')
    manual = json.loads((OUT / 'point_color_manual.json').read_text(encoding='utf-8'))
    template = manual['PointColors'][0]
    photo = await app.selected()
    if 'chart' not in photo.get('file_name', '').lower():
        sys.exit(f"Chọn calibration/chart.tif trong Develop (đang chọn {photo.get('file_name')})")
    pid = photo['photo_id']
    start = await app.bridge.call('get_settings', photo_id=pid)
    start_points = start.get('PointColors') or []
    boxes = patches()
    data = {'patches': [b[0] for b in boxes], 'tests': []}
    try:
        await app.bridge.call('point_colors_write', photo_id=pid, value=[])
        base = patch_means(await render(photo), boxes)
        data['base_lab'] = np.round(srgb_to_lab(base[None])[0], 2).tolist()
        tests = [('hue', c) for c in np.arange(0, 1, 1 / 12)] + [('sat', c) for c in (.1, .3, .5, .7)] + \
                [('lum', c) for c in (.2, .4, .6, .8)]
        for axis, centre in tests:
            ranges = {'HueRange': WIDE, 'SatRange': WIDE, 'LumRange': WIDE}
            ranges[{'hue': 'HueRange', 'sat': 'SatRange', 'lum': 'LumRange'}[axis]] = band(float(centre), .06, .06)
            entry = dict(copy.deepcopy(template), HueShift=0, SatScale=0, LumScale=-1, **ranges)
            write = await app.bridge.call('point_colors_write', photo_id=pid, value=[entry])
            after = patch_means(await render(photo), boxes)
            dark = 1 - luma(after) / np.maximum(luma(base), 1e-4)
            dark[0] = 0  # black patch: ratio is meaningless
            data['tests'].append({'axis': axis, 'centre': round(float(centre), 3), 'write_ok': write.get('ok'),
                                  'dark': np.round(dark, 3).tolist()})
            top = np.argsort(dark)[::-1][:4]
            print(axis, round(float(centre), 3), write.get('ok'),
                  [(boxes[i][0], round(float(dark[i]), 2)) for i in top], flush=True)
    finally:
        await app.bridge.call('point_colors_write', photo_id=pid, value=start_points)
        end = await app.bridge.call('get_settings', photo_id=pid)
        data['restored'] = (end.get('PointColors') or []) == start_points
        (OUT / 'point_range.json').write_text(json.dumps(data), encoding='utf-8')
        print('restored:', data['restored'], '-> spike/out/point_range.json', flush=True)
        await app.bridge.close()


if __name__ == '__main__':
    asyncio.run(main())
