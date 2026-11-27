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
    local function collection(catalog)
        for _, item in ipairs(catalog:getChildCollections() or {}) do
            if item:getName() == collectionName then return item end
        end
    end
    local function owned(group, photo)
        for _, member in ipairs(group and group:getPhotos() or {}) do
            if id(member) == id(photo) then return true end
        end
        return false
    end
    local function owned(group, photo)
        for _, member in ipairs(group and group:getPhotos() or {}) do
            if id(member) == id(photo) then return true end
        end
        return false
    end
    function commands.ref_import(args, allowed)
        if type(args.path) ~= 'string' or args.path == '' then h.fail('INVALID_ARGUMENT') end
        local name = args.path:match('([^/\\]+)$') or ''
        if #name ~= 44 or not name:match('^%x+%.jpg$') then h.fail('INVALID_ARGUMENT') end
        local name = args.path:match('([^/\\]+)$') or ''
        if #name ~= 44 or not name:match('^%x+%.jpg$') then h.fail('INVALID_ARGUMENT') end
        if not allowed() then h.fail('CATALOG_NOT_ALLOWED') end
        local catalog, start = app.activeCatalog(), date.currentTime()
        local sources, target, targets = catalog:getActiveSources(), catalog:getTargetPhoto(), catalog:getTargetPhotos()
        local module = view.getCurrentModuleName()
        local before = commands.selection_state()
        local photo, group = catalog:findPhotoByPath(args.path), collection(catalog)
        local reused, created = photo ~= nil, group == nil
        local writeOk, writeErr = tasks.pcall(h.write, catalog, nil, false, allowed, 'Style Match reference', function()
            photo = photo or catalog:findPhotoByPath(args.path)
            group = group or collection(catalog)
            if photo and not owned(group, photo) then return 'REF_NOT_OWNED' end
            photo = photo or catalog:addPhoto(args.path)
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
            if not ok or not h.matches(commands.selection_state(), before, 0) then h.fail('SELECTION_FAILED') end
        end
        if not writeOk then error(writeErr, 0) end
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
        if not catalog:getTargetPhoto() then h.fail('SELECTION_FAILED') end
        if not catalog:getTargetPhoto() then h.fail('SELECTION_FAILED') end
        local group = collection(catalog)
        if not group then h.fail('REF_COLLECTION_MISSING') end
        local found = false
        for _, member in ipairs(group:getPhotos() or {}) do
            if id(member) == args.photo_id then found = true; break end
        end
        if not found then h.fail('PHOTO_NOT_FOUND') end
        local start = date.currentTime()
        saved = {catalog = catalog, sources = catalog:getActiveSources(), photo = catalog:getTargetPhoto(),
            photos = catalog:getTargetPhotos(), module = view.getCurrentModuleName()}
        local ok, err = tasks.pcall(function()
            catalog:setActiveSources({group})
            repeat
                if not allowed() then h.fail('CATALOG_NOT_ALLOWED') end
                catalog:setSelectedPhotos(photo, {})
                if id(catalog:getTargetPhoto()) == args.photo_id then break end
                tasks.sleep(0.1)
            until date.currentTime() - start >= 5
            if id(catalog:getTargetPhoto()) ~= args.photo_id then h.fail('SELECTION_FAILED') end
            commands.ensureDevelop(photo)
        end)
        if not ok then
            local restoreOk, restore = tasks.pcall(commands.selection_restore, {}, allowed)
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
                    h.fail('SELECTION_FAILED', selected.error)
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
