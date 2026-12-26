-- PriestBridge v1.7.2: draws game state as a small strip of pixels for PriestBot.
-- It presses no keys, targets nothing and reads no restricted value: anything the
-- client marks secret is reported as "unknown". The one thing it does besides
-- drawing the strip and a marker on your target's nameplate is pick items from an open loot window, following the rules below.
--
-- The strip holds three marker squares, three native status bars (health, mana,
-- target health) and five rows of tiles. Each tile carries three bits, one per
-- colour channel, fully on or fully off. FIELDS below must match
-- priestbot/protocol.py; tests/test_addon.py checks that they do.

-- PriestBot replaces this block with your loot rules when it installs the addon.
-- LOOT_RULES_BEGIN
local LOOT = {enabled = false, signature = 0, money = true, quest = true, walk = false,
              quality = {}, ids = {}, names = {}, contains = {}, patterns = {}}
-- LOOT_RULES_END

local PROTOCOL = 1 -- 1 to 7
local GCD_SECONDS = 1.5
local TILES_PER_ROW, TILE_COUNT, TILE, STEP = 14, 70, 8, 10

-- Index in this list = the action number sent to PriestBot (starting at 0).
local ACTIONS = {
    'mind_blast', 'pain', 'mind_flay', 'devouring_plague', 'vampiric_embrace',
    'sw_death', 'shield', 'heal', 'shadowform', 'inner_fire', 'fortitude',
    'psychic_scream',
    'wand', 'drink', 'food', 'next_target', 'turn', 'last_target', 'interact',
    'turn_left', 'forward', 'jump',
}
local COOLDOWN_ACTIONS = 12 -- the first 12 are spells with a "ready" bit
local ACTION_INDEX = {}
for i, name in ipairs(ACTIONS) do ACTION_INDEX[name] = i end

-- Any rank works for name lookups. Names from the client keep this working in
-- every language; the English names are the fallback.
local SPELLS = {
    mind_blast = {8092, 'Mind Blast'}, pain = {589, 'Shadow Word: Pain'},
    mind_flay = {15407, 'Mind Flay'}, devouring_plague = {2944, 'Devouring Plague'},
    vampiric_embrace = {15286, 'Vampiric Embrace'}, sw_death = {32379, 'Shadow Word: Death'},
    shield = {17, 'Power Word: Shield'}, heal = {2061, 'Flash Heal'},
    shadowform = {15473, 'Shadowform'}, inner_fire = {588, 'Inner Fire'},
    fortitude = {1243, 'Power Word: Fortitude'}, psychic_scream = {8122, 'Psychic Scream'},
    wand = {5019, 'Shoot'},
}
-- Only used if the client will not say whether a spell is on cooldown.
local BASE_COOLDOWN = {
    mind_blast = 8, devouring_plague = 24, vampiric_embrace = 30, sw_death = 18, shield = 4,
    psychic_scream = 30,
}
local ERROR = {none = 0, range = 1, los = 2, facing = 3, failed = 4, resist = 5, mana = 6}

-- {name, bits}, least significant bit first.
local FIELDS = {
    {'version', 3}, {'heartbeat', 4},
    {'gcd', 1}, {'casting', 1}, {'channeling', 1}, {'wanding', 1},
    {'combat', 1}, {'typing', 1}, {'moving', 1}, {'player_dead', 1},
    {'target_exists', 2}, {'target_dead', 2}, {'target_attackable', 2},
    {'shadowform', 2}, {'shield', 2}, {'inner_fire', 2}, {'fortitude', 2},
    {'drinking', 1}, {'eating', 1},
    {'ready', COOLDOWN_ACTIONS},
    {'success_id', 5}, {'success_seq', 4},
    {'error_id', 3}, {'error_seq', 4},
    {'target_seq', 4},
    {'loot_open', 1}, {'loot_blocked', 1}, {'loot_seq', 4}, {'loot_rules', 12},
    {'in_range', 2}, {'target_on_me', 2}, {'attackers', 3}, {'near', 3}, {'nameplates', 2},
    {'well_fed', 2}, {'target_loot', 2},
    {'pos_ok', 1}, {'pos_x', 19}, {'pos_y', 19}, {'map_id', 12}, {'facing', 10},
    {'key_index', 5}, {'key_mods', 3}, {'key_code', 6},
    {'checksum', 8},
}
-- Position in this list = key_code. 0 means "no key found".
local KEYS = {
    '1','2','3','4','5','6','7','8','9','0',
    'A','B','C','D','E','F','G','H','I','J','K','L','M',
    'N','O','P','Q','R','S','T','U','V','W','X','Y','Z',
    'F1','F2','F3','F4','F5','F10','F11','F12',
    '-','=','[',']',';',"'",',','.','/','\\',
    'TAB','SPACE','LEFT','RIGHT','UP','DOWN',
}
local KEY_CODE = {}
for i, key in ipairs(KEYS) do KEY_CODE[key] = i end

