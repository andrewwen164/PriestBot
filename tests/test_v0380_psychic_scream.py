"""Regression coverage for v0.38.0: 55% Heal, opt-in melee-range fear."""
from dataclasses import replace
from unittest.mock import Mock

import pytest

from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine, CAST_ACTIONS
from priestbot.input_control import dispatch_game_action
from priestbot.keybindings import validate_bindings


def cfg(**kwargs):
    base = Config(use_psychic_scream=True, use_shield=False,
                  use_heal=True, main_damage='wand', action_delay_s=.1)
    for k, v in kwargs.items():
        setattr(base, k, v)
    return base


def threat(**kwargs):
    return replace(Observation(hp=.62, mana=.90, target_hp=.80,
                               target_exists=True, target_dead=False,
                               target_attacking=True, target_seq=1,
                               mobs_attacking=2, mobs_engaged=2,
                               mobs_near8=2, mobs_visible=2,
                               player_in_combat=True, gcd_active=False,
                               shield_aura='present', pain_aura='present',
                               casting=False), **kwargs)


def test_default_opt_out_and_no_unintentional_spell():
    c=Config(use_shield=False, main_damage='wand')
    assert c.use_psychic_scream is False
    assert PriestEngine(c).update(threat(), 0).action != 'psychic_scream'
    assert 'psychic_scream' in CAST_ACTIONS


def test_scream_when_two_attackers_verified_in_melee_radius():
    e=PriestEngine(cfg())
    d=e.update(threat(),0)
    assert d.action == 'psychic_scream', d
    assert 'verified attackers' in d.reason
    assert e.last_psychic_scream == 0


@pytest.mark.parametrize('changes', [
    {'mobs_attacking':None}, {'mobs_attacking':1}, {'mobs_engaged':None},
    {'mobs_near8':None}, {'mobs_near8':1}, {'player_in_combat':None},
    {'player_in_combat':False}, {'casting':True}, {'mana':.20},
    {'hp':.66}, {'mobs_attacking':True}, {'mobs_near8':True},
])
def test_fear_requires_verified_local_attackers_and_spell_readiness(changes):
    e=PriestEngine(cfg())
    d=e.update(threat(**changes),0)
    assert d.action != 'psychic_scream', (changes,d)


def test_visible_unengaged_mobs_do_not_trigger_fear():
    e=PriestEngine(cfg())
    d=e.update(threat(mobs_visible=9, mobs_engaged=0, mobs_attacking=0, mobs_near8=0), 0)
    assert d.action != 'psychic_scream'


def test_scream_waits_for_gcd_and_does_not_consume_cooldown_when_blocked():
    e=PriestEngine(cfg())
    assert e.update(threat(gcd_active=True),0).action is None
    assert e.last_psychic_scream == float('-inf')
    assert e.update(threat(gcd_active=False),1.6).action == 'psychic_scream'


def test_scream_has_bounded_no_blind_retry_on_unknown_success():
    e=PriestEngine(cfg())
    assert e.update(threat(),0).action == 'psychic_scream'
    assert e.update(threat(),2).action != 'psychic_scream'
    assert e.update(threat(),31.0).action != 'psychic_scream'
    assert e.update(threat(),31.51).action == 'psychic_scream'


def test_stop_wand_before_scream_has_gcd_handoff():
    e=PriestEngine(cfg(stop_wand_before_heal=True))
    e.wand_active = True
    assert e.update(threat(),0).action == 'stop_wand'
    assert e.update(threat(),.9).action is None
    assert e.update(threat(),1.7).action == 'psychic_scream'


def test_multi_attacker_count_no_longer_raises_heal_threshold():
    c=cfg(use_psychic_scream=False)
    assert c.heal_below == .55
    assert PriestEngine(c)._heal_threshold(threat(hp=.75), 3) == .55
    assert PriestEngine(c).update(threat(hp=.75, mobs_attacking=3, mobs_engaged=3),0).action != 'heal'
    assert PriestEngine(c).update(threat(hp=.54, mobs_attacking=3, mobs_engaged=3),0).action == 'heal'


def test_old_config_migrates_default_but_preserves_custom_values():
    c=Config.from_dict({'heal_below':.60,'multi_mob_heal_below':.78,
                        'keys':{'psychic_scream':'shift+8','shield':'shift+e'}})
    assert c.heal_below == .55
    assert c.multi_mob_heal_below == .55
    assert c.keys['shield'] == 'shift+e'
    assert c.keys['psychic_scream'] == 'shift+8'
    assert Config.from_dict({'heal_below':.52}).heal_below == .52
    assert Config.from_dict({'use_psychic_scream':'yes'}).use_psychic_scream is False
    assert Config.from_dict({'use_psychic_scream':True}).use_psychic_scream is True


def test_upgrade_assigns_non_conflicting_scream_binding():
    old = dict(Config().keys)
    old.pop('psychic_scream')
    old['stop_wand'] = 'shift+8'
    c=Config.from_dict({'keys':old})
    assert c.keys['psychic_scream'] == 'shift+9'
    assert validate_bindings(c.keys)['psychic_scream'] == 'shift+9'
    assert c.use_psychic_scream is False


def test_psychic_scream_dispatch_uses_single_bound_key(monkeypatch):
    from priestbot import input_control
    sent=[]
    monkeypatch.setattr(input_control,'press_game_key',lambda key,allowed:sent.append(key))
    c=cfg()
    dispatch_game_action('psychic_scream',c)
    assert sent==[c.keys['psychic_scream']]


def test_issued_fear_does_not_claim_a_success_event():
    e=PriestEngine(cfg())
    assert e.update(threat(),0).action=='psychic_scream'
    assert e.confirmed_shield_until == float('-inf')
    assert e.last_confirmed_spell is None


def test_pending_heal_is_not_interrupted_by_new_fear():
    e=PriestEngine(cfg())
    e.heal_pending=True
    assert e.update(threat(hp=.53),0).action != 'psychic_scream'
