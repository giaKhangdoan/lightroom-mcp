"""Spike: write People part masks without MaskDigest, let LR rebuild them after one "Update" click.

Run 1 (2026-11-29): a clone keeping the old MaskDigest reuses the old part's pixels; without MaskDigest LR
accepts the entry, shows "Some AI masks need to be updated" and normalises CorrectionReference to 0.5.
Precondition: the selected photo has one People mask made by hand; LRSM_TEST_ALLOW_WRITES=1.
Overlays of each rebuilt part -> spike/out/people/; original masks restored at the end.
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
# Known from the dump: 2 facial skin, 4 body skin, 5 hair, 6 lips, 11 clothes; the others are guesses.
CATEGORIES = [6, 5, 11, 4, 1, 3, 7, 8, 9, 10]


def luma(rgb):
    return np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4) @ np.array([.2126, .7152, .0722])


async def render(photo):
    path = await app.preview(photo, 512)
    try:
        return load_image(path).rgb.astype(np.float64)
    finally:
        path.unlink(missing_ok=True)


def clone(template, category):
    entry = copy.deepcopy(template)
    entry.update(CorrectionID=str(uuid.uuid4()).upper(), CorrectionSyncID=uuid.uuid4().hex.upper(),
                 CorrectionName=f'part {category}', LocalExposure2012=0, CorrectionReferenceX=.5,
                 CorrectionReferenceY=.5)
    part = entry['CorrectionMasks'][0]
    part.update(MaskID=str(uuid.uuid4()).upper(), MaskSyncID=uuid.uuid4().hex.upper(), MaskSubCategoryID=category,
                MaskName=f'Person 1 - part {category}')
    part.pop('MaskDigest', None)
    part.pop('ModelVersion', None)  # LR drops it on masks it must rebuild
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
        clones = [clone(template, c) for c in CATEGORIES]
        try:
            await app.bridge.call('masks_write', photo_id=pid, replace=start_masks + clones, loose=True, timeout=45)
            print('write: ok', flush=True)
        except BridgeError as exc:
            print('write:', exc.message, flush=True)
        input('\nTrong Lightroom bấm "Update" ở thông báo "Some AI masks need to be updated" (nếu có), đợi xử lý '
              'xong rồi nhấn Enter: ')
        current = (await app.bridge.call('get_settings', photo_id=pid)).get('MaskGroupBasedCorrections') or []
        ids = {c['CorrectionID']: c for c in clones}
        for entry in [m for m in current if m.get('CorrectionID') in ids]:
            part = entry['CorrectionMasks'][0]
            category = part.get('MaskSubCategoryID')
            probe = [dict(m, LocalExposure2012=-.25) if m is entry else m for m in current]
            row = {'category': category, 'name': part.get('MaskName'), 'digest': part.get('MaskDigest')}
            try:
                await app.bridge.call('masks_write', photo_id=pid, replace=probe, loose=True, timeout=45)
                dark = np.clip((1 - luma(await render(photo)) / np.maximum(luma(base), 1e-4)) / .5, 0, 1)
                tint = .7 * dark[..., None]
                Image.fromarray(np.uint8(np.clip(base * (1 - tint) + tint * [1, .1, .1], 0, 1) * 255)).save(
                    OUT / f'part{category}.jpg', quality=85)
                row['changed_pct'] = round(float((dark > .3).mean()) * 100, 2)
            except BridgeError as exc:
                row['error'] = exc.message
            await app.bridge.call('masks_write', photo_id=pid, replace=current, loose=True, timeout=45)
            results.append(row)
            print(row, flush=True)
        missing = sorted(set(CATEGORIES) - {r['category'] for r in results})
        if missing:
            print('categories LR dropped:', missing, flush=True)
    finally:
        await app.bridge.call('masks_write', photo_id=pid, replace=start_masks, timeout=45)
        end = await app.bridge.call('get_settings', photo_id=pid)
        print('restored:', (end.get('MaskGroupBasedCorrections') or []) == start_masks, '-> spike/out/people/',
              flush=True)
        (OUT / 'results.json').write_text(json.dumps(results, indent=1), encoding='utf-8')
        await app.bridge.close()


if __name__ == '__main__':
    asyncio.run(main())
