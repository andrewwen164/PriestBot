-- PriestBridge v0.36.8. Client-side telemetry and opt-in selective loot.
-- No game-memory access, sockets, arbitrary filesystem access or protected game actions.
-- Modern combat secrets: never compare/calculate/display text from secret health values.
-- Health/mana/target bars use the native StatusBar widget, as in v0.6.
-- The optional top-line status strip is based solely on addon events and may be
-- unsupported/restricted on some clients; disable it with /pb signals off.

local FRAME_WIDTH, FRAME_HEIGHT = 552, 136
local ROOT = CreateFrame('Frame', 'PriestBridgeFrame', UIParent)
ROOT:SetSize(FRAME_WIDTH, FRAME_HEIGHT)
ROOT:SetPoint('TOPLEFT', UIParent, 'TOPLEFT', 20, -165)
ROOT:SetFrameStrata('HIGH')
ROOT:SetClampedToScreen(true)
ROOT:Show()

local function square(x, size, r, g, b)
    local t = ROOT:CreateTexture(nil, 'OVERLAY')
    t:SetSize(size, size)
    t:SetPoint('TOPLEFT', ROOT, 'TOPLEFT', x, 0)
    t:SetColorTexture(r, g, b, 1)
    return t
end
square(0, 12, 1, 0, 1)
square(16, 12, 0, 1, 1)
square(32, 12, 1, 1, 0)
-- Only visible in compact mode. The Python reader uses this sentinel to
-- select the compact bar/sidecar geometry; old readers safely fail closed.
local compactMarker = square(156, 8, .15, .9, .4)
compactMarker:SetShown(false)

local function makeBar(y, r, g, b)
    local bar = CreateFrame('StatusBar', nil, ROOT)
    bar:SetSize(160, 12)
    bar:SetPoint('TOPLEFT', ROOT, 'TOPLEFT', 0, -y)
    bar:SetStatusBarTexture('Interface\\Buttons\\WHITE8X8')
    bar:SetStatusBarColor(r, g, b, 1)
    bar:SetMinMaxValues(0, 1)
    bar:SetValue(0)
    local bg = bar:CreateTexture(nil, 'BACKGROUND')
    bg:SetAllPoints(bar)
    bg:SetColorTexture(0.10, 0.10, 0.10, 1)
    return bar
end

local hp = makeBar(20, 0, 1, 0)
local mana = makeBar(40, 0, 0.38, 1)
local enemy = makeBar(60, 1, 0, 0)
local errors = 0
local refreshTargetState
local refreshPullRanges
local refreshMobCounts
local refreshTapDenied
local refreshWellFed
local refreshGCD
local refreshPatrolPose
local refreshLootFilter
-- Forward-declare the pose shared by /pb patrolpos and the periodic updater.
-- Lua locals are lexical: declaring this below SlashCmdList would make the
-- slash command read a different (global) variable and report UNKNOWN.
local patrolPose
local function paint(bar, unit, isMana)
    local ok = pcall(function()
        if not UnitExists(unit) then
            bar:SetMinMaxValues(0, 1)
            bar:SetValue(0)
            return
        end
        if isMana then
            bar:SetMinMaxValues(0, UnitPowerMax(unit, 0))
            bar:SetValue(UnitPower(unit, 0))
        else
            bar:SetMinMaxValues(0, UnitHealthMax(unit))
            bar:SetValue(UnitHealth(unit))
        end
    end)
    if not ok then
        errors = errors + 1
        bar:SetMinMaxValues(0, 1)
        bar:SetValue(0)
        if errors == 1 then
            print('|cffff7777PriestBridge: a native bar failed to render.|r')
        end
    end
end
local function refresh()
    paint(hp, 'player', false)
    paint(mana, 'player', true)
    paint(enemy, 'target', false)
    if refreshTargetState then refreshTargetState() end
    if refreshPullRanges then refreshPullRanges() end
    if refreshMobCounts then refreshMobCounts() end
    if refreshTargetAttacking then refreshTargetAttacking() end
    if refreshTapDenied then refreshTapDenied() end
    if refreshWellFed then refreshWellFed() end
    if refreshGCD then refreshGCD() end
    if refreshPatrolPose then refreshPatrolPose() end
    if refreshLootFilter then refreshLootFilter() end
end

-- Protocol v0.7, y=0, all squares display-only, event-driven.
-- x48 = teal protocol marker. If missing, Python treats new signals as unavailable.
-- x60 = casting green/idle gray; x76 = range orange/LoS purple/facing blue/failed red/none gray.
-- x96,108,120,132 = event sequence counter bits (0..15); white = 1, gray = 0.
-- This counter prevents Python from re-applying stale errors on every screenshot.
local marker = square(48, 8, 0, 0.8, 0.4)
local castingPixel = square(60, 10, .3, .3, .3)
local errorPixel = square(76, 10, .3, .3, .3)
local bits = {}
for i=1,4 do bits[i] = square(96 + (i-1)*12, 8, .25, .25, .25) end

-- v0.8 additional row (y=84) is APPENDED; all v0.7 bar coordinates remain.
-- x0 teal version marker; x16 shield aura; x32 target SW:P aura.
-- Aura colors: green = API-verified present, red = API-verified missing,
-- amber = successful-cast timer estimate, gray = unknown/unreadable.
-- x48 last confirmed cast: shield green, Pain magenta, Smite white, Mind Blast orange,
-- heal cyan, none gray. x64..100 = success counter bits.
-- x112..148 = target-generation counter bits. All bits are 4-bit modulo 16.
local function squareOnRow(x, y, size, r, g, b)
    local t = ROOT:CreateTexture(nil, 'OVERLAY')
    t:SetSize(size, size)
    t:SetPoint('TOPLEFT', ROOT, 'TOPLEFT', x, -y)
    t:SetColorTexture(r, g, b, 1)
    return t
end
local marker08 = squareOnRow(0,84,8,0,.7,.7)
local shieldPixel = squareOnRow(16,84,10,.3,.3,.3)
local painPixel = squareOnRow(32,84,10,.3,.3,.3)
local successPixel = squareOnRow(48,84,10,.3,.3,.3)
-- v0.25.4 optional self-buff sidecar, uniquely marked for older reader safety.
local buffMarker = squareOnRow(160,84,8,.2,.6,.9)
local fortitudePixel = squareOnRow(176,84,10,.3,.3,.3)
local innerFirePixel = squareOnRow(192,84,10,.3,.3,.3)
local successBits, targetBits = {}, {}
for i=1,4 do
    successBits[i] = squareOnRow(64+(i-1)*12,84,8,.25,.25,.25)
    targetBits[i] = squareOnRow(112+(i-1)*12,84,8,.25,.25,.25)
end
-- v0.26 uses unused tail of the v0.8 row (normal y84 / compact y37).
-- x212=protocol marker, x224=target exists, x236=target dead.
-- Each flag: green=true, red=false, gray=unknown/secret/unavailable.
-- The v0.25.4 buff pixels at x160/176/192 remain unchanged.
local targetStateMarker = squareOnRow(212,84,8,0,.6,1)
local targetExistsPixel = squareOnRow(224,84,8,.3,.3,.3)
local targetDeadPixel = squareOnRow(236,84,8,.3,.3,.3)
local targetExistsState, targetDeadState = 'unknown','unknown'
local function safeTargetFlag(fn)
    if type(fn) ~= 'function' then return 'unknown' end
    local ok, value = pcall(fn, 'target')
    if not ok then return 'unknown' end
    if issecretvalue and issecretvalue(value) then return 'unknown' end
    if canaccessvalue and not canaccessvalue(value) then return 'unknown' end
    if value == nil then return 'unknown' end
    return value and 'yes' or 'no'
end
local function paintTargetFlag(tile, value)
    if value == 'yes' then tile:SetColorTexture(0,1,0,1)
    elseif value == 'no' then tile:SetColorTexture(1,0,0,1)
    else tile:SetColorTexture(.3,.3,.3,1) end
end
refreshTargetState = function()
    local exists = safeTargetFlag(UnitExists)
    local dead = 'unknown'
    if exists == 'yes' then dead = safeTargetFlag(UnitIsDeadOrGhost) end
    targetExistsState, targetDeadState = exists, dead
    paintTargetFlag(targetExistsPixel, exists)
    paintTargetFlag(targetDeadPixel, dead)
end
-- v0.28: actual spell-range test, rather than counting forward steps.
-- Each of the four ranges uses green=in, red=out, gray=unavailable.
-- C_Spell.IsSpellInRange is readable on Forever open-world tests; if the
-- client ever returns a protected secret, never compare it or infer distance.
-- The version marker is independent of v0.26 target existence/death.
local pullRangeMarker = squareOnRow(248,84,8,.82,.4,1)
local pullRangePixels = {
    mind_blast = squareOnRow(260,84,8,.3,.3,.3),
    pain = squareOnRow(272,84,8,.3,.3,.3),
    smite = squareOnRow(284,84,8,.3,.3,.3),
    shoot = squareOnRow(296,84,8,.3,.3,.3),
}
local pullRangeSpells = {
    mind_blast = 'Mind Blast', pain = 'Shadow Word: Pain',
    smite = 'Smite', shoot = 'Shoot',
}
local pullRanges = {}
local function safePullRange(name)
    if not C_Spell or type(C_Spell.IsSpellInRange) ~= 'function' then return 'unknown' end
    local ok, value = pcall(C_Spell.IsSpellInRange, name, 'target')
    if not ok or value == nil then return 'unknown' end
    if issecretvalue and issecretvalue(value) then return 'unknown' end
    if canaccessvalue and not canaccessvalue(value) then return 'unknown' end
    if type(value) ~= 'boolean' then return 'unknown' end
    return value and 'in' or 'out'
end
refreshPullRanges = function()
    for key, spell in pairs(pullRangeSpells) do
        local status = safePullRange(spell)
        pullRanges[key] = status
        local tile = pullRangePixels[key]
        if status == 'in' then tile:SetColorTexture(0,1,0,1)
        elseif status == 'out' then tile:SetColorTexture(1,0,0,1)
        else tile:SetColorTexture(.3,.3,.3,1) end
    end
end

-- v0.31.1 optional tap/claim status: teal marker x400 and tri-state
-- x412, appended beyond mob counts. Green=DENIED, red=NOT denied, gray=unknown.
-- Do not treat restricted or missing UnitIsTapDenied as a free mob.
local tapMarker = squareOnRow(400,84,8,.15,.85,.9)
local tapTile = squareOnRow(412,84,10,.3,.3,.3)
local tapDeniedState = 'unknown'
refreshTapDenied = function()
    local status = 'unknown'
    local exists = safeTargetFlag(UnitExists)
    if exists == 'yes' then
        -- safeTargetFlag is defined earlier, performs protected/secret checks.
        status = safeTargetFlag(UnitIsTapDenied)
    end
    tapDeniedState = status
    if status == 'yes' then tapTile:SetColorTexture(0,1,0,1)
    elseif status == 'no' then tapTile:SetColorTexture(1,0,0,1)
    else tapTile:SetColorTexture(.3,.3,.3,1) end
