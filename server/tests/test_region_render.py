import asyncio
import os
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from lr_style_mcp import server as app
from lr_style_mcp.bridge import Bridge, BridgeError

REFERENCE_TARGET_SECONDS = 20
# User decision 2026-11-28: the first (cold AI mask) run per reference may take up to 20 s.
REFERENCE_COLD_TARGET_SECONDS = 25
USER_TARGET_SECONDS = 20  # user decision 2026-11-28: cold AI mask can take ~10 s; runs once per round 0


def run(coro):
    return asyncio.run(coro)


def test_regions_fake(backend, tmp_path):
    async def check():
        bridge = Bridge(backend.path)
        ref = 'reference'
        backend.photos[ref] = backend.photos['photo-1'].copy()
        backend.photos[ref]['MaskGroupBasedCorrections'] = [{'CorrectionID': 'old'}]
        backend.ref_collection.add(ref)
        backend.commit_lag_s = 2
        backend.no_detection.add('sky')
        args = dict(photo_id=ref, user_photo_id='photo-1', refs_dir=str(tmp_path),
                    out_dir=str(tmp_path), regions=['subject', 'sky'], keep_masks=False)
        result = await bridge.call('region_render', **args, timeout=60)
        base = np.asarray(Image.open(result['renders']['base']), dtype=float)
        dark = np.asarray(Image.open(result['renders']['subject']), dtype=float)
        assert dark[:, :128].mean() < base[:, :128].mean() * .7
        assert result['detected'] == {'subject': True, 'sky': False}
        assert backend.photos[ref]['MaskGroupBasedCorrections'] == []
        assert backend.photo_id == 'photo-1'
        for step in ('select', 'mask', 'render'):
            backend.photos[ref]['MaskGroupBasedCorrections'] = [{'CorrectionID': 'old'}]
            with pytest.raises(BridgeError) as exc:
                await bridge.call('region_render', **args, fail_after=step, timeout=60)
            assert exc.value.code == 'INJECTED_FAILURE'
            assert backend.photo_id == 'photo-1' and backend.photos[ref]['MaskGroupBasedCorrections'] == []
        backend.switch_target_after_n = len(backend.commands) + 2
        start = len(backend.commands)
        with pytest.raises(BridgeError) as exc:
            await bridge.call('region_render', **args)
        assert exc.value.code in ('TARGET_CHANGED', 'SELECTION_RESTORE_FAILED')
        writes = {'masks_write', 'mask_create', 'mask_set', 'mask_delete', 'set_settings'}
        assert not any(cmd in writes and a.get('photo_id') == 'photo-2'
                       for cmd, a in backend.commands[start:])
        args.update(photo_id='photo-1', regions=['subject'], keep_masks=True)
        result = await bridge.call('region_render', **args, timeout=60)
        mask = backend.photos['photo-1']['MaskGroupBasedCorrections'][-1]
        assert result['mask_ids']['subject'] == mask['CorrectionID']
        assert mask['params']['local_Exposure'] == 0
        for failed in (False, True):
            backend.mask_delete_fails = failed
            with pytest.raises(BridgeError) as exc:
                await bridge.call('region_render', **args, fail_after='render', timeout=60)
            detail = exc.value.as_dict()
            assert len(detail['created_mask_ids']) == 1
            assert detail['remaining_mask_ids'] == (detail['created_mask_ids'] if failed else [])
        await bridge.close()
    run(check())


