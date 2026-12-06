#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Command line client for the Lua Bridge (Userdata Edition) mod (protocol: PROTOCOL.md).

    tools/bridge_cli.py eval 'return 1 + 1'          run Lua in the game's GUI state, print the JSON result
    tools/bridge_cli.py ping
    tools/bridge_cli.py hello

Also importable: `Bridge` is the client the MCP server will use. One process at a time holds the bridge (bridge.lock in ~/.config/lua-bridge-ud);
that process can serve many logical sessions, because every request carries an opaque `context` (here
{"session": ..., "seq": ...}) that the mod copies into the response untouched.
"""
import argparse, json, os, subprocess, sys, time, uuid

LINE_LIMIT = 8 * 1024 * 1024

from ud_files import UdFiles, default_dir, is_wsl  # noqa: E402,F401

BIN = getattr(os, "O_BINARY", 0)  # Windows would otherwise translate newlines on every os.open'ed file


def config_dir() -> str:
    """Where this client keeps its lock (and the MCP server its token): ~/.config/lua-bridge-ud."""
    return os.path.expanduser(os.environ.get("LUA_BRIDGE_UD_CONFIG", "~/.config/lua-bridge-ud"))


def ensure_dir(path: str) -> None:
    os.makedirs(path, mode=0o700, exist_ok=True)


class BridgeError(Exception):
    pass


class Bridge:
    def __init__(self, directory: str | None = None):
        self.dir = directory or default_dir()
        self.session = uuid.uuid4().hex[:12]  # default session for requests that do not name one
        self._lock = os.path.join(config_dir(), "bridge.lock")
        self._files: UdFiles | None = None
        self._seqs: dict[str, int] = {}
        self._pending: list[dict] = []
        self.info: dict = {}

    # -- lifecycle ---------------------------------------------------------------------------------------------
    def open(self, timeout: float = 10.0) -> dict:
        ensure_dir(config_dir())
        try:
            fd = os.open(self._lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL | BIN)
        except FileExistsError:
            raise BridgeError(f"bridge in use: {self._lock} exists (delete it if no client is running)")
        os.write(fd, f"{self.session} pid={os.getpid()}\n".encode())
        os.close(fd)
        try:
            self._files = UdFiles(self.dir)
            self._files.open()
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                ctx = {"session": self.session, "seq": 0}
                self._send({"op": "hello", "context": ctx})  # idempotent: resend until answered
                msg = self._read_until(lambda m: m.get("op") == "hello" and m.get("context") == ctx, 1.0)
                if msg:
                    self.info = msg
                    return msg
            raise BridgeError("no answer from the game: is a save loaded and the Lua Bridge (Userdata Edition) mod enabled?")
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        self._files = None
        try:
            os.remove(self._lock)
        except FileNotFoundError:
            pass

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *exc):
        self.close()

    # -- requests ----------------------------------------------------------------------------------------------
    def _send(self, obj: dict) -> None:
        self.send_line(json.dumps(obj, separators=(",", ":")))

    def send_line(self, line: str) -> None:
        """One raw request line (normally a JSON object)."""
        if len(line) > LINE_LIMIT:
            raise BridgeError(f"request over {LINE_LIMIT} bytes")
        self._files.send_line(line)

    def _read_until(self, match, timeout: float):
        """Next message satisfying `match`; messages that do not match are kept for later calls."""
        deadline = time.monotonic() + timeout
        while True:
            for i, msg in enumerate(self._pending):
                if match(msg):
                    del self._pending[i]
                    return msg
            got = False
            for line in self._files.poll():
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if isinstance(msg, dict):
                    self._pending.append(msg)
                    got = True
            if got:
                continue
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.01)

    def request(self, op: str, timeout: float = 30.0, session: str | None = None, **fields) -> dict:
        """Send one request and wait for its response. `session` (default: this client's) plus a per-session sequence
        number form the context the mod echoes back, which is how concurrent sessions are told apart."""
        session = session or self.session
        seq = self._seqs.get(session, 0) + 1
        self._seqs[session] = seq
        ctx = {"session": session, "seq": seq}
        self._send({"op": op, "context": ctx, **fields})
        msg = self._read_until(lambda m: m.get("context") == ctx, timeout)
        if msg is None:
            raise BridgeError(f"timeout after {timeout}s waiting for {op} {ctx}")
        return msg

    def eval(self, code: str, timeout: float = 30.0, session: str | None = None, **fields) -> dict:
        return self.request("eval", timeout, session, code=code, **fields)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("op", choices=["eval", "ping", "hello"])
    ap.add_argument("code", nargs="?", help="Lua code for eval (or - to read stdin)")
    ap.add_argument("--timeout", type=float, default=30.0)
    ap.add_argument("--dir", help="the game's towns_industries userdata folder (default: found under Steam)")
    args = ap.parse_args()
    try:
        with Bridge(args.dir) as b:
            if args.op == "hello":
                out = b.info
            elif args.op == "ping":
                out = b.request("ping", args.timeout)
            else:
                code = sys.stdin.read() if args.code == "-" else args.code
                if code is None:
                    ap.error("eval needs code")
                out = b.eval(code, args.timeout)
            print(json.dumps(out, indent=2, ensure_ascii=False))
            return 0 if out.get("ok", True) else 2
    except BridgeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