---------------------------------------------------------------------------
-- Safe reads
---------------------------------------------------------------------------
local function secret(v)
    if issecretvalue and issecretvalue(v) then return true end
    if canaccessvalue and not canaccessvalue(v) then return true end
    return false
end
-- Calls fn and returns (true, value), or (false) if it failed or is secret.
local function read(fn, ...)
    if type(fn) ~= 'function' then return false end
    local ok, value = pcall(fn, ...)
    if not ok or secret(value) then return false end
    return true, value
end
local UNKNOWN, NO, YES = 0, 1, 2
local function tri(fn, ...)
    local ok, value = read(fn, ...)
    if not ok then return UNKNOWN end
    return value and YES or NO
end

local function spellName(id)
    local ok, name
    if C_Spell and C_Spell.GetSpellName then ok, name = read(C_Spell.GetSpellName, id)
    elseif GetSpellInfo then ok, name = read(GetSpellInfo, id) end
    if ok and type(name) == 'string' then return name end
    return nil
end
local nameToAction = {}
local function loadNames()
    for action, spell in pairs(SPELLS) do
        nameToAction[spell[2]] = action
        local localized = spellName(spell[1])
        if localized then nameToAction[localized] = action end
    end
    -- Any direct heal can fill the emergency-heal slot; Flash Heal is preferred.
    nameToAction['Heal'] = 'heal'
    nameToAction['Greater Heal'] = 'heal'
    nameToAction['Lesser Heal'] = 'heal'
end
local function actionForSpell(id)
    if secret(id) or type(id) ~= 'number' then return nil end
    for action, spell in pairs(SPELLS) do
        if spell[1] == id then return action end
    end
    local name = spellName(id)
    return name and nameToAction[name]
end

---------------------------------------------------------------------------
-- Keys: find which key casts each spell by looking at the action bars
---------------------------------------------------------------------------
local BARS = {
    {'ACTIONBUTTON', 'ActionButton', 0},
    {'MULTIACTIONBAR1BUTTON', 'MultiBarBottomLeftButton', 60},
    {'MULTIACTIONBAR2BUTTON', 'MultiBarBottomRightButton', 48},
    {'MULTIACTIONBAR3BUTTON', 'MultiBarRightButton', 24},
    {'MULTIACTIONBAR4BUTTON', 'MultiBarLeftButton', 36},
    {'MULTIACTIONBAR5BUTTON', 'MultiBar5Button', 144},
    {'MULTIACTIONBAR6BUTTON', 'MultiBar6Button', 156},
    {'MULTIACTIONBAR7BUTTON', 'MultiBar7Button', 168},
}
local foundKeys, foundSpells, keysDirty = {}, {}, true -- foundSpells: the rank on the bar

local function parseKey(binding)
    if type(binding) ~= 'string' then return nil end
    local mods, rest = 0, binding
    for prefix, bit in pairs({SHIFT = 1, CTRL = 2, ALT = 4}) do
        local n
        rest, n = string.gsub(rest, prefix .. '%-', '', 1)
        if n > 0 then mods = mods + bit end
    end
    local code = KEY_CODE[rest]
    if not code then return nil end
    return {mods = mods, code = code, text = binding}
end
local function keyFor(command)
    if type(GetBindingKey) ~= 'function' then return nil end
    local ok, first, second = pcall(GetBindingKey, command)
    if not ok or secret(first) or secret(second) then return nil end
    return parseKey(first) or parseKey(second)
end
local function itemAction(item)
    if type(GetItemSpell) ~= 'function' and not (C_Item and C_Item.GetItemSpell) then return nil end
    local ok, name = read((C_Item and C_Item.GetItemSpell) or GetItemSpell, item)
    if not ok then return nil end
    if name == 'Drink' or name == 'Refreshment' then return 'drink' end
    if name == 'Food' then return 'food' end
    return nil
end
local function actionForSlot(slot)
    if type(GetActionInfo) ~= 'function' then return nil end
    local ok, kind, id = pcall(GetActionInfo, slot)
    if not ok or secret(kind) or secret(id) or not id then return nil end
    if kind == 'spell' then return actionForSpell(id), id end
    if kind == 'item' then return itemAction(id) end
    if kind == 'macro' then
        -- A macro slot reports the macro number, or on newer clients the spell.
        local got, spell = read(GetMacroSpell, id)
        if got and type(spell) == 'number' then
            local action = actionForSpell(spell)
            if action then return action, spell end
        end
        local gotItem, _, link = pcall(GetMacroItem or function() end, id)
        if gotItem and link and not secret(link) then return itemAction(link) end
        return actionForSpell(id), id
    end
    return nil
end
local function slotFor(bar, n)
    -- The button knows its real slot, including paging and Shadowform's own bar.
    local button = _G[bar[2] .. n]
    if type(button) == 'table' then
        local ok, slot = pcall(function() return button.action end)
        if ok and type(slot) == 'number' and not secret(slot) and slot > 0 then return slot end
    end
    if bar[3] == 0 then
        local ok, page = read(GetActionBarPage)
        local got, bonus = read(GetBonusBarOffset)
        page = ok and page or 1
        if page == 1 and got and type(bonus) == 'number' and bonus > 0 then page = 6 + bonus end
        return (page - 1) * 12 + n
    end
    return bar[3] + n
