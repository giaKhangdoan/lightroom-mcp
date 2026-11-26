import json
import re
from pathlib import Path

import pytest
from lupa.luajit21 import LuaRuntime

PLUGIN = Path(__file__).resolve().parents[1] / "plugin" / "StyleMatch.lrplugin"


def runtime():
    lua = LuaRuntime(unpack_returned_tuples=True)
    lua.globals().package.path = PLUGIN.as_posix() + "/?.lua;" + lua.globals().package.path
    return lua


@pytest.mark.parametrize("path", sorted(PLUGIN.glob("*.lua")), ids=lambda path: path.name)
def test_lua_syntax(path):
    lua = runtime()
    check = lua.eval("function(s, name) local f, e = loadstring(s, name); return f ~= nil, e end")
    ok, error = check(path.read_text(encoding="utf-8"), str(path))
    assert ok, error
    source = path.read_text(encoding='utf-8')
    assert not re.search(r'\bgoto\b|\\x', source)


def test_json_round_trip():
    lua = runtime()
    check = lua.eval('''function()
        local json = require 'Json'
        local original = '{"text":"Ảnh thử 😀","number":1.2345678901234567,"a":[],"o":{}}'
        local data = json.decode(original)
        local encoded = json.encode(data)
        local copy = json.decode(encoded)
        assert(copy.text == data.text and copy.number == data.number)
        assert(encoded:find('1.2345678901234567', 1, true))
        assert(encoded:find('"a":[]', 1, true) and encoded:find('"o":{}', 1, true))
    end''')
    check()


def test_d9_key_table_matches_spike():
    spike = (PLUGIN.parents[1] / "plans" / "lightroom-style-match" / "spike.md").read_text(encoding="utf-8")
    expected = json.loads(spike.split("```json", 1)[1].split("```", 1)[0])
    actual = json.loads((PLUGIN / "keys.json").read_text(encoding="utf-8"))
    assert all(actual[key] == value for key, value in expected.items() if key != 'keys')
    assert all(actual['keys'][key] == value for key, value in expected['keys'].items())
    assert len(actual['keys']) == len(expected['keys']) + 4
    for suffix in ('', 'Red', 'Green', 'Blue'):
        curve = actual['keys']['ToneCurvePV2012' + suffix]
        assert (curve['type'], curve['min'], curve['max'], curve['step'], curve['default']) == (
            'array', 0, 255, 1, [0, 0, 255, 255])
    assert actual["process_versions_accepted"] == ["15.4"]


def stubbed_runtime(tmp_path):
    lua = runtime()
    lua.globals().test_root = tmp_path.as_posix()
    lua.globals().plugin_path = PLUGIN.as_posix()
    lua.globals().mkdir = lambda path: Path(path).mkdir(parents=True, exist_ok=True)
    lua.globals().file_exists = lambda path: Path(path).exists()
    lua.execute("""
        _PLUGIN = { path = plugin_path }
        os.getenv = function() return test_root end
        local paths = {
            child = function(a, b) return a .. '/' .. b end,
            getStandardFilePath = function(name)
                if name == 'appData' then return test_root .. '/Adobe/Lightroom' end
                return test_root
            end,
        }
        local now, pending = 0, {}
        local tasks = { pcall = pcall, sleep = function(t)
            now = now + t
            for i = #pending, 1, -1 do
                if now >= pending[i].at then
                    pending[i].callback()
                    table.remove(pending, i)
                end
            end
            if now >= 4 then _G.styleMatchRunning = false end
        end }
        catalog = { getPath = function() return 'E:/lr-test/StyleMatchTest/StyleMatchTest.lrcat' end }
        modules = {
            LrPathUtils = paths, LrFileUtils = { createAllDirectories = mkdir, exists = file_exists },
            LrUUID = { generateUUID = function() return 'test-uuid' end },
            LrLogger = function() return { enable = function() end, info = function() end,
                error = function() end } end,
            LrApplication = { activeCatalog = function() return catalog end,
                versionTable = function() return {} end },
            LrTasks = tasks,
            LrDate = { currentTime = function() return now end },
            LrSocket = { bind = function(options)
                if occupied and options.port == 58790 then
                    pending[#pending + 1] = { at = now + 0.7,
                        callback = function() options.onError(nil, 'failed to open') end }
                else
                    options.onError(nil, 'timeout')
                    if late_failure and options.port == 58790 then
                        pending[#pending + 1] = { at = now + 0.7,
                            callback = function() options.onError(nil, 'failed to open') end }
                    end
                end
                return { close = function() end, reconnect = function() end }
            end },
            LrFunctionContext = {
                postAsyncTaskWithContext = function(name, callback) scheduled = callback end,
            },
        }
        function import(name) return modules[name] or {} end
    """)
    return lua


