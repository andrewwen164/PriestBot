"""A small stand-in for the WoW client.

It loads the real PriestBridge.lua, plays out casts, cooldowns, latency and a
mob, and paints the addon's frames to an image that the real decoder reads.
It counts the mistakes that matter: keys pressed during the global cooldown or
a cast, and Mind Flay channels cut short.
"""
from pathlib import Path

from lupa import lua51
import numpy as np

from priestbot.loot import apply_rules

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
    for _, n in ipairs({'SetFrameStrata', 'ClearAllPoints', 'SetAllPoints', 'SetStatusBarTexture',
                        'Show', 'Hide', 'SetIgnoreParentScale', 'SetScale'}) do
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
        self.shield_until = 0.0
        self.loot = loot            # items on every corpse: (name, quality) with "coin" for money
        self.bags_full, self.drop_target = bags_full, drop_target
        self.window = None          # the open loot window
        self.corpse = None
        self.auto_loot, self.item_info = "1", {}
        self.taken, self.bad_interacts = [], 0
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
        g.GetCVar = wrap(lambda _: self.auto_loot)

        def set_cvar(_, value):
            self.auto_loot = value
        g.SetCVar = wrap(set_cvar)

    # ---------------------------------------------------------------- playing
    def later(self, delay, fn):
        self.queue.append((self.now + delay, fn))

    def event(self, name, spell):
        spell_id = SPELLS[spell][0]
        if self.hide_spell_ids and name == "UNIT_SPELLCAST_SUCCEEDED":
            spell_id = self.lua.globals().SECRET
        self.fire(name, "player", "guid", spell_id)

    def _take(self, slot):
        if self.window and self.window[slot - 1] and not self.bags_full:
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
            self.shield_until = self.now + 12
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
            if w.r is None or not w.w or w.x is None:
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
