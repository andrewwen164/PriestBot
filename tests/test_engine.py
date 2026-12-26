"""Single decisions, one rule at a time."""
from dataclasses import replace

import pytest

from priestbot.config import Config
from priestbot.engine import ShadowEngine
from priestbot.protocol import ACTIONS, COOLDOWN_ACTIONS, State

KEYS = {a: "x" for a in ACTIONS}
FIGHT = State(hp=1, mana=1, target_hp=.9, target_exists=True, target_dead=False, target_attackable=True,
              combat=True, shadowform=True, shield=True)


def without(*names):
    return frozenset(COOLDOWN_ACTIONS) - set(names)


def decide(state, keys=KEYS, cfg=None, now=100.0, engine=None):
    return (engine or ShadowEngine(cfg or Config())).decide(state, keys, now)


@pytest.mark.parametrize("change, action", [
    ({}, "mind_blast"),
    ({"ready": without("mind_blast")}, "pain"),
    ({"mana": .25}, "pain"),
    ({"mana": .05}, "wand"),
    ({"target_hp": .19}, "wand"),
    ({"target_hp": .08}, "sw_death"),
    ({"target_hp": .08, "hp": .55}, "wand"),
    ({"hp": .45, "shield": None}, "shield"),
    ({"shield": None}, "shield"),
    ({"shield": None, "mana": .25}, "pain"),
    ({"shield": None, "target_hp": .19}, "wand"),
    ({"hp": .45, "ready": without("shield")}, "mind_blast"),
    ({"hp": .25, "ready": without("shield")}, "shadowform"),
    ({"hp": .25, "ready": without("shield"), "shadowform": None}, "heal"),
    ({"moving": True}, "pain"),
    ({"gcd": True}, None),
    ({"casting": True}, None),
    ({"channeling": True, "hp": .2}, None),
    ({"typing": True}, None),
    ({"target_hp": .1, "wanding": True, "ready": without("sw_death")}, None),
    ({"target_attackable": False}, "next_target"),
    ({"combat": False, "mana": .2}, "drink"),
    ({"combat": False, "mana": .2, "drinking": True}, None),
    ({"combat": False, "hp": .4, "drinking": True}, "food"),
    ({"combat": False, "shadowform": False}, "shadowform"),
    ({"combat": False, "shadowform": None, "shield": None}, "shield"),
])
def test_priority(change, action):
    assert decide(replace(FIGHT, **change)).action == action


def test_disabled_and_unbound_spells_are_skipped():
    assert decide(FIGHT, cfg=Config(disabled=["mind_blast"])).action == "pain"
    assert decide(FIGHT, keys={"mind_flay": "3"}).action == "mind_flay"
    assert decide(replace(FIGHT, mana=.2, target_hp=.1), keys={"mind_flay": "3"}).action == "mind_flay"


def test_one_press_until_the_game_reacts():
    e = ShadowEngine(Config())
    assert decide(FIGHT, engine=e).action == "mind_blast"
    e.pressed("mind_blast", FIGHT, 100.0)
    assert decide(FIGHT, engine=e, now=100.1).action is None
    assert decide(replace(FIGHT, gcd=True), engine=e, now=100.2).reason == "Global cooldown"
    # The cast ends together with the cooldown: the next spell goes out at once.
    done = replace(FIGHT, success="mind_blast", success_seq=1, ready=without("mind_blast"))
    assert decide(done, engine=e, now=101.6).action == "pain"


def test_failed_spell_is_retried_quickly():
    e = ShadowEngine(Config())
    decide(FIGHT, engine=e)
    e.pressed("mind_blast", FIGHT, 100.0)
    failed = replace(FIGHT, error="failed", error_seq=1)
    assert decide(failed, engine=e, now=100.1).action == "pain"
    assert decide(failed, engine=e, now=100.5).action == "mind_blast"


def test_pain_is_recast_when_it_ends_or_is_resisted():
    base = replace(FIGHT, ready=without("mind_blast", "devouring_plague"))
    e = ShadowEngine(Config())
    assert decide(base, engine=e).action == "pain"
    e.pressed("pain", base, 100.0)
    landed = replace(base, success="pain", success_seq=1)
    assert decide(landed, engine=e, now=101.5).action == "mind_flay"
    assert decide(replace(landed, target_hp=.8), engine=e, now=114).action == "mind_flay"
    assert decide(replace(landed, target_hp=.7), engine=e, now=125.6).action == "pain"
    e.pressed("pain", landed, 125.6)
    resisted = replace(landed, target_hp=.7, success_seq=2, error="resist", error_seq=1)
    assert decide(resisted, engine=e, now=127.2).action == "pain"


def test_out_of_range_pull_moves_on_to_another_target():
    e = ShadowEngine(Config())
    calm = replace(FIGHT, combat=False, target_hp=1.0, ready=without("shield"))
    assert decide(calm, engine=e).action == "mind_blast"
    e.pressed("mind_blast", calm, 100.0)
    assert decide(replace(calm, error="range", error_seq=1), engine=e, now=100.1).action == "next_target"


def test_facing_error_turns_and_death_stops():
    e = ShadowEngine(Config())
    decide(FIGHT, engine=e)
    e.pressed("mind_blast", FIGHT, 100.0)
    assert decide(replace(FIGHT, error="facing", error_seq=1), engine=e, now=100.1).action == "turn"
    assert decide(replace(FIGHT, player_dead=True)).stop


def test_gives_up_on_a_target_that_does_not_lose_health():
    e = ShadowEngine(Config())
    stuck = replace(FIGHT, ready=frozenset(), wanding=True)
    assert "next_target" in [decide(stuck, engine=e, now=100 + t).action for t in range(20)]