end

-- v0.31 optional read-only threat/nameplate counter sidecar. Four 10px
-- value tiles are appended at x332..390, marker x316. The FIRST 306px
-- of older target/aura/range telemetry remain untouched. A single tile
-- encodes 0..15 in red at a fixed 14/255 interval (saturates at 15).
-- Gray means unknown, NEVER zero. Values sample visible nameplate units,
-- not all mobs in 360 degrees; neither this telemetry nor Python casts fear.
local mobCountMarker = squareOnRow(316,84,8,0,.85,.65)
local mobCountTiles = {
    visible = squareOnRow(332,84,10,.37,.37,.37),
    engaged = squareOnRow(348,84,10,.37,.37,.37),
    attacking = squareOnRow(364,84,10,.37,.37,.37),
    near8 = squareOnRow(380,84,10,.37,.37,.37),
}
local mobCounts = {visible=nil, engaged=nil, attacking=nil, near8=nil}
-- v0.33.2: whether the selected mob is currently targeting the player.
-- Separate from visible nameplate counts; inaccessible combat values stay gray.
local targetAttackMarker = squareOnRow(524,84,8,.2,.7,.9)
local targetAttackTile = squareOnRow(536,84,10,.3,.3,.3)
local targetAttackState = 'unknown'
local plateUnits = {}
for i=1,40 do plateUnits[i] = 'nameplate'..i end
local function readable(v)
    if issecretvalue and issecretvalue(v) then return false end
    if canaccessvalue and not canaccessvalue(v) then return false end
    return true
end
local function safeUnit(fn, ...)
    if type(fn)~='function' then return false,nil end
    local ok, value = pcall(fn,...)
    if not ok then return false,nil end
    local checked, access = pcall(readable,value)
    if not checked or not access then return false,nil end
    return true,value
end
refreshTargetAttacking = function()
    local status='unknown'
    local ok, exists=safeUnit(UnitExists,'target')
    if ok and exists==true then
        local threatOk, threat=safeUnit(UnitThreatSituation,'player','target')
        local targetOk, onPlayer=safeUnit(UnitIsUnit,'targettarget','player')
        if (threatOk and type(threat)=='number' and threat>=2) or
           (targetOk and onPlayer==true) then
            status='yes'
        elseif targetOk and onPlayer==false and
               threatOk and (threat==nil or (type(threat)=='number' and threat<2)) then
            status='no'
        end
    end
    targetAttackState=status
    if status=='yes' then targetAttackTile:SetColorTexture(0,1,0,1)
    elseif status=='no' then targetAttackTile:SetColorTexture(1,0,0,1)
    else targetAttackTile:SetColorTexture(.3,.3,.3,1) end
end
local function paintMobCount(tile, count)
    if type(count)=='number' then
        tile:SetColorTexture((24 + math.min(15,count)*14)/255, 200/255, 64/255, 1)
    else tile:SetColorTexture(95/255,95/255,95/255,1) end
end
refreshMobCounts = function()
    local visible, engaged, attacking, near8 = 0,0,0,0
    local visibilityGood, threatGood, nearGood = true,true,true
    if type(UnitExists) ~= 'function' or type(UnitCanAttack) ~= 'function' or
       type(UnitIsDeadOrGhost) ~= 'function' then visibilityGood = false end
    for _, unit in ipairs(plateUnits) do
        local ok, exists = safeUnit(UnitExists, unit)
        if not ok or (exists~=nil and type(exists)~='boolean') then
            visibilityGood=false
        elseif exists then
            local hostileOk, hostile = safeUnit(UnitCanAttack,'player',unit)
            local deadOk, dead = safeUnit(UnitIsDeadOrGhost,unit)
            if not hostileOk or (hostile~=nil and type(hostile)~='boolean') or
               not deadOk or (dead~=nil and type(dead)~='boolean') then
                visibilityGood=false
            elseif hostile and not dead then
                visible=visible+1
                local threatOk, threat = safeUnit(UnitThreatSituation,'player',unit)
                if not threatOk or (threat~=nil and type(threat)~='number') then
                    threatGood=false
                elseif type(threat)=='number' then
                    engaged=engaged+1
                    if threat>=2 and threat<=3 then
                        attacking=attacking+1
                        -- CheckInteractDistance index 2 is ~8 yards, but may
                        -- be protected/secret/unavailable in Forever combat.
                        -- nil is out-of-range only after a successful call.
                        local nearOk, inRange = safeUnit(CheckInteractDistance,unit,2)
                        if not nearOk or (inRange~=nil and type(inRange)~='boolean') then
                            nearGood=false
                        elseif inRange==true then
                            near8=near8+1
                        end
                    end
                end
            end
        end
    end
    if not visibilityGood then
        mobCounts.visible=nil; mobCounts.engaged=nil
        mobCounts.attacking=nil; mobCounts.near8=nil
    else
        mobCounts.visible=visible
        mobCounts.engaged=threatGood and engaged or nil
        mobCounts.attacking=threatGood and attacking or nil
        mobCounts.near8=(threatGood and nearGood) and near8 or nil
    end
    for name, tile in pairs(mobCountTiles) do paintMobCount(tile,mobCounts[name]) end
end

local successSeq, targetSeq, recentSuccess = 0,0,'none'

local recentPainSuccessAt, recentPainTargetSeq = -math.huge, -1
local shieldEstimateUntil, painEstimateUntil = 0,0
local shieldState, painState = 'unknown','unknown'
local fortitudeEstimateUntil, innerFireEstimateUntil = 0,0
local fortitudeState, innerFireState = 'unknown','unknown'
local SHIELD_DURATION, PAIN_DURATION = 30,18 -- configurable estimates, not claimed to be verified
local FORTITUDE_DURATION, INNER_FIRE_DURATION = 1800,600
local function paintBits(bits, number)
    for i,t in ipairs(bits) do
        if number % 2^i >= 2^(i-1) then t:SetColorTexture(1,1,1,1)
        else t:SetColorTexture(.25,.25,.25,1) end
    end
end
-- v0.34: independent, latched loot-event counters for LIVE verification.
-- The multiplexed semantic recorder may transmit an event too late to reliably
-- confirm a brief Auto Loot window. These three 4-bit counters persist until
-- another matching event, including when the window opens and closes in <1 tick.
-- Normal layout y120, compact y64; never overlaps existing bars/sidecars.
local lootMarker = squareOnRow(200,120,8,.8,.35,.08)
local lootOpenedTile = squareOnRow(214,120,8,24/255,200/255,64/255)
local lootSlotTile = squareOnRow(228,120,8,24/255,200/255,64/255)
local lootClosedTile = squareOnRow(242,120,8,24/255,200/255,64/255)
local lootOpenedSeq, lootSlotSeq, lootClosedSeq = 0,0,0
local lootWindowActive = false
local function paintLootCounter(tile, value)
    tile:SetColorTexture((24+14*value)/255,200/255,64/255,1)
end
local LOOT_SIGNALS = CreateFrame('Frame')
for _,event in ipairs({'LOOT_OPENED','LOOT_READY','LOOT_SLOT_CLEARED','LOOT_CLOSED'}) do
    pcall(function() LOOT_SIGNALS:RegisterEvent(event) end)
end
LOOT_SIGNALS:SetScript('OnEvent', function(_,event)
    if event=='LOOT_OPENED' or event=='LOOT_READY' then
        if not lootWindowActive then
            lootWindowActive=true
            lootOpenedSeq=(lootOpenedSeq+1)%16
            paintLootCounter(lootOpenedTile,lootOpenedSeq)
        end
    elseif event=='LOOT_SLOT_CLEARED' then
        lootSlotSeq=(lootSlotSeq+1)%16
        paintLootCounter(lootSlotTile,lootSlotSeq)
    elseif event=='LOOT_CLOSED' then
        lootWindowActive=false
        lootClosedSeq=(lootClosedSeq+1)%16
        paintLootCounter(lootClosedTile,lootClosedSeq)
    end
end)

-- v0.35: QUALITY FILTER (OFF by default). The desktop replaces ONLY the
-- clearly delimited literal profile after the user presses Apply; it does not
-- alter live WoW client memory. /reload is required to activate changes.
-- No combat, targeting or spell behavior is changed by this module.
-- PRIESTBOT_LOOT_POLICY_BEGIN
local lootPolicy = {
    enabled = false,
    quality = { false, false, true, true, true, true },
    money = true,
    quest = true,
    always_ids = { },
    always_names = { },
    contains_names = { },
    lua_patterns = { },
    whitelist_signature = 0,
}
-- PRIESTBOT_LOOT_POLICY_END
local qualityFilterOn = lootPolicy.enabled == true
local qualityMask, policyFlags = 0,0
for quality=0,5 do
    if type(lootPolicy.quality)=='table' and lootPolicy.quality[quality+1]==true then
        qualityMask=qualityMask + 2^quality
    end
end
if lootPolicy.money==true then policyFlags=policyFlags+1 end
if lootPolicy.quest==true then policyFlags=policyFlags+2 end
-- Protocol: marker x260, mask-low x274, options x288, state x302,
-- mask-high x316 at loot-row y. Wide 14/255 color steps survive scaling.
-- No existing pixels or spell event counters are changed.
local lootFilterMarker = squareOnRow(260,120,8,.25,.6,.85)
local lootFilterMaskTile = squareOnRow(274,120,8,(24+14*(qualityMask%16))/255,200/255,64/255)
local lootFilterFlagsTile = squareOnRow(288,120,8,(24+14*policyFlags)/255,200/255,64/255)
local lootFilterStateTile = squareOnRow(302,120,8,.3,.3,.3)
local lootFilterMaskHighTile = squareOnRow(316,120,8,(24+14*math.floor(qualityMask/16))/255,200/255,64/255)
-- Four additional nibble tiles prove the live whitelist matches the desktop.
-- Store on the existing policy object: NO additional main-chunk locals, because
-- the v0.35 client previously hit Lua 5.1's 200-active-local ceiling.
lootPolicy.whitelistTiles = {}
for i=1,4 do
    lootPolicy.whitelistTiles[i]=squareOnRow(316+i*14,120,8,
        (24+14*(math.floor((lootPolicy.whitelist_signature or 0)/(16^(i-1)))%16))/255,200/255,64/255)
end
local filterState = 'disabled'
local filterWindow = false
local filterPendingSlot = nil
local filterStarted = false
local filterEpoch = 0
local function isSafe(value)
    if value==nil then return true end
    return not (issecretvalue and issecretvalue(value)) and
           not (canaccessvalue and not canaccessvalue(value))
end
local function defaultAutoLootDisabled()
    if type(GetCVar)~='function' then return false end
    local ok,value=pcall(GetCVar,'autoLootDefault')
    return ok and isSafe(value) and (value=='0' or value==0 or value==false)
