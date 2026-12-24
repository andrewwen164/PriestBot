"""Pushback-aware cast watchdog and optional out-of-combat Priest upkeep."""
import numpy as np

from priestbot.bridge import decode_bridge, describe_last_marker
from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine
from priestbot.keybindings import validate_bindings
from test_v08_aura_success import panel_v08, STATE_COLORS


def obs(hp=1, mana=1, target=0, **kwargs):
    return Observation(hp, mana, target, **kwargs)


def test_pushback_uses_long_watchdog_even_when_cast_flag_flickers():
    engine = PriestEngine(Config(use_pain=False, main_damage='wand'))
    assert engine.update(obs(hp=.55, target=.8, casting=False), 0).action == 'heal'
    assert engine.update(obs(hp=.55, target=.8, casting=True), 2.0).action is None
    assert engine.update(obs(hp=.55, target=.8, casting=False), 3.4).action is None
    assert engine.update(obs(hp=.55, target=.8, casting=False), 5.2).action is None
    assert engine.update(obs(hp=.55, target=.8, casting=True), 6.6).action is None
    # Keep respecting a real casting flag even after the fallback expires.
    assert engine.update(obs(hp=.75, target=.8, casting=False), 7.1).action == 'wand'


def test_confirmed_heal_releases_watchdog_but_renew_does_not():
    engine = PriestEngine(Config(use_pain=False, main_damage='wand'))
    assert engine.update(obs(hp=.55, target=.8, success_seq=0), 0).action == 'heal'
    assert engine.update(obs(hp=.9, target=.8, success_seq=1, success_spell='renew'), 3).action is None
    assert engine.update(obs(hp=.9, target=.8, success_seq=2, success_spell='heal'), 4.1).action == 'wand'


def test_prep_buffs_disabled_by_default_and_enabled_priority():
    assert not Config().use_fortitude and not Config().use_inner_fire
    cfg = Config(use_fortitude=True, use_inner_fire=True, use_shield=True)
    engine = PriestEngine(cfg)
    assert engine.update(obs(fortitude_aura='absent', inner_fire_aura='absent'), 0).action == 'fortitude'
    assert engine.update(obs(fortitude_aura='present', inner_fire_aura='absent'), 2).action == 'inner_fire'
    assert engine.update(obs(fortitude_aura='present', inner_fire_aura='present'), 4).action == 'shield'
    assert engine.update(obs(fortitude_aura='present', inner_fire_aura='present', shield_aura='present'), 6).action == 'next_target'


def test_buffs_never_interrupt_combat_and_avoid_blind_refresh():
    cfg = Config(use_fortitude=True, use_inner_fire=True, use_shield=False,
                 use_pain=False, main_damage='wand')
    engine = PriestEngine(cfg)
    assert engine.update(obs(target=1, fortitude_aura='absent', inner_fire_aura='absent'), 0).action == 'wand'
    # New pull ends. Both auras are unknown: cast once on first prep.
    assert engine.update(obs(target_exists=False, fortitude_aura='unknown', inner_fire_aura='unknown'), 2).action == 'fortitude'
    assert engine.update(obs(fortitude_aura='estimated', inner_fire_aura='unknown'), 4).action == 'inner_fire'
    assert engine.update(obs(fortitude_aura='estimated', inner_fire_aura='estimated'), 6).action == 'next_target'
    assert engine.update(obs(fortitude_aura='absent', inner_fire_aura='absent'), 8).action == 'next_target'


def test_out_of_combat_absence_overrides_cast_timer_after_retry_guard():
    cfg = Config(use_fortitude=True, use_inner_fire=False, use_pain=False,
                 use_shield=False, main_damage='wand')
    engine = PriestEngine(cfg)
    assert engine.update(obs(fortitude_aura='absent', success_seq=0), 0).action == 'fortitude'
    engine.update(obs(target=1, success_spell='fortitude', success_seq=1), 2)
    assert engine.confirmed_fortitude_until > 1000
    engine.update(obs(target=0, target_exists=False, fortitude_aura='absent', success_seq=1), 3)
    assert engine.update(obs(target=0, target_exists=False, fortitude_aura='absent', success_seq=1), 5).action != 'fortitude'
    # A completed pull resets the prep window; the out-of-combat missing buff
    # should be restored despite a nominal 30-minute estimate.
    engine.update(obs(target=1, fortitude_aura='unknown', success_seq=1), 8)
    assert engine.update(obs(target=0, target_exists=False, fortitude_aura='absent', success_seq=1), 10).action == 'fortitude'


def test_low_mana_delays_buffs_to_preserve_heal_reserve():
    engine = PriestEngine(Config(use_fortitude=True, use_inner_fire=True,
                                 use_heal=False, use_shield=False, use_pain=False))
    assert engine.update(obs(mana=.49, fortitude_aura='absent', inner_fire_aura='absent'), 0).action == 'next_target'


def test_migrates_old_default_and_keeps_custom_keys_and_heal_duration():
    assert Config.from_dict({'heal_cast_fallback_s': 3.2}).heal_cast_fallback_s == 6.5
    assert Config.from_dict({'heal_cast_fallback_s': 8.0}).heal_cast_fallback_s == 8.0
    old = Config().keys.copy()
    old.pop('fortitude')
    old.pop('inner_fire')
    old['shield'] = 'shift+1'
    old['heal'] = 'shift+2'
    updated = Config.from_dict({'keys': old})
    assert updated.keys['shield'] == 'shift+1'
    assert updated.keys['heal'] == 'shift+2'
    assert updated.keys['fortitude'] != updated.keys['shield']
    assert updated.keys['inner_fire'] != updated.keys['heal']
    assert validate_bindings(updated.keys)


def test_new_optical_self_buff_tiles_and_legacy_compatibility():
    image = panel_v08(shield='unknown', pain='unknown', seq=3)
    # Old v0.8 readers have no sidecar, so absent buff telemetry stays None.
    old = decode_bridge(image).observation
    assert old.fortitude_aura is None and old.inner_fire_aura is None
    image[60+84:60+92, 70+160:70+168] = (51, 153, 230)
    image[60+84:60+94, 70+176:70+186] = STATE_COLORS['absent']
    image[60+84:60+94, 70+192:70+202] = STATE_COLORS['estimated']
    # panel_v08's helper uses a 160px intermediate, so add a wider canvas.
    # The right-side sample is now fully inside the game image.
    current = decode_bridge(image).observation
    assert current.fortitude_aura == 'absent'
    assert current.inner_fire_aura == 'estimated'


def test_lost_marker_diagnostic_samples_only_pixels_at_old_location():
    class Screen:
        def grab(self, region):
            assert region == {'left': 100, 'top': 40, 'width': 45, 'height': 11}
            # BGRA, like mss, sampled in a tiny bounding rectangle.
            canvas = np.zeros((11, 45, 4), dtype=np.uint8)
            canvas[6, 6] = (255, 0, 255, 255)  # magenta RGB
            canvas[6, 22] = (255, 255, 0, 255)  # cyan RGB
            canvas[6, 38] = (0, 255, 255, 255)  # yellow RGB
            return canvas

    message = describe_last_marker(Screen(), 100, 40, 1.0)
    assert 'M=(255,0,255)' in message
    assert 'C=(0,255,255)' in message
    assert 'Y=(255,255,0)' in message
