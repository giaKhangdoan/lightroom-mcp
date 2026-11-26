from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import numpy as np
import pytest

from lr_style_mcp.bridge import Bridge, BridgeError
from lr_style_mcp.calibrate import GRADE, _compare, calibrate, calibrate_lr, main
from lr_style_mcp.match import load_gains
from lr_style_mcp.fingerprint import analyze
from lr_style_mcp.imaging import load_image
from calibration.make_chart import write_chart
from PIL import Image


def test_chart_has_16_bit_srgb_and_neutral_bins(tmp_path):
    path = tmp_path / 'chart.tif'
    write_chart(path)
    with Image.open(path) as image:
        assert image.tag_v2[258] == (16, 16, 16)
        assert image.info['icc_profile']
        assert image.tag_v2[282] == 72 and image.tag_v2[283] == 72 and image.tag_v2[296] == 2
    fp = analyze(load_image(path))
    assert fp.tint_valid.all()
    assert np.max(np.abs(fp.tint)) < 0.1


def test_missing_calibration(monkeypatch, tmp_path):
    monkeypatch.setenv('LRSM_GAINS', str(tmp_path / 'missing.json'))
    with pytest.raises(BridgeError) as error:
        load_gains()
    assert error.value.code == 'NOT_CALIBRATED'
    assert '--backend lr' in str(error.value)
    path = tmp_path / 'gains.json'
    monkeypatch.setenv('LRSM_GAINS', str(path))
    path.write_text('{bad', encoding='utf-8')
    with pytest.raises(BridgeError, match='JSON'):
        load_gains()
    path.write_text('{"process_version":"toy"}', encoding='utf-8')
    with pytest.raises(BridgeError, match='toy'):
        load_gains()
    path.write_text('{"process_version":"15.4"}', encoding='utf-8')
    assert load_gains('15.4')['process_version'] == '15.4'
    with pytest.raises(BridgeError, match='Process Version'):
        load_gains('10.0')


def test_transfer_threshold():
    gain = lambda x: {'tint': [[x, 0]] * 6}
    assert not _compare(gain(1), gain(1.3))['in_session']
    assert _compare(gain(1), gain(1.31))['in_session']
    assert not _compare(gain(0), gain(0.001))['in_session']
    invalid = {**gain(1), 'tint_valid': [False, True, True, True, True, False]}
    assert not _compare(gain(1), invalid)['in_session']
    invalid['tint_valid'] = [False, False, True, True, False, False]
    inconclusive = _compare(gain(1), invalid)
    assert not inconclusive['in_session'] and inconclusive['verified'] is False
    assert inconclusive['absolute_difference'] is None


def test_transfer_photo_with_invalid_edge_bins():
    image = np.tile(np.linspace(0.3, 0.7, 256, dtype=np.float32)[None, :, None], (256, 1, 3))
    def evaluate(settings):
        return analyze(np.clip(image + settings['IncrementalTint'] * 0.0001, 0, 1))
    gain = calibrate(evaluate, ['IncrementalTint'], 10)['sliders']['IncrementalTint']
    assert gain['tint_valid'][0] is False and gain['tint_valid'][-1] is False
    chart_gain = {'tint': [[0, 0]] * 6, 'tint_valid': [True] * 6}
    assert not _compare(chart_gain, gain)['in_session']


