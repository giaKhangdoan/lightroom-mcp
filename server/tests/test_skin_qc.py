import asyncio
import json
import time

import numpy as np
import pytest
from PIL import Image
from scipy.ndimage import binary_erosion

from lr_style_mcp import server as app, session, style
from lr_style_mcp.bridge import Bridge


def lab(lightness=60., chroma=20., hue=50., shape=(64, 64)):
    value = [lightness, chroma * np.cos(np.deg2rad(hue)), chroma * np.sin(np.deg2rad(hue))]
    return np.broadcast_to(value, (*shape, 3)).copy()


def skin_result(start, now, **kwargs):
    return style.skin_flags(start, now, np.ones(start.shape[:2], dtype=bool), **kwargs)


@pytest.mark.parametrize('h0,h,c,expected', [
    (50, 59.99, 20, False), (50, 60.01, 20, True),
    (55, 61.01, 20, True), (55, 60.99, 20, False),
    (61, 64.01, 40, True), (61, 63.99, 40, False),
])
def test_yellow_absolute_relative_and_shift_boundaries(h0, h, c, expected):
    result = skin_result(lab(hue=h0), lab(hue=h, chroma=c))
    assert ('skin_yellow' in result['flags']) is expected
    assert result['start']['h'] == pytest.approx(h0)
    assert result['now']['h'] == pytest.approx(h)


@pytest.mark.parametrize('h0,h,expected', [
    (40, 40, False), (46, 40, True),
    (50, 42.01, False), (50, 41.99, True),
    (44.85, 41.9, False), (44.95, 41.9, True),
])
def test_pink_is_relative_and_has_strict_boundaries(h0, h, expected):
    assert ('skin_pink' in skin_result(lab(hue=h0), lab(hue=h))['flags']) is expected


@pytest.mark.parametrize('lightness,chroma,expected', [
    (64.01, 17.99, True), (63.99, 17.99, False), (64.01, 18.01, False),
])
def test_pale_requires_both_luminance_and_chroma_change(lightness, chroma, expected):
    result = skin_result(lab(), lab(lightness=lightness, chroma=chroma))
    assert ('skin_pale' in result['flags']) is expected


def test_synthetic_pink_pale_failure_blocks_both_flags():
    start, now = lab(hue=50), lab(lightness=66, chroma=15, hue=41)
    masks = style.qc_masks(start, np.ones(start.shape[:2]))
    result = style.qc_flags(start, now, masks)
    assert {'skin_pink', 'skin_pale'} <= set(result['blocking'])
    assert result['skin']['now']['L'] - result['skin']['start']['L'] == pytest.approx(6)


@pytest.mark.parametrize('chroma,expected', [(15.99, True), (16.01, False)])
def test_desaturation_boundary(chroma, expected):
    assert ('skin_desaturated' in skin_result(lab(), lab(chroma=chroma))['flags']) is expected


@pytest.mark.parametrize('scale,expected', [(.849, True), (.851, False)])
def test_skin_flat_laplacian_boundary(scale, expected):
    start = lab()
    start[..., 0] += (np.indices(start.shape[:2]).sum(axis=0) % 2 * 2 - 1) * 3
    now = start.copy()
    now[..., 0] = 60 + (start[..., 0] - 60) * scale
    assert ('skin_flat' in skin_result(start, now)['flags']) is expected


@pytest.mark.parametrize('scale,expected', [(.799, True), (.801, False)])
def test_skin_flat_percentile_range_boundary(scale, expected):
    start = lab()
    start[..., 0] = np.linspace(40, 80, start.shape[1])[None, :]
    now = start.copy()
    now[..., 0] = 60 + (start[..., 0] - 60) * scale
    skin = np.zeros(start.shape[:2], dtype=bool)
    skin[5:-5, 5:-5] = True
    assert ('skin_flat' in style.skin_flags(start, now, skin)['flags']) is expected


