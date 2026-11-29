"""Spike: do People part masks need LR's person detection to have run on the photo first?

Phase 22 p2 (d14_2): mask_person parts got "Unable to select facial skin in this photo" and no MaskDigest, while on
d14_1 (where People masks had been made by hand earlier) they worked. Here createNewMask('aiSelection', 'people')
is called first (it only opens the person picker, but should run the detection), then mask_person.
Select d14_2.jpg in Develop with no style session open, LRSM_TEST_ALLOW_WRITES=1. Reverts at the end.
"""
import asyncio
import os
import sys

from lr_style_mcp import server as app
from lr_style_mcp.bridge import BridgeError


async def main():
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1':
        sys.exit('Set LRSM_TEST_ALLOW_WRITES=1')
    photo = await app.selected()
    print('photo', photo.get('file_name'), flush=True)
    made = False
    try:
        try:
            await app.bridge.call('mask_create', photo_id=photo['photo_id'], kind='people')
        except BridgeError as exc:
            print('people probe:', exc.code, '(expected: it only opens the picker)', flush=True)
        result = await app.mask_person(['facial_skin', 'body_skin', 'lips'])
        made = 'masks' in result
        print('mask_person:', result, flush=True)
        settings = await app.bridge.call('get_settings', photo_id=photo['photo_id'])
        for m in settings.get('MaskGroupBasedCorrections') or []:
            for c in m.get('CorrectionMasks') or []:
                print(' ', m.get('CorrectionName'), c.get('MaskSubCategoryID'),
                      'digest' if c.get('MaskDigest') else 'NO DIGEST', flush=True)
        input('Xem panel Masks: các mask Person 1 còn dấu cảnh báo không? Nhấn Enter để hoàn tác: ')
    finally:
        if made:
            print('revert:', await app.revert_last(confirm=True), flush=True)
        await app.bridge.close()


if __name__ == '__main__':
    asyncio.run(main())
