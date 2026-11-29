"""Spike: build People part masks from a Subject mask the SDK can create (no hand-made template).

People parts are Mask/Image components with MaskSubCategoryID (2 facial skin, 3 eyebrows, 4 body skin, 5 hair,
6 lips, 8 eye sclera, 9 iris and pupil, 11 clothes); without MaskDigest LR rebuilds them after "Update".
Select a portrait in Develop with NO masks, LRSM_TEST_ALLOW_WRITES=1, plugin 0.5.14. Restores at the end.
Also checks whether a render or selecting the mask makes LR rebuild them without the Update click.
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
from lr_style_mcp.imaging import load_image

OUT = Path(__file__).with_name('out') / 'people'
PARTS = {2: 'Facial Skin', 6: 'Lips', 5: 'Hair', 11: 'Clothes'}


def luma(rgb):
    return np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4) @ np.array([.2126, .7152, .0722])


async def render(photo):
    path = await app.preview(photo, 512)
    try:
        return load_image(path).rgb.astype(np.float64)
    finally:
        path.unlink(missing_ok=True)


def digests(masks, ids):
    return {m['CorrectionMasks'][0].get('MaskSubCategoryID'): m['CorrectionMasks'][0].get('MaskDigest')
            for m in masks if m.get('CorrectionID') in ids}


async def main():
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1':
        sys.exit('Set LRSM_TEST_ALLOW_WRITES=1')
    OUT.mkdir(parents=True, exist_ok=True)
    photo = await app.selected()
    pid = photo['photo_id']
    start_masks = (await app.bridge.call('get_settings', photo_id=pid)).get('MaskGroupBasedCorrections') or []
    try:
        base = await render(photo)
        await app.bridge.call('mask_create', photo_id=pid, kind='subject')
        await asyncio.sleep(3)
        current = (await app.bridge.call('get_settings', photo_id=pid)).get('MaskGroupBasedCorrections') or []
        subject = next(m for m in current if m not in start_masks)
        print('subject component:', json.dumps({k: v for k, v in subject['CorrectionMasks'][0].items()
                                                if k not in ('MaskDigest',)}, ensure_ascii=False), flush=True)
        parts = []
        for category, name in PARTS.items():
            entry = copy.deepcopy(subject)
            entry.update(CorrectionID=str(uuid.uuid4()).upper(), CorrectionSyncID=uuid.uuid4().hex.upper(),
                         CorrectionName=name, CorrectionReferenceX=.5, CorrectionReferenceY=.5)
            for key in [k for k in entry if k.startswith('Local')]:
                entry.pop(key)
            part = entry['CorrectionMasks'][0]
            for key in ('MaskDigest', 'ModelVersion'):
                part.pop(key, None)
            part.update(MaskID=str(uuid.uuid4()).upper(), MaskSyncID=uuid.uuid4().hex.upper(), MaskSubType=0,
                        MaskSubCategoryID=category, MaskName=f'Person 1 - {name}')
            parts.append(entry)
        ids = {p['CorrectionID'] for p in parts}
        if '--preset' in sys.argv:
            # Drop the temporary subject, then add the parts through a develop preset (may build AI by itself).
            await app.bridge.call('masks_write', photo_id=pid, replace=start_masks, loose=True, timeout=45)
            print('masks_preset:', await app.bridge.call('masks_preset', photo_id=pid, value=parts, timeout=120),
                  flush=True)
        else:
            await app.bridge.call('masks_write', photo_id=pid, replace=start_masks + parts, loose=True, timeout=45)
        after_render = {}
        for _ in range(10):  # up to ~30 s for LR to build the parts without a click
            await asyncio.sleep(3)
            after_render = digests((await app.bridge.call('get_settings', photo_id=pid)).get(
                'MaskGroupBasedCorrections') or [], ids)
            if after_render and all(after_render.values()):
                break
        print('digests without a click:', after_render, flush=True)
        if not (after_render and all(after_render.values())):
            input('Bấm "Update" ở thông báo "Some AI masks need to be updated" trong Lightroom, đợi xong rồi Enter: ')
        current = (await app.bridge.call('get_settings', photo_id=pid)).get('MaskGroupBasedCorrections') or []
        print('digests after Update:', digests(current, ids), flush=True)
        for entry in [m for m in current if m.get('CorrectionID') in ids]:
            category = entry['CorrectionMasks'][0].get('MaskSubCategoryID')
            probe = [dict(m, LocalExposure2012=-.25) if m is entry else m for m in current]
            await app.bridge.call('masks_write', photo_id=pid, replace=probe, loose=True, timeout=45)
            dark = np.clip((1 - luma(await render(photo)) / np.maximum(luma(base), 1e-4)) / .5, 0, 1)
            tint = .7 * dark[..., None]
            Image.fromarray(np.uint8(np.clip(base * (1 - tint) + tint * [1, .1, .1], 0, 1) * 255)).save(
                OUT / f'scratch_{category}.jpg', quality=85)
            print(PARTS.get(category), 'changed %', round(float((dark > .3).mean()) * 100, 2), flush=True)
            await app.bridge.call('masks_write', photo_id=pid, replace=current, loose=True, timeout=45)
    finally:
        await app.bridge.call('masks_write', photo_id=pid, replace=start_masks, loose=True, timeout=45)
        end = await app.bridge.call('get_settings', photo_id=pid)
        print('restored:', [m.get('CorrectionID') for m in end.get('MaskGroupBasedCorrections') or []]
              == [m.get('CorrectionID') for m in start_masks], '-> spike/out/people/scratch_*.jpg', flush=True)
        await app.bridge.close()


if __name__ == '__main__':
    asyncio.run(main())
