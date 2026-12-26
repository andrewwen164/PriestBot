"""A small stand-in for the WoW client.

It loads the real PriestBridge.lua, plays out casts, cooldowns, latency and a
mob, and paints the addon's frames to an image that the real decoder reads.
It counts the mistakes that matter: keys pressed during the global cooldown or
a cast, and Mind Flay channels cut short.
"""
from math import atan2, cos, hypot, pi, sin, tan, tau
from pathlib import Path

from lupa import lua51
import numpy as np

from priestbot.loot import apply_rules
from priestbot.motor import VERTICAL_VIEW, angle_of, find_marker

ADDON = Path(__file__).resolve().parents[1] / "addons" / "PriestBridge" / "PriestBridge.lua"

ENV = r"""
frames = {}
UIParent, SlashCmdList, AuraUtil, C_Spell = {}, {}, {}, {}
SECRET = setmetatable({}, {__index = function() error('read a secret') end})
function issecretvalue(v) return rawequal(v, SECRET) end
print = function() end
local function widget(kind, parent)
    local w = {kind = kind, parent = parent, scripts = {}, events = {}, min = 0, max = 1, value = 0}
    function w:SetSize(a, b) self.w, self.h = a, b end
    function w:SetPoint(_, _, _, x, y) self.x, self.y = x, y end
    function w:SetColorTexture(r, g, b) self.r, self.g, self.b = r, g, b end
    w.SetStatusBarColor = w.SetColorTexture
    function w:SetMinMaxValues(a, b) self.min, self.max = a, b end
    function w:SetValue(v) self.value = v end
    function w:SetScript(n, f) self.scripts[n] = f end
    function w:RegisterEvent(n) self.events[n] = true end
    function w:CreateTexture()
        return widget('Texture', self)
    end
    w.shown = true
    function w:Show() self.shown = true end
    function w:Hide() self.shown = false end
    for _, n in ipairs({'SetFrameStrata', 'SetFrameLevel', 'ClearAllPoints', 'SetAllPoints', 'SetStatusBarTexture',
                        'SetIgnoreParentScale', 'SetScale'}) do
        w[n] = function() end
    end
    table.insert(frames, w)
    return w
end
function CreateFrame(kind, _, parent) return widget(kind, parent) end
function GetPhysicalScreenSize() return 1920, 1080 end
function fire(event, ...)
    for _, f in ipairs(frames) do
        if f.events[event] and f.scripts.OnEvent then f.scripts.OnEvent(f, event, ...) end
    end
end
function wrap(f) return function(...) return f(...) end end -- the addon checks for real functions
function tick(dt)
    for _, f in ipairs(frames) do if f.scripts.OnUpdate then f.scripts.OnUpdate(f, dt) end end
end
"""

# name: id of the rank on the bar, cast time, channel time, cooldown, damage, mana cost
SPELLS = {
    "Mind Blast": (10945, 1.5, 0, 5.5, .22, .06),
    "Shadow Word: Pain": (2767, 0, 0, 0, 0, .05),
    "Mind Flay": (17312, 0, 3.0, 0, .16, .05),
    "Devouring Plague": (19277, 0, 0, 24, 0, .06),
    "Vampiric Embrace": (15286, 0, 0, 30, 0, .02),
    "Shadow Word: Death": (32996, 0, 0, 18, .11, .05),
    "Power Word: Shield": (6065, 0, 0, 4, 0, .10),
    "Flash Heal": (9474, 1.5, 0, 0, 0, .08),
    "Shadowform": (15473, 0, 0, 1.5, 0, .10),
    "Inner Fire": (1006, 0, 0, 0, 0, .05),
    "Power Word: Fortitude": (2791, 0, 0, 0, 0, .10),
    "Shoot": (5019, 0, 0, 0, .05, 0),
}
BASE = {"Mind Blast": 8092, "Shadow Word: Pain": 589, "Mind Flay": 15407, "Devouring Plague": 2944,
        "Shadow Word: Death": 32379, "Power Word: Shield": 17, "Flash Heal": 2061,
        "Inner Fire": 588, "Power Word: Fortitude": 1243}
