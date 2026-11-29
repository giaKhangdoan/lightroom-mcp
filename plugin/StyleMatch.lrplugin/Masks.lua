local controller = import 'LrDevelopController'
local tasks = import 'LrTasks'
local date = import 'LrDate'
local json = require 'Json'

return function(commands, h)
    local function selected(args, allowed)
        local catalog, photo = h.findPhoto(args.photo_id, true)
        if not allowed() then h.fail('CATALOG_NOT_ALLOWED') end
        commands.ensureDevelop(photo)
        h.findPhoto(args.photo_id, true)
        if not allowed() then h.fail('CATALOG_NOT_ALLOWED') end
        return catalog, photo
    end
    local function available(...)
        for _, name in ipairs({...}) do
            if type(controller[name]) ~= 'function' then h.fail('UNSUPPORTED', name .. ' unavailable') end
        end
    end
    local function hasMask(id)
        for _, mask in ipairs(controller.getAllMasks() or {}) do
            if mask.ID == id then return true end
        end
        return false
    end
    -- Returns a description of the first mismatch, or nil. LR stores ~6 significant digits, hence 1e-4.
    local function mismatch(actual, expected, allowExtra, path)
        if type(actual) ~= type(expected) then
            return path .. ': ' .. tostring(actual) .. ' vs ' .. tostring(expected)
        end
        if type(expected) == 'number' then
            if math.abs(actual - expected) <= 1e-4 then return nil end
            return path .. ': ' .. tostring(actual) .. ' vs ' .. tostring(expected)
        end
        if type(expected) ~= 'table' then
            return actual ~= expected and (path .. ': ' .. tostring(actual) .. ' vs ' .. tostring(expected)) or nil
        end
        for k, v in pairs(expected) do
            local flipped = k == 'Flipped' and expected.What == 'Mask/CircularGradient'
                and v == false and actual[k] == true
            local problem = not flipped and mismatch(actual[k], v, allowExtra, path .. '.' .. tostring(k))
            if problem then return problem end
        end
        if not allowExtra then
            for k in pairs(actual) do
                if expected[k] == nil then return path .. '.' .. tostring(k) .. ': unexpected key' end
            end
        end
        return nil
    end
    function commands.mask_list(args, allowed)
        selected(args, allowed)
        available('getAllMasks')
        local masks = json.array()
        for _, mask in ipairs(controller.getAllMasks() or {}) do
            local tool = (mask.Tools or {})[1] or {}
            masks[#masks + 1] = {mask_id = mask.ID, name = mask.Name, kind = tool.Subtype or tool.Type}
        end
        return {masks = masks}
    end
    function commands.mask_create(args, allowed)
        -- 'people' is probed by spike/people_spike.py: LR may ask the user to pick a person first.
        if args.kind ~= 'subject' and args.kind ~= 'sky' and args.kind ~= 'background' and args.kind ~= 'people' then
            h.fail('UNSUPPORTED', 'Unsupported AI mask kind')
        end
        selected(args, allowed)
        available('getAllMasks', 'createNewMask', 'selectMask', 'selectTool')
        local before = {}
        for _, mask in ipairs(controller.getAllMasks() or {}) do before[mask.ID] = true end
        controller.selectTool('masking')
        h.findPhoto(args.photo_id, true)
        controller.createNewMask('aiSelection', args.kind)
        local start = date.currentTime()
        repeat
            for _, mask in ipairs(controller.getAllMasks() or {}) do
                if mask.ID and not before[mask.ID] then
                    h.findPhoto(args.photo_id, true)
                    return {mask_id = mask.ID, name = mask.Name}
                end
            end
            tasks.sleep(0.25)
        until date.currentTime() - start >= (tonumber(args.timeout) or 10)
        h.fail('NO_DETECTION', 'No mask detected', 'B?m OK trong Lightroom n?u c? h?p tho?i.')
    end
    function commands.mask_set(args, allowed)
        local limits = {local_Exposure = {-4, 4, 0.01}, local_Contrast = {-100, 100, 1},
            local_Highlights = {-100, 100, 1}, local_Shadows = {-100, 100, 1},
            local_Temperature = {-100, 100, 1}, local_Tint = {-100, 100, 1},
            local_Saturation = {-100, 100, 1}, local_Clarity = {-100, 100, 1},
            local_Dehaze = {-100, 100, 1}, local_Hue = {-180, 180, 0.02},
            local_Whites = {-100, 100, 0.02}, local_Blacks = {-100, 100, 0.02},
            local_Texture = {-100, 100, 0.02}, local_Amount = {0, 200, 0.02}}
        if type(args.params) ~= 'table' then h.fail('INVALID_ARGUMENT') end
        for key, value in pairs(args.params) do
            local limit = limits[key]
            if not limit or type(value) ~= 'number' or value ~= value
                or value < limit[1] or value > limit[2] then h.fail('INVALID_ARGUMENT') end
        end
        selected(args, allowed)
        available('getAllMasks', 'selectTool', 'selectMask', 'setValue', 'getValue')
        if not hasMask(args.mask_id) then h.fail('MASK_NOT_FOUND') end
        controller.selectTool('masking')
        controller.selectMask(args.mask_id)
        local values, changed = {}, false
        local function differs(key, actual, value)
            local step = limits[key][3]
            return type(actual) ~= 'number' or actual ~= actual or math.abs(actual - value) > step / 2 + 1e-9
        end
        for key, value in pairs(args.params) do
            changed = changed or differs(key, controller.getValue(key), value)
            h.findPhoto(args.photo_id, true)
            controller.setValue(key, value)
        end
        for key, value in pairs(args.params) do
            values[key] = controller.getValue(key)
            if differs(key, values[key], value) then h.fail('READBACK_FAILED', key) end
        end
        -- changed tells the server whether to wait for LR's delayed commit into develop settings
        return {values = values, changed = changed}
    end
    function commands.local_probe(args, allowed)
        local names = {local_Hue = true, local_ToningHue = true, local_ToningSaturation = true,
            local_Whites = true, local_Blacks = true, local_Texture = true, local_Amount = true,
            local_RefineSaturation = true}
        if type(args.params) ~= 'table' or #args.params == 0 then h.fail('INVALID_ARGUMENT') end
        for _, name in ipairs(args.params) do
            if not names[name] then h.fail('INVALID_ARGUMENT') end
        end
        local _, photo = selected(args, allowed)
        available('getAllMasks', 'selectTool', 'selectMask', 'getValue', 'setValue')
        if not hasMask(args.mask_id) then h.fail('MASK_NOT_FOUND') end
        controller.selectTool('masking')
        controller.selectMask(args.mask_id)
        local output = {}
        for _, name in ipairs(args.params) do
            local rangeOk, low, high = pcall(function()
                if type(controller.getRange) == 'function' then return controller.getRange(name) end
            end)
            local readOk, original = pcall(controller.getValue, name)
            local bounds = rangeOk and type(low) == 'number' and type(high) == 'number' and {low, high}
                or json.null
            local item = {range = bounds, readbacks = json.array(), restored = false,
                original_corrections = h.plain(photo:getDevelopSettings().MaskGroupBasedCorrections or {})}
            output[name] = item
            if readOk and type(original) == 'number' and type(low) == 'number' and type(high) == 'number' then
                local ok, problem = tasks.pcall(function()
                    for _, value in ipairs({low, high, math.max(low, math.min(high, 12.5)),
                        math.max(low, math.min(high, 12.24)), math.max(low, math.min(high, 12.26))}) do
                        selected(args, allowed)
                        if not hasMask(args.mask_id) then h.fail('MASK_NOT_FOUND') end
                        controller.selectTool('masking')
                        controller.selectMask(args.mask_id)
                        local before = h.plain(photo:getDevelopSettings())
                        local start = date.currentTime()
                        controller.setValue(name, value)
                        local actual, last, settings = controller.getValue(name), nil, before
                        if actual ~= original then
                            repeat
                                tasks.sleep(0.1)
                                settings = h.plain(photo:getDevelopSettings())
                                if last and h.matches(settings, last, 0) and not h.matches(settings, before, 0) then
                                    break
                                end
                                last = settings
                            until date.currentTime() - start >= 8
                        end
                        item.readbacks[#item.readbacks + 1] = {requested = value, actual = actual,
                            corrections = settings.MaskGroupBasedCorrections, ms = (date.currentTime() - start) * 1000}
                    end
                end)
                local restored = tasks.pcall(function()
                    selected(args, allowed)
                    if not hasMask(args.mask_id) then h.fail('MASK_NOT_FOUND') end
                    controller.selectTool('masking')
                    controller.selectMask(args.mask_id)
                    controller.setValue(name, original)
                end)
                local verify, actual = false, nil
                if restored then verify, actual = pcall(controller.getValue, name) end
                item.restored = restored and verify and actual == original
                -- Controller commits can arrive after the immediate readback.
                if item.restored then
                    tasks.sleep(3)
                    local start = date.currentTime()
                    repeat
                        local current = photo:getDevelopSettings().MaskGroupBasedCorrections or {}
                        item.commit_restored = h.matches(current, item.original_corrections, 0)
                        if item.commit_restored then break end
                        tasks.sleep(0.1)
                    until date.currentTime() - start >= 8
                end
                if not ok then item.error = tostring(problem) end
                if not item.restored or not item.commit_restored then break end
            else
                item.error = 'range or original value unavailable'
            end
        end
        return output
    end
    function commands.probe_subject(args, allowed)
        local _, photo = selected(args, allowed)
        local original = commands.mask_list(args, allowed).masks
        local corrections = h.plain(photo:getDevelopSettings().MaskGroupBasedCorrections or {})
        local existing, output = {}, {cleaned = false}
        for _, mask in ipairs(original) do existing[mask.mask_id] = true end
        local ok, err = tasks.pcall(function()
            local created = commands.mask_create({photo_id = args.photo_id, kind = 'subject'}, allowed)
            output.mask_id = created.mask_id
            local start, previous, committed = date.currentTime(), nil, false
            repeat
                local settings = h.plain(photo:getDevelopSettings())
                local present = false
                for _, entry in ipairs(settings.MaskGroupBasedCorrections or {}) do
                    if entry.CorrectionID == created.mask_id then present = true end
                end
                committed = present and previous and h.matches(settings, previous, 0)
                if committed then break end
                previous = settings
                tasks.sleep(0.1)
            until date.currentTime() - start >= 8
            if not committed then h.fail('READBACK_TIMEOUT') end
            output.values = commands.local_probe({photo_id = args.photo_id, mask_id = created.mask_id,
                params = args.params}, allowed)
        end)
        local cleanOk, cleanErr = tasks.pcall(function()
            for _, mask in ipairs(commands.mask_list(args, allowed).masks) do
                if not existing[mask.mask_id] then
                    commands.mask_delete({photo_id = args.photo_id, mask_id = mask.mask_id}, allowed)
                    tasks.sleep(3)
                    for _, entry in ipairs(photo:getDevelopSettings().MaskGroupBasedCorrections or {}) do
                        if entry.CorrectionID == mask.mask_id then h.fail('MASK_DELETE_FAILED') end
                    end
                end
            end
        end)
        if not cleanOk then
            tasks.sleep(3)
            cleanOk, cleanErr = tasks.pcall(commands.masks_write,
                {photo_id = args.photo_id, replace = corrections}, allowed, true)
        end
        output.cleaned = cleanOk
        if not ok then output.error = tostring(type(err) == 'table' and err.code or err) end
        if not cleanOk then
            output.cleanup_error = tostring(type(cleanErr) == 'table' and cleanErr.code or cleanErr)
        end
        return output
    end
    function commands.mask_delete(args, allowed)
        selected(args, allowed)
        available('getAllMasks', 'selectTool', 'selectMask', 'deleteMask')
        if not hasMask(args.mask_id) then h.fail('MASK_NOT_FOUND') end
        controller.selectTool('masking')
        controller.selectMask(args.mask_id)
        controller.deleteMask(args.mask_id)
        local start = date.currentTime()
        repeat
            if not hasMask(args.mask_id) then return {deleted = args.mask_id} end
            tasks.sleep(0.1)
        until date.currentTime() - start >= 3
        h.fail('MASK_DELETE_FAILED', 'Mask remains after deletion')
    end
    function commands.masks_write(args, allowed, cleanup)
        local catalog, photo = h.findPhoto(args.photo_id, not cleanup)
        if (args.append == nil) == (args.replace == nil) then h.fail('INVALID_ARGUMENT') end
        local input = args.append or args.replace
        if type(input) ~= 'table' then h.fail('INVALID_ARGUMENT') end
        if args.replace then
            local count = 0
            for key in pairs(input) do
                if type(key) ~= 'number' or key < 1 or key % 1 ~= 0 then h.fail('INVALID_ARGUMENT') end
                count = count + 1
            end
            if count ~= #input then h.fail('INVALID_ARGUMENT') end
        end
        local old = h.plain(photo:getDevelopSettings().MaskGroupBasedCorrections or {})
        local wanted = args.replace and h.plain(args.replace) or h.plain(old)
        if args.append then wanted[#wanted + 1] = h.plain(args.append) end
        local function apply(value)
            h.write(catalog, photo, not cleanup, allowed, 'Style Match masks', function()
                photo:applyDevelopSettings({MaskGroupBasedCorrections = h.plain(value)}, 'Style Match masks')
            end)
        end
        local function rollback()
            tasks.pcall(apply, old)
            local start = date.currentTime()
            repeat
                local ok, actual = tasks.pcall(function()
                    return photo:getDevelopSettings().MaskGroupBasedCorrections or {}
                end)
                if ok and h.matches(actual, old, 0) then return end
                tasks.sleep(0.1)
            until date.currentTime() - start >= 3
            h.fail('GRADIENT_ROLLBACK_FAILED', 'Mask rollback could not be verified')
        end
        local ok, err = tasks.pcall(apply, wanted)
        if not ok then
            if type(err) == 'table' and (err.code == 'CATALOG_NOT_ALLOWED' or err.code == 'TARGET_CHANGED') then
                error(err, 0)
            end
            rollback()
            h.fail('GRADIENT_WRITE_FAILED', 'Mask write failed; rollback verified')
        end
        local start, actual, problem = date.currentTime()
        repeat
            actual = photo:getDevelopSettings().MaskGroupBasedCorrections or {}
            problem = #actual ~= #wanted and ('count ' .. #actual .. ' vs ' .. #wanted) or nil
            for i, value in ipairs(wanted) do
                if problem then break end
                if args.loose then
                    -- LR rewrites AI masks it must rebuild (drops ModelVersion, moves the reference point): check ids.
                    if (actual[i] or {}).CorrectionID ~= value.CorrectionID then
                        problem = '[' .. i .. '].CorrectionID: ' .. tostring((actual[i] or {}).CorrectionID)
                    end
                else
                    problem = mismatch(actual[i], value, args.append and i == #wanted, '[' .. i .. ']')
                end
            end
            if not problem then return {ok = true} end
            tasks.sleep(0.1)
        until date.currentTime() - start >= 3
        rollback()
        h.fail('GRADIENT_WRITE_FAILED', 'Mask readback did not match (' .. problem .. '); rollback verified')
    end
    -- Global Point Color is a list, not a numeric slider, so it is written whole like the mask array.
    function commands.point_colors_write(args, allowed)
        local catalog, photo = h.findPhoto(args.photo_id, true)
        if type(args.value) ~= 'table' then h.fail('INVALID_ARGUMENT') end
        local old = h.plain(photo:getDevelopSettings().PointColors or {})
        local wanted = h.plain(args.value)
        h.write(catalog, photo, true, allowed, 'Style Match point colour', function()
            photo:applyDevelopSettings({PointColors = h.plain(wanted)}, 'Style Match point colour')
        end)
        local start, problem = date.currentTime()
        repeat
            problem = mismatch(h.plain(photo:getDevelopSettings().PointColors or {}), wanted, false, 'PointColors')
            if not problem then return {ok = true, old = old} end
            tasks.sleep(0.1)
        until date.currentTime() - start >= 3
        return {ok = false, problem = problem, old = old}
    end
    -- Applies masks through a develop preset so LrC 13.3+ builds AI masks itself (spike: 13.0.1 does not).
    function commands.masks_preset(args, allowed)
        local catalog, photo = h.findPhoto(args.photo_id, true)
        if type(args.value) ~= 'table' then h.fail('INVALID_ARGUMENT') end
        local app = import 'LrApplication'
        local preset = app.addDevelopPresetForPlugin(_PLUGIN, 'Style Match AI parts',
            {MaskGroupBasedCorrections = h.plain(args.value)})
        h.write(catalog, photo, true, allowed, 'Style Match AI parts', function()
            -- 3rd argument (updateAISettings) exists from LrC 13.3; 13.0.1 ignores it and needs the Update click.
            photo:applyDevelopPreset(preset, _PLUGIN, true)
        end)
        return {ok = true}
    end
    -- Ctrl+Alt+U (Update AI Settings) sent by a fixed script beside the plugin, with Lightroom's privileges.
    function commands.ai_update()
        local paths = import 'LrPathUtils'
        local script = paths.child(_PLUGIN.path, 'UpdateAI.ps1')
        local code = tasks.execute('powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass '
            .. '-WindowStyle Hidden -File "' .. script .. '"')
        return {sent = code == 0, code = code}
    end
end