@pytest.mark.parametrize('clipped,expected', [(20, False), (21, True)])
def test_new_skin_clipping_is_measured_in_percentage_points(clipped, expected):
    start, now = lab(), lab()
    now.reshape(-1, 3)[:clipped, 0] = 98
    assert ('skin_clipped' in skin_result(start, now)['flags']) is expected


@pytest.mark.parametrize('key', ['Texture', 'Clarity'])
@pytest.mark.parametrize('amount,expected', [(-30.01, True), (-29.99, False)])
def test_smoothing_requires_overlap_and_strict_slider_limit(key, amount, expected):
    start = lab()
    skin = np.zeros(start.shape[:2], dtype=bool)
    skin[20:40, 20:40] = True
    settings = {'MaskGroupBasedCorrections': [{'mask': skin.copy(), key: amount}]}
    result = style.skin_flags(start, start, skin, settings=settings)
    assert ('skin_smooth' in result['flags']) is expected
    settings['MaskGroupBasedCorrections'][0]['mask'] = ~skin
    assert 'skin_smooth' not in style.skin_flags(start, start, skin, settings=settings)['flags']


@pytest.mark.parametrize('ratio,expected', [(.09, True), (.11, False), (.44, False), (.46, True)])
def test_skin_warmth_scene_ratio_bounds(ratio, expected):
    start, now = lab(), lab()
    skin = np.zeros(start.shape[:2], dtype=bool)
    scene = np.zeros_like(skin)
    skin[:, 32:] = True
    scene[:, :20] = True
    now[..., 2][scene] += 4
    now[..., 2][skin] += 4 * ratio
    assert ('skin_warmth' in style.skin_flags(start, now, skin, scene=scene)['flags']) is expected


@pytest.mark.parametrize('scene_shift,expected', [(1.99, False), (2.01, True)])
def test_warmth_is_unmeasurable_when_scene_change_is_too_small(scene_shift, expected):
    start, now = lab(), lab()
    skin = np.zeros(start.shape[:2], dtype=bool)
    skin[:, 32:] = True
    scene = ~skin
    now[..., 2][scene] += scene_shift
    assert ('skin_warmth' in style.skin_flags(start, now, skin, scene=scene)['flags']) is expected


@pytest.mark.parametrize('shift,expected', [(5.99, False), (6.01, True)])
def test_neutral_cast_threshold_and_approved_exclusion(shift, expected):
    start, now = lab(chroma=2), lab(chroma=2)
    neutral = np.ones(start.shape[:2], dtype=bool)
    now[..., 2] += shift
    result = style.neutral_cast(start, now, neutral)
    assert result['delta_ab'] == pytest.approx([0, shift])
    assert result['flag'] is expected
    assert not style.neutral_cast(start, now, neutral, exclude=neutral)['flag']
    partial = neutral.copy()
    partial[:, 32:] = False
    assert style.neutral_cast(start, now, neutral, exclude=partial)['flag'] is expected


@pytest.mark.parametrize('scene_shift,subject_shift,expected', [
    (4, -3, True), (4, 3, False), (1.99, -3, False), (2.01, -3, True),
])
def test_subject_offtone_direction_and_scene_floor(scene_shift, subject_shift, expected):
    start, now = lab(), lab()
    subject = np.zeros(start.shape[:2], dtype=bool)
    subject[:, 32:] = True
    scene = ~subject
    now[..., 2][scene] += scene_shift
    now[..., 2][subject] += subject_shift
    assert style.subject_offtone(start, now, subject, scene)['flag'] is expected


@pytest.mark.parametrize('shift,expected', [(-3.01, True), (-2.99, False)])
def test_subject_darker_preserves_existing_threshold(shift, expected):
    start = lab()
    now = start.copy()
    now[..., 0] += shift
    assert style.subject_qc(start, now, np.ones(start.shape[:2]))['darker'] is expected


