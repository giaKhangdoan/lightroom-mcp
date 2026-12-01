local app = import 'LrApplication'
local view = import 'LrApplicationView'
local tasks = import 'LrTasks'
local date = import 'LrDate'
local json = require 'Json'

return function(commands, h)
    local saved
    local collectionName = 'Style Match – references'
    local function id(photo)
        return photo and photo:getRawMetadata('uuid') or nil
    end
    local function selectionLog(stage, detail)
        -- Diagnostics must survive SDK yields and must not interfere with selection recovery.
        tasks.pcall(function()
            local logger = import 'LrLogger'
            logger = logger('StyleMatch')
            logger:enable('logfile')
            logger:info('SELECTION_FAILED stage=' .. stage .. ' detail=' .. tostring(detail or ''))
        end)
    end
    local function selectionFailure(stage, message)
        selectionLog(stage)
        h.fail('SELECTION_FAILED', message)
    end
    local function collection(catalog)
        for _, item in ipairs(catalog:getChildCollections() or {}) do
            if item:getName() == collectionName then return item end
        end
    end
    function commands.ref_import(args, allowed)
        if type(args.path) ~= 'string' or type(args.refs_dir) ~= 'string' then h.fail('INVALID_ARGUMENT') end
        local path = args.path:gsub('\\', '/'):lower()
        local root = args.refs_dir:gsub('\\', '/'):lower():gsub('/+$', '')
        local name = path:match('([^/]+)$') or ''
        if root == '' or path:sub(1, #root + 1) ~= root .. '/' or path:find('/%.%./')
            or #name ~= 44 or not name:match('^%x+%.jpg$') then h.fail('INVALID_ARGUMENT') end
        if not allowed() then h.fail('CATALOG_NOT_ALLOWED') end
        local catalog, start = app.activeCatalog(), date.currentTime()
        local sources, target, targets = catalog:getActiveSources(), catalog:getTargetPhoto(), catalog:getTargetPhotos()
        local module = view.getCurrentModuleName()
        local before = commands.selection_state()
        local photo, group = catalog:findPhotoByPath(args.path), collection(catalog)
        local reused, created = photo ~= nil, group == nil
        local importError
        local writeOk, writeErr = tasks.pcall(h.write, catalog, nil, false, allowed, 'Style Match reference', function()
            photo = photo or catalog:findPhotoByPath(args.path)
            group = group or collection(catalog)
            if not photo then
                local ok, added = tasks.pcall(function() return catalog:addPhoto(args.path) end)
                if not ok then importError = tostring(added); return end
                photo = added
            end
            if not photo then return 'REF_IMPORT_FAILED' end
            group = group or catalog:createCollection(collectionName, nil, true)
            if not group then return 'REF_IMPORT_FAILED' end
            group:addPhotos({photo})
        end)
        local after = commands.selection_state()
        local changed = not h.matches(before, after, 0)
        if changed then
            local ok = tasks.pcall(function()
                if not allowed() then h.fail('CATALOG_NOT_ALLOWED') end
                catalog:setActiveSources(sources)
                local restoreStart = date.currentTime()
                repeat
                    if target then catalog:setSelectedPhotos(target, targets) end
                    if id(catalog:getTargetPhoto()) == id(target) then break end
                    tasks.sleep(0.1)
                until date.currentTime() - restoreStart >= 3
                if module ~= view.getCurrentModuleName() then view.switchToModule(module) end
            end)
            if not ok or not h.matches(commands.selection_state(), before, 0) then
                selectionFailure('ref_import.restore')
            end
        end
        if not writeOk then error(writeErr, 0) end
        if importError then h.fail('REF_IMPORT_FAILED', importError) end
        return {photo_id = id(photo), reused = reused, collection_created = created,
            selection_changed = changed, selection_before = before, selection_after_import = after,
            selection_restored = id(catalog:getTargetPhoto()) == id(target),
            ms = (date.currentTime() - start) * 1000}
    end
    function commands.selection_state()
        local catalog = app.activeCatalog()
        local sources, photos = json.array(), json.array()
        for _, source in ipairs(catalog:getActiveSources() or {}) do
            local ok, name = pcall(function() return source:getName() end)
            sources[#sources + 1] = ok and name or tostring(source)
        end
        for _, photo in ipairs(catalog:getTargetPhotos() or {}) do photos[#photos + 1] = id(photo) end
        return {photo_id = id(catalog:getTargetPhoto()) or json.null, photos = photos,
            sources = sources, module = view.getCurrentModuleName()}
    end
    function commands.selection_restore(_, allowed)
        local start, catalog = date.currentTime(), app.activeCatalog()
        if not allowed() then h.fail('CATALOG_NOT_ALLOWED') end
        if not saved or saved.catalog:getPath() ~= catalog:getPath() then
            return {restored = false, ms = 0, reason = 'no saved selection'}
        end
        local old = saved
        local ok, err = tasks.pcall(function()
            catalog:setActiveSources(old.sources)
            if old.photo then
                repeat
                    catalog:setSelectedPhotos(old.photo, old.photos)
                    if id(catalog:getTargetPhoto()) == id(old.photo) then break end
                    tasks.sleep(0.1)
                until date.currentTime() - start >= 3
            end
            if old.module then view.switchToModule(old.module) end
        end)
        local restored = ok and id(catalog:getTargetPhoto()) == id(old.photo)
        if restored then saved = nil end
        return {restored = restored, ms = (date.currentTime() - start) * 1000,
            reason = not ok and tostring(err) or nil}
    end
    function commands.select_photo(args, allowed)
        if not allowed() then h.fail('CATALOG_NOT_ALLOWED') end
        if saved then h.fail('SELECTION_PENDING') end
        local catalog, photo = h.findPhoto(args.photo_id, false)
        if not catalog:getTargetPhoto() then selectionFailure('select_photo.no_target') end
        if not catalog:getTargetPhoto() then selectionFailure('select_photo.no_target_recheck') end
        local group = collection(catalog)
        if not group then h.fail('REF_COLLECTION_MISSING') end
        local found = false
        for _, member in ipairs(group:getPhotos() or {}) do
            if id(member) == args.photo_id then found = true; break end
        end
        if not found then h.fail('PHOTO_NOT_FOUND') end
        local start, attempts = date.currentTime(), 0
        saved = {catalog = catalog, sources = catalog:getActiveSources(), photo = catalog:getTargetPhoto(),
            photos = catalog:getTargetPhotos(), module = view.getCurrentModuleName()}
        local ok, err = tasks.pcall(function()
            catalog:setActiveSources({group})
            repeat
                if not allowed() then h.fail('CATALOG_NOT_ALLOWED') end
                attempts = attempts + 1
                catalog:setSelectedPhotos(photo, {})
                if id(catalog:getTargetPhoto()) == args.photo_id then
                    -- A source change can briefly report the requested target before reverting it.
                    tasks.sleep(0.1)
                    if not allowed() then h.fail('CATALOG_NOT_ALLOWED') end
                    if id(catalog:getTargetPhoto()) == args.photo_id then
                        commands.ensureDevelop(photo, true)
                        if id(catalog:getTargetPhoto()) == args.photo_id then return end
                    end
                end
                tasks.sleep(0.1)
            until date.currentTime() - start >= 5
            selectionLog('select_photo.timeout', 'attempts=' .. tostring(attempts))
            h.fail('SELECTION_FAILED')
        end)
        if not ok then
            selectionLog('select_photo.error', 'type=' .. type(err) .. ' attempts=' .. tostring(attempts))
            local restoreOk, restore = tasks.pcall(commands.selection_restore, {}, allowed)
            selectionLog('select_photo.restore', 'restored='
                .. tostring(restoreOk and restore.restored or false))
            return {selected = false, error = tostring(type(err) == 'table' and err.code or err),
                restored = restoreOk and restore.restored or false, ms = (date.currentTime() - start) * 1000}
        end
        return {selected = true, ms = (date.currentTime() - start) * 1000}
    end
    local function stable(photo, before, maskId, exposure)
        local start, last = date.currentTime(), nil
        repeat
            local current = h.plain(photo:getDevelopSettings())
            local expected = false
            for _, mask in ipairs(current.MaskGroupBasedCorrections or {}) do
                if mask.CorrectionID == maskId then
                    expected = math.abs((mask.LocalExposure2012 or 0) - exposure / 4) < 0.0001
                end
            end
            if expected and last and h.matches(current, last, 0) and not h.matches(current, before, 0) then
                return current, (date.currentTime() - start) * 1000
            end
            last = current
            tasks.sleep(0.1)
        until date.currentTime() - start >= 8
        h.fail('READBACK_TIMEOUT')
    end
    function commands.region_render(args, allowed)
        local regions = args.regions or {'subject'}
        if type(regions) ~= 'table' or #regions == 0 or type(args.out_dir) ~= 'string'
            or type(args.user_photo_id) ~= 'string' or type(args.refs_dir) ~= 'string' then
            h.fail('INVALID_ARGUMENT')
        end
        local seen = {}
        for _, kind in ipairs(regions) do
            if (kind ~= 'subject' and kind ~= 'sky') or seen[kind] then h.fail('INVALID_ARGUMENT') end
            seen[kind] = true
        end
        local catalog, user = h.findPhoto(args.user_photo_id, true)
        local path = (user:getRawMetadata('path') or ''):gsub('\\', '/'):lower()
        local root = args.refs_dir:gsub('\\', '/'):lower():gsub('/+$', '')
        if root == '' then h.fail('INVALID_ARGUMENT') end
        if path:sub(1, #root + 1) == root .. '/' then h.fail('REFERENCE_PHOTO') end
        local group = collection(catalog)
        if group then
            for _, member in ipairs(group:getPhotos() or {}) do
                if id(member) == args.user_photo_id then h.fail('REFERENCE_PHOTO') end
            end
        end
        local reference = args.photo_id ~= args.user_photo_id
        local started, switched, entered = date.currentTime(), false, false
        local created, timings = json.array(), {}
        local result = {renders = {}, detected = {}, mask_ids = {}, timings_ms = timings, restored = true}
        local function timed(name, fn)
            local tick = date.currentTime()
            local value = fn()
            timings[name] = (date.currentTime() - tick) * 1000
            return value
        end
        local function injected(step)
            if args.fail_after == step then h.fail('INJECTED_FAILURE', step) end
        end
        local ok, err = tasks.pcall(function()
            if reference then
                local selected = timed('select', function() return commands.select_photo(args, allowed) end)
                if not selected.selected then
                    if not selected.restored then h.fail('SELECTION_RESTORE_FAILED') end
                    selectionFailure('region_render.select', selected.error)
                end
                switched, entered = true, true
                injected('select')
            else
                injected('select')
            end
            local _, photo = h.findPhoto(args.photo_id, true)
            entered = true
            if reference and #(photo:getDevelopSettings().MaskGroupBasedCorrections or {}) > 0 then
                local clearOk = tasks.pcall(function()
                    timed('preclear', function()
                        commands.masks_write({photo_id = args.photo_id, replace = {}}, allowed)
                    end)
                end)
                if not clearOk or #(photo:getDevelopSettings().MaskGroupBasedCorrections or {}) > 0 then
                    h.fail('REF_RESTORE_FAILED')
                end
            end
            local function render()
                return commands.render_preview({photo_id = args.photo_id, out_dir = args.out_dir,
                    long_edge = args.long_edge or 512}).path
            end
            result.renders.base = timed('base_render', render)
            for index, kind in ipairs(regions) do
                local function create()
                    return tasks.pcall(function()
                        return timed(kind .. '_create', function()
                            -- Real LR: the first AI subject analysis of a photo can take > 10 s; sky stays at 10 s.
                            return commands.mask_create({photo_id = args.photo_id, kind = kind,
                                timeout = kind == 'subject' and 25 or 10}, allowed)
                        end)
                    end)
                end
                local made, mask = create()
                -- Real LR: the first AI subject request after a restart/photo switch can time out; retry once.
                if not made and kind == 'subject' and type(mask) == 'table' and mask.code == 'NO_DETECTION' then
                    timings.subject_retry = 1
                    made, mask = create()
                end
                if not made and type(mask) == 'table' and mask.code == 'NO_DETECTION' then
                    result.detected[kind] = false
                elseif not made then error(mask, 0)
                else
                    local maskId = mask.mask_id
                    created[#created + 1] = maskId
                    result.mask_ids[kind], result.detected[kind] = maskId, true
                    injected('mask')
                    local function exposure(value)
                        local before = h.plain(photo:getDevelopSettings())
                        local set = commands.mask_set({photo_id = args.photo_id, mask_id = maskId,
                            params = {local_Exposure = value}}, allowed)
                        if set.changed then stable(photo, before, maskId, value) end
                    end
                    timed(kind .. '_dark_commit', function() exposure(-4) end)
                    result.renders[kind] = timed(kind .. '_render', render)
                    injected('render')
                    -- Earlier masks must be neutral for the next region's render.
                    if not reference or index < #regions then
                        timed(kind .. '_reset_commit', function() exposure(0) end)
                    end
                end
            end
        end)
        local cleanupOk, cleanupErr, observed, finalMasks = true, nil, #created == 0, nil
        if entered and (reference or #created > 0) and (reference or not ok or not args.keep_masks) then
            cleanupOk, cleanupErr = tasks.pcall(function()
                local _, photo = h.findPhoto(args.photo_id, true)
                observed = true
                local remove = {}
                for _, maskId in ipairs(created) do remove[maskId] = true end
                local function delete(maskId)
                    local deleted = tasks.pcall(commands.mask_delete,
                        {photo_id = args.photo_id, mask_id = maskId}, allowed)
                    if not deleted then
                        h.findPhoto(args.photo_id, true)
                        local remaining = {}
                        for _, mask in ipairs(photo:getDevelopSettings().MaskGroupBasedCorrections or {}) do
                            if mask.CorrectionID ~= maskId then remaining[#remaining + 1] = h.plain(mask) end
                        end
                        commands.masks_write({photo_id = args.photo_id, replace = remaining}, allowed, true)
                    end
                end
                timed('cleanup', function()
                    if reference then
                        commands.masks_write({photo_id = args.photo_id, replace = {}}, allowed, true)
                    else
                        for _, maskId in ipairs(created) do delete(maskId) end
                    end
                    local start, absentSince, retries = date.currentTime(), nil, {}
                    repeat
                        finalMasks = h.plain(photo:getDevelopSettings().MaskGroupBasedCorrections or {})
                        local unwanted = {}
                        for _, mask in ipairs(finalMasks) do
                            if reference or remove[mask.CorrectionID] then
                                unwanted[#unwanted + 1] = mask.CorrectionID
                            end
                        end
                        if #unwanted == 0 then
                            absentSince = absentSince or date.currentTime()
                            -- Only a failed run can have an unconfirmed controller commit that resurrects masks.
                            if date.currentTime() - absentSince >= (ok and 0 or 3) then return end
                        else
                            absentSince = nil
                            for _, maskId in ipairs(unwanted) do
                                local key = reference and 'reference' or maskId
                                if (retries[key] or 0) < (reference and 1 or 2) then
                                    delete(maskId)
                                    if not reference then retries[key] = (retries[key] or 0) + 1 end
                                end
                            end
                            if reference then retries.reference = 1 end
                        end
                        tasks.sleep(0.1)
                    until date.currentTime() - start >= 8
                    finalMasks = h.plain(photo:getDevelopSettings().MaskGroupBasedCorrections or {})
                    if reference then h.fail('REF_RESTORE_FAILED') end
                    local present = false
                    for _, mask in ipairs(finalMasks) do
                        if remove[mask.CorrectionID] then present = true end
                    end
                    if not present then observed = false end
                    h.fail('MASK_DELETE_FAILED')
                end)
            end)
        end
        local originalCode = type(err) == 'table' and err.code or nil
        if not cleanupOk then
            if reference then
                err = {code = 'REF_RESTORE_FAILED', message = tostring(cleanupErr)}
                ok = false
            elseif ok and type(cleanupErr) == 'table' then
                err = cleanupErr
            end
        end
        if switched then
            local restoreOk, restored = tasks.pcall(function()
                return timed('restore', function() return commands.selection_restore({}, allowed) end)
            end)
            result.restored = restoreOk and restored.restored and id(catalog:getTargetPhoto()) == args.user_photo_id
            if not result.restored then
                err = {code = 'SELECTION_RESTORE_FAILED', message = 'Selection restore failed',
                    hint = 'Chọn lại ảnh của bạn trong Lightroom'}
                err.restored = false
                err.cleanup_error = not cleanupOk and cleanupErr or nil
                err.cause = originalCode
                ok = false
            end
        end
        timings.total = (date.currentTime() - started) * 1000
        if not ok or not cleanupOk then
            if type(err) ~= 'table' then err = {code = 'INTERNAL_ERROR', message = tostring(err or cleanupErr)} end
            if not reference then
                local remaining, present = json.array(), {}
                local readOk, masks = observed and finalMasks ~= nil, finalMasks or {}
                if readOk then
                    for _, mask in ipairs(masks) do present[mask.CorrectionID] = true end
                end
                for _, maskId in ipairs(created) do
                    if not readOk or present[maskId] then remaining[#remaining + 1] = maskId end
                end
                err.created_mask_ids, err.remaining_mask_ids = created, remaining
            end
            error(err, 0)
        end
        return result
    end
    function commands.region_probe(args, allowed)
        if args.kind ~= 'subject' and args.kind ~= 'sky' then h.fail('INVALID_ARGUMENT') end
        local started, timings, maskId, switched, existing = date.currentTime(), {}, nil, false, nil
        local outcome = {kind = args.kind, restored = not args.reference, timings = timings}
        local ok, err = tasks.pcall(function()
            if args.reference then
                local selected = commands.select_photo(args, allowed)
                outcome.selection = selected
                timings.select_ms = selected.ms
                if not selected.selected then
                    outcome.restored = selected.restored
                    selectionFailure('region_probe.select', selected.error)
                end
                switched = true
            end
            local _, photo = h.findPhoto(args.photo_id, true)
            local original = h.plain(photo:getDevelopSettings())
            local masks = commands.mask_list(args, allowed).masks
            if args.reference and #masks > 0 then
                commands.masks_write({photo_id = args.photo_id, replace = {}}, allowed)
                masks = commands.mask_list(args, allowed).masks
                if #masks > 0 then h.fail('REFERENCE_MASKS_PRESENT') end
            end
            existing = {}
            for _, mask in ipairs(masks) do existing[mask.mask_id] = true end
            outcome.before = original
            local tick = date.currentTime()
            outcome.baseline = commands.render_preview({photo_id = args.photo_id, out_dir = args.out_dir,
                long_edge = 512})
            timings.baseline_ms = (date.currentTime() - tick) * 1000
            tick = date.currentTime()
            local createOk, created = tasks.pcall(commands.mask_create,
                {photo_id = args.photo_id, kind = args.kind}, allowed)
            timings.create_ms = (date.currentTime() - tick) * 1000
            if not createOk then error(created, 0) end
            maskId = created.mask_id
            outcome.mask_id = maskId
            outcome.mask_id = maskId
            local beforeSet = h.plain(photo:getDevelopSettings())
            tick = date.currentTime()
            commands.mask_set({photo_id = args.photo_id, mask_id = maskId,
                params = {local_Exposure = -4}}, allowed)
            timings.set_ms = (date.currentTime() - tick) * 1000
            local _, commit = stable(photo, beforeSet, maskId, -4)
            timings.commit_ms = commit
            tick = date.currentTime()
            outcome.dark = commands.render_preview({photo_id = args.photo_id, out_dir = args.out_dir,
                long_edge = 512})
            timings.dark_ms = (date.currentTime() - tick) * 1000
        end)
        if existing then
            local cleanupStart = date.currentTime()
            local cleanOk, cleanErr = tasks.pcall(function()
                local _, photo = h.findPhoto(args.photo_id, true)
                if maskId then
                    local resetOk, resetErr = tasks.pcall(function()
                        local tick = date.currentTime()
                        local before = h.plain(photo:getDevelopSettings())
                        local reset = commands.mask_set({photo_id = args.photo_id, mask_id = maskId,
                            params = {local_Exposure = 0}}, allowed)
                        if reset.changed then stable(photo, before, maskId, 0) end
                        timings.reset_ms = (date.currentTime() - tick) * 1000
                    end)
                    if not resetOk then
                        outcome.reset_error = tostring(type(resetErr) == 'table' and resetErr.code or resetErr)
                        tasks.sleep(3)
                    end
                end
                for _, mask in ipairs(commands.mask_list(args, allowed).masks) do
                    if not existing[mask.mask_id] then
                        local tick = date.currentTime()
                        local beforeDelete = h.plain(photo:getDevelopSettings())
                        commands.mask_delete({photo_id = args.photo_id, mask_id = mask.mask_id}, allowed)
                        local start, previous = date.currentTime(), nil
                        repeat
                            local current = h.plain(photo:getDevelopSettings())
                            local present = false
                            for _, entry in ipairs(current.MaskGroupBasedCorrections or {}) do
                                if entry.CorrectionID == mask.mask_id then present = true end
                            end
                            if date.currentTime() - start >= 3 and not present and previous
                                and h.matches(current, previous, 0)
                                and not h.matches(current, beforeDelete, 0) then break end
                            previous = current
                            tasks.sleep(0.1)
                        until date.currentTime() - start >= 8
                        for _, entry in ipairs(photo:getDevelopSettings().MaskGroupBasedCorrections or {}) do
                            if entry.CorrectionID == mask.mask_id then h.fail('MASK_DELETE_FAILED') end
                        end
                        timings.delete_ms = (date.currentTime() - tick) * 1000
                    end
                end
                outcome.after = h.plain(photo:getDevelopSettings())
                outcome.remaining_masks = commands.mask_list(args, allowed).masks
                if outcome.reset_error then error(outcome.reset_error) end
            end)
            if not cleanOk then
                tasks.sleep(3)
                cleanOk, cleanErr = tasks.pcall(commands.masks_write,
                    {photo_id = args.photo_id, replace = outcome.before.MaskGroupBasedCorrections or {}},
                    allowed, true)
                if cleanOk then
                    local _, photo = h.findPhoto(args.photo_id, false)
                    outcome.after = h.plain(photo:getDevelopSettings())
                end
            end
            if not cleanOk then
                tasks.sleep(3)
                cleanOk, cleanErr = tasks.pcall(commands.masks_write,
                    {photo_id = args.photo_id, replace = outcome.before.MaskGroupBasedCorrections or {}},
                    allowed, true)
                if cleanOk then
                    local _, photo = h.findPhoto(args.photo_id, false)
                    outcome.after = h.plain(photo:getDevelopSettings())
                end
            end
            outcome.cleaned = cleanOk
            timings.cleanup_ms = (date.currentTime() - cleanupStart) * 1000
            if not cleanOk then
                outcome.cleanup_error = tostring(type(cleanErr) == 'table' and cleanErr.code or cleanErr)
            end
        end
        if switched then
            local restoreOk, restore = tasks.pcall(commands.selection_restore, {}, allowed)
            outcome.restored = restoreOk and restore.restored or false
            outcome.restore = restoreOk and restore or {restored = false, reason = tostring(restore)}
        end
        outcome.timings.total_ms = (date.currentTime() - started) * 1000
        if not ok then outcome.error = tostring(type(err) == 'table' and err.code or err) end
        return outcome
    end
end
