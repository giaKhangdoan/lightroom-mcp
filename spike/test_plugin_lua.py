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
                    options.onError(nil, 'failed to open')
                elseif late_failure and options.port == 58790 then
                    pending[#pending + 1] = { at = now + 2.2,
                        callback = function()
                            local file = assert(io.open(test_root .. '/lr-style-mcp/bridge.json', 'rb'))
                            initial_config = file:read('*a')
                            file:close()
                            options.onError(nil, 'failed to open')
                        end }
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


def test_init_accepts_silent_sockets_and_writes_config(tmp_path):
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
    assert json.loads(lua.globals().initial_config)['recv_port'] == 58790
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
        photo.applyDevelopSettings = function(_, values)
            for key, value in pairs(values) do current[key] = value end
            current.ToneCurveName2012 = 'Linear'
        end
        local linear = request('set_settings', {photo_id = 'a', settings = {ToneCurvePV2012 = {0, 0, 255, 255}}})
        assert(#linear.result.applied == 1 and #linear.result.failed == 0)
        local renamed = request('set_settings', {photo_id = 'a', settings = {ToneCurvePV2012 = {0, 10, 255, 255}}})
        assert(renamed.result.failed[1].reason == 'READBACK_TIMEOUT')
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


def test_overlapping_messages_are_processed_in_order(tmp_path):
    lua = stubbed_runtime(tmp_path)
    lua.execute("""
        local json = require 'Json'
        local receiver, sender, queue, replies = nil, nil, {}, {}
        local now, triggered = 0, false
        modules.LrSocket.bind = function(options)
            if options.mode == 'receive' then receiver = options else sender = options end
            return {close = function() end, reconnect = function() end,
                send = function(_, value) replies[#replies + 1] = json.decode(value) end}
        end
        modules.LrTasks.startAsyncTask = function(fn) queue[#queue + 1] = fn end
        modules.LrTasks.sleep = function(t)
            now = now + t
            if not triggered and now >= 1.6 then
                triggered = true
                sender.onConnected()
                for id = 1, 2 do
                    receiver.onMessage(nil, json.encode({id = id, token = 'test-uuidtest-uuid', cmd = 'ping'}))
                end
                assert(#queue == 1 and #replies == 0)
                table.remove(queue, 1)()
                assert(#replies == 2 and replies[1].id == 1 and replies[2].id == 2)
                assert(replies[1].ok and replies[1].result.catalog_allowed)
                assert(replies[2].ok and replies[2].result.catalog_allowed)
                _G.styleMatchRunning = false
            end
        end
        require('Bridge').start()
        scheduled({})
        assert(triggered)
    """)


def test_queued_message_runs_after_handler_failure(tmp_path):
    lua = stubbed_runtime(tmp_path)
    lua.execute("""
        local json = require 'Json'
        local receiver, sender, queue, replies = nil, nil, {}, {}
        local now, triggered, failLog = 0, false, true
        modules.LrSocket.bind = function(options)
            if options.mode == 'receive' then receiver = options else sender = options end
            return {close = function() end, reconnect = function() end,
                send = function(_, value) replies[#replies + 1] = json.decode(value) end}
        end
        modules.LrLogger = function() return {enable = function() end,
            info = function() if failLog then failLog = false; error('log failed') end end,
            error = function() end} end
        modules.LrTasks.startAsyncTask = function(fn) queue[#queue + 1] = fn end
        modules.LrTasks.sleep = function(t)
            now = now + t
            if not triggered and now >= 1.6 then
                triggered = true
                sender.onConnected()
                for id = 1, 2 do
                    receiver.onMessage(nil, json.encode({id = id, token = 'test-uuidtest-uuid', cmd = 'ping'}))
                end
                table.remove(queue, 1)()
                assert(#replies == 1 and replies[1].id == 2 and replies[1].ok)
                receiver.onMessage(nil, json.encode({id = 3, token = 'test-uuidtest-uuid', cmd = 'ping'}))
                assert(#queue == 1, 'busy was not cleared after a task error')
                _G.styleMatchRunning = false
            end
        end
        require('Bridge').start()
        scheduled({})
        assert(triggered)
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


def test_processed_dng_uses_incremental_wb(tmp_path):
    # Real LrC 13 run: a processed DNG (CameraProfile 'Embedded') had no Temperature/Tint, only Incremental*.
    lua = stubbed_runtime(tmp_path)
    lua.execute("""
        local current = {IncrementalTemperature = 0, IncrementalTint = 0, WhiteBalance = 'As Shot',
                         ProcessVersion = '15.4'}
        local photo = {
            getRawMetadata = function(_, key) return ({ uuid = 'a', fileFormat = 'DNG' })[key] end,
            getFormattedMetadata = function() return 'p05.dng' end,
            getDevelopSettings = function() return current end,
            applyDevelopSettings = function(_, values) for k, v in pairs(values) do current[k] = v end end,
        }
        catalog.getTargetPhoto = function() return photo end
        catalog.getTargetPhotos = function() return {photo} end
        catalog.findPhotoByUuid = function(_, id) if id == 'a' then return photo end end
        catalog.withWriteAccessDo = function(_, _, fn) fn(); return 'executed' end
        local bridge = require 'Bridge'
        local result = bridge.dispatch({id = 1, token = 'test-uuidtest-uuid', cmd = 'set_settings',
            args = {photo_id = 'a', settings = {IncrementalTemperature = 10, Temperature = 5000}}})
        assert(result.ok, 'set_settings failed')
        local failed = result.result.failed
        assert(#failed == 1 and failed[1].key == 'Temperature' and failed[1].reason == 'WRONG_KEY_FAMILY')
        assert(current.IncrementalTemperature == 10 and current.Temperature == nil)
    """)


def test_non_raw_wb_write_sets_custom_white_balance(tmp_path):
    # Real LrC 13 run: IncrementalTemperature on a TIFF stayed 0 while WhiteBalance was 'As Shot'.
    lua = stubbed_runtime(tmp_path)
    lua.execute("""
        local current = {IncrementalTemperature = 0, IncrementalTint = 0, WhiteBalance = 'As Shot'}
        local photo = {
            getRawMetadata = function(_, key) return ({ uuid = 'a', fileFormat = 'TIFF' })[key] end,
            getFormattedMetadata = function() return 'chart.tif' end,
            getDevelopSettings = function() return current end,
            applyDevelopSettings = function(_, values)
                if values.WhiteBalance == 'Custom' then
                    for key, value in pairs(values) do current[key] = value end
                end
            end,
        }
        catalog.getTargetPhoto = function() return photo end
        catalog.getTargetPhotos = function() return {photo} end
        catalog.findPhotoByUuid = function(_, id) if id == 'a' then return photo end end
        catalog.withWriteAccessDo = function(_, _, fn) fn(); return 'executed' end
        local bridge = require 'Bridge'
        local result = bridge.dispatch({id = 1, token = 'test-uuidtest-uuid', cmd = 'set_settings',
            args = {photo_id = 'a', settings = {IncrementalTemperature = 10}}})
        assert(result.ok and #result.result.failed == 0, 'WB write failed')
        assert(current.WhiteBalance == 'Custom' and current.IncrementalTemperature == 10)
    """)


def test_masks_write_preserves_and_rolls_back(tmp_path):
    lua = stubbed_runtime(tmp_path)
    lua.execute("""
        local json = require 'Json'
        local current = {MaskGroupBasedCorrections = {{nested = {a = 1}}}}
        local original = json.encode(current.MaskGroupBasedCorrections[1])
        local fail = false
        local photo = {
            getRawMetadata = function(_, key) if key == 'uuid' then return 'a' end end,
            getDevelopSettings = function() return current end,
            applyDevelopSettings = function(_, values)
                assert(getmetatable(values.MaskGroupBasedCorrections) == nil)
                if fail then
                    fail = false
                    current.MaskGroupBasedCorrections = {{CorrectionID = 'corrupt'}}
                else current.MaskGroupBasedCorrections = values.MaskGroupBasedCorrections end
            end,
        }
        catalog.getTargetPhoto = function() return photo end
        catalog.findPhotoByUuid = function(_, id) if id == 'a' then return photo end end
        catalog.withWriteAccessDo = function(_, _, fn) fn(); return 'executed' end
        local bridge = require 'Bridge'
        local function request(args)
            return bridge.dispatch({id = 1, token = 'test-uuidtest-uuid', cmd = 'masks_write', args = args})
        end
        local ok = request({photo_id = 'a', append = json.decode('{"CorrectionID":"new"}')})
        assert(ok.ok and #current.MaskGroupBasedCorrections == 2, ok.error and (ok.error.code .. ':' .. tostring(ok.error.message)) or 'count')
        assert(json.encode(current.MaskGroupBasedCorrections[1]) == original)
        fail = true
        local result = request({photo_id = 'a', append = {CorrectionID = 'bad'}})
        assert(not result.ok and result.error.code == 'GRADIENT_WRITE_FAILED')
        assert(#current.MaskGroupBasedCorrections == 2 and current.MaskGroupBasedCorrections[2].CorrectionID == 'new')
    """)


def test_ai_mask_controller_commands(tmp_path):
    lua = stubbed_runtime(tmp_path)
    lua.execute("""
        local masks, values, calls, masking = {}, {}, 0, false
        modules.LrApplicationView = {getCurrentModuleName = function() return 'develop' end}
        modules.LrDevelopController = {
            getAllMasks = function() return masks end,
            createNewMask = function(kind, subtype)
                assert(masking and kind == 'aiSelection' and subtype == 'subject')
                masks[1] = {ID = 'new', Name = 'Mask 1', Tools = {{Subtype = subtype}}}
            end,
            selectTool = function(tool) assert(tool == 'masking'); masking = true end,
            selectMask = function(id) assert(masking and id == 'new'); calls = calls + 1 end,
            setValue = function(key, value) values[key] = value end,
            getValue = function(key) return values[key] end,
            deleteMask = function(id) assert(id == 'new'); masks = {} end,
        }
        local photo = {getRawMetadata = function(_, key) if key == 'uuid' then return 'a' end end}
        catalog.getTargetPhoto = function() return photo end
        catalog.findPhotoByUuid = function(_, id) if id == 'a' then return photo end end
        local bridge = require 'Bridge'
        local function request(cmd, args)
            args.photo_id = 'a'
            return bridge.dispatch({id = 1, token = 'test-uuidtest-uuid', cmd = cmd, args = args})
        end
        assert(request('mask_create', {kind = 'people'}).error.code == 'UNSUPPORTED')
        assert(request('mask_create', {kind = 'subject'}).result.mask_id == 'new')
        assert(request('mask_list', {}).result.masks[1].kind == 'subject')
        local before = calls
        assert(request('mask_set', {mask_id = 'missing', params = {local_Exposure = 1}})
            .error.code == 'MASK_NOT_FOUND' and calls == before)
        assert(request('mask_delete', {mask_id = 'missing'}).error.code == 'MASK_NOT_FOUND' and calls == before)
        local set = request('mask_set', {mask_id = 'new', params = {local_Exposure = 1}})
        assert(set.ok and set.result.values.local_Exposure == 1)
        assert(request('mask_set', {mask_id = 'new', params = {local_Exposure = 5}})
            .error.code == 'INVALID_ARGUMENT')
        assert(request('mask_delete', {mask_id = 'new'}).ok and #masks == 0)
    """)


def test_masks_write_accepts_lightroom_radial_flip(tmp_path):
    lua = stubbed_runtime(tmp_path)
    lua.execute("""
        local current = {MaskGroupBasedCorrections = {}}
        local photo = {
            getRawMetadata = function(_, key) if key == 'uuid' then return 'a' end end,
            getDevelopSettings = function() return current end,
            applyDevelopSettings = function(_, values)
                current.MaskGroupBasedCorrections = values.MaskGroupBasedCorrections
                current.MaskGroupBasedCorrections[1].CorrectionMasks[1].Flipped = true
            end,
        }
        catalog.getTargetPhoto = function() return photo end
        catalog.findPhotoByUuid = function(_, id) if id == 'a' then return photo end end
        catalog.withWriteAccessDo = function(_, _, fn) fn(); return 'executed' end
        local result = require('Bridge').dispatch({id = 1, token = 'test-uuidtest-uuid',
            cmd = 'masks_write', args = {photo_id = 'a', append = {
                CorrectionID = 'new', CorrectionMasks = {{What = 'Mask/CircularGradient', Flipped = false}}
            }}})
        assert(result.ok and current.MaskGroupBasedCorrections[1].CorrectionMasks[1].Flipped == true)
    """)


def test_rollback_failure_is_reported(tmp_path):
    lua = stubbed_runtime(tmp_path)
    lua.execute("""
        local current = {MaskGroupBasedCorrections = {{CorrectionID = 'old'}}}
        local attempts = 0
        local photo = {
            getRawMetadata = function(_, key) if key == 'uuid' then return 'a' end end,
            getDevelopSettings = function() return current end,
            applyDevelopSettings = function()
                attempts = attempts + 1
                if attempts > 1 then error('rollback failed') end
                current.MaskGroupBasedCorrections = {{CorrectionID = 'broken'}}
            end,
        }
        catalog.getTargetPhoto = function() return photo end
        catalog.findPhotoByUuid = function(_, id) if id == 'a' then return photo end end
        catalog.withWriteAccessDo = function(_, _, fn) fn(); return 'executed' end
        local result = require('Bridge').dispatch({id = 1, token = 'test-uuidtest-uuid',
            cmd = 'masks_write', args = {photo_id = 'a', append = {CorrectionID = 'new'}}})
        assert(not result.ok and result.error.code == 'GRADIENT_ROLLBACK_FAILED')
    """)


def test_mask_readback_tolerance_and_failed_delete(tmp_path):
    lua = stubbed_runtime(tmp_path)
    lua.execute("""
        modules.LrApplicationView = {getCurrentModuleName = function() return 'develop' end}
        local masks = {{ID = 'user'}}
        local selected = false
        modules.LrDevelopController = {
            getAllMasks = function() return masks end,
            selectTool = function(tool) assert(tool == 'masking') end,
            selectMask = function(id) assert(id == 'user'); selected = true end,
            setValue = function() assert(selected) end,
            getValue = function() return 1.12 end,
            deleteMask = function(id) assert(selected and id == 'user') end,
        }
        local photo = {getRawMetadata = function(_, key) if key == 'uuid' then return 'a' end end}
        catalog.getTargetPhoto = function() return photo end
        catalog.findPhotoByUuid = function(_, id) if id == 'a' then return photo end end
        local bridge = require 'Bridge'
        local function request(cmd, args)
            args.photo_id = 'a'
            return bridge.dispatch({id = 1, token = 'test-uuidtest-uuid', cmd = cmd, args = args})
        end
        assert(request('mask_set', {mask_id = 'user', params = {local_Exposure = 1.123}}).ok)
        local result = request('mask_delete', {mask_id = 'user'})
        assert(not result.ok and result.error.code == 'MASK_DELETE_FAILED')
    """)


def test_plugin_manifest_version():
    lua = runtime()
    info = lua.execute((PLUGIN / 'Info.lua').read_text(encoding='utf-8'))
    assert (info.VERSION.major, info.VERSION.minor, info.VERSION.revision) == (0, 5, 0)


def test_masks_write_tolerates_rounding_and_reports_mismatch(tmp_path):
    lua = stubbed_runtime(tmp_path)
    lua.execute("""
        local current = {MaskGroupBasedCorrections = {}}
        local drop = false
        local photo = {
            getRawMetadata = function(_, key) if key == 'uuid' then return 'a' end end,
            getDevelopSettings = function() return current end,
            applyDevelopSettings = function(_, values)
                current.MaskGroupBasedCorrections = values.MaskGroupBasedCorrections
                local entry = current.MaskGroupBasedCorrections[#current.MaskGroupBasedCorrections]
                if entry and entry.CorrectionMasks then
                    entry.CorrectionMasks[1].Left = 0.150000  -- LR keeps ~6 significant digits
                    if drop and entry.CorrectionID == 'a2' then entry.LocalTint = nil end
                end
            end,
        }
        catalog.getTargetPhoto = function() return photo end
        catalog.findPhotoByUuid = function(_, id) if id == 'a' then return photo end end
        catalog.withWriteAccessDo = function(_, _, fn) fn(); return 'executed' end
        local function write(id)
            return require('Bridge').dispatch({id = 1, token = 'test-uuidtest-uuid', cmd = 'masks_write',
                args = {photo_id = 'a', append = {CorrectionID = id, LocalTint = 0.1,
                    CorrectionMasks = {{What = 'Mask/CircularGradient', Left = 0.15000000000000002}}}}})
        end
        assert(write('a1').ok)
        drop = true
        local failed = write('a2')
        assert(failed.error.code == 'GRADIENT_WRITE_FAILED')
        assert(failed.error.message:find('LocalTint', 1, true), failed.error.message)
        assert(#current.MaskGroupBasedCorrections == 1)
    """)