end
local function filterReady()
    return qualityFilterOn and defaultAutoLootDisabled() and
           type(GetLootSlotInfo)=='function' and type(LootSlot)=='function' and
           type(CloseLoot)=='function' and type(C_Timer)=='table' and
           type(C_Timer.After)=='function'
end
refreshLootFilter = function()
    if not qualityFilterOn then filterState='disabled'
    elseif filterState~='blocked' and not filterReady() then filterState='unsafe'
    elseif filterState=='unsafe' and filterReady() then filterState='ready'
    elseif filterState=='disabled' then filterState='ready' end
    if filterState=='ready' then lootFilterStateTile:SetColorTexture(0,1,0,1)
    elseif filterState=='running' then lootFilterStateTile:SetColorTexture(0,.8,1,1)
    elseif filterState=='blocked' then lootFilterStateTile:SetColorTexture(1,.55,0,1)
    elseif filterState=='unsafe' then lootFilterStateTile:SetColorTexture(1,0,0,1)
    else lootFilterStateTile:SetColorTexture(.3,.3,.3,1) end
end
local function lootCount()
    if type(GetNumLootItems)~='function' then return nil end
    local ok,n=pcall(GetNumLootItems)
    if not ok or not isSafe(n) or type(n)~='number' or n<0 or n>50 then return nil end
    return n
end
local function eligibleSlot(slot)
    local ok,icon,name,qty,currency,quality,locked,quest,questID,active,coin =
        pcall(GetLootSlotInfo,slot)
    if not ok or not isSafe(quality) or not isSafe(locked) or not isSafe(quest)
           or not isSafe(coin) or not isSafe(name) then return nil end
    if name==nil then return false end -- already-cleared loot slot
    if locked == true then return false end
    if coin==true or currency~=nil then return lootPolicy.money==true end
    if quest==true then return lootPolicy.quest==true end
    -- Name, substring and Lua-pattern whitelist matches override the quality
    -- checkbox, not currency or quest rules. Exact names and contains: are
    -- case-insensitive; Lua patterns preserve case and are NOT Python regex.
    if type(name)=='string' and lootPolicy.always_names[string.lower(name)] then return true end
    if type(name)=='string' then
        local lowered=string.lower(name)
        for _,needle in ipairs(lootPolicy.contains_names or {}) do
            if string.find(lowered,needle,1,true) then return true end
        end
        for _,pattern in ipairs(lootPolicy.lua_patterns or {}) do
            local valid,found=pcall(string.find,name,pattern)
            if not valid then return nil end -- malformed pattern: fail closed
            if found then return true end
        end
    end
    if next(lootPolicy.always_ids) then
        -- With ID rules present, an unreadable item link must fail closed;
        -- otherwise the selected loot might be silently skipped.
        if type(GetLootSlotLink)~='function' then return nil end
        local linked,link=pcall(GetLootSlotLink,slot)
        if not linked or not isSafe(link) or type(link)~='string' then return nil end
        local id=tonumber(string.match(link,'item:(%d+)'))
        if id==nil then return nil end
        if lootPolicy.always_ids[id] then return true end
    end
    if type(quality)~='number' then
        -- Some clients give a cached item quality only via GetItemInfo.
        local valid,link=pcall(GetLootSlotLink,slot)
        if valid and isSafe(link) and type(link)=='string' and type(GetItemInfo)=='function' then
            local found,_,_,itemQuality=pcall(GetItemInfo,link)
            if found and isSafe(itemQuality) then quality=itemQuality end
        end
    end
    if type(quality)~='number' or quality<0 or quality>5 then return nil end
    return type(lootPolicy.quality)=='table' and lootPolicy.quality[quality+1]==true
end
local runFilterStep
local function scheduleFilterStep(delay)
    local epoch=filterEpoch
    C_Timer.After(delay,function()
        if epoch==filterEpoch and filterWindow and filterState=='running' then
            runFilterStep()
        end
    end)
end
runFilterStep = function()
    if filterPendingSlot then return end
    if not filterReady() then filterState='blocked'; refreshLootFilter(); return end
    local count=lootCount()
    if not count then filterState='blocked'; refreshLootFilter(); return end
    for slot=1,count do
        local eligible=eligibleSlot(slot)
        if eligible==nil then
            filterState='blocked' -- never silently discard unknown-quality loot
            refreshLootFilter()
            return
        end
        if eligible then
            filterPendingSlot=slot
            local ok=pcall(LootSlot,slot)
            if not ok then
                filterState='blocked'; refreshLootFilter(); return
            end
            local epoch=filterEpoch
            C_Timer.After(2.0,function()
                if filterWindow and epoch==filterEpoch and filterPendingSlot==slot then
                    filterState='blocked' -- e.g. selected item failed due to full bags
                    refreshLootFilter()
                end
            end)
            return
        end
    end
    -- All eligible loot has cleared; unwanted loot stays on the corpse.
    -- Explicit CloseLoot avoids leaving the UI open on a gray-only corpse.
    pcall(CloseLoot)
end
local LOOT_FILTER_EVENTS=CreateFrame('Frame')
for _,event in ipairs({'LOOT_OPENED','LOOT_READY','LOOT_SLOT_CLEARED','LOOT_CLOSED'}) do
    pcall(function() LOOT_FILTER_EVENTS:RegisterEvent(event) end)
end
LOOT_FILTER_EVENTS:SetScript('OnEvent',function(_,event,slot)
    if not qualityFilterOn then return end
    if event=='LOOT_CLOSED' then
        local unfinished=filterPendingSlot~=nil
        filterEpoch=filterEpoch+1
        filterWindow=false
        filterStarted=false
        filterPendingSlot=nil
        if unfinished then filterState='blocked' end
        if filterState~='blocked' then filterState='ready' end
        refreshLootFilter()
        return
    end
    if not filterReady() then filterState='unsafe'; refreshLootFilter(); return end
    if event=='LOOT_OPENED' or event=='LOOT_READY' then
        filterWindow=true
        if not filterStarted and filterState~='blocked' then
            filterStarted=true
            filterState='running'
            scheduleFilterStep(event=='LOOT_OPENED' and .40 or .12)
        end
    elseif event=='LOOT_SLOT_CLEARED' and filterPendingSlot~=nil then
        -- Accept the cleared event only for the currently requested slot.
        if slot==filterPendingSlot then
            filterPendingSlot=nil
            scheduleFilterStep(.18) -- one slot per server tick, avoids flood
        end
    end
    refreshLootFilter()
end)
local function paintAura(t,state)
    if state=='present' then t:SetColorTexture(0,1,0,1)
    elseif state=='absent' then t:SetColorTexture(1,0,0,1)
    elseif state=='estimated' then t:SetColorTexture(1,.7,0,1)
    else t:SetColorTexture(.3,.3,.3,1) end
end
local function redrawAuras()
    paintAura(shieldPixel,shieldState)
    paintAura(painPixel,painState)
    paintAura(fortitudePixel,fortitudeState)
    paintAura(innerFirePixel,innerFireState)
    paintBits(successBits,successSeq)
    paintBits(targetBits,targetSeq)
    if recentSuccess=='shield' then successPixel:SetColorTexture(0,1,0,1)
    elseif recentSuccess=='pain' then successPixel:SetColorTexture(1,0,1,1)
    elseif recentSuccess=='smite' then successPixel:SetColorTexture(1,1,1,1)
    elseif recentSuccess=='mind_blast' then successPixel:SetColorTexture(1,.5,0,1)
    elseif recentSuccess=='heal' then successPixel:SetColorTexture(0,1,1,1)
    elseif recentSuccess=='renew' then successPixel:SetColorTexture(0,.5,1,1)
    elseif recentSuccess=='fortitude' then successPixel:SetColorTexture(.1,.8,.3,1)
    elseif recentSuccess=='inner_fire' then successPixel:SetColorTexture(.5,.5,1,1)
    else successPixel:SetColorTexture(.3,.3,.3,1) end
end
-- Game APIs are permitted where available. In Forever combat, aura records
-- can be SECRET; do not access, compare or stringify a secret result.
-- In restricted combat APIs, AuraUtil.FindAuraByName can return nil for an
-- ACTIVE aura. A nil lookup is therefore UNKNOWN, never proof of absence.
-- Successful-cast event timers provide an estimate; unknown must not erase it.
-- Only a readable, non-secret matched aura may be marked present.
local function findAuraSafely(unit, spellName, filter)
    if not AuraUtil or not AuraUtil.FindAuraByName then return 'unknown' end
    local ok, result = pcall(function()
        local name = AuraUtil.FindAuraByName(spellName,unit,filter)
        if issecretvalue and issecretvalue(name) then return 'unknown' end
        if canaccessvalue and not canaccessvalue(name) then return 'unknown' end
        if name == nil then return 'unknown' end
        return 'present'
    end)
    if not ok then return 'unknown' end
    return result
end
-- Unlike combat aura queries, a readable out-of-combat player-buff nil
-- can safely mean ABSENT. Refuse to conclude absence while aura secrets are
-- enabled or when the required API is unavailable/restricted.
local function findSelfBuffSafely(spell)
    if not AuraUtil or not AuraUtil.FindAuraByName then return 'unknown' end
    local ok, result = pcall(function()
        if InCombatLockdown and InCombatLockdown() then return 'unknown' end
        if C_Secrets and C_Secrets.ShouldAurasBeSecret and C_Secrets.ShouldAurasBeSecret() then
            return 'unknown'
        end
        local name = AuraUtil.FindAuraByName(spell,'player','HELPFUL')
        if issecretvalue and issecretvalue(name) then return 'unknown' end
        if name == nil then return 'absent' end
        if canaccessvalue and not canaccessvalue(name) then return 'unknown' end
        return 'present'
    end)
    if not ok then return 'unknown' end
    return result
end
-- v0.31.6 optional Well Fed/out-of-combat strip beyond the v0.31.1 tap
-- sidecar: x424 protocol, x436 Well Fed status, x452 combat flag.
-- Green=confirmed, red=absent/false, gray=unreadable/secret.
local foodMarker = squareOnRow(424,84,8,.85,.65,.15)
local wellFedTile = squareOnRow(436,84,10,.3,.3,.3)
local combatTile = squareOnRow(452,84,10,.3,.3,.3)
local wellFedState, playerCombatState = 'unknown','unknown'
local function safePlayerCombat()
    if type(UnitAffectingCombat)~='function' then return 'unknown' end
    local ok, v = pcall(UnitAffectingCombat, 'player')
    if not ok then return 'unknown' end
    if issecretvalue and issecretvalue(v) then return 'unknown' end
    if canaccessvalue and not canaccessvalue(v) then return 'unknown' end
    -- Classic-like clients sometimes return 1/nil rather than true/false.
    -- A nil return is NOT enough evidence of no combat: double-check the
    -- independent secure-combat-lockdown signal or return unknown.
    if v == true or v == 1 then return 'yes' end
    if v == false or v == 0 then return 'no' end
    if v == nil and type(InCombatLockdown)=='function' then
        local safe, locked = pcall(InCombatLockdown)
        if safe and (not issecretvalue or not issecretvalue(locked)) and
                type(locked)=='boolean' then return locked and 'yes' or 'no' end
    end
    return 'unknown' 
