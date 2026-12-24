"""v0.33.2 supervised safety: automatically recorded ping-pong trail,
attacking-mob priority, and wand/GCD-protected Shield-before-Heal.
"""
import math
from pathlib import Path

import numpy as np
import pytest

from priestbot.bridge import _target_attacking, _status
from priestbot.config import Config
from priestbot.engine import Observation, PriestEngine
from priestbot.patrol import (Pose, PatrolNavigator, append_trail_sample,
                              finish_two_point_route, validate_route)


def walked_route(length=15):
    samples=[]
    samples=append_trail_sample(samples,Pose(0,0,1,0,0))
    samples=append_trail_sample(samples,Pose(3,0,1,0,1))
    samples=append_trail_sample(samples,Pose(6,0,1,0,2))
    samples=append_trail_sample(samples,Pose(9,3,1,math.pi/4,3))
    samples=append_trail_sample(samples,Pose(9,6,1,math.pi/2,4))
    n=5
    for y in range(9,length+1,3):
        samples=append_trail_sample(samples,Pose(9,y,1,math.pi/2,n))
        n+=1
    return finish_two_point_route(samples,Pose(9,length,1,math.pi/2,n))


def test_two_clicked_endpoints_record_all_intervening_points_and_no_radius():
    route=walked_route(150)
    assert route['mode']=='ping_pong'
    assert validate_route(route)
    assert len(route['points'])>30
    assert route['points'][0]['x']==0
    assert route['points'][-1]['y']==150
    assert route['heading_sign']==1


def test_pingpong_reverses_at_end_then_at_start_forever():
    route=walked_route()
    nav=PatrolNavigator(route)
    nav.decide(Pose(0,0,1,0,1),1)
    assert nav.index==1 and nav.direction==1
    tick=2
    for point in route['points'][1:]:
        nav.decide(Pose(point['x'],point['y'],1,point['facing'],tick),tick)
        tick+=1
    assert nav.index==len(route['points'])-2
    assert nav.direction==-1
    for point in route['points'][-2::-1]:
        nav.decide(Pose(point['x'],point['y'],1,point['facing'],tick),tick)
        tick+=1
    assert nav.index==1 and nav.direction==1


def test_two_point_recording_rejects_telemetry_jumps_and_cross_map():
    points=append_trail_sample([],Pose(0,0,1,0,1))
    with pytest.raises(ValueError,match='jumped'):
        append_trail_sample(points,Pose(100,0,1,0,2))
    with pytest.raises(ValueError,match='Map changed'):
        append_trail_sample(points,Pose(1,0,2,0,3))


def test_ambiguous_straight_walk_fails_heading_calibration():
    points=[]
    for n in range(6):
        points=append_trail_sample(points,Pose(n*3,0,1,0,n))
    with pytest.raises(ValueError,match='ambiguous'):
        finish_two_point_route(points,Pose(17,0,1,0,8))


def combat_obs(**kwargs):
    values=dict(hp=.9,mana=.95,target_hp=1.,target_exists=True,
                player_in_combat=True,mobs_attacking=1,
                target_attacking=False,gcd_active=False,casting=False)
    return Observation(**(values|kwargs))


def test_attackers_priority_over_new_tabbed_unengaged_mob():
    e=PriestEngine(Config(main_damage='wand',use_heal=False,use_shield=False,use_pain=False))
    assert e.update(combat_obs(target_seq=0),0).action=='next_target'
    assert e.update(combat_obs(target_seq=0),.5).action is None
    assert e.update(combat_obs(target_attacking=False,target_seq=1),2.0).action=='next_target'
    assert e.update(combat_obs(target_attacking=True,target_seq=2),4.0).action=='wand'
    assert e.aggro_scan_count==0


def test_attacker_search_bounded_and_never_automatically_pulls_unknown():
    e=PriestEngine(Config(main_damage='wand',use_heal=False,use_shield=False,use_pain=False))
    answer=e.update(combat_obs(target_attacking=None,target_seq=0),0)
    assert answer.action=='next_target'
    # We do not guess that an unreadable selected mob is safe to attack.
    assert e.update(combat_obs(target_attacking=None,target_seq=1),2).action=='next_target'


