import copy
import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

spec = importlib.util.spec_from_file_location('run_eval', Path(__file__).parents[2] / 'eval' / 'run_eval.py')
eval_tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(eval_tool)


@pytest.fixture
def pairs(tmp_path):
    image = tmp_path / 'ref.jpg'
    Image.new('RGB', (20, 20), (128, 128, 128)).save(image)
    result = []
    for index in range(11):
        result.append({'id': str(index), 'reference': str(image), 'photo': f'{index}.jpg',
                       'split': 'tune' if index < 5 else 'score', 'excluded_from_score': index == 10,
                       'tags': [], 'neutral_roi': None, 'brightness': 'keep'})
    result[5]['tags'] = ['nang_vang']
    result[5]['neutral_roi'] = {'reference': [0, 0, 1, 1], 'photo': [0, 0, 1, 1]}
    result[6]['tags'] = ['tuyet_rung']
    return result


def test_check_valid(pairs):
    assert eval_tool.check(pairs) == []


@pytest.mark.parametrize('kind', [
    'count', 'tag', 'roi', 'reference', 'todo', 'duplicate', 'brightness', 'photo',
])
def test_check_invalid(pairs, kind):
    pairs = copy.deepcopy(pairs)
    if kind == 'count': pairs.pop()
    if kind == 'tag': pairs[5]['tags'] = []
    if kind == 'roi': pairs[5]['neutral_roi']['photo'] = [0, 0, 1.1, 1]
    if kind == 'reference': pairs[0]['reference'] = 'missing.jpg'
    if kind == 'todo': pairs[0]['photo'] = 'TODO'
    if kind == 'duplicate': pairs[0]['id'] = pairs[1]['id']
    if kind == 'brightness': pairs[6]['brightness'] = 'match'
    if kind == 'photo': pairs[0]['photo'] = 'folder/image.jpg'
    assert eval_tool.check(pairs)


def test_blind_and_summary(pairs, tmp_path, monkeypatch):
    monkeypatch.setattr(eval_tool, 'ideal_delta', lambda *args: (10, 3, 70))
    out = tmp_path / 'out'
    out.mkdir()
    for pair in eval_tool.score_pairs(pairs):
        ident = pair['id']
        for method in ('old', 'new', 'before'):
            Image.new('RGB', (20, 20), (128, 128, 128)).save(out / f'{ident}-{method}.jpg')
        eval_tool.write(out / f'{ident}-new.json', {'before': {'tint': 10}, 'after': {'tint': 3},
                        'elapsed': 5, 'changed': {'Tint': {}}, 'bounds_hit': []})
    class Reverse:
        def shuffle(self, values):
            values.reverse()
    monkeypatch.setattr(eval_tool.secrets, 'SystemRandom', Reverse)
    sheet_path = eval_tool.blind(pairs, tmp_path)
    key, scores = eval_tool.read(tmp_path / 'blind-key.json'), eval_tool.read(sheet_path)
    assert len(key) == 10
    assert next(iter(key.values())) == {'pair': '9', 'method': 'new'}
    for name, entry in key.items():
        assert (tmp_path / 'blind' / name).is_file()
        assert scores['blind'][name]['pair'] == entry['pair']
        scores['blind'][name]['pass'] = entry['method'] == 'new'
    for pair in eval_tool.score_pairs(pairs):
        ident = pair['id']
        scores['us3'][ident] = scores['revert'][ident] = True
        scores['descriptions'][ident] = 'different light'
    eval_tool.write(sheet_path, scores)
    (tmp_path / 'results.md').write_text('# E2E\nKeep this\n', encoding='utf8')
    criteria = eval_tool.summary(pairs, tmp_path)
    assert all(passed for _, passed in criteria)
    result = (tmp_path / 'results.md').read_text(encoding='utf8')
    assert '# E2E\nKeep this' in result and '70.0%' in result and 'PASS' in result
    assert '| True | True | False | True | different light |' in result
    (tmp_path / 'results.md').write_text(result + '\nManual note\n', encoding='utf8')
    eval_tool.summary(pairs, tmp_path)
    assert 'Manual note' in (tmp_path / 'results.md').read_text(encoding='utf8')
    report_path = out / '5-new.json'
    report = eval_tool.read(report_path)
    report.update({'elapsed': 46, 'bounds_hit': ['Tint']})
    eval_tool.write(report_path, report)
    failed = eval_tool.summary(pairs, tmp_path)
    assert not next(ok for label, ok in failed if 'zero bounds' in label)
    assert not next(ok for label, ok in failed if '45 seconds' in label)
    assert abs(eval_tool.roi_b(out / '5-new.jpg', [0, 0, 1, 1])) < 0.01
    for pair in eval_tool.score_pairs(pairs):
        report_path = out / f"{pair['id']}-new.json"
        report = eval_tool.read(report_path)
        report.update({'before': 0 if pair['id'] == '5' else 10, 'after': 0})
        eval_tool.write(report_path, report)
    criteria = eval_tool.summary(pairs, tmp_path)
    assert next(ok for label, ok in criteria if 'Mean ideal-ΔE' in label)
    assert '| 5 | 46.00 | 0.000 | 0.000 | n/a |' in (tmp_path / 'results.md').read_text(encoding='utf8')
    values = {'5': 100, '6': 100, '7': 100, '8': -1, '9': -1}
    monkeypatch.setattr(eval_tool, 'ideal_delta', lambda pair, *args: (10, 3, values[pair['id']]))
    criteria = eval_tool.summary(pairs, tmp_path)
    assert not next(ok for label, ok in criteria if 'Mean ideal-ΔE' in label)
    values.update({'5': 40, '6': 40, '7': 40, '8': 40, '9': -10})
    criteria = eval_tool.summary(pairs, tmp_path)
    assert next(ok for label, ok in criteria if 'Mean ideal-ΔE' in label)
    values.update({'5': 10, '6': 10, '7': 10, '8': 10, '9': 10})
    criteria = eval_tool.summary(pairs, tmp_path)
    assert not next(ok for label, ok in criteria if 'Mean ideal-ΔE' in label)
    (out / '7-before.jpg').unlink()
    criteria = eval_tool.summary(pairs, tmp_path)
    label, ok = next((label, ok) for label, ok in criteria if 'Mean ideal-ΔE' in label)
    assert not ok and 'missing captures: 7' in label


