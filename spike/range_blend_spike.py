"""Spike: decode mask-component blend modes on LrC 13.0.1 (Luminance Range units already decoded).

Select calibration/chart.tif in Develop, set LRSM_TEST_ALLOW_WRITES=1. Automatic, ~1 minute, restores at the end.
A top gradient is combined with a left gradient using MaskBlendMode 1..3 and MaskValue 1/0; which quadrant darkens
tells add / intersect / subtract. A readback mismatch is recorded (its message shows what LR normalised).
Luminance Range (2026-11-29): LumRange is L*/100 (centre .3 -> L 32.5, .5 -> L 53, .8 -> L 82).
Raw data -> spike/out/range_blend.json.
"""
import asyncio
import json
import os
import sys
import uuid
from pathlib import Path

import numpy as np

from lr_style_mcp import server as app
from lr_style_mcp.bridge import BridgeError
from lr_style_mcp.imaging import load_image

OUT = Path(__file__).with_name('out')
QUADS = {'top_left': ((.05, .3), (.05, .3)), 'top_right': ((.05, .3), (.7, .95)),
         'bottom_left': ((.7, .95), (.05, .3)), 'bottom_right': ((.7, .95), (.7, .95))}


def luma(rgb):
    return np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4) @ np.array([.2126, .7152, .0722])


async def render(photo):
    path = await app.preview(photo)
    try:
        return load_image(path).rgb.astype(np.float64)
    finally:
        path.unlink(missing_ok=True)


def component(blend, value, **fields):
    return {'What': 'Mask/Gradient', 'MaskID': str(uuid.uuid4()).upper(), 'MaskSyncID': uuid.uuid4().hex.upper(),
            'MaskName': 'Gradient', 'MaskActive': True, 'MaskInverted': False, 'MaskValue': value,
            'MaskBlendMode': blend, **fields}


def entry(components):
    return {'What': 'Correction', 'CorrectionID': str(uuid.uuid4()).upper(), 'CorrectionSyncID': uuid.uuid4().hex.upper(),
            'CorrectionName': 'spike', 'CorrectionActive': True, 'CorrectionAmount': 1, 'LocalExposure2012': -.5,
            'CorrectionMasks': components}


async def main():
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1':
        sys.exit('Set LRSM_TEST_ALLOW_WRITES=1')
    photo = await app.selected()
    if 'chart' not in photo.get('file_name', '').lower():
        sys.exit(f"Chọn calibration/chart.tif trong Develop (đang chọn {photo.get('file_name')})")
    pid = photo['photo_id']
    start = await app.bridge.call('get_settings', photo_id=pid)
    start_masks = start.get('MaskGroupBasedCorrections') or []
    data = {'blend': []}
    top = dict(FullX=.5, FullY=0., ZeroX=.5, ZeroY=.6)
    left = dict(FullX=0., FullY=.5, ZeroX=.6, ZeroY=.5)
    try:
        await app.bridge.call('masks_write', photo_id=pid, replace=[], timeout=45)
        base = await render(photo)
        h, w = base.shape[:2]
        for blend, value in [(0, 1)] + [(b, v) for b in (1, 2, 3) for v in (1, 0)]:
            await app.bridge.call('masks_write', photo_id=pid, replace=[], timeout=45)
            try:
                await app.bridge.call('masks_write', photo_id=pid, timeout=45,
                                      append=entry([component(0, 1, **top), component(blend, value, **left)]))
            except BridgeError as exc:
                data['blend'].append({'MaskBlendMode': blend, 'MaskValue': value, 'error': exc.message})
                print('blend', blend, 'value', value, 'ERROR', exc.message, flush=True)
                continue
            after = await render(photo)
            quads = {}
            for name, (ys, xs) in QUADS.items():
                region = (slice(int(ys[0] * h), int(ys[1] * h)), slice(int(xs[0] * w), int(xs[1] * w)))
                quads[name] = round(float(1 - luma(after[region]).mean() / max(luma(base[region]).mean(), 1e-4)), 2)
            data['blend'].append({'MaskBlendMode': blend, 'MaskValue': value, **quads})
            print('blend', blend, 'value', value, quads, flush=True)
    finally:
        await app.bridge.call('masks_write', photo_id=pid, replace=start_masks, timeout=45)
        end = await app.bridge.call('get_settings', photo_id=pid)
        data['restored'] = (end.get('MaskGroupBasedCorrections') or []) == start_masks
        (OUT / 'range_blend.json').write_text(json.dumps(data, indent=1), encoding='utf-8')
        print('restored:', data['restored'], '-> spike/out/range_blend.json', flush=True)
        await app.bridge.close()


if __name__ == '__main__':
    asyncio.run(main())
