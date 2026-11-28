import asyncio
import json
import os
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from lr_style_mcp import refs, server as app, session, style
from lr_style_mcp.bridge import Bridge, BridgeError


def run(coro):
    return asyncio.run(coro)


def test_cache_and_detection(backend, monkeypatch, tmp_path):
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        source = tmp_path / 'one.jpg'
        Image.new('RGB', (512, 512), 'gray').save(source)
        other = tmp_path / 'two.jpg'
        other.write_bytes(source.read_bytes())
        sha, ref = await app.ensure_reference(source)
        first = await refs.reference_regions(sha, ref, 'photo-1', ['subject'], app.render_regions)
        sha2, _ = refs.ref_copy(other)
        before = len(backend.commands)
        second = await refs.reference_regions(sha2, ref, 'photo-1', ['subject'], app.render_regions)
        assert len(backend.commands) == before and backend.region_render_count == 1
        np.testing.assert_array_equal(first['regions']['subject'], second['regions']['subject'])
        mask = first['regions']['subject'] >= .5
        truth = np.zeros(mask.shape, bool)
        truth[:, :mask.shape[1] // 2] = True
        assert (mask & truth).sum() / (mask | truth).sum() >= .9
        backend.no_detection.add('subject')
        missing = await refs.reference_regions(sha, ref, 'photo-1', ['subject', 'sky'], app.render_regions)
        assert missing['confidence']['subject'] == 'none'
        cache = refs.refs_dir() / (sha + '-sky-subject.npz')
        assert not cache.exists()
        before = backend.region_render_count
        backend.no_detection.remove('subject')
        backend.no_detection.add('sky')
        recovered = await refs.reference_regions(sha, ref, 'photo-1', ['subject', 'sky'], app.render_regions)
        assert backend.region_render_count == before + 1 and recovered['detected']['subject']
        assert cache.exists() and recovered['confidence']['sky'] == 'none'
        before = backend.region_render_count
        await refs.reference_regions(sha, ref, 'photo-1', ['subject', 'sky'], app.render_regions)
        assert backend.region_render_count == before
        refs.save_regions(cache, missing)
        await refs.reference_regions(sha, ref, 'photo-1', ['subject', 'sky'], app.render_regions)
        assert backend.region_render_count == before + 1
        assert list(style.region_weights({}, (2, 2))) == ['all']
        await refs.reference_regions(sha, ref, 'photo-1', ['sky'], app.render_regions)
        assert not (refs.refs_dir() / (sha + '-sky.npz')).exists()
        fallback = await refs.reference_regions('0' * 40, None, 'photo-1', ['subject'], app.render_regions)
        assert fallback['regions'] is None and fallback['reason'] == 'REF_IMPORT_FAILED'
        await app.bridge.close()
    run(check())


def test_session_budget_and_revert(backend, monkeypatch):
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        photo = await app.selected()
        path, data = await app.open_session(backend.catalog_path, photo, backend.settings.copy())
        data['style'] = {'last_compare_at': time.time()}
        app.save_session(path, data)
        result = await app.user_regions(photo, path, data, ['subject'])
        stored = json.loads(path.read_text(encoding='utf-8'))
        ident = result['region_mask_ids']['subject']
        assert stored['tool_masks'] == [ident] and stored['masks_touched']
        assert stored['last_written_settings'] == backend.settings
        assert backend.settings['MaskGroupBasedCorrections'][-1]['params']['local_Exposure'] == 0
        assert app.current_regions(stored)['region_mask_ids']['subject'] == ident
        assert (await app.revert_last())['masks_restored'] == '100%'
        assert not backend.settings.get('MaskGroupBasedCorrections')
        stored['tool_masks'] = []
        count = backend.region_render_count
        invalid = app.current_regions(stored)
        assert invalid['regions'] is None and invalid['confidence']['subject'] == 'none'
        assert 'round 0' in invalid['hint']
        assert backend.region_render_count == count
        path, data = await app.open_session(backend.catalog_path, photo, backend.settings.copy())
        data.update(style={'last_compare_at': time.time()}, tool_masks=['a', 'b', 'c'])
        app.save_session(path, data)
        with pytest.raises(BridgeError) as exc:
            await app.user_regions(photo, path, data, ['subject', 'sky'])
        assert exc.value.code == 'MASK_LIMIT'
        assert backend.region_render_count == count
        data['tool_masks'].append('d')
        app.save_session(path, data)
        assert (await app.mask_create('subject'))['error']['code'] == 'MASK_LIMIT'
        assert (await app.add_light('radial', .5, .5))['error']['code'] == 'MASK_LIMIT'
        await app.bridge.close()
    run(check())


def test_budget_survives_manual_drift(backend, monkeypatch):
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        photo = await app.selected()
        path, data = await app.open_session(backend.catalog_path, photo, backend.settings.copy())
        data.update(style={'last_compare_at': time.time()}, tool_masks=['a', 'b', 'c'])
        app.save_session(path, data)
        backend.settings['Exposure2012'] = 1
        assert 'mask_id' in await app.add_light('radial', .5, .5)
        saved = json.loads(path.read_text(encoding='utf-8'))
        assert len(saved['tool_masks']) == 4 and 'Exposure2012' in saved['written_keys']
        assert (await app.mask_create('subject'))['error']['code'] == 'MASK_LIMIT'
        await app.bridge.close()
    run(check())


def test_failed_cleanup_is_journaled(backend, monkeypatch):
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        photo = await app.selected()
        path, data = await app.open_session(backend.catalog_path, photo, backend.settings.copy())
        original = app.render_regions
        async def fail(photo_id, user_id, regions, keep_masks):
            return await app.bridge.call('region_render', photo_id=photo_id, user_photo_id=user_id,
                                         regions=regions, keep_masks=keep_masks, out_dir=str(app.TEMP),
                                         refs_dir=str(refs.refs_dir()), fail_after='render')
        monkeypatch.setattr(app, 'render_regions', fail)
        backend.mask_delete_fails = True
        with pytest.raises(BridgeError) as exc:
            await app.user_regions(photo, path, data, ['subject'])
        remaining = exc.value.details['remaining_mask_ids']
        assert remaining and json.loads(path.read_text(encoding='utf-8'))['tool_masks'] == remaining
        backend.mask_delete_fails = False
        monkeypatch.setattr(app, 'render_regions', original)
        assert (await app.revert_last())['masks_restored'] == '100%'
        assert not backend.settings.get('MaskGroupBasedCorrections')
        await app.bridge.close()
    run(check())


def test_cleanup_regions(tmp_path):
    root = session.directory()
    root.mkdir(parents=True)
    path = root / 'old.json'
    path.write_text('{}')
    region = path.with_suffix('.regions.npz')
    region.write_bytes(b'cache')
    target = path.with_suffix('.style.npz')
    target.write_bytes(b'cache')
    os.utime(path, (time.time() - 31 * 86400,) * 2)
    orphan = root / 'orphan.regions.npz'
    orphan.write_bytes(b'cache')
    os.utime(orphan, (time.time() - 31 * 86400,) * 2)
    fresh = root / 'fresh.npz'
    fresh.write_bytes(b'cache')
    session.cleanup()
    assert not path.exists() and not region.exists() and not target.exists() and not orphan.exists()
    assert fresh.exists()


def test_invalid_cache_and_regions(backend, monkeypatch, tmp_path):
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        source = tmp_path / 'ref.jpg'
        Image.new('RGB', (64, 64), 'gray').save(source)
        sha, ref = await app.ensure_reference(source)
        cache = refs.refs_dir() / (sha + '-subject.npz')
        cache.write_bytes(b'garbage')
        result = await refs.reference_regions(sha, ref, 'photo-1', ['subject'], app.render_regions)
        assert result['detected']['subject'] and backend.region_render_count == 1
        assert refs.load_regions(cache)['detected']['subject']
        bad = tmp_path / 'bad.npz'
        bad.write_bytes(b'garbage')
        assert app.current_regions({'regions_path': str(bad)})['confidence']['subject'] == 'none'
        for kinds in ([], ['subject', 'subject']):
            with pytest.raises(ValueError):
                await refs.reference_regions(sha, ref, 'photo-1', kinds, app.render_regions)
        await app.bridge.close()
    run(check())


def test_render_error_survives_readback_failure(backend, monkeypatch):
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        photo = await app.selected()
        path, data = await app.open_session(backend.catalog_path, photo, backend.settings.copy())
        async def fail_render(*args, **kwargs):
            raise BridgeError('RENDER_FAILED', remaining_mask_ids=['remaining'])
        async def fail_readback(*args, **kwargs):
            raise BridgeError('READBACK_TIMEOUT')
        monkeypatch.setattr(app, 'render_regions', fail_render)
        monkeypatch.setattr(app, 'stable_settings', fail_readback)
        with pytest.raises(BridgeError) as exc:
            await app.user_regions(photo, path, data, ['subject'])
        assert exc.value.code == 'RENDER_FAILED'
        assert json.loads(path.read_text(encoding='utf-8'))['tool_masks'] == ['remaining']
        await app.bridge.close()
    run(check())


@pytest.mark.parametrize('operation', ['mask_create', 'add_light'])
def test_done_style_does_not_adopt_drift_or_limit_masks(backend, monkeypatch, operation):
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        photo = await app.selected()
        path, data = await app.open_session(backend.catalog_path, photo, backend.settings.copy())
        data.update(style={'last_compare_at': time.time()}, status='done', tool_masks=['a', 'b', 'c', 'd'])
        app.save_session(path, data)
        backend.settings['Exposure2012'] = 1
        result = (await app.mask_create('subject') if operation == 'mask_create'
                  else await app.add_light('radial', .5, .5))
        assert 'mask_id' in result
        saved = json.loads(path.read_text(encoding='utf-8'))
        assert saved['status'] == 'done' and saved['last_written_settings'] != backend.settings
        assert 'Exposure2012' not in saved['written_keys']
        await app.bridge.close()
    run(check())


@pytest.mark.lr
def test_real_region_maps():
    root = os.environ.get('LRSM_REF_DIR')
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1' or not root:
        pytest.skip('Set LRSM_TEST_ALLOW_WRITES=1 and LRSM_REF_DIR')
    async def check():
        photo = await app.selected()
        sha, ref = await app.ensure_reference(Path(root) / '14.jpg')
        cache = refs.refs_dir() / (sha + '-subject.npz')
        cache.unlink(missing_ok=True)
        started = time.monotonic()
        result = await refs.reference_regions(sha, ref, photo['photo_id'], ['subject'], app.render_regions)
        elapsed = time.monotonic() - started
        print('reference cold seconds:', elapsed, flush=True)
        assert result['detected']['subject'] and elapsed <= 25
        started = time.monotonic()
        await refs.reference_regions(sha, ref, photo['photo_id'], ['subject'], app.render_regions)
        assert time.monotonic() - started <= 1
        sha2, ref2 = await app.ensure_reference(Path(root) / '13.jpg')
        (refs.refs_dir() / (sha2 + '-subject.npz')).unlink(missing_ok=True)
        started = time.monotonic()
        warm = await refs.reference_regions(sha2, ref2, photo['photo_id'], ['subject'], app.render_regions)
        elapsed = time.monotonic() - started
        print('reference warm seconds:', elapsed, flush=True)
        assert warm['detected']['subject'] and elapsed <= 20
        settings = await app.bridge.call('get_settings', photo_id=photo['photo_id'])
        info = await app.bridge.call('ping')
        path, data = await app.open_session(info['catalog_path'], photo, settings)
        try:
            started = time.monotonic()
            result = await app.user_regions(photo, path, data, ['subject'])
            elapsed = time.monotonic() - started
            print('user seconds:', elapsed, 'mask:', result['region_mask_ids'], flush=True)
            assert result['detected']['subject'] and elapsed <= 20
        finally:
            reverted = await app.revert_last()
            print('revert:', reverted, flush=True)
            assert reverted['restored'] == '100%' and reverted['masks_restored'] == '100%'
            await app.bridge.close()
    run(check())