def test_shadowform_is_not_toggled_off_by_a_late_update():
    e = ShadowEngine(Config())
    calm = replace(FIGHT, combat=False, shadowform=False)
    assert decide(calm, engine=e).action == "shadowform"
    e.pressed("shadowform", calm, 100.0)
    late = replace(calm, success="shadowform", success_seq=1)
    assert decide(late, engine=e, now=101.6).action != "shadowform"


@pytest.mark.parametrize("change, action", [
    ({"attackers": 2}, "psychic_scream"),
    ({"attackers": 2, "near": 1}, "mind_blast"),
    ({"attackers": 1}, "mind_blast"),
    ({"attackers": 3, "hp": .8}, "mind_blast"),
])
def test_fear_only_when_several_enemies_attack(change, action):
    state = replace(FIGHT, **{"hp": .6, **change})
    assert decide(state).action == action
    assert decide(state, cfg=Config(scream=False)).action == "mind_blast"


def test_an_attacker_comes_before_a_new_enemy():
    e = ShadowEngine(Config())
    new = replace(FIGHT, target_on_me=False, attackers=1)
    assert "attacks you" in decide(new, engine=e).reason
    assert decide(new, engine=e, now=102).action == "next_target"
    assert decide(replace(new, target_seq=1, target_on_me=True), engine=e, now=102.2).action == "mind_blast"


def test_stat_food_is_not_wasted_if_it_gives_no_buff():
    e = ShadowEngine(Config(stat_food=True))
    calm = State(1, 1, 0, shadowform=True, inner_fire=True, fortitude=True, well_fed=False)
    eaten = 0
    for second in range(600):
        eating = second - e.fed_at < 10
        d = decide(replace(calm, eating=eating), keys={"food": "2"}, engine=e, now=float(second))
        if d.action == "food":
            e.pressed("food", calm, float(second))
            eaten += 1
        if d.stop:
            break
    assert eaten == 2


def test_mind_flay_is_not_repeated_out_of_range():
    e = ShadowEngine(Config())
    busy = replace(FIGHT, ready=without("mind_blast", "devouring_plague"))
    decide(busy, engine=e, now=99.0)
    e.pain_until = 1000
    e.pressed("mind_flay", busy, 100.0)
    far = replace(busy, error="range", error_seq=1)
    assert [decide(far, engine=e, now=now).action for now in (100.1, 103.0, 109.0)] == ["wand"] * 3


def test_looks_at_once_for_another_attacker():
    e = ShadowEngine(Config())
    decide(FIGHT, engine=e)
    alone = replace(FIGHT, target_exists=False, target_dead=None, target_attackable=None, target_hp=0, attackers=1)
    decide(alone, engine=e, now=100.1)
    assert decide(alone, engine=e, now=100.7).action == "next_target"


def test_walks_a_little_into_range():
    e = ShadowEngine(Config(), look=lambda: 0.0)
    keys = {**KEYS, "turn": "a", "turn_left": "b", "forward": "w"}
    far = replace(FIGHT, combat=False, target_hp=1, in_range=False)
    near = replace(far, in_range=True)
    for now in (100.0, 100.4, 100.8):
        d = decide(far, keys, engine=e, now=now)
    assert d.walk
    assert decide(near, keys, engine=e, now=101.0).walk
    assert not decide(near, keys, engine=e, now=101.4).walk


def test_the_shield_goes_up_before_mind_flay_at_full_health():
    """Seen in a real recording: hits came through while the health bar still showed 100%."""
    e = ShadowEngine(Config())
    e.shielded_at = 90.0
    busy = replace(FIGHT, ready=without("mind_blast", "devouring_plague", "pain"), hp=1.0, shield=None)
    assert decide(busy, engine=e, now=100.0).action == "mind_flay"
    assert decide(busy, engine=e, now=105.5).action == "shield"


def test_the_shield_goes_up_when_an_enemy_attacks_first():
    e = ShadowEngine(Config())
    assert decide(replace(FIGHT, shield=None), engine=e).action == "shield"


NEXT_ATTACKER = replace(FIGHT, target_hp=1.0, target_seq=5, attackers=1, near=0)


def test_an_attacker_that_is_still_far_away_is_kept():
    """Seen in a real recording: it was passed over, was the only enemy, and was never fought."""
    e = ShadowEngine(Config())
    decide(replace(NEXT_ATTACKER, target_exists=False, target_seq=4), engine=e, now=99.0)
    coming = replace(NEXT_ATTACKER, in_range=False, target_on_me=True)
    decide(coming, engine=e, now=100.0)
    assert decide(replace(coming, in_range=True), engine=e, now=101.0).action == "mind_blast"


@pytest.mark.parametrize("on_me", [None, False])
def test_a_passed_over_target_is_fought_when_there_is_no_other(on_me):
    e = ShadowEngine(Config())
    decide(replace(NEXT_ATTACKER, target_exists=False, target_seq=4), engine=e, now=99.0)
    decide(replace(NEXT_ATTACKER, in_range=False, target_on_me=on_me), engine=e, now=100.0)
    close = replace(NEXT_ATTACKER, in_range=True, target_on_me=True, near=1)
    decisions = [decide(close, engine=e, now=100.5 + i / 10) for i in range(30)]
    assert not any(d.action == "turn" for d in decisions)
    assert decisions[-1].action == "mind_blast"


@pytest.mark.parametrize("hp, killed", [(.8, False), (.1, True)])
def test_a_target_that_was_only_deselected_is_not_a_kill(hp, killed):
    e = ShadowEngine(Config())
    decide(replace(FIGHT, target_hp=hp), engine=e)
    e.pulled = True
    decide(replace(FIGHT, target_exists=False, target_dead=None, target_hp=0, target_seq=1), engine=e, now=100.1)
    assert e.looter.waiting is killed
