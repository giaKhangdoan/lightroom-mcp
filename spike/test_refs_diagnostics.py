import pytest

from test_plugin_lua import stubbed_runtime


@pytest.fixture
def refs_lua(tmp_path):
    lua = stubbed_runtime(tmp_path)
    lua.execute("""
        logs = {}
        logger_broken = false
        modules.LrLogger = function()
            return {enable = function() end, info = function(_, message)
                if logger_broken then error('logger failed') end
                logs[#logs + 1] = message
            end}
        end
        user = {getRawMetadata = function(_, key)
            if key == 'uuid' then return 'user' end
            if key == 'path' then return 'private/user.png' end
        end}
        ref = {getRawMetadata = function(_, key)
            if key == 'uuid' then return 'ref' end
            if key == 'path' then return 'private/reference.jpg' end
        end}
        target, source = user, 'original'
        group = {getName = function() return 'Style Match – references' end,
            getPhotos = function() return {ref} end, addPhotos = function() end}
        modules.LrApplicationView = {getCurrentModuleName = function() return 'develop' end,
            switchToModule = function() end}
        catalog.getChildCollections = function() return {group} end
        catalog.getTargetPhoto = function() return target end
        catalog.getTargetPhotos = function() return target and {target} or {} end
        catalog.getActiveSources = function() return {source} end
        catalog.setActiveSources = function(_, list) source = list[1] end
        catalog.setSelectedPhotos = function(_, photo) if photo == user then target = user end end
        catalog.findPhotoByPath = function() return ref end
        local function equal(a, b)
            if type(a) ~= type(b) then return false end
            if type(a) ~= 'table' then return a == b end
            for k, v in pairs(a) do if not equal(v, b[k]) then return false end end
            for k in pairs(b) do if a[k] == nil then return false end end
            return true
        end
        commands = {ensureDevelop = function() end}
        h = {findPhoto = function(uuid) return catalog, uuid == 'user' and user or ref end,
            fail = function(code, message, hint) error({code = code, message = message or code,
                hint = hint}, 0) end,
            plain = function(x) return x end, matches = equal,
            write = function(_, _, _, _, _, fn) return fn() end}
        allowed = function() return true end
        require('Refs')(commands, h)
        function assert_stage(stage)
            local found = false
            for _, message in ipairs(logs) do
                assert(not message:find('private/', 1, true))
                if message:find('SELECTION_FAILED stage=' .. stage, 1, true) then found = true end
            end
            assert(found, 'Missing diagnostic stage: ' .. stage)
        end
    """)
    return lua


def test_no_target_reports_diagnostic_without_changing_error(refs_lua):
    refs_lua.execute("""
        target = nil
        local ok, err = pcall(commands.select_photo, {photo_id = 'ref'}, allowed)
        assert(not ok and err.code == 'SELECTION_FAILED' and err.message == 'SELECTION_FAILED')
        assert(source == 'original')
        assert_stage('select_photo.no_target')
    """)


def test_target_disappearing_at_recheck_has_distinct_diagnostic(refs_lua):
    refs_lua.execute("""
        local reads = 0
        catalog.getTargetPhoto = function()
            reads = reads + 1
            if reads == 1 then return user end
        end
        local ok, err = pcall(commands.select_photo, {photo_id = 'ref'}, allowed)
        assert(not ok and err.code == 'SELECTION_FAILED')
        assert(source == 'original')
        assert_stage('select_photo.no_target_recheck')
    """)


def test_timeout_reports_diagnostics_and_restores_selection(refs_lua):
    refs_lua.execute("""
        local result = commands.select_photo({photo_id = 'ref'}, allowed)
        assert(not result.selected and result.error == 'SELECTION_FAILED' and result.restored)
        assert(target == user and source == 'original')
        assert(not commands.selection_restore({}, allowed).restored)
        assert_stage('select_photo.timeout')
        assert_stage('select_photo.error')
    """)


def test_sdk_error_and_throwing_path_getter_do_not_break_diagnostics_or_restore(refs_lua):
    refs_lua.execute("""
        user.getRawMetadata = function(_, key)
            if key == 'uuid' then return 'user' end
            if key == 'path' then error('private/path getter failed') end
        end
        catalog.setSelectedPhotos = function(_, photo)
            if photo == ref then error('private/SDK error detail') end
            target = photo
        end
        local result = commands.select_photo({photo_id = 'ref'}, allowed)
        assert(not result.selected and result.error:find('private/SDK error detail', 1, true))
        assert(result.restored and target == user and source == 'original')
        assert_stage('select_photo.error')
        assert_stage('select_photo.restore')
    """)


