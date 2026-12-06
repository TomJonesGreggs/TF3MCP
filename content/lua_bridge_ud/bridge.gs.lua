-- Bridge game script. Its resource name (lua_bridge_ud::/lua_bridge_ud/bridge.gs) identifies it in saves:
-- never rename or move this file. It keeps no saved state.
function data()
	return {
		guiUpdateScript = { fileName = "bridge.script@guiUpdate" },
		-- engine side: requests arrive as script events, answers go back through the game script state
		updateScript = { fileName = "bridge.script@update" },
		handleEventScript = { fileName = "bridge.script@handleEvent" },
	}
end
