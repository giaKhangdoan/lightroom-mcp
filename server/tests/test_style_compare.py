import asyncio
import time

import numpy as np
import pytest

from lr_style_mcp import server as app, session
from lr_style_mcp.bridge import Bridge


def test_style_session_selection_and_liveness(tmp_path):
    photo = {'photo_id': 'a', 'file_name': 'a.jpg'}
    path, data = session.create('catalog', photo, {})
    data['style'] = {'style_photo_id': 'a', 'last_compare_at': 1000}
    session.save(path, data)
    _, other = session.create('catalog', photo, {})
    assert other['started_at'] >= data['started_at']
    assert session.latest_style_open('catalog', 'a')[0] == path
    assert session.live_style(data, 1000 + 1799)
    assert not session.live_style(data, 1000 + 1800)
    assert session.latest_style_open('catalog', 'b') is None


def test_pin_and_adopt_manual_global_change(backend, monkeypatch):
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        photo = await app.selected()
        path, data = await app.open_session(backend.catalog_path, photo, backend.settings.copy())
        data['style'] = {'style_photo_id': photo['photo_id'], 'last_compare_at': time.time()}
        app.save_session(path, data)
        backend.photo_id = 'photo-2'
        assert (await app.lr_set_settings({'Vibrance': 10}))['error']['code'] == 'TARGET_CHANGED'
        backend.photo_id = 'photo-1'
        backend.photos['photo-1']['Vibrance'] = 20
        result = await app.lr_set_settings({'Saturation': -10})
        assert not result['failed']
        stored = session.latest_style_open(backend.catalog_path, photo['photo_id'])
        assert stored[0] == path and 'Vibrance' in stored[1]['written_keys']
        assert (await app.revert_last(confirm=True))['restored'] == '100%'
        await app.bridge.close()
    asyncio.run(check())


@pytest.mark.parametrize('activity_offset', [-1, 0, 1], ids=['earlier', 'same-tick', 'later'])
def test_revert_style_activity_at_later_session_boundary(backend, monkeypatch, activity_offset):
    import copy
    import json

    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        try:
            photo = await app.selected()
            original = copy.deepcopy(backend.settings)
            style_path, style_data = session.create(backend.catalog_path, photo, original)
            backend.settings['Saturation'] = -20
            masks = [{'CorrectionID': 'style-subject', 'params': {}}]
            backend.settings['MaskGroupBasedCorrections'] = copy.deepcopy(masks)
            later_path, later_data = session.create(backend.catalog_path, photo, backend.settings)
            backend.settings['Saturation'] = -10
            current = copy.deepcopy(backend.settings)
            style_data.update(started_at=100, status='done', written_keys=['Saturation'],
                              masks_touched=True, tool_masks=['style-subject'], last_written_settings=current,
                              style={'last_activity_at': 200 + activity_offset})
            later_data.update(started_at=200, written_keys=['Saturation'], last_written_settings=current)
            session.save(style_path, style_data)
            session.save(later_path, later_data)

            result = await app.revert_last(confirm=True)
            assert result['restored'] == '100%' and result['masks_restored'] == '100%'
            if activity_offset >= 0:
                assert backend.settings['Saturation'] == original['Saturation']
                assert not backend.settings.get('MaskGroupBasedCorrections')
                assert json.loads(style_path.read_text(encoding='utf-8'))['status'] == 'reverted'
            else:
                assert backend.settings['Saturation'] == -20
                assert backend.settings['MaskGroupBasedCorrections'] == masks
                assert json.loads(style_path.read_text(encoding='utf-8'))['status'] == 'done'
            assert json.loads(later_path.read_text(encoding='utf-8'))['status'] == 'reverted'
        finally:
            await app.bridge.close()

    asyncio.run(check())


