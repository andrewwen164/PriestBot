# PriestBot v0.38.2 — Patrol-safe Fortitude and Inner Fire upkeep

- **Fix:** the A ⇄ B patrol fast path was running before the optional Fortitude and Inner Fire checks; enabled buffs could therefore be skipped for entire patrol sessions. Both now run during safe out-of-combat windows before returning to patrol movement.
- A recorded route, completed 360° survey, or repeated unsuccessful Tab searches no longer prevents enabled self-buffs from refreshing. The bot never intentionally interrupts an active cast, Heal, drinking, looting, or an observable attack/combat situation to rebuff.
- Absent aura signals can be retried, but no more often than every 20 seconds during a single idle/patrol episode. A new real target resets that episode. Normal GCD checks still apply, and a GCD-blocked attempt does not consume the retry budget.
- At worker startup, activity logs now explicitly show whether each self-buff is ON or OFF and the configured action-bar key. **Both toggles remain OFF by default**; users must enable them in Combat Rotation and bind the correct WoW actions (fresh defaults are Fortitude Shift+1 and Inner Fire Shift+2). Existing saved opt-in choices and bindings are preserved.
- Buffs still require at least 50% mana and usable addon aura telemetry. An unreadable/unknown aura after an unconfirmed keypress is not proof that the buff landed: this release does not invent a cast confirmation. Verify `/pb auras` and the action-bar mapping if neither buff fires.
- PriestBridge Lua is unchanged from v0.38.1. Test on a supervised A/B patrol and confirm `DO fortitude` / `DO inner_fire` followed by readable aura states.

---

# PriestBot v0.38.1 — Bounded Shadow Word: Pain failure retry

- A freshly correlated **generic spell failed/cooldown** signal immediately after Pain now schedules a GCD-safe retry, even when the addon shows only an *estimated* aura. Previously only a special `pain_resist` event queued this retry.
- Retains **at most 2 retries per target**, your custom minimum target HP (default 35%), minimum mana, GCD, and a positive aura check. After repeated failures it falls back to wanding instead of spamming.
- A spellcast-success signal confirms the server accepted a cast, **not that the debuff landed**. Log now says so for Pain. When Forever suppresses miss/target-aura telemetry, an undetected miss can still be impossible to identify; this release does not blindly recast on unknown aura alone.
- PriestBridge Lua is unchanged; no new addon parser exposure. Verify behavior with in-game logs under supervision.

---

# PriestBot v0.38.0 — Fear-aware multi-mob defense and 55% Heal

- Keep v0.37.9 patrol on/off diagnostics unchanged.
- Heal below 55% HP for ALL mob counts (older shipped 60% and 78% defaults migrate automatically). Custom Heal thresholds other than the old defaults survive. Early multi-mob Shield remains enabled when selected.
- Optional Psychic Scream: enable **Psychic Scream (2+ nearby mobs; experimental)** under Combat Rotation. Bind a WoW action-bar slot or macro with `/cast Psychic Scream`, and match **Psychic Scream** in Spell key bindings (suggested Shift+8). It is DISABLED until you opt in.
- Trigger requires player in combat, 2+ positively reported attackers, 2+ engaged mobs, 2+ attacking mobs within about eight yards, HP <=65%, mana >=25%, and no active player cast; respects game/estimated GCD and conservative 31.5s cooldown. A keypress does not confirm the fear landed.
- Important: Rank 1 only fears up to two enemies, fear may break from damage, and frightened mobs may bring back additional enemies. Test under supervision away from extra packs. No native spell-cooldown or fear-aura confirmation is available yet; this is a deterministic first-stage policy, not ML-trained behavior.
- Leave **Stop Wand before Heal** enabled with a working `/stopcasting` macro when using the defense sequence. Actual Lua 5.1 and in-game behavior require verification.

---

## v0.37.9: visible patrol status and safe scan handoff

- Show clear **PATROL ENABLED / PATROL OFF** status directly under the saved A⇄B route.
- Log the actual patrol state on every worker start, including missing setup prerequisites.
- When a full 360 scan ends and a saved route is disabled, explicitly report that the worker is using stationary search instead of implying it is waiting on respawns.
- Treat a hard recorded navigation fault as a stop even when native combat telemetry is unknown; never keep spinning with a faulted navigator.
- Do not silently opt into movement: to enable a saved trail, check **Enable patrol after camera/Tab scan** in Setup & Tools. Movement, vision, and addon telemetry must also be enabled.
- Does not change the PriestBridge Lua addon. In-game Windows client validation remains required.

## v0.37.8: post-loot corpse targeting + no-Escape safety

**Fix:** A dead corpse could remain selected after `LOOT CLOSED`. Combat correctly went back to PATROL, but the live continuous-W probe rejected *any* target and immediately released W. The bot now enters a bounded post-loot clear-target state, confirms the corpse was deselected from the next PriestBridge observation, then resumes the A ⇄ B route. Unconfirmed clearance stops safely instead of a forever `DO move_forward`/`Released W` loop.

**Important one-time setup:** `Esc` can open the WoW game menu if the selected target disappeared before the key arrives. PriestBot no longer sends it for `clear_target`, including old installations. In WoW use `/macro` to create this macro:

```text
/cleartarget
```

Place the macro on an action bar and bind a dedicated key such as **Shift+F12**. In PriestBot open **Configure spell keys** and assign **Clear target = shift+f12**. Verify the macro manually both with a corpse selected and with no target; it should never open a menu. Reopening an existing saved `config.json` still preserves its prior `esc` binding, but the worker refuses to dispatch `clear_target` until this is fixed. Fresh installs default to `shift+f12` but still require creating/binding the macro in-game. The app cannot verify your actual WoW action-bar binding.

**Also:** input dispatch now checks for a pause request immediately before sending a key. The post-loot clear-target logic only runs for a confirmed selected corpse and has at most two attempts. No PriestBridge Lua source changes; no new Lua compatibility risk from this patch. Unit tests and release validation cover these transitions, but live gameplay remains unverified.

**Upgrade:** Stop PriestBot → Setup & Tools → Update from ZIP → restart. Preserve the saved route and local `config.json`. Set up the clear-target macro before enabling live input.

---

## v0.37.7: false obstacle and PAUSED ↔ SEARCH loop fix

- **Fixed a confirmed root cause of false obstacle reports.** A planned W
  command used to start a 0.36-second movement-progress timer before the
  Windows input motor had actually pressed W. After repeated short or delayed
  decisions this wrongly attempted six jump recoveries and declared a wall.
- A ⇄ B routes now track continuous forward progress **only after the driver
  has sent W down**. The foreground motor uses fresh PriestBridge positions,
  a 3-second straight-walking interval, and at least five fresh position
  samples before deciding a prolonged no-motion condition is real. Corrections
  and in-place turns do not count as failed forward movement.
- No automatic six-jump obstacle recovery from unverified, planned actions.
  Genuine prolonged lack of movement stops safely with a diagnostic indicating
  possible W binding/input, immobilization, collision, or telemetry issues;
  it **does not claim that an obstacle was seen**.
- **Fixed the repeated `STATE PAUSED -> SEARCH -> PAUSED` loop.** RecoveryCoordinator
  had been interpreting terminal patrol failures as unreachable targets and
  clearing the target, re-entering SEARCH on each tick. Terminal patrol errors
  now stop the worker without target-skip recovery.
- Keep existing saved A ⇄ B routes, continuous walking, moving Tab checks,
  custom search distance, and combat logic unchanged.
- Added unit tests for pre-input idle false positives, real key-down timing,
  fresh-versus-stale telemetry, steering grace, observed travel, and terminal
  stop preservation. In-game Windows input and actual WoW obstacles are not
  simulated by the test suite.
- PriestBridge Lua source is **unchanged**; no new Lua parser risks or added
  main-chunk locals. Only the Python desktop app and installer metadata change.

**Upgrade:** Stop PriestBot → Setup & Tools → Update from ZIP → choose the
v0.37.7 ZIP → restart. Existing A ⇄ B trail stays saved. Supervise a run
on open ground. If you get `continuous W produced only ...yd`, check that W
is truly bound to move forward (not typing in chat), WoW is foreground, and
`/pb patrolpos` is updating both position and facing while you manually walk.

## v0.37.6: A ⇄ B patrol scan-loop recovery

- Fixed a confirmed state-machine failure mode: a blocked, stale, or unavailable
  patrol used to **turn off route movement and silently fall back to endless
  stationary Tab / 360° searches**. It now stops with the exact navigation
  reason and a useful instruction; the foreground driver releases held input.
- Time-based fallback full 360° searches now require **measured route travel**
  since the previous full scan. Simply standing at an endpoint or repeating
  decisions no longer starts another scan when distance has not increased.
- An already-paused navigator cannot restart the stationary survey through
  an alternate search-state path. Recoverable pose interruptions still wait
  briefly; persistent missing/stale pose and uncorrectable turning/stuck input
  stop visibly, rather than silently abandoning A ⇄ B movement.
- Added explicit endpoint logs: `reached B; reversing toward A` and the
  matching A → B return. The recorded path and custom scan yardage remain saved.
- Added deterministic tests for repeated A → B → A cycles, resuming B → A
  after a full survey, no rescan without movement, and route fault handling.
- PriestBridge Lua is **byte-for-byte unchanged** from the previous hotfix;
  there are no new Lua globals or parser constructs. This release does not
  claim to reproduce the user's live in-game symptom without their logs.

**Upgrade:** Stop PriestBot → Setup & Tools → Update from ZIP → choose the
v0.37.6 ZIP → restart. Use live input only while supervising the first full
A → B → A trip. If it stops, copy the final `PATROL PAUSED` reason and nearby
logs: this distinguishes stale position, turn-key trouble, route drift and a
physical obstacle without hiding the failure behind more 360 scans.

## v0.37.5: Multi-mob survival

- Earlier Shield and Heal for **confirmed** 2+ attackers, with a higher threshold for 3+.
- Faster Shield/Heal dispatch under multiple attackers while preserving GCD gates.
- No new pull until health/mana recover following a multi-mob encounter.
- Optional **experimental** 0.24-second strafe-kite only along a recorded, validated trail, with readable threat, Shield and Pain active, no cast in progress, and a strict two-pulse limit. OFF by default. Verify your Q/E strafe keys before enabling.
- The existing Stop Wand before Heal setting remains opt-in, and requires an actual /stopcasting macro.
- PriestBridge Lua is unchanged from v0.37.4.

## v0.37.4 — moving mob acquisition during continuous patrol

- While following a verified A ⇄ B trail with continuous W, periodically press
  the existing `next_target` binding (Tab by default), without stopping or
  steering away from the recorded route. Defaults to **every 0.75 seconds**.
- New **Setup & Tools → Recorded patrol** options: turn moving Tab searches
  on/off (default on), and tune cadence from 0.5 to 5 seconds. The recorded
  route and your yardage interval for stationary 360-degree surveys remain
  unchanged.
- Moving Tab is allowed only with foreground game focus, healthy/peaceful
  telemetry, an explicit addon **no selected target** indication, and a safe
  live patrol steering decision. A selected target/corpse, threat, health/mana
  gate, stale pose, route endpoint, focus loss, or driver failure releases W
  and returns control to the main combat/loot/search logic.
- The moving search itself does **not** claim that it found a mob; the game
  addon must confirm a selected target on a subsequent sample. No extra Lua
  fields, hooking, or in-game addon logic is required.
- **PriestBridge.lua is byte-for-byte unchanged** from the 0.37.2 Lua syntax
  hotfix, including the fix for the 200-local limit and ambiguous statement.

## v0.37.3 — smooth continuous A ⇄ B patrol

- The bot now holds W continuously for up to 10 seconds with fresh PriestBridge
  position/safety checks approximately every 140 ms. It does not release W
  after every small recorded waypoint.
- Pure-pursuit steering uses an 8.5-yard lookahead target interpolated along
  the verified trail; a sharp bend reduces the lookahead to 2.7 yards.
- Small heading corrections use the configured left/right turn keys **while
  forward remains held**. Sharp turns stop forward motion and realign.
- Custom yardage still triggers the complete 360-degree survey after observed
  travel. Combat, target detection, death, low health/mana, stale telemetry,
  obstacles and game focus loss stop or release movement.
- Rejoining the route after a fight remains position-verified. No obstacle
  avoidance or live-game route validation is implied.
- **Lua addon source is byte-identical to v0.37.2**, retaining the prior
  compilation and Lua 5.1 syntax hotfixes; only the TOC version was bumped.

# PriestBot v0.37.2 — Lua 5.1 Syntax Compatibility Hotfix

Fixes WoW's `PriestBridge.lua:1651: ambiguous syntax (function call x new
statement) near '('` message, which surfaced after the 200-local-variable
fix. The semantic subsystem and nameplate-vision subsystem are two separate
parenthesized function initializers; the WoW Lua parser needs an explicit
semicolon between adjacent initializers. This release adds that statement
separator. All existing telemetry, combat, patrol, loot and UI behavior is
otherwise unchanged.

**Install both parts:** Stop PriestBot → **Setup & Tools → Update from ZIP...** →
`PriestBot-v0.37.2-Lua51-syntax-hotfix.zip` → restart PriestBot →
**Setup & Tools → Install / repair PriestBridge** → `/reload` in WoW. The last
addon install step is essential; a PriestBot-only update leaves the older Lua
file on disk. Check `/pb show` after reloading, then test under supervision.

---

# PriestBot v0.37.1 — PriestBridge Lua 200-Local Compiler Hotfix

Fixes a **game-client addon load failure**:
`Interface/AddOns/PriestBridge/PriestBridge.lua:1527: main function has more than 200 local variables`.
The existing action-semantics event/binding counters and callbacks are now
initialized in their own Lua function scope, avoiding the compiler's 200-local
limit at the top level. All registered events, telemetry strips, loot filters,
patrol coordinates, death alerts, and slash commands remain wired as before;
there is **no change to the telemetry protocol** or bot rotation.

**Fix/install:** Stop PriestBot → **Setup & Tools → Update from ZIP...** →
`PriestBot-v0.37.1-PriestBridge-Lua-hotfix.zip` → restart PriestBot.
Then use **Setup & Tools → Install / repair PriestBridge** to copy the corrected
Lua addon to the WoW AddOns directory. In game, type `/reload`, verify the
PriestBridge marker is visible (`/pb show`), and make sure the Lua error is gone
before using live input. A Python-only ZIP update **does not fix an old Lua file
already installed in WoW**. The previous v0.37.0 patrol stride and editable
yardage settings are unchanged.

---

# PriestBot v0.37.0 — Long Patrol Strides and 360° Searches

Patrol now follows a **travel → full 360° mob search → travel → search**
rhythm along the recorded A ⇄ B trail. The default stride is **10 yards of
actual observed walking**, not ten attempted W keypresses. The Setup & Tools
patrol panel accepts **any positive numeric yardage**, including decimals
such as 7.5 or 12.5, with 10 as the initial default. After the requested
distance, PriestBot stops moving and runs its existing 12-sector camera/Tab
search, then continues toward the next endpoint. At A or B, direction reverses
as before. The standalone sector-search checkbox does not disable this required
patrol scan.

The old routine stopped to press Tab after nearly every short walking pulse.
It now looks ahead as much as 8.5 yards along approximately straight sections
and can hold W for up to 0.83 seconds per controlled movement, rechecking
position and game focus between holds. Shorter movement/turn pulses are retained
at bends and during off-route recovery; no straight-line shortcuts across sharp
recorded bends are permitted. Combat, player death, loot, low health/mana,
stale/blocked telemetry, obstruction and F9 emergency stop still take priority.
The old time-based 360 survey remains as a fallback if a travel stride stalls.

**Upgrade:** Stop the farmer → **Setup & Tools → Update from ZIP...** →
`PriestBot-v0.37.0-long-stride-patrol.zip` → restart. Your recorded A ⇄ B
route and all existing settings are preserved. Confirm **Enable patrol** and
enter your desired stride distance (10 yards recommended), then test in dry-run and
observe the activity log: `PATROL: walking ...`, followed after measured travel
by `completed 10.0-yard patrol stride; 360-degree mob search`. When farming
is active, do an attended test of the first A ⇄ B cycle to check actual
heading and movement speed. v0.36.9 is the rollback version.

No new PriestBridge addon protocol or dependencies are needed; v0.36.8+
PriestBridge is compatible. The bot still cannot see or plan paths around
unrecorded walls/rocks; a recorded sharp turn yields shorter safe movement.

---

# PriestBot v0.36.9 — Patrol Rejoin After Combat

This release repairs the two-point patrol handoff after combat and looting.
PriestBot anchors the initial A ⇄ B route from the first readable position
*before* it chooses an offensive action. Starting at Point B establishes the
B → A travel direction. If the first readable position arrives only after a
pull, patrol can initialize from a recorded waypoint up to 40 yards away and
walk back to it with the usual bounded, position-verified inputs. It never
guesses where to walk on a missing, invalid, or wrong-map observation.

When combat displaces the character, it now travels to the **nearest recorded
route waypoint**, then resumes the existing direction along the trail. It no
longer insists on returning to the last completed breadcrumb if a closer safe
rejoin is available. Normal HP, mana, combat/aggro and obstacle checks are
still enforced; this is not obstacle-aware navigation and may need a manual
reset in complicated terrain.

Finishing a verified in-range loot interaction immediately re-arms patrol;
it does not start another full 360-degree sweep first. The activity log now
reports **the exact reason** for `PATROL -> SEARCH` fallback and reports the
initial anchor and intended direction. A temporary unreadable/stale position
waits safely for up to eight seconds before patrol falls back to stationary
search with the reason logged.

**Upgrade:** Pause farming → **Setup & Tools → Update from ZIP...** → choose
`PriestBot-v0.36.9-patrol-route-rejoin.zip` → restart. Record Start at A,
walk to B, record End, and explicitly check **Enable patrol**. Start the
farmer standing at B. In dry-run, check for a log like `PATROL: initial anchor
established at waypoint ...; travel toward Point A after combat.` After a
kill, it should rejoin the nearest route point and continue A ⇄ B.

The PriestBridge position protocol and all Discord death-alert, combat,
looting, visual UI and 35% Pain settings remain compatible with v0.36.8;
no addon reinstall is required if that version is already installed. Keep
v0.36.8 as a rollback option. Live obstacle/collision behavior still requires
attended testing on the user's Windows WoW client.

---

# PriestBot v0.36.8 — Discord Death Alerts & Immediate Stop

The farmer now **stops immediately when PriestBridge confirms that your
character has died**, independently of whether phone alerts are enabled. It
also sends an optional Discord webhook message so your iPhone can notify you
through the Discord app. The death signal comes from a dedicated PriestBridge
telemetry tile using `PLAYER_DEAD` and revival events; an unreadable or empty
health bar alone is **not** treated as confirmed death.

### Set up Discord notifications

1. In your Discord server, create a private channel (e.g. `#priestbot-alerts`).
2. Edit the channel → **Integrations → Webhooks → New Webhook → Copy Webhook URL**.
   You may need the **Manage Webhooks** permission.
3. In PriestBot's **Setup & Tools → Discord death alerts**, paste the URL,
   enable **Notify my phone when a player death is confirmed**, and click
   **Send test alert**. Ensure your iPhone's Discord app and that channel's
   notifications are enabled.

The webhook URL is a **secret**: anyone with it can post into the channel.
PriestBot stores it in the local `config.json` (not encrypted), masks it in the
app, does not place it in exported diagnostics, and does not log its value.
Only HTTPS Discord webhook URLs are accepted. Alerts use a short-lived daemon
thread and a five-second request timeout, so a Discord outage cannot stall the
farming loop. No Discord account token, bot account, or extra dependency is needed.

**Upgrade:** Stop farming, select **Setup & Tools → Update from ZIP...**, choose
`PriestBot-v0.36.8-discord-death-alerts.zip`, and restart. **Install/repair
PriestBridge and run `/reload` in WoW** to activate the new confirmed-death
tile; the older addon cannot produce confirmed death notifications. Test in
dry-run first, optionally use `/pb death` to inspect the death signal, then
confirm the bot stops when your character dies. Existing config, patrol route,
35% Shadow Word: Pain cutoff, other rotation logic and visual UI are unchanged.
Keep v0.36.7 for rollback.

**Limits:** This monitors death while the farmer is running and can read the
visible PriestBridge telemetry. It cannot notify while the PC is asleep, the
game is closed, or telemetry is fully obscured. An unknown death signal still
uses the existing safety pause rather than sending a potentially false alert.

---

# PriestBot v0.36.7 — Persistent Patrol After Combat

Recorded A ⇄ B patrol is now a persistent travel objective. When the initial
360-degree enemy search finds a mob at Point B, PriestBot remembers Point B
before engaging. Once combat and any configured looting finish, it returns
to the recorded path and resumes toward Point A instead of restarting a
complete 360-degree scan after every kill. It still probes for mobs along
the route and performs occasional full-sector scans on the existing patrol
survey timer.

While recovering to a waypoint after combat displacement, PriestBot suppresses
new patrol Tab probes until it reaches the recorded corridor. Existing health,
mana, attacker-first, telemetry freshness, obstacle, and foreground-input
safety checks are unchanged. If the route cannot be safely recovered, patrol
pauses and the ordinary stationary search remains available.

**Upgrade:** Pause farming, use **Setup & Tools → Update from ZIP...**, select
`PriestBot-v0.36.7-persistent-patrol.zip`, and restart. Your saved patrol route,
keybinds, loot whitelist, 35% Shadow Word: Pain threshold, and visual UI are
preserved. Check `/pb patrolpos`, confirm patrol is enabled, and test the route
in dry-run before enabling real key presses. The addon Lua protocol did not
change; `/reload` is optional if you already have the v0.36.6 addon. Keep the
v0.36.6 ZIP for rollback.

---

# PriestBot v0.36.6 — Shadow Word: Pain at 35% Target Health

Shadow Word: Pain is now cast or retried only when the target is at **35% HP
or higher** (previously 40%). The engine's existing aura, mana, GCD, and
confirmed-cast protections still apply. An installed profile containing the
previous 40% default (or the older 55% default) migrates automatically to
35%; explicitly customized thresholds other than those old defaults remain
unchanged. Spell rotations and UI styling are otherwise unchanged.

**Upgrade:** Pause PriestBot, select **Setup & Tools → Update from ZIP...**, and
choose `PriestBot-v0.36.6-pain-35-percent.zip`. Confirm the health cutoff in
dry-run before enabling real key presses. v0.36.5 remains a rollback release.

---

# PriestBot v0.36.5 — Full-Fidelity Mockup Details

This release adds the visual details from the approved PriestBot mockup:

- An original, softly glowing halo emblem in the desktop header.
- Green health cross, blue mana drop and golden target crosshair icons on the
  telemetry cards, including matched percentage text colors.
- Play, stop, verify and download glyphs inside all four safety-toolbar buttons.
- Gold, keyboard-operable checkboxes with dark checkmarks, including the
  Looting, Record & Review, and Setup & Tools tabs.
- Custom rounded gold-selected navigation tabs with mouse, Left/Right and
  Ctrl+Tab / Ctrl+Shift+Tab operation.
- Decorative section icons for combat, preferences, session, looting, and the
  activity log. Consistent custom card outlines and a gold footer.

**Gameplay is unchanged.** The engine, navigation, loot-policy evaluation,
PriestBridge Lua logic, recording/learning internals and emergency-stop
mechanism are identical to v0.36.4. The custom controls call the original
application functions and write the same Tk variables. No new package
dependency is required (icons are drawn with the already-required Pillow).

**Install:** Pause farming and use **Setup & Tools → Update from ZIP...** with
`PriestBot-v0.36.5-mockup-fidelity.zip`. Restart in dry-run, inspect the four
tabs, verify F6/F8/F9, and confirm addon telemetry before live input. Keep
the v0.36.4 ZIP as rollback. As before, actual Windows pixel layout requires
a screenshot review on the user's screen; tests run headlessly here.

---

# PriestBot v0.36.4 — Rounded Console Refinement

This is a **visual-only refinement** of v0.36.3 to more closely match the
approved mockup: softly rounded, outlined navy cards; gold-accented and red
rounded primary action buttons; rounded Health, Mana, and Target bars; a
rounded live-input switch; and rounded Farm and Activity Log sections.

All core controls retain their original callbacks, hotkeys, safety rules,
settings, addon interface and log behavior. No game logic or loot policy was
changed. The UI uses Pillow, which is already in requirements.txt, and does
not introduce a new package requirement.

**Install:** Pause farming, open **Setup & Tools → Update from ZIP...**, and
select `PriestBot-v0.36.4-rounded-ui.zip`. Confirm dry-run, addon telemetry,
button actions and keyboard shortcuts before resuming live input. Keep the
v0.36.3 release ZIP for rollback. The appearance still needs a live Windows
visual check because the automated test machine has no graphics display.

---

# PriestBot v0.36.3 — Desktop Console Refresh

