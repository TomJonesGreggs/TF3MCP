# Lua Bridge (Userdata Edition)

A Transport Fever 3 mod that lets external programs run Lua inside the running game, plus a command line client and an MCP server, for inspecting the live game and developing mods from outside it.

It is a fork of [Lua Bridge](https://github.com/sweetgiorni/tf3-lua-bridge) by sweetgiorni, made for game builds where mods can no longer open files (from build 40444, mods have no `io` module, so the original bridge's files in the temp folder can't be read). This edition carries the same messages through the game's own userdata functions instead, in two small files in the map editor's folder. Everything else works as in the original: the same tools, the same JSON protocol, the same Restricted and Full access levels.

With it you can:

- evaluate Lua in the game's GUI state or in the simulation (engine) state and get the result back as JSON,
- explore the live API (`api.engine.system...`) and its signatures,
- search the shipped API type definitions,
- read the game log and reload the current save after changing a mod.

The mod only provides the connection. Nothing happens until a client connects.

It can be installed beside the original Lua Bridge: it has its own mod id (`lua_bridge_ud`), its own script events, its own files and its own server port (8766).

## How it talks to the game

Two files in `<Steam>\userdata\<your id>\3493540\local\towns_industries\`:

- `lua_bridge_ud_in.lua`: requests, written by the client
- `lua_bridge_ud_out.lua`: answers, written by the game

The game reads and writes them with `app.loadUserdata` and `app.saveUserdata`, which only accept folders the game knows; `towns_industries` is one. If there is no request file when a save loads, the mod writes an empty one, so the game log shows a single "cannot open ... lua_bridge_ud_in.lua: No such file" warning on the first load and none after that. Because it is the map editor's folder, the two files may show up in the map editor's list of saved towns and industries. They are harmless and can be deleted while the game is closed.

## Security

While the mod is enabled, any program running as you that can write to that folder can run Lua in your game. Enable the mod only while you are developing.

The mod option "Lua access for requests" controls what that Lua can reach:

- **Restricted** (default): hides `require`, `io`, `os.getenv`, `load` and `debug`. This stops accidents; it is not a security boundary, because the game API itself can still change or delete things (savegames, for example).
- **Full**: no restrictions on that Lua.

The MCP server listens on `127.0.0.1` only and requires a bearer token.

## Install the mod

This edition is not on mod.io. On Windows, from a copy of this repository:

```
powershell -ExecutionPolicy Bypass -File tools\install_windows.ps1
```

It copies the mod into the game's `staging_area` (`<Steam>\userdata\<your id>\3493540\local\staging_area\lua_bridge_ud`). Start the game, enable "Lua Bridge (Userdata Edition)" for your save (in the mod settings when loading or starting it), and load the save. The game log then shows `[lua_bridge_ud] watching towns_industries/lua_bridge_ud_in.lua`.

By hand: copy `mod.json`, `strings.json`, `_metadata\` and `content\` into that `staging_area\lua_bridge_ud` folder.

## The MCP server

Requirements: Python 3.10+ and [uv](https://docs.astral.sh/uv/) (it installs the server's dependencies on first run). Without uv: `pip install "mcp>=2,<3" uvicorn`.

The server runs as a small stdio proxy that your MCP client starts; the first proxy starts a shared background server (the only program that talks to the game), later ones reuse it, and it exits after 30 minutes without requests.

Print the configuration for your client:

```
uv run tools/lua_bridge_mcp.py --register-desktop    the "mcpServers" entry for a client configured by a JSON file
uv run tools/lua_bridge_mcp.py --register            a command-line registration command
```

Paste the printed entry into your client's MCP configuration and restart the client. The server's name is `lua-bridge`, so if you used the original Lua Bridge before, replace its entry (or see "Switching from the original Lua Bridge" below).

### Claude Desktop

1. Run `uv run tools/lua_bridge_mcp.py --register-desktop` from your copy of this repository. It prints an entry like:

   ```json
   {
     "mcpServers": {
       "lua-bridge": {
         "command": "uv",
         "args": ["run", "--script", "C:\\path\\to\\TF3MCP\\tools\\lua_bridge_mcp.py", "--stdio"]
       }
     }
   }
   ```

2. In Claude Desktop open Settings (from the Claude menu or tray icon), go to the Developer tab and choose Edit Config. This opens `claude_desktop_config.json` (on Windows in `%APPDATA%\Claude\`). Merge the `lua-bridge` entry into its `mcpServers` section, keeping any other servers that are already there.
3. Quit Claude Desktop completely (on Windows from the tray icon, not just the window) and start it again. The first start can take a few seconds while uv installs the server's dependencies.
4. Load a save with the mod enabled and ask Claude to check the Lua bridge status. It should report `connected: true`, the game build and the `towns_industries` folder.

### Claude Code

Run the command that `uv run tools/lua_bridge_mcp.py --register` prints. It looks like:

```
claude mcp add --scope user lua-bridge -- uv run --script C:\path\to\TF3MCP\tools\lua_bridge_mcp.py --stdio
```

Then start a new Claude Code session; `claude mcp list` shows `lua-bridge`. If the original Lua Bridge is registered under the same name, remove it first with `claude mcp remove lua-bridge`.

### Switching from the original Lua Bridge

If the original Lua Bridge's server is already set up in your client, you can switch without editing any configuration: the client runs whatever is at the registered path.

1. In the original bridge's `tools` folder, back up `lua_bridge_mcp.py` and `bridge_cli.py`.
2. Copy this repository's `tools/lua_bridge_mcp.py`, `tools/bridge_cli.py` and `tools/ud_files.py` into that folder.
3. Restart the client (fully quit Claude Desktop, or start a new Claude Code session).
4. In the game, enable "Lua Bridge (Userdata Edition)" for your save and untick the original Lua Bridge, which cannot read its files on these builds.

To go back, restore the two backed-up files and restart the client. The two editions use different ports (8765 and 8766), so a background server left over from the original does not get in the way.

Tools it offers:

| Tool | What it does |
|---|---|
| `lua_eval` | Run Lua in the `gui` state (about one frame, variables persist) or the `engine` state (about 0.4 s, variables do not persist reliably) |
| `lua_describe` | List what exists at a path such as `api.engine.system.lineSystem`, with native function signatures |
| `api_search` | Search the shipped `.d.tl` API definitions and their comments |
| `game_log` | Tail or grep the game's log |
| `status` | Connection state, access level, game build |
| `reload_game` | Destructive: refresh mods and reload the current save |

If your Steam library is not in its default location, set `TF3_INSTALL` to the game folder and `TF3_BRIDGE_DIR` to the `towns_industries` folder above.

## Command line

```
python tools/bridge_cli.py eval "api.engine.util.getPlayer()"
python tools/bridge_cli.py ping
```

The MCP server and the CLI both take the bridge lock (in `~/.config/lua-bridge-ud/`), so the CLI reports "bridge in use" while the server is running.

## Limits

- Lua is 5.2. Change the game only through `api.cmd`; commands run on the next simulation step.
- Engine-state evals run in whichever of the game's Lua states is free, so do not rely on variables surviving between calls.
- Results are capped (1 MiB for the GUI state, 256 KB for the engine state) and large values are cut by depth and item count.
- The mod reads the request file every 0.05 s while a client is active and every 0.5 s otherwise, so a round trip takes a frame or two longer than with the original.

The message format is described in [PROTOCOL.md](PROTOCOL.md). Development notes (tests, packaging) are in [CONTRIBUTING.md](CONTRIBUTING.md).

## Credits and licence

Lua Bridge is by sweetgiorni; this edition changes only how the messages travel. GPL-3.0, see [LICENSE](LICENSE).
