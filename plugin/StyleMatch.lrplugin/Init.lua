-- Startup errors are otherwise swallowed by Lightroom; show and save them.
local ok, err = pcall(require, 'Bridge')
if not ok then
    local message = tostring(err)
    pcall(function()
        local paths = import 'LrPathUtils'
        local dir = paths.child(paths.child(paths.getStandardFilePath('home'), 'AppData'), 'Roaming')
        local file = io.open(paths.child(paths.child(dir, 'lr-style-mcp'), 'startup-error.txt'), 'w')
        file:write(message)
        file:close()
    end)
    local dialogs = import 'LrDialogs'
    dialogs.message('Style Match Spike: lỗi khởi động', message, 'critical')
end