This release changes **only the desktop UI**, preserving the working v0.36.2
combat, navigation, looting, key binding, and addon protocol behavior.

- Dark navy and warm gold native Tk/ttk styling without new dependencies.
- Larger, always-visible Start/Pause, Emergency Stop, Verify Addon, and
  Export Diagnostics controls. Real key presses still default OFF at launch.
- Read-only Health, Mana and Target progress cards driven by the **same**
  telemetry values as the original text display; all earlier aura, target,
  mob and decision telemetry is still visible.
- Farm settings organized into Combat Rotation, Farming Preferences and
  Session. Looting, Record & Review, Setup & Tools retain their actions.
- Scrollable settings tabs and a cleaner, height-limited activity log; Clear
  log affects only the visible log, never saved diagnostics or recordings.

**Install:** Pause the bot, use **Setup & Tools → Update from ZIP...**, and
select PriestBot-v0.36.3-ui-refresh.zip. Your installed config, recorded
demonstrations, calibration, keys and addon folder settings are preserved.
No loot-policy reapplication is needed because the addon logic is unchanged.
As usual, begin in dry-run and verify telemetry before enabling live input.

**Testing:** UI wiring and inherited automated tests can run without WoW.
Live Windows appearance and gameplay must still be checked on the user's
machine. The v0.36.2 ZIP remains the rollback option.

---

# PriestBot v0.36.2 — Substring and Lua-Pattern Whitelists

The **Looting → Always loot** whitelist now accepts four rule types, one per
line, with the existing curated 27-item white-drop preset preserved:

```text
Felcloth
item:12345
contains:bag
pattern:^Greater
```

- `Felcloth` matches **only** that item name, ignoring case.
- `item:12345` matches only that item ID.
- `contains:bag` matches any loot item with `bag` anywhere in its name,
  ignoring case (e.g. `Green Leather Bag`). This is the simplest choice for
  bag drops; it **does not** match `Backpack`, `Knapsack`, or `Sack`. Add
  `contains:backpack`, `contains:knapsack`, and `contains:sack` separately if
  those are desirable. These broader rules can also pick up unwanted items.
- `pattern:^Greater` matches item names **starting with** `Greater`. This is
  a case-sensitive **Lua 5.1 pattern**, *not* full Python/PCRE regular
  expressions; modifiers such as `(?i)` are unsupported. Use `contains:` for
  simple case-insensitive search. In particular `contains:bag` is **not**
  written as `.*bag.*`.

These rules override disabled white/gray quality checkboxes, but do not
override the separate **money** and **quest** settings. If the addon cannot
safely inspect loot (or encounters an invalid Lua pattern), selective looting
blocks rather than skipping an unknown item. The desktop's optical whitelist
fingerprint detects mismatches between your saved rules and the loaded addon.
Spell rotation, combat movement and corpse targeting were not modified.

**Upgrade from v0.36.1:** Keep your existing config and install this release
through **Update from ZIP...**. Existing exact-name and item-ID whitelist
entries remain intact. Edit the whitelist, click **Apply selected loot rules
to WoW addon**, then type `/reload` in WoW. Disable WoW's native Auto Loot
before testing. Verify an intended white item, an unwanted white item and a
green item with F9 emergency stop ready. The new filtering rules have not
been validated on a live WoW Forever session, so begin attended.

---

# PriestBot v0.36.1 — Curated White-Drop Preset

**New curated whitelist:** 27 verified white/common Classic-era candidates
are prefilled in the **Looting → Always loot these exact items** field:

- **World-drop bags:** Large Brown/Blue/Green/Red Sack (10 slots), Large
  Knapsack (12), Journeyman's Backpack (14).
- **Cloth:** Wool, Silk, Mageweave, Runecloth and Felcloth.
- **Spider crafting materials:** Spider's Silk, Thick Spider's Silk, Shadow
  Silk and Ironweb Spider Silk.
- **Elemental materials:** Elemental Fire/Earth/Water/Air, Heart of Fire,
  Core of Earth, Globe of Water and Heart of the Wild.
- **Other rare reagents:** Small Flame Sac, Large Venom Sac, Larval Acid and
  Powerful Mojo.

This is a curated **candidate** list based on rare drops and demand from
crafting recipes, **not a live WoW Forever AH-price list**. Some items are
only attractive at particular levels, phases, or server prices. Edit or clear
the whitelist freely. A new **Add recommended white-drop items** button
restores the preset without removing personal additions. Green items such as
Traveler's Backpack, Black Pearl, Righteous Orb, and the four elemental
Essences remain covered by the existing Green+ quality checkbox and are
deliberately not duplicated in the white-drop preset.

**Existing v0.36.0 installations:** The update merges the curated entries
with any existing names/IDs **once**, preserving personal additions. It records
the migration so a later manually cleared whitelist will **remain empty**.
The filter's enabled/disabled flag and existing quality, money, quest,
combat and corpse-interaction rules are unchanged. If the filter is already
enabled, this new whitelist differs from the loaded addon: farming must pause
until the new rules are applied and WoW is reloaded.

**Install:** Pause PriestBot, update from `PriestBot-v0.36.1-curated-whites.zip`,
open Looting and review/edit the new list. Click **Apply selected loot rules
to WoW addon** and type `/reload` in game with native WoW Auto Loot disabled.
For the first validation, check one named white reagent and one unwanted white
corpse with F9 available. You can roll back to the saved v0.36.0 ZIP and
reapply its addon policy if necessary.

---

# PriestBot v0.36.0 — Exact Item Whitelist

**New opt-in whitelist:** The Looting tab now has a multi-line **Always loot
these exact items** field. Enter one English item name (`Felcloth`,
`Traveler's Backpack`) or numeric item ID (`item:12345` or `12345`) per line.
Names match case-insensitively and IDs match the WoW item hyperlink. Whitelisted
items are picked up **even if their gray/white quality box is unchecked**.
The green-and-higher default, always-money setting, marked quest-item setting,
and all existing combat and loot-corpse state-machine logic are unchanged.
The whitelist starts **empty** and is active only with quality-based filtering.

**Upgrade from v0.35.2:** Pause PriestBot; choose **Setup & Tools → Update from
ZIP...** and select the new v0.36.0 archive. In **Looting**, keep your existing
quality selections, type any exact item names or IDs, and click **Apply selected
loot rules to WoW addon**. Keep WoW's built-in Auto Loot **OFF**. Then enter
`/reload` in WoW. This installs the matching PriestBridge update. Reapply and
reload **whenever editing or clearing the whitelist**; the filter deliberately
pauses if WoW is running old rules. If you have only updated the desktop and not
applied the addon update, the absence of the new whitelist signature pauses
farming. The v0.35.2 ZIP remains a fallback; rolling back also requires
reapplying its matching addon policy and `/reload`.

**Safety and limits:** Exact names must match the English loot-window text;
item IDs are more stable but require readable `GetLootSlotLink()` data. With an
ID whitelist, unreadable links stop selective looting rather than risk skipping
an ID-only match. Up to 100 valid entries. Four new display-only optical tiles
verify a 16-bit fingerprint of the installed whitelist and require the current
addon; they do not change any existing spell or loot telemetry pixels. No
price-based or category matching yet. First live validation on WoW Forever is
still required—test on one white whitelisted drop and one ordinary white drop
with F9 available.

---

# PriestBot v0.35.2 — Selective Looting Safety Hotfix

**v0.35.2 hotfix:** Loot-filter configuration mismatches and blocked loot
windows now pause with no game inputs while waiting for a corrected live addon
policy. The recovery coordinator no longer repeatedly sends `clear_target`.
The existing successful selective-loot behavior and all combat logic remain
unchanged. Install with **Update from ZIP**; the addon Lua code is unchanged
apart from its display version label, so `/reload` is only needed if you have
not already applied your desired loot policy to PriestBridge.

**v0.35.1 hotfix:** PriestBridge now initializes its nameplate vision code in
an isolated Lua function scope, avoiding WoW Lua 5.1's 200-active-local limit.
This fixes the startup error at PriestBridge.lua:1596 seen in v0.35.0. No
looting policy, keybind, or combat logic changed. Install with **Update from
ZIP** and type `/reload` in WoW. The old v0.35.0 archive is superseded.

**New opt-in Looting tab:** Six independent quality checkboxes (Gray, White,
Green, Blue, Purple, Orange), plus **Always collect money** and **Always
collect marked quest items**. Default selection is **Green and higher**; the
quality filter itself starts **OFF**, so existing v0.34 farming and looting
continue without behavioral changes.

When enabled, the *PriestBridge addon* checks `GetLootSlotInfo()` on opening
a corpse and collects matching slots with `LootSlot()` one at a time. It closes
the window after all chosen items clear, leaving unwanted items on the corpse.
This also filters manually opened loot windows. A quality that the client
cannot read is **not** treated as low-value; the filter halts instead of
silently skipping it. A full bag / unresolved chosen slot keeps the loot
window open and stops autonomous farming for inspection.

**Install, enable, and verify:**

1. Stop PriestBot. Use **Update from ZIP...** and choose
   `PriestBot-v0.35.0-selective-quality-looting.zip` without extracting.
   It retains your existing `config.json`, keys, backups, and v0.34 behavior.
2. In WoW, **turn OFF the built-in Auto Loot** setting. With the selective
   addon enabled, do **not** use Shift's normal Auto Loot override to bypass
   the filter. Do not enable a second selective looter such as XLoot at the
   same time (conflicting rules).
3. Open PriestBot's **Looting** tab, check **Enable quality-based filtering**,
   select your desired colors (Green+ default), and press **Apply selected
   loot rules to WoW addon**. Complete the addon installation (UAC if asked),
   then type **`/reload`** in WoW. Changing checkboxes *only saves a local
   profile* until you explicitly apply and reload.
4. The existing **Farm → Auto-loot in-range corpses** checkbox controls
   whether the bot uses `-` (Target Last Target) then `0` (Interact) after a
   kill. Enable it for autonomous corpse interaction; keep it off if you
   intend to click corpses manually and use only the addon quality filter.
5. Dry-run first, then under supervision test a gray-only corpse (should
   leave items), a green-containing corpse (should collect the green), and
   a bag-full situation (should **stop**, not abandon chosen loot). Keep F9
   ready. Coin/quest exceptions may still be collected from gray-only corpses.

**Safety:** When filtering is enabled in PriestBot, it verifies the *live
addon* status and its selected qualities/options before any farming action.
If the addon was not reloaded, native Auto Loot remains ON, rules mismatch,
or a selected item cannot clear, farming **stops**. The game addon quality
filter never changes rotation, healing, steering, or target selection.
When disabled, the previous native-Auto-Loot behavior is unchanged; turn
WoW's Auto Loot back ON if you return to unfiltered v0.34-style looting.

**Known limits:** First live WoW Forever validation is required: the item
quality, event timing, and `LootSlot()` callbacks are derived from the WoW
API and existing XLoot approach but have not been exercised on your game
client. Missing or inaccessible loot information fails closed. Only the
original two addon files ship in the ZIP for compatibility with your old
updater; the installer updates one explicitly marked user-policy block in
PriestBridge.lua and backs up the previous addon before replacement.

---

# PriestBot v0.34.0 — Autonomous In-Range Looting (Release 3A)

**What changed:** Optional keyboard-only corpse looting, using the manually
verified WoW Forever bindings: **Target Last Target = main hyphen (`-`)** and
**Interact With Target = `0`**. On an engaged target disappearing, PriestBot
pauses target search, retargets the last target, and **requires the addon to
confirm that it is DEAD** before pressing Interact. The existing WoW Auto Loot
setting takes the items. It then resumes normal farming.

New PriestBridge telemetry uses three persistent optical counters for
`LOOT_OPENED`/`LOOT_READY`, `LOOT_SLOT_CLEARED`, and `LOOT_CLOSED`. These can
confirm a loot window that opens and closes too quickly for the original
demonstration recorder's multiplexed semantic events. **Slot cleared** is
native game evidence, not proof of a bag inventory delta.

**Safety:** Disabled until you opt in. The bot never interacts with a living
last target, never walks blindly toward an out-of-range corpse, never begins
looting with confirmed attackers, and never pursues a corpse beyond a short
12-second budget. Two unsuccessful in-range Interact keypresses maximum;
missing/unknown corpse or loot telemetry abandons looting safely. F9 and
foreground checks continue to apply. Healing takes priority.

**Installation and live test:**

1. Stop PriestBot, then use **Update from ZIP...** and select the complete
   `PriestBot-v0.34.0-in-range-autoloot.zip` without extracting it. Allow the
   included **PriestBridge v0.34.0** addon to install, and `/reload` in WoW.
2. Confirm **Auto Loot** is enabled in WoW. In PriestBot's **Spell key
   bindings**, check **Target Last Target = `-`** and **Interact With Target =
   `0`**; migration will preserve any pre-existing conflicting spell binding
   instead of overwriting it, so verify both before enabling the feature.
3. Enable the **Auto-loot in-range corpses** checkbox on the Farm tab. Start
   with **DRY RUN** and verify `WOULD last_target` after the kill. Because
   dry-run does not press the key, it cannot retarget the corpse or produce
   native loot-window events by itself. Then test one nearby melee kill
   under close supervision with F9 ready.
4. Expected live log: `DO last_target` → target exists and dead →
   `DO loot_interact` → `LOOT COMPLETE: opened, slot(s) cleared and closed`.
   A corpse out of range should instead report `LOOT SKIPPED: no window
   opened; corpse may be out of range` and resume searching. No blind walking.

**Limitations:** This release deliberately does not approach distant corpses,
loot multiple corpses from one pull, or infer success from an Interact keypress.
Client-specific addon event delivery and key behavior have not been verified
on the user's live Windows client. The tests simulate the optical telemetry,
state machine, timers, and safety paths; manually verify in-game before relying
on looting. Use only on servers permitting automation.

---

# PriestBot v0.33.10 — Fix Repeated "Target Not in Front" Jiggle

The reported live sequence (`DO mind_blast` → `facing` → 63–153 ms
`Adaptive steering` → `Vision facing probe` → another failed Mind Blast)
never entered the older 180-degree sweep: that sweep required a **missing**
selected nameplate. A visible nameplate can still lie behind the player when
the camera and character body face different directions.

**New behavior after a game-confirmed `facing` error:**

1. Use fresh PriestBridge **player-world facing** to turn the character
   **180° right first**, even if the target's nameplate remains visible.
2. Measure each turn pulse against the next world-facing sample. Complete the
   180-degree arc **before** retrying the offensive spell.
3. If the next spell again fails for facing, resume the same widening sweep:
   right 10°, left 20°, right 30°, left 40°, then larger alternating arcs.
4. Pause the 13s no-damage watchdog **while actually turning**; preserve the
   separate 120s per-target emergency cap. Spell-success telemetry cancels the
   sweep. Missing/stale facing telemetry stops safely rather than blind-spinning.

**Install:** PriestBot → **Update from ZIP...** → select v0.33.10 without
extracting. Restart, `/reload` in WoW if prompted to update PriestBridge.
Validate in **Dry Run**, then a single closely supervised pull with F9 ready.

**Live validation:** Face away from a targeted mob (keeping its nameplate
visible if the camera allows). Make Mind Blast produce a new `facing` event.
Expect `Widening facing-error sweep 1/12: turn_right, 0/180 degrees`, then
additional measured **right** turns until the 180° checkpoint before another
`DO mind_blast`. If the spell still reports `facing`, expect arc **2/12** and
later alternating right/left arcs; no repeating `Vision facing probe` jiggle.
If turns do not change player-facing telemetry, inspect the **Turn left** and
**Turn right** bindings and use `/pb patrolpos` to check the addon readings.

**Testing:** Simulated engine and full offline regression suite; the exact
character rotation and game response still need supervised live validation.

---

# PriestBot v0.33.9 — Explicit Stop Wand → Wait → Shield → Heal → Wand

**Important clarification:** v0.33.8 already performed the full GCD wait
**before** attempting Shield, not afterward. Its `DO stop_wand` reason was
misleadingly worded. v0.33.9 makes the order explicit in each action's
diagnostic wording and adds a regression test of the whole sequence.

With **Stop Wand before Heal** enabled and a working `/stopcasting` macro:

1. `DEFENSE STEP 1/5`: issue **Stop Wand** and stop pending offense/movement.
2. `DEFENSE WAIT STEP 2/5`: hold all input until **at least 1.5s + margin**
   has elapsed after Stop Wand, and longer if game GCD telemetry says active.
3. `DEFENSE STEP 3/5`: attempt **Power Word: Shield** when eligible.
4. `DEFENSE STEP 4/5`: wait for Shield's own GCD, then attempt **Heal**.
5. `DEFENSE STEP 5/5`: after Heal completion and spell/GCD readiness, **resume
   Wand** against the existing selected target.

If Shield is already visibly active, the recent successful Shield is within
the 15-second Weakened Soul lockout, or Shield is disabled/unaffordable, the
existing safe Heal fallback applies. A Shield **keypress** is not proof its
absorb landed: use the addon cast/aura events for validation. No cast cooldown
or input timing was shortened in this release.

**Validation:** During a supervised low-HP pull watch the full sequence,
confirm Shield does not appear before `DEFENSE WAIT` expires, and confirm
Wand restarts once Heal finishes. Leave the F9 emergency stop available.

---

# PriestBot v0.33.8 — Behind-First Sweep + Jump Recovery + Faster Camera Survey

**Offline-tested, not live-tested in WoW Forever.** In PriestBot choose **Update
from ZIP**, select the v0.33.8 ZIP **without extracting it**, restart the app,
then type `/reload` in WoW. Start with **Dry Run**, then supervise live tests
on flat terrain. Keep F9 available as an emergency stop.

## What's changed

- **Selected target behind you:** After an out-of-view grace period, try a
  **measured 180-degree right turn first**. If still not visible, search in
  alternating, increasingly broad right/left arcs: right 10°, left 20°,
  right 30°, left 40°, etc., covering a full 360-degree field. Each turn is
  issued in short pulses and checked against fresh PriestBridge world-facing
  telemetry; reacquiring the selected nameplate cancels the search immediately.
- **Attacker recovery:** After four unsuccessful Tab probes (or repeated
  unchanged targeting), the same behind-first, widening **in-place** sweep
  looks for an attacker. At each measured arc checkpoint, the bot presses Tab
  and checks whether the new target is actually attacking. It never starts
  damaging an unverified mob merely because Tab selected it. The default
  bounded recovery window is now **85s** (old installed default migrated from
  35s), then it safely stops if no attacker can be verified.
- **Stalled walk toward a selected mob:** While continuously moving forward
  with a centered, verified nameplate and a confirmed out-of-range spell,
  fresh world-position samples detect ~1.8s with no measured progress. The
  bot releases W/both mouse buttons, then tries **up to six short W+Jump
  hops**, verifying position after each. On progress it resumes its normal
  range-guided approach; after six ineffective jumps it stops. Unreadable
  position, lost vision, changed targets, low health and an in-range spell
  still interrupt or block movement. This is obstacle recovery, **not** pathfinding.
- **Camera-only empty-mob survey:** The no-target sequence now uses a short
  **camera pan → Tab → camera pan → Tab** cadence. Pan/Tab settle times default
  to 0.20s/0.24s (in addition to physical input duration and scan time),
  rather than the generic 1.7s action delay. Only this camera-only survey
  receives the fast cadence; combat spell/GCD timing is unchanged. The full
  12-sector survey, respawn retry and patrol rescan remain enabled as before.

## Validate these current and previously released changes

1. **v0.33.8: target behind you.** Select an out-of-range mob directly behind
   your character. Watch `Widening selected-target sweep 1/12` begin with
   `turn_right` and an approximately 180° turn, then smaller alternating arcs
   if the selected nameplate is still absent. It must never walk blindly and
   should switch to adaptive centering once the target becomes visible.
2. **v0.33.8: blocked approach.** On safe, flat ground, approach an out-of-range
   target while blocked by a small step/obstacle. After position fails to
   advance, expect `Released ...: approach stalled`, then at most six
   `DO approach_jump` actions. Verify jumping stops as soon as forward progress
   or valid spell range returns. Test with unreliable `/pb patrolpos` telemetry:
   it must release movement, **not** jump blindly.
3. **v0.33.8: camera-only no-target search.** In an empty area with sector
   search on, confirm the log alternates `DO camera_pan_right` →
   `DO next_target` rapidly. The character should stay still until a target
   is selected. The survey should resume after its 12/12 scan and configured
   respawn wait, or hand control back to an enabled patrol.
4. **v0.33.7/8: attacker-first targeting.** While one enemy is actually
   attacking, Tab onto an unrelated mob. Confirm **no offensive pull** on the
   unrelated mob. After four failed Tab probes, look for the new 180-first
   `AGGRO RECOVER` sweep and checkpoint Tabs. If threat/selection cannot be
   verified, expect a visible bounded stop, not a silent hang.
5. **v0.33.7: estimated Shield vs. Weakened Soul.** With Shield visibly
   consumed and an earlier successful Shield **over 15 seconds** ago, a
   low-HP Heal trigger should attempt `DO shield` before `DO heal` even if
   telemetry says the old Shield aura is only `estimated`. Within 15s of a
   confirmed Shield cast, expect a logged likely-Weakened-Soul explanation.
   Direct `shield_aura=present` remains authoritative.
6. **v0.33.6/4: Shield → Heal → Wand.** With the `Stop Wand before Heal`
   checkbox **enabled** and Shift+6 bound to a working `/stopcasting` macro,
   test `DO stop_wand` → a full `DEFENSE WAIT` (GCD) → `DO shield` → `DO heal`.
   Confirm Wand resumes after actual Heal completion. In-game spell events
   are needed: `DO` means a key was sent, not that the spell landed.
7. **v0.33.4/2: opener and Pain.** Check `Mind Blast` → `Shadow Word: Pain`
   if absent and target HP **above 40%** → Wand after GCD. Below 40%, Pain
   should be skipped. After any Heal, Wand should restart, without unnecessary
   repeated Shoot presses.
8. **v0.33.6/5/2: walked two-point patrol.** Record Start and End, then watch
   Start → End → Start indefinitely. Deliberately walk a safe distance off the
   course: the bot should return to its last reached waypoint before resuming
   and may make up to six W+Jump hops if blocked. During quiet patrol it
   should repeat a full mob survey at its configured interval, without losing
   the recorded path. The return leg is **not terrain-aware pathfinding**.
9. **v0.33.5: fine alignment.** On a slightly off-center selected target,
   check that repeated left/right center crossings yield shorter adaptive
   motor pulses (as small as 25ms), instead of indefinite overshoot.

**Tests:** 937 passed, 4 skipped before version metadata bump; final full
suite is rerun when packaging. All tests simulate telemetry and inputs; the
actual WoW client, camera response and obstacle geometry remain unverified.

---

# PriestBot v0.33.7 — Attacker Recovery + Estimated Shield Safety

**Offline-tested, not live-tested in WoW Forever.** Install using **Update
from ZIP** (do not extract), restart PriestBot, and type `/reload` in WoW.
Keep F9 available and supervise the first combat and target-selection runs.

## Attacker-first targeting no longer pauses indefinitely

- When Tab does not change the selected mob after two seconds, the bot now
  clears that unverified selection and tries Tab again. It still refuses to
  cast offense at a mob it cannot verify is attacking the player.
- After four unverified Tab probes, the bot retries after a short cooldown.
  With foreground movement enabled and fresh PriestBridge facing telemetry,
  it may rotate the character **in place** to inspect up to twelve additional
  sectors. It does not walk or pull a different enemy blindly, and stops
  turning if fresh telemetry does not show a real heading change.
- If an attacking mob remains unidentifiable for 35 seconds, PriestBot stops
  with an explicit `AGGRO STOPPED` reason instead of silently hanging or
  attacking an unverified mob. This is a bound, **not** guaranteed automatic
  identification of an off-screen or unselectable attacker.
- New tuning: `aggro_search_timeout_s` and `aggro_retry_pause_s` in config.

## Emergency Shield before Heal

- An **estimated** Shield aura is no longer considered proof that its absorb
  survives. If HP is below the Heal threshold and the 15-second Weakened Soul
  lockout has elapsed, PriestBot may try a fresh Shield even when PriestBridge
  still reports the earlier cast as `estimated`.
- If Shield was successfully cast within the last 15 seconds, the emergency
  branch proceeds to Heal and explains the likely Weakened Soul restriction;
  it does not waste time spamming a locked-out Shield.
- Outside low-health emergencies, the conservative successful-cast duration
  estimate still suppresses unnecessary Shield refreshing when direct aura
  reads are restricted. The existing hard wand-stop/full-GCD wait remains.

## Verification checklist

1. While one mob is attacking you, Tab onto another. Watch for
   `AGGRO RECOVER` / `AGGRO RETRY`, and ensure there is no fresh offensive
   cast against an unverified target. If the attacker cannot be identified,
   expect a bounded stop, not guaranteed reacquisition.
