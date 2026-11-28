"""Spike: decode the sample-colour numbers of Color Range masks and Point Color on LrC 13.0.1.

Writes many masks / point colours with chosen sample numbers and a strong darkening, renders, and
records which base-render colours got darkened. No manual clicks. Needs spike/out/point_color_manual.json
(from point_color_spike.py), the photo selected in Develop and LRSM_TEST_ALLOW_WRITES=1.
Everything is restored at the end; raw data goes to spike/out/color_decode.json for fitting.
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


def linear(rgb):
    return np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)


def luma(rgb):
    return linear(rgb) @ np.array([.2126, .7152, .0722])


async def render(photo):
    path = await app.preview(photo)
    try:
        return load_image(path).rgb.astype(np.float64)
    finally:
        path.unlink(missing_ok=True)


def selection(base, after):
    """Fraction each pixel was darkened (0 = untouched, 1 = the full -2 EV)."""
    ratio = luma(after) / np.maximum(luma(base), 1e-4)
    return np.clip((1 - ratio) / .75, 0, 1)


def summary(base, lab, sel):
    weight = sel.ravel()
    total = float(weight.sum())
    if total < 20:
        return {'selected_px': total}
    w = weight / total
    rgb = base.reshape(-1, 3)
    return {'selected_px': round(total, 1), 'share': round(float((sel > .5).mean()), 4),
            'srgb': (w @ rgb).round(4).tolist(), 'linear': (w @ linear(rgb)).round(4).tolist(),
            'lab': (w @ lab.reshape(-1, 3)).round(2).tolist(),
            'srgb_p10_p90': np.percentile(rgb[weight > .5], [10, 90], axis=0).round(3).tolist()
            if (weight > .5).sum() > 20 else None}


def fresh_ids(entry):
    entry['CorrectionID'] = str(uuid.uuid4()).upper()
    entry['CorrectionSyncID'] = uuid.uuid4().hex.upper()
    for mask in entry['CorrectionMasks']:
        mask['MaskID'] = str(uuid.uuid4()).upper()
        mask['MaskSyncID'] = uuid.uuid4().hex.upper()
    return entry


async def main():
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1':
        sys.exit('Set LRSM_TEST_ALLOW_WRITES=1')
    manual = json.loads((OUT / 'point_color_manual.json').read_text(encoding='utf-8'))
    color_template = next(m for m in manual['MaskGroupBasedCorrections']
                          if m['CorrectionMasks'][0]['CorrectionRangeMask'].get('Type') == 1)
    point_template = manual['PointColors'][0]
    photo = await app.selected()
    pid = photo['photo_id']
    start = await app.bridge.call('get_settings', photo_id=pid)
    start_masks = start.get('MaskGroupBasedCorrections') or []
    start_points = start.get('PointColors') or []
    data = {'colour_range': [], 'point_colour': []}
    try:
        await app.bridge.call('masks_write', photo_id=pid, replace=[], timeout=45)
        await app.bridge.call('point_colors_write', photo_id=pid, value=[])
        base = await render(photo)
        lab = srgb_to_lab(base)
        data['base_shape'] = list(base.shape)
        # Colour Range: sample numbers on a grid; also one pair that differs only in x,y.
        grid = list(itertools.product([.25, .45, .65, .85], [.35, .45, .55], [.35, .45, .55]))
        tests = [(c, (.5, .5)) for c in grid] + [((.487871, .435237, .461264), (.187243, .463649)),
                                                  ((.487871, .435237, .461264), (.8, .2))]
        for i, (c, (x, y)) in enumerate(tests):
            entry = fresh_ids(copy.deepcopy(color_template))
            entry.pop('LocalPointColors', None)
            entry.update(LocalSaturation=0, LocalExposure2012=-.5, CorrectionReferenceX=x, CorrectionReferenceY=y)
            entry['CorrectionMasks'][0]['CorrectionRangeMask']['PointModels'] = [
                f'{c[0]:.6f} {c[1]:.6f} {c[2]:.6f} {x:.6f} {y:.6f} 0']
            write = await app.bridge.call('masks_write', photo_id=pid, replace=[entry], timeout=45)
            row = {'sample': c, 'xy': [x, y], 'write': write.get('ok'),
                   **summary(base, lab, selection(base, await render(photo)))}
            data['colour_range'].append(row)
            print('range', i, row.get('sample'), row.get('xy'), row.get('selected_px'), row.get('srgb'), flush=True)
        await app.bridge.call('masks_write', photo_id=pid, replace=[], timeout=45)
        # Point Color: SrcHue around the wheel, then Sat/Lum variations; LumScale -1 darkens the matched colour.
        tests = [(h, .45, .25) for h in np.arange(0, 1, 1 / 12)] + [
            (h, s, l) for h in (.05, .55) for s, l in ((.15, .25), (.8, .25), (.45, .08), (.45, .6))]
        for i, (h, s, l) in enumerate(tests):
            entry = dict(copy.deepcopy(point_template), SrcHue=float(h), SrcSat=s, SrcLum=l,
                         HueShift=0, SatScale=0, LumScale=-1)
            write = await app.bridge.call('point_colors_write', photo_id=pid, value=[entry])
            row = {'sample': [round(float(h), 4), s, l], 'write': write.get('ok'),
                   **summary(base, lab, selection(base, await render(photo)))}
            data['point_colour'].append(row)
            print('point', i, row['sample'], row.get('selected_px'), row.get('srgb'), flush=True)
    finally:
        await app.bridge.call('masks_write', photo_id=pid, replace=start_masks, timeout=45)
        await app.bridge.call('point_colors_write', photo_id=pid, value=start_points)
        end = await app.bridge.call('get_settings', photo_id=pid)
        data['restored'] = ((end.get('MaskGroupBasedCorrections') or []) == start_masks
                            and (end.get('PointColors') or []) == start_points)
        (OUT / 'color_decode.json').write_text(json.dumps(data, indent=1), encoding='utf-8')
        print('restored:', data['restored'], '→ spike/out/color_decode.json', flush=True)
        await app.bridge.close()


if __name__ == '__main__':
    asyncio.run(main())