def test_ref_import_restore_failure_reports_diagnostic(refs_lua):
    refs_lua.execute("""
        group.addPhotos = function() target = ref end
        catalog.setSelectedPhotos = function() end
        local ok, err = pcall(commands.ref_import,
            {path = 'refs/' .. string.rep('a', 40) .. '.jpg', refs_dir = 'refs'}, allowed)
        assert(not ok and err.code == 'SELECTION_FAILED')
        assert_stage('ref_import.restore')
    """)


@pytest.mark.parametrize('command', ['region_render', 'region_probe'])
def test_region_selection_wrapper_reports_diagnostic(refs_lua, command):
    refs_lua.globals().tested_command = command
    refs_lua.execute("""
        commands.select_photo = function()
            return {selected = false, restored = true, error = 'private/SDK error detail', ms = 0}
        end
        local args = {photo_id = 'ref', user_photo_id = 'user', reference = true,
            kind = 'subject', regions = {'subject'}, out_dir = 'out', refs_dir = 'refs'}
        local ok, result = pcall(commands[tested_command], args, allowed)
        if tested_command == 'region_render' then
            assert(not ok and result.code == 'SELECTION_FAILED' and result.message == 'private/SDK error detail')
        else
            assert(ok and result.error == 'SELECTION_FAILED' and result.restored)
        end
        assert(target == user and source == 'original')
        assert_stage(tested_command .. '.select')
    """)


@pytest.mark.parametrize('missing_target', [False, True])
def test_logger_failure_preserves_selection_error_and_cleanup(refs_lua, missing_target):
    refs_lua.globals().missing_target = missing_target
    refs_lua.execute("""
        logger_broken = true
        if missing_target then target = nil end
        local ok, result = pcall(commands.select_photo, {photo_id = 'ref'}, allowed)
        if missing_target then
            assert(not ok and result.code == 'SELECTION_FAILED')
        else
            assert(ok and not result.selected and result.error == 'SELECTION_FAILED' and result.restored)
            assert(target == user and source == 'original')
        end
    """)


@pytest.mark.parametrize('transient_target', ['user', 'nil'])
def test_transient_reference_selection_retries_until_stable(refs_lua, transient_target):
    refs_lua.globals().transient_target_is_nil = transient_target == 'nil'
    refs_lua.execute("""
        local attempts, reads, developed = 0, 0, 0
        catalog.setSelectedPhotos = function(_, photo)
            target = photo
            if photo == ref then attempts, reads = attempts + 1, 0 end
        end
        catalog.getTargetPhoto = function()
            if target == ref and attempts == 1 then
                reads = reads + 1
                if reads > 1 then
                    if transient_target_is_nil then return nil end
                    return user
                end
            end
            return target
        end
        local ensure_develop = require('Commands').ensureDevelop
        commands.ensureDevelop = function(photo, changed)
            local result = ensure_develop(photo, changed)
            developed = developed + 1
            return result
        end
        local result = commands.select_photo({photo_id = 'ref'}, allowed)
        assert(result.selected, 'Transient reference selection must retry instead of failing early')
        assert(attempts > 1 and developed > 0 and catalog:getTargetPhoto() == ref)
        local restored = commands.selection_restore({}, allowed)
        assert(restored.restored and target == user and source == 'original')
    """)


def test_persistently_flapping_selection_times_out_and_restores(refs_lua):
    refs_lua.execute("""
        local attempts, reads = 0, 0
        catalog.setSelectedPhotos = function(_, photo)
            target = photo
            if photo == ref then attempts, reads = attempts + 1, 0 end
        end
        catalog.getTargetPhoto = function()
            if target == ref then
                reads = reads + 1
                if reads > 1 then return user end
            end
            return target
        end
        commands.ensureDevelop = require('Commands').ensureDevelop
        local result = commands.select_photo({photo_id = 'ref'}, allowed)
        assert(not result.selected and result.error == 'SELECTION_FAILED' and result.restored)
        assert(result.ms >= 5000, 'A transient match must not consume the retry deadline early')
        assert(attempts > 1)
        assert(target == user and source == 'original')
    """)