end
local function scanKeys()
    local keys, spells, isFlashHeal = {}, {}, false
    for _, bar in ipairs(BARS) do
        for n = 1, 12 do
            local key = keyFor(bar[1] .. n)
            if key then
                local action, spell = actionForSlot(slotFor(bar, n))
                local flash = action == 'heal' and spell and spellName(spell) == spellName(2061)
                if action and (not keys[action] or (flash and not isFlashHeal)) then
                    keys[action], spells[action] = key, type(spell) == 'number' and spell or nil
                    if flash then isFlashHeal = true end
                end
            end
        end
    end
    -- Priests have one form, so the first button of the stance bar is Shadowform.
    keys.shadowform = keys.shadowform or keyFor('SHAPESHIFTBUTTON1')
    keys.next_target = keyFor('TARGETNEARESTENEMY')
    keys.turn = keyFor('TURNRIGHT')
    keys.last_target = keyFor('TARGETLASTTARGET')
    keys.interact = keyFor('INTERACTTARGET')
    keys.turn_left = keyFor('TURNLEFT')
    keys.forward = keyFor('MOVEFORWARD')
    keys.jump = keyFor('JUMP')
    foundKeys, foundSpells, keysDirty = keys, spells, false
end

---------------------------------------------------------------------------
-- Casts, cooldowns and the global cooldown
---------------------------------------------------------------------------
local casting, castStarted = false, 0
local channeling, channelStarted = false, 0
local wanding, moving = false, false
local gcdStarted = -100            -- estimate from our own casts
local spellDone = {}               -- action -> time of last success
local lastCastHadBar = false
local successId, successSeq = 0, 0
local errorId, errorSeq, errorAt = 0, 0, -100
local targetSeq = 0
local painAt, painTarget = -100, -1

-- true / false, or nil if the client does not say.
local function cooldownActive(id)
    local fn = C_Spell and C_Spell.GetSpellCooldown
    if type(fn) == 'function' then
        local ok, info = pcall(fn, id)
        if ok and type(info) == 'table' and not secret(info) then
            -- isActive is documented as never secret, even in combat.
            local got, active = pcall(function() return info.isActive end)
            if got and not secret(active) and type(active) == 'boolean' then return active end
            local got2, start = pcall(function() return info.startTime end)
            local got3, length = pcall(function() return info.duration end)
            if got2 and got3 and not secret(start) and not secret(length)
               and type(start) == 'number' and type(length) == 'number' then
                return length > 0 and start + length > GetTime()
            end
        end
        return nil
    end
    if type(GetSpellCooldown) == 'function' then
        local ok, start, length = pcall(GetSpellCooldown, id)
        if ok and not secret(start) and not secret(length)
           and type(start) == 'number' and type(length) == 'number' then
            return length > 0 and start + length > GetTime()
        end
    end
    return nil
end
local function gcdActive()
    local since = GetTime() - gcdStarted
    local active = cooldownActive(61304) -- the client's global cooldown "spell"
    if active == nil then return since < GCD_SECONDS end
    -- The client publishes the cooldown a moment after the cast event.
    return active or since < 0.2
end
local function isReady(action)
    local since = GetTime() - (spellDone[action] or -100)
    if since < 0.3 then return false end -- cooldown not published yet
    local active = cooldownActive(foundSpells[action] or SPELLS[action][1])
    if active == nil then return since >= (BASE_COOLDOWN[action] or 0) end
    return not active
end

local function report(kind)
    -- A specific reason and the generic "failed" often arrive together.
    if kind == 'failed' and errorId ~= 0 and errorId ~= ERROR.failed
       and GetTime() - errorAt < 0.5 then return end
    errorId, errorAt = ERROR[kind], GetTime()
    errorSeq = (errorSeq + 1) % 16
end
local function classify(message)
    if secret(message) or type(message) ~= 'string' then return nil end
    if message == ERR_OUT_OF_RANGE or message == ERR_SPELL_OUT_OF_RANGE
       or message == SPELL_FAILED_OUT_OF_RANGE then return 'range' end
    if message == SPELL_FAILED_LINE_OF_SIGHT then return 'los' end
    if message == SPELL_FAILED_UNIT_NOT_INFRONT or message == ERR_BADATTACKFACING then return 'facing' end
    if message == ERR_OUT_OF_MANA then return 'mana' end
    local low = string.lower(message)
    local function has(text) return string.find(low, text, 1, true) end
    if has('out of range') or has('too far away') then return 'range' end
    if has('line of sight') then return 'los' end
    if has('in front of you') or has('facing the wrong way') then return 'facing' end
    if has('not enough mana') then return 'mana' end
    return nil
end
local function succeeded(id)
    local action = actionForSpell(id)
    if action == 'wand' then return end -- every wand shot reports a success
    local known = not secret(id) and type(id) == 'number'
    if known and not action then return end -- some other spell or an item
    -- 31 = a cast succeeded but the client hides which one.
    successId = action and ACTION_INDEX[action] or 31
    successSeq = (successSeq + 1) % 16
    if action then spellDone[action] = GetTime() end
    if action == 'pain' then painAt, painTarget = GetTime(), targetSeq end