2. While Shield is no longer visibly protecting you, test a low-HP Heal
   trigger more than 15 seconds after the prior successful Shield. Verify
   `DO shield` before `DO heal`. Within the 15-second lockout, expect
   immediate Heal with an explicit lockout explanation.
3. Verify the existing `DO stop_wand` -> full `DEFENSE WAIT` -> Shield/Heal
   handoff, and confirm Wand resumes once healed. Generic `failed` addon
   events still cannot reveal the exact spell failure cause.

**Tests:** 930 passed, 4 skipped (Python simulation tests, not a live game
test). Existing 360-degree selected-target sweep, 12-sector repeat search,
two-point patrol and NPC-style waypoint recovery are unchanged.

---

# PriestBot v0.33.6 — Continuous Patrol/Search + 360° Facing + Shield Handoff

**Offline-tested, not live-tested in WoW Forever.** Install using **Update
from ZIP** (do not extract), restart PriestBot, and type `/reload` in WoW.
Keep F9 available and supervise the first runs on flat, safe terrain.

## Continuous search and patrol behavior

- Added `priestbot/behavior.py`, a small deterministic coordinator for
  `SEARCH`, `SURVEY`, `PATROL`, `RETURN`, `COMBAT`, `REST`, and `PAUSED`.
  All changes appear in the activity log as `STATE previous -> current`.
- After twelve empty survey sectors, a valid enabled patrol resumes its
  recorded Start/End route. While traveling, existing Tab probes continue
  after bounded movement steps, and a **new full sector survey is scheduled
  every 75 seconds** (configurable in `config.json`).
- When no patrol is enabled, an empty sweep still waits the configured 20s
  respawn cooldown before restarting Tab searches; it never hangs at 12/12.
  If patrol navigation is unreadable or permanently blocked, movement stops
  but **stationary target searches restart after a short cooldown**. No
  blind pathfinding or unsafe patrol reset is introduced.
- The existing combat rotation is still authoritative: acquiring a selected
  target interrupts patrol; the last reached ping-pong waypoint survives
  combat. **Automatic looting is not in this release** (planned separately).

## Widening search for a selected target behind you

- When a selected living mob has a range/facing problem but its highlighted
  nameplate remains off-screen beyond the vision grace period, PriestBot now
  turns in place through expanding, alternating right/left arcs. The arcs
  cover 360 degrees around the initial heading, including behind the player.
- The sweep measures actual character-facing changes from PriestBridge
  position telemetry. It cannot walk blindly; it pauses/skips if position
  data are unreadable or frozen. The complete search is limited to 30 pulses
  and 40 seconds; when the nameplate reappears, normal fine alignment resumes.
- This is separate from the 12-sector camera survey used **without** a
  selected target, and it does not modify the 25ms overshoot damping.

## Shield -> Heal: stop wand, then wait a full GCD

- When HP reaches the Heal threshold, pending offense/approach is cancelled.
  With **Stop Wand before Heal** enabled and its in-game `/stopcasting` macro
  correctly bound, active wanding is interrupted before defensive spells.
- After issuing that macro, the bot now blocks all offensive input and waits
  **at least one complete 1.5s GCD plus a 150ms margin**, starting from the
  stop action, and continues waiting if the game still reports an active GCD.
  Only then will it try Shield, followed by Heal under the existing
  success/aura/retry rules. This is more conservative than trusting the
  initial wand activation's old cooldown estimate.
- **Important:** Stop Wand before Heal remains opt-in because the default
  Shift+6 binding requires a user-created `/stopcasting` macro. The program
  logs a `WAND WARNING` at startup when playing a wand rotation with this
  checkbox off. Without the bound macro, it cannot guarantee a hard stop.

## Live verification checklist

1. Confirm a recorded Start/End patrol is enabled. Watch `STATE SURVEY ->
   PATROL`, `PATROL` Tab probes, and a later `STATE PATROL -> SURVEY` rescan.
2. With a selected out-of-range target behind you, watch `Widening
   selected-target sweep 1/5...5/5` and verify it stops turning as soon as
   the selected marker is seen. No blind W movement should occur.
3. Confirm **Stop Wand before Heal** is enabled, Shift+6 activates a working
   `/stopcasting` macro, and **Use Shield** is on. At low HP, verify the
   sequence `DO stop_wand` -> `DEFENSE WAIT` -> `DO shield` -> `DO heal`.
   Combat logs still require in-game validation; an issued macro does not
   prove a game event succeeded.

---

# PriestBot v0.33.5 — Fine Steering + NPC-Style Patrol Recovery

**Offline-tested, not live-tested in WoW Forever.** Update through **Update
from ZIP** (do not extract), then `/reload` in WoW. Supervise navigation on
flat open ground and keep the F9 emergency stop available.

## Smoother right–left–right target alignment

- The selected-nameplate steering loop now remembers successive crossings of
  the screen center. On each right/left overshoot, its next pulse receives
  additional damping (rather than only damping the latest crossing).
- A measured fast turn updates the response-speed estimate; previously fast
  overshoots above the old calibration ceiling were ignored.
- Ordinary initial turns and walking still have a **50ms minimum**; after
  overshooting, the steering motor can make **25ms** fine corrections. This
  applies only to selected-target vision steering, not to patrol or W steps.
- Movement-key holds now disable PyDirectInput's extra **100ms automatic
  post-key pause**, so the requested 25ms correction is actually short on
  Windows. The motor still checks window focus, F9 and key release.
- Crossing history resets when the target is centered, the marker is lost, or
  a new mob is selected. The existing no-progress and turn-count stops remain.

## NPC-style two-point patrol leash

- On the automatically recorded **Start → End → Start** trail, PriestBot now
  remembers which waypoint it last reached, including while fighting a mob.
  If pulled more than **3.5 yards off the current trail leg**, it turns and
  walks **back to that last reached waypoint**, then resumes toward the
  original next point. It does **not** jump to a nearest future waypoint.
- There is **no arbitrary maximum distance** for returning to that last point
  while readable, fresh coordinates, map and character heading remain valid.
  Returns use short checked turns/W holds, not a long blind key hold.
- If three consecutive walking attempts make negligible progress, the bot
  makes a burst of **three short W+Jump hops** (Space by default). At most
  **six hops** are allowed per waypoint/recovery episode; if the obstruction
  persists, patrol pauses. Jump uses the user-configured **Demo Jump** key
  and the normal Forward key; both keys are released on interruption.
- Returning from far away is a **direct heading toward the recorded last
  waypoint**, not obstacle-aware pathfinding. Jumping cannot resolve cliffs,
  ravines, walls or dangerous terrain. If first starting the worker far from
  all recorded waypoints, no last reached point is known and it still pauses.
  Legacy manually closed patrol loops keep their previous stop/reset behavior.

**Supervised test:** select an out-of-range mob slightly left/right of center;
watch for `Adaptive steering ... overshoots=1`, `overshoots=2`, and smaller
millisecond durations. For patrol, start on your recorded trail, walk the bot
into a harmless off-trail position, and watch for `PATROL RECOVERY` and
`PATROL RECOVERED`. Only test obstacle jumps in a safe flat area.

All v0.33.4 Mind Blast → Pain → Wand and Shield → Heal → Wand protections are
retained; this release makes no changes to the spell rotation.

---

# PriestBot v0.33.4 — Mind Blast / Shield / Heal / Wand Recovery

**v0.33.3 regression hotfix.** Not tested in the actual WoW Forever client.
Upgrade using **Update from ZIP** without extracting, then type `/reload` in
game. Keep F9 available; begin with DRY RUN and a supervised, safe pull.

## Corrected combat flow

- **Mind Blast → Shadow Word: Pain → Wand:** issuing an opener commits the
  currently selected target for that pull. Merely entering combat no longer
  makes PriestBot abandon that target. If selected-target threat is restricted,
  the bot may continue fighting the *same* already-engaged mob, but never
  grant that exception to a new Tab target. Pain is still omitted below the
  configured 40% target-HP threshold.
- **Attacker-first when evidence supports it:** one visible mob explicitly
  attacking you while your selected mob is explicitly *not* attacking, or two
  or more visible attackers, still triggers defensive target priority. The
  bounded Tab search from v0.33.3 remains. Threat count and selected-target
  status are not guaranteed on every client; `unknown` is not proof that a
  different mob is attacking. This is not perfect multi-mob identification.
- **Shield → Heal → Wand:** the normal GCD-protected Shield-before-Heal decision
  is unchanged when **Use Shield** is enabled. Once Heal completes and HP is
  above the Heal threshold, the bot can resume Pain (if missing and eligible)
  or wand. An independently observed Heal start/end can now release the old
  6.5-second fallback *after a minimum plausible cast duration*, even if the
  spell-success event was lost. An early/interrupted cast does not count as a
  successful Heal; low HP continues to prioritize defense.
- **Visible warnings:** the activity log now reports an attacker-search pause
  (instead of going silent after Mind Blast) and warns on startup when
  **Use Shield** is OFF while **Use Heal** is ON. A disabled checkbox remains
  disabled by design; this update does not override your saved settings.

## Quick live check

1. Check **Use Shield**, the Power Word: Shield keybind/self-cast macro, and
   **Stop Wand before Heal** if you have a working `/stopcasting` binding.
2. On a harmless test target, confirm `DO mind_blast` → `DO pain` (if target
   >= 40% HP and aura missing) → `DO wand` after the spell GCD.
3. With HP below the configured Heal threshold, check for `DO shield` before
   `DO heal`, assuming Shield is enabled, absent and eligible (including mana
   and Weakened Soul restrictions). Inspect `DO heal`'s **Shield skipped:**
   explanation if it does not attempt protection.
4. After healing above that threshold, look for a new `DO wand` (or Pain
   first when eligible), not a prolonged unexplained pause. If a specific mob
   is targeting you, `/pb attacker` displays the available read-only signals.

The two-point recorded ping-pong patrol is unchanged. This fixes the combat
regressions; **automatic off-trail recovery** and the alternating left/right
target-facing sweep are not included.

---

# PriestBot v0.33.3 — Strict Attacker-First Targeting

**Offline-tested only; not yet validated in a live WoW Forever client.**
Upgrade through **Update from ZIP**, then `/reload` in WoW so the new
PriestBridge diagnostics load. Keep the **F9 emergency stop** available.

## What changed

- **No offensive casts or attack movement on a target not verified as attacking
  you during known combat.** A selected mob confirmed to be attacking you
  resumes the normal combat rotation. An unengaged target cannot receive Mind
  Blast, Shadow Word: Pain, wand, Smite, or a new approach just because Tab
  selected it while another mob is attacking you.
- **One Tab probe at a time:** a Tab must produce a new target generation before
  another is sent. If Tab leaves the same target selected for two seconds, the
  engine pauses attack input rather than repeatedly pressing Tab. It checks at
  most four confirmed target changes per attacker-search episode. If none
  proves to be attacking, it pauses for manual selection. If threat telemetry
  becomes unknown, offensive input is blocked; no guessing.
- **Stall timeout no longer treats an intentional attacker search as a stalled
  damage rotation.** Defensive Shield-before-Heal and Heal keep their existing
  priority at low health, even if an attacker hasn't been identified.
- New in-game command: **`/pb attacker`**, showing the selected target's
  attacker status, whether it targets the player, the player's threat state,
  and the count of *visible* mobs attacking. `unknown` means the client would
  not provide a readable value, and it must not be interpreted as safe.

## Installation and supervised validation

1. In PriestBot, choose **Update from ZIP** and select the v0.33.3 release
   **without extracting it**. The updater preserves installed configuration,
   keys, and learning sessions.
2. Type `/reload` in WoW, then `/pb attacker` while targeting a harmless mob
   and again while that mob actually attacks you. Record the four diagnostic
   fields. Threat/target-of-target may be unavailable on your specific client.
3. Run **DRY RUN** and then a supervised test in a safe area. Watch for
   `AGGRO PAUSED`, `AGGRO: waiting`, and `Known combat: searching` messages.
   If an attacker is behind the camera or cannot be reached by Tab, select it
   manually before the bot can continue attacking.

This is a defensive target filter, **not** a guaranteed way to find a hostile
mob outside the nameplate/Tab range. The existing F10→F11 auto-recorded
two-point patrol, 40% Shadow Word: Pain cutoff, and wand-GCD Shield/Heal
sequence are unchanged. The alternating left/right facing scan is still
not included.

---

# PriestBot v0.33.2 — Two-Point Recorded Patrol + Combat Safety

**Not yet tested in the actual WoW Forever client.** Supervise live input and
keep F9 available. This release upgrades v0.33.1 without deleting local data.

## Record Start → End, then patrol back and forth

1. Update using the desktop app's **Update from ZIP** (do not extract ZIP),
   then `/reload` in WoW. Check that `/pb patrolpos` displays X/Y, map and facing.
2. Pause PriestBot. In **Setup & Tools**, leave patrol disabled. Stand at the
   start and press **F10** once: this marks **Start** and starts recording.
3. Walk naturally to the endpoint while facing along your path. Intermediate
   coordinates are captured automatically; **you do not click waypoints**.
   Include a gentle bend rather than a perfectly straight line so the
   relative world-axis/character-heading calibration can be verified.
4. At the endpoint, press **F11** to mark **End** and save. The route must stay
   on one map with readable, continuous coordinates. If the recorder rejects
   a gap, bad calibration, or lost telemetry, choose Start again and re-walk.
5. Enable Experimental movement, selected-nameplate vision, foreground addon
   telemetry, and patrol. Patrol is still OFF by default. Start in **DRY RUN**.
   When safe, test supervised live movement on flat, obstacle-free ground.
6. After an unsuccessful target scan, the bot follows the recorded trail
   **Start → End → Start → End** indefinitely while it remains running.
   Combat interrupts patrol. It may resume only near a recorded sample.

There is **no 25-yard maximum radius** for the new two-point trail. Frequent
position checks, short movements, maximum 5-yard recording gaps, corridor
deviation and no-progress stops remain. Extremely long recordings have a
30,000-sample storage cap. Map changes, teleports, and blocked paths are not
supported. This is **trail replay, not obstacle avoidance**.

## Combat priorities updated

- When an existing mob is attacking you, an unengaged Tab target is skipped;
  PriestBot uses a new opt-in-safe PriestBridge selected-target threat flag
  to search up to eight Tab candidates for a confirmed attacker. If evidence
  is unavailable or no attacker is found, it stops instead of pulling blindly.
- Missing Shadow Word: Pain is attempted at **40% target HP or above** (previous
  default: strictly above 55%). A present/estimated debuff is not recast.
  Installed configs with the old 55% default migrate to 40%; custom thresholds
  are retained.
- Wand startup now reserves a 1.5-second estimated GCD even when the optional
  live GCD flag reports ready. Low-health Shield no longer falls through to
  Heal merely because the stop-wand settle time has not expired.
- PriestBridge now distinguishes a visible **spell not ready/cooldown** error
  from an anonymous generic failure. A rejected Shield waits for another GCD
  window before its one bounded retry. Unconfirmed casts are not counted as
  successful protection, and low-HP emergency fallback remains finite.

The earlier alternating left/right target-facing sweep is **not** included in
this release; it remains a separate future improvement.

---

# PriestBot v0.33.1 — Recorded Patrol + Verified Shield-before-Heal

This update includes all v0.32.0 features, plus a manually walked, position-validated
patrol loop. **NOT live-tested on WoW Forever.** Do not use unsupervised.

## Recording the route

1. Update from ZIP and `/reload` WoW. Confirm `/pb patrolpos` reports a readable
   player X, Y, map and facing. If it says UNKNOWN, patrol is unavailable.
2. In **Setup & Tools**, leave Patrol OFF. Pause the worker, go to an outdoor,
   flat and obstacle-free farming area, and walk to your route's first waypoint.
3. Press **F10** while standing there, and again after walking forward to each
   subsequent waypoint. Record at least 3 different points; space them 2–14 yards
   apart, all within 24.5 yards of the first. Avoid strafing and backwards walking.
4. Complete the same loop *manually*, returning within 2 yards of the first
   waypoint, then press **F11**. The addon-derived heading and your actual
   movements must agree closely enough to calibrate direction. If rejected,
   adjust the route and try again; no blind calibration is permitted.
5. Enable Experimental approach, selected-nameplate vision, camera/sector search,
   **Skip mobs tagged by others**, and **Patrol**. Patrol remains OFF by default;
   the full loop saves in `config.json`, preserved by the updater.
6. Start DRY RUN before any supervised live input. F9 emergency stop.

## Control and safety

- PriestBridge emits checksummed world X/Y coordinates in yards, map instance ID,
  character facing and a refresh counter. Only a readable, current signal enables
  patrol. Old addons, combat-restricted/instance coordinates and unknown maps
  prevent patrol movement. The new status row is y108 (normal) or y52 (compact).
- Patrol begins **after an unsuccessful camera/Tab sweep**, not immediately upon
  leaving combat. Every 0.05–0.33-second walking/turning pulse is followed by
  another Tab acquisition check. A selected enemy must be alive AND definitely
  not tagged by another player before the usual vision/range approach begins.
- A hard 25-yard starting-point radius applies. Route points are limited to 24.5
  yards, and movement is limited to shorter projected steps. Patrol stops moving
  when readings stop changing, the map changes, a waypoint cannot be reached,
  the character drifts too far from the recorded loop, or the movement makes
  insufficient progress. The bot remains awake for health/target checks.
- Patrol uses **recorded** waypoints, never generates shortcuts or new terrain
  paths. It is not obstacle-aware and does not guarantee no falls, pulls or deaths.
  Do not use around cliffs, water, hostile clusters or other players.
- All combat, Shield→Heal/GCD logic, Well Fed maintenance, camera search,
  target vision, learning/demo recordings, and F9 are retained.

## Shield before every low-HP Heal — verified and GCD-aware (v0.33.1)

When HP is below the configured Heal threshold, the engine attempts Power Word:
Shield **before** Heal if **Use Shield** is enabled, there is no active or
estimated Shield, the recent-confirmed Shield/Weakened Soul lockout has elapsed,
and enough mana is reserved. The engine stops wanding first when the user-bound stop-wand macro is enabled,
then checks the readable game GCD (or conservative 1.5s fallback), and attempts
Shield regardless of attacker count. An attempted Shield keypress is not proof
of protection. If the addon cannot confirm the aura or a successful Shield cast,
PriestBot makes at most ONE more GCD-safe Shield attempt while HP remains above
30%. Then it proceeds to Heal rather than looping indefinitely or waiting to die.
At 30% HP or below, it prioritizes Heal instead of risking the second attempt.
Existing Shield, a recent successfully cast Shield / Weakened Soul lockout,
disabled Shield, or insufficient mana are direct-Heal fallbacks.
An unconfirmed proactive Shield keypress no longer blocks emergency Shield
for the old 19-second refresh interval.

Every low-HP **DO heal** action now includes its Shield decision: disabled, aura
reported present/estimated, recent confirmed cast/likely Weakened Soul, recent
keypress, prior unconfirmed attempt, or insufficient mana reserve. A generic
`Addon spell signal: failed` still does **not** identify which spell the server
rejected. A successful Power Word: Shield keypress is not guaranteed until a
corresponding cast success is confirmed.

For the reported 43% HP, 99% mana failure: check **Use Shield** in Farm settings,
check the Shield key, and inspect the next `DO heal` reason. If the addon reports Shield active or a recent successfully cast Shield lockout,
Heal is the correct fallback. **Enable Use Shield in Farm settings**, confirm
its keybind and self-cast macro, and configure/test Stop Wand before Heal to
ensure the wand actually stops. An unverified addon signal cannot guarantee
protection, and the log cannot prove that the wand GCD caused a specific failure.
Shield is not automatically forced on users who disabled it.

## Testing

`python -m pytest -q` (offline simulation only). `texlua` syntax checks. No
live-client verification or guaranteed automation compatibility.

---

# PriestBot v0.32.0 — Wand → Emergency Heal / GCD Sync

This release is cumulative from v0.31.9. Update from ZIP, then `/reload` in WoW: PriestBridge now has additional optional optical signals.

### Combat timing and healing

- PriestBridge checks `C_Spell.GetSpellCooldown(61304).isActive` for the actual WoW global cooldown and displays **active, ready, unknown** (`/pb gcd`). Because cooldown-duration numbers can be secret in combat, only the explicitly readable boolean is used. If unreadable or unsupported, PriestBot uses its previous 1.5-second conservative timer.
- PriestBridge separately displays whether an actual **Heal / Lesser Heal** `UNIT_SPELLCAST_START` occurred. It does not treat a wand channel or an ordinary keypress as proof of a Heal. A failed Heal is eligible for a bounded GCD-safe retry; if the new signal says no Heal started after ~1.25 s, PriestBot releases the long false cast watchdog.
- Healing remains **Shield → GCD → Heal** when Shield is appropriate, with the usual mana checks, lockout rules, healing threshold, and movement release protections.
- **Optional reliable wand interruption**: in the WoW macro interface create a dedicated button:

  ```
  /stopcasting
  /stopattack
  ```

  Bind that action button to the key shown as **Stop wand (/stopcasting macro)** (default `shift+6`, but existing customized bindings may migrate to another unused key). Then check **Stop Wand before Heal (bind /stopcasting)** in the Farm rotation settings. The option defaults OFF to avoid pressing an unknown or potentially harmful key until you verify the macro in-game. With it enabled, PriestBot sends the stop-wand key once when emergency healing interrupts wanding; it does **not** use the `!Shoot` key as a toggle. The game must still actually honor the macro—verify manually with a supervised test.

### Verification

1. Install ZIP with **Update from ZIP**, then `/reload` WoW. Confirm app version `0.32.0`.
2. In WoW use `/pb gcd` when idle (should be `ready`) and immediately after a spell (should briefly be `active`; `unknown` means the old timer will be used).
3. Test the dedicated stop-wand macro *manually* and set the correct key in PriestBot before enabling the new checkbox. Ensure that Heal is a self-cast macro and that a real Heal cast starts.
4. Test under supervision. Look for GCD status in metrics, `DO stop_wand`, `DO shield`, and `DO heal` in that order when Shield is needed. Never assume the player is safe if the spell is rejected or telemetry is unreadable.

All prior camera searching, multi-mob read-only counts, long approach, Well Fed, tag guard, recovery, and offline learning remain in the release. Client behavior is not verified by Python/Lua simulations.

---

# PriestBot v0.31.9 — Camera-facing movement + Heal diagnostics

## What changed

- **RMB + LMB for all verified vision-guided forward approaches**, even when Tab finds an enemy before any camera sweep. This replaces the earlier behavior that used W unless the scan had already panned the camera. Requires foreground mode, experimental movement, selected-nameplate vision, and the existing both-mouse movement setting. Manual/unverified forward actions remain guarded.
- **Heal diagnostics**: after a live Heal keypress, a generic `failed` event produces a prominent log warning with player health/mana and the configured Heal binding. Two failures in a row also sound an alert. The client does not name the failed spell in that event; the warning is correlated but not proof of causation.
- If Renew succeeds immediately after an attempted Heal, a separate keybinding-check warning is logged. This is a clue, not proof of an incorrect Heal binding (a manual Renew could have been cast).
- No changes to the Power Word: Shield-before-Heal priority, GCD, combat watchdog, cursor isolation, Well Fed logic, or addon telemetry. The recorded 01:10:52/55 Heal failures still need in-game diagnosis.

## Install

1. Completely exit all copies of PriestBot, then **Update from ZIP** with this archive.
2. Verify the application title shows **0.31.9**. `/reload` is not required because PriestBridge has not changed.
3. Enable Experimental approach, selected-nameplate vision, continuous range approach, and the existing *Vision approach: both mouse buttons* option. Leave Click-to-Move off during supervised testing.
4. Test an out-of-range target found by **Tab before any camera pan**: the forward motor should release/hold RMB + LMB rather than W, then release in range.
5. For healing, verify the Heal keybinding manually in WoW: a safe explicit self-cast macro is `#showtooltip Lesser Heal` then `/cast [@player] Lesser Heal` (two lines). Check the action-bar binding and monitor actual cast-completion events in a controlled encounter.

## Testing

Run `python -m pytest -q`. Simulated engine/motor and Heal diagnostic tests cover behavior but cannot prove live WoW camera response or the exact reason a real spell failed. Real-client verification is still required.

# PriestBot v0.31.8 — Shield-before-Heal + faster camera survey

## v0.31.8: protective Shield before casted Heal and faster camera survey

