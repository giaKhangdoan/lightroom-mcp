import json
import re
import tomllib
from pathlib import Path

from lr_style_mcp.server import WORKFLOW, server


ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / 'README.md').read_text(encoding='utf-8')


def test_error_codes_are_documented():
    sources = list((ROOT / 'server/src/lr_style_mcp').glob('*.py'))
    sources += list((ROOT / 'plugin/StyleMatch.lrplugin').glob('*.lua'))
    pattern = re.compile(
        r'''(?:BridgeError|ReferenceImageError|(?:h\.)?fail|error)\(\s*['"]([A-Z][A-Z_]+)['"]'''
        r'''|(?:['"]code['"]\s*:|\bcode\s*=|gateError\s*=)\s*['"]([A-Z][A-Z_]+)['"]'''
        r'''|getattr\(exc,\s*['"]code['"],\s*['"]([A-Z][A-Z_]+)['"]'''
        r'''|\breturn\s+['"]([A-Z][A-Z_]+)['"]'''
    )
    codes = {code for path in sources for match in pattern.findall(path.read_text(encoding='utf-8'))
             for code in match if code}
    rows = set(re.findall(r'^\| `([A-Z][A-Z_]+)` \|', README, re.MULTILINE))
    assert {'BUSY', 'NEEDS_CONFIRM', 'UNAUTHORIZED', 'CATALOG_NOT_ALLOWED', 'REF_NOT_FOUND'} <= codes
    assert codes - rows == set()


def test_client_configs_parse():
    toml = re.search(r'```toml\s*\n(.*?)\n```', README, re.DOTALL).group(1)
    config = tomllib.loads(toml)['mcp_servers']['lightroom']
    json_block = re.search(r'```json\s*\n(.*?)\n```', README, re.DOTALL).group(1)
    gemini = json.loads(json_block)['mcpServers']['lightroom']
    for client in (config, gemini):
        assert client['command'].endswith(r'.venv\Scripts\python.exe')
        assert client['args'] == ['-m', 'lr_style_mcp']
    assert config['tool_timeout_sec'] == 120


def test_workflow_is_exposed_everywhere():
    prompt = server._prompt_manager.get_prompt('style_match_workflow')
    texts = [server.instructions, prompt.fn()]
    texts += [server._tool_manager.get_tool(name).description for name in ('match_style', 'compare')]
    for text in texts:
        assert WORKFLOW in text
        assert 'Call revert_last(confirm=true) only after the user explicitly agrees.' in text


def test_plugin_versions_agree():
    plugin = ROOT / 'plugin/StyleMatch.lrplugin'
    info = (plugin / 'Info.lua').read_text(encoding='utf-8')
    match = re.search(r'major = (\d+), minor = (\d+), revision = (\d+)', info)
    version = '.'.join(match.groups())
    for name in ('Bridge.lua', 'Commands.lua'):
        source = (plugin / name).read_text(encoding='utf-8')
        assert re.search(r"plugin_version = '([^']+)'", source).group(1) == version


def test_readme_utf8_and_vietnamese_text():
    text = (ROOT / 'README.md').read_bytes().decode('utf-8')
    assert not re.search(r'[A-Za-z]\?[A-Za-z]', text)