@pytest.mark.parametrize('scale,expected', [(.849, True), (.851, False)])
def test_subject_softer_preserves_existing_threshold(scale, expected):
    start = lab()
    start[..., 0] += np.indices(start.shape[:2]).sum(axis=0) % 2 * 4
    now = start.copy()
    now[..., 0] = 62 + (start[..., 0] - 62) * scale
    result = style.subject_qc(start, now, np.ones(start.shape[:2]))
    assert result['softer'] is expected
    masks = style.qc_masks(start, np.ones(start.shape[:2]))
    aggregate = style.qc_flags(start, now, masks)
    assert ('subject_softer' in aggregate['advisory']) is expected
    assert 'subject_softer' not in aggregate['blocking']


def test_subject_skin_erosion_and_neutral_scene_masks():
    start = lab(chroma=3)
    start[12:52, 12:52] = lab(shape=(40, 40))
    subject = np.zeros(start.shape[:2])
    subject[10:54, 10:54] = 1
    masks = style.qc_masks(start, subject)
    expected = binary_erosion(style._skin(start) & (subject > .5), iterations=2)
    assert masks['skin_source'] == 'subject'
    assert np.array_equal(masks['skin'], expected)
    assert masks['neutral'][0, 0] and not masks['neutral'][15, 15]
    assert not np.any(masks['neutral'] & (subject > .5))
    assert masks['scene'][0, 0] and not masks['scene'][30, 30]


@pytest.mark.parametrize('subject', [None, np.zeros((64, 64)), np.empty((0, 0))],
                         ids=['none', 'zero', 'empty'])
def test_fallback_uses_largest_component_with_central_centroid(subject):
    start = lab(chroma=2)
    start[:18, :18] = lab(shape=(18, 18))
    start[20:36, 20:36] = lab(shape=(16, 16))
    start[40:48, 40:48] = lab(shape=(8, 8))
    masks = style.qc_masks(start, subject)
    assert masks['skin_source'] == 'fallback'
    assert masks['skin'][28, 28] and not masks['skin'][5, 5] and not masks['skin'][44, 44]
    assert 'skin_qc_unavailable' in style.qc_flags(start, start, masks)['blocking']


def test_no_skin_remains_explicitly_unavailable_and_input_is_not_modified():
    start = lab(chroma=0)
    original = start.copy()
    masks = style.qc_masks(start, None)
    assert masks['skin'] is None
    assert style.qc_flags(start, start, masks)['blocking'] == ['skin_qc_unavailable']
    assert np.array_equal(start, original)


def test_fallback_rejects_skin_coloured_component_outside_central_sixty_percent():
    start = lab(chroma=2)
    start[:14, :14] = lab(shape=(14, 14))
    masks = style.qc_masks(start, None)
    assert masks['skin'] is None and masks['skin_source'] == 'none'
    assert 'skin_qc_unavailable' in style.qc_flags(start, start, masks)['blocking']


@pytest.mark.slow
def test_qc_added_cost_on_1024px_is_under_150ms():
    start = lab(chroma=3, shape=(1024, 1024)).astype(np.float32)
    subject = np.zeros(start.shape[:2], dtype=np.float32)
    subject[300:700, 350:650] = 1
    start[300:700, 350:650] = lab(shape=(400, 300))
    now = start.copy()
    now[..., 2] += 2
    masks = style.qc_masks(start, subject)
    style.qc_flags(start, now, masks)
    elapsed = []
    for _ in range(5):
        began = time.perf_counter()
        style.qc_flags(start, now, masks)
        elapsed.append((time.perf_counter() - began) * 1000)
    assert np.median(elapsed) <= 150, elapsed


