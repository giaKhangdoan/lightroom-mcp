import os
from pathlib import Path

import pytest


def pytest_collection_modifyitems(config, items):
    if config.getoption('-m') != 'lr':
        for item in items:
            if item.get_closest_marker('lr'):
                item.add_marker(pytest.mark.skip(reason='pass -m lr for Lightroom tests'))


@pytest.fixture(autouse=True)
def bridge_guard(request, tmp_path, monkeypatch):
    if request.config.getoption('-m') == 'lr':
        path = Path(os.environ.get('LRSM_BRIDGE_FILE') or
                    Path(os.environ.get('APPDATA', Path.home())) / 'lr-style-mcp' / 'bridge.json')
        if not path.is_file():
            pytest.skip('No real bridge.json')
        return
    existing = os.environ.get('LRSM_BRIDGE_FILE')
    if existing:
        assert Path(existing).resolve().is_relative_to(tmp_path.resolve()), 'Unsafe LRSM_BRIDGE_FILE'
    monkeypatch.setenv('LRSM_BRIDGE_FILE', str(tmp_path / 'bridge.json'))
    assert Path(os.environ['LRSM_BRIDGE_FILE']).resolve().is_relative_to(tmp_path.resolve())


@pytest.fixture
def backend(tmp_path, request):
    if request.config.getoption('-m') == 'lr':
        from types import SimpleNamespace
        yield SimpleNamespace(path=Path(os.environ.get('LRSM_BRIDGE_FILE') or
            Path(os.environ.get('APPDATA', Path.home())) / 'lr-style-mcp' / 'bridge.json'))
        return
    from fake_plugin import FakePlugin
    plugin = FakePlugin(tmp_path)
    yield plugin
    plugin.stop()
