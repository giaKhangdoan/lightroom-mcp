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
local commands = require 'Commands'

local bridge = {}
local token = uuid.generateUUID() .. uuid.generateUUID()
local roaming = (os.getenv and os.getenv('APPDATA'))
    or paths.child(paths.child(paths.getStandardFilePath('home'), 'AppData'), 'Roaming')
local directory = paths.child(roaming, 'lr-style-mcp')
local allowPath = paths.child(directory, 'allowed_catalogs.json')
local logger = loggerFactory('StyleMatch')
logger:enable('logfile')
files.createAllDirectories(directory)
local logDirectory = paths.child(paths.getStandardFilePath('documents'), 'LrClassicLogs')
files.createAllDirectories(logDirectory)
local logPath = paths.child(logDirectory, 'StyleMatch-requests.log')

local function write(path, data)
    local file = assert(io.open(path, 'wb'))
    assert(file:write(data))
    file:close()
end

if not files.exists(allowPath) then
    write(allowPath, json.encode({ 'E:\\lr-test\\StyleMatchTest\\StyleMatchTest.lrcat' }))
end

local function normalizePath(path)
    if type(path) ~= 'string' or path == '' then return nil end
    return path:lower():gsub('/', '\\')
end

local function allowed()
    local file = io.open(allowPath, 'rb')
    if not file then return false end
    local data = file:read('*a')
    file:close()
    local ok, list = pcall(json.decode, data)
    if not ok or type(list) ~= 'table' then return false end
    local path = normalizePath(app.activeCatalog():getPath())
    if not path then return false end
    for _, item in ipairs(list) do
        if normalizePath(item) == path then return true end
    end
    return false
end

local reads = { ping = true, get_selected_photo = true, get_settings = true, render_preview = true }
local handlers = { ping = true, get_selected_photo = true, get_settings = true, set_settings = true,
    render_preview = true, snapshot_create = true, snapshot_restore = true }

local function dispatch(request)
    if type(request) ~= 'table' then error('invalid request') end
    if request.token ~= token then return { id = request.id, ok = false,
        error = { code = 'UNAUTHORIZED', message = 'Unauthorized' } } end
    local name = request.cmd
    if not reads[name] and not allowed() then return { id = request.id, ok = false,
        error = { code = 'CATALOG_NOT_ALLOWED', message = 'Catalog is not allowed' } } end
    if not handlers[name] then return { id = request.id, ok = false,
        error = { code = 'UNKNOWN_COMMAND', message = 'Unknown command' } } end
    local ok, value = tasks.pcall(commands[name], request.args or {}, allowed)
    if not ok then
        local err = type(value) == 'table' and value or { code = 'INTERNAL_ERROR', message = tostring(value) }
        return { id = request.id, ok = false, error = err }
    end
    return { id = request.id, ok = true, result = value }
end

local function logRequest(command, response, elapsed)
    local line = string.format('cmd=%s status=%s ms=%.1f', tostring(command),
        response.ok and 'ok' or tostring(response.error.code), elapsed):gsub('[\r\n]', ' ')
    logger:info(line)
    local file = io.open(logPath, 'a')
    if file then file:write(line .. '\n'); file:close() end
end

