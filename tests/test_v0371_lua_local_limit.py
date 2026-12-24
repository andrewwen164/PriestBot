"""Regression for PriestBridge's Lua 200-local main-chunk compile limit.

WoW reports a hard failure near the semantic event registration when the addon
top-level chunk accumulates too many local variables. This test compiles Lua
source when a Lua compiler is installed; WoW runtime behavior is tested live.
"""

import ctypes
import ctypes.util
from pathlib import Path
import shutil
import subprocess

import pytest


ADDON = Path(__file__).resolve().parents[1] / 'addons' / 'PriestBridge' / 'PriestBridge.lua'


def test_semantics_locals_are_isolated_from_addon_main_chunk():
    source = ADDON.read_text(encoding='utf-8')
    assert '(function()\nlocal semSeq=0' in source
    assert "end)();\n\n\n-- v0.27+: selected-target nameplate vision marker" in source
    assert "SEM:SetScript('OnEvent',function(_, event, ...) semanticEvent(event, ...) end)" in source
    assert "SEM:SetScript('OnUpdate',function(_,dt)" in source
    assert 'local previousPriestBridgeSlash = SlashCmdList.PRIESTBRIDGE' in source


def test_priestbridge_compiles_without_lua_local_limit_error():
    luac = (shutil.which('luac5.1') or shutil.which('luac') or
            shutil.which('luac5.4'))
    if luac:
        result = subprocess.run([luac, '-p', str(ADDON)], capture_output=True,
                                text=True, check=False)
        assert result.returncode == 0, result.stderr
        return

    library_name = ctypes.util.find_library('lua5.4')
    if not library_name:
        pytest.skip('No Lua compiler or Lua 5.4 shared library on this system')
    lua = ctypes.CDLL(library_name)
    lua.luaL_newstate.restype = ctypes.c_void_p
    lua.luaL_loadfilex.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p]
    lua.luaL_loadfilex.restype = ctypes.c_int
    lua.lua_tolstring.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
    lua.lua_tolstring.restype = ctypes.c_char_p
    lua.lua_close.argtypes = [ctypes.c_void_p]
    state = lua.luaL_newstate()
    assert state, 'Lua interpreter allocation failed'
    try:
        status = lua.luaL_loadfilex(state, str(ADDON).encode('utf-8'), None)
        assert status == 0, (lua.lua_tolstring(state, -1, None) or b'unknown').decode()
    finally:
        lua.lua_close(state)