end

local handlers = {}
function handlers.UNIT_SPELLCAST_START()
    casting, castStarted, lastCastHadBar = true, GetTime(), true
    gcdStarted = GetTime() -- the global cooldown runs from the START of a cast
end
function handlers.UNIT_SPELLCAST_DELAYED() castStarted = GetTime() end
function handlers.UNIT_SPELLCAST_STOP() casting = false end
handlers.UNIT_SPELLCAST_INTERRUPTED = function()
    casting, lastCastHadBar = false, false
    report('failed')
end
-- FAILED also fires for a key pressed during another cast, so it must not
-- clear the casting flag: STOP always follows when a real cast ends.
function handlers.UNIT_SPELLCAST_FAILED()
    if not casting then lastCastHadBar = false end
    report('failed')
end
function handlers.UNIT_SPELLCAST_CHANNEL_START()
    channeling, channelStarted = true, GetTime()
    gcdStarted = GetTime()
end
function handlers.UNIT_SPELLCAST_CHANNEL_UPDATE() channelStarted = GetTime() end
function handlers.UNIT_SPELLCAST_CHANNEL_STOP() channeling = false end
function handlers.UNIT_SPELLCAST_SUCCEEDED(_, _, id)
    -- A channel reports success as it begins, so leave `channeling` alone.
    if not lastCastHadBar and not channeling and actionForSpell(id) ~= 'wand' then
        gcdStarted = GetTime() -- instant spell
    end
    lastCastHadBar = false
    succeeded(id)
end
local playerOnly = {}
for name in pairs(handlers) do playerOnly[name] = true end
function handlers.START_AUTOREPEAT_SPELL() wanding = true end
function handlers.STOP_AUTOREPEAT_SPELL() wanding = false end
function handlers.PLAYER_STARTED_MOVING() moving = true end
function handlers.PLAYER_STOPPED_MOVING() moving = false end
function handlers.PLAYER_TARGET_CHANGED() targetSeq = (targetSeq + 1) % 16 end
function handlers.UI_ERROR_MESSAGE(_, message)
    local kind = classify(message)
    if kind then report(kind) end
end
function handlers.UNIT_COMBAT(unit, what, _, _, school)
    if unit ~= 'target' or secret(what) or (what ~= 'RESIST' and what ~= 'MISS') then return end
    if secret(school) or type(school) ~= 'number' or math.floor(school / 32) % 2 ~= 1 then return end
    if painTarget == targetSeq and GetTime() - painAt < 1 then
        painAt = -100
        report('resist')
    end
end

---------------------------------------------------------------------------
-- Looting: when a loot window opens, take what the rules allow and close it
---------------------------------------------------------------------------
local lootOpen, lootBlocked, lootSeq = false, false, 0
local bodyDone -- the selected body has been looted
do
    local started, waitingFor, visit = false, nil, 0
    local noRoom = {} -- slots of this window that do not fit into the bags

    -- true or false, or nil if the client does not say what the item is
    local function wanted(slot)
        local ok, _, name, _, currency, quality, locked, quest, _, _, coin = pcall(GetLootSlotInfo, slot)
        if not ok or secret(name) or secret(locked) then return nil end
        if name == nil or locked then return false end -- already taken, or not ours
        if (not secret(coin) and coin) or (not secret(currency) and currency) then return LOOT.money end
        if not secret(quest) and quest then return LOOT.quest end
        local low = string.lower(name)
        if LOOT.names[low] then return true end
        for _, text in ipairs(LOOT.contains) do
            if string.find(low, text, 1, true) then return true end
        end
        for _, pattern in ipairs(LOOT.patterns) do
            local valid, found = pcall(string.find, name, pattern)
            if valid and found then return true end
        end
        local got, link = read(GetLootSlotLink, slot)
        link = got and type(link) == 'string' and link or nil
        local id = link and tonumber(string.match(link, 'item:(%d+)'))
        if id and LOOT.ids[id] then return true end
        if (secret(quality) or type(quality) ~= 'number') and link then
            local known, _, _, itemQuality = pcall(GetItemInfo, link)
            quality = known and itemQuality or nil
        end
        if secret(quality) or type(quality) ~= 'number' then return nil end
        if LOOT.quality[quality] then return true end
        if next(LOOT.ids) and not id then return nil end
        return false
    end
    local takeNext
    -- Leave this item, but take the rest: money always fits, and other items may stack.
    local function leaveSlot()
        noRoom[waitingFor], waitingFor = true, nil
        lootBlocked = true
        takeNext()
    end
    function takeNext()
        local ok, count = read(GetNumLootItems)
        local unreadable = not ok or type(count) ~= 'number'
        for slot = 1, unreadable and 0 or count do
            local take = not noRoom[slot] and wanted(slot)
            if take == nil then unreadable = true end
            if take then
                waitingFor = slot
                local thisVisit = visit
                pcall(LootSlot, slot)
                C_Timer.After(2, function()
                    if visit == thisVisit and waitingFor == slot then leaveSlot() end
                end)
                return
            end
        end
        if unreadable then lootBlocked = true end -- say so instead of leaving it silently
        pcall(CloseLoot)
    end
    local function later(delay)
        local thisVisit = visit
        C_Timer.After(delay, function()
            if visit == thisVisit and not waitingFor then takeNext() end
        end)
    end
    local function opened()
        lootOpen = true
        if LOOT.enabled and not started then
            started = true
            later(.15)
        end
    end
    handlers.LOOT_READY, handlers.LOOT_OPENED = opened, opened
    local otherErrors = handlers.UI_ERROR_MESSAGE
    function handlers.UI_ERROR_MESSAGE(id, message)
        if waitingFor and not secret(message) and message == (ERR_INV_FULL or 'Inventory is full.') then
            leaveSlot()
        else
            otherErrors(id, message)
        end
    end
    function handlers.LOOT_SLOT_CLEARED(slot)
        if waitingFor and slot == waitingFor then
            waitingFor = nil
            later(.15)
        end
    end
    function handlers.LOOT_BIND_CONFIRM(slot)
        if LOOT.enabled and slot == waitingFor and type(ConfirmLootSlot) == 'function' then
            pcall(ConfirmLootSlot, slot)
        end
    end
    function handlers.LOOT_CLOSED()
        if lootOpen then
            lootSeq = (lootSeq + 1) % 16
            bodyDone = targetSeq
        end
        lootOpen, started, waitingFor, visit = false, false, nil, visit + 1
        noRoom = {}
    end
    -- WoW's own Auto Loot would take everything before the rules apply.
    function handlers.CVAR_UPDATE()
        if not LOOT.enabled then return end
        local ok, value = read((C_CVar and C_CVar.GetCVar) or GetCVar, 'autoLootDefault')
        if not ok or value ~= '0' then
            pcall((C_CVar and C_CVar.SetCVar) or SetCVar, 'autoLootDefault', '0')
        end
    end
    function handlers.BAG_UPDATE_DELAYED() lootBlocked = false end
