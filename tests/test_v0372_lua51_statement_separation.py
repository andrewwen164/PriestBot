"""Lua 5.1 rejects adjacent IIFE statements without a semicolon separator.

Lua 5.4's parser permits the v0.37.1 source, so a 5.4-only compile test did
not catch the WoW client's `ambiguous syntax` error near the next `(function()`.
"""

from pathlib import Path
import re


ADDON = Path(__file__).resolve().parents[1] / 'addons' / 'PriestBridge' / 'PriestBridge.lua'


def test_adjacent_parenthesized_initializers_have_statement_separator():
    source = ADDON.read_text(encoding='utf-8')
    # Lua 5.1 reports `ambiguous syntax (function call x new statement)` when
    # a parenthesized expression starts after an unterminated function call.
    assert not re.search(r'end\)\(\)\s*(?:--[^\n]*\n\s*)*\(', source)
    assert 'end)();\n\n\n-- v0.27+: selected-target nameplate vision marker' in source


def test_semantic_and_vision_callbacks_still_both_install():
    source = ADDON.read_text(encoding='utf-8')
    assert "SEM:SetScript('OnEvent',function(_, event, ...) semanticEvent(event, ...) end)" in source
    assert "SEM:SetScript('OnUpdate',function(_,dt)" in source
    assert "VISION:SetScript('OnEvent'," in source
    assert "SlashCmdList.PRIESTBRIDGE=function(msg)" in source
