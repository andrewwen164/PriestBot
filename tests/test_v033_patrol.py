"""Real-position, walked-waypoint patrol regression and protocol coverage."""
import math
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from priestbot.patrol import (Pose, add_waypoint, close_route, validate_route,
                               PatrolNavigator, from_observation)
from priestbot.bridge import _patrol_pose, BridgeNotFound
from priestbot.engine import Observation, PriestEngine
from priestbot.config import Config


def square_route():
    points=[]
    for tick,(x,y,face) in enumerate(((0,0,0),(8,0,0),
                                        (8,8,math.pi/2),(0,8,math.pi))):
        points=add_waypoint(points,Pose(x,y,1,face,tick))
    return close_route(points,Pose(0,0,1,3*math.pi/2,4))


def test_manual_waypoint_loop_calibrates_and_is_valid():
    r=square_route()
    assert validate_route(r)
    assert len(r['points'])==4
    assert r['heading_sign']==1
    assert abs(r['heading_offset']) < .01


def test_bad_route_fails_closed():
    r=square_route()
    assert not validate_route({**r,'verified_walk':False})
    assert not validate_route({**r,'radius':50})
    assert not validate_route({**r,'points':[*r['points'],{'x':31,'y':0,'map_id':1,'facing':0}]})
    with pytest.raises(ValueError,match='boundary'):
        add_waypoint([{'x':0,'y':0,'map_id':1,'facing':0}],Pose(26,0,1,0,0))
    with pytest.raises(ValueError,match='close the loop'):
        close_route(r['points'],Pose(5,0,1,0,5))


def test_unknown_old_addon_pose_never_generates_movement():
    n=PatrolNavigator(square_route())
    assert n.decide(None,1).action is None
    assert 'WAIT' in n.decide(None,2).reason
    assert 'PAUSED' in n.decide(None,10).reason


def test_patrol_turns_then_moves_in_short_checked_steps():
    n=PatrolNavigator(square_route())
    first=n.decide(Pose(0,0,1,math.pi/2,1),1)
    assert first.action=='turn_right'
    good=n.decide(Pose(0,0,1,0,2),2)
    assert good.action=='move_forward'
    assert .05 <= good.duration_s <= .33
    assert n.index==1


def test_no_progress_or_stale_telemetry_pauses_navigator():
    n=PatrolNavigator(square_route())
    for k in range(8):
        step=n.decide(Pose(0,0,1,0,k),1+k)
        if n.paused_reason:
            break
        assert step.action in ('move_forward',None)
    assert 'no movement progress' in n.paused_reason
    m=PatrolNavigator(square_route())
    assert m.decide(Pose(0,0,1,0,1),1).action=='move_forward'
    assert m.decide(Pose(0,0,1,0,1),3).action is None
    assert m.paused_reason is None
    assert 'telemetry' in m.decide(Pose(0,0,1,0,1),12).reason
    assert 'telemetry' in m.paused_reason


def test_map_change_and_outside_radius_pause():
    n=PatrolNavigator(square_route())
    assert n.decide(Pose(0,0,2,0,1),0).action is None
    n=PatrolNavigator(square_route())
    assert n.decide(Pose(25,0,1,0,1),0).action is None


def test_partial_pose_and_invalid_values_dont_become_positions():
    fields=dict(player_world_x=0.,player_world_y=0.,player_world_map=1,
                player_world_facing=0.,position_tick=1)
    assert from_observation(SimpleNamespace(**fields)).x == 0
    fields['player_world_x']=float('nan')
    assert from_observation(SimpleNamespace(**fields)) is None