end

-- With click-to-move on, "Interact With Target" walks to a body and loots it. It is
-- on only while a dead enemy that you have not looted is selected, then your own
-- setting comes back.
local walkToBody
-- WoW's Interact Key opens the nearest body without selecting it. It is on for
-- two minutes after each fight, for bodies that were left behind when another enemy came.
local openNearest
local function setCVar(name, value) return pcall((C_CVar and C_CVar.SetCVar) or SetCVar, name, value) end
local function getCVar(name) return read((C_CVar and C_CVar.GetCVar) or GetCVar, name) end
do
    local before, fightEnded = {}, nil
    local wantedValues = {SoftTargetInteract = '3', SoftTargetInteractArc = '2'} -- always, all around
    function openNearest(inFight, possible)
        if inFight then fightEnded = GetTime() return end -- settings may be locked in a fight
        local on = possible and LOOT.enabled and LOOT.walk and fightEnded and GetTime() - fightEnded < 120
        for name, value in pairs(wantedValues) do
            if on and before[name] == nil then
                local ok, old = getCVar(name)
                if ok and old and setCVar(name, value) then before[name] = old end
            elseif not on and before[name] ~= nil then
                if setCVar(name, before[name]) then before[name] = nil end
            end
        end
    end
end
do
    local before
    local function set(value) return setCVar('autoInteract', value) end
    function walkToBody(wanted)
        if not wanted or bodyDone ~= targetSeq then bodyDone = nil end
        wanted = wanted and not bodyDone and LOOT.enabled and LOOT.walk
        if wanted and before == nil then
            local ok, value = getCVar('autoInteract')
            if ok and set('1') then before = value or '0' end
        elseif not wanted and before ~= nil then
            if set(before) then before = nil end
        end
    end
    function handlers.PLAYER_LOGOUT()
        walkToBody(false)
        openNearest(false, false)
    end
end

local function markKeysDirty() keysDirty = true end
for _, name in ipairs({'UPDATE_BINDINGS', 'ACTIONBAR_SLOT_CHANGED', 'ACTIONBAR_PAGE_CHANGED',
    'UPDATE_BONUS_ACTIONBAR', 'UPDATE_SHAPESHIFT_FORM', 'UPDATE_MACROS', 'SPELLS_CHANGED'}) do
    handlers[name] = markKeysDirty
end
function handlers.PLAYER_ENTERING_WORLD()
    casting, channeling, moving = false, false, false
    loadNames()
    keysDirty = true
    handlers.CVAR_UPDATE()
end

---------------------------------------------------------------------------
-- Buffs
---------------------------------------------------------------------------
local function inCombat()
    local ok, value = read(InCombatLockdown)
    return ok and value and true or false