end
refreshWellFed = function()
    wellFedState = findSelfBuffSafely('Well Fed')
    playerCombatState = safePlayerCombat()
    local function paintFlag(tile,state)
        if state=='present' or state=='yes' then tile:SetColorTexture(0,1,0,1)
        elseif state=='absent' or state=='no' then tile:SetColorTexture(1,0,0,1)
        else tile:SetColorTexture(.3,.3,.3,1) end
    end
    paintFlag(wellFedTile, wellFedState)
    paintFlag(combatTile, playerCombatState)
end
-- v0.32.0: GCD telemetry, independent of our local keypress estimates.
-- "isActive" is the NeverSecret boolean; numeric cooldown timings
-- can be secret on Forever and are intentionally never examined.
-- x468 marker / x480 status, normal y84 / compact y37.
local gcdMarker = squareOnRow(468,84,8,.55,.25,.95)
local gcdTile = squareOnRow(480,84,10,.3,.3,.3)
local gcdState = "unknown"
refreshGCD = function()
    local result = "unknown"
    if C_Spell and type(C_Spell.GetSpellCooldown)=="function" then
        local ok, info = pcall(C_Spell.GetSpellCooldown, 61304)
        if ok and type(info)=="table" then
            local safe, active = pcall(function() return info.isActive end)
            if safe and (not issecretvalue or not issecretvalue(active))
               and (not canaccessvalue or canaccessvalue(active))
               and type(active)=="boolean" then
                result = active and "active" or "ready"
            end
        end
    end
    gcdState = result
    if result=="active" then gcdTile:SetColorTexture(0,1,0,1)
    elseif result=="ready" then gcdTile:SetColorTexture(1,0,0,1)
    else gcdTile:SetColorTexture(.3,.3,.3,1) end
end
-- A separate Heal-start indicator prevents classifying wand channels as Heal.
-- green: a Heal/Lesser Heal cast began; red: no Heal cast underway;
-- gray: another or unreadable spell started. Unknown is NOT success.
local healCastMarker = squareOnRow(496,84,8,.15,.8,.95)
local healCastTile = squareOnRow(508,84,10,1,0,0)
local healCastState = 'no'
local function paintHealCast()
    if healCastState=='yes' then healCastTile:SetColorTexture(0,1,0,1)
    elseif healCastState=='no' then healCastTile:SetColorTexture(1,0,0,1)
    else healCastTile:SetColorTexture(.3,.3,.3,1) end
end
-- v0.36.8 dedicated player death signal on the second telemetry row.
-- The PLAYER_DEAD event is authoritative even if UnitIsDeadOrGhost becomes
-- secret during combat. Only explicit revival events clear that event latch.
local deathMarker = squareOnRow(504,120,8,.85,.18,.35)
local deathTile = squareOnRow(518,120,10,.3,.3,.3)
local playerDeathState = 'unknown'
local function safePlayerDeath()
    if type(UnitIsDeadOrGhost) ~= 'function' then return 'unknown' end
    local ok, value = pcall(UnitIsDeadOrGhost, 'player')
    if not ok or (issecretvalue and issecretvalue(value)) or
            (canaccessvalue and not canaccessvalue(value)) then return 'unknown' end
    if value == true or value == 1 then return 'yes' end
    if value == false or value == 0 then return 'no' end
    return 'unknown'
end
local function paintPlayerDeath()
    if playerDeathState == 'yes' then deathTile:SetColorTexture(0,1,0,1)
    elseif playerDeathState == 'no' then deathTile:SetColorTexture(1,0,0,1)
    else deathTile:SetColorTexture(.3,.3,.3,1) end
end
local deathEvents = CreateFrame('Frame')
for _, event in ipairs({'PLAYER_DEAD','PLAYER_ALIVE','PLAYER_UNGHOST','PLAYER_ENTERING_WORLD'}) do
    pcall(function() deathEvents:RegisterEvent(event) end)
end
deathEvents:SetScript('OnEvent', function(_, event)
    if event == 'PLAYER_DEAD' then playerDeathState = 'yes'
    elseif event == 'PLAYER_ALIVE' or event == 'PLAYER_UNGHOST' then
        playerDeathState = 'no'
    elseif event == 'PLAYER_ENTERING_WORLD' then
        local observed = safePlayerDeath()
        if observed ~= 'unknown' then playerDeathState = observed end
    end
    paintPlayerDeath()
end)
playerDeathState = safePlayerDeath()
paintPlayerDeath()
local function evaluateAuras()
    local now = GetTime()
    local shield = findAuraSafely('player','Power Word: Shield','HELPFUL')
    local pain = 'unknown'
    local hasTargetOk, hasTarget = pcall(UnitExists,'target')
    if hasTargetOk and hasTarget then
        pain = findAuraSafely('target','Shadow Word: Pain','HARMFUL')
    end
    if shield=='unknown' and now < shieldEstimateUntil then shield='estimated' end
    if pain=='unknown' and now < painEstimateUntil then pain='estimated' end
    shieldState, painState = shield,pain
    local fortitude = findSelfBuffSafely('Power Word: Fortitude')
    local innerFire = findSelfBuffSafely('Inner Fire')
    if fortitude=='unknown' and now < fortitudeEstimateUntil then fortitude='estimated' end
    if innerFire=='unknown' and now < innerFireEstimateUntil then innerFire='estimated' end
    fortitudeState, innerFireState = fortitude,innerFire
    redrawAuras()
end
local function spellName(spellId)
    if type(spellId)~='number' then return nil end
    local ok, result = pcall(function()
        local result
        if C_Spell and C_Spell.GetSpellName then result = C_Spell.GetSpellName(spellId)
        elseif GetSpellInfo then result = GetSpellInfo(spellId) end
        if issecretvalue and issecretvalue(result) then return nil end
        if canaccessvalue and not canaccessvalue(result) then return nil end
        return result
    end)
    if ok and type(result)=='string' then return result end
    return nil
end
local shieldRanks = {[17]=true,[592]=true,[600]=true,[3747]=true,[6065]=true,[6066]=true,[10898]=true,[10899]=true,[10900]=true,[10901]=true}
local painRanks = {[589]=true,[594]=true,[970]=true,[992]=true,[2767]=true,[10892]=true,[10893]=true,[10894]=true}
local mindBlastRanks = {[8092]=true,[8102]=true,[8103]=true,[8104]=true,[8105]=true,[8106]=true,[10945]=true,[10946]=true,[10947]=true}
local smiteRanks = {[585]=true,[591]=true,[598]=true,[984]=true,[1004]=true,[6060]=true,[10933]=true,[10934]=true}
local healRanks = {[2050]=true,[2052]=true,[2053]=true,[2054]=true,[2055]=true,[6063]=true,[6064]=true}
local fortitudeRanks = {[1243]=true,[1244]=true,[1245]=true,[2791]=true,[10937]=true,[10938]=true}
local innerFireRanks = {[588]=true,[7128]=true,[602]=true,[1006]=true,[10951]=true,[10952]=true}
local renewRanks = {[139]=true,[6074]=true,[6075]=true,[6076]=true,[6077]=true,[6078]=true,[10927]=true,[10928]=true,[10929]=true}
local function classSuccess(spellId)
    local name = spellName(spellId)
    if name == 'Power Word: Shield' then return 'shield' end
    if name == 'Shadow Word: Pain' then return 'pain' end
    if name == 'Smite' then return 'smite' end
    if name == 'Mind Blast' then return 'mind_blast' end
    if name == 'Power Word: Fortitude' then return 'fortitude' end
    if name == 'Inner Fire' then return 'inner_fire' end
    if name == 'Renew' then return 'renew' end
    if name == 'Heal' or name == 'Lesser Heal' or name == 'Flash Heal'
       or name == 'Greater Heal' then return 'heal' end
    -- Known Classic/Forever ranks as a language-independent fallback.
    if shieldRanks[spellId] then return 'shield' end
    if painRanks[spellId] then return 'pain' end
    if smiteRanks[spellId] then return 'smite' end
    if mindBlastRanks[spellId] then return 'mind_blast' end
    if healRanks[spellId] then return 'heal' end
    if fortitudeRanks[spellId] then return 'fortitude' end
    if innerFireRanks[spellId] then return 'inner_fire' end
    if renewRanks[spellId] then return 'renew' end
    return nil
end
local function recordSuccess(id)
    local kind = classSuccess(id)
    if not kind then return end
    successSeq=(successSeq+1)%16
    recentSuccess=kind
    local now=GetTime()
    if kind=='shield' then shieldEstimateUntil=now+SHIELD_DURATION end
    if kind=='fortitude' then fortitudeEstimateUntil=now+FORTITUDE_DURATION end
    if kind=='inner_fire' then innerFireEstimateUntil=now+INNER_FIRE_DURATION end
    if kind=='pain' then
        painEstimateUntil=now+PAIN_DURATION
        recentPainSuccessAt, recentPainTargetSeq = now, targetSeq
    end
    evaluateAuras()
end
local function newTarget()
    targetSeq=(targetSeq+1)%16
    painEstimateUntil=0
    recentPainSuccessAt, recentPainTargetSeq = -math.huge, -1
    evaluateAuras()
end
redrawAuras()

local signalsEnabled = true
local casting, castingAt = false, 0
local lastError, lastErrorAt, sequence = 'none', 0, 0

local function redrawSignals()
    marker:SetShown(signalsEnabled)
    castingPixel:SetShown(signalsEnabled)
    errorPixel:SetShown(signalsEnabled)
    for _, t in ipairs(bits) do t:SetShown(signalsEnabled) end
    marker08:SetShown(signalsEnabled)
    shieldPixel:SetShown(signalsEnabled)
    painPixel:SetShown(signalsEnabled)
    buffMarker:SetShown(signalsEnabled)
    fortitudePixel:SetShown(signalsEnabled)
    innerFirePixel:SetShown(signalsEnabled)
    successPixel:SetShown(signalsEnabled)
    for _,t in ipairs(successBits) do t:SetShown(signalsEnabled) end
    for _,t in ipairs(targetBits) do t:SetShown(signalsEnabled) end
    targetStateMarker:SetShown(signalsEnabled)
    targetExistsPixel:SetShown(signalsEnabled)
    targetDeadPixel:SetShown(signalsEnabled)
    pullRangeMarker:SetShown(signalsEnabled)
    for _,t in pairs(pullRangePixels) do t:SetShown(signalsEnabled) end
    mobCountMarker:SetShown(signalsEnabled)
    for _,t in pairs(mobCountTiles) do t:SetShown(signalsEnabled) end
    tapMarker:SetShown(signalsEnabled)
    tapTile:SetShown(signalsEnabled)
    foodMarker:SetShown(signalsEnabled)
    wellFedTile:SetShown(signalsEnabled)
    combatTile:SetShown(signalsEnabled)
    gcdMarker:SetShown(signalsEnabled)
    gcdTile:SetShown(signalsEnabled)
    healCastMarker:SetShown(signalsEnabled)
    healCastTile:SetShown(signalsEnabled)
    targetAttackMarker:SetShown(signalsEnabled)
    targetAttackTile:SetShown(signalsEnabled)
    if not signalsEnabled then return end
    if casting then castingPixel:SetColorTexture(0,1,0,1)
    else castingPixel:SetColorTexture(.3,.3,.3,1) end
    if lastError == 'range' then errorPixel:SetColorTexture(1,.5,0,1)
    elseif lastError == 'los' then errorPixel:SetColorTexture(.7,0,1,1)
    elseif lastError == 'facing' then errorPixel:SetColorTexture(0,.7,1,1)
    elseif lastError == 'failed' then errorPixel:SetColorTexture(1,0,0,1)
    elseif lastError == 'pain_resist' then errorPixel:SetColorTexture(1,1,0,1)
    elseif lastError == 'cooldown' then errorPixel:SetColorTexture(1,.5,.7,1)
    else errorPixel:SetColorTexture(.3,.3,.3,1) end
    for i, t in ipairs(bits) do
        if sequence % (2^i) >= 2^(i-1) then t:SetColorTexture(1,1,1,1)
        else t:SetColorTexture(.25,.25,.25,1) end
    end