def test_compose_panels_jpeg_limits():
    from io import BytesIO

    import numpy as np
    from PIL import Image, JpegImagePlugin

    from lr_style_mcp.imaging import compose_panels

    rng = np.random.default_rng(7)
    arrays = [rng.random((300, 500, 3)) for _ in range(3)]
    strip = [{'lab': [50, 20, 20], 'area_pct': 100}]
    data = compose_panels(arrays, [strip, strip, strip], {'gamut': [30] * 24, 'points': [[40, 20]]})
    with Image.open(BytesIO(data)) as image:
        assert max(image.size) <= 1024
        assert JpegImagePlugin.get_sampling(image) == 0
    assert len(data) <= 200_000


def test_style_compare_rounds(backend, monkeypatch, tmp_path):
    import json
    from PIL import Image

    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'reference.jpg'
        Image.new('RGB', (256, 256), (200, 30, 90)).save(reference)
        result = await app.style_compare(str(reference))
        assert isinstance(result, list), result
        info = json.loads(result[1].text)
        assert info['round'] == 0 and len(result[1].text) <= 3500
        assert result[2].text == app.RULEBOOK
        path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        assert path.with_suffix('.style.npz').exists() and data['tool_masks']
        assert data['style']['rulebook_sent'] is True
        import numpy as np
        with np.load(path.with_suffix('.style.npz')) as archive:
            frozen = archive['target'].copy()
        count = backend.region_render_count
        result = await app.style_compare(str(reference), detail=True)
        assert isinstance(result, list), result
        assert json.loads(result[1].text)['round'] == 1 and len(result) == 2
        result = await app.style_compare(str(reference))
        assert json.loads(result[1].text)['round'] == 2 and len(result[1].text) <= 2000
        assert len(result) == 2
        assert backend.region_render_count == count
        with np.load(path.with_suffix('.style.npz')) as archive:
            np.testing.assert_array_equal(archive['target'], frozen)
        assert (await app.revert_last(confirm=True))['restored'] == '100%'
        await app.bridge.close()
    asyncio.run(check())


def test_restart_pin_and_revert(backend, monkeypatch, tmp_path):
    import json
    from PIL import Image

    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (200, 30, 90)).save(reference)
        original = backend.photos['photo-1'].copy()
        result = await app.style_compare(str(reference))
        assert isinstance(result, list), result
        path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        ident = data['style']['region_mask_ids']['subject']
        assert not (await app.mask_set(ident, {'Saturation': -20})).get('error')
        entry = backend.photos['photo-1']['MaskGroupBasedCorrections'][-1]
        entry.update(LocalWhites2012=.2, LocalHue=.1, CorrectionAmount=1)
        backend.photos['photo-1']['Vibrance'] = 20
        result = await app.style_compare(str(reference), restart=True)
        assert isinstance(result, list), result
        assert len(result) == 2
        body = json.loads(result[1].text)
        assert body['round'] == 0
        assert body['deleted_region_masks'][0]['params']['Saturation'] == -20
        assert body['deleted_region_masks'][0]['params']['Whites'] == 20
        assert body['deleted_region_masks'][0]['params']['Hue'] == 18
        assert 'Amount' not in body['deleted_region_masks'][0]['params']
        next_path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        assert next_path == path and ident not in data['tool_masks']
        assert 'Vibrance' in data['written_keys']
        assert data['start_settings'] == original
        backend.photo_id = 'photo-2'
        before = backend.photos['photo-2'].copy()
        command_start = len(backend.commands)
        for result in (await app.lr_set_settings({'Saturation': 1}), await app.mask_create('subject'),
                       await app.add_light('radial', .5, .5), await app.match_style(str(reference)),
                       await app.style_compare(str(reference))):
            assert result['error']['code'] == 'TARGET_CHANGED'
            assert data['file_name'] in result['error']['hint']
        assert backend.photos['photo-2'] == before
        writes = {'set_settings', 'mask_create', 'mask_set', 'mask_delete', 'masks_write', 'snapshot_create'}
        assert not any(cmd in writes for cmd, _ in backend.commands[command_start:])
        backend.photo_id = 'photo-1'
        assert not (await app.lr_set_settings({'Saturation': -10})).get('error')
        reverted = await app.revert_last(confirm=True)
        assert reverted['restored'] == '100%' and reverted['masks_restored'] == '100%'
        assert backend.photos['photo-1']['Vibrance'] == original.get('Vibrance', 0)
        assert not backend.photos['photo-1'].get('MaskGroupBasedCorrections')
        backend.photo_id = 'photo-2'
        assert not (await app.lr_set_settings({'Saturation': 1})).get('error')
        await app.bridge.close()
    asyncio.run(check())