def test_init_loads_bridge_and_writes_config(tmp_path):
    lua = stubbed_runtime(tmp_path)
    lua.execute((PLUGIN / "Init.lua").read_text(encoding="utf-8"))
    assert lua.globals().scheduled is not None
    lua.globals().scheduled(lua.table())
    config = json.loads((tmp_path / "lr-style-mcp" / "bridge.json").read_text(encoding="utf-8"))
    assert config["token"] == "test-uuidtest-uuid"
    assert (config["recv_port"], config["send_port"]) == (58790, 58791)


def test_fallback_ports(tmp_path):
    lua = stubbed_runtime(tmp_path)
    lua.globals().occupied = True
    lua.execute((PLUGIN / "Init.lua").read_text(encoding="utf-8"))
    lua.globals().scheduled(lua.table())
    config = json.loads((tmp_path / "lr-style-mcp" / "bridge.json").read_text(encoding="utf-8"))
    assert (config["recv_port"], config["send_port"]) == (58792, 58793)


def test_late_bind_failure_rewrites_config(tmp_path):
    lua = stubbed_runtime(tmp_path)
    lua.globals().late_failure = True
    lua.execute((PLUGIN / 'Init.lua').read_text(encoding='utf-8'))
    lua.globals().scheduled(lua.table())
    config = json.loads((tmp_path / 'lr-style-mcp' / 'bridge.json').read_text(encoding='utf-8'))
    assert (config['recv_port'], config['send_port']) == (58792, 58793)


def test_allowlist_is_not_overwritten(tmp_path):
    directory = tmp_path / 'lr-style-mcp'
    directory.mkdir()
    allowlist = directory / 'allowed_catalogs.json'
    allowlist.write_text('["E:/existing.lrcat"]', encoding='utf-8')
    lua = stubbed_runtime(tmp_path)
    lua.execute("require 'Bridge'")
    assert allowlist.read_text(encoding='utf-8') == '["E:/existing.lrcat"]'


def test_roaming_path_fallback(tmp_path):
    lua = stubbed_runtime(tmp_path)
    lua.execute("os.getenv = function() return nil end; require 'Bridge'")
    allowlist = tmp_path / 'AppData' / 'Roaming' / 'lr-style-mcp' / 'allowed_catalogs.json'
    assert json.loads(allowlist.read_text(encoding='utf-8')) == [
        'E:\\lr-test\\StyleMatchTest\\StyleMatchTest.lrcat']


