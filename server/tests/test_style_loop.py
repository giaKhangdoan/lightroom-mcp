import asyncio
import json
import os
import time
from pathlib import Path

import pytest
from PIL import Image

from lr_style_mcp import server as app, session
from lr_style_mcp.bridge import Bridge


def test_loop_guards_feedback_restore(backend, monkeypatch, tmp_path):
    async def run():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        backend.is_raw = False
        ref = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (180, 120, 90)).save(ref)
        original = backend.settings.copy()
        assert isinstance(await app.style_compare(str(ref)), list)
        path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        base = backend.settings['IncrementalTemperature']
        # First edits of a stage may be decisive (±25 Temp, ±40 HSL/Calibration); later rounds only refine.
        result = await app.lr_set_settings({'IncrementalTemperature': base + 30})
        assert result['error']['code'] == 'STEP_LIMIT' and result['error']['allowed']['IncrementalTemperature'] == [
            base - 25, base + 25]
        assert not (await app.lr_set_settings({'SaturationAdjustmentOrange': 40, 'RedHue': -40})).get('error')
        assert not (await app.lr_set_settings({'IncrementalTemperature': base + 8})).get('error')
        assert isinstance(await app.style_compare(str(ref)), list)
        assert (await app.lr_set_settings({'SaturationAdjustmentOrange': 60}))['error']['code'] == 'STEP_LIMIT'
        assert (await app.lr_set_settings({'IncrementalTemperature': base}))['error']['code'] == 'STEP_LIMIT'
        assert not (await app.lr_set_settings({'IncrementalTemperature': base + 4})).get('error')
        assert 'settings' in await app.style_restore_round(0)
        # Limits now count from the restored round, so moving away from round 1 is allowed again.
        assert not (await app.lr_set_settings({'IncrementalTemperature': base - 8})).get('error')
        mask = (await app.mask_create('subject'))['mask_id']
        assert not (await app.mask_set(mask, {'Saturation': -40})).get('error')
        assert (await app.mask_set(mask, {'Saturation': -80}))['error']['code'] == 'STEP_LIMIT'
        assert (await app.lr_set_settings({'Exposure2012': .1}))['error']['code'] == 'BRIGHTNESS_LOCKED'
        backend.settings['Vibrance'] = 20
        assert 'Vibrance' in (await app.style_feedback('Giảm màu'))['error']['fields']
        assert (await app.style_feedback('Giảm màu', brightness='match', confirm=True))['stage'] == 2
        assert not (await app.lr_set_settings({'Exposure2012': .1})).get('error')
        assert session.latest_style_open(backend.catalog_path, 'photo-1')[0] == path
        result = await app.revert_last(confirm=True)
        assert result['restored'] == result['masks_restored'] == '100%'
        assert backend.settings['Vibrance'] == original['Vibrance']
        await app.bridge.close()
    asyncio.run(run())


def test_round_limit():
    assert app.SOFT_ROUNDS == 12 and app.soft_rounds(60) == 9
    now = time.time()
    data = {'status': 'open', 'style': {'last_compare_at': now, 'started_at': now - 575, 'round': 0}}
    with pytest.raises(app.BridgeError, match='ROUND_LIMIT'):
        app.check_round_limit(data)
    data['style']['started_at'] = now
    data['style']['round'] = app.SOFT_ROUNDS + 2
    with pytest.raises(app.BridgeError, match='ROUND_LIMIT'):
        app.check_round_limit(data)