end
local function recordError(reason)
    -- UI_ERROR_MESSAGE often arrives alongside UNIT_SPELLCAST_FAILED.
    -- Keep the specific reason instead of overwriting it with generic failure.
    if reason == 'failed' and (lastError == 'range' or lastError == 'los' or
                              lastError == 'facing' or lastError == 'pain_resist' or
                              lastError == 'cooldown')
       and GetTime() - lastErrorAt < .5 then return end
    lastError = reason
    lastErrorAt = GetTime()
    sequence = (sequence + 1) % 16
    redrawSignals()
end
local function classifyError(message)
    -- Global strings are locale-aware when supplied by the client.
    -- Check inside pcall: combat-secret message comparisons may be prohibited.
    if message == ERR_SPELL_OUT_OF_RANGE or message == ERR_OUT_OF_RANGE
       or message == SPELL_FAILED_OUT_OF_RANGE then return 'range' end
    if message == ERR_LINE_OF_SIGHT or message == SPELL_FAILED_LINE_OF_SIGHT
       or message == SPELL_FAILED_VISION_OBSCURED then return 'los' end
    if message == ERR_BADATTACKFACING or message == ERR_USE_BAD_ANGLE
       or message == SPELL_FAILED_UNIT_NOT_INFRONT or message == SPELL_FAILED_NOT_INFRONT
       or message == ERR_NOT_IN_FRONT_OF_TARGET then return 'facing' end
    if message == SPELL_FAILED_NOT_READY or message == ERR_SPELL_COOLDOWN then
        return 'cooldown'
    end
    -- Fallback for a client whose global constants differ (English UI only).
    local low = string.lower(message)
    if string.find(low, 'not ready yet', 1, true) or
       string.find(low, 'still recharging', 1, true) or
       string.find(low, 'cooldown', 1, true) then return 'cooldown' end
    if string.find(low, 'out of range', 1, true) or string.find(low, 'too far away', 1, true) then return 'range' end
    if string.find(low, 'line of sight', 1, true) or string.find(low, 'not in sight', 1, true) then return 'los' end
    if string.find(low, 'facing the wrong way', 1, true) or
       string.find(low, 'target needs to be in front', 1, true) or
       string.find(low, 'not in front', 1, true) or
       string.find(low, "aren't facing", 1, true) then return 'facing' end
    return nil
end
local signalErrorCount = 0
local function safeProcessSignal(event, ...)
    local arg1, arg2, _, _, arg5 = ...
    if event == 'UNIT_COMBAT' then
        -- Forever restricts COMBAT_LOG_EVENT_UNFILTERED. UNIT_COMBAT can
        -- expose a target RESIST/MISS and its school, but NOT its caster or
        -- spell ID. Correlate only fresh target Shadow misses immediately
        -- after our confirmed Pain cast. This is best-effort, not proof of
        -- attribution when multiple casters attack the same target.
        if arg1 ~= 'target' or (arg2 ~= 'RESIST' and arg2 ~= 'MISS') then return end
        if issecretvalue and issecretvalue(arg5) then return end
        if canaccessvalue and not canaccessvalue(arg5) then return end
        if type(arg5) ~= 'number' or math.floor(arg5 / 32) % 2 ~= 1 then return end
        local now = GetTime()
        if recentPainTargetSeq ~= targetSeq or now - recentPainSuccessAt > 1.0 then return end
        recentPainSuccessAt = -math.huge -- never signal the same cast twice
        painEstimateUntil = 0           -- success does not imply application
        evaluateAuras()
        if painState ~= 'present' then recordError('pain_resist') end
        return
    end
    if event == 'UI_ERROR_MESSAGE' then
        local reason = classifyError(arg2)
        if reason then recordError(reason) end
        return
    end
    if arg1 ~= 'player' then return end
    if event == 'UNIT_SPELLCAST_START' or event == 'UNIT_SPELLCAST_CHANNEL_START' then
        local kind=classSuccess(select(3,...))
        healCastState=(kind=='heal' and 'yes' or kind and 'no' or 'unknown')
        paintHealCast()
        casting = true
        castingAt = GetTime()
        redrawSignals()
    elseif event == 'UNIT_SPELLCAST_SUCCEEDED' then
        healCastState='no'; paintHealCast()
        casting = false
        redrawSignals()
        -- Modern events: unit, castGUID, spellID. Only record known successes.
        recordSuccess(select(3,...))
    elseif event == 'UNIT_SPELLCAST_DELAYED' then
        -- Pushback extends the existing cast; never set idle on DELAYED.
        casting = true
        castingAt = GetTime()
        redrawSignals()
    elseif event == 'UNIT_SPELLCAST_STOP' or event == 'UNIT_SPELLCAST_CHANNEL_STOP' then
        healCastState='no'; paintHealCast()
        casting = false
        redrawSignals()
    elseif event == 'UNIT_SPELLCAST_FAILED' or event == 'UNIT_SPELLCAST_FAILED_QUIET'
        or event == 'UNIT_SPELLCAST_INTERRUPTED' then
        healCastState='no'; paintHealCast()
        casting = false
        recordError('failed')
    end
end
local function signalEvent(event, ...)
    if not signalsEnabled then return end
    local ok = pcall(safeProcessSignal, event, ...)
    if not ok then
        signalErrorCount = signalErrorCount + 1
        if signalErrorCount == 1 then
            print('|cffffaa77PriestBridge: one or more spell event values are restricted on this client. The base bars still work.|r')
        end
    end
end

ROOT:RegisterEvent('PLAYER_ENTERING_WORLD')
ROOT:RegisterEvent('PLAYER_TARGET_CHANGED')
ROOT:RegisterEvent('UNIT_AURA')
ROOT:RegisterEvent('UNIT_HEALTH')
ROOT:RegisterEvent('UNIT_MAXHEALTH')
ROOT:RegisterEvent('UNIT_POWER_UPDATE')
ROOT:RegisterEvent('UNIT_MAXPOWER')
ROOT:SetScript('OnEvent', function(self, event, unit)
    if not unit or unit == 'player' or unit == 'target' then refresh() end
    if event=='PLAYER_TARGET_CHANGED' then newTarget() end
    if event=='UNIT_AURA' and (unit=='player' or unit=='target') then evaluateAuras() end
end)

local SIGNALS = CreateFrame('Frame')
local eventNames = {
    'UI_ERROR_MESSAGE', 'UNIT_SPELLCAST_START', 'UNIT_SPELLCAST_STOP',
    'UNIT_SPELLCAST_DELAYED',
    'UNIT_SPELLCAST_SUCCEEDED', 'UNIT_SPELLCAST_FAILED',
    'UNIT_SPELLCAST_INTERRUPTED', 'UNIT_SPELLCAST_FAILED_QUIET',
    'UNIT_SPELLCAST_CHANNEL_START', 'UNIT_SPELLCAST_CHANNEL_STOP',
    'UNIT_COMBAT'
}
for _, event in ipairs(eventNames) do
    -- Event availability varies across private-server clients.
    pcall(function() SIGNALS:RegisterEvent(event) end)
end
SIGNALS:SetScript('OnEvent', function(self, event, ...) signalEvent(event, ...) end)
local elapsed = 0
ROOT:SetScript('OnUpdate', function(self, dt)
    elapsed = elapsed + dt
    if elapsed >= .20 then
        elapsed = 0
        refresh()
        if casting and GetTime() - castingAt > 8 then
            casting = false; healCastState='no'; paintHealCast(); redrawSignals()
        end
        if lastError ~= 'none' and GetTime() - lastErrorAt > 2.5 then
            lastError = 'none'; redrawSignals()
        end
        evaluateAuras()
    end
end)
redrawSignals()
evaluateAuras()
refreshTargetState()
refreshGCD()
paintHealCast()

