"""The two userdata files that carry the Lua Bridge (Userdata Edition) messages (protocol: PROTOCOL.md).

From build 40444 on, mods in Transport Fever 3 have no file access, but the game's own userdata functions
(app.loadUserdata / app.saveUserdata) still read and write Lua data files in a few folders it knows. The mod reads
requests from, and writes answers to, two such files in the map editor's towns_industries folder:

    lua_bridge_ud_in.lua    written here, atomically:  { run, reqs = { { id, line } }, ackRun, ack }
    lua_bridge_ud_out.lua   written by the game:       { run, cli, seen, resp = { { n, line } } }

Each `line` is one JSON request or response of the original Lua Bridge protocol. `UdFiles` is the transport both
clients use: `send_line` queues a request, `poll` returns the answers that arrived since the last call.
"""
from __future__ import annotations

import glob
import os
import re
import time
import uuid

IN_NAME = "lua_bridge_ud_in.lua"
OUT_NAME = "lua_bridge_ud_out.lua"
GAME_ID = "3493540"


# ------------------------------------------------------------------------------------------------------------------
# where the files live

def is_wsl() -> bool:
    try:
        return "microsoft" in open("/proc/version").read().lower()
    except OSError:
        return False


def steam_roots() -> list[str]:
    if os.name == "nt":
        return [os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Steam")]
    if is_wsl():
        return ["/mnt/c/Program Files (x86)/Steam"]
    home = os.path.expanduser("~")
    return [os.path.join(home, "Library", "Application Support", "Steam"), os.path.join(home, ".local", "share", "Steam"),
            os.path.join(home, ".steam", "steam")]


def default_dir() -> str:
    """TF3_BRIDGE_DIR, else <Steam>/userdata/<account>/3493540/local/towns_industries for the account that played
    most recently (the one whose local folder changed last)."""
    if os.environ.get("TF3_BRIDGE_DIR"):
        return os.environ["TF3_BRIDGE_DIR"]
    found = []
    for steam in steam_roots():
        found += glob.glob(os.path.join(steam, "userdata", "*", GAME_ID, "local"))
    if not found:
        raise FileNotFoundError("Transport Fever 3's userdata folder was not found; set TF3_BRIDGE_DIR to "
                                "<Steam>/userdata/<id>/3493540/local/towns_industries")
    local = max(found, key=lambda p: os.stat(p).st_mtime)
    return os.path.join(local, "towns_industries")


# ------------------------------------------------------------------------------------------------------------------
# Lua data files: writing ours, reading the game's

def lua_str(s: str) -> str:
    """A Lua string literal for any text: printable ASCII as is, everything else as decimal byte escapes."""
    out = ['"']
    for b in s.encode("utf-8"):
        if b == 0x22:
            out.append('\\"')
        elif b == 0x5C:
            out.append("\\\\")
        elif 0x20 <= b < 0x7F:
            out.append(chr(b))
        else:
            out.append("\\%03d" % b)
    out.append('"')
    return "".join(out)


def lua_value(v) -> str:
    if v is None:
        return "nil"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return repr(v)
    if isinstance(v, str):
        return lua_str(v)
    if isinstance(v, (list, tuple)):
        return "{ " + ", ".join(lua_value(x) for x in v) + " }"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{k} = {lua_value(x)}" for k, x in v.items()) + " }"
    raise TypeError(f"cannot write {type(v).__name__} as Lua")


def lua_data_file(table: dict) -> str:
    lines = ["function data()", "return {"]
    for k, v in table.items():
        if k == "reqs":
            lines.append("reqs = {")
            lines += ["\t" + lua_value(r) + "," for r in v]
            lines.append("},")
        else:
            lines.append(f"{k} = {lua_value(v)},")
    lines += ["}", "end", ""]
    return "\n".join(lines)


class LuaSyntaxError(ValueError):
    pass