def test_helpers_and_dispatch(tmp_path):
    lua = stubbed_runtime(tmp_path)
    lua.execute("""
        local json = require 'Json'
        local h = require('Commands').helpers
        local copy = h.plain(json.decode('[1,[2,3]]'))
        assert(getmetatable(copy) == nil and getmetatable(copy[2]) == nil)
        local spec = { min = -100, max = 100, step = 1, format = 'jpeg' }
        assert(h.normalise(10.6, spec) == 11 and h.normalise(150, spec) == 100)
        assert(not h.familyAllowed(spec, true) and h.familyAllowed(spec, false))
        assert(h.matches({1, 2.5}, {1, 2}, 0.5))
        assert(not h.matches({1, 2.6}, {1, 2}, 0.5))
        local bridge = require 'Bridge'
        assert(bridge.normalizePath('E:/FOO/Cat.LRCAT') == 'e:\\\\foo\\\\cat.lrcat')
        local unauth = bridge.dispatch({ id = 1, cmd = 'ping' })
        assert(not unauth.ok and unauth.error.code == 'UNAUTHORIZED')
        local ok = bridge.dispatch({ id = 2, cmd = 'ping', token = 'test-uuidtest-uuid' })
        assert(ok.ok and ok.result.catalog_allowed)
        catalog.getPath = function() return 'E:/other.lrcat' end
        local denied = bridge.dispatch({ id = 3, cmd = 'set_settings', token = 'test-uuidtest-uuid' })
        assert(not denied.ok and denied.error.code == 'CATALOG_NOT_ALLOWED')
        catalog.getPath = function() return 'E:/lr-test/StyleMatchTest/StyleMatchTest.lrcat' end
        local unknown = bridge.dispatch({ id = 4, cmd = 'anything', token = 'test-uuidtest-uuid' })
        assert(not unknown.ok and unknown.error.code == 'UNKNOWN_COMMAND')
    """)


def test_commands_with_fake_catalog(tmp_path):
    lua = stubbed_runtime(tmp_path)
    lua.execute("""
        local current = { Exposure2012 = 0, IncrementalTemperature = 0,
            ProcessVersion = '15.4', orientation = 'BC' }
        local photo = {
            getRawMetadata = function(_, key)
                return ({ uuid = 'photo-a', fileFormat = 'JPEG', path = 'missing.jpg' })[key]
            end,
            getFormattedMetadata = function() return 'a.jpg' end,
            getDevelopSettings = function() return current end,
            applyDevelopSettings = function(_, values)
                assert(getmetatable(values) == nil)
                for k, v in pairs(values) do current[k] = v end
            end,
        }
        catalog.getTargetPhoto = function() return photo end
        catalog.getTargetPhotos = function() return {photo} end
        catalog.findPhotoByUuid = function(_, id) if id == 'photo-a' then return photo end end
        catalog.withWriteAccessDo = function(_, _, fn) fn(); return 'executed' end
        local bridge = require 'Bridge'
        local function request(cmd, args)
            return bridge.dispatch({id = 1, token = 'test-uuidtest-uuid', cmd = cmd, args = args})
        end
        local selected = request('get_selected_photo').result
        assert(selected.orientation == 'BC' and selected.is_raw == false)
        local invalid = request('set_settings', {photo_id = 'photo-a', settings = 'invalid'})
        assert(invalid.error.code == 'INTERNAL_ERROR' and request('ping').ok)
        local result = request('set_settings', { photo_id = 'photo-a', settings = {
            Exposure2012 = 1.236, IncrementalTemperature = 150, Temperature = 5500,
            MaskGroupBasedCorrections = {} } })
        assert(result.ok and current.Exposure2012 == 1.24 and current.IncrementalTemperature == 100)
        assert(#result.result.applied == 2 and #result.result.failed == 2 and #result.result.clamped == 1)
        catalog.getTargetPhoto = function() return nil end
        assert(request('get_selected_photo').error.code == 'NO_PHOTO')
        assert(request('set_settings', { photo_id = 'photo-a', settings = {} })
            .error.code == 'TARGET_CHANGED')
        local finalize = request('set_settings', { photo_id = 'photo-a', finalize = true,
            settings = { Exposure2012 = 0 } })
        assert(finalize.ok and current.Exposure2012 == 0)
        assert(request('set_settings', { photo_id = 'photo-a', finalize = 'yes',
            settings = {} }).error.code == 'TARGET_CHANGED')
        catalog.getTargetPhoto = function() return photo end
        catalog.getTargetPhotos = function() return {photo, photo} end
        assert(request('get_selected_photo').error.code == 'MULTIPLE_PHOTOS')
        catalog.getTargetPhotos = function() return {photo} end
        photo.applyDevelopSettings = function() end
        local timed = request('set_settings', {photo_id = 'photo-a', settings = { Exposure2012 = 1 }})
        assert(timed.ok and #timed.result.applied == 0)
        assert(timed.result.failed[1].reason == 'READBACK_TIMEOUT')
        catalog.withWriteAccessDo = function(_, _, fn)
            catalog.getTargetPhoto = function() return nil end
            fn()
        end
        assert(request('set_settings', {photo_id = 'photo-a', settings = {Exposure2012 = 1}})
            .error.code == 'TARGET_CHANGED')
    """)