BAR = list(SPELLS)  # action slots 1 to 12
SLOT_KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "-", "="]


class Game:
    def __init__(self, latency=.08, hide_cooldowns=False, hide_spell_ids=False, mob_damage=.02, rules=None, loot=None, bags_full=False, drop_target=False):
        self.now, self.latency = 100.0, latency
        self.hide_cooldowns, self.hide_spell_ids = hide_cooldowns, hide_spell_ids
        self.mob_damage = mob_damage
        self.hp = self.mana = 1.0
        self.mob = 0.0
        self.target = self.combat = self.form = False
        self.buffs = set()
        self.refused = 0  # shields tried during Weakened Soul
        self.gcd_until = 0.0
        self.cooldowns = {}
        self.cast = None      # (spell, end) as the client shows it
        self.sent = None      # accepted by the client, not yet answered by the server
        self.channel = None
        self.wand_next = None
        self.queue = []       # (time, function)
        self.log = []         # (time, spell)
        self.early, self.clipped, self.kills = [], 0, 0
        self.dots = {}
        self.shield_until = self.weakened_until = 0.0
        self.unshielded = 0.0  # seconds in a fight in which a new shield was possible
        self.loot = loot            # items on every corpse: (name, quality) with "coin" for money
        self.bags_full, self.drop_target = bags_full, drop_target
        self.window = None          # the open loot window
        self.corpse = None
        self.cvars = {"autoInteract": "0", "SoftTargetInteract": "1", "SoftTargetInteractArc": "0", "nameplateShowEnemies": "1"}
        self.auto_loot, self.item_info = "1", {}
        self.taken, self.bad_interacts = [], 0
        self.attackers = None       # overrides what the nameplates show
        self.lua = lua51.LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute(ENV)
        self._api()
        source = ADDON.read_text(encoding="utf-8")
        self.lua.execute(apply_rules(source, rules) if rules else source)
        self.fire("ADDON_LOADED", "PriestBridge")
        self.fire("PLAYER_ENTERING_WORLD")

    def fire(self, event, *args):
        self.lua.globals().fire(event, *args)

    def _api(self):
        g = self.lua.globals()
        secret, table, wrap = g.SECRET, self.lua.table_from, g.wrap
        names = {v[0]: k for k, v in SPELLS.items()} | {v: k for k, v in BASE.items()}
        g.GetTime = wrap(lambda: self.now)
        g.UnitExists = wrap(lambda u: u == "player" or self.target)
        g.UnitIsDeadOrGhost = wrap(lambda u: self.hp <= 0 if u == "player" else self.mob <= 0)
        g.UnitCanAttack = wrap(lambda *_: True)
        g.UnitIsPlayer = wrap(lambda *_: False)
        g.UnitIsTapDenied = wrap(lambda *_: False)
        g.UnitHealthMax = wrap(lambda *_: 1)
        g.UnitPowerMax = wrap(lambda *_: 1)
        g.UnitHealth = wrap(lambda u, *_: self.hp if u == "player" else self.mob)
        g.UnitPower = wrap(lambda *_: self.mana)
        g.InCombatLockdown = wrap(lambda: self.combat)
        g.GetShapeshiftForm = wrap(lambda: int(self.form))
        g.GetCurrentKeyBoardFocus = wrap(lambda: None)
        g.C_Spell.GetSpellName = wrap(lambda i: names.get(i))
        g.GetActionInfo = wrap(lambda slot: ("spell", SPELLS[BAR[slot - 1]][0]) if slot <= 12 else None)

        def binding(command):
            if command == "TARGETNEARESTENEMY":
                return "TAB"
            if command == "TARGETLASTTARGET":
                return "G"
            if command == "INTERACTTARGET":
                return "F"
            if command.startswith("ACTIONBUTTON"):
                return SLOT_KEYS[int(command[12:]) - 1]
            return None
        g.GetBindingKey = wrap(binding)

        def cooldown(spell):
            if self.hide_cooldowns:
                return table({"isActive": secret, "startTime": secret, "duration": secret})
            until = self.gcd_until
            if spell != 61304:
                until = max(until, self.cooldowns.get(names[spell], 0))
            return table({"isActive": until > self.now, "startTime": secret, "duration": secret})
        g.C_Spell.GetSpellCooldown = wrap(cooldown)

        def aura(name, *_):
            if self.combat:
                return secret
            return name if name in self.buffs else None
        g.AuraUtil.FindAuraByName = wrap(aura)

        def slot_info(slot):
            item = self.window[slot - 1]
            if item is None:
                return None
            name, quality = item
            quality = secret if quality == "hidden" else quality
            return (1, name, 1, None, quality, False, name == "Quest Paw", None, None, name == "coin")
        g.C_Timer = table({"After": wrap(lambda delay, fn: self.later(delay, fn))})
        g.GetNumLootItems = wrap(lambda: len(self.window or ()))
        g.GetLootSlotInfo = wrap(slot_info)
        g.LootSlot = wrap(lambda slot: self.later(self.latency, lambda: self._take(slot)))
        g.CloseLoot = wrap(self._close_loot)
        g.GetLootSlotLink = wrap(lambda slot: f"item:7:{self.window[slot - 1][0]}")
        g.GetItemInfo = wrap(lambda link: (link, link, self.item_info.get(link.split(":")[2])))
        g.GetCVar = wrap(lambda name: self.auto_loot if name == "autoLootDefault" else self.cvars.get(name))

        def set_cvar(name, value):
            if name == "autoLootDefault":
                self.auto_loot = value
            else:
                self.cvars[name] = value
        g.SetCVar = wrap(set_cvar)
        self.extra_api(g, table, wrap)

    def extra_api(self, g, table, wrap):
        """For games with a map, see World."""

    # ---------------------------------------------------------------- playing
    def later(self, delay, fn):
        self.queue.append((self.now + delay, fn))

    def event(self, name, spell):
        spell_id = SPELLS[spell][0]
        if self.hide_spell_ids and name == "UNIT_SPELLCAST_SUCCEEDED":
            spell_id = self.lua.globals().SECRET
        self.fire(name, "player", "guid", spell_id)

    def _take(self, slot):
        if self.window and self.window[slot - 1]:
            if self.bags_full and self.window[slot - 1][0] != "coin":
                if self.bags_full != "silent":
                    self.fire("UI_ERROR_MESSAGE", 3, "Inventory is full.")
                return
            self.taken.append(self.window[slot - 1][0])
            self.window[slot - 1] = None
            self.fire("LOOT_SLOT_CLEARED", slot)

    def _open_loot(self):
        self.window, self.corpse = self.corpse, None
        self.fire("LOOT_READY")
        self.fire("LOOT_OPENED")

    def _close_loot(self):
        if self.window is not None:
            self.window = None
            self.fire("LOOT_CLOSED")

    def press(self, key):
        if key == "g":
            if not self.target:
                self.target = True
                self.fire("PLAYER_TARGET_CHANGED")
            return
        if key == "f":
            if self.mob > 0:
                self.bad_interacts += 1
            elif self.corpse:
                self.later(self.latency, self._open_loot)
            return
        if key == "tab":
            if not (self.target and self.mob > 0):
                self.target, self.mob, self.dots = True, 1.0, {}
                self.fire("PLAYER_TARGET_CHANGED")
            return
        spell = BAR[SLOT_KEYS.index(key)]
        self.log.append((self.now, spell))
        if self.now < self.gcd_until or self.cast or self.sent or self.now < self.cooldowns.get(spell, 0):
            self.early.append((round(self.now, 2), spell))
            self.event("UNIT_SPELLCAST_FAILED", spell)
            return
        if spell == "Power Word: Shield" and self.now < self.weakened_until:
            self.refused += 1
            self.fire("UI_ERROR_MESSAGE", 1, "A more powerful spell is already active")
            return
        if self.channel:
            self.clipped += 1
            self._end_channel()
        if spell == "Shoot":
            self.wand_next = self.now + .5
            self.fire("START_AUTOREPEAT_SPELL")
            return
        self._stop_wand()
        self.gcd_until = self.now + 1.5  # the client starts it on the key press
        self.sent = spell
        self.later(self.latency, lambda: self._accepted(spell))

    def _accepted(self, spell):
        _, cast, channel, *_ = SPELLS[spell]
        self.sent = None
        if cast:
            self.cast = (spell, self.now + cast)
            self.event("UNIT_SPELLCAST_START", spell)
            return
        self._land(spell)
        if channel:
            self.channel = self.now + channel
            self.event("UNIT_SPELLCAST_CHANNEL_START", spell)

    def _end_channel(self):
        self.channel = None
        self.event("UNIT_SPELLCAST_CHANNEL_STOP", "Mind Flay")

    def _stop_wand(self):
        if self.wand_next:
            self.wand_next = None
            self.fire("STOP_AUTOREPEAT_SPELL")

    def _land(self, spell):
        _, _, _, cooldown, damage, cost = SPELLS[spell]
        self.mana = max(0, self.mana - cost)
        if cooldown:
            self.cooldowns[spell] = self.now + cooldown
        if spell == "Shadowform":
            self.form = not self.form
        elif spell == "Flash Heal":
            assert not self.form, "healed in Shadowform"
            self.hp = min(1, self.hp + .3)
        elif spell in ("Inner Fire", "Power Word: Fortitude"):
            self.buffs.add(spell)
        elif spell == "Power Word: Shield":
            self.shield_until = self.now + 8
            self.weakened_until = self.now + 15
        elif self.mob > 0:
            self.combat = True
            if spell in ("Shadow Word: Pain", "Devouring Plague"):
                self.dots[spell] = self.now + 24
            self._hit(damage)
        self.event("UNIT_SPELLCAST_SUCCEEDED", spell)

    def _hit(self, damage):
        if self.mob > 0:
            self.mob = max(0, self.mob - damage)
            if self.mob == 0:
                self.kills += 1
                self.combat = False
                if self.loot:
                    self.corpse = list(self.loot)
                    if self.drop_target:
                        self.target = False
                        self.fire("PLAYER_TARGET_CHANGED")
                if self.channel:
                    self._end_channel()
                self._stop_wand()

    def advance(self, dt):
        self.now += dt
        due = [fn for at, fn in self.queue if at <= self.now]
        self.queue = [q for q in self.queue if q[0] > self.now]
        for fn in due:
            fn()
        if self.cast and self.now >= self.cast[1]:
            spell, self.cast = self.cast[0], None
            self._land(spell)
            self.event("UNIT_SPELLCAST_STOP", spell)
        if self.channel and self.now >= self.channel:
            self._end_channel()
        if self.wand_next and self.now >= self.wand_next:
            self.wand_next = self.now + 1.5
            self.event("UNIT_SPELLCAST_SUCCEEDED", "Shoot")
            self._hit(SPELLS["Shoot"][4])
        self._hit(sum(.012 * dt for end in self.dots.values() if end > self.now))
        if not self.combat:
            self.hp = min(1, self.hp + .03 * dt)
        elif self.now > self.shield_until:
            self.unshielded += dt * (self.now > self.weakened_until)
            self.hp = max(0, self.hp - self.mob_damage * dt)
        self.mana = min(1, self.mana + (.004 if self.combat else .03) * dt)
        self.lua.globals().tick(dt)

    # ---------------------------------------------------------------- drawing
    def screenshot(self, scale=1.0, at=(700, 400)):
        image = _background().copy()
        frames = list(self.lua.globals().frames.values())
        root = next(w for w in frames if w.w == 160 and w.kind == "Frame")

        def fill(x, y, w, h, color):
            x0, y0 = at[0] + round(x * scale), at[1] + round(y * scale)
            image[y0:at[1] + round((y + h) * scale), x0:at[0] + round((x + w) * scale)] = color
        fill(0, 0, root.w, root.h, 0)
        for w in frames:
            if w.r is None or not w.w or w.x is None or w.parent.plate:
                continue
            width = w.w
            if w.kind == "StatusBar":
                width *= (w.value - w.min) / (w.max - w.min)
            fill(w.x, -w.y, width, w.h, [round(c * 255) for c in (w.r, w.g, w.b)])
        return image