end
-- "No" is only trustworthy out of combat, when auras are not restricted.
local function hasBuff(name, filter)
    if not name or not AuraUtil or not AuraUtil.FindAuraByName then return UNKNOWN end
    local ok, found = read(AuraUtil.FindAuraByName, name, 'player', filter or 'HELPFUL')
    if not ok then return UNKNOWN end
    if found ~= nil then return YES end
    if inCombat() then return UNKNOWN end
    if C_Secrets and C_Secrets.ShouldAurasBeSecret then
        local got, restricted = read(C_Secrets.ShouldAurasBeSecret)
        if not got or restricted then return UNKNOWN end
    end
    return NO
end
local function buffFor(action) return hasBuff(spellName(SPELLS[action][1]) or SPELLS[action][2]) end
-- Yes while a new shield is not needed or not possible, because Weakened Soul is still there.
local function shieldState()
    local weakened = hasBuff(spellName(6788) or 'Weakened Soul', 'HARMFUL')
    return weakened == YES and YES or buffFor('shield')
end
local function shadowformState()
    local ok, form = read(GetShapeshiftForm)
    if ok and type(form) == 'number' and form > 0 then return YES end
    return buffFor('shadowform')
end

---------------------------------------------------------------------------
-- Surroundings: range, attackers and where you stand
---------------------------------------------------------------------------
-- In range of the spells that open a fight.
local function inRange()
    local action = foundSpells.mind_blast and 'mind_blast' or 'pain'
    local name = spellName(foundSpells[action] or SPELLS[action][1]) or SPELLS[action][2]
    local ok, value = read(C_Spell and C_Spell.IsSpellInRange, name, 'target')
    if not ok or value == nil then return UNKNOWN end
    return (value == true or value == 1) and YES or NO
end
local function targetOnMe()
    local ok, threat = read(UnitThreatSituation, 'player', 'target')
    if ok and type(threat) == 'number' and threat >= 2 then return YES end
    return tri(UnitIsUnit, 'targettarget', 'player')
end
-- How many enemies with a nameplate attack you, and how many of them stand
-- within about 8 yards. 7 means the client would not say.
local function countAttackers()
    local attackers, near = 0, 0
    for i = 1, 40 do
        local unit = 'nameplate' .. i
        if tri(UnitExists, unit) == YES and tri(UnitCanAttack, 'player', unit) == YES
           and tri(UnitIsDeadOrGhost, unit) == NO then
            local ok, threat = read(UnitThreatSituation, 'player', unit)
            if not ok then return 7, 7 end
            if type(threat) == 'number' and threat >= 2 then
                attackers = attackers + 1
                local got, close = read(CheckInteractDistance, unit, 2)
                if not got then near = 7 elseif close and near < 6 then near = near + 1 end
            end
        end
    end
    return math.min(attackers, 6), near
end
local function position()
    if type(UnitPosition) ~= 'function' then return nil end
    local ok, x, y, _, map = pcall(UnitPosition, 'player')
    local got, facing = read(GetPlayerFacing)
    if not ok or not got or secret(x) or secret(y) or secret(map) or type(x) ~= 'number'
       or type(y) ~= 'number' or type(map) ~= 'number' or type(facing) ~= 'number' then return nil end
    local px, py = math.floor(x * 10 + 262144.5), math.floor(y * 10 + 262144.5)
    if px < 0 or py < 0 or px >= 524288 or py >= 524288 then return nil end
    return px, py, map % 4096, math.floor(facing / (2 * math.pi) * 1024 + .5) % 1024
end

---------------------------------------------------------------------------
-- A marker on the target's nameplate, so PriestBot sees where to walk
---------------------------------------------------------------------------
do
    local shown -- the marker itself: WoW hands a nameplate's frame on to other enemies
    local function markerOf(plate)
        local owner = plate.UnitFrame or plate
        if owner.PriestBridgeMarker then return owner.PriestBridgeMarker end
        local marker = {}
        for i, c in ipairs({{0, .92, .68}, {1, .22, .8}, {1, .79, .14}}) do
            local t = owner:CreateTexture(nil, 'OVERLAY')
            t:SetSize(8, 8)
            t:SetPoint('BOTTOMLEFT', owner, 'TOP', -28 + i * 12, 7)
            t:SetColorTexture(c[1], c[2], c[3], 1)
            marker[i] = t
        end
        owner.PriestBridgeMarker = marker
        return marker
    end
    local function setShown(marker, on)
        for _, t in ipairs(marker) do
            if on then t:Show() else t:Hide() end
        end
    end
    local function refresh()
        local ok, plate = read(C_NamePlate and C_NamePlate.GetNamePlateForUnit, 'target')
        if not ok or tri(UnitCanAttack, 'player', 'target') ~= YES then plate = nil end
        local made, marker = pcall(markerOf, plate)
        if not made then marker = nil end
        if marker == shown then return end
        if shown then pcall(setShown, shown, false) end
        shown = nil
        if marker and pcall(setShown, marker, true) then shown = marker end
    end
    local bumpTarget = handlers.PLAYER_TARGET_CHANGED
    function handlers.PLAYER_TARGET_CHANGED() bumpTarget(); refresh() end
    handlers.NAME_PLATE_UNIT_ADDED, handlers.NAME_PLATE_UNIT_REMOVED = refresh, refresh