- At the user-configured Heal threshold (default **60% HP**, not a hardcoded 50%), PriestBot attempts **Power Word: Shield first** when Shield is enabled, missing, out of its lockout/retry period and sufficient mana is available. After the shared GCD, it attempts Heal/Lesser Heal. This protects the cast from melee pushback when the Shield actually lands.
- If Shield is already up, restricted by Weakened Soul, disabled, unavailable or lacks mana reserve, Heal takes priority immediately. One Shield attempt per low-health episode avoids failed-cast loops.
- This order also applies when approaching, recovering line of sight, and healing between mobs. Existing keybindings, continuous range walk, Well Fed and training data are unchanged.
- **Faster camera-only mob surveying:** each left-mouse drag covers **150 pixels** by default (previously 100), with shorter pre/post-motion delays (40/25 ms instead of 60/50 ms). Old installed `camera_search_pixels=100` defaults migrate to 150; customized non-default distances are preserved. Adjust `camera_search_pixels` in `config.json` if your client rotates too far or too little. The mouse is still released before the cursor is restored; the previous v0.31.7 isolated Win32 cursor binding remains in place.
- Enable **Power Word: Shield** and **Heal** in PriestBot and assign a valid self-cast Shield key. The existing Shield checkbox controls whether this behavior is active. The pre-pull Shield mana reserve setting also gates the defensive attempt (default 50% mana); Heal remains the fallback.

# PriestBot v0.31.7 — isolated Win32 cursor API (PyDirectInput compatibility hotfix)

**Fixes the repeated `ArgumentError('argument 1: TypeError: expected LP_POINT instance instead of pointer to POINT')` on `camera_pan_right` and subsequent `next_target`.** The v0.31.6 attempt to configure `ctypes.windll.user32.GetCursorPos.argtypes` overwrote a globally shared ctypes function wrapper also used by PyDirectInput's failsafe cursor checks. PyDirectInput has a separate `POINT` structure; its next mouse or keyboard call then raised a ctypes type error. Merely using `ctypes.wintypes.POINT` was insufficient.

- v0.31.7 uses **separate `ctypes.WinDLL('user32', use_last_error=True)` wrappers** for `GetCursorPos` and `SetCursorPos`. It never changes the signatures on `ctypes.windll.user32`, leaving PyDirectInput's own `POINT` type intact. Camera pans still save/restore cursor position after mouse-up, and the mouse stays put between search sectors.
- If a Win32 cursor-pointer mismatch somehow recurs *specifically* during `camera_pan_right`, camera-only survey is disabled **for that running session** and target discovery falls back to the already-supported bounded character-turn search, with a clear `CAMERA SURVEY FALLBACK` log. This does not rewrite the saved config. Other native driver failures remain safety critical; PriestBot cannot guarantee gameplay if OS input cannot be sent.
- **No combat/rotation/addon/telemetry logic is changed.** All previous v0.31.6 features, including Well Fed maintenance, are preserved. The `PriestBridge` addon files are unchanged, so `/reload` is not necessary for this Python-only hotfix.
- Tests now include a native ctypes pointer-type collision reproduction; repeated camera pans, alignment, two-button forward input, and fallback-to-character-turn checks. These are simulated input tests, not a live Windows/WoW verification.

**Install:** Completely exit every PriestBot process. Use the existing desktop **Update from ZIP** with `PriestBot-v0.31.7-cursor-api-isolation.zip`, then verify the title reads **PriestBot 0.31.7**. For the first test, enable foreground camera-only surveying and check that it completes several `camera_pan_right` actions without any `LP_POINT` errors. Dry-run first, then supervised live input. If input becomes unavailable, the bot may be unable to prevent damage; do not leave it unattended while validating.

---

# v0.31.6: camera cursor Win32 hotfix + persistent recovery + Well Fed

- Fixes `GetCursorPos` `LP_POINT` type mismatch on Windows.
- Recoverable target/vision/telemetry failures pause/retry rather than terminating the worker. F9 stops immediately; unreleasable input failures still stop for safety.
- Opt-in **Maintain Well Fed** between pulls. Assign a real stat-food action-bar key in **Spell key bindings** (default `shift+5`, not provided by WoW). When PriestBridge reports `Well Fed=absent` and `player_in_combat=no`, with health safe and no selected target, PriestBot presses food once, waits at least 11 seconds without game input, and verifies status; a retry guard prevents item spam.
- `/pb wellfed` prints readable status (unknown if restricted). No food is consumed when the aura is unknown or present. Auto-eating will not function without WoW client providing trustworthy read-only signals.
- Test: pause the bot, `/reload`, `/pb wellfed` outside combat, confirm the key points to Well Fed STAT food (ordinary food might not provide it), enable the checkbox, dry-run first.

# PriestBot v0.31.0 — camera-only mob survey and read-only multi-mob telemetry

Built from v0.30.1; previous rotation, GCD, Heal recovery, adaptive steering,
range-goal approach, recording and watchdog behavior are retained.

## Camera-only sector search (opt-in)

In Setup & Tools, enable **Experimental approach**, **Scan nearby mobs** and
**Camera-only survey** (recommended and enabled by default when scanning is selected).
When Tab finds no target twice, each subsequent search sector sends a short
*left mouse-button horizontal drag* with bounded relative movement, releases
the mouse, then Tabs again. This changes **camera** direction without
issuing character turn keys. Once an enemy is selected, the existing selected-
nameplate CV turns the character and approaches until spell range. A one-time
foreground right-mouse mouselook pulse first aligns the character's heading
to the camera direction (test on your client). **Disable Click-to-Move** before
using this mode: certain Classic clients issue unintended Click-to-Move on
right-button release. Requires
foreground WoW focus, addon telemetry and stationary fleeing-target tracking
OFF. Disable camera-only survey to return to the legacy character-turn sector
sweep. Set `camera_search_pixels` (20–240, default 150) in config.json to
calibrate for your mouse sensitivity; 12 sectors aren't guaranteed 360°.

**Important:** Some WoW clients use player facing rather than camera view for
Tab targeting; a camera pan alone may not expose more targets. Verify it
actually selects side mobs on *your* Forever client in DRY RUN before live
inputs. Camera/body orientation may also differ after free-look; test your
existing vision steering and facing correction after target acquisition.
Camera drags are released on every exception, loss of focus, or F9 signal.

## Multi-mob read-only telemetry (no fear auto-cast)

The updated PriestBridge publishes an optional sidecar alongside the existing
native HP, combat-event, target, aura, and spell-range pixels. Run `/pb mobs`
to print the latest counts, or press **F6** to inspect the app dashboard:

- `visible`: living hostile **nameplate tokens visible now** (not off-screen mobs).
- `engaged`: visible hostiles where `UnitThreatSituation('player', unit)` reports
  any threat status (including 0).
- `attacking`: subset where threat status is 2 or 3 (primary target is player).
- `near8`: subset attacking the player for which `CheckInteractDistance(unit, 2)`
  *approximately* indicates within 8 yards. This function may be restricted.
- `--`/`unknown`: unreadable, restricted, or older addon; **never infer zero**.
- Counts saturate at `15+`. These are not guaranteed complete world counts.

Normal and compact PriestBridge strips now extend to 416 logical pixels.
Keep the full strip visible or disable `/pb signals off` only for debugging;
new sidecar remains optional for older releases. AoE and Psychic Scream remain
**advisory-only/unimplemented**, no automatic fear or multi-mob rotation.
The read-only data is included in recorded observation metadata.

**Install:** Stop worker → Update from ZIP → choose v0.31.0 ZIP → reload WoW
(`/reload`) → `/pb mobs`, F6, DRY RUN. Calibrate camera drag before live use.

## Prior release history

# PriestBot v0.30.1 — progress-aware combat timeout and Heal-aware stall detection

**Fix:** Combat no longer ends at the old 38-second cutoff if a target is still losing HP. The old `target_timeout_s=38.0` installed default automatically migrates to **120 seconds** (explicit alternative custom values stay unchanged). The 120-second ceiling is an **absolute emergency cap**, regardless of recent damage or repeated heals; it is not a target for normal combat.

The **13-second stuck-target check** now measures offensive time without meaningful enemy HP loss, rather than wall-clock time spent healing. A casted Heal pauses that clock until success/failure or the existing bounded `heal_cast_fallback_s` window (default 6.5 seconds), without erasing prior stalled time. Confirmed enemy HP damage resets the no-damage clock; on low-HP mobs a single measurable pixel of HP loss can count as progress. Range-guided approach remains governed by its separate movement timeout. The existing stop-on-low-HP-unknown, no-target, and telemetry safety behavior is unchanged.

**Expected behavior:** At 38.5 seconds with an 8.4% HP target that lost HP 0.7 seconds earlier, keep attacking. An enemy immune/unreachable for approximately 13 seconds of actual attacking is still cleared or stopped according to existing safety rules. At 120 seconds on one target, stop and log the emergency cap even if damage is occurring. The stop message includes engagement age, time since actual HP progress, remaining HP, and active non-damage time.

**Update:** Stop the worker. Use the existing desktop **Update from ZIP** function and select `PriestBot-v0.30.1-combat-watchdog.zip` without extracting it. Settings, bindings, `.venv`, and demonstrations remain untouched. **No WoW `/reload` is required:** PriestBridge is unchanged from v0.30.0. Test in dry-run, then supervise a fight with F9 emergency stop available. These changes are verified by automated Python tests; actual WoW Forever client behavior is not yet verified.

---

# PriestBot v0.30.0 — nearby-mob sector search and camera-tolerant tracking

- **Adaptive steering:** turns use proportional 50–160 ms pulses (rather than a fixed 220 ms), respond to observed nameplate movement, and shrink further after crossing center. This reduces the left-right overshooting in the reported x=.41 → .80 → .40 example. Every movement hold stays within the existing 50 ms Windows input safety minimum.
- **Opt-in surrounding-mob scan**: when ordinary Tab searches repeatedly miss, PriestBot rotates in place in short pulses and tries Tab after each turn. Stops rotating immediately when a living target is confirmed; never rotates during combat, healing, or mana recovery.
- Uses the **Turn right** key, not mouse dragging: the aim is to change character facing, not merely pan a free camera. Approximate sweep coverage is time-based; adjust `search_sweep_turns` (default 12) and `search_sweep_turn_s` after verifying rotation on your client. The number of degrees is not measured or guaranteed to be exactly 360.
- **Camera-tolerant target tracking**: if the selected nameplate disappears while you manually adjust the camera, PriestBot remains stationary and waits for it to reappear, for up to `vision_marker_grace_s` (default 3.5 seconds). It does not press W without a verified marker.
- Scan is disabled by default. A 12-sector sweep with 0.30-second turns totals approximately 3.6 seconds of rotation, not a verified 360°. Spells and target selection cannot be inferred from red bars alone; normal Tab remains the actual selection method.
- Scan is disabled by default. To opt in, enable Experimental approach and Scan nearby mobs in Setup & Tools, select **addon telemetry** and **foreground input**, and verify movement keys.
- Keeps v0.29 GCD-safe casts, Shadow Word: Pain >55%, target-life telemetry, visual steering, spell-range goals and existing stop controls. Test in dry-run first and never run near cliffs/obstacles; no pathfinding is provided.

---

# PriestBot v0.29.0 — Combined v0.26.1 casting safeguards + v0.28.0 vision-guided range approach

This release merges the **exact v0.26.1 cast scheduler and Pain changes** into the **complete v0.28.0 vision-steering and spell-range build**, using v0.26.0 as the three-way merge base. It preserves all pre-existing v0.25.4 self-buffs, target-state telemetry, learning data and install/updater behavior. It does not replace your saved configuration or keybindings.

**The integrated rotation:** The selected nameplate guides approach toward the mob until the first chosen offensive spell is in range. The first spell respects the same centralized global cooldown as all subsequent casts. Pain is only cast/retried above 55% target HP. When the mob is at 55% or below, range guidance chooses the direct damage/wand spell instead. Heal failures no longer force the full long-cast fallback wait. Live spell inputs have configurable 45–180 ms timing variation, rebased to the actual sent time.

**Install:** Stop farming, open PriestBot → **Update from ZIP**, select `PriestBot-v0.29.0-combined.zip` without extraction, and allow the bundled PriestBridge addon to install. In WoW, type `/reload`. Use F6 to verify target flags, target-nameplate marker and spell-range signals; only then trial in dry-run and a short attended live fight. Vision movement requires foreground mode, visible nameplates, Experimental approach + Require selected nameplate vision; F9 stops input.

**Limitations:** Visual steering is not obstacle-aware pathfinding. WoW Forever may restrict some spell-range/nameplate APIs; unknown values stop guided approach instead of causing blind walking. No validation against an actual game client has been performed for this combined build.

---

# PriestBot v0.28.0 — approach until your first spell is in range (experimental)

This release builds directly on **v0.27.0**, retaining the target-nameplate marker, target-exists/dead telemetry, the v0.25.4 healing/buff behavior, and your saved keybindings.

**What changed:** PriestBridge now obtains four real spell-range results using `C_Spell.IsSpellInRange` for **Mind Blast**, **Shadow Word: Pain**, **Smite**, and **Shoot**, where WoW Forever permits readable results. Those signals are rendered into an additional optical row and decoded by Python without reading game memory.

- After Tab, PriestBot chooses the **first offensive spell its current rotation would try**. For example, Mind Blast → Shadow Word: Pain → wand, or Pain → Smite. It checks whether that spell is in range **before sending a cast**.
- If out of range and both experimental walking and selected-target vision are enabled, it first turns toward the actual marked nameplate. Once centered, it walks in **0.45-second increments with a new screenshot/range check between steps**. The former six-step total allowance no longer ends a range-confirmed approach.
- The first time the spell becomes **in range**, PriestBot stops walking and attempts that opener. It does not need to make another failed cast to discover the distance.
- Short increments remain important for directional corrections, focus protection, and ensuring the bot releases W. They do **not** mean a low total travel limit.
- Safety: the opt-in route retains a **default 18-second total approach timeout**, target-change checks, no-blind-W rule, healing priority, missing-marker stop, and F9 panic stop. It cannot see obstacles, drops, water, or enemies behind the camera. If range becomes unknown during a confirmed approach, it stops rather than continuing blindly. If the initial range API is unavailable, the older range-error fallback remains bounded.

### Installation and first test

1. In your existing PriestBot desktop app select **Setup & Tools → Update from ZIP...**, choose this v0.28.0 ZIP without extracting, allow addon installation, and type `/reload` in WoW.
2. With a live enemy selected, enter **`/pb pullrange`**. Expect `Mind Blast=out` or `Mind Blast=in` according to the actual target distance. If your client reports `unknown`, this cannot use reliable range-guided approach for that spell.
3. Enable enemy nameplates, and confirm the teal/pink/amber marker above the selected enemy using **`/pb vision`** and F6. In **Setup & Tools** enable **Experimental approach** and **Require selected nameplate vision**, with stationary target tracking off. Use **foreground input**.
4. First use **DRY RUN** to verify decisions. Then supervise a single flat-terrain pull with F9 available. Do not run this movement mode unattended or near hazards.

**Validation:** Full Python regression suite and local Lua optical mock; **not yet live-tested against WoW Forever**. The WoW API may return nil/secret values on some targets or client patches, and the marker cannot be detected if the target nameplate is behind the camera or absent.

---

# PriestBot v0.27.0 — selected-target vision steering (experimental)

This release is based on the complete **v0.26.0** ZIP, and retains target-existence/death telemetry, v0.25.4 healing pushback, Fortitude/Inner Fire, learning/recording and the existing desktop updater.

**Why:** the older range-error handler sent `W` without knowing where the Tab-selected mob was. A target off to the side did not get any closer, and repeated forward steps were unsafe.

**What changed:**

- PriestBridge uses WoW Forever's `C_NamePlate.GetNamePlateForUnit('target')` (when accessible) to show a small distinctive **teal / pink / amber** marker on the *selected enemy's visible nameplate*. It never turns or targets in Lua and never reads protected unit coordinates.
- A new Python image decoder looks for that unique marker **inside the currently focused WoW client area**. The old generic red-nameplate detector remains advisory-only; its candidates are not allowed to steer.
- On a game-confirmed `range` or `facing` error, PriestBot first locates the selected marker, turns **left or right** toward horizontal center in 0.22-second pulses, then (for range only) walks forward **one** bounded 0.45-second pulse and retries the attack. Turns must demonstrably improve alignment; missing/ambiguous markers, missing target telemetry, or turn/walk limits block movement.
- No blind `W` fallback. The `turn_left` action now has a separate binding (default **Left arrow**), alongside `turn_right` (Right arrow) and `move_forward` (W).
- This experimental path works in **foreground mode only**. Existing background combat (without experimental vision walking) is unchanged. Camera movement after a keypress and target direction are inferred visually, not guaranteed by the WoW client.

### Enabling and checking

1. In WoW, enable enemy nameplates (usually the **V** binding, depending on your key settings). Keep the full game client visible and use foreground input. Target an enemy with Tab and verify that the three small colored squares appear near its nameplate; `/pb vision` reports whether the addon found the plate. `/pb vision on` re-enables the marker if needed.
2. In PriestBot, under **Setup & Tools**, enable both **Experimental walking/turning** and **Require selected nameplate vision**. Turn off **Track fleeing mobs** (stationary mode) while testing vision walking. Confirm **Turn left**, **Turn right**, and **Walk forward** in **Spell key bindings**. Both toggles are off by default for existing installations.
3. Press **F6** while WoW is foreground. Verify that `Selected target vision: x=...` is logged. No match means no steering is permitted; do not turn on live keys until the marker is visible.
4. Start **DRY RUN** in a flat, empty area and watch for `WOULD turn_left`, `WOULD turn_right`, and `WOULD move_forward` decisions following a range/facing error. Only then attempt one supervised live pull with **F9 panic stop** ready.

**Limits:** A selected mob outside nameplate range, behind the camera, hidden by terrain, or restricted by Forever's combat API may not have a detectable marker; the bot stops movement instead of guessing. Horizontal image alignment does not establish distance, path safety, cliffs, collision-free terrain, or whether camera controls match the expected rotation. This is not a pathfinder, obstacle avoider, or general autonomous navigation system. If WoW refuses target-nameplate drawing in combat, no movement should occur.

**Validation:** Offline Python regression suite and a mock Lua UI/nameplate rendering test. **No verified live WoW Forever movement test** yet.
---

# PriestBot v0.26.1 — GCD-safe healing, Pain threshold and cast timing

- Every live spell/Shoot press has an independent, interruptible **45–180 ms** input delay (configurable via `cast_jitter_min_ms` and `cast_jitter_max_ms`). Cooldowns and watchdogs are anchored to the actual input time, not the earlier decision time. Dry-run actions remain instant and deterministic.
- **One central global cooldown** prevents Heal, Shield, Renew, Pain and every other supported cast from issuing before the previous cast's 1.5-second GCD has elapsed. This fixes the Pain → immediate failed Heal sequence. Emergency healing still has priority once the GCD expires.
- New failed-Heal recovery releases the conservative 6.5-second pushback watchdog on a newly observed failed spell event, then retries with a short 0.65-second backoff, while retaining the GCD lock. A genuine in-progress cast still cannot be interrupted.
- Shadow Word: Pain is only attempted or retried when target HP is **strictly above 55%** and the debuff is missing/expired; below or at 55%, switch to the configured direct damage/wand strategy. The prior successful-cast and aura estimates still prevent duplicate applications when Forever hides debuff details.
- The combat safety timeout remains **38 seconds per target**. A timeout log does not prove that the preceding Heal failed because of GCD; it means that the target exceeded this separate safety limit. Inspect target HP progress and cast events in a supervised test.

**Install:** Pause PriestBot → Setup & Tools → **Update from ZIP** → select `PriestBot-v0.29.0-combined.zip` without extracting. Your config, learning data and keybindings are preserved. No `/reload` is required for these Python-only engine changes (the PriestBridge Lua is unchanged). Test in DRY RUN and then a short attended LIVE INPUT session.

---

# PriestBot v0.26.0 — precise target existence/death detection

- **Fixed:** A living mob at 5%, 1%, or even a visually rounded 0% HP is not treated as dead. Any positive fraction remains a valid combat target; when accessible, independent `UnitExists("target")` and `UnitIsDeadOrGhost("target")` signals decide target loss/death.
- PriestBridge sends two tri-state target flags (true / false / unreadable) through new optical pixels at x224 and x236, version-gated at x212. Both normal and compact layouts support them, without touching the v0.25.4 Fortitude/Inner Fire pixels.
- Restricted/secret WoW values become **unknown**, not false. If a fighting target suddenly reads 0% and death is unavailable, PriestBot waits briefly and stops instead of blind Tab targeting. If a known-living low-HP target makes no progress, it stops instead of abandoning the mob.
- F6 Verify Addon and live target-state logs now show `Exists` and `Dead`. `/pb targetstate` prints their readable state in game.
- **Preserved:** v0.25.4 Heal pushback timing, Fortitude and Inner Fire, existing keybinds, movement and recording systems.

**Install:** PriestBot → Setup & Tools → Update from ZIP; choose this `PriestBot-v0.26.0.zip` (do not extract). Allow the addon installation; in WoW type `/reload`. Select compact telemetry as before (`/pb compact` or `/pb bottom`). Pause PriestBot and press F6 with an alive target, then a corpse selected; expect Exists=True/Dead=False and Exists=True/Dead=True respectively when Forever permits these APIs. Test DRY RUN before LIVE INPUT. If flags show `None`/`unknown`, the client has restricted them; bot will fail closed on ambiguous optical zero instead of claiming a kill.

**Validation:** Offline Python regression and Lua frame mock tests. Actual WoW Forever client behavior must be confirmed with F6 and short supervised fights. Do not let this bot farm unattended.

---

# PriestBot v0.25.4 — Heal Pushback and Priest Self-Buffs

The live session showed a repeat Heal press about three seconds after a
potentially pushed-back cast, followed by optical marker loss. Those are two
distinct conditions: cast knockback can delay a heal, but it does not explain
why the screenshot reader cannot find the colored PriestBridge marker.

- **Heal watchdog:** fallback wait is now 6.5 seconds (migrated from the prior
  3.2s default), and an actual `UNIT_SPELLCAST_SUCCEEDED` Heal event releases
  it early. A stale `casting=false` signal cannot trigger an early second
  Heal press. `UNIT_SPELLCAST_DELAYED` keeps the addon casting signal active.
  The watchdog does not override `casting=true` even after 6.5 seconds.
- **Fortitude + Inner Fire:** optional Farm-tab switches maintain these self
  buffs *between pulls*, never in the middle of a fight. Power Word: Fortitude
  and Inner Fire use **separate, editable action keys** (defaults `Shift+1`
  and `Shift+2`). Both options default **OFF** until these keys are placed and
  verified in your WoW action bar. Buffing waits for sufficient mana to keep
  an emergency-healing reserve.
- **Better telemetry:** new optional pixels after the old row report each buff
  as `present`, `absent`, `estimated`, or `unknown`, with a version marker so
  old addons are not misread. Outside combat, a readable missing self-buff is
  refreshed on the next preparation window; in combat, restricted aura data
  stays `unknown` or a cast-based estimate. **Inner Fire charge depletion** is
  detected after combat when the buff is genuinely absent. Buff timers are
  estimates when Forever hides its aura APIs.
- **Renew success distinguished from Heal:** the addon now reports `renew`
  rather than `heal` for the instant HoT, so Renew cannot accidentally release
  the cast-time Heal watchdog.
- **Safety unchanged:** the scanner pauses on the very first missing/invalid
  telemetry frame and stops if it cannot recover within the configured grace
  window. At the first lost frame it logs the RGB colors at the last known
  three marker positions (without saving a screenshot). That may help identify
  a covered/moved marker on the next test. This release does not claim to fix
  the separate marker obstruction.

**Upgrade and test:** In the desktop app select **Setup & Tools → Update from
ZIP**, choose the v0.25.4 ZIP, and repair PriestBridge if prompted. In WoW
run `/reload`, `/pb bottom`, then `/pb auras`. Configure your self-cast Fortitude
and Inner Fire action slots under **Farm → Spell key bindings**, enable their
two checkboxes, and start with real key presses **OFF**. Press F6 to verify the
new Fortitude/Inner Fire readings. Test a knocked-back heal and missing buffs
with the simulation before a watched live session. The telemetry marker must
remain visible throughout; if it fails, export diagnostic ZIP and share the
relevant gameplay screenshot separately.

**Offline status:** deterministic unit/optical checks, mocked addon checks,
and the diagnostic report are run without game inputs. Live Forever behavior
and the source of marker obstruction still need your test.

---

## Previous release notes

# PriestBot v0.25.3 — Shadow Word: Pain Miss/Resist Retry

When PriestBridge observes a `UNIT_COMBAT` **Shadow-school MISS or RESIST**
on the current target within one second of a confirmed Pain cast, it now
signals `pain_resist` through the existing optical error pixel. The desktop
engine invalidates the attempted DoT estimate and can cast Pain again as soon
as the **1.5-second Priest global cooldown** finishes (at the next scan tick),
provided mana and other safety gates permit. The previous 1.6-second wand
start cushion also defaults to 1.5 seconds and the old default migrates;
explicit custom settings are preserved.

- Up to **two additional Pain casts per target** after detected misses/resists;
  then continue wanding rather than loop indefinitely on an immune mob.
- A real, readable `present` aura overrides a suspected resist. A mere
  successful-cast event or `estimated` aura does *not* prove the DoT landed.