def sample_pose_image(*, compact=False, present=True, corrupt=False, data=(12.5,-41.2,33,1.2,10)):
    row=52 if compact else 108
    image=np.zeros((160,300,3),dtype=np.uint8)
    if not present:
        return image
    image[row+5,5,:]=(41,199,94)
    image[row+5,19,:]=(0,255,0)
    x,y,map_id,heading,tick=data
    vals=[]
    for value in (round(x*10),round(y*10)):
        number=value%16777216
        vals.extend([(number//(256**i))%256 for i in range(3)])
    angle=round((heading%(2*math.pi))/(2*math.pi)*65536)%65536
    vals.extend([map_id%256,map_id//256,angle%256,angle//256,tick])
    vals.append(sum(vals)%256)
    if corrupt:
        vals[1]=(vals[1]+1)%256
    for i,value in enumerate(vals):
        lo=value%16;hi=value//16
        image[row+5,14+(i+1)*14+5,:]=(round(lo*255/15),round(hi*255/15),209)
    return image


@pytest.mark.parametrize('compact',[False,True])
def test_pose_decoder_optical_rgb_compact_and_normal(compact):
    p=_patrol_pose(sample_pose_image(compact=compact),0,0,1,compact)
    assert p[0]==12.5 and p[1]==-41.2 and p[2]==33 and p[4]==10
    assert abs(p[3]-1.2)<.0002


def test_optional_old_addon_pose_returns_unknown():
    assert _patrol_pose(sample_pose_image(present=False),0,0,1,False)==(None,)*5


def test_patrol_pose_checksum_failure_rejects_whole_frame():
    with pytest.raises(BridgeNotFound,match='checksum'):
        _patrol_pose(sample_pose_image(corrupt=True),0,0,1,False)


def obs(**kwargs):
    defaults=dict(hp=.96,mana=.90,target_hp=0.,target_exists=False,
                  target_dead=None,player_in_combat=False,mobs_attacking=0,
                  tap_denied=None, player_world_x=0.,player_world_y=0.,
                  player_world_map=1,player_world_facing=0.,position_tick=1)
    return Observation(**(defaults|kwargs))


def engine_cfg():
    return Config(enable_patrol=True,patrol_route=square_route(),enable_movement=True,
                  enable_vision_approach=True,enable_sector_search=False,
                  use_heal=True,use_pain=True,use_shield=False,
                  use_fortitude=False,use_inner_fire=False,main_damage='wand')


def test_engine_patrol_after_three_failed_tabs_and_probes_after_move():
    e=PriestEngine(engine_cfg())
    t=100.
    kinds=[]
    for i in range(12):
        result=e.update(obs(position_tick=i+1),t+i*3)
        kinds.append(result.action)
        if result.action=='move_forward':
            break
    assert 'next_target' in kinds
    assert 'move_forward' in kinds
    assert e.patrol_active
    following=e.update(obs(player_world_x=.2,position_tick=88),t+40)
    assert following.action=='next_target' or following.reason.startswith('PATROL')


def test_patrol_target_tag_guard_before_attack():
    e=PriestEngine(engine_cfg())
    d=e.update(obs(target_hp=1.,target_exists=True,tap_denied=True),100)
    assert d.action=='clear_target'
    e=PriestEngine(engine_cfg())
    d=e.update(obs(target_hp=1.,target_exists=True,tap_denied=None),100)
    assert d.action is None
    assert 'tag' in d.reason.lower()


def test_patrol_safety_rejects_missing_or_unsafe_combat_position():
    e=PriestEngine(engine_cfg())
    e.patrol_active=True
    d=e.update(obs(player_world_x=None),100)
    assert d.action is None and 'PATROL WAIT:' in d.reason
    e=PriestEngine(engine_cfg())
    e.patrol_active=True
    d=e.update(obs(player_in_combat=None),100)
    assert d.action is None and 'PAUSED' in d.reason


def test_lua_patrolpos_debug_reads_the_same_forward_declared_variable():
    from pathlib import Path
    addon=(Path(__file__).resolve().parents[1] / 'addons' / 'PriestBridge' / 'PriestBridge.lua').read_text()
    assert addon.count('local patrolPose\n') == 1
    assert 'local patrolPose=nil' not in addon
    assert addon.index('local patrolPose\n') < addon.index("elseif msg == 'patrolpos'")
    assert addon.index("elseif msg == 'patrolpos'") < addon.index('patrolPose=nil')