end

---------------------------------------------------------------------------
-- Drawing
---------------------------------------------------------------------------
local ROOT = CreateFrame('Frame', 'PriestBridgeFrame', UIParent)
ROOT:SetSize(160, 88)
ROOT:SetFrameStrata('TOOLTIP')
ROOT:SetFrameLevel(9000) -- above the tooltip of an enemy under the mouse, which opens in this corner
local CORNERS = {
    bottomright = {'BOTTOMRIGHT', -12, 12}, bottomleft = {'BOTTOMLEFT', 12, 12},
    topright = {'TOPRIGHT', -12, -12}, topleft = {'TOPLEFT', 12, -12},
}
local function layout()
    -- Draw one unit per physical pixel so tiles are never blurred by UI scale.
    pcall(function()
        ROOT:SetIgnoreParentScale(true)
        local _, height = GetPhysicalScreenSize()
        ROOT:SetScale(768 / height)
    end)
    local saved = type(PriestBridgeSettings) == 'table' and PriestBridgeSettings.corner
    local at = CORNERS[saved] or CORNERS.bottomright
    ROOT:ClearAllPoints()
    ROOT:SetPoint(at[1], UIParent, at[1], at[2], at[3])
end

local function square(x, y, size, r, g, b, layer)
    local t = ROOT:CreateTexture(nil, layer or 'OVERLAY')
    t:SetSize(size, size)
    t:SetPoint('TOPLEFT', ROOT, 'TOPLEFT', x, -y)
    t:SetColorTexture(r, g, b, 1)
    return t
end
local backdrop = ROOT:CreateTexture(nil, 'BACKGROUND')
backdrop:SetAllPoints(ROOT)
backdrop:SetColorTexture(0, 0, 0, 1)
square(0, 0, 12, 1, 0, 1)
square(16, 0, 12, 0, 1, 1)
square(32, 0, 12, 1, 1, 0)
local function bar(y, r, g, b)
    local s = CreateFrame('StatusBar', nil, ROOT)
    s:SetSize(160, 6)
    s:SetPoint('TOPLEFT', ROOT, 'TOPLEFT', 0, -y)
    s:SetStatusBarTexture('Interface\\Buttons\\WHITE8X8')
    s:SetStatusBarColor(r, g, b, 1)
    s:SetMinMaxValues(0, 1)
    s:SetValue(0)
    return s
end
local hpBar, manaBar, targetBar = bar(14, 0, 1, 0), bar(22, 0, .38, 1), bar(30, 1, 0, 0)
local tiles = {}
for i = 0, TILE_COUNT - 1 do
    tiles[i + 1] = square((i % TILES_PER_ROW) * STEP, 39 + math.floor(i / TILES_PER_ROW) * STEP, TILE, 0, 0, 0)
end

-- Health may be secret in combat. Native bars accept it without us reading it.
local function paintBar(b, unit, maximum, current, extra)
    local ok = pcall(function()
        b:SetMinMaxValues(0, maximum(unit, extra))
        b:SetValue(current(unit, extra))
    end)
    if not ok then b:SetMinMaxValues(0, 1); b:SetValue(0) end
end

local heartbeat, keyPage, keyTicks = 0, 0, 0
local attackers, near, countedAt = 7, 7, -100
local function collect()
    local v = {version = PROTOCOL, heartbeat = heartbeat}
    local function flag(x) return x and 1 or 0 end
    v.gcd, v.casting, v.channeling = flag(gcdActive()), flag(casting), flag(channeling)
    v.wanding, v.combat, v.moving = flag(wanding), flag(inCombat()), flag(moving)
    local ok, focus = read(GetCurrentKeyBoardFocus)
    v.typing = flag(ok and focus ~= nil)
    v.player_dead = flag(tri(UnitIsDeadOrGhost, 'player') == YES)
    v.target_exists = tri(UnitExists, 'target')
    v.target_dead, v.target_attackable = UNKNOWN, UNKNOWN
    if v.target_exists == YES then
        v.target_dead = tri(UnitIsDeadOrGhost, 'target')
        v.target_attackable = tri(UnitCanAttack, 'player', 'target')
        -- Never fight players or a mob someone else has already tagged.
        if tri(UnitIsPlayer, 'target') == YES or tri(UnitIsTapDenied, 'target') == YES then
            v.target_attackable = NO
        end
    end
    walkToBody(v.target_dead == YES and v.player_dead == 0 and v.combat == 0)
    openNearest(v.combat == 1, v.player_dead == 0)
    v.target_loot = UNKNOWN
    if v.target_dead == YES then
        local ok, guid = read(UnitGUID, 'target')
        if ok and guid then v.target_loot = tri(CanLootUnit, guid) end
    end
    v.shadowform, v.shield = shadowformState(), shieldState()
    v.inner_fire, v.fortitude = buffFor('inner_fire'), buffFor('fortitude')
    v.drinking = flag(hasBuff('Drink') == YES or hasBuff('Refreshment') == YES)
    v.eating = flag(hasBuff('Food') == YES)
    v.ready = 0
    for i = 1, COOLDOWN_ACTIONS do
        if isReady(ACTIONS[i]) then v.ready = v.ready + 2 ^ (i - 1) end
    end
    v.success_id, v.success_seq = successId, successSeq
    v.error_id, v.error_seq, v.target_seq = errorId, errorSeq, targetSeq
    v.loot_open, v.loot_blocked = flag(lootOpen), flag(lootBlocked)
    v.loot_seq, v.loot_rules = lootSeq, LOOT.signature
    v.in_range, v.target_on_me = UNKNOWN, UNKNOWN
    if v.target_exists == YES then v.in_range, v.target_on_me = inRange(), targetOnMe() end
    if GetTime() - countedAt >= .2 then
        attackers, near = countAttackers()
        countedAt = GetTime()
    end
    v.attackers, v.near = attackers, near
    local gotPlates, plates = read((C_CVar and C_CVar.GetCVar) or GetCVar, 'nameplateShowEnemies')
    v.nameplates = gotPlates and plates ~= nil and (plates == '1' and YES or NO) or UNKNOWN
    v.well_fed = hasBuff('Well Fed')
    local x, y, map, facing = position()
    v.pos_ok, v.pos_x, v.pos_y, v.map_id, v.facing = flag(x), x or 0, y or 0, map or 0, facing or 0
    local key = foundKeys[ACTIONS[keyPage + 1]]
    v.key_index, v.key_mods, v.key_code = keyPage, key and key.mods or 0, key and key.code or 0
    return v
