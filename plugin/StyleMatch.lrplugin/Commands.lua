local app = import 'LrApplication'
local view = import 'LrApplicationView'
local controller = import 'LrDevelopController'
local tasks = import 'LrTasks'
local date = import 'LrDate'
local paths = import 'LrPathUtils'
local files = import 'LrFileUtils'
local exportSession = import 'LrExportSession'
local uuid = import 'LrUUID'
local json = require 'Json'

local commands = {}
local keyFile = assert(io.open(paths.child(_PLUGIN.path, 'keys.json'), 'rb'))
local keyTable = json.decode(keyFile:read('*a'))
keyFile:close()

local function fail(code, message, hint)
    error({ code = code, message = message or code, hint = hint }, 0)
end

-- Lightroom rejects decoded arrays with Json's metatable.
local function plain(value)
    if type(value) ~= 'table' then return value end
    local copy = {}
    for key, item in pairs(value) do copy[key] = plain(item) end
    return copy
end

local function matches(actual, expected, tolerance)
    if type(actual) ~= type(expected) then return false end
    if type(expected) == 'number' then
        return math.abs(actual - expected) <= tolerance + 1e-9
    end
    if type(expected) ~= 'table' then return actual == expected end
    for key, value in pairs(expected) do
        if not matches(actual[key], value, tolerance) then return false end
    end
    for key in pairs(actual) do if expected[key] == nil then return false end end
    return true
end

local function normalise(value, spec)
    if type(value) == 'table' then
        local result = {}
        for i, item in ipairs(value) do result[i] = normalise(item, spec) end
        return result
    end
    assert(type(value) == 'number' and value == value and math.abs(value) ~= math.huge,
        'setting must be a finite number')
    local rounded = math.floor(value / spec.step + 0.5) * spec.step
    return math.max(spec.min, math.min(spec.max, rounded))
end

local function familyAllowed(spec, isRaw)
    return spec.format == 'both' or (isRaw and spec.format == 'raw')
        or (not isRaw and spec.format == 'jpeg')
end

local function findPhoto(id, requireTarget)
    local catalog = app.activeCatalog()
    local photo = id and catalog:findPhotoByUuid(id)
    if not photo then fail('PHOTO_NOT_FOUND') end
    if requireTarget then
        local target = catalog:getTargetPhoto()
        if not target or target:getRawMetadata('uuid') ~= id then fail('TARGET_CHANGED') end
    end
    return catalog, photo
end

local function raw(photo)
    local format = photo:getRawMetadata('fileFormat')
    -- Linear/processed DNGs (embedded profile) expose only IncrementalTemperature/Tint, like JPEGs.
    return (format == 'RAW' or format == 'DNG')
        and (photo:getDevelopSettings() or {}).IncrementalTemperature == nil
end

local function write(catalog, photo, checkTarget, allowed, name, fn)
    local gateError
    local ok, result = tasks.pcall(function()
        return catalog:withWriteAccessDo(name, function()
            if not allowed() then gateError = 'CATALOG_NOT_ALLOWED'; return end
            if checkTarget then
                local target = catalog:getTargetPhoto()
                if not target or target:getRawMetadata('uuid') ~= photo:getRawMetadata('uuid') then
                    gateError = 'TARGET_CHANGED'
                    return
                end
            end
            gateError = fn()
        end, { timeout = 5 })
    end)
    if not ok or result == 'aborted' then fail('WRITE_TIMEOUT', tostring(result)) end
    if gateError then fail(gateError) end
end

function commands.ping(_, allowed)
    return { lr_version = app.versionTable(), plugin_version = '0.5.13',
        has_mask_api = type(controller.getAllMasks) == 'function'
            and type(controller.createNewMask) == 'function',
        catalog_path = app.activeCatalog():getPath(), catalog_allowed = allowed(), keys = keyTable }
end

function commands.get_selected_photo()
    local catalog = app.activeCatalog()
    local photo = catalog:getTargetPhoto()
    if not photo then fail('NO_PHOTO') end
    if #catalog:getTargetPhotos() ~= 1 then fail('MULTIPLE_PHOTOS') end
    local settings = photo:getDevelopSettings()
    local sourcePath = photo:getRawMetadata('path')
    local missing = sourcePath and not files.exists(sourcePath) or false
    local ok, smart = pcall(function() return photo:getRawMetadata('hasSmartPreview') end)
    if not ok or smart ~= true then
        local infoOk, info = pcall(function() return photo:getRawMetadata('smartPreviewInfo') end)
        if infoOk and type(info) == 'table' then smart = true
        elseif not ok or type(smart) ~= 'boolean' then smart = json.null end
    end
    return { path = sourcePath, photo_id = photo:getRawMetadata('uuid'),
        file_name = photo:getFormattedMetadata('fileName'),
        is_raw = raw(photo), process_version = settings.ProcessVersion,
        crop = { left = settings.CropLeft, top = settings.CropTop, right = settings.CropRight,
            bottom = settings.CropBottom, angle = settings.CropAngle },
        orientation = settings.orientation, source_missing = missing, has_smart_preview = smart }