@pytest.mark.lr
def test_real_loop():
    root = os.environ.get('LRSM_REF_DIR')
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1' or not root:
        pytest.skip('Set LRSM_TEST_ALLOW_WRITES=1 and LRSM_REF_DIR')

    async def run():
        try:
            print('Bắt đầu vòng 0 với ảnh mẫu 14.jpg.', flush=True)
            assert isinstance(await app.style_compare(str(Path(root) / '14.jpg'), regions=['subject']), list)
            photo = await app.selected()
            initial = await app.bridge.call('get_settings', photo_id=photo['photo_id'])
            vibrance = initial.get('Vibrance', 0)
            step = 5 if vibrance <= 95 else -5
            assert not (await app.lr_set_settings({'Vibrance': vibrance + step})).get('error')
            mask = (await app.mask_create('subject'))['mask_id']
            assert isinstance(await app.style_compare(str(Path(root) / '14.jpg'), regions=['subject']), list)
            photo = await app.selected()
            round_one = await app.bridge.call('get_settings', photo_id=photo['photo_id'])
            print('Đã lưu vòng 1 với mask AI.', flush=True)
            input('Trong Lightroom, panel Masking có 2 mask Subject. Xoá mask được tạo SAU (số lớn hơn, '
                  'ví dụ "Mask 2"), giữ nguyên mask còn lại; nhấn Enter khi xong: ')
            after = await app.bridge.call('get_settings', photo_id=photo['photo_id'])
            masks = after.get('MaskGroupBasedCorrections') or []
            assert not any(m['CorrectionID'] == mask for m in masks), (
                'Mask mới nhất chưa bị xoá; hãy chạy lại test và xoá đúng mask')
            restored = await app.style_restore_round(1)
            assert 'settings' in restored, restored
            assert restored['settings']['MaskGroupBasedCorrections'] == round_one['MaskGroupBasedCorrections']
            assert any(m['CorrectionID'] == mask for m in restored['settings']['MaskGroupBasedCorrections'])
            input('Kiểm tra mask Subject đã hiện lại trong panel Masking; nhấn Enter khi xong: ')
            input('Trong panel Basic, chỉnh tay slider Vibrance thêm 5 đơn vị; nhấn Enter khi xong: ')
            feedback = await app.style_feedback('Người dùng yêu cầu tiếp tục', confirm=True)
            assert feedback.get('stage') == 2, feedback
            current = await app.bridge.call('get_settings', photo_id=photo['photo_id'])
            saturation = current.get('Saturation', 0)
            assert not (await app.lr_set_settings(
                {'Saturation': saturation + (5 if saturation <= 95 else -5)})).get('error')
            assert 'mask_id' in await app.mask_create('subject')
            print('Đã hoàn tất hai giai đoạn; chuẩn bị hoàn tác.', flush=True)
        finally:
            reverted = await app.revert_last(confirm=True)
            print('Kết quả hoàn tác:', reverted, flush=True)
            assert reverted['restored'] == reverted['masks_restored'] == '100%'
            await app.bridge.close()
    asyncio.run(run())


def test_restore_and_expired_feedback(backend, monkeypatch, tmp_path):
    async def run():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        ref = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (170, 110, 100)).save(ref)
        assert isinstance(await app.style_compare(str(ref)), list)
        mask = (await app.mask_create('subject'))['mask_id']
        assert isinstance(await app.style_compare(str(ref)), list)
        path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        saved = data['style']['rounds'][-1]['settings']['MaskGroupBasedCorrections']
        assert not (await app.mask_delete(mask)).get('error')
        assert not (await app.lr_set_settings({'Vibrance': 5})).get('error')
        path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        data['style']['stage_started_at'] = time.time() - 600
        data['style']['round'] = 9
        session.save(path, data)
        assert (await app.lr_set_settings({'Saturation': 1}))['error']['code'] == 'ROUND_LIMIT'
        backend.settings['Contrast2012'] = 15  # user edit the tool never wrote
        result = await app.style_restore_round(1)
        assert result['settings']['MaskGroupBasedCorrections'] == saved
        path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        assert mask in data['tool_masks'] and data['last_written_settings'] == result['settings']
        assert backend.settings['Vibrance'] == data['start_settings']['Vibrance']
        data['style']['last_compare_at'] = time.time() - 2700
        session.save(path, data)
        backend.settings['Vibrance'] = 20
        assert (await app.style_feedback('Điều chỉnh', confirm=True))['stage'] == 2
        count = backend.region_render_count
        result = await app.style_compare(str(ref))
        assert isinstance(result, list) and json.loads(result[1].text)['round'] == 1
        assert backend.region_render_count == count
        assert session.latest_style_open(backend.catalog_path, 'photo-1')[0] == path
        assert (await app.revert_last(confirm=True))['restored'] == '100%'
        assert backend.settings['Vibrance'] == 0
        assert backend.settings['Contrast2012'] == data['start_settings'].get('Contrast2012', 0)
        await app.bridge.close()
    asyncio.run(run())