@pytest.mark.parametrize('a,b,expected', [
    ((50, 2.6772, -79.7751), (50, 0, -82.7485), 2.0425),
    ((50, 3.1571, -77.2803), (50, 0, -82.7485), 2.8615),
    ((50, 2.8361, -74.0200), (50, 0, -82.7485), 3.4412),
    ((50, -1.3802, -84.2814), (50, 0, -82.7485), 1.0000),
    ((50, -1.1848, -84.8006), (50, 0, -82.7485), 1.0000),
    ((50, -0.9009, -85.5211), (50, 0, -82.7485), 1.0000),
])
def test_delta_e2000_reference(a, b, expected):
    assert eval_tool.delta_e2000(a, b) == pytest.approx(expected, abs=1e-4)


def test_ideal_delta(tmp_path, monkeypatch):
    image = tmp_path / 'before.png'
    Image.new('RGB', (8, 8), (100, 100, 100)).save(image)
    pair = {'reference': 'mau_test.jpg'}
    monkeypatch.setitem(eval_tool.make_refs.LOOKS, 'test', ('unused', {}))
    assert eval_tool.ideal_delta(pair, image, image) == pytest.approx((0, 0, 0))
    monkeypatch.setitem(eval_tool.make_refs.LOOKS, 'test', ('unused', {'ev': 1}))
    target = tmp_path / 'target.png'
    pixels = (eval_tool.ideal(pair, image) * 255 + .5).astype(np.uint8)
    Image.fromarray(pixels).save(target)
    before, after, reduction = eval_tool.ideal_delta(pair, image, target)
    assert before > 0 and after < 0.2 and reduction > 99
    monkeypatch.setattr(eval_tool, 'ideal', lambda *args: np.asarray(Image.open(target)) / 255)
    assert eval_tool.ideal_delta(pair, image, target)[2] == pytest.approx(100)


