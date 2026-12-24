"""v0.37.6: hostile threat triage and cautious, trail-only defensive kiting."""
from dataclasses import replace
from math import pi
from unittest.mock import Mock

import pytest

from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine
from priestbot.input_control import dispatch_game_action
from priestbot.patrol import PatrolNavigator, Pose, safe_kite_strafe


def config(**changes):
    cfg = Config(use_shield=True, use_heal=True, use_pain=True,
                 main_damage='mind_blast_wand', action_delay_s=.1,
                 stop_wand_before_heal=False)
    for name, value in changes.items():
        setattr(cfg, name, value)
    return cfg


def hostile(**changes):
    return replace(Observation(.90, .91, .95,
                               target_exists=True, target_dead=False,
                               target_seq=1, target_attacking=True,
                               pain_aura='absent', shield_aura='absent',
                               mobs_attacking=2, mobs_engaged=2, mobs_near8=2,
                               player_in_combat=True, gcd_active=False,
                               casting=False), **changes)


def route(sign=1):
    # At (4,0), facing north (WoW 90°), strafe-left points backwards
    # along the eastbound patrol. Also test reversed facing calibration.
    return dict(mode='ping_pong', map_id=1, heading_sign=sign,
                heading_offset=(0.0 if sign == 1 else pi), verified_walk=True,
                points=[dict(x=float(x), y=0., facing=0., map_id=1)
                        for x in (0, 2, 4, 6, 8, 10)])


def navigation(sign=1):
    nav=PatrolNavigator(route(sign))
    nav.index=3
    nav.direction=1
    return nav


def test_early_multimob_shield_at_90_percent_not_delayed_until_60():
    engine = PriestEngine(config())
    result = engine.update(hostile(), 0)
    assert result.action == 'shield'
    assert 'MULTI-AGGRO' in result.reason
    assert engine.heal_shield_attempts == 1
    assert engine.multi_mob_recovery_until == 30


def test_two_mobs_do_not_heal_at_75_percent_with_shield_present():
    engine = PriestEngine(config())
    obs = hostile(hp=.75, shield_aura='present')
    result = engine.update(obs, 0)
    assert result.action == 'pain', result
    assert not engine.heal_pending


def test_three_mobs_have_same_55_percent_heal_threshold_as_two():
    obs = hostile(hp=.84, shield_aura='present', mobs_attacking=3, mobs_engaged=3)
    assert PriestEngine(config()).update(obs, 0).action == 'pain'
    assert PriestEngine(config()).update(replace(obs, mobs_attacking=2, mobs_engaged=2), 0).action == 'pain'
    assert PriestEngine(config()).update(replace(obs, hp=.54), 0).action == 'heal'


def test_unknown_mobs_and_nameplates_alone_do_not_fake_two_attackers():
    engine = PriestEngine(config())
    obs = hostile(hp=.85, mobs_attacking=None, mobs_engaged=None, mobs_visible=9,
                  mobs_near8=9, target_attacking=None)
    assert engine._multi_pressure(obs) == 0
    assert engine.update(obs, 0).action == 'next_target'  # no false multi-aggro defense
    assert engine.multi_mob_recovery_until == float('-inf')


def test_verified_target_attacker_stays_selected_in_multimob_pull():
    e = PriestEngine(config(use_shield=False))
    result = e.update(hostile(hp=.92, pain_aura='present', shield_aura='present'), 0)
    assert result.action == 'wand', result
    assert e.aggro_tab_pending is None


def test_multi_aggro_avoids_casted_mind_blast_but_disabled_flag_retains_it():
    obs = hostile(hp=1., pain_aura='present', shield_aura='present')
    assert PriestEngine(config()).update(obs, 0).action == 'wand'
    assert PriestEngine(config(multi_mob_defense_enabled=False)).update(obs, 0).action == 'mind_blast'


def test_casting_not_interrupted_to_avoid_more_pushback():
    e=PriestEngine(config())
    result=e.update(hostile(hp=.70, casting=True), 0)
    assert result.action is None and 'Casting' in result.reason


def test_protective_stop_wand_macro_opt_in_precedes_multimob_shield():
    e = PriestEngine(config(stop_wand_before_heal=True))
    e.wand_active = True
    result = e.update(hostile(hp=.79), 0)
    assert result.action == 'stop_wand', result
    assert e.update(hostile(hp=.74), .9).action is None
    assert e.update(hostile(hp=.74), 1.7).action == 'shield'