function bridge.start()
    if _G.styleMatchRunning then return end
    token = uuid.generateUUID() .. uuid.generateUUID()
    _G.styleMatchRunning = true
    _G.styleMatchGeneration = (_G.styleMatchGeneration or 0) + 1
    local instance = _G.styleMatchGeneration
    context.postAsyncTaskWithContext('StyleMatchBridge', function(functionContext)
        local started, failure = tasks.pcall(function()
        local state = { reqGen = 1, sendGen = 1, busy = false, sendConnected = false, starting = true }
        local function bind(mode, generation)
            local isRequest = mode == 'receive'
            local function live()
                return _G.styleMatchGeneration == instance
                    and generation == (isRequest and state.reqGen or state.sendGen)
            end
            return socket.bind {
                functionContext = functionContext, plugin = _PLUGIN,
                port = isRequest and state.recvPort or state.sendPort, mode = mode,
                onConnected = function()
                    if not live() then return end
                    if state.probing then state[isRequest and 'reqReady' or 'sendReady'] = true end
                    if isRequest then
                        if not state.busy then state.sendConnected = false; state.sendRebind = true end
                    else
                        state.sendConnected = true
                    end
                end,
                onMessage = function(_, message)
                    if not live() then return end
                    if state.busy then
                        local decoded, request = pcall(json.decode, message)
                        if decoded and type(request) == 'table' and request.id ~= nil then
                            local code = request.token == token and 'BUSY' or 'UNAUTHORIZED'
                            local response = { id = request.id, ok = false,
                                error = { code = code, message = code } }
                            if state.sendConnected and state.sender then
                                tasks.pcall(function() state.sender:send(json.encode(response) .. '\n') end)
                            end
                        end
                        return
                    end
                    state.busy = true
                    state.rebindBeforeRequest = state.sendRebind
                    tasks.startAsyncTask(function()
                        local completed, failure = tasks.pcall(function()
                        local start, request = date.currentTime(), nil
                        local ok, response = tasks.pcall(function()
                            request = json.decode(message)
                            return dispatch(request)
                        end)
                        if not ok then
                            response = { id = request and request.id, ok = false,
                                error = { code = 'INTERNAL_ERROR', message = tostring(response) } }
                        end
                        logRequest(request and request.cmd or '<invalid>', response,
                            (date.currentTime() - start) * 1000)
                        for _ = 1, 100 do
                            if state.sendConnected and not state.sendRebind then break end
                            tasks.sleep(0.05)
                        end
                        if state.sendConnected and state.sender then
                            local encoded, payload = tasks.pcall(json.encode, response)
                            if encoded then
                                tasks.pcall(function() state.sender:send(payload .. '\n') end)
                            else
                                logger:error('encode error: ' .. tostring(payload))
                            end
                        end
                        end)
                        state.busy = false
                        if not completed then logger:error('request error: ' .. tostring(failure)) end
                    end)
                end,
                onClosed = function()
                    if live() then
                        if isRequest then state.reqRebind = true
                        else state.sendConnected = false; state.sendRebind = true end
                    end
                end,
                onError = function(_, err)
                    if not live() then return end
                    local message = tostring(err):lower()
                    if message:find('failed to open', 1, true) then
                        state.pairFailed = tostring(err)
                        return
                    end
                    if state.probing and message ~= 'timeout' then
                        state.pairFailed = tostring(err)
                        return
                    end
                    if message == 'timeout' then
                        if state.probing then state[isRequest and 'reqReady' or 'sendReady'] = true end
                        if isRequest then state.reqReconnect = true else state.sendReconnect = true end
                    elseif isRequest then state.reqRebind = true
                    else state.sendConnected = false; state.sendRebind = true end
                end,
            }
        end
        local function close(side)
            if state[side] then pcall(function() state[side]:close() end); state[side] = nil end
        end
        local function bindPair(firstOffset)
          for offset = firstOffset, 5 do
            state.reqGen, state.sendGen = state.reqGen + 1, state.sendGen + 1
            close('receiver'); close('sender')
            state.recvPort, state.sendPort = 58790 + offset * 2, 58791 + offset * 2
            state.pairFailed, state.reqReady, state.sendReady = nil, false, false
            state.reqRebind, state.sendRebind = false, false
            state.reqReconnect, state.sendReconnect, state.sendConnected = false, false, false
            state.probing = true
            local ok, err = tasks.pcall(function()
                state.receiver = bind('receive', state.reqGen)
                state.sender = bind('send', state.sendGen)
            end)
            if not ok then state.pairFailed = tostring(err) end
            for _ = 1, 30 do
                if state.pairFailed or (state.reqReady and state.sendReady) then break end
                tasks.sleep(0.1)
            end
            state.probing = false
            if not state.pairFailed and state.receiver and state.sender
                and state.reqReady and state.sendReady then
                state.offset = offset
                write(paths.child(directory, 'bridge.json'), json.encode({ recv_port = state.recvPort,
                    send_port = state.sendPort, token = token, plugin_version = '0.4.0',
                    started_at = os.time() }))
                return true
            end
            logger:error('bind failed: ' .. tostring(state.pairFailed or 'readiness timeout'))
          end
          return false
        end
        if not bindPair(0) then error('No available Style Match port pair') end
        while _G.styleMatchRunning and _G.styleMatchGeneration == instance do
            if state.pairFailed and not state.busy then
                if not bindPair(state.offset + 1) then error('No available Style Match port pair') end
            end
            for _, side in ipairs({ 'req', 'send' }) do
                local key = side == 'req' and 'receiver' or 'sender'
                local mode = side == 'req' and 'receive' or 'send'
                if state[side .. 'Rebind'] and (not state.busy or
                    (side == 'send' and state.rebindBeforeRequest)) then
                    if side == 'send' then state.rebindBeforeRequest = false end
                    state[side .. 'Rebind'] = false
                    state[side .. 'Reconnect'] = false
                    state[side .. 'Gen'] = state[side .. 'Gen'] + 1
                    close(key)
                    tasks.sleep(0.1)
                    state[key] = bind(mode, state[side .. 'Gen'])
                elseif state[side .. 'Reconnect'] and not state.busy then
                    state[side .. 'Reconnect'] = false
                    local ok = tasks.pcall(function() state[key]:reconnect() end)
                    if not ok then state[side .. 'Rebind'] = true end
                end
            end
            tasks.sleep(0.1)
        end
        close('receiver'); close('sender')
        end)
        if not started then
            if _G.styleMatchGeneration == instance then _G.styleMatchRunning = false end
            local message = tostring(failure)
            pcall(function() write(paths.child(directory, 'startup-error.txt'), message) end)
            logger:error(message)
            local dialogs = import 'LrDialogs'
            dialogs.message('Style Match: startup error', message, 'critical')
        end
    end)
end

function bridge.stop()
    _G.styleMatchRunning = false
    _G.styleMatchGeneration = (_G.styleMatchGeneration or 0) + 1
end
bridge.dispatch = dispatch
bridge.normalizePath = normalizePath
return bridge