def test_tune_capture_order(tmp_path, monkeypatch):
    import asyncio
    import importlib
    import sys
    sys.path.insert(0, str(Path(__file__).parents[2] / 'eval'))
    tune = importlib.import_module('tune_run')
    folder = tmp_path / 'eval'
    folder.mkdir()
    pair = {'id': '1', 'photo': 'photo.jpg', 'reference': 'mau_test.jpg', 'brightness': 'keep',
            'split': 'tune', 'excluded_from_score': False}
    (folder / 'pairs.json').write_text(json.dumps([pair]), encoding='utf8')
    events = []
    class Bridge:
        async def call(self, command, **kwargs):
            assert command == 'render_preview' and kwargs['long_edge'] == 1024
            events.append('before' if not events else 'new')
            path = tmp_path / 'preview.jpg'
            path.write_bytes(b'jpg')
            return {'path': str(path)}
        async def close(self):
            pass
    async def selected():
        return {'file_name': 'photo.jpg', 'photo_id': 'id'}
    async def match(*args, **kwargs):
        events.append('match')
        return {'before': 1, 'after': 0}
    async def revert():
        events.append('revert')
        return {'restored': True}
    monkeypatch.setattr(tune, 'ROOT', tmp_path)
    monkeypatch.setattr(tune, 'OUT', folder / 'out')
    monkeypatch.setattr(tune, 'Bridge', Bridge)
    monkeypatch.setattr(tune.app, 'bridge', tune.app.bridge)
    monkeypatch.setattr(tune.app, 'selected', selected)
    monkeypatch.setattr(tune.app, 'match_style', match)
    monkeypatch.setattr(tune.app, 'revert_last', revert)
    monkeypatch.setattr(tune, 'ideal_delta', lambda *args: (1, 0, 100))
    monkeypatch.setattr('builtins.input', lambda _: '')
    asyncio.run(tune.run('test'))
    assert events == ['before', 'match', 'new', 'revert']


def test_median_l_chunks_nonuniform_image(tmp_path):
    pixels = np.full((600, 3, 3), 255, dtype=np.uint8)
    pixels[:301] = 128
    image = tmp_path / 'median.png'
    Image.fromarray(pixels).save(image)
    assert eval_tool.median_l(image) == pytest.approx(53.585, abs=0.1)


def test_roi_uses_full_resolution_without_bleeding(tmp_path):
    pixels = np.zeros((8, 1024, 3), dtype=np.uint8)
    pixels[:, 500:501] = [255, 255, 0]
    image = tmp_path / 'roi.png'
    Image.fromarray(pixels).save(image)
    expected = eval_tool.srgb_to_lab(np.array([[[1.0, 1.0, 0.0]]], dtype=np.float32))[0, 0, 2]
    assert eval_tool.roi_b(image, [500/1024, 0, 501/1024, 1]) == pytest.approx(expected)


def test_capture_checks_selected_photo_and_reads_session(pairs, tmp_path, monkeypatch):
    import asyncio
    calls = []
    class FakeBridge:
        async def call(self, command, **kwargs):
            calls.append((command, kwargs))
            if command == 'get_selected_photo':
                return {'file_name': '5.jpg', 'photo_id': 'photo'}
            if command == 'ping':
                return {'catalog_path': 'catalog'}
            assert command == 'render_preview' and kwargs['long_edge'] == 1024
            path = tmp_path / 'preview.jpg'
            path.write_bytes(b'jpeg')
            return {'path': str(path)}
        async def close(self):
            pass
    monkeypatch.setattr(eval_tool, 'Bridge', FakeBridge)
    monkeypatch.setattr(eval_tool.session, 'latest',
                        lambda catalog, photo: (None, {'report': {'elapsed': 3}}))
    asyncio.run(eval_tool.capture(pairs[5], 'new', tmp_path))
    assert (tmp_path / 'out' / '5-new.jpg').read_bytes() == b'jpeg'
    assert eval_tool.read(tmp_path / 'out' / '5-new.json') == {'elapsed': 3}
    calls.clear()
    pairs[5]['photo'] = '5.JPG'
    asyncio.run(eval_tool.capture(pairs[5], 'before', tmp_path))
    assert (tmp_path / 'out' / '5-before.jpg').read_bytes() == b'jpeg'
    assert [call[0] for call in calls] == ['get_selected_photo', 'render_preview']
    calls.clear()
    with pytest.raises(ValueError, match='selected photo'):
        asyncio.run(eval_tool.capture(pairs[6], 'old', tmp_path))
    assert [call[0] for call in calls] == ['get_selected_photo']