def test_session_lifecycle_and_detail(backend, monkeypatch, tmp_path):
    import json
    from PIL import Image

    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        other = tmp_path / 'other.jpg'
        Image.new('RGB', (256, 256), 'red').save(reference)
        Image.new('RGB', (256, 256), 'blue').save(other)
        photo = await app.selected()
        old_path, _ = await app.open_session(backend.catalog_path, photo, backend.settings.copy())
        assert (await app.style_compare(str(reference), regions=['people']))['error']['code'] == 'INVALID_ARGUMENT'
        assert (await app.style_compare(str(reference), brightness='dark'))['error']['code'] == 'INVALID_ARGUMENT'
        result = await app.style_compare(str(reference), detail=True)
        assert isinstance(result, list), result
        assert result[2].text == app.RULEBOOK
        assert 'zone_stats' in json.loads(result[1].text)
        path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        assert path != old_path
        assert (await app.style_compare(str(other)))['error']['code'] == 'INVALID_ARGUMENT'
        data['style']['last_compare_at'] = time.time() - 31 * 60
        app.save_session(path, data)
        count = backend.region_render_count
        result = await app.style_compare(str(reference), detail=True)
        compact = json.loads(result[1].text)
        assert compact['round'] == 1 and 'zone_stats' not in compact and 'detail_note' in compact
        assert 'subject_qc' in compact
        assert backend.region_render_count == count
        assert session.latest_style_open(backend.catalog_path, 'photo-1')[0] == path
        later_path, later = await app.open_session(backend.catalog_path, photo, backend.photos['photo-1'].copy())
        await app.journaled_set(later_path, later, 'photo-1', {'Saturation': -10})
        backend.photo_id = 'photo-2'
        assert (await app.lr_set_settings({'Vibrance': 5}))['error']['code'] == 'TARGET_CHANGED'
        result = await app.style_compare(str(reference), restart=True)
        assert isinstance(result, list), result
        assert json.loads(path.read_text(encoding='utf-8'))['status'] == 'done'
        assert (await app.revert_last(confirm=True))['restored'] == '100%'
        backend.photo_id = 'photo-1'
        assert (await app.revert_last(confirm=True))['restored'] == '100%'
        assert not backend.photos['photo-1'].get('MaskGroupBasedCorrections')
        assert backend.photos['photo-1']['Saturation'] == data['start_settings']['Saturation']
        await app.bridge.close()
    asyncio.run(check())


def test_expired_pin_and_manual_mask_drift(backend, monkeypatch, tmp_path):
    from PIL import Image

    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), 'orange').save(reference)
        assert isinstance(await app.style_compare(str(reference)), list)
        path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        data['style']['last_compare_at'] = time.time() - 31 * 60
        app.save_session(path, data)
        backend.photo_id = 'photo-2'
        assert not (await app.lr_set_settings({'Vibrance': 10})).get('error')
        backend.photo_id = 'photo-1'
        backend.photos['photo-1']['Vibrance'] = 20
        assert 'mask_id' in await app.mask_create('background')
        stored_path, stored = session.latest_style_open(backend.catalog_path, 'photo-1')
        assert stored_path == path and 'Vibrance' in stored['written_keys']
        assert (await app.revert_last(confirm=True))['restored'] == '100%'
        assert not backend.photos['photo-1'].get('MaskGroupBasedCorrections')
        await app.bridge.close()
    asyncio.run(check())


def test_skin_guard():
    assert app.skin_ok(65, 50) is False
    assert app.skin_ok(60, 58) is True
    assert app.skin_ok(50, 65) is True
    assert app.skin_ok(50, None) is True


