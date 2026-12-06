#!/usr/bin/env python3
"""Runs the real bridge.script.lua outside the game, set up like build 40444: no io, dofile or loadfile, and the
game's userdata functions backed by real files in a folder. Needs the `lupa` package (pip install lupa).

    python3 tools/tests/bridge_harness.py DIR [seconds] [full|restricted] [--console] [--no-userdata]

DIR plays the towns_industries folder. Every 7th outbox write is left half written for a frame, as a reader may catch
the game mid-write. Requests to any other userdata folder are refused, as the game refuses folders it does not know.
"""
import os, sys, time
from lupa import LuaRuntime

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
BASE = os.path.join(ROOT, "content", "lua_bridge_ud")
args = [a for a in sys.argv[1:] if not a.startswith("--")]
DIR = args[0]
SECONDS = float(args[1]) if len(args) > 1 else 30
FULL = len(args) > 2 and args[2] == "full"
CONSOLE = "--console" in sys.argv
NO_UD = "--no-userdata" in sys.argv
os.makedirs(DIR, exist_ok=True)

L = LuaRuntime(unpack_returned_tuples=True, encoding=None)  # Lua strings stay bytes, as in the game
g = L.globals()
now = [0.0]
saves = [0]
half = {}  # path -> full text, written on the next frame


RAISE = None
RUN_FILE = None


def ud_path(d, name):
    if d != b"towns_industries":
        RAISE(b"The directory you trying to access is not available or invalid")
    return os.path.join(DIR, name.decode() + ".lua")


def load_ud(d, name):
    p = ud_path(d, name)
    try:
        text = open(p, "rb").read()
    except FileNotFoundError:
        return None
    return RUN_FILE(text)


def save_ud(d, name, t):
    p = ud_path(d, name)
    text = SER(t)
    saves[0] += 1
    if saves[0] % 7 == 0:
        open(p, "wb").write(text[: len(text) // 2])
        half[p] = text
    else:
        half.pop(p, None)
        open(p, "wb").write(text)


# like the game's serializer: nested tables with tabs, keys sorted, strings through %q (so a newline in a string is
# written as a backslash followed by a real newline)
SERIALIZE = r'''
function(t)
  local out = { "function data()\nreturn " }
  local function ser(v, ind)
    local tv = type(v)
    if tv == "string" then out[#out + 1] = string.format("%q", v)
    elseif tv == "number" then
      if math.type and math.type(v) == "integer" then out[#out + 1] = tostring(v) else out[#out + 1] = string.format("%.17g", v) end
    elseif tv == "boolean" then out[#out + 1] = tostring(v)
    elseif tv == "table" then
      out[#out + 1] = "{\n"
      local keys = {}
      for k in pairs(v) do keys[#keys + 1] = k end
      table.sort(keys, function(a, b) return tostring(a) < tostring(b) end)
      for _, k in ipairs(keys) do
        out[#out + 1] = string.rep("\t", ind + 1)
        if type(k) == "string" and k:match("^[%a_][%w_]*$") then out[#out + 1] = k .. " = "
        else out[#out + 1] = "[" ; ser(k, ind + 1) ; out[#out + 1] = "] = " end
        ser(v[k], ind + 1)
        out[#out + 1] = ",\n"
      end
      out[#out + 1] = string.rep("\t", ind) .. "}"
    else out[#out + 1] = "nil" end
  end
  ser(t, 0)
  out[#out + 1] = "\nend\n"
  return table.concat(out)
end
'''

SER = L.eval(SERIALIZE.encode())
RAISE = L.eval(b"function(m) error(m, 0) end")
RUN_FILE = L.eval(b"function(src) local env = {} ; local fn = assert(load(src, '=ud', 't', env)) ; fn() ; return env.data() end")
json_mod = L.execute(open(os.path.join(BASE, "bridge_json.lua"), "rb").read())
g.getOwningModId = lambda: b"lua_bridge_ud"
g.ug_require = lambda path: json_mod
g.getBuildVersion = lambda: b"harness"
L.execute(rb'''
debugPrint = function(...) print(...) end
api = { util = {}, engine = { config = {} }, cmd = {}, type = { ComponentType = { GAME_SCRIPT = "GAME_SCRIPT" } } }
app, game = {}, {}
''')
api = g.api
api.util.getApplicationTime = lambda: now[0]
api.util.isConsoleMode = lambda: CONSOLE
access = 2 if FULL else 1
api.engine.config.getModParams = L.eval(b"function(a) return function() return { lua_bridge_ud = { evalAccess = a } } end end")(access)
if not NO_UD:
    wrap = L.eval(b"function(f) return function(...) return f(...) end end")  # plain Lua functions, as in the game
    g.app.loadUserdata = wrap(load_ud)
    g.app.saveUserdata = wrap(save_ud)
L.execute(rb'''
-- fake game script machinery: events reach the engine hooks one frame after they are sent; the shared state is a
-- plain table the GUI reads through getComponent (the engine side gets it as `state`)
store = {}
fakeState = { get = function() return store.t end, set = function(_, t) store.t = t end, subscribeToEvent = function() end }
sentEvents = {}
api.cmd.makeScriptingSendEventCmd = function(file, id, name, param) return { id = id, name = name, param = param } end
api.cmd.sendCommand = function(cmd) sentEvents[#sentEvents + 1] = cmd end
api.engine.system = { gameScriptSystem = { getEntityForGameScript = function() return 7 end } }
api.engine.getComponent = function() return { state = store.t or {} } end
io, dofile, loadfile, loadstring = nil, nil, nil, nil
package.loaded.io = nil
local realRequire = require
require = function(name) if name == "io" then error("module 'io' not found", 2) end return realRequire(name) end
''')
src = open(os.path.join(BASE, "bridge.script.lua"), "rb").read()
L.execute(src)
script = L.eval(b"data()")
frame = L.eval(rb'''
function(script)
  script.guiUpdate()
  script.update({}, fakeState, 0.1)
  local batch = sentEvents
  sentEvents = {}
  for _, ev in ipairs(batch) do script.handleEvent({}, fakeState, "", ev.id, ev.name, ev.param) end
end''')

started = time.time()
while time.time() - started < SECONDS:
    now[0] += 0.004
    for p, text in list(half.items()):
        open(p, "wb").write(text)
        del half[p]
    frame(script)
    time.sleep(0.004)