def test_capture_before_cli(pairs, tmp_path, monkeypatch):
    import sys
    eval_tool.write(tmp_path / 'pairs.json', pairs)
    monkeypatch.setattr(eval_tool, 'EVAL', tmp_path)
    called = []
    async def capture(pair, method):
        called.append((pair['id'], method))
    monkeypatch.setattr(eval_tool, 'capture', capture)
    monkeypatch.setattr(sys, 'argv', ['run_eval.py', 'capture', '6', 'before'])
    assert eval_tool.main() == 0
    assert called == [('6', 'before')]


def test_tune_capture_failure_continues_and_closes(tmp_path, monkeypatch):
    import asyncio
    import importlib
    tune = importlib.import_module('tune_run')
    folder = tmp_path / 'eval'
    folder.mkdir()
    pairs = [dict(id=str(i), photo='photo.jpg', reference='mau_test.jpg', brightness='keep',
                  split='tune', excluded_from_score=False) for i in (1, 2)]
    (folder / 'pairs.json').write_text(json.dumps(pairs), encoding='utf8')
    events = []
    class Bridge:
        async def call(self, command, **kwargs):
            events.append('capture')
            if events.count('capture') == 2:
                raise RuntimeError('capture failed')
            path = tmp_path / 'preview.jpg'
            path.write_bytes(b'jpg')
            return {'path': str(path)}
        async def close(self):
            events.append('close')
    async def selected():
        return {'file_name': 'photo.jpg', 'photo_id': 'id'}
    async def match(*args, **kwargs):
        return {'before': 1, 'after': 0}
    async def revert():
        events.append('revert')
        return {'restored': True}
    monkeypatch.setattr(tune, 'ROOT', tmp_path)
    monkeypatch.setattr(tune, 'OUT', folder / 'out')
    monkeypatch.setattr(tune, 'Bridge', Bridge)
    monkeypatch.setattr(tune.app, 'bridge', tune.app.bridge)
    monkeypatch.setattr(tune.app, 'selected', selected)
    monkeypatch.setattr(tune.app, 'match_style', match)
    monkeypatch.setattr(tune.app, 'revert_last', revert)
    monkeypatch.setattr(tune, 'ideal_delta', lambda *args: (1, 0, 100))
    monkeypatch.setattr('builtins.input', lambda _: '')
    asyncio.run(tune.run('test'))
    summary = json.loads((folder / 'out' / 'tune-test-summary.json').read_text())
    assert summary['pairs'][0]['capture_error'] == 'capture failed'
    assert summary['pairs'][1]['ideal_reduction'] == 100
    assert (folder / 'out' / 'tune-test-1.json').exists()
    assert events.count('revert') == 2 and events[-1] == 'close'


def test_make_refs_import_preserves_pillow_limit(monkeypatch):
    import importlib
    monkeypatch.setattr(Image, 'MAX_IMAGE_PIXELS', 12345)
    importlib.reload(eval_tool.make_refs)
    assert Image.MAX_IMAGE_PIXELS == 12345


def test_draft_eval_records_and_reverts(pairs, tmp_path, monkeypatch):
    import asyncio
    from lr_style_mcp import server as app

    calls = []
    async def selected():
        return {'file_name': pairs[0]['photo']}
    async def compare(*args, **kwargs):
        calls.append('compare')
        return [object()]
    async def draft():
        calls.append('draft')
        return {'zone_distance': {'before': 4, 'after': 2}, 'kept': True}
    async def revert(confirm):
        calls.append(('revert', confirm))
        return {'restored': '100%'}
    async def close():
        calls.append('close')
    monkeypatch.setattr('builtins.input', lambda _: '')
    monkeypatch.setattr(app, 'selected', selected)
    monkeypatch.setattr(app, 'style_compare', compare)
    monkeypatch.setattr(app, 'style_draft', draft)
    monkeypatch.setattr(app, 'revert_last', revert)
    monkeypatch.setattr(app.bridge, 'close', close)
    asyncio.run(eval_tool.draft(pairs[:1], tmp_path))
    assert calls == ['compare', 'draft', ('revert', True), 'close']
    assert '| 0 | 4.000 | 2.000 | True |' in (tmp_path / 'results.md').read_text(encoding='utf-8')


