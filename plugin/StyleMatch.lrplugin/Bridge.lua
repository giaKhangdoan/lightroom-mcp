local tasks = import 'LrTasks'
local context = import 'LrFunctionContext'
local socket = import 'LrSocket'
local files = import 'LrFileUtils'
local paths = import 'LrPathUtils'
local uuid = import 'LrUUID'
local app = import 'LrApplication'
local date = import 'LrDate'
local loggerFactory = import 'LrLogger'
local json = require 'Json'
local spike = require 'Spike'

if _G.styleMatchSpikeRunning then
    return
end
_G.styleMatchSpikeRunning = true
local logger = loggerFactory('StyleMatchSpike')
logger:enable('logfile')
local logDirectory = paths.child(paths.getStandardFilePath('documents'), 'LrClassicLogs')
files.createAllDirectories(logDirectory)
local logPath = paths.child(logDirectory, 'StyleMatchSpike-requests.log')
local appdata = os.getenv and os.getenv('APPDATA')
local roaming = paths.child(paths.child(paths.getStandardFilePath('home'), 'AppData'), 'Roaming')
local directory = paths.child(appdata or roaming, 'lr-style-mcp')
files.createAllDirectories(directory)

local function write(path, data)
    local file = assert(io.open(path, 'wb'))
    assert(file:write(data))
    file:close()
end

local allowPath = paths.child(directory, 'allowed_catalogs.json')
if not files.exists(allowPath) then
    write(allowPath, json.encode({ 'E:\\lr-test\\StyleMatchTest.lrcat' }))
end
local token = uuid.generateUUID() .. uuid.generateUUID()
write(paths.child(directory, 'bridge.json'), json.encode({
    token = token,
    receive_port = 58790,
    send_port = 58791,
}))

local function allowed()
    local file = io.open(allowPath, 'rb')
    if not file then
        return false
    end
    local data = file:read('*a')
    file:close()
    local ok, list = pcall(json.decode, data)
    if not ok or type(list) ~= 'table' then
        return false
    end
    local catalogPath = app.activeCatalog():getPath():lower():gsub('/', '\\')
    for _, item in ipairs(list) do
        if type(item) == 'string' and item:lower():gsub('/', '\\') == catalogPath then
            return true
        end
    end
    return false
end

local function logRequest(command, response, elapsed)
    local status = response.error and ('error=' .. tostring(response.error)) or 'ok'
    local line = string.format('cmd=%s %s ms=%.1f', tostring(command), status, elapsed)
    line = line:gsub('[\r\n]', ' ')
    logger:info(line)
    local file = io.open(logPath, 'a')
    if file then
        file:write(line .. '\n')
        file:close()
    end
end

context.postAsyncTaskWithContext('StyleMatchBridge', function(functionContext)
    local state = {
        reqGen = 0,
        sendGen = 0,
        reqRebind = false,
        sendRebind = false,
        sendConnected = false,
    }
    local function bind(mode, generation)
        local isRequest = mode == 'receive'
        local function live()
            return generation == (isRequest and state.reqGen or state.sendGen)
        end
        return socket.bind {
            functionContext = functionContext,
            plugin = _PLUGIN,
            port = isRequest and 58790 or 58791,
            mode = mode,
            onConnected = function()
                if not live() then
                    return
                end
                if isRequest then
                    state.sendConnected = false
                    state.sendRebind = true
                else
                    state.sendConnected = true
                end
            end,
            onMessage = function(_, message)
                if not live() then
                    return
                end
                tasks.startAsyncTask(function()
                    local start = date.currentTime()
                    local command = '<invalid>'
                    local requestId
                    local ok, response = tasks.pcall(function()
                        local request = json.decode(message)
                        assert(type(request) == 'table' and request.id ~= nil, 'missing id')
                        requestId = request.id
                        command = request.command
                        if request.token ~= token then
                            return { id = request.id, error = 'UNAUTHORIZED' }
                        end
                        if not spike.reads[command] and not allowed() then
                            return { id = request.id, error = 'CATALOG_NOT_ALLOWED' }
                        end
                        local success, value = tasks.pcall(spike.handle, command, request.args or {})
                        if not success then
                            return { id = request.id, error = tostring(value) }
                        end
                        return { id = request.id, result = value }
                    end)
                    if not ok then
                        response = { id = requestId, error = tostring(response) }
                    end
                    logRequest(command, response, (date.currentTime() - start) * 1000)
                    for _ = 1, 100 do
                        if state.sendConnected and not state.sendRebind then
                            break
                        end
                        tasks.sleep(0.05)
                    end
                    if state.sendConnected and state.sender then
                        local encoded, payload = tasks.pcall(json.encode, response)
                        if not encoded then
                            local message = 'ENCODE: ' .. tostring(payload)
                            local fallbackOk
                            fallbackOk, payload = tasks.pcall(json.encode, {
                                id = requestId, ok = false, error = message,
                            })
                            if not fallbackOk then
                                logger:error('fallback encode error: ' .. tostring(payload))
                                return
                            end
                        end
                        local sent, sendError = tasks.pcall(function()
                            state.sender:send(payload .. '\n')
                        end)
                        if not sent then
                            logger:error('send error: ' .. tostring(sendError))
                        end
                    end
                end)
            end,
            onClosed = function()
                if live() then
                    if isRequest then
                        state.reqRebind = true
                    else
                        state.sendConnected = false
                        state.sendRebind = true
                    end
                end
            end,
            onError = function(_, err)
                if not live() then
                    return
                end
                if tostring(err) == 'timeout' then
                    if isRequest then
                        state.reqReconnect = true
                    else
                        state.sendReconnect = true
                    end
                elseif isRequest then
                    state.reqRebind = true
                else
                    state.sendConnected = false
                    state.sendRebind = true
                end
            end,
        }
    end
    state.reqGen = 1
    state.sendGen = 1
    state.receiver = bind('receive', 1)
    state.sender = bind('send', 1)
    while true do
        for _, side in ipairs({ 'req', 'send' }) do
            local key = side == 'req' and 'receiver' or 'sender'
            local mode = side == 'req' and 'receive' or 'send'
            if state[side .. 'Rebind'] then
                state[side .. 'Rebind'] = false
                state[side .. 'Reconnect'] = false
                state[side .. 'Gen'] = state[side .. 'Gen'] + 1
                if state[key] then
                    pcall(function()
                        state[key]:close()
                    end)
                end
                tasks.sleep(0.1)
                state[key] = bind(mode, state[side .. 'Gen'])
            elseif state[side .. 'Reconnect'] then
                state[side .. 'Reconnect'] = false
                local ok = tasks.pcall(function()
                    state[key]:reconnect()
                end)
                if not ok then
                    state[side .. 'Rebind'] = true
                end
            end
        end
        tasks.sleep(0.1)
    end
end)
