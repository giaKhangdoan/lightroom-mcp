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
        if args.kind ~= 'subject' and args.kind ~= 'sky' and args.kind ~= 'background' then
            h.fail('UNSUPPORTED', 'Unsupported AI mask kind')
        end
        selected(args, allowed)
        available('getAllMasks', 'createNewMask', 'selectMask', 'selectTool')
        local before = {}
        for _, mask in ipairs(controller.getAllMasks() or {}) do before[mask.ID] = true end
        controller.selectTool('masking')
        controller.createNewMask('aiSelection', args.kind)
        local start = date.currentTime()
        repeat
            for _, mask in ipairs(controller.getAllMasks() or {}) do
                if mask.ID and not before[mask.ID] then return {mask_id = mask.ID, name = mask.Name} end
            end
            tasks.sleep(0.25)
        until date.currentTime() - start >= 10
        h.fail('NO_DETECTION', 'No mask detected', 'B?m OK trong Lightroom n?u c? h?p tho?i.')
    end
    function commands.mask_set(args, allowed)
        local limits = {local_Exposure = 4, local_Contrast = 100, local_Highlights = 100,
            local_Shadows = 100, local_Temperature = 100, local_Tint = 100,
            local_Saturation = 100, local_Clarity = 100, local_Dehaze = 100}
        if type(args.params) ~= 'table' then h.fail('INVALID_ARGUMENT') end
        for key, value in pairs(args.params) do
            if not limits[key] or type(value) ~= 'number' or value ~= value
                or math.abs(value) > limits[key] then h.fail('INVALID_ARGUMENT') end
        end
        selected(args, allowed)
        available('getAllMasks', 'selectTool', 'selectMask', 'setValue', 'getValue')
        if not hasMask(args.mask_id) then h.fail('MASK_NOT_FOUND') end
        controller.selectTool('masking')
        controller.selectMask(args.mask_id)
        local values, changed = {}, false
        local function differs(key, actual, value)
            local step = key == 'local_Exposure' and 0.01 or 1
            return type(actual) ~= 'number' or actual ~= actual or math.abs(actual - value) > step / 2 + 1e-9
        end
        for key, value in pairs(args.params) do
            changed = changed or differs(key, controller.getValue(key), value)
            controller.setValue(key, value)
        end
        for key, value in pairs(args.params) do
            values[key] = controller.getValue(key)
            if differs(key, values[key], value) then h.fail('READBACK_FAILED', key) end
        end
        -- changed tells the server whether to wait for LR's delayed commit into develop settings
        return {values = values, changed = changed}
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
    function commands.masks_write(args, allowed)
        local catalog, photo = h.findPhoto(args.photo_id, true)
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
            h.write(catalog, photo, true, allowed, 'Style Match masks', function()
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
                problem = mismatch(actual[i], value, args.append and i == #wanted, '[' .. i .. ']')
            end
            if not problem then return {ok = true} end
            tasks.sleep(0.1)
        until date.currentTime() - start >= 3
        rollback()
        h.fail('GRADIENT_WRITE_FAILED', 'Mask readback did not match (' .. problem .. '); rollback verified')
    end
end