def test_lr_flow(backend, tmp_path, monkeypatch):
    chart_path = tmp_path / 'chart.tif'
    write_chart(chart_path)
    rgb = load_image(chart_path).rgb
    backend.scene = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    raw_attempts, jpeg_attempts = [], []
    def prompt(text):
        if 'chart' in text:
            backend.is_raw, backend.photo_id, backend.file_name = False, 'photo-1', 'chart.tif'
        elif '01_raw' in text:
            raw_attempts.append(1)
            backend.is_raw = len(raw_attempts) > 1
            backend.photo_id, backend.file_name = 'photo-2', '01_raw_troi.cr2'
        elif '02_jpeg' in text:
            jpeg_attempts.append(1)
            backend.is_raw, backend.file_name = False, '02_jpeg.jpg'
            backend.photo_id = 'photo-1' if len(jpeg_attempts) == 1 else 'photo-2'
            backend.old_pv = len(jpeg_attempts) == 2
    backend.is_raw = False
    original = backend.settings.copy()
    path = tmp_path / 'gains-pv6.json'
    monkeypatch.setattr('builtins.input', prompt)
    monkeypatch.setattr(sys, 'argv', ['calibrate', '--backend', 'lr', '--out', str(path)])
    assert main() == 0
    assert backend.settings == original
    first = json.loads(path.read_text(encoding='utf-8'))
    assert first['t_eval_p95'] == 1.61 and first['finalize_p95'] == 1.4
    assert first['noise']['chart']['pairs'] == first['noise']['raw']['pairs'] == 10
    assert set(first['transfer']) == {'raw', 'non_raw'}
    assert len(raw_attempts) == 2 and len(jpeg_attempts) == 3
    commands = [cmd for cmd, _ in backend.commands]
    assert commands.index('snapshot_restore') < commands.index('set_settings')


def test_snapshot_restored_after_failure(backend):
    async def run():
        bridge = Bridge(backend.path)
        backend.is_raw = False
        backend.file_name = 'chart.tif'
        chart = Path(__file__).resolve().parents[2] / 'calibration' / 'chart.tif'
        rgb = load_image(chart).rgb
        backend.scene = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
        original = backend.settings.copy()
        dispatch = backend.dispatch
        renders = [0]
        def fail_midway(message):
            if message['cmd'] == 'render_preview':
                renders[0] += 1
                if renders[0] == 3:
                    backend.export_fails = True
            return dispatch(message)
        backend.dispatch = fail_midway
        with pytest.raises(BridgeError):
            await calibrate_lr(bridge, lambda _: None)
        assert renders[0] == 3
        assert backend.settings == original
        assert any(cmd == 'snapshot_restore' for cmd, _ in backend.commands)
        await bridge.close()
    asyncio.run(run())


def test_restore_retries_needs_develop(backend, capsys):
    async def run():
        bridge = Bridge(backend.path)
        backend.is_raw = False
        backend.file_name = 'chart.tif'
        original = backend.settings.copy()
        attempts = []
        dispatch = backend.dispatch
        def fail_after_probe(message):
            if message['cmd'] == 'render_preview':
                backend.needs_develop = True
                backend.export_fails = True
            return dispatch(message)
        backend.dispatch = fail_after_probe
        def prompt(text):
            if 'khôi phục' in text:
                attempts.append(text)
                if len(attempts) == 3:
                    backend.needs_develop = False
        with pytest.raises(BridgeError) as error:
            await calibrate_lr(bridge, prompt)
        assert error.value.code == 'EXPORT_FAILED'
        assert backend.settings == original
        assert len(attempts) == 3
        await bridge.close()
    asyncio.run(run())
    output = capsys.readouterr().out
    assert 'CHƯA khôi phục' in output and 'panel Snapshots' in output
    assert 'Style Match calibration ' in output and 'snapshot-1' in output


def test_preflight_needs_develop_before_write(backend):
    async def run():
        bridge = Bridge(backend.path)
        backend.is_raw = False
        backend.file_name = 'chart.tif'
        backend.needs_develop = True
        def prompt(text):
            if 'khôi phục' in text:
                assert not any(cmd == 'set_settings' for cmd, _ in backend.commands)
                backend.needs_develop = False
                backend.export_fails = True
        with pytest.raises(BridgeError):
            await calibrate_lr(bridge, prompt)
        cmds = [cmd for cmd, _ in backend.commands]
        assert cmds.index('snapshot_create') < cmds.index('snapshot_restore') < cmds.index('set_settings')
        await bridge.close()
    asyncio.run(run())


def test_changed_target_restores_original(backend):
    async def run():
        bridge = Bridge(backend.path)
        backend.is_raw = False
        backend.file_name = 'chart.tif'
        original = backend.settings.copy()
        dispatch = backend.dispatch
        def change_after_write(message):
            if message['cmd'] == 'set_settings':
                backend.switch_target_after_n = len(backend.commands) + 1
            return dispatch(message)
        backend.dispatch = change_after_write
        def prompt(text):
            if 'khôi phục' in text:
                backend.photo_id = 'photo-1'
        with pytest.raises(BridgeError) as error:
            await calibrate_lr(bridge, prompt)
        assert error.value.code == 'TARGET_CHANGED'
        assert backend.settings == original
        await bridge.close()
    asyncio.run(run())