@pytest.mark.parametrize('source', ['fallback', 'none'])
def test_style_compare_freezes_masks_and_manual_skin_check_is_round_specific(
        backend, monkeypatch, tmp_path, source):
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        original_masks = style.qc_masks

        def unavailable(start, subject):
            masks = original_masks(start, subject)
            masks['skin_source'] = source
            if source == 'none':
                masks['skin'] = None
            return masks

        monkeypatch.setattr(style, 'qc_masks', unavailable)
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (170, 120, 90)).save(reference)
        try:
            first = await app.style_compare(str(reference))
            assert isinstance(first, list), first
            body = json.loads(first[1].text)
            assert body['qc']['skin_source'] == source
            assert 'skin_qc_unavailable' in body['qc_blocking']
            path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
            with np.load(path.with_suffix('.style.npz'), allow_pickle=False) as archive:
                frozen = {key: archive[key].copy() for key in archive.files if key.startswith('qc_')}
            assert {'qc_skin', 'qc_neutral', 'qc_scene', 'qc_subject', 'qc_skin_source'} <= frozen.keys()
            note = 'The visible skin keeps its natural colour and texture.'
            second = await app.style_compare(str(reference), skin_check=note)
            assert isinstance(second, list), second
            compact = json.loads(second[1].text)
            assert 'skin_qc_unavailable' not in compact['qc_blocking']
            assert len(second[1].text) <= 2000
            assert len(json.dumps({key: compact[key] for key in ('qc_blocking', 'qc_advisory')})) <= 400
            _, saved = session.latest_style_open(backend.catalog_path, 'photo-1')
            assert saved['style']['rounds'][-1]['skin_check'] == note
            with np.load(path.with_suffix('.style.npz'), allow_pickle=False) as archive:
                assert all(np.array_equal(archive[key], value) for key, value in frozen.items())
            third = await app.style_compare(str(reference))
            assert 'skin_qc_unavailable' in json.loads(third[1].text)['qc_blocking']
            reverted = await app.revert_last(confirm=True)
            assert reverted['restored'] == reverted['masks_restored'] == '100%'
        finally:
            await app.bridge.close()
    asyncio.run(check())


@pytest.mark.parametrize('note', ['', 'short', ' ' * 24, 123])
def test_invalid_skin_check_is_rejected_before_lightroom_commands(backend, monkeypatch, tmp_path, note):
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), 'gray').save(reference)
        offset = len(backend.commands)
        try:
            result = await app.style_compare(str(reference), skin_check=note)
            assert result['error']['code'] == 'INVALID_ARGUMENT'
            assert backend.commands[offset:] == []
        finally:
            await app.bridge.close()
    asyncio.run(check())


def test_risky_skin_key_warning_does_not_block_an_authorized_write(backend, monkeypatch, tmp_path):
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (170, 120, 90)).save(reference)
        try:
            assert isinstance(await app.style_compare(str(reference)), list)
            path, data = session.latest_style_open(backend.catalog_path, 'photo-1')
            data['style']['skin_start'] = 50
            app.save_session(path, data)
            result = await app.lr_set_settings({'HueAdjustmentOrange': 5})
            assert not result.get('error') and not result.get('failed'), result
            assert result['skin_risky_keys'] == ['HueAdjustmentOrange']
            assert 'skin' in result['hint'].lower()
            assert backend.settings['HueAdjustmentOrange'] == 5
            assert (await app.revert_last(confirm=True))['restored'] == '100%'
        finally:
            await app.bridge.close()
    asyncio.run(check())


def test_manual_skin_check_only_clears_unavailability_and_best_uses_qc_flags(
        backend, monkeypatch, tmp_path):
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        original_qc = style.qc_flags

        def blocked(*args, **kwargs):
            result = original_qc(*args, **kwargs)
            result['blocking'] = ['skin_pink', 'skin_qc_unavailable']
            return result

        monkeypatch.setattr(style, 'qc_flags', blocked)
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (170, 120, 90)).save(reference)
        try:
            note = 'Skin looks natural on this comparison.'
            result = await app.style_compare(str(reference), skin_check=note)
            assert isinstance(result, list), result
            body = json.loads(result[1].text)
            assert body['qc_blocking'] == ['skin_pink']
            assert body['best_round'] is None
            assert (await app.revert_last(confirm=True))['restored'] == '100%'
        finally:
            await app.bridge.close()
    asyncio.run(check())