def test_four_confirmed_target_changes_then_retry_without_offense():
    e=PriestEngine(Config(main_damage='wand',use_heal=False,use_shield=False,use_pain=False))
    for n in range(4):
        assert e.update(combat_obs(target_seq=n,target_attacking=False),n*2).action=='next_target'
    answer=e.update(combat_obs(target_seq=4,target_attacking=False),8)
    assert answer.action is None and 'four Tab probes' in answer.reason
    assert e.update(combat_obs(target_seq=4,target_attacking=False),11).action=='next_target'


def test_combat_with_attacker_behind_us_still_skips_confirmed_unengaged_target():
    e=PriestEngine(Config(main_damage='wand',use_heal=False,use_shield=False,use_pain=False))
    answer=e.update(combat_obs(mobs_attacking=0,target_attacking=False,target_seq=0),0)
    assert answer.action=='next_target'


def test_tab_without_changed_target_generation_clears_then_retries():
    e=PriestEngine(Config(main_damage='wand',use_heal=False,use_shield=False,use_pain=False))
    assert e.update(combat_obs(target_seq=5),0).action=='next_target'
    assert e.update(combat_obs(target_seq=5),.5).action is None
    result=e.update(combat_obs(target_seq=5),2.1)
    assert result.action=='clear_target' and 'Tab selected same mob' in result.reason


def test_recent_wand_and_stop_settle_cannot_skip_protective_shield():
    e=PriestEngine(Config(main_damage='wand',use_shield=True,use_heal=True,
                          use_pain=False,stop_wand_before_heal=True))
    assert e.update(combat_obs(hp=.9,shield_aura='present',mobs_attacking=0,
                               player_in_combat=False),0).action=='wand'
    assert e.update(combat_obs(hp=.50,shield_aura='absent'),.2).action=='stop_wand'
    waiting=e.update(combat_obs(hp=.50,shield_aura='absent'),.3)
    assert waiting.action is None
    # Optional GCD source erroneously says ready. Local wand estimate wins.
    assert e.update(combat_obs(hp=.50,shield_aura='absent'),1.2).action is None
    assert e.update(combat_obs(hp=.50,shield_aura='absent'),1.8).action is None
    assert e.update(combat_obs(hp=.50,shield_aura='absent'),1.9).action=='shield'
    assert e.heal_shield_attempts==1


def test_not_ready_error_postpones_retry_instead_of_immediate_heal():
    e=PriestEngine(Config(main_damage='wand',use_shield=True,use_heal=True,
                          use_pain=False,stop_wand_before_heal=True))
    assert e.update(combat_obs(hp=.48,shield_aura='absent',error_seq=0),0).action=='shield'
    event=e.update(combat_obs(hp=.48,shield_aura='absent',error='cooldown',error_seq=1),.3)
    assert event.action is None
    assert e.update(combat_obs(hp=.48,shield_aura='absent',error_seq=1),1.7).action is None
    assert e.update(combat_obs(hp=.48,shield_aura='absent',error_seq=1),1.9).action=='shield'


def test_optional_attacker_telemetry_is_tri_state_and_old_addons_unknown():
    rgb=np.zeros((180,580,3),dtype=np.uint8)
    assert _target_attacking(rgb,0,0,1,84) is None
    rgb[88,528,:]=(51,178,230)
    rgb[88,541,:]=(0,255,0)
    assert _target_attacking(rgb,0,0,1,84) is True
    rgb[88,541,:]=(255,0,0)
    assert _target_attacking(rgb,0,0,1,84) is False
    rgb[88,541,:]=(77,77,77)
    assert _target_attacking(rgb,0,0,1,84) is None


def test_lua_v0332_has_read_only_attacker_and_not_ready_signals():
    script=(Path(__file__).resolve().parents[1]/'addons/PriestBridge/PriestBridge.lua').read_text()
    assert "safeUnit(UnitThreatSituation,'player','target')" in script
    assert "safeUnit(UnitIsUnit,'targettarget','player')" in script
    assert "return 'cooldown'" in script