def test_cancel_stops_worker_before_restore(backend):
    async def run():
        bridge = Bridge(backend.path)
        backend.is_raw = False
        backend.file_name = 'chart.tif'
        backend.render_delay_s = 0.4
        original = backend.settings.copy()
        task = asyncio.create_task(calibrate_lr(bridge, lambda _: None))
        while not any(cmd == 'render_preview' for cmd, _ in backend.commands):
            await asyncio.sleep(0.01)
        task.cancel()
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        commands = [cmd for cmd, _ in backend.commands]
        assert commands.count('render_preview') == 1
        last_restore = len(commands) - 1 - commands[::-1].index('snapshot_restore')
        assert not {'set_settings', 'render_preview'} & set(commands[last_restore + 1:])
        assert backend.settings == original
        await bridge.close()
    asyncio.run(run())


def test_compare_cli(tmp_path, monkeypatch, capsys):
    gain = {'tint': [[1, 0]] * 6, 'median_l': 0}
    data = {'process_version': '15.4',
            'raw': {key: gain for key in (*GRADE, 'Tint', 'Temperature')},
            'non_raw': {key: gain for key in (*GRADE, 'IncrementalTint', 'IncrementalTemperature')}}
    first, second = tmp_path / 'a.json', tmp_path / 'b.json'
    first.write_text(json.dumps(data), encoding='utf-8')
    second.write_text(json.dumps(data), encoding='utf-8')
    monkeypatch.setattr(sys, 'argv', ['calibrate', '--compare', str(first), str(second)])
    assert main() == 0
    data['raw']['Tint'] = {'tint': [[2, 0]] * 6, 'median_l': 0}
    second.write_text(json.dumps(data), encoding='utf-8')
    assert main() == 1
    assert 'raw / Tint: FAIL' in capsys.readouterr().out
    del data['non_raw']
    second.write_text(json.dumps(data), encoding='utf-8')
    assert main() == 1
    assert 'thiếu bảng non_raw' in capsys.readouterr().err
    del data['raw']['Temperature']
    second.write_text(json.dumps(data), encoding='utf-8')
    first.write_text(json.dumps(data), encoding='utf-8')
    assert main() == 1
    assert 'thiếu bảng raw' in capsys.readouterr().err


def test_cli_reports_bridge_error_without_traceback(monkeypatch, capsys):
    from lr_style_mcp import calibrate as module
    class Disconnected:
        async def call(self, *args, **kwargs):
            raise BridgeError('LR_NOT_CONNECTED', 'Không kết nối', 'Mở Lightroom')
        async def close(self):
            pass
    monkeypatch.setattr(module, 'Bridge', Disconnected)
    monkeypatch.setattr('builtins.input', lambda _: None)
    monkeypatch.setattr(sys, 'argv', ['calibrate', '--backend', 'lr'])
    assert main() == 1
    error = capsys.readouterr().err
    assert 'Không kết nối' in error and 'Mở Lightroom' in error and 'Traceback' not in error




def test_invalid_bins_give_zero_gain_not_garbage():
    # Real LrC run: strong 3-zone grading on the chart invalidated edge bins mid-calibration.
    from types import SimpleNamespace
    import numpy as np
    from lr_style_mcp.calibrate import calibrate
    valid = np.array([False, True, True, True, True, False])
    def evaluate(settings):
        shift = sum(v for v in settings.values() if isinstance(v, (int, float))) / 100
        return SimpleNamespace(tint=np.full((6, 2), shift), tint_valid=valid, median_l=50.0)
    gains = calibrate(evaluate, ["SplitToningBalance"], 10)["sliders"]["SplitToningBalance"]
    tint = np.asarray(gains["tint"])
    assert gains["tint_valid"] == valid.tolist()
    assert np.all(tint[~valid] == 0) and np.all(tint[valid] != 0)