SLASH_PRIESTBRIDGE1 = '/priestbridge'
SLASH_PRIESTBRIDGE2 = '/pb'
SlashCmdList.PRIESTBRIDGE = function(msg)
    if msg == 'hide' then ROOT:Hide()
    elseif msg == 'show' then ROOT:Show()
    elseif msg == 'signals off' then signalsEnabled = false; redrawSignals()
    elseif msg == 'signals on' then signalsEnabled = true; redrawSignals()
    elseif msg == 'test range' then recordError('range')
    elseif msg == 'test los' then recordError('los')
    elseif msg == 'test facing' then recordError('facing')
    elseif msg == 'test failed' then recordError('failed')
    elseif msg == 'test resist' then painEstimateUntil=0; evaluateAuras(); recordError('pain_resist')
    elseif msg == 'test cast' then casting = not casting; castingAt = GetTime(); redrawSignals()
    elseif msg == 'test pain' then recordSuccess(589)
    elseif msg == 'test shield' then recordSuccess(17)
    elseif msg == 'test mindblast' then recordSuccess(8092)
    elseif msg == 'test fortitude' then recordSuccess(1243)
    elseif msg == 'test innerfire' then recordSuccess(588)
    elseif msg == 'test target' then newTarget()
    elseif msg == 'patrolpos' then
        if patrolPose then
            print(string.format('PriestBridge patrol pose: x=%.1f y=%.1f map=%d heading=%.3f', patrolPose.x,patrolPose.y,patrolPose.map,patrolPose.facing))
        else print('PriestBridge patrol pose: UNKNOWN (position or heading restricted)') end
    elseif msg == 'death' then
        print('PriestBridge player death: '..playerDeathState)
    elseif msg == 'mobs' then
        refreshMobCounts()
        local function displayCount(v) return v == nil and 'unknown' or tostring(v) end
        print('PriestBridge nameplate sample (read-only): visible='..displayCount(mobCounts.visible)
            ..', on_threat='..displayCount(mobCounts.engaged)
            ..', targeting_player='..displayCount(mobCounts.attacking)
            ..', about_8yd='..displayCount(mobCounts.near8)
            ..' (nil=secret/unavailable; visible nameplates only; no fear cast)')
    elseif msg == 'attacker' then
        refreshTargetAttacking()
        refreshMobCounts()
        local targetOk, targetingPlayer = safeUnit(UnitIsUnit,'targettarget','player')
        local threatOk, threat = safeUnit(UnitThreatSituation,'player','target')
        local who = (targetOk and type(targetingPlayer)=='boolean')
            and tostring(targetingPlayer) or 'unknown'
        local status = (threatOk and type(threat)=='number')
            and tostring(threat) or 'unknown'
        local count = type(mobCounts.attacking)=='number'
            and tostring(mobCounts.attacking) or 'unknown'
        print('PriestBridge attacker diagnostic: selected='..targetAttackState
            ..', targettarget_is_player='..who..', player_threat='..status
            ..', visible_mobs_attacking_player='..count
            ..' (unknown=restricted/unreadable; does not identify an unseen mob)')
    elseif msg == 'gcd' then
        refreshGCD()
        print("PriestBridge GCD="..gcdState.." (active/ready/unknown)")
    elseif msg == 'wellfed' then
        refreshWellFed()
        print('PriestBridge Well Fed='..wellFedState..', player_in_combat='..playerCombatState..' (unknown=restricted/unreadable)')
    elseif msg == 'tap' then
        refreshTapDenied()
        print('PriestBridge target tap denied='..tapDeniedState..' (yes=claimed by another player, no=available, unknown=unreadable)')
    elseif msg == 'targetstate' then
        refreshTargetState()
        print('PriestBridge target state: exists='..targetExistsState..', dead='..targetDeadState..' (unknown=secret/unreadable)')
    elseif msg == 'auras' then evaluateAuras(); print('PriestBridge auras: shield='..shieldState..', pain='..painState..', fortitude='..fortitudeState..', innerfire='..innerFireState..' (estimated=cast timer; unknown=unreadable)')
    else
        print('PriestBridge v0.34.0: /pb attacker | /pb patrolpos | /pb wellfed | /pb gcd | /pb tap | /pb mobs | /pb targetstate | /pb compact|normal|top|bottom|show|hide|bindings|signals on/off|auras|test fortitude|test pain|test resist|test shield|test target|test range|test los|test facing|test cast')
    end
end


-- v0.23 Action Semantics + farming events: read-only optical metadata sidecar.
-- The first 160px of PriestBridge is unchanged, including all combat signals.
-- 32 8x8 tiles at x=180..250 y=20..58 encode 96 bytes as RGB values.
-- Header: 0xA6, version 1, seqLE16, length, sumLE16, UTF-8 payload.
-- A packet is repeated across four OnUpdate cycles to survive capture timing.
-- No filesystem/network calls, hooks that replace game functions, or protected inputs.
local SEM = CreateFrame('Frame')
local semTiles = {}
for i=1,32 do
    local col=(i-1)%8
    local row=math.floor((i-1)/8)
    semTiles[i]=squareOnRow(180 + col*10, 20 + row*10, 8, 0, 0, 0)
end
local semMarkerA = squareOnRow(180,0,8, 0,.75,.35)
local semMarkerB = squareOnRow(196,0,8, .75,.4,0)

-- v0.33 optional patrol-only world pose strip (normal y108, compact y52).
-- Each byte uses two 4-bit color channels (R/G) and a constant blue channel;
-- checksummed and strictly unavailable when any coordinate is protected.
-- Draws nothing actionable in WoW, only telemetry for an external attended tool.
local patrolMarker = squareOnRow(0,108,10,.16,.78,.37)
local patrolState = squareOnRow(14,108,10,.30,.30,.30)
local patrolTiles={}
for i=1,12 do patrolTiles[i]=squareOnRow(14+i*14,108,10,0,0,.82) end
patrolPose=nil
local patrolTick=0
local function privateReadable(v)
    if v == nil then return false end
    if issecretvalue and issecretvalue(v) then return false end
    if canaccessvalue and not canaccessvalue(v) then return false end
    return true
end
local function paintByte(tile, n)
    local lo=n%16
    local hi=math.floor(n/16)%16
    tile:SetColorTexture(lo/15,hi/15,.82,1)