def test_snapshot_module_and_missing_source(tmp_path):
    lua = stubbed_runtime(tmp_path)
    lua.execute("""
        modules.LrApplicationView = { getCurrentModuleName = function() return 'library' end }
        modules.LrExportSession = function()
            return { renditions = function()
                local done = false
                return function()
                    if done then return nil end
                    done = true
                    return 1, { waitForRender = function() return false, 'The file could not be found.' end }
                end
            end }
        end
        local photo = { getRawMetadata = function(_, key) if key == 'uuid' then return 'a' end end }
        catalog.getTargetPhoto = function() return photo end
        catalog.findPhotoByUuid = function(_, id) if id == 'a' then return photo end end
        local bridge = require 'Bridge'
        local function request(cmd, args)
            return bridge.dispatch({id = 1, token = 'test-uuidtest-uuid', cmd = cmd, args = args})
        end
        local snapshot = request('snapshot_restore', {photo_id = 'a', snapshot_id = '1'})
        assert(snapshot.error.code == 'NEEDS_DEVELOP' and snapshot.error.hint)
        local export = request('render_preview', {photo_id = 'a', long_edge = 512, out_dir = test_root})
        assert(export.error.code == 'SOURCE_MISSING' and export.error.hint)
    """)


def test_raw_curves_and_snapshot_gate_errors(tmp_path):
    lua = stubbed_runtime(tmp_path)
    lua.execute("""
        local current = {Temperature = 5000, Tint = 10, ToneCurvePV2012 = {0, 0, 255, 255}}
        local photo = {
            getRawMetadata = function(_, key)
                return ({ uuid = 'a', fileFormat = 'RAW', smartPreviewInfo = {} })[key]
            end,
            getFormattedMetadata = function() return 'a.raw' end,
            getDevelopSettings = function() return current end,
            createDevelopSnapshot = function() return false end,
            applyDevelopSettings = function(_, values)
                assert(getmetatable(values) == nil)
                for key, value in pairs(values) do
                    if type(value) == 'table' then assert(getmetatable(value) == nil) end
                    current[key] = value
                end
            end,
        }
        catalog.getTargetPhoto = function() return photo end
        catalog.getTargetPhotos = function() return {photo} end
        catalog.findPhotoByUuid = function(_, id) if id == 'a' then return photo end end
        catalog.withWriteAccessDo = function(_, _, fn)
            local ok, err = pcall(fn)
            assert(ok, 'write callback threw: ' .. tostring(err))
            return 'executed'
        end
        local bridge = require 'Bridge'
        local function request(cmd, args)
            return bridge.dispatch({id = 1, token = 'test-uuidtest-uuid', cmd = cmd, args = args})
        end
        assert(request('get_selected_photo').result.has_smart_preview == true)
        local result = request('set_settings', {photo_id = 'a', settings = {
            Temperature = 6000, ToneCurvePV2012 = {0, -1, 255, 260}, WhiteBalance = 'Auto'}})
        assert(result.ok and #result.result.applied == 2 and #result.result.clamped == 1)
        assert(result.result.failed[1].reason == 'UNKNOWN_KEY')
        assert(current.WhiteBalance == 'Custom' and current.ToneCurveName2012 == 'Custom')
        assert(current.ToneCurvePV2012[2] == 0 and current.ToneCurvePV2012[4] == 255)
        current.WhiteBalance = 'As Shot'
        photo.applyDevelopSettings = function(_, values) current.Temperature = values.Temperature end
        local mismatch = request('set_settings', {photo_id = 'a', settings = {Temperature = 6500}})
        assert(mismatch.result.failed[1].reason == 'READBACK_TIMEOUT')
        local invalid = request('set_settings', {photo_id = 'a', settings = {
            Temperature = {1, 2, 3, 4}, ToneCurvePV2012 = {0, 1, 2}}})
        assert(invalid.ok and #invalid.result.failed == 2)
        assert(request('snapshot_create', {photo_id = 'a'}).error.code == 'SNAPSHOT_FAILED')
        catalog.withWriteAccessDo = function(_, _, fn)
            catalog.getPath = function() return 'E:/other.lrcat' end
            local ok = pcall(fn)
            assert(ok, 'guard threw inside write gate')
            return 'executed'
        end
        assert(request('set_settings', {photo_id = 'a', settings = {Temperature = 7000}})
            .error.code == 'CATALOG_NOT_ALLOWED')
    """)


