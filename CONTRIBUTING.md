# Developing Lua Bridge (Userdata Edition)

## Layout

- `mod.json`, `strings.json`, `_metadata/`, `content/`: the mod itself. With `LICENSE` (published as `license.txt`) they are the only files that are published.
- `tools/`: the client, MCP server, tests, packaging and cover scripts. Not part of the package.
- `PROTOCOL.md`: the transport and message format.
- `tools/ud_files.py`: the client side of the transport (writes the request file, reads the game's answer file), used by both clients.

## Tests

Run from the repository root. The offline tests need Python 3 with `lupa` (`pip install lupa`), plus `mcp`, `uvicorn` and `httpx` for the server tests.

- `lua tools/tests/bridge_json_test.lua`: the JSON module.
- `python tools/tests/bridge_harness.py <dir> [seconds] [full]`: runs the real mod script set up like build 40444 (no `io`, `dofile` or `loadfile`), with the game's userdata functions backed by files in `<dir>`, a serializer like the game's, and every 7th answer file left half written for a frame. Run it in the background, then:
  - `python tools/tests/bridge_e2e.py --dir <dir> [--full]`: the protocol through the CLI client;
  - `python tools/tests/ud_files_test.py`: the file format, and that requests from before a load don't run (starts its own harness);
  - `python tools/tests/shim_e2e.py --bridge-dir <dir>`: the stdio proxy and the daemon it starts (two proxies, respawn after a kill, idle exit). Uses its own port, token and lock;
  - `python tools/tests/mcp_e2e.py --url http://127.0.0.1:8799/mcp [--engine]`, with the server started as `TF3_BRIDGE_DIR=<dir> LUA_BRIDGE_MCP_PORT=8799 python tools/lua_bridge_mcp.py`. `api_search` and `game_log` need the game installed.

Set `LUA_BRIDGE_UD_CONFIG` to a scratch folder so the tests don't use your real lock and token. `bridge_e2e.py` and `mcp_e2e.py` also work against the real game (leave out `--dir` and the harness).

## Packaging

`tools/package.sh [staging-area]` (needs bash and rsync) copies the mod (`mod.json`, `strings.json`, `_metadata/`, `content/`, plus `LICENSE` as `license.txt`) to `<staging_area>/lua_bridge_ud/` and verifies the copy. On Windows without bash, `tools\install_windows.ps1` does the same. The default staging area is `<Steam>/userdata/*/3493540/local/staging_area`; override it with the argument or `TF3_STAGING_AREA`. Everything else in the repository stays out, and the script refuses to package `.py`, `.sh`, `.bat` or `.exe` files under `content/` or `_metadata/`. Re-running updates the copy and keeps `_metadata/mod.io_fileid.txt`.

## Cover image

`_metadata/0.png` (1920x1080) is the cover; the game picks it up by file name. `tools/lua_bridge_cover.py [scale]` generates it with Pillow from `tools/background.png`, and needs the Inter font under `/usr/share/fonts/opentype/inter/`. It writes `lua_bridge_cover_<scale>x.png` to the working directory.
