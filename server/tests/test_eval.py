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
    assert not next(ok for label, ok in criteria if 'Mean reduction' in label)
    assert '| 5 | 46.00 | 0.000 | 0.000 | n/a |' in (tmp_path / 'results.md').read_text(encoding='utf8')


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