def test_region_failure_falls_back(backend, monkeypatch, tmp_path):
    import json
    from PIL import Image
    from lr_style_mcp.bridge import BridgeError

    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), 'red').save(reference)
        async def unavailable(*args, **kwargs):
            raise BridgeError('UNSUPPORTED')
        monkeypatch.setattr(app.refs, 'reference_regions', unavailable)
        result = await app.style_compare(str(reference))
        assert isinstance(result, list), result
        body = json.loads(result[1].text)
        assert body['confidence']['reference']['subject'] == 'none'
        assert body['region_reasons']['reference'] == 'UNSUPPORTED'
        assert (await app.revert_last(confirm=True))['restored'] == '100%'
        await app.bridge.close()
    asyncio.run(check())


def test_skin_guard_in_round_output(backend, monkeypatch, tmp_path):
    import json
    from PIL import Image
    from lr_style_mcp.imaging import ImageData

    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), 'red').save(reference)
        measure = app.style.measure
        current_hue = [50]
        def controlled(image, regions=None):
            result = measure(image, regions)
            result['skin']['hue'] = current_hue[0] if isinstance(image, ImageData) else 50
            return result
        monkeypatch.setattr(app.style, 'measure', controlled)
        result = await app.style_compare(str(reference))
        assert isinstance(result, list), result
        current_hue[0] = 65
        result = await app.style_compare(str(reference))
        assert isinstance(result, list), result
        assert json.loads(result[1].text)['skin']['ok'] is False
        assert (await app.revert_last(confirm=True))['restored'] == '100%'
        await app.bridge.close()
    asyncio.run(check())


def test_sky_only_when_requested_and_nonstyle_session_does_not_hide_pin(backend, monkeypatch, tmp_path):
    from PIL import Image

    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), 'yellow').save(reference)
        assert isinstance(await app.style_compare(str(reference)), list)
        assert all(args['regions'] == ['subject'] for cmd, args in backend.commands if cmd == 'region_render')
        path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        photo = await app.selected()
        await app.open_session(backend.catalog_path, photo, backend.photos['photo-1'].copy())
        assert session.latest_style_open(backend.catalog_path, 'photo-1')[0] == path
        backend.photo_id = 'photo-2'
        assert (await app.lr_set_settings({'Vibrance': 1}))['error']['code'] == 'TARGET_CHANGED'
        backend.photo_id = 'photo-1'
        result = await app.style_compare(str(reference), regions=['subject', 'sky'], restart=True)
        assert isinstance(result, list), result
        renders = [args for cmd, args in backend.commands if cmd == 'region_render']
        assert all(args['regions'] == ['subject', 'sky'] for args in renders[-2:])
        assert (await app.revert_last(confirm=True))['masks_restored'] == '100%'
        assert not backend.photos['photo-1'].get('MaskGroupBasedCorrections')
        await app.bridge.close()
    asyncio.run(check())


def test_broken_user_region_map_keeps_mask_owned(backend, monkeypatch, tmp_path):
    import json
    from PIL import Image

    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), 'orange').save(reference)
        decode = app.refs.regions_from_render
        def broken(rendered, regions):
            if backend.region_render_count == 2:
                for name in rendered['renders'].values():
                    from pathlib import Path
                    Path(name).unlink(missing_ok=True)
                raise ValueError('bad region map')
            return decode(rendered, regions)
        monkeypatch.setattr(app.refs, 'regions_from_render', broken)
        result = await app.style_compare(str(reference))
        assert isinstance(result, list), result
        assert json.loads(result[1].text)['region_reasons']['current'] == 'bad region map'
        _, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        assert set(data['style']['region_mask_ids'].values()) == set(data['tool_masks'])
        assert (await app.revert_last(confirm=True))['masks_restored'] == '100%'
        await app.bridge.close()
    asyncio.run(check())


