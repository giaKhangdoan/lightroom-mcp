"""Spike: clone a hand-made People part mask and change MaskSubCategoryID — does LR rebuild the new part?

Precondition: the selected photo already has a People mask made by hand (e.g. "Person 1 - Facial Skin"),
LRSM_TEST_ALLOW_WRITES=1. Each clone darkens its part (-1 EV); the script saves overlays of what changed to
spike/out/people/ and restores the original masks at the end. Category ids from the dump: 2 facial skin,
4 body skin, 5 hair, 6 lips, 11 clothes (1 and 3 are guesses).
"""
import asyncio
import copy
import json
import os
import sys
import uuid
from pathlib import Path

import numpy as np
from PIL import Image

from lr_style_mcp import server as app
from lr_style_mcp.bridge import BridgeError
from lr_style_mcp.imaging import load_image

OUT = Path(__file__).with_name('out') / 'people'


def luma(rgb):
    return np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4) @ np.array([.2126, .7152, .0722])


async def render(photo):
    path = await app.preview(photo, 512)
    try:
        return load_image(path).rgb.astype(np.float64)
    finally:
        path.unlink(missing_ok=True)


def clone(template, category, keep_digest):
    entry = copy.deepcopy(template)
    entry.update(CorrectionID=str(uuid.uuid4()).upper(), CorrectionSyncID=uuid.uuid4().hex.upper(),
                 CorrectionName=f'clone {category}', LocalExposure2012=-.25)
    part = entry['CorrectionMasks'][0]
    part.update(MaskID=str(uuid.uuid4()).upper(), MaskSyncID=uuid.uuid4().hex.upper(), MaskSubCategoryID=category,
                MaskName=f'Person 1 - part {category}')
    if not keep_digest:
        part.pop('MaskDigest', None)
    entry['CorrectionMasks'] = [part]
    return entry


async def main():
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1':
        sys.exit('Set LRSM_TEST_ALLOW_WRITES=1')
    OUT.mkdir(parents=True, exist_ok=True)
    photo = await app.selected()
    pid = photo['photo_id']
    start = await app.bridge.call('get_settings', photo_id=pid)
    start_masks = start.get('MaskGroupBasedCorrections') or []
    template = next((m for m in start_masks if m['CorrectionMasks'][0].get('What') == 'Mask/Image'
                     and m['CorrectionMasks'][0].get('MaskSubCategoryID') is not None), None)
    if template is None:
        sys.exit('Tạo tay một mask People (ví dụ Facial Skin) trên ảnh đang chọn trước khi chạy.')
    results = []
    try:
        base = await render(photo)
        Image.fromarray(np.uint8(base * 255)).save(OUT / '00_base.jpg', quality=85)
        for category, keep in [(6, False), (6, True), (5, False), (11, False), (4, False), (1, False), (3, False)]:
            entry = clone(template, category, keep)
            await app.bridge.call('masks_write', photo_id=pid, replace=start_masks, timeout=45)
            try:
                await app.bridge.call('masks_write', photo_id=pid, append=entry, timeout=45)
                note = 'ok'
            except BridgeError as exc:
                note = exc.message
            await asyncio.sleep(3)  # LR may build the AI part asynchronously
            stored = next((m for m in (await app.bridge.call('get_settings', photo_id=pid)).get(
                'MaskGroupBasedCorrections') or [] if m.get('CorrectionID') == entry['CorrectionID']), None)
            after = await render(photo)
            dark = np.clip((1 - luma(after) / np.maximum(luma(base), 1e-4)) / .5, 0, 1)
            tint = .7 * dark[..., None]
            Image.fromarray(np.uint8(np.clip(base * (1 - tint) + tint * [1, .1, .1], 0, 1) * 255)).save(
                OUT / f'cat{category}_{"keep" if keep else "nodigest"}.jpg', quality=85)
            ys, xs = np.nonzero(dark > .3)
            row = {'category': category, 'keep_digest': keep, 'write': note,
                   'stored_digest': stored and stored['CorrectionMasks'][0].get('MaskDigest'),
                   'changed_pct': round(float((dark > .3).mean()) * 100, 2),
                   'bbox': [round(float(xs.min() / dark.shape[1]), 2), round(float(ys.min() / dark.shape[0]), 2),
                            round(float(xs.max() / dark.shape[1]), 2), round(float(ys.max() / dark.shape[0]), 2)]
                   if len(xs) else None}
            results.append(row)
            print(row, flush=True)
    finally:
        await app.bridge.call('masks_write', photo_id=pid, replace=start_masks, timeout=45)
        end = await app.bridge.call('get_settings', photo_id=pid)
        print('restored:', (end.get('MaskGroupBasedCorrections') or []) == start_masks, '-> spike/out/people/',
              flush=True)
        (OUT / 'results.json').write_text(json.dumps(results, indent=1), encoding='utf-8')
        await app.bridge.close()


if __name__ == '__main__':
    asyncio.run(main())