def test_busy_reply_and_cleanup_after_handler_failure(tmp_path):
    lua = stubbed_runtime(tmp_path)
    lua.execute("""
        local json = require 'Json'
        local receiver, sender, queue, replies = nil, nil, {}, {}
        modules.LrSocket.bind = function(options)
            if options.mode == 'receive' then receiver = options else sender = options end
            options.onError(nil, 'timeout')
            return {close = function() end, reconnect = function() end,
                send = function(_, value) replies[#replies + 1] = json.decode(value) end}
        end
        modules.LrLogger = function() return {enable = function() end,
            info = function() error('log failed') end, error = function() end} end
        modules.LrTasks.startAsyncTask = function(fn) queue[#queue + 1] = fn end
        modules.LrTasks.sleep = function()
            sender.onConnected()
            local function msg(id, token)
                receiver.onMessage(nil, json.encode({id = id, token = token, cmd = 'ping'}))
            end
            msg(1, 'test-uuidtest-uuid')
            msg(2, 'test-uuidtest-uuid')
            assert(replies[1].id == 2 and replies[1].error.code == 'BUSY')
            msg(3, 'bad')
            assert(replies[2].id == 3 and replies[2].error.code == 'UNAUTHORIZED')
            local first = table.remove(queue, 1)
            first()
            msg(4, 'test-uuidtest-uuid')
            assert(#queue == 1, 'busy was not cleared after a task error')
            _G.styleMatchRunning = false
        end
        require('Bridge').start()
        scheduled({})
    """)


def test_snapshot_readback_waits_for_delayed_restore(tmp_path):
    lua = stubbed_runtime(tmp_path)
    lua.execute("""
        local now, restored = 0, false
        modules.LrTasks.sleep = function(t) now = now + t end
        modules.LrApplicationView = {getCurrentModuleName = function() return 'develop' end}
        local photo = {
            getRawMetadata = function(_, key) if key == 'uuid' then return 'a' end end,
            getDevelopSettings = function() return {Exposure2012 = restored and now >= 0.8 and 1 or 0} end,
            getDevelopSnapshots = function() return {{snapshotID = 1}} end,
            applyDevelopSnapshot = function() restored = true end,
        }
        catalog.getTargetPhoto = function() return photo end
        catalog.findPhotoByUuid = function(_, id) if id == 'a' then return photo end end
        catalog.withWriteAccessDo = function(_, _, fn) fn(); return 'executed' end
        local response = require('Bridge').dispatch({id = 1, token = 'test-uuidtest-uuid',
            cmd = 'snapshot_restore', args = {photo_id = 'a', snapshot_id = '1'}})
        assert(response.ok and response.result.readback.Exposure2012 == 1 and now >= 1.3)
    """)
