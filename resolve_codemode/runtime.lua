-- resolve-codemode runtime: runs one model-written Lua program inside DaVinci Resolve.
--
-- The program sees `resolve` through a proxy:
--   * reads (Get*, Is*, Has*, ExportFrame, ExportThumbnails) go to the real API;
--   * everything else is a change: in dry_run it is recorded and NOT executed,
--     in apply it is recorded and executed.
-- In apply mode the current timeline is duplicated first (a snapshot); if the program
-- fails, the snapshot takes the original's place automatically.
--
-- Filled in by Python: __MODE__, __SNAPSHOT__, __STAMP__, and the program text.

local MODE, SNAPSHOT, STAMP = "__MODE__", __SNAPSHOT__, "__STAMP__"
local PROGRAM = __PROGRAM__
local REAL_RESOLVE = resolve
local MAXLOG = 300

local K_REAL, K_LABEL, K_PHANTOM = {}, {}, {}
local cache = setmetatable({}, { __mode = "k" })
local log, counts, nchanges, nstandins = {}, {}, 0, 0

local READ_EXACT = { ExportFrame = true, ExportThumbnails = true, ValidateDCTL = true }
local function is_read(name)
  if READ_EXACT[name] then return true end
  for _, p in ipairs({ "Get", "Is", "Has" }) do
    if name:sub(1, #p) == p and name:sub(#p + 1, #p + 1):match("%u") then return true end
  end
  return false
end

local function is_proxy(v) return type(v) == "table" and rawget(v, K_LABEL) ~= nil end

local function brief(v, depth)
  depth = depth or 0
  local t = type(v)
  if t == "string" then
    if #v > 60 then v = v:sub(1, 57) .. "..." end
    return string.format("%q", v)
  elseif t == "number" or t == "boolean" or t == "nil" then
    return tostring(v)
  elseif is_proxy(v) then
    return rawget(v, K_LABEL)
  elseif t == "table" then
    if depth > 1 then return "{...}" end
    local parts, n = {}, 0
    for k, val in pairs(v) do
      n = n + 1
      if n > 6 then parts[#parts + 1] = "..."; break end
      local key = type(k) == "number" and "" or (tostring(k) .. "=")
      parts[#parts + 1] = key .. brief(val, depth + 1)
    end
    return "{" .. table.concat(parts, ", ") .. "}"
  end
  return t
end

local function record(target, name, args, n)
  nchanges = nchanges + 1
  counts[name] = (counts[name] or 0) + 1
  if #log < MAXLOG then
    local a = {}
    for i = 1, n do a[i] = brief(args[i]) end
    log[#log + 1] = rawget(target, K_LABEL) .. ":" .. name .. "(" .. table.concat(a, ", ") .. ")"
  end
end

local wrap, unwrap, phantom

local function wrap_value(v, parent, method)
  local t = type(v)
  if t == "userdata" then return wrap(v, parent, method) end
  if t == "table" and not is_proxy(v) then
    local out = {}
    for k, val in pairs(v) do out[k] = wrap_value(val, parent, method) end
    return out
  end
  return v
end

unwrap = function(v)
  if is_proxy(v) then return rawget(v, K_REAL) end
  if type(v) == "table" then
    local out = {}
    for k, val in pairs(v) do out[k] = unwrap(val) end
    return out
  end
  return v
end

local Proxy = {}

Proxy.__index = function(p, name)
  if type(name) ~= "string" then return nil end
  if rawget(p, K_PHANTOM) then
    return function(self, ...)
      local args, n = { ... }, select("#", ...)
      if is_read(name) then return nil end
      record(p, name, args, n)
      return phantom(p, name)
    end
  end
  local real = rawget(p, K_REAL)
  local ok, f = pcall(function() return real[name] end)
  if not ok or type(f) ~= "function" then return nil end
  return function(self, ...)
    local args, n = { ... }, select("#", ...)
    local uargs = {}
    for i = 1, n do uargs[i] = unwrap(args[i]) end
    if is_read(name) then
      return wrap_value(f(real, unpack(uargs, 1, n)), p, name)
    end
    record(p, name, args, n)
    if MODE == "dry_run" then return phantom(p, name) end
    return wrap_value(f(real, unpack(uargs, 1, n)), p, name)
  end
end
Proxy.__tostring = function(p) return rawget(p, K_LABEL) end

wrap = function(obj, parent, method)
  if cache[obj] then return cache[obj] end
  local label
  local ok, name = pcall(function() return obj:GetName() end)
  if ok and type(name) == "string" and name ~= "" then
    label = string.format("%q", name)
  else
    label = (parent and rawget(parent, K_LABEL) or "?") .. ":" .. (method or "?") .. "()"
  end
  local p = setmetatable({ [K_REAL] = obj, [K_LABEL] = label }, Proxy)
  cache[obj] = p
  return p
end

-- What a change returns in dry_run: an object stand-in for calls that create things,
-- true for everything else. Calls on a stand-in are recorded too.
phantom = function(parent, method)
  if method:match("^Create") or method:match("^Duplicate") or method:match("^Import")
    or method:match("^Append") or method:match("^Insert") or method == "AddSubFolder" then
    nstandins = nstandins + 1
    return setmetatable({ [K_PHANTOM] = true, [K_REAL] = false,
      [K_LABEL] = "<new from " .. method .. ">" }, Proxy)
  end
  return true
end

local function export(v, depth)
  depth = depth or 0
  if is_proxy(v) then return rawget(v, K_LABEL) end
  local t = type(v)
  if t == "table" then
    if depth > 8 then return "{...}" end
    local out = {}
    for k, val in pairs(v) do out[k] = export(val, depth + 1) end
    return out
  end
  if t == "userdata" or t == "function" then return tostring(v) end
  return v
end

-- Snapshot -----------------------------------------------------------------------------
local P = REAL_RESOLVE:GetProjectManager():GetCurrentProject()
local snapshot
if MODE == "apply" and SNAPSHOT and P then
  local tl = P:GetCurrentTimeline()
  if tl then
    local name = tl:GetName()
    local snap = tl:DuplicateTimeline(name .. " [before codemode " .. STAMP .. "]")
    P:SetCurrentTimeline(tl)
    snapshot = { timeline = name, snapshot = snap and snap:GetName() or nil }
  end
end

local function restore_snapshot()
  if not (snapshot and snapshot.snapshot) then return false end
  local edited, snap
  for i = 1, P:GetTimelineCount() do
    local t = P:GetTimelineByIndex(i)
    if t:GetName() == snapshot.snapshot then snap = t end
    if t:GetName() == snapshot.timeline then edited = t end
  end
  if not snap then return false end
  if edited then edited:SetName(snapshot.timeline .. " [codemode " .. STAMP .. " failed]") end
  snap:SetName(snapshot.timeline)
  P:SetCurrentTimeline(snap)
  return true
end

-- Run ----------------------------------------------------------------------------------
local R = wrap(REAL_RESOLVE, nil, "resolve")
local env = setmetatable({
  resolve = R,
  project = function() return R:GetProjectManager():GetCurrentProject() end,
  timeline = function() return R:GetProjectManager():GetCurrentProject():GetCurrentTimeline() end,
  fps = function()
    local tl = REAL_RESOLVE:GetProjectManager():GetCurrentProject():GetCurrentTimeline()
    return tonumber(tl and tl:GetSetting("timelineFrameRate")) or 24
  end,
}, { __index = _G })

local compile = loadstring or load
local fn, cerr = compile(PROGRAM, "=program")
if not fn then
  return { ok = false, stage = "compile", error = cerr, mode = MODE }
end
setfenv(fn, env)
-- Resolve's Console Lua has no `debug` library, so no traceback; the message has the line.
local ok, ret = xpcall(fn, function(e) return tostring(e) end)

local rolled_back = false
if not ok and MODE == "apply" then rolled_back = restore_snapshot() end

return {
  ok = ok,
  mode = MODE,
  stage = ok and "done" or "run",
  error = (not ok) and tostring(ret) or nil,
  result = ok and export(ret) or nil,
  changes = log,
  change_count = nchanges,
  change_counts = counts,
  log_truncated = nchanges > #log,
  stand_ins = nstandins,
  snapshot = snapshot,
  rolled_back = rolled_back,
}