def test_selection_lost_while_develop_settles_is_retried(refs_lua):
    refs_lua.execute("""
        local attempts, invalidated = 0, false
        catalog.setSelectedPhotos = function(_, photo)
            target = photo
            if photo == ref then attempts = attempts + 1 end
        end
        local original_sleep = modules.LrTasks.sleep
        modules.LrTasks.sleep = function(seconds)
            original_sleep(seconds)
            if seconds == 0.5 and not invalidated then
                invalidated, target = true, user
            end
        end
        commands.ensureDevelop = require('Commands').ensureDevelop
        local result = commands.select_photo({photo_id = 'ref'}, allowed)
        assert(invalidated and result.selected and attempts > 1 and target == ref)
        assert(commands.selection_restore({}, allowed).restored)
        assert(target == user and source == 'original')
    """)


def test_stable_selection_uses_real_develop_readiness_and_restores(refs_lua):
    refs_lua.execute("""
        catalog.setSelectedPhotos = function(_, photo) target = photo end
        commands.ensureDevelop = require('Commands').ensureDevelop
        local result = commands.select_photo({photo_id = 'ref'}, allowed)
        assert(result.selected and target == ref and result.ms >= 500)
        assert(commands.selection_restore({}, allowed).restored)
        assert(target == user and source == 'original')
    """)


def test_real_develop_timeout_is_preserved_and_selection_restored(refs_lua):
    refs_lua.execute("""
        catalog.setSelectedPhotos = function(_, photo) target = photo end
        modules.LrApplicationView.getCurrentModuleName = function() return 'library' end
        commands.ensureDevelop = require('Commands').ensureDevelop
        local result = commands.select_photo({photo_id = 'ref'}, allowed)
        assert(not result.selected and result.error == 'NEEDS_DEVELOP' and result.restored)
        assert(target == user and source == 'original')
    """)


def test_guard_denial_during_wait_aborts_and_restores_when_catalog_is_allowed_again(refs_lua):
    refs_lua.execute("""
        local slept, denied, attempts, developed = false, false, 0, 0
        local original_sleep = modules.LrTasks.sleep
        modules.LrTasks.sleep = function(seconds)
            slept = true
            original_sleep(seconds)
        end
        allowed = function()
            if slept and not denied then denied = true; return false end
            return true
        end
        catalog.setSelectedPhotos = function(_, photo)
            if photo == ref then attempts = attempts + 1 else target = photo end
        end
        commands.ensureDevelop = function() developed = developed + 1 end
        local result = commands.select_photo({photo_id = 'ref'}, allowed)
        assert(denied and not result.selected and result.error == 'CATALOG_NOT_ALLOWED')
        assert(result.restored and target == user and source == 'original')
        assert(attempts == 1 and developed == 0)
    """)


def test_persistent_guard_denial_does_not_bypass_catalog_guard_for_restore(refs_lua):
    refs_lua.execute("""
        local slept, developed = false, 0
        local original_sleep = modules.LrTasks.sleep
        modules.LrTasks.sleep = function(seconds)
            slept = true
            original_sleep(seconds)
        end
        allowed = function() return not slept end
        commands.ensureDevelop = function() developed = developed + 1 end
        local result = commands.select_photo({photo_id = 'ref'}, allowed)
        assert(not result.selected and result.error == 'CATALOG_NOT_ALLOWED')
        assert(not result.restored and developed == 0)
        allowed = function() return true end
        assert(commands.selection_restore({}, allowed).restored)
        assert(target == user and source == 'original')
    """)


def test_guard_denial_after_candidate_match_aborts_before_develop(refs_lua):
    refs_lua.execute("""
        local slept, denied, developed = false, false, 0
        local original_sleep = modules.LrTasks.sleep
        modules.LrTasks.sleep = function(seconds)
            slept = true
            original_sleep(seconds)
        end
        allowed = function()
            if slept and not denied then denied = true; return false end
            return true
        end
        catalog.setSelectedPhotos = function(_, photo) target = photo end
        local ensure_develop = require('Commands').ensureDevelop
        commands.ensureDevelop = function(photo, changed)
            developed = developed + 1
            return ensure_develop(photo, changed)
        end
        local result = commands.select_photo({photo_id = 'ref'}, allowed)
        assert(denied and not result.selected and result.error == 'CATALOG_NOT_ALLOWED')
        assert(developed == 0 and result.restored)
        assert(target == user and source == 'original')
    """)