def test_restart_invalid_reference_preserves_adjusted_mask(backend, monkeypatch, tmp_path):
    from PIL import Image

    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference, invalid = tmp_path / 'ref.jpg', tmp_path / 'bad.jpg'
        Image.new('RGB', (256, 256), 'orange').save(reference)
        invalid.write_bytes(b'not an image')
        assert isinstance(await app.style_compare(str(reference)), list)
        path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        ident = data['style']['region_mask_ids']['subject']
        assert not (await app.mask_set(ident, {'Saturation': -20})).get('error')
        result = await app.style_compare(str(invalid), restart=True)
        assert result['error']['code'] == 'REF_NOT_IMAGE'
        assert session.latest_style_open(backend.catalog_path, 'photo-1')[0] == path
        mask = next(m for m in backend.photos['photo-1']['MaskGroupBasedCorrections']
                    if m['CorrectionID'] == ident)
        assert mask['params']['local_Saturation'] == -20
        assert (await app.revert_last(confirm=True))['masks_restored'] == '100%'
        await app.bridge.close()
    asyncio.run(check())


def test_failed_first_round_retry_reuses_original_session(backend, monkeypatch, tmp_path):
    from PIL import Image
    from lr_style_mcp.bridge import BridgeError

    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), 'orange').save(reference)
        preview = app.preview
        async def fail(photo):
            raise BridgeError('EXPORT_FAILED')
        monkeypatch.setattr(app, 'preview', fail)
        assert (await app.style_compare(str(reference)))['error']['code'] == 'EXPORT_FAILED'
        path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        assert data['style']['in_progress'] and data['tool_masks']
        monkeypatch.setattr(app, 'preview', preview)
        assert isinstance(await app.style_compare(str(reference)), list)
        assert session.latest_style_open(backend.catalog_path, 'photo-1')[0] == path
        assert (await app.revert_last(confirm=True))['masks_restored'] == '100%'
        assert not backend.photos['photo-1'].get('MaskGroupBasedCorrections')
        await app.bridge.close()
    asyncio.run(check())


def test_timed_out_region_blocks_writes_until_revert(backend, monkeypatch, tmp_path):
    from PIL import Image
    from lr_style_mcp.bridge import BridgeError

    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), 'orange').save(reference)
        render = app.render_regions
        async def timeout(photo_id, user_id, regions, keep_masks=False):
            if keep_masks:
                raise BridgeError('LR_BLOCKED')
            return await render(photo_id, user_id, regions, keep_masks)
        monkeypatch.setattr(app, 'render_regions', timeout)
        assert (await app.style_compare(str(reference)))['error']['code'] == 'LR_BLOCKED'
        assert (await app.lr_set_settings({'Vibrance': 10}))['error']['code'] == 'LR_BLOCKED'
        assert (await app.style_compare(str(reference), restart=True))['error']['code'] == 'LR_BLOCKED'
        assert (await app.revert_last(confirm=True))['masks_restored'] == '100%'
        await app.bridge.close()
    asyncio.run(check())


def test_cross_photo_restart_after_nonstyle_session_with_no_net_change(backend, monkeypatch, tmp_path):
    from PIL import Image

    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), 'orange').save(reference)
        assert isinstance(await app.style_compare(str(reference)), list)
        photo = await app.selected()
        current = await app.bridge.call('get_settings', photo_id='photo-1')
        path, data = await app.open_session(backend.catalog_path, photo, current)
        await app.journaled_set(path, data, 'photo-1', {'Vibrance': 10})
        await app.journaled_set(path, data, 'photo-1', {'Vibrance': current['Vibrance']})
        backend.photo_id = 'photo-2'
        assert isinstance(await app.style_compare(str(reference), restart=True), list)
        backend.photo_id = 'photo-1'
        assert (await app.revert_last(confirm=True))['masks_restored'] == '100%'
        assert not backend.photos['photo-1'].get('MaskGroupBasedCorrections')
        await app.bridge.close()
    asyncio.run(check())


