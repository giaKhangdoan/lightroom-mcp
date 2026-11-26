local json = {}
json.null = {}
local arrayMarker = {}
function json.array(value)
    return setmetatable(value or {}, arrayMarker)
end
local escapes = {
    ['"'] = '\\"', ['\\'] = '\\\\', ['\b'] = '\\b', ['\f'] = '\\f',
    ['\n'] = '\\n', ['\r'] = '\\r', ['\t'] = '\\t',
}
local function encode(inputValue, seen)
    local valueType = type(inputValue)
    if inputValue == json.null or valueType == 'nil' then
        return 'null'
    end
    if valueType == 'boolean' then
        return tostring(inputValue)
    end
    if valueType == 'number' then
        assert(inputValue == inputValue and inputValue ~= math.huge and inputValue ~= -math.huge,
            'non-finite number')
        return string.format('%.17g', inputValue)
    end
    if valueType == 'string' then
        local escaped = inputValue:gsub('[%z\1-\31\\"]', function(character)
            return escapes[character] or string.format('\\u%04x', character:byte())
        end)
        return '"' .. escaped .. '"'
    end
    assert(valueType == 'table', 'unsupported JSON value: ' .. valueType)
    assert(not seen[inputValue], 'cyclic JSON value')
    seen[inputValue] = true
    local numberValue, count, array = #inputValue, 0, true
    for key in pairs(inputValue) do
        count = count + 1
        if type(key) ~= 'number' or key < 1 or key > numberValue or key % 1 ~= 0 then
            array = false
        end
    end
    local output = {}
    if array and (count > 0 or getmetatable(inputValue) == arrayMarker) then
        for position = 1, numberValue do
            output[position] = encode(inputValue[position], seen)
        end
        seen[inputValue] = nil
        return '[' .. table.concat(output, ',') .. ']'
    end
    for key, value in pairs(inputValue) do
        assert(type(key) == 'string', 'JSON object key must be a string')
        output[#output + 1] = encode(key, seen) .. ':' .. encode(value, seen)
    end
    seen[inputValue] = nil
    return '{' .. table.concat(output, ',') .. '}'
end
function json.encode(inputValue)
    return encode(inputValue, {})
end
local function utf8(numberValue)
    if numberValue < 128 then
        return string.char(numberValue)
    end
    if numberValue < 2048 then
        return string.char(192 + math.floor(numberValue/64), 128+numberValue%64)
    end
    if numberValue < 65536 then
        return string.char(224 + math.floor(numberValue / 4096),
            128 + math.floor(numberValue / 64) % 64, 128 + numberValue % 64)
    end
    return string.char(240 + math.floor(numberValue / 262144),
        128 + math.floor(numberValue / 4096) % 64, 128 + math.floor(numberValue / 64) % 64,
        128 + numberValue % 64)
end
function json.decode(source)
    local position = 1
    local function skipSpace()
        while source:sub(position,position):match('%s') do
            position = position + 1
        end
    end
    local value
    local function readString()
        position = position + 1
        local output = {}
        while position <= #source do
            local character = source:sub(position,position)
            position = position + 1
            if character == '"' then
                return table.concat(output)
            end
            if character == '\\' then
                character = source:sub(position,position)
                position = position + 1
                local map = {
                    ['"'] = '"', ['\\'] = '\\', ['/'] = '/', ['b'] = '\b', ['f'] = '\f',
                    ['n'] = '\n', ['r'] = '\r', ['t'] = '\t',
                }
                if character == 'u' then
                    local hex = source:sub(position,position+3)
                    assert(hex:match('^%x%x%x%x$'), 'bad unicode escape')
                    position = position + 4
                    local numberValue = tonumber(hex,16)
                    if numberValue >= 0xD800 and numberValue <= 0xDBFF then
                        assert(source:sub(position,position+1)=='\\u', 'missing surrogate')
                        local low = tonumber(source:sub(position+2,position+5),16)
                        assert(low and low >= 0xDC00 and low <= 0xDFFF, 'bad surrogate')
                        position = position + 6
                        numberValue = 0x10000 + (numberValue - 0xD800) * 1024 + low - 0xDC00
                    end
                    output[#output + 1] = utf8(numberValue)
                else
                    assert(map[character], 'bad escape')
                    output[#output + 1] = map[character]
                end
            else
                assert(character:byte() >= 32, 'control character')
                output[#output + 1] = character
            end
        end
        error('unterminated string')
    end
    function value()
        skipSpace()
        local character = source:sub(position,position)
        if character=='"' then
            return readString()
        end
        if character=='{' or character=='[' then
            local object, close = {}, character=='{' and '}' or ']'
            if character=='[' then
                setmetatable(object, arrayMarker)
            end
            position = position + 1
            skipSpace()
            if source:sub(position,position)==close then
                position = position + 1
                return object
            end
            while true do
                if character=='{' then
                    skipSpace()
                    assert(source:sub(position,position)=='"', 'expected key')
                    local key = readString()
                    skipSpace()
                    assert(source:sub(position,position)==':', 'expected colon')
                    position = position + 1
                    object[key] = value()
                else
                    object[#object + 1] = value()
                end
                skipSpace()
                local separator = source:sub(position,position)
                position = position + 1
                if separator==close then
                    return object
                end
                assert(separator==',', 'expected comma')
            end
        end
        for _, literal in ipairs({ 'true', 'false', 'null' }) do
            if source:sub(position,position+#literal-1)==literal then
                position = position + #literal
                if literal=='true' then
                    return true
                elseif literal=='false' then
                    return false
                end
                return json.null
            end
        end
        local number = source:sub(position):match('^-?%d+%.?%d*[eE]?[+-]?%d*')
        assert(number and tonumber(number), 'invalid JSON')
        position = position + #number
        return tonumber(number)
    end
    local result = value()
    skipSpace()
    assert(position>#source, 'trailing JSON')
    return result
end
return json
