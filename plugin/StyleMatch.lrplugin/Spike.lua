local app = import 'LrApplication'
local view = import 'LrApplicationView'
local controller = import 'LrDevelopController'
local tasks = import 'LrTasks'
local date = import 'LrDate'
local paths = import 'LrPathUtils'
local files = import 'LrFileUtils'
local exportSession = import 'LrExportSession'
local uuid = import 'LrUUID'

local spike = {
    reads = {
        ping = true, version = true, dump_settings = true, get_selected_photo = true,
        find_by_uuid = true, masks_read = true, masks_list = true, get_range = true, get_value = true,
        export_preview = true, switch_module = true,
    },
}

local function selected()
    local catalog = app.activeCatalog()
    local photo = catalog:getTargetPhoto()
    assert(photo and #catalog:getTargetPhotos() == 1, 'Select exactly one photo')
    return catalog, photo
end

local function develop()
    local _, photo = selected()
    view.switchToModule('develop')
    for _ = 1, 100 do
        if app.activeCatalog():getTargetPhoto() == photo and view.getCurrentModuleName() == 'develop' then
            tasks.sleep(0.5)
            return
        end
        tasks.sleep(0.1)
    end
    error('Develop did not become ready')
end

local function equal(left, right)
    if type(left) ~= type(right) then
        return false
    end
    if type(left) ~= 'table' then
        return left == right
    end
    for key, value in pairs(left) do
        if not equal(value, right[key]) then
            return false
        end
    end
    for key in pairs(right) do
        if left[key] == nil then
            return false
        end
    end
    return true
end

-- Lightroom rejects tables carrying a metatable ("Assertion failed: packed"); Json.decode marks arrays with one.
local function plain(value)
    if type(value) ~= 'table' then
        return value
    end
    local copy = {}
    for key, item in pairs(value) do
        copy[key] = plain(item)
    end
    return copy
end

local function apply(settings, observeRounding, observeKey)
    local catalog, photo = selected()
    local start = date.currentTime()
    local previous = photo:getDevelopSettings()
    catalog:withWriteAccessDo('Style Match spike', function()
        photo:applyDevelopSettings(plain(settings), 'Style Match spike')
    end, { timeout = 5 })
    local actual, matched, changed
    local polls = observeRounding and 10 or 80
    for _ = 1, polls do
        actual = photo:getDevelopSettings()
        matched = true
        for key, value in pairs(settings) do
            if not equal(actual[key], value) then
                matched = false
                break
            end
        end
        changed = false
        if observeKey then
            changed = not equal(actual[observeKey], previous[observeKey])
        else
            for key in pairs(settings) do
                if not equal(actual[key], previous[key]) then
                    changed = true
                end
            end
        end
        if matched or (observeRounding and changed) then
            break
        end
        tasks.sleep(0.1)
    end
    return { settings = actual, matched = matched, changed = changed,
        ms = (date.currentTime() - start) * 1000 }
end

local function masks()
    develop()
    assert(controller.getAllMasks, 'getAllMasks unavailable')
    local _, photo = selected()
    local expected = #(photo:getDevelopSettings().MaskGroupBasedCorrections or {})
    local result = {}
    for _ = 1, 100 do
        result = controller.getAllMasks() or {}
        if #result > 0 or expected == 0 then
            break
        end
        tasks.sleep(0.1)
    end
    return result, expected
end

local function makeSession(photo, directory, size, name)
    return exportSession {
        photosToExport = { photo },
        exportSettings = {
            LR_format = 'JPEG',
            LR_jpeg_quality = 0.85,
            LR_export_colorSpace = 'sRGB',
            LR_size_doConstrain = true,
            LR_size_resizeType = 'longEdge',
            LR_size_maxWidth = size,
            LR_size_maxHeight = size,
            LR_size_units = 'pixels',
            LR_size_doNotEnlarge = true,
            LR_outputSharpeningOn = false,
            LR_minimizeEmbeddedMetadata = true,
            LR_useWatermark = false,
            LR_includeVideoFiles = false,
            LR_export_destinationType = 'specificFolder',
            LR_export_destinationPathPrefix = directory,
            LR_export_useSubfolder = false,
            LR_renamingTokensOn = true,
            LR_tokens = '{{custom_token}}',
            LR_tokenCustomString = name,
            LR_collisionHandling = 'overwrite',
            LR_export_postProcessing = 'doNothing',
        },
    }
end

local function render(session)
    local path
    for _, rendition in session:renditions() do
        local ok, result = rendition:waitForRender()
        assert(ok, tostring(result))
        path = result
    end
    assert(path, 'No rendition')
    return path
end

local handlers = {}
local cachedSession
local cachedPhoto
local cachedSize

handlers.ping = function(args)
    return { catalog_path = app.activeCatalog():getPath(), version = app.versionTable(), echo = args.echo }
end

handlers.version = handlers.ping

handlers.get_selected_photo = function()
    local _, photo = selected()
    local ok, orientation = pcall(function()
        return photo:getRawMetadata('orientation')
    end)
    if not ok then
        orientation = nil
    end
    return { uuid = photo:getRawMetadata('uuid'), path = photo:getRawMetadata('path'),
        orientation = orientation }
end

handlers.dump_settings = function()
    local _, photo = selected()
    return photo:getDevelopSettings()
end

handlers.apply_settings = function(args)
    return apply(assert(args.settings, 'settings required'), args.observe_rounding, args.observe_key)
end

handlers.find_by_uuid = function(args)
    local catalog = app.activeCatalog()
    assert(catalog.findPhotoByUuid, 'findPhotoByUuid unavailable')
    local photo = catalog:findPhotoByUuid(args.uuid)
    return { found = photo ~= nil, uuid = photo and photo:getRawMetadata('uuid') }
end

handlers.switch_module = function(args)
    view.switchToModule(args.module)
    return { module = view.getCurrentModuleName() }
end

handlers.get_range = function(args)
    assert(controller.getRange, 'getRange unavailable')
    local minimum, maximum = controller.getRange(args.key)
    return { min = minimum, max = maximum }
end

handlers.get_value = function(args)
    assert(controller.getValue, 'getValue unavailable')
    return { value = controller.getValue(args.key) }
end

handlers.export_preview = function(args)
    local _, photo = selected()
    local directory = args.directory or paths.child(paths.getStandardFilePath('temp'), 'lr-style-mcp')
    files.createAllDirectories(directory)
    local start = date.currentTime()
    local size = args.size or 512
    if not args.reuse or cachedPhoto ~= photo or cachedSize ~= size or not cachedSession then
        cachedSession = makeSession(photo, directory, size, uuid.generateUUID())
        cachedPhoto = photo
        cachedSize = size
    end
    local session = cachedSession
    local path = render(session)
    return { path = path, ms = (date.currentTime() - start) * 1000 }
end

handlers.snapshot_create = function(args)
    local catalog, photo = selected()
    local name = args.name or ('Spike ' .. uuid.generateUUID())
    catalog:withWriteAccessDo('Spike snapshot', function()
        assert(photo:createDevelopSnapshot(name, false), 'snapshot creation failed')
    end, { timeout = 5 })
    for _, snapshot in ipairs(photo:getDevelopSnapshots() or {}) do
        if snapshot.name == name then
            return { snapshot_id = tostring(snapshot.snapshotID), name = name }
        end
    end
    error('snapshot not found after creation')
end

handlers.snapshot_apply = function(args)
    local catalog, photo = selected()
    local snapshotId
    for _, snapshot in ipairs(photo:getDevelopSnapshots() or {}) do
        if tostring(snapshot.snapshotID) == tostring(args.snapshot_id) then
            snapshotId = snapshot.snapshotID
        end
    end
    assert(snapshotId, 'snapshot not found')
    catalog:withWriteAccessDo('Restore spike snapshot', function()
        photo:applyDevelopSnapshot(snapshotId)
    end, { timeout = 5 })
    return { snapshot_id = tostring(snapshotId) }
end

handlers.mask_create_ai = function(args)
    local before, expected = masks()
    local start = date.currentTime()
    assert(controller.createNewMask, 'createNewMask unavailable')
    controller.selectTool('masking')
    controller.createNewMask(args.kind or 'aiSelection', args.subtype)
    local known = {}
    for _, mask in pairs(before) do
        if mask.ID then
            known[tostring(mask.ID)] = true
        end
    end
    local after, added
    local stable = 0
    local stableId
    for _ = 1, 300 do
        after = controller.getAllMasks() or {}
        for _, mask in pairs(after) do
            if mask.ID and not known[tostring(mask.ID)] then
                added = mask
                break
            end
        end
        if added and type(added.Tools) == 'table' and #added.Tools > 0 then
            if tostring(added.ID) == stableId then
                stable = stable + 1
            else
                stableId = tostring(added.ID)
                stable = 1
            end
            if stable >= 3 then
                break
            end
        else
            stable = 0
            stableId = nil
        end
        added = nil
        tasks.sleep(0.1)
    end
    return { before = before, after = after, added = added, stored_count = expected,
        mask_count = #before, ms = (date.currentTime() - start) * 1000 }
end

handlers.mask_set_local = function(args)
    develop()
    controller.selectTool('masking')
    controller.selectMask(args.id)
    for key, value in pairs(args.values) do
        controller.setValue(key, value)
    end
    return { masks = controller.getAllMasks() }
end

handlers.masks_read = function()
    local _, photo = selected()
    return { corrections = photo:getDevelopSettings().MaskGroupBasedCorrections }
end

handlers.masks_list = function()
    local list, expected = masks()
    return { masks = list, mask_count = #list, stored_count = expected }
end

handlers.masks_write_raw = function(args)
    local _, photo = selected()
    local corrections = args.direct and photo:getDevelopSettings().MaskGroupBasedCorrections
    corrections = corrections or assert(args.corrections)
    return apply({ MaskGroupBasedCorrections = corrections })
end

handlers.controller_values = function(args)
    develop()
    if args.group then
        controller.setTrackingDelay(10)
        controller.setMultipleAdjustmentThreshold(10)
    end
    local ok, err = tasks.pcall(function()
        for key, value in pairs(args.values) do
            if args.delta then
                local current = assert(controller.getValue(key), 'Cannot read ' .. key)
                local minimum, maximum = controller.getRange(key)
                local nextValue = current + value
                if maximum and nextValue > maximum then
                    nextValue = current - value
                end
                assert(not minimum or nextValue >= minimum, 'Cannot adjust ' .. key)
                value = nextValue
            end
            controller.setValue(key, value)
        end
        if args.group then
            controller.stopTracking()
        end
    end)
    if args.group then
        controller.setTrackingDelay(2)
        controller.setMultipleAdjustmentThreshold(0.5)
    end
    assert(ok, err)
    return { manual = 'Count History steps' }
end

function spike.handle(name, args)
    assert(handlers[name], 'unknown command: ' .. tostring(name))
    return handlers[name](args)
end

return spike