end
local function draw(v)
    local bits, sum = {}, 0
    for _, field in ipairs(FIELDS) do
        local value = field[1] == 'checksum' and sum % 256 or v[field[1]]
        for _ = 1, field[2] do
            local b = value % 2
            value = (value - b) / 2
            bits[#bits + 1] = b
            local i = #bits
            if field[1] ~= 'checksum' then sum = sum + b * (i * i + 7 * i + 3) end
        end
    end
    for i = 1, TILE_COUNT do
        tiles[i]:SetColorTexture(bits[3 * i - 2] or 0, bits[3 * i - 1] or 0, bits[3 * i] or 0, 1)
    end
end

local sinceDraw = 0
local function update(_, dt)
    sinceDraw = sinceDraw + dt
    if sinceDraw < 0.03 then return end
    sinceDraw = 0
    local now = GetTime()
    -- Safety net in case an end event is ever missed.
    if casting and now - castStarted > 5 then casting = false end
    if channeling and now - channelStarted > 5 then channeling = false end
    if keysDirty then pcall(scanKeys) end
    paintBar(hpBar, 'player', UnitHealthMax, UnitHealth)
    paintBar(manaBar, 'player', UnitPowerMax, UnitPower, 0)
    paintBar(targetBar, 'target', UnitHealthMax, UnitHealth)
    heartbeat = (heartbeat + 1) % 16
    keyTicks = keyTicks + 1
    if keyTicks >= 5 then keyTicks, keyPage = 0, (keyPage + 1) % #ACTIONS end
    draw(collect())
end

local EVENTS = CreateFrame('Frame')
for name in pairs(handlers) do pcall(function() EVENTS:RegisterEvent(name) end) end
EVENTS:SetScript('OnEvent', function(_, event, ...)
    if playerOnly[event] and (...) ~= 'player' then return end
    pcall(handlers[event], ...)
end)
ROOT:SetScript('OnUpdate', update)
local LOADER = CreateFrame('Frame')
LOADER:RegisterEvent('ADDON_LOADED')
LOADER:RegisterEvent('DISPLAY_SIZE_CHANGED')
LOADER:SetScript('OnEvent', function(_, event, name)
    if event == 'DISPLAY_SIZE_CHANGED' or name == 'PriestBridge' then layout() end
end)
loadNames()
layout()
ROOT:Show()

SLASH_PRIESTBRIDGE1, SLASH_PRIESTBRIDGE2 = '/priestbridge', '/pb'
SlashCmdList.PRIESTBRIDGE = function(msg)
    msg = string.lower(msg or '')
    if CORNERS[msg] then
        if type(PriestBridgeSettings) ~= 'table' then PriestBridgeSettings = {} end
        PriestBridgeSettings.corner = msg
        layout()
    elseif msg == 'hide' then ROOT:Hide()
    elseif msg == 'show' then ROOT:Show()
    elseif msg == 'keys' then
        scanKeys()
        for _, action in ipairs(ACTIONS) do
            print('PriestBridge ' .. action .. ': ' .. (foundKeys[action] and foundKeys[action].text or 'no key found'))
        end
    elseif msg == 'gcd' then
        print('PriestBridge global cooldown source: ' ..
            (cooldownActive(61304) == nil and 'timed from your casts (client value hidden)' or 'game client'))
    else
        print('PriestBridge v1.7.2: /pb keys | gcd | show | hide | bottomright | bottomleft | topright | topleft')
    end
end
