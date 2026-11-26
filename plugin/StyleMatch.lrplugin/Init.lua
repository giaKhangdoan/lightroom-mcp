-- Startup errors are otherwise swallowed by Lightroom; show and save them.
local ok, err = pcall(function() require('Bridge').start() end)
if not ok then
    local message = tostring(err)
    pcall(function()
        local paths = import 'LrPathUtils'
        local files = import 'LrFileUtils'
        local roaming = os.getenv and os.getenv('APPDATA')
            or paths.child(paths.child(paths.getStandardFilePath('home'), 'AppData'), 'Roaming')
        local dir = paths.child(roaming, 'lr-style-mcp')
        files.createAllDirectories(dir)
        local file = assert(io.open(paths.child(dir, 'startup-error.txt'), 'w'))
        file:write(message)
        file:close()
    end)
    local dialogs = import 'LrDialogs'
    dialogs.message('Style Match: startup error', message, 'critical')
end
