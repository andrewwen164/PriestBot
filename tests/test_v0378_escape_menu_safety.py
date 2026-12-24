"""Regression: on no target, Escape opens WoW's game menu.

All automated target clearing requires a one-purpose WoW /cleartarget macro.
In particular, old persisted Escape keybinds must *never* reach Win32 input.
"""
import pytest

from priestbot.config import Config
from priestbot.keybindings import unsafe_clear_target_binding, validate_bindings
from priestbot import input_control


def test_new_default_uses_non_escape_macro_key():
    assert Config().keys['clear_target'] == 'shift+f12'
    assert not unsafe_clear_target_binding(Config().keys['clear_target'])
    assert validate_bindings(Config().keys)['clear_target'] == 'shift+f12'


def test_legacy_saved_escape_is_preserved_but_cannot_be_sent(monkeypatch):
    cfg = Config.from_dict({'keys': {'clear_target': 'esc'}})
    assert cfg.keys['clear_target'] == 'esc'  # updater does not claim macro exists
    keys = []
    monkeypatch.setattr(input_control, 'press_game_key', lambda *a: keys.append(('foreground', a)))
    from priestbot import background_input
    monkeypatch.setattr(background_input, 'post_game_key', lambda *a, **k: keys.append(('background', a)))
    for background in (False, True):
        with pytest.raises(RuntimeError, match='UNSAFE CLEAR TARGET'):
            input_control.dispatch_game_action('clear_target', cfg, background=background)
    assert keys == []


@pytest.mark.parametrize('binding', ['esc', 'shift+esc', 'ctrl+esc', 'alt+esc'])
def test_menu_keys_are_rejected_in_ui_and_runtime(binding, monkeypatch):
    assert unsafe_clear_target_binding(binding)
    with pytest.raises(ValueError, match='not Escape'):
        validate_bindings({**Config().keys, 'clear_target': binding})
    cfg = Config(); cfg.keys['clear_target'] = binding
    monkeypatch.setattr(input_control, 'press_game_key', lambda *a: pytest.fail('escape dispatched'))
    with pytest.raises(RuntimeError, match='UNSAFE CLEAR TARGET'):
        input_control.dispatch_game_action('clear_target', cfg)


def test_safe_macro_key_is_dispatched_once(monkeypatch):
    cfg = Config()
    seen = []
    monkeypatch.setattr(input_control, 'press_game_key', lambda key, allowed: seen.append(key))
    input_control.dispatch_game_action('clear_target', cfg)
    assert seen == ['shift+f12']


def test_non_clear_target_unaffected(monkeypatch):
    cfg = Config.from_dict({'keys': {'clear_target':'esc'}})
    seen = []
    monkeypatch.setattr(input_control, 'press_game_key', lambda key, allowed: seen.append(key))
    input_control.dispatch_game_action('next_target', cfg)
    assert seen == ['tab']
