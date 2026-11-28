"""Spike: decode Color Range / Point Color sample numbers on the calibration chart (known patches).

Select calibration/chart.tif in Develop, set LRSM_TEST_ALLOW_WRITES=1. Needs spike/out/point_color_manual.json.
For each written sample the script records, per chart patch, how much the patch was darkened.
No manual clicks; ~5 minutes; everything restored; raw data -> spike/out/chart_decode.json.
"""
import asyncio
import copy
import itertools
import json
import os
import sys
import uuid
from pathlib import Path

import numpy as np

from lr_style_mcp import server as app
from lr_style_mcp.imaging import load_image, srgb_to_lab

OUT = Path(__file__).with_name('out')
CHART_W, CHART_H = 480, 600


def patches():
    """(name, x0, y0, x1, y1) in chart pixels, matching calibration/make_chart.write_chart."""
    out = [(f'grey{i}', i * CHART_W // 11, 0, (i + 1) * CHART_W // 11, 300) for i in range(11)]
    for row, (lightness, chroma) in enumerate((l, c) for l in (30, 55, 80) for c in (20, 40)):
        for hue in range(24):
            out.append((f'L{lightness}C{chroma}h{hue * 15}', hue * 20, 300 + row * 50, (hue + 1) * 20,
                        350 + row * 50))
    return out


def patch_means(image, boxes):
    h, w = image.shape[:2]
    values = []
    for _, x0, y0, x1, y1 in boxes:
        # inner 60% of each patch, in render pixels
        a, b = x0 + .2 * (x1 - x0), x1 - .2 * (x1 - x0)
        c, d = y0 + .2 * (y1 - y0), y1 - .2 * (y1 - y0)
        values.append(image[int(c / CHART_H * h):int(d / CHART_H * h), int(a / CHART_W * w):int(b / CHART_W * w)]
                      .reshape(-1, 3).mean(0))
    return np.array(values)


def luma(rgb):
    return np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4) @ np.array([.2126, .7152, .0722])


async def render(photo):
    path = await app.preview(photo)
    try:
        return load_image(path).rgb.astype(np.float64)
    finally:
        path.unlink(missing_ok=True)


def fresh_ids(entry):
    entry['CorrectionID'] = str(uuid.uuid4()).upper()
    entry['CorrectionSyncID'] = uuid.uuid4().hex.upper()
    for mask in entry['CorrectionMasks']:
        mask['MaskID'] = str(uuid.uuid4()).upper()
        mask['MaskSyncID'] = uuid.uuid4().hex.upper()
    return entry


def band(centre, half, feather):
    lo, hi = max(0., centre - half), min(1., centre + half)
    return {'LowerNone': max(0., lo - feather), 'LowerFull': lo, 'UpperFull': hi, 'UpperNone': min(1., hi + feather)}


async def main():
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1':
        sys.exit('Set LRSM_TEST_ALLOW_WRITES=1')
    manual = json.loads((OUT / 'point_color_manual.json').read_text(encoding='utf-8'))
    color_template = next(m for m in manual['MaskGroupBasedCorrections']
                          if m['CorrectionMasks'][0]['CorrectionRangeMask'].get('Type') == 1)
    point_template = manual['PointColors'][0]
    photo = await app.selected()
    if 'chart' not in photo.get('file_name', '').lower():
        sys.exit(f"Chọn calibration/chart.tif trong Develop (đang chọn {photo.get('file_name')})")
    pid = photo['photo_id']
    start = await app.bridge.call('get_settings', photo_id=pid)
    start_masks = start.get('MaskGroupBasedCorrections') or []
    start_points = start.get('PointColors') or []
    boxes = patches()
    data = {'patches': [b[0] for b in boxes], 'colour_range': [], 'point_colour': [], 'point_lum': []}

    async def measure(kind, sample, **extra):
        after = patch_means(await render(photo), boxes)
        dark = 1 - luma(after) / np.maximum(luma(base), 1e-4)
        data[kind].append({'sample': sample, **extra, 'dark': np.round(dark, 3).tolist()})
        top = np.argsort(dark)[::-1][:3]
        print(kind, sample, [(boxes[i][0], round(float(dark[i]), 2)) for i in top], flush=True)

    try:
        await app.bridge.call('masks_write', photo_id=pid, replace=[], timeout=45)
        await app.bridge.call('point_colors_write', photo_id=pid, value=[])
        base_img = await render(photo)
        base = patch_means(base_img, boxes)
        data['base_srgb'] = np.round(base, 4).tolist()
        data['base_lab'] = np.round(srgb_to_lab(base[None])[0], 2).tolist()
        levels = [.3, .43, .57, .7]
        for c in itertools.product([.35, .55, .75, .9], levels, levels):
            entry = fresh_ids(copy.deepcopy(color_template))
            entry.pop('LocalPointColors', None)
            entry.update(LocalSaturation=0, LocalExposure2012=-.5, CorrectionReferenceX=.5, CorrectionReferenceY=.5)
            rng = entry['CorrectionMasks'][0]['CorrectionRangeMask']
            rng['ColorAmount'] = .25
            rng['PointModels'] = [f'{c[0]:.6f} {c[1]:.6f} {c[2]:.6f} 0.500000 0.500000 0']
            await app.bridge.call('masks_write', photo_id=pid, replace=[entry], timeout=45)
            await measure('colour_range', list(c))
        await app.bridge.call('masks_write', photo_id=pid, replace=[], timeout=45)
        for hue, sat in itertools.product(np.arange(0, 1, 1 / 24), (.25, .55)):
            entry = dict(copy.deepcopy(point_template), SrcHue=float(hue), SrcSat=sat, SrcLum=.2,
                         HueShift=0, SatScale=0, LumScale=-1,
                         SatRange=band(sat, .1, .08), LumRange={'LowerNone': 0, 'LowerFull': 0,
                                                                 'UpperFull': 1, 'UpperNone': 1})
            await app.bridge.call('point_colors_write', photo_id=pid, value=[entry])
            await measure('point_colour', [round(float(hue), 4), sat, .2])
        for lum in (.1, .25, .4, .55, .7, .85):
            entry = dict(copy.deepcopy(point_template), SrcHue=0., SrcSat=0., SrcLum=lum ** 2.2,
                         HueShift=0, SatScale=0, LumScale=-1, SatRange=band(0, .08, .08),
                         LumRange=band(lum, .05, .05))
            await app.bridge.call('point_colors_write', photo_id=pid, value=[entry])
            await measure('point_lum', [0, 0, lum])
    finally:
        await app.bridge.call('masks_write', photo_id=pid, replace=start_masks, timeout=45)
        await app.bridge.call('point_colors_write', photo_id=pid, value=start_points)
        end = await app.bridge.call('get_settings', photo_id=pid)
        data['restored'] = ((end.get('MaskGroupBasedCorrections') or []) == start_masks
                            and (end.get('PointColors') or []) == start_points)
        (OUT / 'chart_decode.json').write_text(json.dumps(data), encoding='utf-8')
        print('restored:', data['restored'], '-> spike/out/chart_decode.json', flush=True)
        await app.bridge.close()


if __name__ == '__main__':
    asyncio.run(main())