def test_cross_photo_restart_when_old_photo_was_removed(backend, monkeypatch, tmp_path):
    import json
    from PIL import Image
    from lr_style_mcp.bridge import BridgeError

    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), 'orange').save(reference)
        assert isinstance(await app.style_compare(str(reference)), list)
        path, _ = session.latest_style_open(backend.catalog_path, 'photo-1')
        backend.photo_id = 'photo-2'
        call = app.bridge.call
        async def missing_old(command, **kwargs):
            if command == 'get_settings' and kwargs.get('photo_id') == 'photo-1':
                raise BridgeError('PHOTO_NOT_FOUND')
            return await call(command, **kwargs)
        monkeypatch.setattr(app.bridge, 'call', missing_old)
        result = await app.style_compare(str(reference), restart=True)
        assert isinstance(result, list), result
        assert json.loads(path.read_text(encoding='utf-8'))['status'] == 'done'
        assert (await app.revert_last(confirm=True))['masks_restored'] == '100%'
        await app.bridge.close()
    asyncio.run(check())


def test_restart_recovers_mask_deletion_when_reply_is_lost(backend, monkeypatch, tmp_path):
    import json
    from PIL import Image
    from lr_style_mcp.bridge import BridgeError

    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), 'orange').save(reference)
        assert isinstance(await app.style_compare(str(reference)), list)
        path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        ident = data['style']['region_mask_ids']['subject']
        assert not (await app.mask_set(ident, {'Saturation': -20})).get('error')
        call = app.bridge.call
        async def lost_reply(command, **kwargs):
            result = await call(command, **kwargs)
            if command == 'mask_delete':
                raise BridgeError('LR_BLOCKED')
            return result
        monkeypatch.setattr(app.bridge, 'call', lost_reply)
        assert (await app.style_compare(str(reference), restart=True))['error']['code'] == 'LR_BLOCKED'
        monkeypatch.setattr(app.bridge, 'call', call)
        result = await app.style_compare(str(reference), restart=True)
        assert isinstance(result, list), result
        assert json.loads(result[1].text)['deleted_region_masks'][0]['params']['Saturation'] == -20
        assert session.latest_style_open(backend.catalog_path, 'photo-1')[0] == path
        assert (await app.revert_last(confirm=True))['masks_restored'] == '100%'
        await app.bridge.close()
    asyncio.run(check())


def test_restart_interruption_preserves_rulebook_flag(backend, monkeypatch, tmp_path):
    import json
    from PIL import Image
    from lr_style_mcp.bridge import BridgeError

    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), 'orange').save(reference)
        assert len(await app.style_compare(str(reference))) == 3
        path, _ = session.latest_style_open(backend.catalog_path, 'photo-1')
        delete = app.delete_region_masks

        async def interrupt(photo, path, data, deleted):
            await delete(photo, path, data, deleted)
            path.with_suffix('.style.npz').unlink(missing_ok=True)
            raise BridgeError('LR_BLOCKED')

        monkeypatch.setattr(app, 'delete_region_masks', interrupt)
        assert (await app.style_compare(str(reference), restart=True))['error']['code'] == 'LR_BLOCKED'
        assert session.latest_style_open(backend.catalog_path, 'photo-1')[1]['style']['rulebook_sent']
        monkeypatch.setattr(app, 'delete_region_masks', delete)
        result = await app.style_compare(str(reference))
        assert len(result) == 2 and json.loads(result[1].text)['round'] == 0
        assert session.latest_style_open(backend.catalog_path, 'photo-1')[0] == path
        assert (await app.revert_last(confirm=True))['masks_restored'] == '100%'
        await app.bridge.close()
    asyncio.run(check())


def test_cancelled_user_region_is_journaled(backend, monkeypatch, tmp_path):
    from PIL import Image

    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), 'orange').save(reference)
        entered, release = asyncio.Event(), asyncio.Event()
        render = app.render_regions
        async def delayed(photo_id, user_id, regions, keep_masks=False):
            if keep_masks:
                entered.set()
                await release.wait()
            return await render(photo_id, user_id, regions, keep_masks)
        monkeypatch.setattr(app, 'render_regions', delayed)
        task = asyncio.create_task(app.style_compare(str(reference)))
        await entered.wait()
        task.cancel()
        release.set()
        try:
            await task
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError('comparison cancellation was lost')
        _, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        assert data['style']['in_progress'] and data['tool_masks']
        assert (await app.revert_last(confirm=True))['masks_restored'] == '100%'
        assert not backend.photos['photo-1'].get('MaskGroupBasedCorrections')
        await app.bridge.close()
    asyncio.run(check())