_NUM = re.compile(r"0[xX][0-9a-fA-F]+(?:\.[0-9a-fA-F]*)?(?:[pP][+-]?\d+)?|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_ESC = {"a": 7, "b": 8, "f": 12, "n": 10, "r": 13, "t": 9, "v": 11, "\\": 92, '"': 34, "'": 39, "\n": 10}


class _Reader:
    """A reader for Lua table constructors: tables, strings, numbers, booleans, nil (what saveUserdata writes)."""

    def __init__(self, text: str):
        self.s = text
        self.i = 0

    def skip(self) -> None:
        s = self.s
        while self.i < len(s):
            c = s[self.i]
            if c in " \t\r\n\f\v":
                self.i += 1
            elif s.startswith("--", self.i):
                m = re.compile(r"\[(=*)\[").match(s, self.i + 2)
                if m:
                    end = s.find("]" + m.group(1) + "]", m.end())
                    if end < 0:
                        raise LuaSyntaxError("unfinished comment")
                    self.i = end + len(m.group(1)) + 2
                else:
                    nl = s.find("\n", self.i)
                    self.i = len(s) if nl < 0 else nl + 1
            else:
                return

    def peek(self, word: str) -> bool:
        self.skip()
        return self.s.startswith(word, self.i)

    def expect(self, word: str) -> None:
        if not self.peek(word):
            raise LuaSyntaxError(f"expected {word!r} at {self.i}")
        self.i += len(word)

    def value(self):
        self.skip()
        s, i = self.s, self.i
        if i >= len(s):
            raise LuaSyntaxError("unexpected end")
        c = s[i]
        if c == "{":
            return self.table()
        if c in "\"'":
            return self.short_string()
        if c == "[" and re.compile(r"\[=*\[").match(s, i):
            return self.long_string()
        if c == "-" or c.isdigit() or c == ".":
            neg = c == "-"
            if neg:
                self.i += 1
                self.skip()
            m = _NUM.match(s, self.i)
            if not m:
                raise LuaSyntaxError(f"bad number at {i}")
            self.i = m.end()
            t = m.group(0)
            if t[:2] in ("0x", "0X"):
                v = float.fromhex(t) if ("." in t or "p" in t.lower()) else int(t, 16)
            elif re.fullmatch(r"\d+", t):
                v = int(t)
            else:
                v = float(t)
            return -v if neg else v
        m = _NAME.match(s, i)
        if m:
            w = m.group(0)
            self.i = m.end()
            if w == "true":
                return True
            if w == "false":
                return False
            if w == "nil":
                return None
            if w == "math" and s.startswith(".huge", self.i):
                self.i += 5
                return float("inf")
            raise LuaSyntaxError(f"unexpected name {w!r} at {i}")
        raise LuaSyntaxError(f"unexpected {c!r} at {i}")

    def short_string(self) -> str:
        s = self.s
        q = s[self.i]
        self.i += 1
        out = bytearray()
        while True:
            if self.i >= len(s):
                raise LuaSyntaxError("unfinished string")
            c = s[self.i]
            if c == q:
                self.i += 1
                return out.decode("utf-8", "replace")
            if c == "\n":
                raise LuaSyntaxError("newline in string")
            if c != "\\":
                out += c.encode("utf-8")
                self.i += 1
                continue
            self.i += 1
            e = s[self.i] if self.i < len(s) else ""
            if e in _ESC:
                out.append(_ESC[e])
                self.i += 1
            elif e == "\r":
                out.append(10)
                self.i += 2 if s.startswith("\r\n", self.i) else 1
            elif e.isdigit():
                m = re.compile(r"\d{1,3}").match(s, self.i)
                out.append(int(m.group(0)) & 0xFF)
                self.i = m.end()
            elif e == "x":
                out.append(int(s[self.i + 1:self.i + 3], 16))
                self.i += 3
            elif e == "z":
                self.i += 1
                while self.i < len(s) and s[self.i] in " \t\r\n\f\v":
                    self.i += 1
            elif e == "u":
                m = re.compile(r"u\{([0-9a-fA-F]+)\}").match(s, self.i)
                if not m:
                    raise LuaSyntaxError("bad \\u escape")
                out += chr(int(m.group(1), 16)).encode("utf-8")
                self.i = m.end()
            else:
                raise LuaSyntaxError(f"bad escape \\{e} at {self.i}")

    def long_string(self) -> str:
        m = re.compile(r"\[(=*)\[").match(self.s, self.i)
        close = "]" + m.group(1) + "]"
        start = m.end()
        if self.s.startswith("\r\n", start):
            start += 2
        elif self.s.startswith("\n", start):
            start += 1
        end = self.s.find(close, start)
        if end < 0:
            raise LuaSyntaxError("unfinished long string")
        self.i = end + len(close)
        return self.s[start:end]

    def table(self):
        self.expect("{")
        arr, rec = [], {}
        while True:
            self.skip()
            if self.i >= len(self.s):
                raise LuaSyntaxError("unfinished table")
            if self.peek("}"):
                self.i += 1
                break
            s, i = self.s, self.i
            if s[i] == "[" and not re.compile(r"\[=*\[").match(s, i):
                self.i += 1
                key = self.value()
                self.expect("]")
                self.expect("=")
                rec[key] = self.value()
            else:
                m = _NAME.match(s, i)
                j = m.end() if m else i
                while j < len(s) and s[j] in " \t\r\n":
                    j += 1
                if m and j < len(s) and s[j] == "=" and not s.startswith("==", j):
                    self.i = j + 1
                    rec[m.group(0)] = self.value()
                else:
                    arr.append(self.value())
            self.skip()
            if self.peek(",") or self.peek(";"):
                self.i += 1
        for k, v in enumerate(arr, 1):
            rec.setdefault(k, v)
        keys = list(rec)
        if keys and all(isinstance(k, int) for k in keys) and sorted(keys) == list(range(1, len(keys) + 1)):
            return [rec[k] for k in range(1, len(keys) + 1)]
        return rec


def parse_lua_data(text: str):
    """The table a userdata file returns: `function data() return { ... } end` (or a bare `return { ... }`)."""
    r = _Reader(text)
    if r.peek("function"):
        r.expect("function")
        r.expect("data")
        r.expect("(")
        r.expect(")")
    r.expect("return")
    v = r.value()
    r.skip()
    if r.peek("end"):
        r.i += 3
    r.skip()
    if r.i != len(r.s):
        raise LuaSyntaxError(f"trailing text at {r.i}")
    return v


# ------------------------------------------------------------------------------------------------------------------
# the transport

def _replace(src: str, dst: str) -> None:
    """os.replace, retried briefly: on Windows it fails while the game has the file open for a read."""
    for k in range(50):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            time.sleep(0.004 * (k + 1))
    os.replace(src, dst)


class UdFiles:
    KEEP_SEC = 120  # a request not yet seen by the mod is dropped from the inbox after this long

    def __init__(self, directory: str | None = None):
        self.dir = directory or default_dir()
        self.in_path = os.path.join(self.dir, IN_NAME)
        self.out_path = os.path.join(self.dir, OUT_NAME)
        self.run = uuid.uuid4().hex[:12]
        self._next_id = 0
        self._reqs: list[tuple[int, str, float]] = []
        self._mod_run = None
        self._last_n = 0
        self._sig = None
        self._acked = None

    def open(self) -> None:
        os.makedirs(self.dir, exist_ok=True)
        self._write()

    def send_line(self, line: str) -> int:
        self._next_id += 1
        self._reqs.append((self._next_id, line, time.monotonic()))
        self._write()
        return self._next_id

    def _write(self) -> None:
        now = time.monotonic()
        self._reqs = [r for r in self._reqs if now - r[2] < self.KEEP_SEC]
        table = {"run": self.run, "reqs": [{"id": i, "line": l} for i, l, _ in self._reqs]}
        if self._mod_run is not None:
            table["ackRun"] = self._mod_run
            table["ack"] = self._last_n
        self._acked = (self._mod_run, self._last_n)
        tmp = self.in_path + ".tmp"
        with open(tmp, "w", encoding="ascii", newline="\n") as f:
            f.write(lua_data_file(table))
        _replace(tmp, self.in_path)

    def poll(self) -> list[str]:
        """The answers written since the last call, oldest first; [] while nothing changed or the file is mid-write."""
        try:
            st = os.stat(self.out_path)
        except FileNotFoundError:
            return []
        sig = (st.st_mtime_ns, st.st_size)
        if sig == self._sig:
            return []
        try:
            with open(self.out_path, encoding="utf-8", errors="replace") as f:
                data = parse_lua_data(f.read())
        except (OSError, LuaSyntaxError, ValueError, IndexError, AttributeError):
            return []  # half written: read it again next time
        self._sig = sig
        if not isinstance(data, dict):
            return []
        if data.get("run") != self._mod_run:
            self._mod_run, self._last_n = data.get("run"), 0  # the mod was (re)loaded
        new = []
        resp = data.get("resp") or []
        if isinstance(resp, dict):
            resp = list(resp.values())
        if data.get("cli") == self.run:
            for e in sorted((e for e in resp if isinstance(e, dict)), key=lambda e: e.get("n", 0)):
                n = e.get("n")
                if isinstance(n, int) and n > self._last_n and isinstance(e.get("line"), str):
                    new.append(e["line"])
                    self._last_n = n
            seen = data.get("seen")
            changed = False
            if isinstance(seen, int):
                before = len(self._reqs)
                self._reqs = [r for r in self._reqs if r[0] > seen]
                changed = len(self._reqs) != before
            if new or changed or self._acked != (self._mod_run, self._last_n):
                self._write()
        return new