- Old error counters, other magic schools, unrelated/late misses, and target
  changes cannot trigger a retry. Survival/healing still takes precedence.
- Forever does **not expose the unrestricted combat log to addons**. The
  `UNIT_COMBAT` signal exposes school and victim, **not the caster/spell ID**;
  this is a narrow, best-effort correlation for an attended, mostly solo farmer,
  not infallible spell attribution. Client event availability must be tested
  live. If the resist signal is unavailable, the existing timed aura fallback
  remains (it cannot independently prove an instant resisted application).
- `/pb test resist` generates a synthetic yellow resist signal for a **dry-run
  decoder check only**. Do not use the test command during live-input farming.

**Upgrade:** Desktop **Setup & Tools → Update from ZIP** and install/repair
the updated PriestBridge addon. In WoW run `/reload` and `/pb bottom`.
Start with real game inputs **OFF**; verify `/pb test resist` appears as
`pain_resist` before a short, watched live test against an ordinary mob. Keep
experimental movement OFF for stationary farming. If the game visibly resists
Pain but no `pain_resist` event appears, collect the logs for a follow-up
visual corroboration approach.

**Offline status:** Python and mocked Lua tests verify timing, stale events,
false-color safety, target changes, and retry limit. Live Forever attribution
and actual 1.5s GCD performance remain unverified. The scanner and Windows
scheduler may issue the next action one scan later than the mathematical GCD
boundary; no extra intentional delay is added.

---

## Previous release notes

# PriestBot v0.25.2 — Compact Telemetry at Bottom-Right

The compact PriestBridge strip now defaults to the **bottom-right corner**,
keeping raid buffs and other upper-right HUD elements visible. The optical
packet structure and 350 × 48 UI-unit dimensions are unchanged; no new
screen-coordinate calibration is needed.

- `/pb compact`: enable the compact strip, now bottom-right by default.
- `/pb bottom`: force compact mode at bottom-right (12 UI units inward).
- `/pb top`: move compact mode to the old top-right position.
- `/pb normal`: restore the legacy full-size upper-left panel.

The selected compact corner is saved across reloads. Existing installations
with the old `compact=true` setting but no recorded corner automatically move
to bottom-right when the updated addon loads. Explicit top-right preferences
are preserved. The compact pixels must still remain visible and unobstructed
for read-only screenshot decoding; do not hide or alpha-fade them.

**Upgrade:** PriestBot → **Setup & Tools** → **Update from ZIP** → v0.25.2.
If the addon repair did not finish automatically, click **Install / repair
PriestBridge**. In WoW, type `/reload` and `/pb bottom`. Keep real game inputs
disabled until F6 confirms the bridge and action telemetry. This is an addon
placement-only change, not a new rotation or model.

**Offline verification:** native Lua mock checks both anchors, settings
restore, and the normal-mode return path. Synthetic screenshot tests check
that bottom-right telemetry decoding remains position-independent. Actual
WoW-client UI scaling and integration still need live validation.

---

## Previous release notes

# PriestBot v0.25.1 — Streamlined Attended Farmer UI

The desktop window is now organized into **Farm**, **Record & Review**, and
**Setup & Tools** tabs. Core actions remain visible above the tabs at all
times: **Start/Pause (F8)**, **PANIC STOP (F9)**, **Verify addon (F6)**, and
**Export diagnostic ZIP**. The real-input checkbox remains prominent and OFF
each launch. F7 manual calibration is still available from the keyboard.

- **Farm:** main damage mode, spell bindings, Shield/Pain/Heal/Renew, melee,
  drinking, stationary fleeing-mob tracking, and input method.
- **Record & Review:** demonstration Start/Stop and input privacy pause.
  **Review data** combines the farming, action semantics, learning, and vision
  viewers; **Training tools** combines key configuration, candidate training,
  temporal vision, and read-only advisory approval. Recording switches remain
  available as before.
- **Setup & Tools:** ZIP upgrades, addon repair, source selection, game process
  list, background-input test, experimental walking, and a **More maintenance**
  menu for calibration, addon-folder changes, shortcut repair, and config.json.
- Shorter startup log and smaller window; no existing behavior, user settings,
  training files, or keybindings were intentionally removed or reset.

**Upgrade:** From the installed PriestBot shortcut, use **Update from ZIP** and
select the complete v0.25.1 release. The updater retains local state and
virtual environment. PriestBridge Lua is unchanged from v0.25.0; if that
version was already installed, no additional `/reload` is needed.

All offline GUI logic, decision, and telemetry tests still require **real
Windows GUI/live-WoW validation** before relying on unattended actions.

---

## Previous release notes

# PriestBot v0.25.0 — Attended Farmer Diagnostics (Live Validation Pending)

**Purpose:** assisted stationary farming in an open area while the owner
monitors the game. This is not autonomous navigation or an unattended leveler.
The v0.24.1 healing rotation and v0.24.0 compact telemetry are included.

## Export a test report to upload into PriestBot Chat 2

1. In the desktop app, select **Export diagnostic report (ZIP to upload into chat)**.
   The tests don't press keys, move the character, require a GPU, or need a
   running WoW client. The button also tries **one optional, read-only live
   optical sample** when PriestBridge is visible; failure to see it is marked
   `unavailable`, not a failed synthetic test.
2. Wait for the popup showing the complete ZIP path under
   `%LOCALAPPDATA%\PriestBot\diagnostic_reports`.
3. Upload that `.zip` here. It contains **report.md** (human-readable expected
   vs actual decisions) and **report.json** (all step observations/reasons),
   a minimal local configuration summary and decoder checks. No screenshot,
   chat, character name, keyboard log, or computer username is included.
4. Alternatively run from PowerShell without the GUI:

   ```powershell
   Push-Location "$env:LOCALAPPDATA\PriestBot"
   & "$env:LOCALAPPDATA\PriestBot\.venv\Scripts\python.exe" -m priestbot.diagnostics
   Pop-Location
   ```

   `--live` optionally requests a read-only visible PriestBridge sample.
   Diagnostics use installed runtime dependencies only, **not pytest**.

The included scenarios cover the 60% heal, pre-pull Shield/Renew, corrupted
normal/compact status bars, stale error counters, fleeing facing corrections,
LoS waiting/timeouts, and stopping on invalid sensor values. All results are
**synthetic regression evidence only**; real spells and real mob motion must
still be tested in WoW. The standard developer suite additionally uses pytest.

## Fleeing enemies and line of sight

**Stationary fleeing-mob tracking** is a separate checkbox, **OFF by default**
until you verify it in dry-run. With addon target-generation and fresh error
signals, it permits short, bounded **turn-in-place** corrections after a
facing error if the target is at or below 40% HP. It never guesses a target's
screen bearing. Turning right repeatedly may be slower than a real tracking
system but cannot make the bot walk into other mobs.

- On line-of-sight failure, stay planted and retry with a two-second interval.
  After eight seconds or three failed retries, clear and skip the target.
  **Never follow** a fleeing enemy around terrain.
- Turning is limited by the existing `turn_max_pulses` (10 by default), with
  explicit fresh game errors and delays between turn pulses. No free spinning.
- For a stationary farmer, leave **Experimental movement OFF**. Even if that
  box was previously on, stationary tracking takes priority when usable and
  disables forward movement on error recovery. Neither setting provides a
  world-space anchor, aggro-risk map, or verified mob-direction detector.
- When there is no reliable addon signal/target generation, retain legacy
  skip/stop behavior; do not infer the direction from a stale error tile.
- The F9 panic stop, rate limits, safety thresholds, and dry-run default remain.

**Suggested live validation:** open field, one fleeing mob, tracking checked
and real keys unchecked; inspect dry-run intent/reasons, verify `turn_right`
only on fresh facing errors, and verify no `move_forward` action during LoS.
Only then consider live-input trials while watching the character.

---

## Previous release notes

# PriestBot v0.24.1 — Priest Healing Rotation (Live Validation Pending)

This release tunes the **existing rule-based rotation** while preserving the
v0.24.0 compact telemetry mode, learning/data collection, and safety gates.

- **Heal / Lesser Heal:** cast when HP is **at or below 60%**, whether an enemy
  is selected or the Priest is between pulls. The old between-pull 74% shortcut
  is removed. Existing `config.json` files using the old default 45% value
  migrate to 60%; other deliberately tuned thresholds are preserved. A 3.2s
  fallback protects slow heal casts if the game's casting signal is missing.
- **Renew:** optional *between-pull-only* healing at **below 80% HP**, no more
  frequently than every 15 seconds, with at least 35% mana. It is never used
  at 90–100% HP and never inserted into the combat damage loop. The interval
  is a conservative time estimate, **not a verified Renew aura detector**.
- **Power Word: Shield:** if enabled, consider it immediately before the next
  pull (even at full HP), subject to the existing aura check, confirmed-cast
  estimate, retry and 15-second Weakened Soul protection. Pre-pull use now
  requires at least 50% mana to preserve resources for emergency healing.
- **Priority between pulls:** casted Heal under 60% → mana recovery → Renew if
  needed and enabled → Shield if needed and enabled → find next target. Buffs
  are not repeatedly cast during respawn waits or unsuccessful target searches.
- **New keybinding:** Renew defaults to `9` when available, with safe automatic
  selection of a free key for older custom configurations. Verify that the
  action-bar key self-casts before enabling the **Renew between pulls** checkbox.
  Renew remains OFF by default to avoid sending an unverified input.
- Casting in progress, F9 panic, foreground/dry-run protections, action-rate
  limits, and model advisory-only restrictions remain unchanged.

**Upgrade:** Permanent PriestBot desktop shortcut → **Update from ZIP** →
select the complete v0.24.1 ZIP → restart. Because this also includes the
v0.24.0 PriestBridge changes, install/repair the addon and `/reload` in-game.
Test the Heal/Renew/Shield decisions in **dry-run** before enabling real keys.
Actual WoW-client validation and the v0.23.2 binding test remain outstanding.

---

## Previous release notes

### v0.24.0 — Compact PriestBridge Telemetry

PriestBridge now has an optional **Compact Telemetry Mode**, designed to reduce
screen obstruction while preserving the native StatusBars required for restricted
combat health/power values and the existing optical action-semantics packets.

- `/pb compact`: a 350×48 UI-unit strip near the top-right of the game window.
- `/pb normal` (or `/pb full`): restore the original 270×102 panel in the
  original top-left position. Both modes keep all previous telemetry fields.
- Layout preference is saved in the addon's `PriestBridgeSettings` SavedVariables
  and restored after logging back in or reloading the UI.
- The Python bridge detects the compact-only marker automatically; there is no
  manual health-bar coordinate calibration. The old layout remains supported.
- **Not invisible:** the bars and packet tiles must remain unobscured and
  rendered on-screen. Hiding them or setting transparency to zero prevents
  optical decoding. The bars retain full 160-pixel fill resolution.
- Update from ZIP in the permanent app, install/repair the updated PriestBridge,
  then `/reload` in WoW. Test `/pb compact` and `/pb normal` with the app in
  dry-run mode before enabling any gameplay inputs.
- Synthetic Python and Lua mock tests cover layout and packet decoding; **live
  WoW-client behavior, UI scaling, and color fidelity have not yet been tested**.
  The pre-existing action-binding validation from v0.23.2 is still pending.

No combat decision, movement, looting, learning, or model-deployment behavior
was changed in this version.

---

## Previous release notes

### v0.23.3 — Windows Desktop Icon Cache Fix

- Uses a **new versioned Classic Priest icon filename** (`PriestBot.ClassicPriest.v2.ico`) under `%LOCALAPPDATA%\PriestBot`, avoiding stale Windows Explorer icon caching.
- Recreates the existing desktop shortcut and requests a shell icon refresh on successful updates or the **Recreate desktop shortcut** button.
- If the old image persists, check for duplicate shortcuts or taskbar pins. Refresh the desktop and, for pinned taskbar icons, unpin then pin the updated desktop shortcut again.
- This release changes no combat, telemetry, movement, recording, models, settings, or PriestBridge Lua code. No `/reload` needed.
- To update: permanent desktop PriestBot → **Update from ZIP** → choose this ZIP → restart. Verify the shortcut points to `%LOCALAPPDATA%\PriestBot\PriestBot.ClassicPriest.v2.ico,0` under Windows shortcut Properties → Shortcut → Change Icon.

---

# PriestBot v0.23.2 — Action Semantics Binding Reliability

**What changed:** PriestBridge now interleaves binding-catalog packets with gameplay events. Previously a continuous stream of spell/loot/target events could starve binding delivery for an entire recording, yielding `Resolved 0 bindings` and `Spell inputs: 0` despite confirmed spell casts. Action-bar bindings transmit first. This release also makes Lua binding enumeration safer when optional return values are nil, and adds `/pb bindings` diagnostics.

The desktop **Action Semantics** report now shows packet-type counts, declared bindings and binding packets received, plus a specific warning when zero bindings are resolved. The rule-based Priest rotation, movement, computer vision and learning/evaluation protections are unchanged. This upgrade does **not** retroactively invent labels for older demonstrations; existing recordings remain preserved for later analysis.

**How to update:** Use PriestBot desktop shortcut → Update from ZIP → select v0.23.2 → allow PriestBridge addon update, then `/reload` in WoW. Run `/pb bindings` outside combat and check `resolved` is above zero and `transmitted` increases. With WoW focused, record a new ~60-second demonstration: press two spell bindings and loot one corpse. Open Action Semantics to confirm resolved bindings and `B` packets. Open Farming Demonstrations and confirm `rotation_input` is now nonzero (subject to recorded bindings). If the catalog still reads zero, send `/pb bindings` output and new report packet-type counts.

**Testing:** Python regression suite and mock Lua frame tests; actual WoW client validation pending. The `R/B` optical packets remain read-only. `unknown`/`unmatched` means insufficient evidence, not a verified successful action. User recordings, settings and `.venv` remain untouched by the updater.

---

# PriestBot v0.23.1 — Classic Priest Desktop Icon + GitHub Source

- The permanent Windows desktop shortcut now uses the **Classic Priest class icon** (`classicon_priest`) instead of a generic Windows system icon.
- First-time installation creates the icon locally; installing via **Update from ZIP** also refreshes the existing shortcut automatically. **Recreate desktop shortcut** remains available in the app if Windows has cached the old icon.
- The `.ico` is generated from an embedded WoW Priest class icon resource. This avoids adding a new disallowed ZIP file path and keeps the release compatible with v0.23's strict updater.
- Existing combat, PriestBridge, learning data, settings and emergency-stop behavior are unchanged.
- **Repository hygiene:** `.gitignore` excludes local configurations, training screenshots, recordings, model candidates, virtual environments, logs, and backups. They are not required to run the application and should not be committed publicly.
- WoW icon asset is a Blizzard game asset; use is for local identification only, with no affiliation or endorsement implied.

**Upgrade:** Desktop PriestBot → Update from ZIP → select v0.23.1 → restart. No `/reload` needed because `PriestBridge.lua` is unchanged. If Windows still shows the old icon, right-click desktop and Refresh, then use the bot's **Recreate desktop shortcut** option.

---

# PriestBot v0.23.1 — Full Farming Demonstration Recording

**This version adds training-data collection, not a new autonomous looter or spell rotation.** The existing combat engine, user-selected keybinds, experimental walking, optical telemetry safety stop, and advisory-only model gate are unchanged.

## What's changed from v0.22.1

| Recording component | New evidence and output |
|---|---|
| Finding enemies | Tab/nearest-target key attempts, cursor and mouse gestures, camera scans from existing temporal intervals, game-only before/after frames |
| Selecting enemies | `PLAYER_TARGET_CHANGED` events with target generation, hostility and dead/alive status where readable; never claim a visual red rectangle is a confirmed mob |
| Spell rotations | The complete key/mouse timeline plus `UNIT_SPELLCAST_START`, `SUCCEEDED`, `FAILED`, `CHANNEL_START` when the client reports them; attempts remain separate from successful casts |
| Looting (highest priority) | Right-click/interact candidate coordinates and frames, `LOOT_OPENED`, `LOOT_READY`, `LOOT_SLOT_CLEARED`, `LOOT_CLOSED`; a loot-window opening alone is **not** credited as acquired loot |
| Combat phase | `PLAYER_REGEN_DISABLED` / `PLAYER_REGEN_ENABLED` when exposed; these do not independently prove a kill |
| Context and training examples | The nearest *previous* gameplay frame, the next valid gameplay frame, telemetry, input label, evidence source, phase, and uncertainty |
| Reporting | New **Farming demonstrations — targets / spells / loot** coverage and recent-evidence viewer |

Files created for each demonstration under `%LOCALAPPDATA%\PriestBot\learning_data\sessions\<session>`:

- `events.jsonl`: all game-only input events, video intervals, semantic confirmations, and new `farming_event` markers, time-stamped.
- `frames/*.jpg`: game-client-only screenshots (existing 800×450 recording at approximately 4 FPS).
- `farming_examples.jsonl`: training-ready *annotated observations* with `before_frame`, `after_frame`, `image_pair_complete`, and a defensible evidence status.
- `farming_report.json`: per-session coverage counts, recent events, potential missing examples, and observed loot-slot outcomes.
- `action_semantics.json` and `summary.json`: existing reports, preserved.

**Nothing learned from this new dataset can control the game yet.** Temporal vision training still uses simultaneous movement-control labels; combat/target/loot labels are collected for future separately evaluated multitask models. In particular, the current red-bar detector remains *unverified* and should not be used for automated enemy targeting.

## Upgrade from your permanent desktop shortcut

1. Close any running demonstration and stop PriestBot.
2. Launch PriestBot from the desktop shortcut → **Update from ZIP** → select the v0.23.1 ZIP (do not extract it first).
3. Allow **Install / repair PriestBridge** if Windows asks. PriestBridge is updated in `C:\Program Files (x86)\World of Warcraft\_forever_\Interface\AddOns` (your configured destination).
4. In WoW enter `/reload`. Keep the colored PriestBridge panel visible; select **Telemetry source: addon**.
5. Press **F6** to verify HP/mana/target and spell-signal telemetry.
6. Leave game inputs **off** and click **Start/stop demonstration**; play manually. This workflow does not need CUDA (PyTorch GPU may continue to report `False`).
7. Finish a 3–5 minute session, stop recording and open **Farming demonstrations — targets / spells / loot**.

## First recommended 3–5-minute demonstration

- **Find & select:** Starting with no target, look around with right-drag, left-drag, W, strafe, and Tab; choose different mobs. Include successful and abandoned selections. Avoid intentionally selecting other players.
- **Approach & face:** Show moving and turning simultaneously as you normally play. The old temporal movement intervals remain available, now with a `phase` field.
- **Spell rotation:** Cast Mind Blast → Shadow Word: Pain → wand on several mobs. Include healing/shield use when appropriate. Use your normal bindings and macros.
- **Loot:** Approach several corpses, right-click one, let the loot window open, loot items (including auto-loot if enabled), and close it. Also demonstrate at least one corpse that is too far away or already empty.
- **Review:** Inspect the counters for `target_selected`, `spell_success`, `loot_opened`, `loot_slot_cleared`, and `loot_closed`, and check evidence rows for plausible coordinates and frame links. The app will not fabricate a confirmed loot item based on a click alone.

## Limitations / what to watch out for

- The addon uses a **single shared optical packet strip** that rotates through event and binding data. Brief, busy interactions may cause events to arrive late or be missed. If a counter remains zero after real actions, report it with a short session log; don't assume the gameplay didn't happen.
- Target hostility and names are only supplied when the client allows them to be read. `unknown` is preferable to guessing. Target generation is modulo 16 and is **not** a persistent mob ID.
- `LOOT_SLOT_CLEARED` means a loot slot was cleared; it is not proof an item reached your bags. Auto-loot behavior varies by server/client. `LOOT_CLOSED` alone does not prove a successful loot.
- Native spell success events do **not** prove damage landed, nor does combat exit prove a kill.
- The recent click associated with `loot_opened` is only a **temporal candidate**. We will later review how reliably clicks correspond to loot windows, including camera turns.
- Screenshots, inputs and telemetry are captured only with WoW in the foreground during demonstrations; focus changes, chat entry and manual recording pauses break before/after pairs so outside-window activity is excluded.
- The v0.22.1 updater only accepts existing root files plus `.py` modules under `priestbot/` and tests. This release uses the same allowlist-compatible structure; **no new root-level installer file**.
- Models remain advisory-only and require held-out evaluation and explicit approval. Collect the data now; do not expect the new spell/loot dataset to improve an existing deployed model automatically.

## Existing instructions

---

# PriestBot v0.22.1 — Temporal Vision Learning Mode (legacy-updater compatible)

**Upgrade:** Use your permanent PriestBot shortcut → **Update from ZIP** → choose
`priest_foreground_bot_v0.22.1_updater_compatible.zip`. Existing `.venv`,
`config.json`, `learning_data`, keybindings and PriestBridge are preserved.
**PriestBridge is unchanged in v0.22; no WoW addon reload is needed.**

The **combat engine, addon telemetry, emergency stop, and manual movement
limits are unchanged**. All new vision models remain *offline candidates* and
**never send WoW keys or move the Priest**, regardless of holdout accuracy.

## What's new

- **Synchronized gameplay frames:** only while WoW is the foreground process,
  JPEG up to **800×450**, sampled about every **0.24 seconds** while demonstrating
  (~4 fps). Before/after frame paths and PriestBridge states are paired with
  mouse and keyboard actions. No browser or other monitor is captured.
- **Simultaneous inputs:** fractions of each frame interval spent strafing,
  running, turning, jumping, holding mouse buttons and using left/right mouse
  drags; horizontal/vertical mouse deltas. Camera-only LMB dragging and RMB
  character turning are represented independently; combos aren't collapsed
  into one movement class. Mouse movement may be missing if WoW locks its cursor.
- **Visual perception starter:** conservative **red hostile-nameplate candidate**
  boxes and screen-space track IDs, and before/after scene-shift estimates.
  These are unverified candidates, NOT general mob detection or obstacle
  avoidance. False positives are possible with red UI elements/spell effects.
  Use **Vision evaluation / coverage → Visual audit** to inspect detections.
- **Temporal vision candidate:** optional PyTorch CNN consuming **3 PRIOR RGB
  frames at 320×180** plus PriestBridge and preceding controls. It predicts independent
  binary movement/mouse controls plus drag magnitude. Training uses only human
  demonstrations, not automatic-bot actions. A separate *session* is held out.
- **Read-only visual evaluation:** exact simultaneous-control accuracy,
  per-control F1/recall, mouse-delta error, held-out-session data and observed
  scene/range/damage proxies. Outcome proxies are **not** proof of progress to
  a mob. No model deployment path is included.

## Do this first (the old v0.21 recordings are preserved)

1. Upgrade from ZIP and keep **Telemetry source = addon**. Press **F6** to check.
2. Open **Vision evaluation / coverage**; before new recordings the interval
   count will be zero. Previous v0.21 screenshots did not record synchronized
   simultaneous-control intervals; we do not fabricate them afterward.
3. Pause combat automation. Click **Start/stop demonstration**, focus WoW and
   record **3–5 minutes of normal approaching**, including W, Q/E strafing,
   left-drag camera looks, RMB turning, and simultaneous strafe + RMB dragging.
   Use the real bindings configured under **Demonstration keys**. Do not keep
   chat open or enter personal information while recording.
4. Stop and inspect **Vision evaluation / coverage → Data coverage & Visual
   audit**. Verify that red rectangles correspond to actual nameplates; ignore
   inaccurate candidate boxes. Inspect the simultaneous-control counts.
5. Record **another independent 3–5-minute session**, preferably in a different
   zone or camera position. The newest session is fully held out from training.
6. **Optional GPU setup (one time):** After v0.22.1 finishes installing, open
   PowerShell and run these commands (PyTorch is not bundled or installed by the
   normal ZIP updater):

   ```powershell
   & "$env:LOCALAPPDATA\PriestBot\.venv\Scripts\python.exe" -m pip install torch
   & "$env:LOCALAPPDATA\PriestBot\.venv\Scripts\python.exe" -c "import torch; print('CUDA available:', torch.cuda.is_available())"
   ```

   If CUDA is `False` and you want to use your NVIDIA GPU, select the appropriate
   **Windows / Pip / CUDA** command at https://pytorch.org/get-started/locally/.
   An appropriate CUDA build and NVIDIA driver are needed for GPU training;
   do not assume the default `pip install torch` will enable CUDA. PyTorch is
   optional and large; normal combat and recording work without it. Then click
   **Train temporal vision**, or leave **Auto-train candidates** enabled.
7. View **Vision evaluation / coverage → Independent evaluation**. Models never
   change combat or movement in v0.22. Any movement automation is still the
   previous rule-based engine. An offline score alone cannot approve new inputs.

**Data quality limitations:** raw OS mouse deltas can be distorted by cursor
re-centering, screenshots with chat are not anonymized, the old linear advisory
model is retained separately, and vision candidate tracking is not a calibrated
world-coordinate navigation system. This v0.22 foundation should be tested in
supervised game sessions before adding any learned navigation controller.