@pytest.mark.lr
def test_real_style_compare(tmp_path):
    import base64
    import os
    from pathlib import Path
    from lr_style_mcp import refs

    root = os.environ.get('LRSM_REF_DIR')
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1' or not root:
        pytest.skip('Set LRSM_TEST_ALLOW_WRITES=1 and LRSM_REF_DIR')

    async def check():
        photo = await app.selected()
        reference = Path(root) / '14.jpg'
        sha, _ = refs.ref_copy(reference)
        (refs.refs_dir() / (sha + '-subject.npz')).unlink(missing_ok=True)
        try:
            started = time.monotonic()
            result = await app.style_compare(str(reference), restart=True)
            elapsed = time.monotonic() - started
            print('round 0 cold:', elapsed, flush=True)
            assert isinstance(result, list), result
            assert elapsed <= 60  # user decision 2026-11-28: cold round 0 (new reference, cold AI) measured 55 s
            for x in (.2, .5, .8):
                result = await app.add_light('radial', x, .5)
                assert 'mask_id' in result, result
            started = time.monotonic()
            result = await app.style_compare(str(reference))
            elapsed = time.monotonic() - started
            print('round with four masks:', elapsed, flush=True)
            assert isinstance(result, list), result
            assert elapsed <= 15
            composite = tmp_path / 'style-compare.jpg'
            composite.write_bytes(base64.b64decode(result[0].data))
            print('Ảnh ghép để kiểm tra:', composite, flush=True)
            started = time.monotonic()
            result = await app.style_compare(str(reference), restart=True)
            elapsed = time.monotonic() - started
            print('round 0 cached:', elapsed, flush=True)
            assert isinstance(result, list), result
            assert elapsed <= 25
            input('Chọn ảnh B trong Lightroom, rồi nhấn Enter tại đây: ')
            selected_b = await app.selected()
            assert selected_b['photo_id'] != photo['photo_id']
            before = await app.bridge.call('get_settings', photo_id=selected_b['photo_id'])
            assert (await app.lr_set_settings({'Vibrance': 1}))['error']['code'] == 'TARGET_CHANGED'
            after = await app.bridge.call('get_settings', photo_id=selected_b['photo_id'])
            assert before == after
            input('Kiểm tra panel ảnh B không đổi, chọn lại ảnh A, rồi nhấn Enter: ')
            assert (await app.selected())['photo_id'] == photo['photo_id']
            input('Xác nhận ảnh ghép ba khung và dải màu rõ, rồi nhấn Enter: ')
        finally:
            if (await app.selected())['photo_id'] == photo['photo_id']:
                reverted = await app.revert_last(confirm=True)
                assert reverted['restored'] == '100%' and reverted['masks_restored'] == '100%'
            await app.bridge.close()
    asyncio.run(check())


def test_region_maps_off_by_one_pixel_are_resized():
    from lr_style_mcp import style
    alpha = {'subject': np.ones((341, 512), dtype=np.float32)}
    weights = style.region_weights(alpha, (342, 512))
    assert weights['subject'].shape == (342, 512) and weights['subject'].min() > .99
    with pytest.raises(ValueError):
        style.region_weights({'subject': np.ones((512, 341), dtype=np.float32)}, (342, 512))