def test_ref_style_summary_table(tmp_path):
    import hashlib
    ref = tmp_path / '14.jpg'
    ref.write_bytes(b'reference')
    sha = hashlib.sha1(b'reference').hexdigest()
    (tmp_path / 'ref_pairs.json').write_text(json.dumps([
        {'id': 'p1', 'reference': str(ref), 'photo': 'E:/x/d14_1.jpg', 'split': 'score', 'has_person': True},
        {'id': 'p2', 'reference': str(ref), 'photo': 'E:/x/other.jpg', 'split': 'tune', 'has_person': False}]),
        encoding='utf-8')
    (tmp_path / 'results.md').write_text('# E2E\n\n### ref-style (phase 22)\n\nold\n\n### later\nkeep\n', encoding='utf-8')
    sessions = tmp_path / 'sessions'
    sessions.mkdir()
    rounds = [{'t': 100 + 60 * i, 'chroma_de': {'all': 3 - i}, 'skin_hue': 50 + i, 'skin_ok': True} for i in range(3)]
    (sessions / 'a.json').write_text(json.dumps({
        'file_name': 'd14_1.jpg', 'status': 'reverted', 'written_keys': ['Vibrance'], 'tool_masks': ['m'],
        'style': {'ref_sha1': sha, 'started_at': 100, 'stage': 2, 'rounds': rounds}}), encoding='utf-8')
    lines = eval_tool.ref_style_summary(tmp_path, sessions)
    assert '| p1 | score | 3 | 2.0 | 3.0 2.0 1.0 | 50→52 | đạt | 1 | 1 | có | reverted |' in lines
    assert any(line.startswith('| p2 | tune | chưa chạy') for line in lines)
    text = (tmp_path / 'results.md').read_text(encoding='utf-8')
    assert 'old' not in text and text.count('### ref-style (phase 22)') == 1 and 'keep' in text


def test_qc_replay_reports_synthetic_flags_and_preserves_manual_notes(tmp_path):
    folder = tmp_path / 's7'
    folder.mkdir()
    start = np.full((64, 64, 3), [60., 20 * np.cos(np.deg2rad(50)), 20 * np.sin(np.deg2rad(50))])
    now = np.full_like(start, [66., 15 * np.cos(np.deg2rad(41)), 15 * np.sin(np.deg2rad(41))])
    np.savez_compressed(folder / 'p2.npz', start_lab=start, final_lab=now,
                        subject_alpha=np.ones(start.shape[:2]))
    results = tmp_path / 'results.md'
    results.write_text('# Existing evaluation\n\nKeep this manual note.\n', encoding='utf-8')
    rows = eval_tool.qc_replay(folder, root=tmp_path)
    assert len(rows) == 1 and rows[0]['pair'] == 'p2'
    assert {'skin_pink', 'skin_pale'} <= set(rows[0]['qc_blocking'])
    assert rows[0]['skin_source'] == 'subject'
    text = results.read_text(encoding='utf-8')
    assert 'Keep this manual note.' in text and 'skin_pink' in text and '| p2 |' in text
    eval_tool.qc_replay(folder, root=tmp_path)
    assert results.read_text(encoding='utf-8').count('| p2 |') == 1


def test_qc_replay_cli_does_not_validate_unrelated_reference_pairs(tmp_path, monkeypatch):
    import sys
    folder = tmp_path / 's7'
    folder.mkdir()
    start = np.full((32, 32, 3), [60., 0., 0.])
    np.savez_compressed(folder / 'p1.npz', start_lab=start, final_lab=start)
    monkeypatch.setattr(sys, 'argv', ['run_eval.py', 'qc-replay', '--input-dir', str(folder),
                                     '--output-dir', str(tmp_path)])
    monkeypatch.setattr(eval_tool, 'check', lambda *args: pytest.fail('qc-replay must not validate pairs'))
    assert eval_tool.main() == 0
    assert 'skin_qc_unavailable' in (tmp_path / 'results.md').read_text(encoding='utf-8')


def test_qc_replay_rejects_invalid_archive_without_overwriting_results(tmp_path):
    folder = tmp_path / 's7'
    folder.mkdir()
    np.savez_compressed(folder / 'bad.npz', start_lab=np.zeros((16, 16, 3)),
                        final_lab=np.zeros((8, 8, 3)))
    results = tmp_path / 'results.md'
    results.write_text('Manual evaluation must survive invalid replay data.\n', encoding='utf-8')
    with pytest.raises(ValueError):
        eval_tool.qc_replay(folder, root=tmp_path)
    assert results.read_text(encoding='utf-8') == 'Manual evaluation must survive invalid replay data.\n'