---

# PriestBot v0.21.0 — Action Semantics (read-only game-aware labeling)

This release extends the v0.20 learning and evaluation work. **Existing combat rules, Mind Blast → Pain → wand, recovery, modifier keybindings, movement and the advisory-only evaluation/deployment gate remain unchanged.** It adds optional *read-only* information from the WoW Addon API, sent through a small additional optical panel beside PriestBridge's existing health bars.

## Upgrade

1. Stop live automation and finish any active demonstration. Open PriestBot from your existing desktop shortcut → **Update from ZIP**. Select `priest_foreground_bot_v0.21_action_semantics.zip`.
2. Let the updater replace **both** Python and `PriestBridge.lua`. This release **requires the updated addon**; unlike v0.20, you must enter `/reload` in WoW. The addon remains under `C:\Program Files (x86)\World of Warcraft\_forever_\Interface\AddOns\PriestBridge` using your saved path. Approve UAC if prompted.
3. Keep **Telemetry source = addon**. The old bars remain in the same positions; a small new colored pixel grid appears *to the right* of the existing PriestBridge bars. Keep the entire panel visible. `/pb show` if necessary.
4. Start a short demonstration in Learning Mode with WoW in the foreground. Press your food key `2` once, and (when appropriate) your bandage binding `Shift+G`. Stop the demonstration.
5. Click **Action semantics — bindings and confirmed uses** under Learning Mode. Review the **Bindings** and **Recent evidence** tabs. The report persists as `learning_data/sessions/<session>/action_semantics.json`; detailed events also go to `events.jsonl`.
6. Use a short 2–3 minute test before recording a long session. If the report says `0 optical packets`, check that you installed the **v0.21** PriestBridge Lua file, `/reload` succeeded, and the new grid is visible and unobstructed.

## What is automatically resolved

- `GetBinding()` enumerates key chords and commands, including `2`, `SHIFT-G`, `SHIFT-E`, when they are assigned. `GetActionInfo()` looks up slots on the standard and multiaction bars. `GetItemInfo` / `GetItemSpell`, spell APIs, and `GetMacroInfo` / `GetMacroItem` / `GetMacroSpell` provide a useful label for spells, items and macros **where these APIs are supported**.
- `UPDATE_BINDINGS`, `ACTIONBAR_SLOT_CHANGED`, `ACTIONBAR_PAGE_CHANGED`, `UPDATE_MACROS`, and item-info updates trigger a refreshed key/action snapshot. Refreshes are debounced and do not reset the data just because a cooldown updates.
- `UNIT_SPELLCAST_START`, `UNIT_SPELLCAST_CHANNEL_START`, `UNIT_SPELLCAST_SUCCEEDED`, `UNIT_SPELLCAST_FAILED` and interrupted casts provide attempted/started/confirmed/failed spell evidence, where available. The addon checks for **positive** readable Food/Drink/Recently Bandaged aura observations, never treating nil/secret aura results as proof of absence.
- Read-only `hooksecurefunc()` post-hooks may report action slot activations and bag item-use attempts if the client implements those entry points. **These do not prove the effect succeeded**. If the client doesn't expose them, semantic records simply remain unavailable/unknown.
- Python joins observed keyboard/mouse inputs to binding and game-event evidence. Mismatched cast events are *not* used as proof, macro conditions cannot be inferred from pressing a key, and unconfirmed attempts become **unknown** rather than false successes. A time-only association is marked `correlated_not_verified`.

## Important limitations

**A key's assigned action is not the same as a successful action.** For example, `2` might resolve to a named food item, but the report can only mark eating **confirmed** if the game emits matching positive aura/cast evidence. Depending on Forever's secret-value restrictions, eating/bandaging may remain unknown. `SHIFT-G` macros can have multiple conditional branches; simply pressing the macro never proves which branch executed. Actionbar/bag mouse-click hooking is best-effort; clicks elsewhere remain raw input events. The current visual protocol transmits a rotating binding catalog, so allow roughly 15–45 seconds after login or rebinding for all bindings to populate.

The extra optical grid uses error-checked packets, read from a fixed location relative to the already identified PriestBridge marker. It is **not** a server API, process-memory reader, network connection, or file writer from Lua. If packets are obscured, Action Semantics becomes unavailable but the original PriestBot telemetry still governs safety and automation. Screenshots, logs, and reports stay local to the permanent PriestBot installation. Recording still captures **only input while WoW is in the foreground**, and the conservative chat privacy guard remains; manually pause recording for other UI text fields.

Learning still trains only the existing movement-action classifier. Semantic labels are now recorded for later model work, but there is **no new learned combat policy, no learned input execution, and no bypass of the independent evaluation gate**.

## Suggested verification session

- Confirm `2` maps to the expected food item or food macro under **Bindings**.
- Press `2`, then inspect the timeline: `semantic_attempt` first; if readable `Food` aura or matching spell evidence appears, `semantic_outcome=confirmed`, otherwise it becomes `unknown` after eight seconds.
- Press `Shift+G`; verify its macro name and the attempt. A readable `Recently Bandaged` aura can confirm the effect; otherwise `unknown` is expected.
- Cast Mind Blast using its bound key and verify any matching `spell_succeeded` evidence. Change one actionbar slot out of combat and confirm the binding catalog eventually updates.
- View **Evaluation dashboard** / **Data coverage** as before. Nothing in this release automatically approves a model.

---

# PriestBot v0.20.0 — Learning Evaluation Dashboard & Data Coverage

This release extends v0.19.0; **combat rules, keybindings, telemetry, recording defaults, ZIP updater and manual advisory approval are unchanged**. It never allows a learned model to send game inputs. Existing `learning_data/` recordings and models are preserved by updates.

## Upgrade using your permanent desktop shortcut

1. Stop automation and close active demonstrations. Open PriestBot → **Update from ZIP** and select the complete `priest_foreground_bot_v0.20_learning_reports.zip`.
2. Allow the updater to restart the app. No addon update or `/reload` is needed (PriestBridge code is unchanged).
3. Click **Data coverage** to see exactly how many usable labeled movement examples you have for each action; the table shows how many are missing to reach the minimum (8) and recommended initial target (20).
4. Click **Evaluation dashboard** to see the evaluation gate, per-action precision/recall/F1 and representative correct/incorrect predictions on a *separate* holdout session.

### Your next demonstrations

- Your previous screenshot showed **2,025 raw input events, 61 saved correction labels and 50 training samples**, but **0 holdout samples**. Raw inputs are not ground-truth training examples; rarer action labels were excluded until they have 8 examples.
- Click **Data coverage** first and pick **two or three movement actions** with few examples, especially RMB turns and W+RMB turn combinations. Try to capture **20+ useful examples of each** from varied angles and distances, not just minutes of routine fighting.
- Make a **new, separately saved 5–10 minute session** containing at least **12 labeled examples of actions already present in your earlier training sessions**. Those are needed for a meaningful independent holdout. The latest session is held out if it meets all split checks.
- Stop the demonstration; auto-training runs if enabled. Otherwise click **Train candidate now**, then **Evaluation dashboard**. The Overview tab explicitly shows pass/fail conditions. The Per-action tab shows weak action classes. The Examples tab displays selected correctly and incorrectly predicted screenshots (new v0.20 candidates only). The Coverage tab recommends what to demonstrate next.
- Older v0.19 candidate reports remain readable, but **prediction examples and detailed split checks appear only after retraining** from your existing recordings in v0.20. You don't need to delete or re-record the old data.

### Evaluation gate (unchanged)

Evaluation must use a separate session with ≥12 holdout samples, ≥24 training samples and no classes in holdout absent from training. A candidate qualifies only if it has **accuracy ≥65% and ≥majority-class baseline +5 percentage points, macro-F1 ≥0.60 and recall ≥0.40 for each evaluated action**. All checks must pass. A passing model still requires explicit **Approve advisory**, and advisory models only generate suggestions; they never issue inputs or replace the existing combat or movement rules.

**Important:** An offline holdout measures imitation classification, not whether navigation is safe or improves XP/hour. Don't approve a candidate solely because one metric looks good. Inspect the most-confused classes and the screenshots, and keep using supervised live testing before contemplating a future movement controller.

---

# PriestBot v0.19.0 — Full gameplay input demonstrations

This release broadens v0.18's opt-in Learning Mode to **record all observed keyboard and standard mouse activity while WoW is the foreground game**, rather than only RMB turning and three movement keys. It preserves the v0.16+ combat rules, PriestBridge, existing permanent desktop shortcut/ZIP updater, dry-run defaults, and evaluation-gated advisory-only learning.

## Upgrade

1. Stop the combat bot and any demonstration, open PriestBot from your desktop shortcut and click **Update from ZIP**. Select the v0.19 ZIP.
2. Your `.venv`, `config.json`, spell bindings, existing learning sessions, candidate models and WoW addon installation path remain unchanged. **PriestBridge.lua is unchanged**, so no WoW `/reload` is needed if the addon is already working.
3. In **Learning Mode**, enable **Record manual movement corrections**, **Record all game-focused gameplay keys**, and **Record mouse clicks, drags and wheel** (defaults ON). Use **Demonstration keys** to match movement actions to your actual WoW bindings. Custom Q/E spell bindings should *not* be misidentified as strafing: change the demonstration bindings to match your layout.
4. Pause the combat bot, click **Start/stop demonstration**, then focus WoW and play naturally. Stop when finished. Candidate training still runs automatically, but deployment still requires separate-session evaluation and explicit approval; **no trained model controls gameplay**.

## Captured input and meaning

| Event | Stored | Trainable label? |
|---|---|---|
| W, S, configured movement/strafe/turn/jump/auto-run keys | Key down/up, hold duration, concurrent keys | Yes, for individually configured actions without ambiguous overlap |
| Spells, targeting, interacting, macros, Shift/Ctrl/Alt combinations | Key down/up, modifiers, chords; synchronized game screenshots/telemetry | Raw input only, until an action meaning is established |
| LMB dragging | Client-area positions, direction, duration and before/after frames | Tentative `camera_look_*` (not a character-facing command) |
| RMB dragging | Direction/distance, duration, simultaneous W | `mouse_turn_*`, `move_forward_mouse_turn_*` |
| Holding LMB and RMB together | Button state and timing, direction if visible | `mouse_both_forward`, or `mouse_both_forward_turn_*` |
| Normal left/right clicks, middle and side mouse buttons | Down/up times, client-relative coordinates and click/drag summary | Raw input only (could be target, loot, interact, UI drag or a bound ability) |
| Scrolling mouse wheel, including horizontal scroll | Wheel amounts, modifiers and mouse position | Raw input only (wheel may be zoom or rebound) |
| Hovering/moving cursor without buttons | Sampled game-only mouse positions | Raw input only (no inferred action) |

All raw events go into `learning_data/sessions/<session>/events.jsonl` as `event=input` with subtypes such as `key_down`, `mouse_down`, `mouse_drag_delta`, `cursor_move` and `scroll`. These are **input observations**, not proof that an in-game action succeeded. Confirmed game events are still recorded separately from PriestBridge. A `correction` record contains an advisory-model label and its before-frame; when captured, the next game frame becomes `frame_after`. Clicks and spell keys are deliberately *not* automatically turned into movement labels. The baseline trainer excludes classes with fewer than eight samples so rare interactions do not block unrelated movement training.

## Privacy and limitations

- Input listeners are active for demonstration events **only after you manually start a demonstration**. Each callback checks WoW is the foreground process, mouse positions must be within the WoW client rectangle, and focus loss cancels in-progress gestures. No browser/VS Code input or screenshots are recorded.
- **Chat privacy:** pressing Enter or `/` engages a conservative keyboard logging pause until Enter/Escape. The chat text itself is not written to the event log. For other game UI text fields (search boxes, whispers opened by other shortcuts, login dialogs), use **Pause / resume input logging** first. Do not record credentials or other private text. This is a precaution, not a comprehensive detection of all WoW text fields.
- **Windows OS cursor deltas are not guaranteed to equal WoW's raw relative mouse movement** when the game locks/recenters the pointer. If right/left turns yield zero or erratic deltas, this release cannot reconstruct accurate camera angles; do not train on them. Native Windows Raw Input capture would be a separate future feature.
- LMB drags over inventory/action bars can also be UI manipulation, not camera movement. LMB camera labels are **heuristic**, carry `ui_interaction_unverified=true`, and must be reviewed before trusting any learned camera advice.
- This records keyboard and ordinary mouse input, **not controller/XInput gamepads, hardware macro internals, or game-client hidden input streams**. It does not prove what spell a bound key represents without corroborating addon events.
- Screenshots can contain character names, chats and UI. Recordings stay local; delete unwanted sessions via **Open learning data**. Only keep recording while playing the private server where automation is permitted.

## Test focus

Test in manual demonstration mode with game foreground: LMB camera turn; RMB turn; holding both mouse buttons for forward; W+RMB; Shift+E; clicking/looting; mouse wheel; Enter-to-chat privacy pause; and switching focus to Codex. Confirm the saved `events.jsonl` contains appropriate inputs and no off-game events before collecting a large dataset. Lua add-on changes are not required.

---

# PriestBot v0.18.0 — Right-mouse turns in Learning Mode

**New:** Training demonstrations now capture RMB camera/character turning while WoW is foreground, including **W + RMB dragging** as a *combined* action rather than incorrectly labeling the move as W-only. This extends the v0.17 manual recording/CPU imitation model and does not change the existing Priest combat logic or add autonomous mouse control.

## Upgrade without reinstalling

1. Stop farming and end any ongoing demonstration session.
2. Open PriestBot from your existing desktop shortcut, click **Update from ZIP**, and select the v0.18 ZIP.
3. The updater preserves `config.json`, `.venv`, spell keybinds, the permanent desktop shortcut, all existing session recordings and models in `learning_data/`. The PriestBridge Lua addon is **unchanged**; no `/reload` is needed if already working.
4. In Learning Mode, enable **Record manual movement corrections** and **Record RMB mouse turns + W combinations** (both ON by default). Gameplay recording and candidate auto-training stay ON by default too.

## Record your natural movement

1. **Stop the combat bot**, then choose **Start/stop demonstration**.
2. Click into WoW. Hold **right mouse button and drag left or right** to turn; alternatively hold **W + RMB** and drag to run while turning. Release RMB after each turn. A quick RMB click without moving does not become a training label.
3. Continue recording until you have plenty of varied examples of turns and approaches, then stop the demonstration. The log reports total labels and `mouse turns` recorded.
4. For each usable RMB drag, the JSONL event stores the action (`mouse_turn_left`, `mouse_turn_right`, `move_forward_mouse_turn_left`, `move_forward_mouse_turn_right`), total `mouse_dx`, `mouse_dy`, pointer travel, length of drag, concurrently held movement keys, the scene **before** the drag and, if another frame was captured afterward, the scene **after**. Recordings are screenshots of the WoW client area and do not include other desktop windows.
5. Auto-training can now learn those **four new action categories**, alongside existing keyboard-only movement. The candidate report also lists typical displacement/duration for each mouse category as descriptive medians. The model **does not yet predict a continuous turn angle or directly control the mouse**.

## Important limits and troubleshooting

- **The RMB recorder listens only during a manually started demonstration, and accepts mouse motion only while WoW itself is the foreground program.** It discards an in-progress mouse drag when you switch to the browser or VS Code. It doesn't record other apps or ordinary mouse movement without RMB.
- Mouse movement is captured through Windows OS pointer events using `pynput`, **not through WoW's raw DirectInput/Raw Input stream**. Some WoW client configurations lock or recenter the cursor and expose no useful pointer deltas. If you make several visible turns but see `0 mouse turns` in the saved-session log, the OS isn't exposing motion; do not train on that missing data. That case requires a different raw-input capture approach, not tuning arbitrary model parameters.
- Pointer warps larger than 600 pixels per event, very tiny drags (under 12 net horizontal pixels), and abandoned/incomplete drags are rejected to avoid noisy training labels. Vertical-only turns aren't labeled yet.
- Samples use one snapshot shortly before the drag and, when available, one shortly after. Game orientation is **inferred from image differences, not measured as a ground-truth heading**. Avoid interpreting the number of pointer pixels as degrees rotated.
- Keep collecting examples across multiple independent sessions. Model training is still CPU-based and **candidate-only**; a held-out session evaluation and explicit approval are required even for read-only advice. Auto-training never deploys a model or changes PriestBot's movement/combat inputs.
- F9 emergency stop, dry-run-by-default, existing combat rules, foreground/background input modes, and telemetry safety gates are unchanged.

---

# PriestBot v0.17.0 — Learning Mode (local supervision + guarded evaluation)

**First release of learning infrastructure, not an autonomous self-improving navigation agent.** It preserves v0.16 targeting, movement limits, Mind Blast → Pain → wand, optional background PostMessage input, PriestBridge, and F9 stop. Trained models **do not replace the rule engine** and cannot control WoW in v0.17.

## Upgrade

1. Launch PriestBot using your existing permanent desktop shortcut. Stop the farming bot and any demonstration recording.
2. Click **Update from ZIP...** and choose the v0.17 release. Your existing `config.json`, `.venv`, spell keys, and desktop shortcut are retained. Your `learning_data` directory is also left untouched by subsequent ZIP upgrades.
3. PriestBridge is unchanged; no `/reload` is needed unless the installer reports it updated your AddOns folder.
4. The new **Learning Mode** section defaults to the requested toggles: gameplay recording ON, manual corrections ON, auto candidate training ON. All three are editable and saved. Existing live/dry-run protections remain unchanged.

## Record a supervised gameplay session

