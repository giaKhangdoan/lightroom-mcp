"""Spike: People masks on LrC 13.0.1 — can the SDK create one, and how is a part mask (Facial Skin) stored?

Select a portrait in Develop (e.g. d14_1.jpg), LRSM_TEST_ALLOW_WRITES=1, plugin 0.5.13. Restores masks at the end.
A) plugin createNewMask('aiSelection', 'people'): report what happens (it may open the person picker).
B) you create one People mask by hand with only Facial Skin ticked; the script dumps its structure to
   spike/out/people_manual.json so a part can later be cloned/edited through masks_write.
"""
import asyncio
import json
import os
import sys
from pathlib import Path

from lr_style_mcp import server as app
from lr_style_mcp.bridge import BridgeError

OUT = Path(__file__).with_name('out')


def brief(value):
    if isinstance(value, dict):
        return {k: (f'<{len(v)} items>' if isinstance(v, (list, str)) and len(v) > 200 else brief(v))
                for k, v in value.items()}
    if isinstance(value, list):
        return [brief(v) for v in value[:8]]
    return value


async def dump():
    """Read-only: dump the masks already on the selected photo (make the People part mask by hand first)."""
    photo = await app.selected()
    masks = (await app.bridge.call('get_settings', photo_id=photo['photo_id'])).get('MaskGroupBasedCorrections') or []
    (OUT / 'people_manual.json').write_text(json.dumps(masks, ensure_ascii=False, indent=1), encoding='utf-8')
    print(photo.get('file_name'), '- masks:', len(masks), '-> spike/out/people_manual.json', flush=True)
    for m in masks:
        print(json.dumps(brief(m), ensure_ascii=False)[:2500], flush=True)
    await app.bridge.close()


async def main():
    if sys.argv[1:] == ['dump']:
        return await dump()
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1':
        sys.exit('Set LRSM_TEST_ALLOW_WRITES=1')
    info = await app.bridge.call('ping')
    print('plugin', info.get('plugin_version'), flush=True)
    photo = await app.selected()
    pid = photo['photo_id']
    start = await app.bridge.call('get_settings', photo_id=pid)
    start_masks = start.get('MaskGroupBasedCorrections') or []
    start_ids = {m.get('CorrectionID') for m in start_masks}
    try:
        print('\nA) createNewMask(aiSelection, people) — nhìn Lightroom xem có hiện bảng chọn người không.', flush=True)
        try:
            result = await app.bridge.call('mask_create', photo_id=pid, kind='people')
            print('   result:', result, flush=True)
        except BridgeError as exc:
            print('   error:', exc.code, exc.message, flush=True)
        input('   Lightroom đã làm gì? (nếu có bảng Person Mask Options, cứ để nguyên / bấm Cancel) — nhấn Enter: ')
        after = await app.bridge.call('get_settings', photo_id=pid)
        made = [m for m in after.get('MaskGroupBasedCorrections') or [] if m.get('CorrectionID') not in start_ids]
        print('   masks created by A:', len(made), flush=True)
        for m in made:
            print('  ', json.dumps(brief(m), ensure_ascii=False)[:1500], flush=True)
        await app.bridge.call('masks_write', photo_id=pid, replace=start_masks, timeout=45)

        input('\nB) Trong Lightroom: Masking → Create New Mask → People → Person 1 → BỎ tick Entire Person, chỉ tick '
              'Facial Skin → Create Mask. Kéo Exposure của mask = -1 để dễ thấy. Nhấn Enter khi xong: ')
        manual = await app.bridge.call('get_settings', photo_id=pid)
        made = [m for m in manual.get('MaskGroupBasedCorrections') or [] if m.get('CorrectionID') not in start_ids]
        (OUT / 'people_manual.json').write_text(json.dumps(made, ensure_ascii=False, indent=1), encoding='utf-8')
        print('   masks created by hand:', len(made), '-> spike/out/people_manual.json', flush=True)
        for m in made:
            print('  ', json.dumps(brief(m), ensure_ascii=False)[:2500], flush=True)
        controller = await app.bridge.call('mask_list', photo_id=pid)
        print('   mask_list:', controller, flush=True)
    finally:
        await app.bridge.call('masks_write', photo_id=pid, replace=start_masks, timeout=45)
        end = await app.bridge.call('get_settings', photo_id=pid)
        print('restored:', (end.get('MaskGroupBasedCorrections') or []) == start_masks, flush=True)
        await app.bridge.close()


if __name__ == '__main__':
    asyncio.run(main())