@pytest.mark.lr
def test_real_reference_regions(monkeypatch):
    root = os.environ.get('LRSM_REF_DIR')
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1' or not root:
        pytest.skip('Set LRSM_TEST_ALLOW_WRITES=1 and LRSM_REF_DIR')
    async def check():
        user = await app.selected()
        measurements = []
        for name in ('14.jpg', '13.jpg'):
            _, ref = await app.ensure_reference(Path(root) / name)
            for _ in range(5):
                start = time.monotonic()
                result = await app.render_regions(ref, user['photo_id'])
                elapsed = time.monotonic() - start
                print(name, elapsed, result['timings_ms'])
                measurements.append((name, elapsed, result['timings_ms']))
                assert result['restored'] and result['detected']['subject']
                assert (await app.bridge.call('get_selected_photo'))['photo_id'] == user['photo_id']
                settings = await app.bridge.call('get_settings', photo_id=ref)
                assert not settings.get('MaskGroupBasedCorrections')
            both = await app.render_regions(ref, user['photo_id'], ['subject', 'sky'])
            print(name, 'subject+sky', both['timings_ms'])
            assert both['detected']['subject'] and both['detected']['sky'] == (name == '14.jpg')
            assert not (await app.bridge.call('get_settings', photo_id=ref)).get('MaskGroupBasedCorrections')
            with pytest.raises(BridgeError):
                await app.bridge.call('region_render', photo_id=ref, user_photo_id=user['photo_id'],
                                      regions=['subject'], refs_dir=str(app.refs.refs_dir()),
                                      out_dir=str(app.TEMP), fail_after='mask', timeout=60)
            assert (await app.bridge.call('get_selected_photo'))['photo_id'] == user['photo_id']
            await asyncio.sleep(4)
            assert not (await app.bridge.call('get_settings', photo_id=ref)).get('MaskGroupBasedCorrections')
        await app.bridge.close()
        firsts = {name: i for i, (name, _, _) in reversed(list(enumerate(measurements)))}
        assert all(seconds <= (REFERENCE_COLD_TARGET_SECONDS if firsts[name] == i else REFERENCE_TARGET_SECONDS)
                   for i, (name, seconds, _) in enumerate(measurements)), measurements
    run(check())


@pytest.mark.lr
def test_real_user_regions():
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1':
        pytest.skip('Set LRSM_TEST_ALLOW_WRITES=1')
    async def check():
        photo = await app.selected()
        user = photo['photo_id']
        info = await app.bridge.call('ping')
        path, data = await app.mask_session(photo, info['catalog_path'])
        kept = None
        created = set()
        try:
            start = time.monotonic()
            result = await app.render_regions(user, user, ['subject'], True)
            elapsed = time.monotonic() - start
            print('user seconds:', elapsed, 'timings_ms:', result['timings_ms'], flush=True)
            kept = result['mask_ids']['subject']
            assert kept
            created.add(kept)
            data.setdefault('tool_masks', []).append(kept)
            data['masks_touched'] = True
            data['last_written_settings'] = await app.bridge.call('get_settings', photo_id=user)
            app.save_session(path, data)
            def correction(settings):
                return next((m for m in settings.get('MaskGroupBasedCorrections', [])
                             if m.get('CorrectionID') == kept), None)
            assert correction(data['last_written_settings'])['LocalExposure2012'] == 0
            for step in ('mask', 'render'):
                with pytest.raises(BridgeError) as exc:
                    await app.bridge.call('region_render', photo_id=user, user_photo_id=user,
                                          regions=['subject'], refs_dir=str(app.refs.refs_dir()),
                                          out_dir=str(app.TEMP), keep_masks=True, fail_after=step)
                assert exc.value.code == 'INJECTED_FAILURE'
                detail = exc.value.as_dict()
                created.update(detail['created_mask_ids'])
                assert detail['remaining_mask_ids'] == []
                await asyncio.sleep(4)
                settings = await app.bridge.call('get_settings', photo_id=user)
                ids = {m['CorrectionID'] for m in settings.get('MaskGroupBasedCorrections', [])}
                assert ids == {kept}
            assert elapsed <= USER_TARGET_SECONDS, (elapsed, result['timings_ms'])
        finally:
            if kept:
                deleted = await app.mask_delete(kept)
                print('Deleted kept mask:', kept, deleted, flush=True)
                assert deleted.get('deleted') == kept
                await asyncio.sleep(4)
                settings = await app.bridge.call('get_settings', photo_id=user)
                assert not created & {m['CorrectionID'] for m in settings.get('MaskGroupBasedCorrections', [])}
            await app.bridge.close()
    run(check())