- Keep **Record game telemetry/screenshots** checked. Start PriestBot normally (dry-run first) and it automatically writes a timestamped session to `%LOCALAPPDATA%\PriestBot\learning_data\sessions\` if installed permanently.
- Each session contains `events.jsonl` (observations, bot decisions, reasons, cast/range/error signals), `summary.json` (counts and error totals), and compressed `frames/*.jpg` when WoW itself is the foreground application. The recorder samples **only the game client area** after verifying the foreground process is an allowed WoW executable. It never records the browser or Codex on another monitor. **While WoW is unfocused, numeric telemetry is recorded but screenshot recording pauses**; game must also be visible for PriestBridge.
- Screenshots may contain names, chat, and other game UI elements. The files stay local; no network uploads. You control retention: use **Open learning data** and delete sessions you don't want. Frequent recordings consume disk space; review the directory periodically.

## Teach it manually (imitation learning)

1. **Pause the combat bot**. Click **Demonstration keys** and match the movement keys to your actual WoW bindings. Defaults are `W` forward, `Left Arrow` turn left and `Right Arrow` turn right; the bot's own right-turn action binding is separate. Mouse turning is **not labeled** in this release.
2. Click **Start/stop demonstration** to start. Click back into WoW. Walk/turn to approach targets as you normally would, and correct mistakes; the app captures telemetry and small screenshots during gameplay and labels only the allowed movement keys while **WoW has focus**.
3. Click **Start/stop demonstration** again to stop and save. **Only manual correction key holds** become supervised training labels. Automated movement, attack decisions, and spell attempts are never treated as ground-truth demonstrations.
4. Create multiple sessions with varied terrain, lighting, mobs and camera positions. The first candidate needs at least **36 labeled key holds**, at least **8 of each learned action**, and at least **two distinct movement actions**. Try collecting 100+ examples across two or more sessions. Auto candidate training runs when a session ends; **Train candidate now** can also run it on demand.

## Evaluation and activation gate

- Candidates are small local CPU-trained image+telemetry **multiclass linear classifiers** (NumPy; no external service, no GPU or cloud dependency). This v0.17 baseline is intentionally inexpensive; it is not PPO, RL, world-model learning, or unsupervised learning.
- A candidate is evaluated only on **an entirely separate recording session** containing at least 12 labeled samples, with at least 24 training examples and classes represented. It must beat a majority-class baseline by at least five percentage points (and hit ≥65% accuracy), have macro-F1 ≥0.60, and ≥0.40 recall for each class appearing in the holdout. Training-set performance alone never qualifies.
- Click **View latest evaluation** for train/holdout size, per-class recall, accuracy, confusion matrix and eligibility. **Auto-training never activates a model**. Click **Approve advisory** and explicitly confirm *only if* it passes. Approved models emit occasional `ADVISORY ONLY: turn_left ...` log messages; **they never issue keyboard commands or alter combat decisions**.
- This evaluation measures imitation accuracy, **not actual XP/hour, collision avoidance, pathfinding, survival, or RL performance**. A later movement-controller release should require separate supervised in-game A/B tests before learned actions are enabled.

## Safety and troubleshooting

- All sessions start DRY RUN by default, and movement remains opt-in, bounded by the v0.16 limits. F9 still stops controls. A telemetry failure still pauses/halts keys according to the v0.14 guard.
- Capturing manual demonstrations requires working PriestBridge and WoW in the foreground. Because training uses screenshots, the bot must not be covered by other windows during demonstrations. If there aren't enough corrections, auto-training will log `Training skipped: Need ...`; no model is promoted.
- When the application closes during a demonstration, pending key holds are discarded; finish recordings using **Start/stop demonstration** so the session and auto-training complete cleanly.
- Models and sessions are local only. `learning_data/` is excluded from release ZIPs and retained by the updater. To reset learned advice, remove `learning_data/active_advisory.json` with the bot stopped; this does not erase recordings.

---

# PriestBot v0.16.0 — experimental walking and facing recovery

**This is a supervised, opt-in movement experiment for your permitted private server.** It retains v0.15 foreground/background modes, existing spell rotation, PriestBridge telemetry, ZIP updater, saved `.venv` and settings, and F9 panic stop.

### Upgrade through the existing desktop shortcut

1. Stop the bot, open **Update from ZIP**, and select the v0.16 ZIP. The existing `.venv`, `config.json`, spell assignments, WoW installation path and desktop shortcut are preserved.
2. The **PriestBridge addon changed** to recognize facing errors. Approve the AddOns update if prompted. In WoW run `/reload`. Type `/pb test facing`, then F6 to verify `spell_error=facing` and a changing event counter. Test a real wrong-facing Smite/Mind Blast if the private client permits it.
3. In **Configure spell keys**, set **Walk forward** to your real *Move Forward* key (normally `w`), and **Turn right** to your *Turn Right* key (normally right arrow). Set **Telemetry source = addon** and use **foreground input** for the initial walking tests. **Background movement has not been validated** and depends on whether your particular game client accepts held `PostMessage` keys.
4. Check **Experimental movement**; this feature is intentionally **OFF by default**. First test in **dry-run**: deliberately target a mob outside Mind Blast range and verify `WOULD move_forward`. For wrong facing, verify `WOULD turn_right`. Then supervise **one** real mob in live mode in a clear, safe area, with F9 ready.

### Behavior

- **New range error after an attempted spell** → hold the forward key for **0.45 seconds**, release, then probe with the normal attack. Maximum **six** forward steps per target (about 2.7 seconds of movement). If still out of range, **clear the target**. Do not assume movement succeeded from a sent key.
- **New facing error** → turn right **0.22 seconds**, release, retry casting. Maximum **ten** turning pulses per target. It is a bounded search, **not** directional navigation. Exact facing is unknown until the spell succeeds.
- **Line of sight blocked** → clear target; does **not** walk around obstacles or pathfind.
- **Low HP** → prioritize healing, not moving forward. Target changes, target death, the movement limits, telemetry loss, lost foreground focus, cancelled input or F9 all prevent further movement.
- Motion happens **only** on newly detected PriestBridge range/facing error events and only while an enemy target is alive. It does not chase after Tab targeting without a range error, blindly follow players, or navigate to spawn locations.

### Configuration (optional, edit `%LOCALAPPDATA%\PriestBot\config.json` with bot stopped)

```json
{
  "enable_movement": false,
  "approach_pulse_s": 0.45,
  "approach_max_pulses": 6,
  "turn_pulse_s": 0.22,
  "turn_max_pulses": 10,
  "movement_probe_delay_s": 0.25
}
```

These fields are examples, **not** the whole `config.json`. Existing values remain on upgrade. Keys are edited in the app, not in this snippet. Movement-key holds have a hard safety limit of 0.05–1.5 seconds each.

**Limitation:** Tab doesn't reveal the mob's actual bearing. If you are facing away from an out-of-range mob, short W steps can move you *farther away*. The bot stops after its limit rather than running indefinitely. Full reliable approach-and-face requires a directional source (e.g., trained nameplate/scene analysis or a permitted private-server telemetry extension). Avoid cliffs, water, other mobs, PvP zones and dangerous terrain for this first test. The addon and Python logic are not yet proven in-game for walking or facing.

---

# PriestBot v0.15.0 — optional background window input (private-server test build)

**New feature:** If WoW remains **visible and not minimized** on your main monitor, PriestBot can *attempt* to cast/target while you click VS Code or a browser on the second monitor. This is an experimental alternative to foreground-only `pydirectinput`.

### Upgrade using your permanent desktop shortcut

1. Pause the current bot. Open **PriestBot → Update from ZIP**, select this v0.15 ZIP, let the bot restart. It keeps `.venv`, `config.json`, spell bindings, and your existing PriestBridge addon. **No `/reload` needed** because Lua is unchanged.
2. Leave **Telemetry source = addon**. Set **Input method = background**. Save.
3. In WoW, keep the game in **windowed/borderless mode and fully visible** on the main monitor. Do not minimize it. PriestBridge must still be visible.
4. **Before live farming:** Click **Test background Tab (5s)** in PriestBot, immediately click your browser or VS Code on your second monitor, and watch the WoW target selection. The test posts **one** configured next-target key to the pinned WoW window after five seconds. If the target changes while the browser remains focused, this particular client has accepted the background key message. A log saying 'queued' alone is *not proof*.
5. If Tab works, enable live keys **only for a short supervised test**. F9 emergency-stops from either monitor. If Tab fails, switch **Input method = foreground**; background mode is not compatible with the client as currently configured.

### How the background mode works

- It uses the Win32 `PostMessageW` API with a **verified game HWND and process ID** and posts WM_KEYDOWN/WM_KEYUP messages, including Shift/Control/Alt combinations (e.g., `shift+e` for Shield). It does *not* use globally injected keys, automatically refocus WoW, modify the game client, or call private-server APIs.
- The existing PriestBridge → screen telemetry and v0.14 short-loss recovery remain in place. Because WoW stays visible, full-desktop `mss` capture can continue reading the marker while another monitor has focus. It will still fail closed if the game is obscured, hidden, minimized or telemetry is unreadable.
- Every action is logged as `POST ...` rather than `DO ...` because **successful Windows message posting is not confirmation the game executed it**. Successful spell telemetry is separate.
- It refuses ambiguous multiple WoW windows unless the intended one is currently focused when you start; binds to one window and rechecks HWND, PID and process name before commands. If the window changes/closes/minimizes, it stops rather than redirecting input.
- `foreground` remains the default for existing configurations. `background` requires addon telemetry and an operating F9 hotkey listener. Both input modes start in **dry-run** until you explicitly enable live keys for that session.
- Limitations: some WoW clients read keyboard state through DirectInput/Raw Input and ignore posted window messages when unfocused. It cannot be made reliable by changing `PostMessageW` alone. We have **not tested actual Win32 delivery inside your Forever client**; only simulations and code tests run here. Background rendering may also stop if the game is minimized or loses rendering while unfocused.

### Troubleshooting

- **`No visible WoW window found`**: keep the game window visible and not minimized; check the allowed `.exe` names.
- **`Multiple WoW windows`**: focus the intended WoW client and press F8 from inside it to select that instance.
- **`Window unavailable`**: reopen WoW and restart farming. The bot does not silently bind to a different process.
- **`Background Tab queued` but no target change**: verify Tab is actually bound to Target Nearest Enemy, targetable mobs are nearby, and retry with an unfocused browser. If still no action, your client probably ignores window messages while unfocused; use foreground mode.
- **Telemetry lost while using the browser**: ensure your second-monitor window does not cover the PriestBridge panel on the main monitor. The v0.14 failsafe still applies.

---

# PriestBot v0.14.0 — temporary telemetry recovery (Nov 5, 2026)

This update addresses a reported **live-input stop** shortly after a heal command:
`STOPPED: addon telemetry invalid: Found colored pixels but no valid PriestBridge marker.`
That error means **one screenshot could not be decoded**, not necessarily that the Lua addon failed or disappeared. The report by itself cannot establish whether a spell overlay, UI scaling, occlusion, or another transient render issue caused the failed screenshot.

### What changed

- **Marker search:** inspects every plausible magenta marker run, not every Nth magenta pixel. Large magenta spell effects can no longer cause the search to skip the real marker simply because the screenshot contains many magenta pixels.
- **Fail-closed short recovery:** at the *first* invalid addon frame, the program immediately **stops sending game inputs**. It tries capturing fresh frames; if two consecutive clean readings arrive within about **1.5 seconds**, it resumes and logs that recovery. Otherwise it stops, logs the last telemetry failure, and sounds an alarm. It never uses old HP, mana, or target values to choose new actions during the outage.
- This is deliberately conservative. It **does not** try to heal blindly or switch to manual screenshot telemetry during the outage. F9 emergency stop still works.
- Configuration fields (`config.json`), optional: `telemetry_grace_s` (default `1.5`) and `telemetry_recovery_frames` (default `2`). Do not increase the grace period for unattended play: longer delays mean longer periods without reliable health monitoring.
- PriestBridge addon Lua and spell rotation are unchanged from v0.13. The fix is in the Python application.

### Install and test

1. Pause PriestBot, click **Update from ZIP**, and select this v0.14 ZIP. Your permanent shortcut, virtual environment, settings and keybindings are preserved.
2. No `/reload` should be required because the addon code is unchanged.
3. With WoW visible, press F6 to verify telemetry. Run in **dry-run** first, then try one mob supervised in live mode.
4. If you see `Telemetry lost...` followed by `Telemetry restored...`, the transient recovery worked. If it remains invalid past the recovery window, expect `STOPPED: addon telemetry ...` and an alert; investigate whether the panel is obscured, WoW is in exclusive fullscreen, UI is hidden, or another window is covering it. The bot deliberately won't continue blind.

**Validation:** 439 Python tests passed, 2 graphical tests skipped, including a new test with bright-magenta noise and tests for consecutive recovery frames, timeouts and invalid markers. This change still requires live-client validation.

---

# PriestBot v0.13.0 — single-start wand, healing retry guard (Nov 5, 2026)

This release addresses a LIVE INPUT issue reported after four mobs: the bot logged two Shoot inputs on every pull (an immediate attempt during Pain's GCD, then an unconditional retry ~1.6 seconds later). Some wand macros can re-trigger or delay the first wand swing when pressed repeatedly. The bot now sends exactly **one Shoot keypress after the estimated Pain global cooldown**; it does not blindly issue a second press. This is a deliberate change from the v0.12 "immediate attempt + retry" behavior. It does **not** add extra waiting beyond the GCD (which already limits when Shoot can successfully start).

**Recommended wand macro** (bind this to the key configured for Wand):

```text
#showtooltip Shoot
/cast !Shoot
```

Avoid the user's former two-step `/castsequence reset=2 !Shoot, !Shoot` macro; we no longer need its cast-sequence state. If the simple macro behaves unexpectedly on your private client, try binding the Shoot spell directly and report the result.

**Other change:** between-mob healing attempts have a 4-second minimum spacing instead of spamming Heal every 1.7 seconds while HP is still below 74%. The bot still monitors health continuously and uses its existing in-combat healing logic. The extra interval is configurable as `between_heal_retry_s` in `config.json`.

### Update your permanent installation

1. Pause PriestBot and use **Update from ZIP** in your desktop application; select this v0.13 ZIP without extracting it.
2. The updater keeps your `.venv`, config, assigned spell keys, and permanent shortcut. PriestBridge is unchanged from v0.12; WoW `/reload` is only needed if the updater reports an addon change.
3. Replace the in-game wand macro with the simple `/cast !Shoot` version above. Ensure the bot's **Wand** keybind points to that slot.
4. Test one mob in dry-run, then one mob supervised in LIVE INPUT. Look for exactly **one** `DO wand - Starting wand once after Pain GCD` after each Pain. If no wand shot actually starts, disable live input and share the log, rather than letting it repeat indefinitely.

**Testing:** 433 Python automated tests passed, 2 display-dependent tests skipped. The Python+Lua client integration for this change has not yet been verified in-game. The addon and the targeting, buff, and error logic are otherwise unchanged.

---

# PriestBot v0.12.0 — reliable Pain aura fallback (Nov 5, 2026)

This release fixes repeated `WOULD pain` decisions when Shadow Word: Pain is visibly on the target but `/pb auras` reports `pain=absent`.

**Why it happened:** In modern combat-restricted WoW clients, `AuraUtil.FindAuraByName` can return `nil` even for an active aura. v0.11.2 treated `nil` as `absent`, causing the bot to retry Pain every ~2.6 seconds despite confirmed cast events.

**What changed:**
- PriestBridge now reports `unknown` when its name-based aura lookup returns `nil`. After a recognized successful Pain or Shield cast, it reports `estimated` while the respective timer is active; it does not claim to have verified the aura.
- Python honors a **confirmed Pain cast** for its configured approximate 18-second duration even if an older addon sends a misleading `absent` status. The timer resets on target change and does not imply the debuff cannot be resisted, dispelled, or fall off early.
- Shield keeps the existing early-absorption/Weakened Soul behavior for explicit `absent` readings from older addons. With the updated addon, restricted lookups instead produce `unknown`/`estimated`.
- New installations default to **Telemetry source: addon**. Existing saved selections remain intact.
- All keybindings, Mind Blast → Pain → wand rotation, windowed foreground control, updater and permanent shortcut remain as before.

## Update through your existing v0.11.2 desktop installation

1. Close or pause the bot. Click **Update from ZIP** and choose this release ZIP, without extracting it.
2. Allow the updater to install the new PriestBridge addon into the saved WoW AddOns folder, and then type `/reload` in WoW.
3. Cast Shadow Word: Pain on a fresh target **manually**, and while it is active, enter `/pb auras`. Expect `pain=estimated` (or `present` if your client returns readable aura data). `unknown` after the estimate expires is normal; `absent` from the new addon indicates the old file may still be installed.
4. Press F6 in PriestBot with WoW visible. In **dry-run** mode, verify `last_success=pain` and a changing success counter when you apply the spell. After confirmation, you should no longer see `WOULD pain` every 2–3 seconds on that same target. It may attempt again near the estimated 18-second expiration.
5. Keep dry-run enabled for the first test. This package has automated and simulated verification, **not a live-game validation**.

**Limitations:** The timer is an estimate, not a guaranteed aura reading. Target switches reset Pain tracking. A cast-success event may be missed, and repeated events can wrap a 4-bit counter; the existing retry and combat-stall safeguards still apply. False positives from casts onto unrelated units remain possible. No navigation or looting has been added.

---

# v0.11.2 – Telemetry counter parsing fix

This release makes v0.8 telemetry counter decoding more robust against mild render scaling and adjacent-pixel contamination. It samples an interior 3–7 pixel-wide patch rather than a single pixel for each success/target bit; it still stops safely if the colors are invalid. When it stops, the log now names the counter, bit, screen coordinate, RGB value and scale. The addon protocol is unchanged, so `/reload` is not required if v0.11.1 PriestBridge is already working. Install through **Update from ZIP**. If it still fails, press F6 while WoW is visible and share the exact new error, which will identify the bad bit.

## v0.11.1 hotfix: PriestBridge startup syntax error

Fixes the Lua parser error `line 175: end expected near return` that prevented the addon from loading in v0.11.0. No changes to spell rotations or keybinds. Use **Update from ZIP** in PriestBot, then **/reload** in WoW. If addon replacement requires administrator permission, approve UAC.

## v0.11: Modifier keybindings

The **Configure spell keys** window now accepts single keys (`e`, `3`, `tab`) and modifier combinations (`shift+e`, `ctrl+1`, `alt+q`, `ctrl+shift+r`). You can also type `shift - e`; the app normalizes it to `shift+e`. The configured binding must match the in-game spell or macro binding exactly. For example, bind Power Word: Shield to Shift+E in WoW, then enter `shift+e` for Shield in PriestBot. Every action sends a single keypress with modifiers held just for that action; no key is left held down. F6–F9 (with or without modifiers) and dangerous operating-system shortcuts are reserved. Test in DRY RUN, then with live input while observing your Priest.

**Upgrade:** Launch your existing desktop shortcut, choose **Update from ZIP**, and select `priest_foreground_bot_v0.11_modifier_keys.zip` without extracting it. Your `.venv`, configuration, keys, and shortcut are preserved. The ZIP includes a version-labeled PriestBridge, but its Lua behavior is unchanged, so there is no new addon calibration requirement. If the updater replaces it, use `/reload` inside WoW.

**Example:** In WoW, set Power Word: Shield (or its self-cast macro) to Shift+E. In PriestBot, click **Configure spell keys** and enter `shift+e` for **Power Word: Shield**. Save. In dry-run mode, confirm the action log; then test the new binding in one supervised live fight.

# PriestBot v0.10 — Mind Blast opener + fast wand rotation

**New rotation profile:** `mind_blast_wand` opens **each new target** with Mind Blast, then casts Shadow Word: Pain on the next scan after Mind Blast completes, then starts wanding on the next scan. There is **no arbitrary 1.7-second delay** inserted between these spells. The bot still respects actual cast-state telemetry and the game's global cooldown. Its `!Shoot` retry is scheduled approximately 1.6 seconds after Pain because Shoot can be ignored during GCD.

Mind Blast is a 1.5-second cast with an 8-second base cooldown in WoW Forever. The bot tracks successful Mind Blast casts and **waits for its cooldown before opening another target** (you can adjust `mind_blast_cooldown_s` in `config.json` if you have Improved Mind Blast). If mana is too low, it skips Mind Blast and falls through to Pain/wand instead. Healing and Shield, when enabled, have survival priority.

## Update your permanent v0.9 installation (no setup or batch files)

1. Download the new `priest_foreground_bot_v0.10_mind_blast_opener.zip` without extracting it.
2. Open PriestBot with the **existing desktop shortcut**, make sure it is paused, and select **Update from ZIP...**.
3. Select the v0.10 ZIP. The updater preserves `.venv`, your config/keybindings, and the desktop shortcut. It can replace `PriestBridge` in your configured Forever AddOns folder (Windows might request administrator approval).
4. Restart / reload WoW with `/reload` after the addon is replaced.
5. Open the updated bot: set **Main damage spell** to **`mind_blast_wand`** and leave **Shadow Word: Pain** enabled. Open **Configure spell keys** and confirm the Mind Blast, Pain and wand keys.
6. With the bot paused, test `/pb test mindblast` in WoW, then **F6** in the app: `last_success=mind_blast` should appear. Then test a **real Mind Blast** for an incremented `success_seq` before enabling live inputs.

**Default keybinds:** Mind Blast `8`, Pain `3`, Shoot / wand `7`, heal `2`, Shield `1` (all configurable). An older custom binding already using `8` is preserved; the upgrade assigns an unused default to Mind Blast instead. You do **not** need to replace Smite's existing binding.

### Recommended in-game macros

Mind Blast (assign to your configured Mind Blast key):

```text
#showtooltip Mind Blast
/cast [harm,nodead] Mind Blast
```

Pain:

```text
#showtooltip Shadow Word: Pain
/cast [harm,nodead] Shadow Word: Pain
```

Wand (important: use `!Shoot`):

```text
#showtooltip Shoot
/cast !Shoot
```

**Limitations:** This profile casts Mind Blast only once per target, not again as soon as its cooldown finishes while wanding. The bot uses confirmed casts from PriestBridge where available, with a conservative 2.1-second fallback if the event is missed. No UI automation is guaranteed to function unchanged on every private client. The initial live fight must be tested with supervision; the app still starts in dry-run mode.

---

# PriestBot v0.9 — permanent install and one-click local updates

**What's new:** a permanent Windows installation, an automatically created **PriestBot** desktop shortcut, updates from a local ZIP in the app, automatic PriestBridge installation (only when its files change), and preservation of existing spell bindings, `config.json`, and `.venv`. v0.8 game logic and addon telemetry remain unchanged. Designed for your private test server where automation is permitted; it has not been live-tested on your particular Windows machine.

## Install v0.9 ONCE (migrate from v0.8)

1. **Close the running v0.8 bot.** Download and extract this ZIP into a temporary folder.
2. Double-click **`install_windows.bat`** once. Python 3.10+ must already be available (as with previous versions).
3. If prompted about old settings, click **Yes**, then select the **`config.json` from your old v0.8 bot folder**. This is a one-time migration; it imports your spell keybindings, calibration, and rotation configuration. If you never customized settings, choose No.
4. The installer creates a permanent installation in **`%LOCALAPPDATA%\PriestBot`** (normally `C:\Users\<you>\AppData\Local\PriestBot`). It creates or reuses `.venv`; installs packages only if needed; and creates **PriestBot.lnk** on the actual Windows Desktop (including OneDrive-redirected desktops).
5. It installs/updates the bundled PriestBridge `.lua` and `.toc` in your WoW folder. The configured default is precisely:

   `C:\Program Files (x86)\World of Warcraft\_forever_\Interface\AddOns`

   If Windows protects `Program Files (x86)`, an administrator-permission **UAC** prompt may appear. Approval is only needed to update the addon, not to install the bot. If you decline, the Python app can still run, and **Install / repair PriestBridge** retries later.
6. The app opens automatically. Type **`/reload`** in WoW if the addon was updated. Begin in **dry-run mode** and press **F6** to verify your v0.8 aura, casting and health telemetry.

**After this initial install, use the PriestBot desktop shortcut every time.** You do not need to run setup or any BAT file for regular use.

## For ALL subsequent updates (v0.10 and later)

1. Download the ZIP of the new release; **do not extract it**.
2. Open **PriestBot** using the permanent desktop shortcut; pause the bot.
3. Click **Update from ZIP...** and choose the downloaded ZIP.
4. Confirm. PriestBot closes, applies the new files, preserves `.venv` and `config.json`, installs the addon if it changed (UAC only if needed), then **reopens automatically**.
5. If the addon changed, use **`/reload`** in WoW. The GUI shows the result of the update.

The update is **user-initiated and offline**. There is no network auto-download or unattended background installation. Install only release ZIPs you trust. The updater validates archive paths/sizes and saves backups in `backups/`, but it does **not** digitally authenticate third-party ZIP contents.

### Other new buttons

- **Install / repair PriestBridge:** Retry a blocked addon update without reinstalling Python; confirms your configured AddOns path.
- **Change WoW AddOns folder:** Choose the `Interface\AddOns` folder if you move the game later. This only changes saved settings; click Install / repair to apply it.
- **Recreate desktop shortcut:** Restores the desktop icon if it was moved or deleted.

### Files intentionally preserved across upgrades

`%LOCALAPPDATA%\PriestBot\config.json` (spells/keybindings, rotation and calibration), `.venv` (Python environment), `install_settings.json` (game addon path), `update.log`, previous backups, and your existing desktop shortcut. Addon updates replace **only** `PriestBridge.lua` and `PriestBridge.toc` within `PriestBridge`; other WoW addons and any other files in that directory remain untouched.

**Failure recovery:** If an upgrade fails, the updater attempts to restore any previously replaced program files, logs the failure in `update.log`, and relaunches the installed app when possible. A dependency installation failure may still require manual repair. If you declined addon UAC, the Python upgrade can complete independently and mark the addon update pending.

---

# Priest Foreground Farmer v0.8 — aura-aware rotation and decision dashboard

Windows prototype for **permitted, private-server automation**. Sends ordinary keystrokes only when the allowed WoW executable is the foreground application. No navigation, looting, background control, injection, or game-memory access. **v0.7 health/mana/target telemetry, range/LoS event and casting indicators were tested by the user on their private client. v0.8 aura and successful-cast features remain untested in their client.**



## NEW v0.8: confirmed spell casts, aura estimates and live dashboard

**This is a client + addon update.** Replace **both** `PriestBridge.lua` and `PriestBridge.toc` inside your existing `Interface/AddOns/PriestBridge/` folder with the v0.8 files, then `/reload`. Keep the entire telemetry panel unobstructed; v0.8 adds a *fourth, narrow status row* **underneath** the three existing bars. The original v0.7 bar coordinates and casting/error indicators have not moved.

1. Close the old Python bot and extract this ZIP to a new directory.
2. Copy your working **v0.7 `config.json`** into the new directory to keep keybindings, spells, calibration and telemetry source. The app always starts in **DRY RUN**, even if the copied config previously enabled live keys. `Config.from_dict` fills in new v0.8 defaults. Alternatively start fresh, select **addon** as the telemetry source, and configure bindings.
3. Install the included **v0.8** PriestBridge addon, reload WoW, and run `run_windows.bat`. If needed, run `setup_windows.bat` once in the extracted directory.
4. With the bot paused, press **F6** in WoW. Verify the log includes `Shield=...`, `Pain=...`, `last_success=...`, `success_seq=...`, and `target_seq=...`. If F6 says **no v0.8 aura/success telemetry**, you are still running an older addon or `/pb signals off` is active.
5. In WoW, `/pb test pain` simulates a successful Pain cast, and `/pb test shield` simulates a Shield cast. Press F6 immediately afterward: `success_seq` should advance and the last-success indicator change. `/pb test target` simulates a target change (also increments `target_seq`). These **test commands are synthetic signals**, not evidence of a real spell succeeding.
6. **Real-client test:** Cast Shadow Word: Pain manually on a real enemy, then quickly press F6. `last_success=pain` with an increased `success_seq` confirms `UNIT_SPELLCAST_SUCCEEDED` is usable for your Priest. Repeat with Smite and, once trained, Shield. Use `/pb auras` outside combat to inspect the aura reader's state.
7. Start with **DRY RUN**. Watch the **Live decision dashboard** and ensure Pain isn't reapplied unnecessarily and that a different target receives fresh treatment. Only enable live key presses once these signals behave correctly.

### New behavior

| Signal | Behavior |
|---|---|
| Shield present (verified) | Do not attempt another Shield |
| Pain present on current target (verified) | Do not recast Pain |
| Aura data restricted in combat | Track **estimated** state from confirmed `UNIT_SPELLCAST_SUCCEEDED`; do not pretend secret data was directly read |
| Confirmed Power Word: Shield | Estimate a maximum 30-second duration, and enforce a minimum 15-second reapplication lockout (Weakened Soul) after the confirmed cast |
| Confirmed Shadow Word: Pain | Estimate 18 seconds remaining; never carry that estimate over to a new target |
| Confirmed Smite | Permit the next Smite shortly after casting actually finishes, instead of always waiting the full fallback 2.7 seconds |
| Unknown spell status | Fall back to conservative v0.7 timers and health/error monitoring |
| Missing/restricted addon data | The original three bars are still required; corrupt telemetry stops the bot. Old addon versions can fall back to timers, but v0.8 signals are unavailable |

**Aura states:** `present` = name-based query returned a readable aura; `absent` = readable query found no matching aura; `estimated` = inferred from a successful cast with an assumed duration; `unknown` = unavailable/secret. With restricted auras, an early Shield absorption, dispel, mob death, or resist might not be reflected in an estimate. A name-based target Pain query may also detect another Priest's debuff; these are limitations of the bridge, **not proof** of your own active debuff. Spell-event counters are four bits and can wrap if more than 15 events happen between reads.

**Optional custom macros** (assign each to the configured action key; direct spell bindings also work):

Self-heal (key `2`):

```text
#showtooltip Lesser Heal
/cast [@player] Lesser Heal
```

Pain (key `3`):

```text
#showtooltip Shadow Word: Pain
/cast [harm,nodead] Shadow Word: Pain
```

Smite (key `4`):

```text
#showtooltip Smite
/cast [harm,nodead] Smite
```

Shield once learned (key `1`):

```text
#showtooltip Power Word: Shield
/cast [@player] Power Word: Shield
```

Wand when obtained (key `7`):

```text
#showtooltip Shoot
/cast !Shoot
```

Macros do **not** automatically chain casts; Python still sends each key. If your private client uses different conditionals or spell names, adjust the macro accordingly. All keys remain editable using **Configure spell keys** in the GUI.

**No guaranteed unattended farming:** This remains stationary Tab targeting with no pathfinding or looting. It may fail against the same unreachable target multiple times and eventually stop. F9 is an emergency stop; the app refuses to issue new keys when WoW is not the foreground process. No game-memory access or anti-detection mechanisms are used. Keep supervising initial live tests.

**Testing:** The pure decision logic and synthetic pixel telemetry decode are tested on the developer's machine, and the Tk UI was opened in a virtual display. The v0.8 Lua addon, aura visibility, and real spell-success events **have not** been tested on your actual private client. No Lua interpreter/client was available for an end-to-end run.

---

## v0.7: Spell casting and range/line-of-sight signals

The **same small PriestBridge status panel** now includes an optional top-row
status strip. Python reads this strip along with the existing health/mana/target
bars. **Do not overwrite v0.7 with your old addon folder:** copy the updated
`addons\PriestBridge` folder into the client's `Interface\AddOns` folder
(replace existing files) and type `/reload` in WoW. The `.toc` version is 0.7.

The new signals are intentionally conservative:

- **Casting:** Unit spellcast start/end events set a green/gray indicator. When
  casting is reported, Python avoids issuing a new spell key until the cast ends.
- **Out of range / line of sight:** A recognized `UI_ERROR_MESSAGE` flashes an
  orange or purple indicator, respectively. If the bot *just attempted an
  offensive spell* on a live target, it clears that target immediately instead
  of waiting 13 seconds. It stays stationary (no auto-navigation).