def test_post_multimob_recovery_blocks_immediate_new_pull():
    e = PriestEngine(config(use_shield=False, use_heal=False))
    e.update(hostile(hp=.94, mana=.90, pain_aura='present'), 0)
    no_target=Observation(.86, .93, 0., target_exists=False,
                          target_dead=None, target_seq=2,
                          player_in_combat=False, mobs_attacking=0, mobs_engaged=0)
    result=e.update(no_target, 2.0)
    assert result.action is None and 'RECOVERY' in result.reason, result


def test_config_migrates_and_rejects_malformed_flags():
    c=Config.from_dict({'multi_mob_defense_enabled':'false',
                        'defensive_kiting_enabled':'true',
                        'multi_mob_heal_below':42})
    assert c.multi_mob_defense_enabled is True
    assert c.defensive_kiting_enabled is False
    assert c.multi_mob_heal_below == .55


def test_kite_strafe_tracks_verified_path_and_rejects_off_route():
    nav=navigation()
    assert safe_kite_strafe(nav, Pose(4., 0., 1, pi / 2, 3)) == 'strafe_left'
    assert safe_kite_strafe(nav, Pose(4., 2.5, 1, pi / 2, 3)) is None
    assert safe_kite_strafe(nav, Pose(4., 0., 2, pi / 2, 3)) is None
    nav.recovery_index=2
    assert safe_kite_strafe(nav, Pose(4., 0., 1, pi / 2, 3)) is None


def test_kite_respects_reversed_wow_facing_calibration():
    nav=navigation(sign=-1)
    # Reversed game yaw changes which strafe key moves backwards on the same trail.
    assert safe_kite_strafe(nav, Pose(4., 0., 1, pi/2, 3)) == 'strafe_right'


def test_opt_in_kite_after_shield_and_dot_and_no_cast():
    c=config(defensive_kiting_enabled=True, enable_patrol=True, patrol_route=route())
    e=PriestEngine(c)
    e.patrol_nav=navigation()
    obs=hostile(hp=.89, shield_aura='present', pain_aura='present',
                player_world_x=4., player_world_y=0., player_world_map=1,
                player_world_facing=pi/2, position_tick=4)
    result=e.update(obs, 0.)
    assert result.action == 'strafe_left', result
    assert result.duration_s == .24
    assert e.kite_pulses == 1
    e2=PriestEngine(config(enable_patrol=True, patrol_route=route()))
    e2.patrol_nav=navigation()
    assert e2.update(obs, 0.).action != 'strafe_left'


def test_kite_motor_bounded_and_uses_user_configured_demo_strafe(monkeypatch):
    from priestbot import input_control
    sent=[]
    monkeypatch.setattr(input_control, 'hold_game_key',
                        lambda key, allowed, *, seconds, cancelled=None:
                        sent.append((key, seconds)))
    c=config(defensive_kiting_enabled=True)
    c.learning_demo_keys['strafe_left']='shift+q'
    dispatch_game_action('strafe_left', c, duration_s=.24)
    assert sent==[('shift+q', .24)]
    with pytest.raises(RuntimeError, match='foreground'):
        dispatch_game_action('strafe_left', c, duration_s=.24, background=True)


def test_multi_attacker_is_not_discarded_for_unknown_or_denied_tap():
    cfg=config(enable_patrol=True, use_shield=False, patrol_route=route())
    for tap in (None, True):
        e=PriestEngine(cfg)
        decision=e.update(hostile(hp=.92, tap_denied=tap, pain_aura='present',
                                  shield_aura='present'), 0)
        assert decision.action == 'wand', decision


def test_multimob_risk_survives_telemetry_flicker_for_short_window():
    e=PriestEngine(config())
    e.update(hostile(hp=.91, shield_aura='present'), 0)
    fading=hostile(hp=.54, shield_aura='present',
                   mobs_attacking=None, mobs_engaged=None, player_in_combat=True)
    assert e.update(fading, 1.9).action == 'heal'
    # Grace ends; normal single-target Heal threshold resumes.
    e2=PriestEngine(config())
    e2.update(hostile(hp=.91, shield_aura='present'), 0)
    assert e2._heal_threshold(fading, e2._multi_pressure(fading)) == .55
