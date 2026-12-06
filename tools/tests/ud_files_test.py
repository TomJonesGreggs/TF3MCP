#!/usr/bin/env python3
"""Checks of the userdata transport (tools/ud_files.py) on its own and against the offline harness:

    python3 tools/tests/ud_files_test.py

1. Lua data files: what the client writes reads back, and the reader takes what the game's serializer writes (%q
   strings with escaped newlines, keys in brackets, long strings, comments, nested tables).
2. A request left in the inbox from before the game (re)loaded does not run; a new one does.
3. Answers leave the outbox once acknowledged, and the inbox drops requests the mod has seen.
"""
import json, os, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from ud_files import UdFiles, lua_data_file, parse_lua_data  # noqa: E402

fails = 0


def check(name, ok, detail=""):
    global fails
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  -> {detail}"))
    if not ok:
        fails += 1


# 1. the file format
t = {"run": "abc", "reqs": [{"id": 1, "line": 'say "hi"\\ \n\t\x01 é 😀'}, {"id": 2, "line": ""}], "ackRun": "x-1", "ack": 3}
back = parse_lua_data(lua_data_file(t))
check("our inbox reads back", back == t, back)
game = '''function data()
return {
\tcli = "c1",  -- a comment
\t["resp"] = {
\t\t{
\t\t\tline = "{\\"ok\\":true,\\"s\\":\\"a\\\\nb\\"}\\
x\\065\\x42\\z
   y",
\t\t\tn = 1,
\t\t},
\t\t[2] = { n = 2, line = [==[raw ]] text]==] },
\t},
\trun = "r1",
\tseen = 12,
\tf = -1.5e3, h = 0x1F, b = true, z = nil;
}
end
'''
v = parse_lua_data(game)
check("game-style file", v["cli"] == "c1" and v["run"] == "r1" and v["seen"] == 12 and v["f"] == -1500.0 and v["h"] == 31
      and v["resp"][0] == {"line": '{"ok":true,"s":"a\\nb"}\nxABy', "n": 1} and v["resp"][1]["line"] == "raw ]] text", v)
for bad in ("function data()\nreturn {\n\tcli = \"c", "function data()\nreturn { resp = { { n = 1, line = \"a\" }", ""):
    try:
        parse_lua_data(bad)
        check("half-written file refused", False, bad)
    except ValueError:
        check("half-written file refused", True)

# 2 and 3, against the harness
tmp = tempfile.mkdtemp(prefix="ud-")
d = os.path.join(tmp, "towns_industries")
f = UdFiles(d)
f.open()
f.send_line(json.dumps({"op": "eval", "code": "return 'stale'", "context": "stale"}))
h = subprocess.Popen([sys.executable, os.path.join(HERE, "bridge_harness.py"), d, "25"], stdout=subprocess.DEVNULL)
try:
    time.sleep(2)
    got = []
    for _ in range(50):
        got += f.poll()
        time.sleep(0.02)
    check("request from before the load does not run", not any("stale" in g for g in got), got)
    f.send_line(json.dumps({"op": "ping", "context": "fresh"}))
    deadline = time.time() + 5
    while time.time() < deadline and not any('"fresh"' in g for g in got):
        got += f.poll()
        time.sleep(0.02)
    check("a new request runs", any('"fresh"' in g for g in got), got)
    for i in range(20):
        f.send_line(json.dumps({"op": "ping", "context": i}))
    deadline = time.time() + 5
    n = 0
    while time.time() < deadline and n < 20:
        n += len(f.poll())
        time.sleep(0.02)
    check("20 answers", n == 20, n)
    time.sleep(1.5)
    f.poll()
    out = parse_lua_data(open(os.path.join(d, "lua_bridge_ud_out.lua"), encoding="utf-8").read())
    check("acknowledged answers leave the outbox", not out.get("resp"), out.get("resp"))
    inbox = parse_lua_data(open(os.path.join(d, "lua_bridge_ud_in.lua"), encoding="ascii").read())
    check("seen requests leave the inbox", not inbox.get("reqs"), inbox.get("reqs"))
finally:
    h.kill()

print("ud files: all passed" if fails == 0 else f"ud files: {fails} FAILED")
sys.exit(1 if fails else 0)