- **Other cast failed:** A red indicator and event counter are logged for
  diagnosis. Without a specific failure reason, the bot does not assume it
  should clear its current target.
- The original **13-second no-damage timeout remains a fallback** if the
  server does not produce the relevant events or the addon cannot read them.
- Signals are *events*, not proof that a specific keypress caused an error;
  only recent errors tied to attempted offensive actions prompt a target skip.
  Rapid sequences of 16 or more events between screenshot scans can overflow
  the four-bit counter; use these as hints, not guarantees.

### Verify the status strip before enabling live keys

1. Run `setup_windows.bat` once in the new folder if necessary. Copy your
   existing `config.json` from v0.6 to preserve spell keys and settings.
2. Replace the addon folder and type `/reload` in WoW. The health, mana, and
   target bars should look identical. New small squares appear above them.
3. Set telemetry source to `addon`. With bot **paused**, use `F6`; the log
   should now include `casting=False`, `spell_error=none`, and `event_seq=0`
   (or another number). If it says `legacy v0.6 addon`, WoW is still using
   the old Lua file, or `/pb signals off` is active.
4. While in WoW, type `/pb test range`, then immediately press `F6`: the log
   should report `spell_error=range`. `/pb test los` and `/pb test failed`
   exercise the other two categories. Each indication expires after ~2.5s.
   `/pb test cast` toggles the casting indicator for up to eight seconds.
5. Start the Python bot in **DRY RUN** to inspect state transitions. Then
   test an actual out-of-range Smite or Shadow Word: Pain and check whether
   the log reports the error. Only enable real inputs after you verify the
   response in your private client's build.

Use `/pb signals off` to disable the new strip if your client produces Lua
errors or unreliable spell events. The three native status bars continue to
work; Python automatically falls back to the old detection/timers. Use
`/pb signals on` to restore them.

**Limitations:** The Lua addon cannot call protected functions to cast or
navigate. This is *still a screen-pixel bridge*, not a backend/network API.
Private clients may rename, suppress, or restrict spell events, and API
behavior under combat secrecy may differ from test assumptions. The v0.7 spell signals were confirmed working by the user on their private
client; the new v0.8 confirmation and aura signals still require live tests.

## v0.6: client-side PriestBridge status bars (retained)

This release supports two sensor modes in the GUI: **addon** (recommended on compatible clients) and **manual** (previous v0.5 screenshot boxes). The addon is **display-only**; it does not issue game actions or access memory/files/network. WoW's native Lua functions update three standardized status bars, and Python measures their on-screen fill. This is still visual detection, but without repeated manual calibration. It does **not** provide a server API or raw character-state packets.

### Install the addon

1. In the extracted bot folder, find `addons\PriestBridge` with `PriestBridge.toc` and `PriestBridge.lua` inside.
2. Copy the entire **PriestBridge** folder to your *private server client's* `Interface\AddOns` directory. The actual client path varies; use the directory that already contains your other addon folders. Example: `...\World of Warcraft\_classic_beta_\Interface\AddOns\PriestBridge\PriestBridge.toc` (this beta path is only an example).
3. Relaunch or `/reload` in WoW; enable **PriestBridge** at the character screen if necessary. If it is marked out of date, check your private client's interface version. The supplied `.toc` targets the reported Forever beta interface `16001`; your client might be different.
4. A small three-color marker (magenta, cyan, yellow) above **green HP**, **blue mana**, and **red target HP** bars should appear near the upper-left of the WoW window. Keep that entire panel visible and unobstructed. Use `/pb show` to restore it or `/pb hide` to turn it off.
5. Run the Python app, select **Telemetry source → addon**, and save. With WoW visible, press **F6** to test the addon. Watch the displayed HP, mana, and target HP while these values actually change. **Do this in DRY RUN first**, with all input disabled.
6. If addon data fails to render or reads incorrectly, switch to `manual` and use the existing F7 box-calibration workflow instead. Do not enable live control on unverified telemetry.

### Technical limits

- WoW Forever inherits restricted/secret combat values from the modern addon API. The addon **never compares, formats, or performs math on secret health/mana**. It passes native values straight into `StatusBar:SetValue`/`SetMinMaxValues` in a protected `pcall`. Python measures their displayed fill.
- The bar protocol is **three 160×12 logical-pixel bars**, separated by 8 logical pixels, under colored marker squares. Python finds the signature anywhere on the full virtual desktop and accounts for Windows/UI scale in the pixel decoder. Overlays, gamma/contrast settings, special graphics filters, and unusual UI scales may still break detection.
- The v0.7 addon exports basic casting state and range/line-of-sight/failed hints, not complete cast-success, active buffs, or debuffs. The bot retains the old timers and 13-second no-damage recovery behavior. Those improvements require separate client-side compatibility tests.
- If Python cannot verify the marker or any of the three expected bars, the run **stops instead of issuing more keys**. Starting the app remains DRY RUN by default in a fresh folder.
- **F6** tests addon telemetry, **F7** opens manual screenshot calibration, **F8** starts/pauses, and **F9** stops. F6–F9 cannot be assigned to spells.
- The addon is not verified on your live private-client build. Tests use synthetic rendered panels at multiple display scales; the client could reject some Lua calls. No game executable patching, injection, network interception, or memory access is required.

## What's new in v0.4

- **Configure spell keys** button on the main window: map Shield, Heal/Lesser Heal, Shadow Word: Pain, Smite, wand, melee, drinking, next target, and clear target to any supported key or modifier combination. Saves directly to `config.json`. No Python editing needed.
- Keybinding validation: no duplicate bindings, unsupported combinations, unsafe OS shortcuts, or F6/F7/F8/F9 (reserved controls).
- **Auto suggest bars** button inside the screenshot calibrator, which searches for horizontal green/blue/red bars and proposes rectangles for player HP, player mana, and target HP. Detection is deliberately conservative and may return only 0–2 bars.
- **Preview screenshot readings** button to see estimated HP/mana/target percentages from your proposed boxes before saving.
- Automatic suggestions are **never saved automatically**. Inspect at 400% zoom, redraw or resize incorrect/partial boxes, and press **Save all 3 bars** yourself.
- Suggestions are most accurate when your character's HP, mana, and the selected hostile target's HP are close to **100%**. The algorithm detects colored *fill*, which may not span the full bar when HP is depleted. The resulting box must include the full track, including the unfilled region, to read percentages properly during gameplay.
- Previously saved boxes are preserved: auto suggestion fills only missing boxes and doesn't silently override manual work.

## Existing calibration improvements from v0.3

- **Zoomable calibration window**: scroll-wheel zoom centered on your pointer (up to 1600%), plus `+`, `−`, `Fit`, `100%`, and `400%` buttons. The screenshot is no longer shrunk to a fixed, blurry thumbnail.
- **Pan around a zoomed screenshot** with right- or middle-mouse drag; draw boxes with left-drag. Three individually selectable boxes are overlaid in different colors.
- **Pixel-accurate coordinates**: the boxes are stored in the *original screenshot* coordinate system, not scaled-up display pixels. Windows multi-monitor offsets (including negative coordinates) are preserved.
- **Fine-tuning**: select a box and use arrow keys to move it one source pixel or Shift+arrow to adjust its right/bottom edge. Undo with Ctrl+Z. You can redraw any box, clear it, and inspect all three before clicking Save.
- **Recalibration**: previously saved boxes are loaded onto the new screenshot (when they still fit), so you can refine them instead of redrawing all three.
- **Viewport-only rendering**: zooming into a 4K/multi-monitor image does not allocate a giant full-size enlarged screenshot.

## Other features retained from v0.2

- **Level 5 defaults**: cast Shadow Word: Pain once on each new target, repeat Smite, use Lesser Heal when below 45% HP, and begin melee attacks if mana falls below 30%.
- **Spell controls in the GUI**: select the main damage type (`smite`, `wand`, `melee`); enable/disable Shield, Pain, healing, or melee fallback. By default **Shield is OFF** until level 6.
- At low mana between pulls, wait for mana regeneration instead of stopping outright (optional water consumption can be enabled).
- Keys are configurable using **Configure spell keys** in the GUI (or manually in `config.json`); defaults are listed below.
- Includes automated tests for the new level-5 rotation and old-config migration.

## Upgrading from v0.3

Extract this ZIP to a **new** folder. If you want to keep your prior customizations, copy `config.json` from your old folder into the new folder, then use **Configure spell keys** to review the bindings. You can copy `.venv` from the earlier folder or run `setup_windows.bat` again to create a new virtual environment. The ZIP deliberately excludes `.venv` and personal config files.

## Setup

1. Install Python 3.10+ for Windows. Extract ZIP and run `setup_windows.bat`, then `run_windows.bat`.
2. In the game, create the macros below with `/macro`. Place each macro on an action-bar slot, then configure the corresponding key in the bot UI. Confirm the commands work **manually** on your private server before using the bot.
3. In either mode, click **Configure spell keys** and match the keys in WoW. For **addon** telemetry, follow the v0.6 instructions above and skip F7 box calibration. For **manual** telemetry, keep HP/mana/target bars visible, press **F7**, adjust the three boxes, preview the readings, and save them.
4. Select **smite** as Main damage spell; **enable Pain and Lesser Heal**, and **disable Shield** at level 5. Optionally enable melee fallback; it is ON by default.
5. Press **F8** to try the **DRY RUN** (doesn't press keys) first. Review detected HP, mana and target percentages. **Only after validating the readings** check *Enable real key presses* and press **F8** again.
6. **F9** emergency-stop requests immediate cessation of input. Changing the window focus also pauses inputs.


## Calibrating accurately (v0.4)

1. With WoW foreground, target a **living enemy with full health**, heal your character and refill mana if possible, then press **F7**. Avoid using the *Calibrate from screenshot* GUI button when WoW is behind other windows, because it captures whatever is currently visible.
2. Optionally click **Auto suggest bars**. Suggestions appear as colored rectangles. If any suggestion is missing, misplaced, or spans only the filled part, select that bar and redraw it using the mouse. Zoom to 200–400%, right-drag to pan, and draw a rectangle *inside* the bar track avoiding borders, icons, and text. Cover the **full width of the bar**, even when partially empty.
3. Repeat for **Your MANA bar** and **Enemy TARGET health bar**. Each selected bar remains visible in its own outline color. Use the radio buttons to redraw or adjust a previous selection.
4. At high zoom, **arrow keys** nudge the selected bar by one original pixel; **Shift+arrow** changes its width/height at the right/bottom edge. Ctrl+Z undoes the latest change.
5. Click **Preview screenshot readings** to check estimated percentages from the captured screenshot, then **Save all 3 bars**. Saved values refer to the *actual desktop pixel coordinates*, so zoom doesn't change the bot's readings. F8 dry-run should show reasonable HP, mana and target percentages.

Mouse wheel zooms around your pointer; `Fit` shows the entire capture; `100%` means one displayed pixel per screenshot pixel; `400%` provides pixel-level precision. Multi-monitor setups may have negative desktop X/Y values—this is expected. If you change UI scale, window placement, resolution, or move the bars, **press F7 and recalibrate**.

**Note:** Zoom improves where the detector reads. It doesn't fix the existing color-based filled-bar heuristic, and a screenshot with a partially filled bar may make the fill fraction misleading if you select only the filled part. Always select the full interior bar track.

## Configurable spell keys — level 5

| Action | Key | In-game macro / action bar |
| --- | --- | --- |
| Self-heal | `2` | `/cast [@player] Lesser Heal` |
| Shadow Word: Pain | `3` | `/cast [harm,nodead] Shadow Word: Pain` |
| Smite (filler) | `4` | `/cast [harm,nodead] Smite` |
| Melee fallback | `6` | `/startattack` |
| Target nearest enemy | `Tab` | Normal WoW keybind |
| Clear target | `Esc` | Normal WoW keybind |

Open **Configure spell keys** on the bot main screen to change any of these. Each action may use a single key (`e`) or one discrete modifier chord (`shift+e`, `ctrl+1`, `alt+q`, `ctrl+shift+r`) matching the in-game action-bar binding. F6, F7, F8 and F9 are reserved for addon test/calibration/start/stop, even with modifiers. Duplicate bindings are rejected. Pause the bot to edit bindings.

Other available keys for later levels:

| Action | Key | Macro / action bar |
| --- | --- | --- |
| Power Word: Shield (level 6+) | `1` | `/cast [@player] Power Word: Shield` |
| Water (optional) | `5` | Drag a stack of usable water to slot 5 |
| Wand (once obtained) | `7` | `/cast !Shoot` |

**Macro compatibility differs between private servers and client versions.** If `[@player]` or `[harm,nodead]` is not supported, adjust these macros for that server. You may also bind a direct spell instead of a macro when the target is correct; self-heal then needs a reliable self-cast binding.

## Customize the rotation

The GUI has a **Main damage spell** dropdown (`smite`, `wand`, `melee`) and checkboxes for Shield, Shadow Word: Pain, Lesser Heal, and Melee when OOM. Save changes before starting a new run. The optional water switch is OFF by default.

You can also edit `config.json` (generated on saving options). The key editor is recommended because it validates duplicate and reserved keys. Restart the application after editing it by hand. For example, these are the level-5 defaults:

```json
{
  "main_damage": "smite",
  "use_shield": false,
  "use_pain": true,
  "use_heal": true,
  "melee_when_oom": true,
  "heal_below": 0.45,
  "smite_interval_s": 2.7,
  "smite_mana_min": 0.30,
  "keys": {
    "heal": "2",
    "pain": "3",
    "smite": "4",
    "melee": "6"
  }
}
```

This is a *partial example*, not an additional file to place beside the program. The actual config contains other fields for health-bar calibration, process names, keys, and safety timers. If bringing an older v0.1 `config.json`, keys are merged and its old wand binding on `4` is remapped to `7` when Smite is introduced.

- **At level 6:** enable Shield in the GUI after training it and binding its macro to `1`.
- **Once you get a wand:** switch Main damage spell to `wand`, bind the Shoot macro to `7`, and optionally leave Pain/Shield/Heal enabled.
- **Healing spell changes:** update the macro on key `2` to the healing spell you actually know; the bot uses the same `heal` action.
- Timing and mana thresholds are heuristic. The program does **not** know actual spell costs, debuff duration, casting success, exact mana cost or cooldowns. Tune it after observing behavior in dry-run/live tests. You may change action keys and presets, but adding entirely new spell types to the decision engine still requires code changes.

## Bar detector: what to expect

- Detection is **assistive**, not a replacement for review. It doesn't recognize Blizzard UI frames semantically: it finds colored horizontal shapes and applies positional heuristics. Colored addons, UI skins and nameplates may be misidentified.
- Full bar **track** detection is not yet available. The tool often selects only the currently colored section. Check box width manually and calibrate while all three bars are near 100%.
- Screenshot preview reports readings from the **saved screenshot**, not live-game readings. After saving, use F8 **DRY RUN** and verify the continuously displayed percentages while your HP/mana/target HP actually change before enabling live input.
- Keep the manual zoom/pan editor as a fallback. No suggested boxes are applied to the main bot until you click **Save all 3 bars**.

## Known limitations

- Foreground game only. Switching to another application stops sending inputs. It cannot type in Codex simultaneously on the same desktop while controlling WoW.
- Stationary Tab-targeting only. A mob that spawns outside spell range may cause a target timeout; the bot has no pathfinding or movement.
- Screen bar detection is heuristic and vulnerable to UI changes/overlays; only use after validating measured percentages.
- The bot now has optional event-based spell failure/LoS and casting-state hints, but cannot reliably detect all failures, buffs/debuffs, trainer spells, or enemy identities. Pain and Shield refresh based on timers rather than confirmed effects.
- Early Smite casting is more mana-intensive than wanding; the bot may wait for natural regeneration often. It **does not loot or navigate**.
- All botting remains subject to the **actual server's** rules, even if your intended private server permits it. No anti-detection or bypass features are provided.

## Safety and testing

F6 = test addon, F7 = manual calibration, F8 = start/pause, F9 = immediate stop request. Dry-run enabled by default. Check actual Windows executable name if client process doesn't match the allowlist. Normal foreground-only controls don't guarantee compatibility with every WoW client.

To test decision logic without the game:

```
python -m pip install pytest
python -m pytest -q
```

Current tested scope: simulated observations, configuration migration, and bar-reading logic only. The app and keypresses have **not** been validated against live WoW.

## v0.5: Shadow Word: Pain → wand timing

When **Main damage spell** is set to `wand`, the bot no longer applies the general
`action_delay_s` (default 1.7s) after Shadow Word: Pain. It attempts `!Shoot`
on the very next scan (default 0.3s). Because Classic-style spells often
trigger a ~1.5s global cooldown, the first Shoot may be rejected by the game;
the bot automatically tries `!Shoot` again at approximately 1.6s after Pain.
This is deliberately **not** a promise of instant wand damage: the game
determines when Shoot can fire. Check this with your private server's actual
client. Use the macro below for the configured **wand** key:

```
#showtooltip Shoot
/cast !Shoot
```

Advanced timing in `config.json`:

```json
{
  "pain_to_wand_delay_s": 0.0,
  "wand_gcd_retry_s": 1.6
}
```

These are **individual fields in your existing config**, not a complete config
file. A v0.4 `config.json` remains compatible; new fields get defaults.
Smite mode retains the old action delay. Do not set the GCD retry to zero: if
Shoot is rejected during GCD, the bot could incorrectly believe wanding started.

## GitHub development notes

- This is the **source distribution**. Do not commit `.venv`, `config.json`, `learning_data`, local logs or trained models. Private recording data stays on your computer.
- Install on Windows using `install_windows.bat`; after first installation use the desktop shortcut and **Update from ZIP** for packaged releases.
- Clone the repository to work on code or run tests with `python -m pytest`. Optional GPU training is covered in earlier version notes.
- `priestbot/icon_asset.py` embeds the *Classic WoW Priest* class-icon image and generates `%LOCALAPPDATA%\PriestBot\PriestBot.ico` at installation. It is a third-party game asset; this project is unaffiliated with Blizzard.
- No open-source license has been assigned by the owner.


## v0.31.1 — longer approach holds and optional unclaimed-target checks

- While the target's verified nameplate is centered and its opening spell is out of range, hold W for 1.15 seconds by default, instead of a 0.45s tap. If slightly off center, use a shorter hold up to 0.70s. W is always released at the end of each hold and camera, safety, GCD and spell-range telemetry are checked again. `approach_long_step_s` may be adjusted up to 1.4s; it is not unbounded walking.
- PriestBridge uses `UnitIsTapDenied('target')` with secret/restricted safeguards. `/pb tap` shows yes (tag denied), no (available), unknown (unreadable).
- Setup & Tools adds **Skip mobs tagged by others**, initially disabled for backward-compatible installations. First check `/pb tap` on eligible and already-claimed targets; then enable the checkbox. When enabled, `yes` clears the target, `unknown` blocks all attacking/moving and stops safely after 1.5s.
- The 120-second combat emergency limit and progress-aware watchdog are unchanged. If the app still prints `Target combat exceeded safety timeout`, you are running a pre-v0.30.1 worker; fully close and restart the installed app.
- Existing settings and keybindings are preserved. Update from ZIP, `/reload` for the addon, then dry-run and supervised live tests.


## v0.31.2 — camera search target-acquisition crash fix

Fixed the foreground dispatcher crash when camera-only mob searching finds a
selected enemy. In v0.31.1, `align_body_to_camera` successfully ran RMB
alignment, then incorrectly fell through into the spell-key dispatcher and
looked up a non-existent `keys['align_body_to_camera']`, terminating the
worker. The new `dispatch_game_action` routes camera pan, character alignment,
movement holds, and spell/target keypresses through mutually exclusive paths.
A regression test follows a camera pan -> Tab -> target acquired -> alignment
-> first cast and checks that alignment sends **one** mouse operation with no
keyboard lookup. Unknown action types now raise an explicit diagnostic.

**Update:** Quit all PriestBot processes, install v0.31.2 through **Update from
ZIP**, relaunch, and verify the window title. The bundled PriestBridge code's
only change is the diagnostic version string; /reload is optional unless the
updater replaced the addon. Test camera-only survey in dry-run, then in a
supervised open-world pull. Verify an `align_body_to_camera` log line is followed
by the opening spell instead of `ERROR: KeyError('align_body_to_camera')`.
There is no live WoW client test in this release.


## v0.31.3 — continuous spell-range approach + camera-search fix

Built on all features through v0.31.2. The v0.31.1 camera-search target acquisition
crash (double-dispatch of `align_body_to_camera`) remains fixed.

**Why earlier walking felt stop-and-go:** v0.31.1 sampled `C_Spell.IsSpellInRange`
only after W was released. Even a 1.15s step needed a new engine tick and
marker scan before the next movement command.

**New foreground approach:** When the actual Tab-selected nameplate is centered,
PriestBridge explicitly confirms a living target, and the opening spell is
out of range, PriestBot holds W continuously. While W remains held, it samples
fresh addon spell-range and selected-nameplate vision about every 200 ms. As soon
as range becomes `in`, W is released and normal casting resumes; it does *not*
wait for an arbitrary number of W pulses. When the target drifts to the side,
vision is lost, the target changes or dies, HP needs attention, tagging becomes
unsafe, or range is unreadable, it releases W immediately. F9 and loss of game
focus release the key even during a long hold.

A strict 18s total approach budget still applies (configurable
`approach_timeout_s`); W will never be held indefinitely. **This is NOT
obstacle-aware pathfinding.** Test in open terrain under supervision. If the
range result isn't readable, the controller falls back to the prior short
movement path or stops safely—never blind continuous W.

Setup & Tools has a new **Continuous W until opening spell is in range** checkbox,
on by default *within the already opt-in vision/movement system*. It requires
foreground mode, active `Experimental approach`, selected-nameplate vision, and
PriestBridge `/pb pullrange` returning `in` or `out`. The learning model is still
offline/advisory-only; multi-target Psychic Scream is still read-only telemetry.

**Install:** Stop all PriestBot copies, **Update from ZIP** using v0.31.3, then
relaunch, verify version and F6. `/reload` in WoW is optional unless the addon
was replaced; test dry-run, then a short supervised pull. Watch for
`DO move_forward - Continuous W approach...` followed by
`Released W: opening spell in range`. The release has automated motor/sensor
regressions but has NOT been validated against a live WoW Forever client.


## v0.31.4 — body-facing camera survey handoff + two-button approach

**Fix:** After a camera-only surrounding-mob sweep, the Priest could appear
centered on a Tab-selected mob while the character still faced its *original*
heading. A plain W hold walked in the wrong direction. The camera-alignment
probe alone did not prove the character had turned.

- Keep character stationary while surveying via left-button camera drags.
- When a living enemy is selected, issue `align_body_to_camera` before any
  *pending* range/facing movement (previously a pending error could bypass it).
- If the bot has performed a camera survey, subsequent forward approach uses
  **right + left mouse buttons held together**: RMB faces the character toward
  the camera, LMB starts forward movement. Plain W remains the fallback when
  no camera sweep occurred, or when you disable the option.
- While walking, continue sampling real spell range and selected-nameplate
  position; release both buttons when in range, selected target disappears,
  target shifts out of alignment, health is critical, F9 fires, app loses focus,
  or telemetry fails. Release LMB before RMB to end forward movement first.
- Works for continuous and bounded step modes. 18-second approach limit,
  camera marker confidence and click-to-move guidance are unchanged.

**Settings:** Enable Experimental approach, Require selected nameplate vision,
Scan nearby mobs, Camera-only survey, and **After camera survey: both mouse
buttons to face camera and approach**. Continuous forward approach can remain
on. This feature is on by default for camera-survey approaches and may be
disabled without changing your saved spell keys.

**Important:** Disable WoW's **Click-to-Move** option before enabling mouse
movement: certain Classic clients have incorrectly treated RMB release as a
ground-movement click. The two-button motor is foreground only; Windows and
WoW client input must be verified in a supervised test. F9 immediately stops
movement and attempts to release both mouse buttons. There is still no
obstacle pathfinding or guarantee that the camera direction is navigable.


## v0.31.5 — no desktop mouse drift during camera scans

Camera-only mob search now snapshots the Windows cursor before each left-button
drag and restores its original screen position **after** releasing the button.
It does not restore the cursor if WoW has lost focus, avoiding a mouse teleport
in another application. The one-pixel mouselook nudges used for character alignment
and RMB+LMB movement also restore the cursor after both buttons have released.
There is no change to camera sweep angle, combat rotation, target tracking,
spell-range checking, or the 120-second combat watchdog.

**To install:** Stop all PriestBot instances, Update from ZIP using v0.31.5,
then confirm the title reads PriestBot 0.31.5. PriestBridge's Lua logic has not
changed; its addon version label is updated only. No `/reload` is required for
the Python-only behavior, though the updater may install the new addon label.
**Test:** watch the Windows pointer during a full no-target camera sweep; it
should return to the same position after every sector. Supervise the first run.
If your client captures and hides the cursor in its own mouselook mode, actual
Windows cursor behavior still requires in-game validation.
