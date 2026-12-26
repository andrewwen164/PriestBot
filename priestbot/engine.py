"""The level 40 Shadow rotation. Pure logic: no screen, no keyboard, no clock.

Timing comes from the game, not from guesses. The addon reports whether the
global cooldown, a cast or a channel is running and whether each spell is off
cooldown. The engine follows three rules:

1. Press nothing while the global cooldown, a cast or a channel is running.
2. After a press, press nothing else until the game reacts to it or a short
   timeout passes, so one decision is never sent twice.
3. Otherwise press the first spell in the priority list that is usable.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import hypot
from typing import Callable

from . import patrol
from .config import Config
from .looting import Looter
from .movement import LOOK_ANGLE, LOOKS, Decision, Mover
from .protocol import State

OFFENSIVE = {"mind_blast", "pain", "mind_flay", "devouring_plague",
             "vampiric_embrace", "sw_death", "wand"}
NEEDS_STANDING = {"mind_blast", "mind_flay", "heal", "wand", "drink", "food"}
# How long the game gets to react to a press before it counts as ignored.
REACTION_S = {"next_target": .4, "wand": 1.5, "drink": 2.5, "food": 2.5,
              "last_target": .6}
DEFAULT_REACTION_S = .8
# Only used if the client hides which spell went off, so the addon cannot time it.
HIDDEN_COOLDOWN_S = {"mind_blast": 8, "devouring_plague": 24, "vampiric_embrace": 30,
                     "sw_death": 18, "shield": 4, "psychic_scream": 30}
WEAKENED_SOUL_S = 15.0
IN_RANGE_WALK_S = .3      # walk on a little, because the enemy may step back
STUCK_S = 15.0
NO_TARGET_STOP_S = 300.0
MAX_IGNORED = 10
PASS_OVER_S = 2.0        # in a fight: time for Tab to find another enemy than this one
TOO_FAR_S = 10.0          # Mind Flay reaches less far than the rest, and casters stay away
MAX_TURNS = 8
MAX_UNREACHABLE = 12      # in a row, then something is wrong
WALKING_TAB_S = .75       # how often to look for enemies while walking
PATROL_LOOK_YARDS = 60.0  # then stop and look all around
POSITION_WAIT_S = 8.0
EAT_S = 12.0              # sitting time a stat food needs, with a margin
SIGHTING_S = 1.0          # how often to note where the enemy is, for looting
MOVES = ("turn", "turn_left", "jump", "forward", "interact")  # they watch their own effect
NEVER = float("-inf")


@dataclass(frozen=True)
class Press:
    action: str
    at: float
    before: State


class ShadowEngine:
    def __init__(self, config: Config, look: Callable[[], float | None] | None = None):
        """`look` finds the target on the screen. Without it the character stays put."""
        self.cfg = config
        self.can_move = look is not None
        self.mover = Mover(look or (lambda: None))
        self.looter = Looter(config, self.mover)
        self.sighted_at = NEVER
        self.follower: patrol.Follower | None = None
        self.patrolling = False              # walking the route right now
        self.walked, self.walked_from = 0.0, None
        self.no_pose_since: float | None = None
        self.looks_left = LOOKS
        self.unreachable = 0
        self.walking = False                 # the last decision held the forward key
        self.stopped_walking_at = NEVER
        self.far_until = NEVER               # the game said "out of range"
        self.passed_over = 0                 # targets skipped for one that attacks us
        self.fed_tries, self.fed_at = 0, NEVER
        self.last: State | None = None
        self.last_now = NEVER
        self.pending: Press | None = None
        self.last_press: Press | None = None
        self.ignored = 0
        self.locked: dict[str, float] = {}   # action -> do not try before
        self.failures: dict[str, int] = {}
        self.shielded_at = NEVER
        self.near_since: float | None = None  # in range while still walking there
        self.resting = False
        self.healing = False
        self.saving_mana = False
        self.skip_seq: int | None = None     # target we gave up on
        self.skipped_at = NEVER
        self.search_misses = 0
        self.search_at = NEVER
        self.no_target_since: float | None = None
        self.target_lost_at = NEVER
        self.had_target = False
        self._new_target(0.0, 1.0)

    def _new_target(self, now: float, hp: float) -> None:
        self.pulled = False
        self.pain_until = NEVER
        self.turns = 0
        self.want_turn = False
        self.far_until = NEVER
        self.mover.new_target()
        self.los_errors = 0
        self.offense_after = NEVER
        self.progress_at = now
        self.progress_hp = hp

    def pause(self) -> None:
        """Forget the press in flight, for example after the window lost focus."""
        self.pending = None
        self.walking = False
        self.mover.halt()

    def pressed(self, action: str, state: State, now: float) -> None:
        """Tell the engine that a key really was sent."""
        if action not in MOVES:
            self.pending = self.last_press = Press(action, now, state)
        else:
            self.last_press = None  # an error that follows is not about a spell
        if self.want_turn and action in ("turn", "turn_left"):
            self.turns += 1
            self.want_turn = False

    # ------------------------------------------------------------------ events
    def _lock(self, action: str, until: float) -> None:
        self.locked[action] = max(self.locked.get(action, NEVER), until)

    def _skip(self, s: State) -> None:
        self.skip_seq = s.target_seq
        self.skipped_at = self.last_now

    def _on_success(self, s: State, now: float) -> None:
        # If the client hides the spell, it was the one we just pressed.
        action = s.success or (self.last_press.action if self.last_press else None)
        if action is None:
            return
        self.failures.pop(action, None)
        if s.success is None and action in HIDDEN_COOLDOWN_S:
            self._lock(action, now + HIDDEN_COOLDOWN_S[action])
        if action in OFFENSIVE:
            self.pulled = True
            self.los_errors = self.unreachable = 0
        if action == "pain":
            self.pain_until = now + self.cfg.pain_duration_s
        elif action == "shield":
            self.shielded_at = now
        elif action == "shadowform":
            # A second press cancels it, so never react to a late form update.
            self._lock("shadowform", now + 20)

    def _on_error(self, s: State, now: float) -> None:
        press = self.last_press
        if press is None or now - press.at > 2.0:
            return  # not caused by us
        action, engaged = press.action, s.combat or self.pulled
        if s.error == "resist":
            self.pain_until = NEVER
        elif s.error == "mana":
            self._lock(action, now + 5)
        elif s.error in ("range", "los", "facing") and action in OFFENSIVE:
            if s.error == "facing" and self.turns < MAX_TURNS:
                self.want_turn = True
            elif not engaged and s.error == "range" and self._can_walk:
                self.far_until = now + 1
            elif not engaged:
                self._skip(s)
            elif s.error == "range":
                self._lock(action, now + (TOO_FAR_S if action == "mind_flay" else 1.5))
            else:
                self.offense_after = now + 1.5
                self.los_errors += 1
                if self.los_errors >= 5:
                    self._skip(s)
        else:
            count = self.failures[action] = self.failures.get(action, 0) + 1
            self._lock(action, now + min(5.0, .3 * 2 ** (count - 1)))

    def _observe(self, s: State, now: float) -> None:
        old = self.last
        self.last, self.last_now = s, now
        if old is None:
            self._new_target(now, s.target_hp)
            return
        if self.pulled and (s.target_dead or s.target_exists is False):
            self.pulled = False
            if s.target_dead or old.target_hp < .5:  # otherwise the player only let go of it
                self.looter.killed(s, now)
        if s.loot_seq != old.loot_seq:
            self.looter.looted()
        if s.target_seq != old.target_seq:
            self._new_target(now, s.target_hp)
            self.looter.seen = None
            self.skip_seq = None
        if s.combat and self.skip_seq is not None and now - self.skipped_at > PASS_OVER_S:
            # Tab found no other enemy, so this is the one to fight.
            self.skip_seq = None
            self.turns = 0
            self.progress_at, self.progress_hp = now, s.target_hp
        if s.success_seq != old.success_seq:
            self._on_success(s, now)
        if s.error_seq != old.error_seq:
            self._on_error(s, now)
        if s.wanding:
            self.pulled = True
            self.failures.pop("wand", None)

    def _reacted(self, s: State) -> bool:
        p = self.pending
        b = p.before
        if s.error_seq != b.error_seq:
            return True
        if p.action in ("next_target", "last_target"):
            return s.target_seq != b.target_seq
        if p.action == "drink":
            return s.drinking or s.combat
        if p.action == "food":
            return s.eating or s.combat
        if p.action == "wand":
            return s.wanding
        return s.gcd or s.casting or s.channeling or s.success_seq != b.success_seq

    def _waiting_for_reaction(self, s: State, now: float) -> bool:
        p = self.pending
        if p is None:
            return False
        if self._reacted(s):
            self.pending, self.ignored = None, 0
            if p.action == "next_target":
                self.search_misses = 0
            return False
        if now - p.at < REACTION_S.get(p.action, DEFAULT_REACTION_S):
            return True
        self.pending = None
        if p.action == "next_target":
            self.search_misses += 1
        elif p.action in ("drink", "food"):
            count = self.failures[p.action] = self.failures.get(p.action, 0) + 1
            self._lock(p.action, now + (5 if count < 3 else 120))
        elif p.action == "wand":
            self._lock("wand", now + 5)  # a second press could switch it off
        elif p.action == "last_target":
            self._lock("last_target", now + 5)
        else:
            self.ignored += 1
            self._lock(p.action, now + 1)
        return False

    # --------------------------------------------------------------- decisions
    def decide(self, s: State, keys, now: float) -> Decision:
        """Pick the next key. `keys` holds the actions that have a key bound."""
        decision = self._decide(s, keys, now)
        if self.walking and not decision.walk:
            self.stopped_walking_at = now
            self.mover.halt()
        self.walking = decision.walk
        return decision

    def _decide(self, s: State, keys, now: float) -> Decision:
        self._can_turn = self.can_move and _plain(keys, "turn", "turn_left")
        self._can_walk = self.cfg.walk and self._can_turn and _plain(keys, "forward")
        self._can_walk_to_loot = self._can_turn and _plain(keys, "forward")
        self._observe(s, now)
        if s.player_dead or s.hp <= 0:
            return Decision(None, "You died", stop=True)
        if s.typing:
            return Decision(None, "Waiting: a text box is open")
        if self._waiting_for_reaction(s, now):
            # Tab is also pressed while walking, so do not stop for it.
            keep = self.walking and self.pending.action == "next_target"
            return Decision(None, "Walking your patrol route" if keep else "Waiting for the game to react", walk=keep)
        if self.ignored >= MAX_IGNORED:
            return Decision(None, "WoW is not reacting to key presses", stop=True)
        if s.casting:
            return Decision(None, "Casting")
        if s.channeling:
            return Decision(None, "Channeling Mind Flay to the end")
        if s.gcd:
            return Decision(None, "Global cooldown")

        def can(action: str) -> bool:
            return (action in keys and action not in self.cfg.disabled
                    and now >= self.locked.get(action, NEVER)
                    and (action in s.ready or action not in _COOLDOWNS)
                    and not (s.moving and action in NEEDS_STANDING))

        live = self._target_is_live(s)
        engaged = s.combat or (live and self.pulled)
        self._track_target(live, now)
        stopping = None if self.looter.waiting and not engaged else self.looter.stop_walking(keys)
        if stopping:
            return stopping
        if engaged:
            self.resting = False
            rescue = self._survive(s, can, now)
            if rescue:
                return rescue
        else:
            self.healing = False
            self.passed_over = 0
            prep = (self.looter.step(s, can, self._can_walk_to_loot, self._rested(s), now)
                    or self.looter.stop_walking(keys) or self._prepare(s, can, now))
            if prep:
                return prep
        if not live:
            return self._search(s, can, now)
        return self._fight(s, keys, can, engaged, now)

    def _target_is_live(self, s: State) -> bool:
        if s.target_exists is False or s.target_dead or s.target_attackable is False:
            return False
        if s.target_hp <= 0 and s.target_dead is None:
            return False
        return s.target_seq != self.skip_seq

    def _track_target(self, live: bool, now: float) -> None:
        if live:
            self.no_target_since = None
            self.looks_left = LOOKS
            if self.patrolling:
                self.patrolling = False
                self.follower.rejoin()
        else:
            if self.had_target:
                self.target_lost_at = now
            if self.no_target_since is None:
                self.no_target_since = now
        self.had_target = live

    def _shield_available(self, s: State, can, now: float) -> bool:
        return (can("shield") and s.shield is not True
                and now - self.shielded_at >= WEAKENED_SOUL_S)

    def _survive(self, s: State, can, now: float) -> Decision | None:
        cfg = self.cfg
        # Fear first: it stops the damage and leaves time to heal.
        if (cfg.scream and (s.attackers or 0) >= 2 and (s.near is None or s.near >= 2)
                and s.hp <= .65 and s.mana >= .25 and can("psychic_scream")):
            return Decision("psychic_scream", f"{s.attackers} enemies attack you")
        if s.hp <= cfg.shield_below and self._shield_available(s, can, now):
            return Decision("shield", "Health is low")
        if s.hp <= cfg.heal_below:
            self.healing = True
        elif s.hp >= cfg.heal_below + .35:
            self.healing = False
        if self.healing and s.mana >= .12 and can("heal"):
            if s.shadowform is not True:
                return Decision("heal", "Health is very low")
            if can("shadowform"):
                return Decision("shadowform", "Leaving Shadowform to heal")
        return None

    def _rested(self, s: State) -> bool:
        return not self.resting and s.mana >= self.cfg.rest_mana_below and s.hp >= self.cfg.rest_health_below

    def _prepare(self, s: State, can, now: float) -> Decision | None:
        """Out of combat: rest first, then buffs."""
        cfg = self.cfg
        if s.mana < cfg.rest_mana_below or s.hp < cfg.rest_health_below:
            self.resting = True
        if self.resting:
            if s.mana >= cfg.rest_until and s.hp >= cfg.rest_until:
                self.resting = False
            else:
                if s.mana < cfg.rest_until and not s.drinking and can("drink"):
                    return Decision("drink", "Mana is low")
                if s.hp < cfg.rest_until and not s.eating and can("food"):
                    return Decision("food", "Health is low")
                return Decision(None, "Resting")
        for buff, label in (("shadowform", "Shadowform"), ("inner_fire", "Inner Fire"),
                            ("fortitude", "Power Word: Fortitude")):
            # Only on a definite "no": pressing Shadowform twice would cancel it.
            if getattr(s, buff) is False and can(buff):
                return Decision(buff, f"{label} is missing")
        return self._stat_food(s, can, now)

    def _stat_food(self, s: State, can, now: float) -> Decision | None:
        if not self.cfg.stat_food or s.well_fed is not False:
            if s.well_fed:
                self.fed_tries = 0
            return None
        if now - self.fed_at < EAT_S and s.eating:
            return Decision(None, "Eating for Well Fed")
        # If the food gives no buff, do not eat the whole stack.
        if self.fed_tries < 2 and now - self.fed_at > 60 and can("food"):
            self.fed_at = now
            self.fed_tries += 1
            return Decision("food", "Well Fed is missing")
        return None

    def _search(self, s: State, can, now: float) -> Decision:
        # Another enemy that attacks is worth looking for at once.
        wait = .5 if s.attackers else 3 if now - self.looter.killed_at < 3 else 1.5
        if s.combat and s.target_seq != self.skip_seq and now - self.target_lost_at < wait:
            return Decision(None, "Target down, checking whether combat is over")
        if now - self.no_target_since > NO_TARGET_STOP_S:
            return Decision(None, "No enemy found for five minutes", stop=True)
        self.patrolling = self.patrolling and self.cfg.patrol  # it can be switched off on the way
        if self.patrolling and not s.combat:
            return self._patrol(s, can, now)
        look_around = self.cfg.search and self._can_turn and not (s.combat and s.target_seq == self.skip_seq)
        if self.search_misses >= (1 if look_around else 8):
            self.search_misses = 0
            if look_around and self.looks_left > 0:
                self.looks_left -= 1
                return self.mover.turn(LOOK_ANGLE, now, "Looking for enemies")
            self.looks_left = LOOKS
            if not s.combat:
                self.skip_seq = None
                if self.cfg.patrol and self._can_walk:
                    self.patrolling = True
                    self.walked, self.walked_from = 0.0, None
                    return self._patrol(s, can, now)
                self.search_at = now + 10
        if now < self.search_at:
            return Decision(None, "Waiting for enemies to respawn")
        if now < self.mover.settled_at:
            return Decision(None, "Looking for enemies")
        if not can("next_target"):
            return Decision(None, "No target")
        self.search_at = now + .3
        return Decision("next_target", "Looking for enemies")

    def _patrol(self, s: State, can, now: float) -> Decision:
        """Walk the recorded route, looking for enemies on the way."""
        if not patrol.usable(self.cfg.route):
            return Decision(None, "Record a patrol route first", stop=True)
        if self.follower is None or self.follower.points is not self.cfg.route["points"]:
            self.follower = patrol.Follower(self.cfg.route)
        if s.pose is None:
            if self.no_pose_since is None:
                self.no_pose_since = now
            if now - self.no_pose_since > POSITION_WAIT_S:
                return Decision(None, "WoW does not show your position here, so patrol cannot continue", stop=True)
            return Decision(None, "Waiting for your position")
        self.no_pose_since = None
        here = (s.pose.x, s.pose.y)
        if self.walked_from:
            self.walked += hypot(here[0] - self.walked_from[0], here[1] - self.walked_from[1])
        self.walked_from = here
        if self.walked > PATROL_LOOK_YARDS and self.cfg.search:
            self.patrolling = False  # back to looking all around
            return Decision(None, "Looking for enemies")
        try:
            angle = patrol.angle_to(s.pose, *self.follower.aim(s.pose))
        except ValueError as exc:
            return Decision(None, str(exc), stop=True)
        if self.walking and now >= self.search_at and now >= self.mover.settled_at and can("next_target"):
            self.search_at = now + WALKING_TAB_S
            return Decision("next_target", "Walking your patrol route", walk=True)
        step = self.mover.steer(s, angle, now, "Walking your patrol route", can)
        return step or Decision(None, "Something blocks your patrol route", stop=True)

    def _approach(self, s: State, can, now: float) -> Decision:
        step = self.mover.approach(s, now, can)
        if step:
            return step
        self._skip(s)
        self.unreachable += 1
        if self.unreachable >= MAX_UNREACHABLE:
            return Decision(None, f"{MAX_UNREACHABLE} enemies in a row could not be reached", stop=True)
        return Decision(None, "Cannot reach this enemy, trying another")

    def _fight(self, s: State, keys, can, engaged: bool, now: float) -> Decision:
        cfg = self.cfg
        if s.target_hp < self.progress_hp - .005 or not engaged:
            self.progress_at, self.progress_hp = now, s.target_hp
        elif s.target_hp > self.progress_hp:
            self.progress_hp = s.target_hp
        if now - self.progress_at > STUCK_S:
            self._skip(s)
            return Decision(None, "Target is not losing health, moving on")
        if self.pulled and s.pose and self.cfg.loot and self.cfg.loot_walk and now - self.sighted_at > SIGHTING_S:
            self.sighted_at = now
            angle = self.mover.look()
            if angle is not None:
                self.looter.seen = s.pose.facing + angle
        if self.want_turn:
            if now < self.mover.settled_at:
                return Decision(None, "Turning to face the target")
            if can("turn"):
                # The first turn follows the nameplate. If that did not help, the
                # camera looks elsewhere, so go around step by step.
                angle = self.mover.look() if self.can_move and self.turns == 0 else None
                return self.mover.turn(angle if angle and abs(angle) > .2 else -LOOK_ANGLE, now,
                                       "Turning to face the target")
            self.want_turn = False
        if s.combat and not self.pulled and self.passed_over < 4 and (
                (s.target_on_me is False and s.attackers)
                or (s.in_range is False and (s.target_on_me is not True or (s.attackers or 0) > 1))):
            self.passed_over += 1
            self._skip(s)
            return Decision(None, "Looking for the enemy that attacks you")
        far = s.in_range is False or now < self.far_until
        if far and not engaged and self._can_walk:
            self.near_since = None
            return self._approach(s, can, now)
        if self.walking and not engaged and s.in_range:
            self.near_since = self.near_since or now
            if now - self.near_since < IN_RANGE_WALK_S:
                return Decision(None, "Walking to the target", walk=True)
        self.near_since = None
        if s.moving and now - self.stopped_walking_at < .6:
            return Decision(None, "Stopping to cast")
        if now < self.offense_after:
            return Decision(None, "No line of sight, waiting")

        has_wand = "wand" in keys and "wand" not in cfg.disabled
        self.saving_mana = s.mana < cfg.conserve_mana + (.10 if self.saving_mana else 0)
        if not engaged and cfg.shield_every_pull and s.mana >= .5 and self._shield_available(s, can, now):
            return Decision("shield", "Shield before the pull")
        if (s.target_hp <= cfg.death_below and s.hp >= .6 and s.mana >= .1 and can("sw_death")):
            return Decision("sw_death", "Target is almost dead")
        if not (has_wand and s.target_hp <= cfg.wand_finish_below):
            spend = not self.saving_mana
            # Hits delay Mind Blast and cut Mind Flay short, unless a shield takes them.
            if engaged and spend and cfg.shield_in_fight and self._shield_available(s, can, now):
                return Decision("shield", "Protecting your casts")
            if spend and can("mind_blast"):
                return Decision("mind_blast", "Mind Blast is ready")
            if now >= self.pain_until and s.mana >= .1 and s.target_hp > .3 and can("pain"):
                return Decision("pain", "Shadow Word: Pain is missing")
            if spend and s.hp <= cfg.vampiric_below and s.target_hp > .4 and can("vampiric_embrace"):
                return Decision("vampiric_embrace", "Healing through damage")
            # Its cooldown equals its duration, so "ready" also means "expired".
            if spend and s.target_hp > .5 and can("devouring_plague"):
                return Decision("devouring_plague", "Devouring Plague is ready")
            if (spend or (not has_wand and s.mana >= .08)) and can("mind_flay"):
                return Decision("mind_flay", "Filler")
        if s.wanding:
            return Decision(None, "Wanding")
        if can("wand"):
            return Decision("wand", "Saving mana with the wand")
        return Decision(None, "Nothing is ready")


def _plain(keys, *actions: str) -> bool:
    """True if these have keys that can be held, so without Shift, Ctrl or Alt."""
    return all(action in keys and "+" not in keys[action] for action in actions)


_COOLDOWNS = frozenset(State.__dataclass_fields__["ready"].default)