end
local function push16(bytes,n)
    bytes[#bytes+1]=n%256
    bytes[#bytes+1]=math.floor(n/256)%256
end
local function push24(bytes,n)
    if n<0 then n=n+16777216 end
    bytes[#bytes+1]=n%256
    bytes[#bytes+1]=math.floor(n/256)%256
    bytes[#bytes+1]=math.floor(n/65536)%256
end
refreshPatrolPose=function()
    patrolTick=(patrolTick+1)%256
    local ok,x,y,z,mapID=pcall(function() return UnitPosition('player') end)
    local faced,heading=pcall(function() return GetPlayerFacing() end)
    patrolPose=nil
    if ok and faced and privateReadable(x) and privateReadable(y) and
       privateReadable(mapID) and privateReadable(heading) and
       type(x)=='number' and type(y)=='number' and type(mapID)=='number' and
       type(heading)=='number' and x==x and y==y and heading==heading and
       math.abs(x)<=838850 and math.abs(y)<=838850 and
       mapID>=0 and mapID<65536 and heading>=0 and heading<=6.283186 then
        local xx=math.floor(x*10+(x>=0 and .5 or -.5))
        local yy=math.floor(y*10+(y>=0 and .5 or -.5))
        local orient=math.floor((heading/6.283185307179586)*65536+.5)%65536
        local bytes={}
        push24(bytes,xx);push24(bytes,yy)
        push16(bytes,math.floor(mapID));push16(bytes,orient)
        bytes[#bytes+1]=patrolTick
        local sum=0
        for _,b in ipairs(bytes) do sum=(sum+b)%256 end
        bytes[#bytes+1]=sum
        patrolState:SetColorTexture(0,1,0,1)
        for i,b in ipairs(bytes) do paintByte(patrolTiles[i],b) end
        patrolPose={x=x,y=y,map=mapID,facing=heading,tick=patrolTick}
    else
        patrolState:SetColorTexture(.3,.3,.3,1)
    end
end

-- Native StatusBars are necessary on clients that mark health/power values
-- secret in combat. Never convert those protected values into RGB numbers.
-- Compact mode retains 160-pixel fill resolution, but flattens the display
-- into a 350x48 strip near a screen corner. Bottom-right is the default to
-- avoid raid/buff UI at the top. The 32-byte
-- semantic tiles remain 8x8 for robust full-byte color capture.
local compactMode = false
local compactAnchor = 'BOTTOMRIGHT'
local function position(widget, x, y)
    widget:ClearAllPoints()
    widget:SetPoint('TOPLEFT', ROOT, 'TOPLEFT', x, -y)
end
local function setCompactMode(enabled)
    compactMode = enabled == true
    ROOT:ClearAllPoints()
    if compactMode then
        ROOT:SetSize(FRAME_WIDTH, 76)
        if compactAnchor == 'TOPRIGHT' then
            ROOT:SetPoint('TOPRIGHT', UIParent, 'TOPRIGHT', -8, -8)
        else
            ROOT:SetPoint('BOTTOMRIGHT', UIParent, 'BOTTOMRIGHT', -12, 12)
        end
    else
        ROOT:SetSize(FRAME_WIDTH, FRAME_HEIGHT)
        ROOT:SetPoint('TOPLEFT', UIParent, 'TOPLEFT', 20, -165)
    end
    compactMarker:SetShown(compactMode)
    local bars = {hp, mana, enemy}
    for i, bar in ipairs(bars) do
        bar:SetSize(160, compactMode and 4 or 12)
        position(bar, 0, compactMode and (14 + (i-1)*7) or (20 + (i-1)*20))
    end
    local row = compactMode and 37 or 84
    position(marker08, 0, row)
    position(shieldPixel, 16, row)
    position(painPixel, 32, row)
    position(buffMarker, 160, row)
    position(fortitudePixel, 176, row)
    position(innerFirePixel, 192, row)
    position(successPixel, 48, row)
    for i, tile in ipairs(successBits) do position(tile, 64 + (i-1)*12, row) end
    for i, tile in ipairs(targetBits) do position(tile, 112 + (i-1)*12, row) end
    position(targetStateMarker, 212, row)
    position(targetExistsPixel, 224, row)
    position(targetDeadPixel, 236, row)
    position(pullRangeMarker, 248, row)
    position(pullRangePixels.mind_blast, 260, row)
    position(pullRangePixels.pain, 272, row)
    position(pullRangePixels.smite, 284, row)
    position(pullRangePixels.shoot, 296, row)
    position(mobCountMarker, 316, row)
    position(mobCountTiles.visible, 332, row)
    position(mobCountTiles.engaged, 348, row)
    position(mobCountTiles.attacking, 364, row)
    position(mobCountTiles.near8, 380, row)
    position(tapMarker, 400, row)
    position(tapTile, 412, row)
    position(foodMarker, 424, row)
    position(wellFedTile, 436, row)
    position(combatTile, 452, row)
    position(gcdMarker, 468, row)
    position(gcdTile, 480, row)
    position(healCastMarker, 496, row)
    position(healCastTile, 508, row)
    position(targetAttackMarker, 524, row)
    position(targetAttackTile, 536, row)
    local lootRow=compactMode and 64 or 120
    position(deathMarker,504,lootRow)
    position(deathTile,518,lootRow)
    position(lootMarker,200,lootRow)
    position(lootOpenedTile,214,lootRow)
    position(lootSlotTile,228,lootRow)
    position(lootClosedTile,242,lootRow)
    position(lootFilterMarker,260,lootRow)
    position(lootFilterMaskTile,274,lootRow)
    position(lootFilterFlagsTile,288,lootRow)
    position(lootFilterStateTile,302,lootRow)
    position(lootFilterMaskHighTile,316,lootRow)
    for i,tile in ipairs(lootPolicy.whitelistTiles) do position(tile,316+i*14,lootRow) end
    local patrolRow=compactMode and 52 or 108
    position(patrolMarker,0,patrolRow)
    position(patrolState,14,patrolRow)
    for i,tile in ipairs(patrolTiles) do position(tile,14+i*14,patrolRow) end
    for i, tile in ipairs(semTiles) do
        local columns = compactMode and 16 or 8
        local col = (i-1)%columns
        local r = math.floor((i-1)/columns)
        position(tile, 180 + col*10, (compactMode and 14 or 20) + r*10)
    end
end
local layoutLoader = CreateFrame('Frame')
layoutLoader:RegisterEvent('ADDON_LOADED')
layoutLoader:SetScript('OnEvent', function(_, _, addonName)
    if addonName ~= 'PriestBridge' then return end
    -- Old settings only recorded compact=true/false. Place those existing
    -- compact strips at the less crowded bottom-right on the first upgrade.
    if type(PriestBridgeSettings)=='table' and PriestBridgeSettings.compactAnchor=='TOPRIGHT' then
        compactAnchor = 'TOPRIGHT'
    else
        compactAnchor = 'BOTTOMRIGHT'
    end
    if type(PriestBridgeSettings)=='table' and PriestBridgeSettings.compact==true then
        setCompactMode(true)
    end
end)
local function switchLayout(compact)
    if type(PriestBridgeSettings)~='table' then PriestBridgeSettings={} end
    PriestBridgeSettings.compact = compact
    setCompactMode(compact)
    print('PriestBridge telemetry: '..(compact and 'compact' or 'normal')..' mode')
end
local function switchCompactAnchor(anchor)
    if type(PriestBridgeSettings)~='table' then PriestBridgeSettings={} end
    compactAnchor = anchor
    PriestBridgeSettings.compactAnchor = anchor
    PriestBridgeSettings.compact = true
    setCompactMode(true)
    print('PriestBridge compact telemetry: '..(anchor=='TOPRIGHT' and 'top-right' or 'bottom-right'))
end
-- Keep the semantic event/binding subsystem inside a separate Lua function.
-- The top-level addon chunk already declares close to Lua's 200-local limit;
-- giving these private counters and helpers their own function scope avoids
-- a parse-time failure while preserving the same event/script registrations.
-- Frame callbacks and the /pb slash override retain captured state as before.
(function()
local semSeq=0
local semGeneration=0
local semBindings={}
local semBindingIndex=1
local semEvents={}
local semCurrent=nil
local semRepeat=0
local semLastScan=0
local semDirty=true
local semFingerprint=nil
local semEventStreak=0
local semBindingsSent=0
local function safeText(v)
    if type(v)~='string' and type(v)~='number' then return '' end
    if issecretvalue and issecretvalue(v) then return '' end
    if canaccessvalue and not canaccessvalue(v) then return '' end
    return tostring(v):gsub('[|\r\n\t]',' ')
end
local function emitSem(text)
    if #semEvents >= 70 then table.remove(semEvents, 1) end
    table.insert(semEvents, string.sub(text,1,89))
end
local function encodedPacket(msg)
    semSeq=(semSeq+1)%65536
    msg=string.sub(msg or '',1,89)
    local len=#msg
    local sum=0
    for i=1,len do sum=(sum+string.byte(msg,i))%65536 end
    sum=(sum+semSeq+len)%65536
    local bytes={166,1,semSeq%256, math.floor(semSeq/256),len,sum%256,math.floor(sum/256)}
    for i=1,len do bytes[#bytes+1]=string.byte(msg,i) end
    for i=1,32 do
        local k=3*(i-1)
        semTiles[i]:SetColorTexture((bytes[k+1] or 0)/255,
                                    (bytes[k+2] or 0)/255,
                                    (bytes[k+3] or 0)/255,1)
    end
end
local function slotFromCommand(cmd)
    local n=string.match(cmd,'^ACTIONBUTTON(%d+)$')
    if n then
        local page=1
        if GetActionBarPage then
            local ok,p=pcall(GetActionBarPage)
            if ok and type(p)=='number' then page=p end
        end
        return (page-1)*12+tonumber(n)
    end
    local bars={MULTIACTIONBAR1BUTTON=60, MULTIACTIONBAR2BUTTON=48,
                MULTIACTIONBAR3BUTTON=24, MULTIACTIONBAR4BUTTON=36,
                MULTIACTIONBAR5BUTTON=144, MULTIACTIONBAR6BUTTON=156,
                MULTIACTIONBAR7BUTTON=168}
    for prefix,offset in pairs(bars) do
        local index=string.match(cmd,'^'..prefix..'(%d+)$')
        if index then return offset+tonumber(index) end
    end
    return nil
end
local function resolveCommand(cmd)
    local slot=slotFromCommand(cmd)
    if not slot or not GetActionInfo then return 'binding',0,cmd end
    local ok,kind,id=pcall(GetActionInfo,slot)
    if not ok or type(kind)~='string' or type(id)~='number' then
        return 'slot',slot,'slot '..slot
    end
    local name=''
    if kind=='spell' then
        if C_Spell and C_Spell.GetSpellName then
            local o,v=pcall(C_Spell.GetSpellName,id); if o then name=safeText(v) end
        elseif GetSpellInfo then
            local o,v=pcall(GetSpellInfo,id); if o then name=safeText(v) end
        end
    elseif kind=='item' then
        if GetItemInfo then
            local o,v=pcall(GetItemInfo,id); if o then name=safeText(v) end
        end
        if GetItemSpell then
            local o,spell=pcall(GetItemSpell,id)
            if o and safeText(spell)~='' then name=name..' > '..safeText(spell) end
        end
    elseif kind=='macro' then
        if GetMacroInfo then
            local o,v=pcall(GetMacroInfo,id); if o then name=safeText(v) end
        end
        if GetMacroItem then
            local o,v=pcall(GetMacroItem,id)
            if o and safeText(v)~='' then name=name..' > '..safeText(v) end
        end
        if GetMacroSpell then
            local o,v=pcall(GetMacroSpell,id)
            if o and safeText(v)~='' then name=name..' > '..safeText(v) end
        end
    end
    if name=='' then name=kind..' '..id end
    return kind,id,name
end
local function rebuildSemBindings()
    if InCombatLockdown then
        local ok,combat=pcall(InCombatLockdown)
        if ok and combat then return end
    end
    local rows={}
    -- GetBinding(i) returns command, primary-key, secondary-key.
    -- pcall adds a leading success flag: r[2]=command, r[3]=primary,
    -- r[4]=secondary. The old j=4 loop discarded almost all bindings.
    -- Preserve returned count even when the secondary key is nil.
    local function pack(...) return {n=select('#',...), ...} end
    if type(GetNumBindings)=='function' and type(GetBinding)=='function' then
        local ok,count=pcall(GetNumBindings)
        if ok and type(count)=='number' then
            for i=1,math.min(count,350) do
                local r=pack(pcall(GetBinding,i))
                if r[1] and type(r[2])=='string' then
                    local cmd=r[2]
                    for j=3,r.n do
                        local key=safeText(r[j])
                        if key~='' then
                            local kind,id,name=resolveCommand(cmd)
                            rows[#rows+1]=key..'|'..cmd..'|'..kind..'|'..id..'|'..name
                        end
                    end
                end
            end
        end
    end
    -- Transmit action-bar bindings first. Spell/item recordings depend on these,
    -- while movement, chat and interface shortcuts can follow later.
    local function priority(row)
        local _,cmd=string.match(row,'^([^|]+)|([^|]+)|')
        cmd=cmd or ''
        if string.match(cmd,'^ACTIONBUTTON') or string.match(cmd,'^MULTIACTIONBAR') then return 0 end
        if string.match(cmd,'^CLICK ') then return 1 end
        if string.find(cmd,'TARGET',1,true) or string.find(cmd,'INTERACT',1,true) then return 2 end
        if string.find(cmd,'MOVE',1,true) or string.find(cmd,'STRAFE',1,true)
           or string.find(cmd,'TURN',1,true) then return 3 end
        return 4
    end
    table.sort(rows,function(a,b)
        local pa,pb=priority(a),priority(b)
        if pa~=pb then return pa<pb end
        return a<b
    end)
    semDirty=false
    local fingerprint=table.concat(rows,'\n')
    if fingerprint==semFingerprint then return end
    semFingerprint=fingerprint
    semGeneration=(semGeneration+1)%256
    for i,msg in ipairs(rows) do rows[i]='B|'..semGeneration..'|'..msg end
    semBindings=rows
    semBindingIndex=1
    semBindingsSent=0
    semEventStreak=0
    emitSem('R|'..semGeneration..'|'..#rows)
end
local function semanticEvent(event, ...)
    local first, second, third = ...
    local ok=pcall(function()
        if event=='UNIT_SPELLCAST_SUCCEEDED' or event=='UNIT_SPELLCAST_CHANNEL_START'
           or event=='UNIT_SPELLCAST_START' or event=='UNIT_SPELLCAST_FAILED'
           or event=='UNIT_SPELLCAST_INTERRUPTED' then
            local unit=first
            if unit~='player' then return end
            local spellId=third
            if type(spellId)~='number' then return end
            local name=spellName(spellId) or ''
            local tag=event=='UNIT_SPELLCAST_SUCCEEDED' and 'S'
                   or event=='UNIT_SPELLCAST_CHANNEL_START' and 'H'
                   or event=='UNIT_SPELLCAST_START' and 'T' or 'F'
            emitSem(tag..'|'..spellId..'|'..safeText(name))
        elseif event=='PLAYER_TARGET_CHANGED' then
            -- Describe a selection, not a successful attack. Combat-restricted
            -- values may be secret: leave identity/status unknown if unreadable.
            local kind, life, name='unknown','unknown',''
            local ok,exists=pcall(UnitExists,'target')
            local readableExists=ok and (not issecretvalue or not issecretvalue(exists))
            if readableExists and type(exists)=='boolean' and not exists then
                kind='none'; life='none'
            elseif readableExists and type(exists)=='boolean' and exists then
                local a,b=pcall(UnitCanAttack,'player','target')
                if a and (not issecretvalue or not issecretvalue(b)) and type(b)=='boolean' then
                    kind=b and 'hostile' or 'nonhostile'
                end
                local c,d=pcall(UnitIsDeadOrGhost,'target')
                if c and (not issecretvalue or not issecretvalue(d)) and type(d)=='boolean' then
                    life=d and 'dead' or 'alive'
                end
                local e,n=pcall(UnitName,'target')
                if e then name=string.sub(safeText(n),1,36) end
            end
            emitSem('G|'..targetSeq..'|'..kind..'|'..life..'|'..name)
        elseif event=='PLAYER_REGEN_DISABLED' then
            emitSem('D|combat_start')
        elseif event=='PLAYER_REGEN_ENABLED' then
            emitSem('D|combat_end')
        elseif event=='LOOT_OPENED' or event=='LOOT_READY' then
            local count=0
            if type(GetNumLootItems)=='function' then
                local ok,n=pcall(GetNumLootItems)
                if ok and type(n)=='number' then count=math.max(0,math.min(n,99)) end
            end
            emitSem('L|'..(event=='LOOT_OPENED' and 'opened' or 'ready')..'|'..count)
        elseif event=='LOOT_SLOT_CLEARED' then
            local slot=type(first)=='number' and first or 0
            emitSem('L|slot_cleared|'..slot)
        elseif event=='LOOT_CLOSED' then
            emitSem('L|closed|0')
        elseif event=='UPDATE_BINDINGS' or event=='ACTIONBAR_SLOT_CHANGED'
               or event=='ACTIONBAR_PAGE_CHANGED' or event=='GET_ITEM_INFO_RECEIVED'
               or event=='UPDATE_MACROS' or event=='PLAYER_ENTERING_WORLD' then
            semDirty=true
        elseif event=='UNIT_AURA' then
            if first~='player' then return end
            local foods={'Food','Drink','Recently Bandaged'}
            for _,aura in ipairs(foods) do
                if findAuraSafely('player',aura,'HELPFUL')=='present' or
                   findAuraSafely('player',aura,'HARMFUL')=='present' then
                    -- Positive aura evidence only; absence/secret is never a failure.
                    if not SEM['lastAura'..aura] or GetTime()-SEM['lastAura'..aura]>8 then
                        SEM['lastAura'..aura]=GetTime()
                        emitSem('A|'..aura..'|present')
                    end
                end
            end
        end
    end)
    if not ok then return end -- client restrictions must not break base telemetry
end
for _,ev in ipairs({'PLAYER_ENTERING_WORLD','UPDATE_BINDINGS','ACTIONBAR_SLOT_CHANGED',
    'ACTIONBAR_PAGE_CHANGED','GET_ITEM_INFO_RECEIVED','UPDATE_MACROS',
    'UNIT_SPELLCAST_SUCCEEDED','UNIT_SPELLCAST_START','UNIT_SPELLCAST_CHANNEL_START',
    'UNIT_SPELLCAST_FAILED','UNIT_SPELLCAST_INTERRUPTED','UNIT_AURA',
    'PLAYER_TARGET_CHANGED','PLAYER_REGEN_DISABLED','PLAYER_REGEN_ENABLED',
    'LOOT_OPENED','LOOT_READY','LOOT_SLOT_CLEARED','LOOT_CLOSED'}) do
    pcall(function() SEM:RegisterEvent(ev) end)
end
SEM:SetScript('OnEvent',function(_, event, ...) semanticEvent(event, ...) end)

-- Post-hooks are observational, do not replace protected game functionality.
if type(hooksecurefunc)=='function' then
    if type(UseAction)=='function' then
        pcall(function() hooksecurefunc('UseAction', function(slot)
            if type(slot)=='number' then
                local kind,id,name=resolveCommand('ACTIONBUTTON'..slot)
                -- UseAction reports the actual slot; GetActionInfo is more precise.
                local ok,k,i=pcall(GetActionInfo,slot)
                if ok and type(k)=='string' and type(i)=='number' then
                    kind,id=k,i
                    if k=='spell' then name=spellName(i) or name
                    elseif k=='item' and GetItemInfo then
                        local yes,n=pcall(GetItemInfo,i); if yes then name=safeText(n) end
                    end
                end
                emitSem('C|'..slot..'|'..safeText(kind)..'|'..safeText(id)..'|'..safeText(name))
            end
        end) end)
    end
    if C_Container and type(C_Container.UseContainerItem)=='function' then
        pcall(function() hooksecurefunc(C_Container,'UseContainerItem',function(bag,slot)
            local item=0
            if C_Container.GetContainerItemID then
                local ok,v=pcall(C_Container.GetContainerItemID,bag,slot)
                if ok and type(v)=='number' then item=v end
            end
            emitSem('I|'..item..'|'..bag..'|'..slot)
        end) end)
    end
end
local semTimer=0
SEM:SetScript('OnUpdate',function(_,dt)
    semTimer=semTimer+dt
    if semTimer<.20 then return end
    semTimer=0
    if semDirty and GetTime()-semLastScan >= 2 then
        semLastScan=GetTime()
        pcall(rebuildSemBindings)
    end
    if not semCurrent or semRepeat<=0 then
        local haveEvents = #semEvents>0
        local haveBindings = #semBindings>0
        -- The old event-first FIFO could *starve binding packets indefinitely*
        -- during a busy farming demonstration (casts, target switches, looting).
        -- Interleave the catalog and game events. For the first 24 bindings,
        -- alternate; afterward reserve every third packet for a binding.
        local warmingUp = semBindingsSent<math.min(#semBindings,24)
        local sendBinding = haveBindings and (not haveEvents or
            semEventStreak >= (warmingUp and 1 or 2))
        if sendBinding then
            semCurrent=semBindings[semBindingIndex]
            semBindingIndex=semBindingIndex%#semBindings+1
            semBindingsSent=semBindingsSent+1
            semEventStreak=0
            semRepeat=3
        elseif haveEvents then
            semCurrent=table.remove(semEvents,1)
            semEventStreak=semEventStreak+1
            semRepeat=4
        else
            semCurrent='P|0'
            semRepeat=3
        end
        encodedPacket(semCurrent)
    end
    semRepeat=semRepeat-1
end)

-- Client-side diagnostics: no server access and no gameplay automation.
-- Run /pb bindings *out of combat* to inspect enumeration and packet backlog.
local previousPriestBridgeSlash = SlashCmdList.PRIESTBRIDGE
SlashCmdList.PRIESTBRIDGE=function(msg)
    if msg=='compact' then switchLayout(true)
    elseif msg=='normal' or msg=='full' then switchLayout(false)
    elseif msg=='top' then switchCompactAnchor('TOPRIGHT')
    elseif msg=='bottom' then switchCompactAnchor('BOTTOMRIGHT')
    elseif msg=='bindings' then
        local count=0
        if type(GetNumBindings)=='function' then
            local ok,n=pcall(GetNumBindings)
            if ok and type(n)=='number' then count=n end
        end
        print('PriestBridge bindings: API entries='..count..', resolved='..#semBindings..
              ', generation='..semGeneration..', transmitted='..semBindingsSent..
              ', queued events='..#semEvents)
        if #semBindings==0 then
            print('PriestBridge: no bindings were enumerated. Try /reload outside combat.')
        else
            print('PriestBridge next record: '..semBindings[semBindingIndex])
        end
    else
        previousPriestBridgeSlash(msg)
    end
end
-- Lua 5.1 treats a following parenthesized expression as a continuation of
-- this function call unless an explicit statement separator is present.
end)();


-- v0.27+: selected-target nameplate vision marker (read-only display).
-- The marker is attached to the selected NAMEPLATE UNITFRAME, not to the
-- NamePlate base frame. Never use GetCenter()/GetLeft() screen coordinates,
-- which can be restricted in combat. No clicks, targeting or movement in Lua.
-- Three high-contrast 8x8 tiles at 12 UI-unit intervals are recognized by the
-- Python camera decoder; they unambiguously tag the currently selected plate.
-- Combat restrictions or an offscreen nameplate cause NO marker, never a guess.
-- Keep the marker in its own function scope. WoW's Lua compiler allows at
-- most 200 simultaneously active locals per function; this addon has enough
-- prior top-level locals that adding these at chunk level fails to compile.
-- The frame scripts and slash handler retain the captured locals after init.
(function()
local visionEnabled = true
local markedPlate
local visionErrorCount = 0
local function makeVisionMarker(unitFrame)
    if unitFrame.PriestBridgeVision then return unitFrame.PriestBridgeVision end
    local ok, indicator = pcall(function()
        local tiles = {}
        local colors = {{0,.92,.68},{1,.22,.8},{1,.79,.14}}
        for i = 1,3 do
            local t = unitFrame:CreateTexture(nil,'OVERLAY')
            t:SetSize(8,8)
            t:SetPoint('BOTTOMLEFT',unitFrame,'TOP',-16+(i-1)*12,7)
            t:SetColorTexture(colors[i][1],colors[i][2],colors[i][3],1)
            t:Hide()
            tiles[i] = t
        end
        return tiles
    end)
    if not ok then
        visionErrorCount=visionErrorCount+1
        if visionErrorCount==1 then
            print('PriestBridge: selected-nameplate vision overlay restricted; approach will remain disabled.')
        end
        return nil
    end
    unitFrame.PriestBridgeVision=indicator
    return indicator
end
local function showVision(plate, visible)
    if not plate or not plate.UnitFrame then return false end
    local markers = visible and makeVisionMarker(plate.UnitFrame) or plate.UnitFrame.PriestBridgeVision
    if not markers then return false end
    for _,tile in ipairs(markers) do tile:SetShown(visible) end
    return true
end
local function updateVisionMarker()
    if not visionEnabled or not C_NamePlate or
        type(C_NamePlate.GetNamePlateForUnit)~='function' then return end
    local ok, plate = pcall(C_NamePlate.GetNamePlateForUnit,'target')
    if not ok or not plate then
        if markedPlate then pcall(showVision,markedPlate,false);markedPlate=nil end
        return
    end
    -- Only visible nameplates: a target may exist but be behind the player
    -- or outside nameplate range. The Python client must then not move.
    local visible, shown = pcall(function() return plate:IsShown() end)
    if not visible or not shown then
        if markedPlate then pcall(showVision,markedPlate,false);markedPlate=nil end
        return
    end
    local allowed, hostile = pcall(UnitCanAttack,'player','target')
    if not allowed or (issecretvalue and issecretvalue(hostile)) or
        (canaccessvalue and not canaccessvalue(hostile)) or not hostile then
        if markedPlate then pcall(showVision,markedPlate,false);markedPlate=nil end
        return
    end
    if markedPlate == plate then return end
    if markedPlate then pcall(showVision,markedPlate,false);markedPlate=nil end
    local success, displayed = pcall(showVision,plate,true)
    if success and displayed then markedPlate=plate end
end
local VISION=CreateFrame('Frame')
VISION:RegisterEvent('PLAYER_TARGET_CHANGED')
pcall(function() VISION:RegisterEvent('NAME_PLATE_UNIT_ADDED') end)
pcall(function() VISION:RegisterEvent('NAME_PLATE_UNIT_REMOVED') end)
VISION:RegisterEvent('PLAYER_ENTERING_WORLD')
VISION:SetScript('OnEvent',function() pcall(updateVisionMarker) end)
local visionElapsed=0
VISION:SetScript('OnUpdate',function(_,dt)
    visionElapsed=visionElapsed+dt
    if visionElapsed>=.20 then
        visionElapsed=0
        pcall(updateVisionMarker)
    end
end)
local previousVisionSlash=SlashCmdList.PRIESTBRIDGE
SlashCmdList.PRIESTBRIDGE=function(msg)
    if msg=='vision off' then
        visionEnabled=false
        updateVisionMarker()
        print('PriestBridge selected-nameplate marker OFF')
    elseif msg=='vision on' then
        visionEnabled=true
        updateVisionMarker()
        print('PriestBridge selected-nameplate marker ON')
    elseif msg=='pullrange' then
        refreshPullRanges()
        print('PriestBridge pull range: Mind Blast='..pullRanges.mind_blast..
              ', Pain='..pullRanges.pain..', Smite='..pullRanges.smite..
              ', Shoot='..pullRanges.shoot)
    elseif msg=='vision' then
        print('PriestBridge nameplate vision='..(visionEnabled and 'on' or 'off')..
              '; visible marker='..(markedPlate and 'yes' or 'no')..
              '; overlays denied='..visionErrorCount)
    else previousVisionSlash(msg) end
end
end)()