def test_best_round_uses_explicit_qc_instead_of_legacy_skin_gate(backend, monkeypatch, tmp_path):
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        original_qc = style.qc_flags

        def advisory_only(*args, **kwargs):
            result = original_qc(*args, **kwargs)
            result['blocking'], result['advisory'] = [], ['skin_desaturated']
            return result

        monkeypatch.setattr(style, 'qc_flags', advisory_only)
        monkeypatch.setattr(app, 'skin_ok', lambda *args: False)
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (170, 120, 90)).save(reference)
        try:
            result = await app.style_compare(str(reference))
            assert isinstance(result, list), result
            body = json.loads(result[1].text)
            assert body['qc_blocking'] == [] and body['qc_advisory'] == ['skin_desaturated']
            assert body['best_round'] == 0
            assert (await app.revert_last(confirm=True))['restored'] == '100%'
        finally:
            await app.bridge.close()
    asyncio.run(check())


@pytest.mark.parametrize('inverted,category,expected', [
    (False, 2, True), (True, 2, False), (False, 5, False),
])
def test_smoothing_sdk_skin_parts_respects_inversion_and_other_parts(inverted, category, expected):
    start = lab()
    settings = {'MaskGroupBasedCorrections': [{
        'LocalTexture': -.31,
        'CorrectionMasks': [{'What': 'Mask/Image', 'MaskSubType': 1,
                             'MaskSubCategoryID': category, 'MaskInverted': inverted}],
    }]}
    assert ('skin_smooth' in skin_result(start, start, settings=settings)['flags']) is expected


@pytest.mark.parametrize('max_flags', [False, True], ids=['normal', 'max-flags'])
def test_round_one_json_budget_with_twenty_five_real_slider_caps(backend, monkeypatch, tmp_path, max_flags):
    async def check():
        monkeypatch.setattr(app, 'bridge', Bridge(backend.path))
        blocking = ['skin_yellow', 'skin_pale', 'subject_offtone', 'subject_darker']
        advisory = ['skin_desaturated', 'skin_flat', 'skin_clipped', 'skin_smooth',
                    'skin_warmth', 'neutral_cast', 'subject_softer']
        if max_flags:
            original_qc = style.qc_flags

            def flagged(*args, **kwargs):
                result = original_qc(*args, **kwargs)
                result['blocking'], result['advisory'] = blocking.copy(), advisory.copy()
                return result

            monkeypatch.setattr(style, 'qc_flags', flagged)
        reference = tmp_path / 'ref.jpg'
        Image.new('RGB', (256, 256), (170, 120, 90)).save(reference)
        try:
            first = await app.style_compare(str(reference))
            assert isinstance(first, list), first
            keys = [prefix + band for prefix in ('HueAdjustment', 'SaturationAdjustment',
                                                'LuminanceAdjustment')
                    for band in ('Red', 'Orange', 'Yellow', 'Green', 'Aqua', 'Blue', 'Purple', 'Magenta')]
            keys.append('Vibrance')
            settings = {key: backend.settings[key] + 2 for key in keys}
            written = await app.lr_set_settings(settings)
            assert not written.get('error') and not written.get('failed'), written
            result = await app.style_compare(str(reference))
            assert isinstance(result, list), result
            body = json.loads(result[1].text)
            assert body['round'] == 1 and body['sliders'] == '25/25'
            assert 'masks' in body
            if max_flags:
                assert body['qc_blocking'] == blocking and body['qc_advisory'] == advisory
                assert set(body.get('caps_hint', {})) <= set(keys)
            else:
                assert set(body['caps_hint']) == set(keys)
                assert all(body['caps_hint'][key] == 1 for key in keys)
            assert {'skin', 'skin_source', 'neutral_cast', 'subject_offtone', 'subject'} <= body['qc'].keys()
            assert isinstance(body['qc_blocking'], list) and isinstance(body['qc_advisory'], list)
            print('25-slider round JSON:', len(result[1].text), 'characters; max_flags=', max_flags)
            assert len(result[1].text) <= 2000, (len(result[1].text), result[1].text)
            reverted = await app.revert_last(confirm=True)
            assert reverted['restored'] == reverted['masks_restored'] == '100%'
        finally:
            await app.bridge.close()
    asyncio.run(check())