end

function commands.get_settings(args)
    local _, photo = findPhoto(args.photo_id, false)
    return photo:getDevelopSettings()
end

function commands.set_settings(args, allowed)
    local finalize = args.finalize == true
    local catalog, photo = findPhoto(args.photo_id, not finalize)
    assert(type(args.settings) == 'table', 'settings must be an object')
    local values, failed, clamped, applied = {}, json.array(), json.array(), json.array()
    local isRaw = raw(photo)
    for key, value in pairs(args.settings) do
        local spec = keyTable.keys[key]
        if not spec then
            failed[#failed + 1] = { key = key, reason = 'UNKNOWN_KEY' }
        elseif not familyAllowed(spec, isRaw) then
            failed[#failed + 1] = { key = key, reason = 'WRONG_KEY_FAMILY' }
        else
            local ok, result = false, nil
            if spec.type == 'array' and type(value) == 'table' then
                local count = 0
                for k, item in pairs(value) do
                    if type(k) ~= 'number' or k < 1 or k % 1 ~= 0 or type(item) ~= 'number' then
                        count = -1
                        break
                    end
                    count = count + 1
                end
                if count >= 4 and count % 2 == 0 and count == #value then
                    ok, result = pcall(normalise, value, spec)
                    if ok then
                        for i = 3, #result, 2 do
                            if result[i] <= result[i - 2] then ok = false; break end
                        end
                    end
                end
            elseif spec.type ~= 'array' and type(value) == 'number' then
                ok, result = pcall(normalise, value, spec)
            end
            if not ok then
                failed[#failed + 1] = { key = key, reason = 'INVALID_VALUE' }
            else
                values[key] = result
                if type(value) == 'number' and (value < spec.min or value > spec.max) then
                    clamped[#clamped + 1] = { key = key, from = value, to = result }
                elseif type(value) == 'table' then
                    for _, item in ipairs(value) do
                        if item < spec.min or item > spec.max then
                            clamped[#clamped + 1] = { key = key, from = value, to = result }
                            break
                        end
                    end
                end
            end
        end
    end
    if next(values) then
        local writeValues = plain(values)
        -- Lightroom ignores WB edits while WhiteBalance is 'As Shot', for RAW and non-raw alike.
        if values.Temperature ~= nil or values.Tint ~= nil
            or values.IncrementalTemperature ~= nil or values.IncrementalTint ~= nil then
            writeValues.WhiteBalance = 'Custom'
        end
        for key in pairs(values) do
            if keyTable.keys[key].type == 'array' then writeValues.ToneCurveName2012 = 'Custom' end
        end
        write(catalog, photo, not finalize, allowed, args.history_name or 'Style Match', function()
            photo:applyDevelopSettings(writeValues, args.history_name or 'Style Match')
        end)
    end
    local actual, pending
    local function readbackMatches(key, value)
        if not matches(actual[key], value, keyTable.keys[key].step / 2) then return false end
        local wbKey = key == 'Temperature' or key == 'Tint'
            or key == 'IncrementalTemperature' or key == 'IncrementalTint'
        if wbKey and actual.WhiteBalance ~= 'Custom' then
            return false
        end
        -- Lightroom renames an identity curve to 'Linear', so only other curves need 'Custom'.
        local identity = type(value) == 'table' and #value == 4
            and value[1] == 0 and value[2] == 0 and value[3] == 255 and value[4] == 255
        return keyTable.keys[key].type ~= 'array' or identity or actual.ToneCurveName2012 == 'Custom'
    end
    local start = date.currentTime()
    repeat
        actual = photo:getDevelopSettings()
        pending = false
        for key, value in pairs(values) do
            if not readbackMatches(key, value) then pending = true end
        end
        if pending then tasks.sleep(0.1) end
    until not pending or date.currentTime() - start >= 3
    for key, value in pairs(values) do
        if readbackMatches(key, value) then
            applied[#applied + 1] = key
        else
            failed[#failed + 1] = { key = key, reason = 'READBACK_TIMEOUT' }
        end
    end
    return { applied = applied, failed = failed, clamped = clamped, readback = actual }
end

function commands.render_preview(args)
    local _, photo = findPhoto(args.photo_id, true)
    assert(type(args.out_dir) == 'string' and type(args.long_edge) == 'number', 'invalid export arguments')
    files.createAllDirectories(args.out_dir)
    local start = date.currentTime()
    local session = exportSession { photosToExport = { photo }, exportSettings = {
        LR_format = 'JPEG', LR_jpeg_quality = 0.85, LR_export_colorSpace = 'sRGB',
        LR_size_doConstrain = true, LR_size_resizeType = 'longEdge', LR_size_maxWidth = args.long_edge,
        LR_size_maxHeight = args.long_edge, LR_size_units = 'pixels', LR_size_doNotEnlarge = true,
        LR_outputSharpeningOn = false, LR_minimizeEmbeddedMetadata = true, LR_useWatermark = false,
        LR_includeVideoFiles = false, LR_export_destinationType = 'specificFolder',
        LR_export_destinationPathPrefix = args.out_dir, LR_export_useSubfolder = false,
        LR_renamingTokensOn = true, LR_tokens = '{{custom_token}}',
        LR_tokenCustomString = uuid.generateUUID(),
        LR_collisionHandling = 'overwrite', LR_export_postProcessing = 'doNothing',
    } }
    for _, rendition in session:renditions() do
        local ok, result = rendition:waitForRender()
        if not ok then
            if tostring(result):lower():find('could not be found', 1, true) then
                fail('SOURCE_MISSING', tostring(result), 'Reconnect the original or create a Smart Preview.')
            end
            fail('EXPORT_FAILED', tostring(result))
        end
        return { path = result, ms = (date.currentTime() - start) * 1000 }
    end
    fail('EXPORT_FAILED', 'No rendition returned')
end

function commands.snapshot_create(args, allowed)
    local catalog, photo = findPhoto(args.photo_id, true)
    local name = (args.name or 'Style Match') .. ' ' .. os.date('%Y%m%d-%H%M%S') .. ' ' .. uuid.generateUUID()
    write(catalog, photo, true, allowed, 'Style Match snapshot', function()
        if not photo:createDevelopSnapshot(name, false) then return 'SNAPSHOT_FAILED' end
    end)
    for _, snapshot in ipairs(photo:getDevelopSnapshots() or {}) do
        if snapshot.name == name then return { snapshot_id = tostring(snapshot.snapshotID) } end
    end
    fail('SNAPSHOT_FAILED')
end

function commands.snapshot_restore(args, allowed)
    local catalog, photo = findPhoto(args.photo_id, true)
    if view.getCurrentModuleName() ~= 'develop' then
        fail('NEEDS_DEVELOP', 'Develop is required', 'B\225\186\165m D trong Lightroom.')
    end
    local id
    for _, snapshot in ipairs(photo:getDevelopSnapshots() or {}) do
        if tostring(snapshot.snapshotID) == tostring(args.snapshot_id) then id = snapshot.snapshotID end
    end
    if not id then fail('SNAPSHOT_NOT_FOUND') end
    local before = plain(photo:getDevelopSettings())
    write(catalog, photo, true, allowed, 'Style Match restore', function() photo:applyDevelopSnapshot(id) end)
    local last, current, changed, stable = nil, nil, false, 0
    for _ = 1, 30 do
        tasks.sleep(0.1)
        current = photo:getDevelopSettings()
        if not matches(current, before, 0) then changed = true end
        if last and matches(current, last, 0) then stable = stable + 1 else stable = 0 end
        if changed and stable >= 5 then return { readback = current } end
        last = plain(current)
    end
    if stable < 5 then fail('READBACK_TIMEOUT') end
    return { readback = current }
end

-- photoChanged: the selection just moved to another photo; Develop needs time to load it before AI masks.
function commands.ensureDevelop(photo, photoChanged)
    local settle = photoChanged or view.getCurrentModuleName() ~= 'develop'
    if settle then view.switchToModule('develop') end
    for _ = 1, 50 do
        if view.getCurrentModuleName() == 'develop' and app.activeCatalog():getTargetPhoto() == photo then
            if settle then tasks.sleep(0.5) end
            return true
        end
        settle = true
        tasks.sleep(0.1)
    end
    fail('NEEDS_DEVELOP', 'Develop is not ready', 'B\225\186\165m D trong Lightroom.')
end

commands.helpers = { plain = plain, matches = matches, normalise = normalise, familyAllowed = familyAllowed,
    findPhoto = findPhoto, write = write, fail = fail }
require('Masks')(commands, commands.helpers)
require('Refs')(commands, commands.helpers)
return commands