def test_stop_best_and_slider_cap(backend, monkeypatch, tmp_path):
    async def run():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        ref = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (150, 110, 90)).save(ref)
        scores = iter([5.0, 4.95, 4.93, 4.92, 4.91])
        monkeypatch.setattr(app.target, 'chroma_delta_e', lambda *args: {'all': next(scores)})
        zones = iter([5.0, 3.0, 4.0, 4.0, 4.0])
        monkeypatch.setattr(app, 'style_differences', lambda *args: ([], next(zones)))
        flags = iter([[], ['skin_pink'], [], [], []])
        original_qc = app.style.qc_flags
        def controlled_qc(*args, **kwargs):
            result = original_qc(*args, **kwargs)
            result['blocking'] = next(flags)
            return result
        monkeypatch.setattr(app.style, 'qc_flags', controlled_qc)
        stops = []
        for i in range(5):
            result = await app.style_compare(str(ref))
            assert isinstance(result, list), result
            body = json.loads(result[1].text)
            stops.append(body.get('stop_suggested'))
        # Round 1 has the smallest distance but fails the skin check.
        assert body['best_round'] == 2 and stops[2] is None and stops[-1] == 'plateau'
        keys = [k for k in app.bridge.keys['keys'] if k != 'Exposure2012'][:26]
        settings = {k: backend.settings[k] for k in keys}
        assert (await app.lr_set_settings(settings))['error']['code'] == 'TOO_MANY_SLIDERS'
        path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        data['style']['stage_started_at'] = time.time() - 575
        session.save(path, data)
        assert (await app.lr_set_settings({'Vibrance': 1}))['error']['code'] == 'ROUND_LIMIT'
        assert (await app.style_feedback('Tiếp tục'))['stage'] == 2
        assert not (await app.lr_set_settings({'Vibrance': 1})).get('error')
        assert (await app.revert_last(confirm=True))['restored'] == '100%'
        await app.bridge.close()
    asyncio.run(run())


def test_elapsed_and_expiry(backend, monkeypatch, tmp_path):
    async def run():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        backend.is_raw = False
        ref = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (180, 130, 90)).save(ref)
        assert isinstance(await app.style_compare(str(ref)), list)
        path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        data['style']['stage_started_at'] = time.time() - 575
        session.save(path, data)
        assert (await app.style_draft())['error']['code'] == 'ROUND_LIMIT'
        assert (await app.mask_create('subject'))['error']['code'] == 'ROUND_LIMIT'
        assert (await app.add_light('radial', .25, .25))['error']['code'] == 'ROUND_LIMIT'
        result = await app.style_compare(str(ref))
        body = json.loads(result[1].text)
        assert body['stop_suggested'] == 'time' and 'revert_last' in body['session_note'], body
        assert (await app.style_feedback('Feedback'))['stage'] == 2
        path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
        data['style']['last_compare_at'] = time.time() - 1801
        session.save(path, data)
        result = await app.lr_set_settings({'IncrementalTemperature': 25})
        assert not result.get('error'), result
        assert (await app.revert_last(confirm=True))['restored'] == '100%'
        await app.bridge.close()
    asyncio.run(run())


@pytest.mark.lr
def test_real_calibration():
    if os.environ.get('LRSM_TEST_ALLOW_WRITES') != '1':
        pytest.skip('Set LRSM_TEST_ALLOW_WRITES=1')

    async def run():
        written = False
        try:
            info = await app.bridge.call('ping')
            photo = await app.selected()
            if any(session.live_style(d, time.time()) for _, d in session.open_styles(info['catalog_path'])):
                pytest.skip('Đang có phiên chép phong cách mở; hoàn tác hoặc đợi 30 phút rồi chạy lại')
            values = {'RedHue': 20, 'BlueSaturation': 30, 'ShadowTint': -10}
            result = await app.lr_set_settings(values)
            print('Calibration:', result, flush=True)
            written = not result.get('error')
            assert written, result
            assert {k: result['readback'][k] for k in values} == values
        finally:
            if written:  # never undo a session this test did not write
                reverted = await app.revert_last(confirm=True)
                print('Kết quả hoàn tác:', reverted, flush=True)
                assert reverted['restored'] == '100%'
            await app.bridge.close()
    asyncio.run(run())


def test_grading_hue_steps_are_circular_and_free_at_zero_saturation(backend, monkeypatch, tmp_path):
    async def run():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        ref = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (120, 150, 140)).save(ref)
        assert isinstance(await app.style_compare(str(ref)), list)
        # Real LR draft: hue 154 at saturation 0 was clamped to 40 (orange instead of green).
        assert not (await app.lr_set_settings({'SplitToningShadowHue': 154, 'SplitToningShadowSaturation': 10})
                    ).get('error')
        assert isinstance(await app.style_compare(str(ref)), list)
        assert not (await app.lr_set_settings({'SplitToningShadowHue': 170})).get('error')
        result = await app.lr_set_settings({'SplitToningShadowHue': 300})
        assert result['error']['code'] == 'STEP_LIMIT', result
        assert (await app.revert_last(confirm=True))['restored'] == '100%'
        await app.bridge.close()
    asyncio.run(run())
