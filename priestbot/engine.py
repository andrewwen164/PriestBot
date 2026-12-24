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

from .config import Config
from .protocol import State

OFFENSIVE = {"mind_blast", "pain", "mind_flay", "devouring_plague",
             "vampiric_embrace", "sw_death", "wand"}
NEEDS_STANDING = {"mind_blast", "mind_flay", "heal", "wand", "drink", "food", "interact"}
# How long the game gets to react to a press before it counts as ignored.
REACTION_S = {"next_target": .4, "wand": 1.5, "drink": 2.5, "food": 2.5, "turn": .3,
              "last_target": .6, "interact": 2.0}
DEFAULT_REACTION_S = .8
# Only used if the client hides which spell went off, so the addon cannot time it.
HIDDEN_COOLDOWN_S = {"mind_blast": 8, "devouring_plague": 24, "vampiric_embrace": 30,
                     "sw_death": 18, "shield": 4}
WEAKENED_SOUL_S = 15.0
STUCK_S = 15.0
NO_TARGET_STOP_S = 300.0
MAX_IGNORED = 10
MAX_TURNS = 8
LOOT_GIVE_UP_S = 15.0
NEVER = float("-inf")


@dataclass(frozen=True)
class Decision:
    action: str | None
    reason: str
    stop: bool = False


@dataclass(frozen=True)
class Press:
    action: str
    at: float
    before: State


class ShadowEngine:
    def __init__(self, config: Config):
        self.cfg = config
        self.last: State | None = None
        self.pending: Press | None = None
        self.last_press: Press | None = None
        self.ignored = 0
        self.locked: dict[str, float] = {}   # action -> do not try before
        self.failures: dict[str, int] = {}
        self.shielded_at = NEVER
        self.resting = False
        self.healing = False
        self.saving_mana = False
        self.skip_seq: int | None = None     # target we gave up on
        self.search_misses = 0
        self.search_at = NEVER
        self.no_target_since: float | None = None
        self.target_lost_at = NEVER
        self.had_target = False
        self.killed_at = NEVER               # a corpse is waiting to be looted
        self.loot_tries = 0
        self._new_target(0.0, 1.0)

    def _new_target(self, now: float, hp: float) -> None:
        self.pulled = False
        self.pain_until = NEVER
        self.turns = 0
        self.want_turn = False
        self.los_errors = 0
        self.offense_after = NEVER
        self.progress_at = now
        self.progress_hp = hp

    def pause(self) -> None:
        """Forget the press in flight, for example after the window lost focus."""
        self.pending = None

    def pressed(self, action: str, state: State, now: float) -> None:
        """Tell the engine that a key really was sent."""
        self.pending = self.last_press = Press(action, now, state)
        if action == "turn":
            self.turns += 1
            self.want_turn = False

    # ------------------------------------------------------------------ events
    def _lock(self, action: str, until: float) -> None:
        self.locked[action] = max(self.locked.get(action, NEVER), until)

    def _skip(self, s: State) -> None:
        self.skip_seq = s.target_seq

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
            self.los_errors = 0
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
            elif not engaged:
                self._skip(s)
            elif s.error == "range":
                self._lock(action, now + 1.5)  # Mind Flay reaches less far than the rest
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
        self.last = s
        if old is None:
            self._new_target(now, s.target_hp)
            return
        if self.pulled and (s.target_dead or s.target_exists is False):
            self.pulled = False
            self.killed_at, self.loot_tries = now, 0
        if s.loot_seq != old.loot_seq:
            self.killed_at = NEVER  # looted
        if s.target_seq != old.target_seq:
            self._new_target(now, s.target_hp)
            self.skip_seq = None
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
        if p.action == "interact":
            return s.loot_open or s.loot_seq != b.loot_seq or s.combat
        if p.action == "drink":
            return s.drinking or s.combat
        if p.action == "food":
            return s.eating or s.combat
        if p.action == "turn":
            return False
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
        elif p.action in ("last_target", "interact"):
            self.loot_tries += 1
        elif p.action != "turn":
            self.ignored += 1
            self._lock(p.action, now + 1)
        return False

    # --------------------------------------------------------------- decisions
    def decide(self, s: State, keys, now: float) -> Decision:
        """Pick the next key. `keys` holds the actions that have a key bound."""
        self._observe(s, now)
        if s.player_dead or s.hp <= 0:
            return Decision(None, "You died", stop=True)
        if s.typing:
            return Decision(None, "Waiting: a text box is open")
        if self._waiting_for_reaction(s, now):
            return Decision(None, "Waiting for the game to react")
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
        if engaged:
            self.resting = False
            rescue = self._survive(s, can, now)
            if rescue:
                return rescue
        else:
            self.healing = False
            prep = self._loot(s, can, now) or self._prepare(s, can)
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

    def _loot(self, s: State, can, now: float) -> Decision | None:
        """Loot the last kill if it is close enough. Never walks to it."""
        if s.loot_open:
            return Decision(None, "Looting") if now - self.killed_at < LOOT_GIVE_UP_S else None
        if (not self.cfg.loot or not s.loot_rules or s.loot_blocked or self.loot_tries >= 2
                or now - self.killed_at > LOOT_GIVE_UP_S):
            self.killed_at = NEVER
            return None
        if s.target_exists and s.target_dead:
            if can("interact"):
                return Decision("interact", "Looting")
        elif s.target_exists is False and can("last_target") and can("interact"):
            return Decision("last_target", "Selecting the corpse to loot")
        self.killed_at = NEVER  # something alive is selected, or a key is missing
        return None

    def _prepare(self, s: State, can) -> Decision | None:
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
        return None

    def _search(self, s: State, can, now: float) -> Decision:
        if s.combat and now - self.target_lost_at < (3 if now - self.killed_at < 3 else 1.5):
            return Decision(None, "Target down, checking whether combat is over")
        if now - self.no_target_since > NO_TARGET_STOP_S:
            return Decision(None, "No enemy found for five minutes", stop=True)
        if self.search_misses >= 8 and not s.combat:
            self.search_misses = 0
            self.search_at = now + 10
            self.skip_seq = None
        if now < self.search_at:
            return Decision(None, "Waiting for enemies to respawn")
        if not can("next_target"):
            return Decision(None, "No target")
        self.search_at = now + .3
        return Decision("next_target", "Looking for an enemy")

    def _fight(self, s: State, keys, can, engaged: bool, now: float) -> Decision:
        cfg = self.cfg
        if s.target_hp < self.progress_hp - .005 or not engaged:
            self.progress_at, self.progress_hp = now, s.target_hp
        elif s.target_hp > self.progress_hp:
            self.progress_hp = s.target_hp
        if now - self.progress_at > STUCK_S:
            self._skip(s)
            return Decision(None, "Target is not losing health, moving on")
        if self.want_turn:
            if can("turn"):
                return Decision("turn", "Turning to face the target")
            self.want_turn = False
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


_COOLDOWNS = frozenset(State.__dataclass_fields__["ready"].default)