@pytest.mark.lr
def test_real_p5_round_zero():
    import base64
    import json

    root = os.environ.get('LRSM_REF_DIR')
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1' or not root:
        pytest.skip('Set LRSM_TEST_ALLOW_WRITES=1 and LRSM_REF_DIR')
    reference = Path(root) / 'IMG_6431.png'
    assert reference.is_file(), reference

    async def check():
        snapshot, baseline, photo, selection = None, None, None, None
        verified, began = False, time.time()
        try:
            info = await app.bridge.call('ping')
            assert info.get('catalog_allowed'), info
            assert tuple(map(int, info['plugin_version'].split('.'))) >= (0, 5, 19), info
            assert app.refs.normalized(info['catalog_path']) == app.refs.normalized(
                r'E:\lr-test\StyleMatchTest\StyleMatchTest.lrcat'), info
            photo = await app.selected()
            assert photo['file_name'].lower() == 'p09_img_6420.png', photo
            assert not app.session.open_styles(info['catalog_path']), 'Finish the existing style session first'
            assert not app.operation_lock.locked() and app.pending_render is None
            selection = await app.bridge.call('selection_state')
            assert selection['module'] == 'develop' and selection['photos'] == [photo['photo_id']], selection
            baseline = await app.stable_settings(photo['photo_id'])
            async with app.operation_lock:
                snapshot = await app.bridge.call('snapshot_create', photo_id=photo['photo_id'],
                                                 name='Phase 23b p5 safety')
                assert snapshot.get('snapshot_id'), snapshot
                _, ref = await app.ensure_reference(reference)
                ref_settings = await app.bridge.call('get_settings', photo_id=ref)
                assert not ref_settings.get('MaskGroupBasedCorrections'), 'Reference has existing masks'
                rendered = await app.render_regions(ref, photo['photo_id'])
                print('p5 forced reference render:', rendered.get('timings_ms'), flush=True)
                assert rendered.get('restored') is True, rendered
                assert await app.bridge.call('selection_state') == selection
                for rendered_path in rendered['renders'].values():
                    Path(rendered_path).unlink(missing_ok=True)
            result = await app.style_compare(str(reference), regions=['subject'], detail=True)
            assert isinstance(result, list), result
            body = json.loads(result[1].text)
            assert body['round'] == 0, body
            composite = Path(__file__).resolve().parents[2] / 'spike/out/lr-color/p5-round0.jpg'
            composite.parent.mkdir(parents=True, exist_ok=True)
            composite.write_bytes(base64.b64decode(result[0].data))
            print('p5 round:', body['round'], 'composite:', composite, flush=True)
            assert await app.bridge.call('selection_state') == selection
            found = app.session.latest_style_open(info['catalog_path'], photo['photo_id'])
            assert found and found[1]['started_at'] >= began, found
            assert found[1]['start_settings'] == baseline
            # Running this opt-in test authorizes undoing only the session it just created.
            reverted = await app.revert_last(confirm=True)
            print('p5 revert:', reverted, flush=True)
            assert reverted.get('restored') == '100%' and reverted.get('masks_restored') == '100%', reverted
            assert await app.stable_settings(photo['photo_id']) == baseline
            assert await app.bridge.call('selection_state') == selection
            verified = True
            print('p5 summary: round=0 restored=100% masks_restored=100% selection_ok=true exact=true', flush=True)
        finally:
            try:
                if snapshot and snapshot.get('snapshot_id') and not verified:
                    await app.bridge.call('selection_restore')
                    assert (await app.selected())['photo_id'] == photo['photo_id'], 'Select p5 before recovery'
                    restored = await app.bridge.call('snapshot_restore', photo_id=photo['photo_id'],
                                                    snapshot_id=snapshot['snapshot_id'])
                    assert 'error' not in restored, restored
                    assert await app.stable_settings(photo['photo_id']) == baseline
                    assert await app.bridge.call('selection_state') == selection
                    found = app.session.latest_style_open(info['catalog_path'], photo['photo_id'])
                    if found and found[1]['started_at'] >= began:
                        found[1]['status'] = 'reverted'
                        app.save_session(*found)
                    print('p5 safety snapshot restored; acceptance still failed', flush=True)
            finally:
                await app.bridge.close()
    run(check())


@pytest.mark.lr
def test_real_click_during_reference():
    root = os.environ.get('LRSM_REF_DIR')
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1' or os.environ.get('LRSM_TEST_CLICK') != '1' or not root:
        pytest.skip('Set LRSM_TEST_ALLOW_WRITES=1, LRSM_TEST_CLICK=1 and LRSM_REF_DIR')
    async def check():
        user = (await app.selected())['photo_id']
        _, ref = await app.ensure_reference(Path(root) / '14.jpg')
        print('Bấm ảnh B khi Lightroom đang hiển thị ảnh mẫu.')
        restore_failed = False
        try:
            result = await app.render_regions(ref, user)
            assert result['restored']
        except BridgeError as exc:
            assert exc.code in ('TARGET_CHANGED', 'SELECTION_RESTORE_FAILED')
            restore_failed = exc.code == 'SELECTION_RESTORE_FAILED'
        assert restore_failed or (await app.bridge.call('get_selected_photo'))['photo_id'] == user
        await app.bridge.close()
    run(check())