def test_pin_cannot_be_revived_across_photos(backend, monkeypatch, tmp_path):
    from PIL import Image

    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), 'orange').save(reference)

        def expire(photo_id):
            path, data = session.latest_style_open(backend.catalog_path, photo_id)
            data['style']['last_compare_at'] = time.time() - 31 * 60
            app.save_session(path, data)

        assert isinstance(await app.style_compare(str(reference)), list)
        expire('photo-1')
        backend.photo_id = 'photo-2'
        assert isinstance(await app.style_compare(str(reference)), list)
        assert session.latest_style_open(backend.catalog_path, 'photo-1') is None
        expire('photo-2')
        backend.photo_id = 'photo-1'
        assert isinstance(await app.style_compare(str(reference)), list)
        backend.photo_id = 'photo-2'
        assert (await app.lr_set_settings({'Vibrance': 5}))['error']['code'] == 'TARGET_CHANGED'
        await app.bridge.close()
    asyncio.run(check())


def test_nonsquare_reference_and_render_sizes(backend, monkeypatch, tmp_path):
    import json
    from PIL import Image

    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'wide.jpg'
        pixels = np.zeros((341, 512, 3), dtype=np.uint8)
        pixels[:, :170] = (210, 40, 60)
        pixels[:, 170:340] = (40, 160, 70)
        pixels[:, 340:] = (60, 80, 220)
        Image.fromarray(pixels).save(reference)
        result = await app.style_compare(str(reference))
        assert isinstance(result, list), result
        body = json.loads(result[1].text)
        assert body['round'] == 0 and len(result[1].text) <= 3500
        assert len(body['palette']['reference']) >= 3
        composite = Image.open(__import__('io').BytesIO(__import__('base64').b64decode(result[0].data)))
        assert composite.width > 2.5 * composite.height or composite.width > 600
        assert (await app.revert_last(confirm=True))['restored'] == '100%'
        await app.bridge.close()
    asyncio.run(check())


def test_second_revert_does_not_reapply_style_edits(backend, monkeypatch, tmp_path):
    from PIL import Image

    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        monkeypatch.setattr(app, 'TEMP', tmp_path)
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), 'orange').save(reference)
        original = backend.photos['photo-1'].copy()
        assert isinstance(await app.style_compare(str(reference)), list)
        assert not (await app.lr_set_settings({'Vibrance': 10})).get('error')
        info = await app.bridge.call('ping')
        photo = await app.selected()
        path, data = session.latest_style_open(info['catalog_path'], photo['photo_id'])
        later_path, later = await app.open_session(info['catalog_path'], photo, backend.photos['photo-1'].copy())
        later['written_keys'] = ['Vibrance']
        app.save_session(later_path, later)
        assert not (await app.lr_set_settings({'Vibrance': 5})).get('error')
        first = await app.revert_last(confirm=True)
        assert first['restored'] == '100%', first
        assert backend.photos['photo-1'].get('Vibrance', 0) == original.get('Vibrance', 0)
        second = await app.revert_last(confirm=True)
        assert second.get('error', {}).get('code') == 'NO_SESSION', second
        assert backend.photos['photo-1'].get('Vibrance', 0) == original.get('Vibrance', 0)
        await app.bridge.close()
    asyncio.run(check())


def test_restart_after_region_mask_deleted_by_hand(backend, monkeypatch, tmp_path):
    import json
    from PIL import Image

    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), 'orange').save(reference)
        assert isinstance(await app.style_compare(str(reference)), list)
        backend.photos['photo-1']['MaskGroupBasedCorrections'] = []
        result = await app.style_compare(str(reference), restart=True)
        assert isinstance(result, list), result
        assert json.loads(result[1].text)['deleted_region_masks'][0]['params'] == {}
        assert (await app.revert_last(confirm=True))['restored'] == '100%'
        await app.bridge.close()
    asyncio.run(check())


def test_subject_qc_flags_dark_and_soft():
    start = np.zeros((30, 30, 3))
    start[..., 0] = 60 + np.indices((30, 30)).sum(axis=0) % 2 * 10
    current = start.copy()
    current[..., 0] = 55 + (start[..., 0] - 60) * .5
    subject = {'subject': np.ones((30, 30))}
    qc = app.measure_subject_qc(start, current, subject)
    assert qc['median_l_shift'] == -7.5 and qc['darker']
    assert qc['local_contrast_ratio'] == .5 and qc['softer']
    assert app.measure_subject_qc(start, start, None) is None