_NOISE = []


def _background():
    if not _NOISE:
        _NOISE.append(np.random.default_rng(1).integers(0, 255, (600, 1100, 3), dtype=np.uint8))
    return _NOISE[0]


class World(Game):
    """A game with a map: enemies stand somewhere and the character can walk."""

    SPEED, REACH, SEES = 7.0, 30.0, 40.0
    KEYS = {"TURNLEFT": "LEFT", "TURNRIGHT": "RIGHT", "MOVEFORWARD": "W", "JUMP": "SPACE"}

    def __init__(self, mobs=(), walls=(), show_position=True, click_to_move=True, ambush=0, soft=True, **options):
        self.mobs = [list(mob) for mob in mobs]
        self.walls = walls              # (x, y, radius)
        self.show_position = show_position
        self.x = self.y = self.facing = 0.0
        self.held = set()
        self.click_to_move = click_to_move  # whether this client walks to a body by itself
        self.body = self.going_to = None
        self.selected = None
        self.ambush, self.soft = ambush, soft  # enemies that attack right after a kill; the Interact Key exists
        self.bodies = []                # [x, y, items] not looted yet
        self.path, self.jumped = [], 0
        self.walking = False
        super().__init__(**options)

    def extra_api(self, g, table, wrap):
        old = g.GetBindingKey
        g.GetBindingKey = wrap(lambda command: self.KEYS.get(command) or old(command))
        g.UnitPosition = wrap(lambda _: (self.x, self.y, 0, 530) if self.show_position else None)
        g.UnitGUID = wrap(lambda _: "guid")
        g.CanLootUnit = wrap(lambda _: self.body in self.bodies)
        g.GetPlayerFacing = wrap(lambda: self.facing % tau)
        g.C_Spell.IsSpellInRange = wrap(lambda *_: self.distance() <= self.REACH if self.target else None)
        self.plate = self.lua.eval("(function() local p = CreateFrame('Frame'); p.UnitFrame = CreateFrame('Frame', nil, p);"
                                   " p.UnitFrame.plate = true; return p end)()")
        g.C_NamePlate = table({"GetNamePlateForUnit": wrap(lambda _: self.plate if self.visible() is not None else None)})

    def distance(self):
        return hypot(self.selected[0] - self.x, self.selected[1] - self.y) if self.selected else 999

    def _angle(self, spot):
        return (atan2(spot[1] - self.y, spot[0] - self.x) - self.facing + pi) % tau - pi

    def visible(self):
        """Where the target's nameplate is on the screen (0 to 1), or None."""
        if not self.selected or self.mob <= 0:
            return None
        angle = self._angle(self.selected)
        if abs(angle) > 1.3:
            return None
        x = .5 - tan(angle) / (2 * VERTICAL_VIEW * 1920 / 1080)
        return x if .01 < x < .99 else None

    def press(self, key):
        if key == "space":
            self.jumped += 1
        elif key == "tab":
            near = [m for m in self.mobs if hypot(m[0] - self.x, m[1] - self.y) <= self.SEES
                    and abs(self._angle(m)) < 1]
            near.sort(key=lambda m: hypot(m[0] - self.x, m[1] - self.y))
            if near and not (self.target and self.mob > 0 and near[0] is self.selected and len(near) == 1):
                self.selected = next((m for m in near if m is not self.selected), near[0])
                self.target, self.mob, self.dots = True, 1.0, {}
                self.fire("PLAYER_TARGET_CHANGED")
        elif key in SLOT_KEYS[:6] and (self.distance() > self.REACH or abs(self._angle(self.selected)) > pi / 2):
            self.log.append((self.now, "refused"))
            self.fire("UI_ERROR_MESSAGE", 1, "Out of range." if self.distance() > self.REACH
                      else "Target needs to be in front of you.")
        else:
            if key == "w":
                self.going_to = None
            elif key == "f" and not self.target:
                if self.soft and self.cvars["SoftTargetInteract"] == "3" and not self.combat:
                    self.later(self.latency, self._open_loot)
            elif key == "f" and self.mob <= 0 and self.body in self.bodies:
                if hypot(self.body[0] - self.x, self.body[1] - self.y) <= 5:
                    super().press(key)
                elif self.click_to_move and self.cvars["autoInteract"] == "1":
                    self.going_to = self.body[:2]
                else:
                    pass  # the real client says nothing here
            else:
                super().press(key)

    def _hit(self, damage):
        kills = self.kills
        super()._hit(damage)
        if self.kills > kills:
            self.mobs = [m for m in self.mobs if m is not self.selected]
            self.body = [*self.selected, self.corpse]
            if self.corpse:
                self.bodies.append(self.body)
            if self.ambush:
                self.ambush -= 1
                self.hp = self.mana = 1.0  # so that a long chain can be survived
                self.combat = True
                self.target = False
                self.mobs.append([self.x + 2 * cos(self.facing), self.y + 2 * sin(self.facing)])
                self.fire("PLAYER_TARGET_CHANGED")

    def _open_loot(self):
        """With no body selected, the Interact Key takes the nearest one."""
        near = [b for b in self.bodies if hypot(b[0] - self.x, b[1] - self.y) <= 5]
        chosen = self.body if self.target and self.body in near else near[0] if near else None
        if chosen:
            self.bodies.remove(chosen)
            self.corpse = chosen[2]
            super()._open_loot()

    def _close_loot(self):
        super()._close_loot()
        if self.target and self.mob <= 0:  # WoW drops an empty body as the target
            self.target = False
            self.fire("PLAYER_TARGET_CHANGED")

    def advance(self, dt):
        if "w" in self.held:
            self.going_to = None
        if self.going_to:
            self.facing += self._angle(self.going_to)
            if hypot(self.going_to[0] - self.x, self.going_to[1] - self.y) < 4:
                self.going_to = None
                super().press("f")
        step = self.SPEED * dt if "w" in self.held or self.going_to else 0
        if step:
            x, y = self.x + cos(self.facing) * step, self.y + sin(self.facing) * step
            if all(hypot(x - w[0], y - w[1]) > w[2] for w in self.walls):
                self.x, self.y = x, y
            self.path.append((round(self.x, 1), round(self.y, 1)))
        if bool(step) != self.walking:
            self.walking = bool(step)
            self.fire("PLAYER_STARTED_MOVING" if step else "PLAYER_STOPPED_MOVING")
        super().advance(dt)
        self.fire("NAME_PLATE_UNIT_ADDED")

    # what the bot's Motor does on Windows
    def look(self):
        x = self.visible()
        if x is None:
            return None
        image = np.zeros((1080, 1920, 3), dtype=np.uint8)
        tiles = [w for w in self.lua.globals().frames.values() if w.kind == "Texture" and w.parent.plate and w.shown]
        for w in tiles:
            left = round(x * 1920 + w.x)
            image[400:409, max(0, left):left + 9] = [round(c * 255) for c in (w.r, w.g, w.b)]
        at = find_marker(image)
        return None if at is None else angle_of(at, 1920, 1080)

    def turn(self, key, seconds):
        if key == "w":
            self.going_to = None
        for _ in range(max(1, round(seconds / .01))):
            self.facing += {"left": 1, "right": -1}.get(key, 0) * pi * .01
            self.advance(.01)

    def hold(self, key, down):
        (self.held.add if down else self.held.discard)(key)
