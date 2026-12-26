# PriestBot 1.8

Plays a level 40 Shadow Priest in WoW Forever: finds a target, walks into range, runs the rotation,
loots, rests and repeats. It can patrol a route you recorded.

> Automating play breaks Blizzard's rules on official servers and can get the account banned.
> Nothing here hides the bot.

## Set up

1. Install: run `install_windows.bat` once, or in an existing PriestBot choose the new ZIP with
   **Update from ZIP**.
2. Open WoW, then open PriestBot from its desktop icon.
3. Follow the checklist on the **Play** screen. It checks WoW, the addon and your keys by itself and
   has a button or an instruction for each thing that is missing.
4. Choose **Practice** (shows what it would press) or **Play for me** (presses your keys).
5. Press **Start**, or **F8** in the game. **F9** always stops at once.

## Keys in the game

| Key | What it does |
| --- | --- |
| F6 | Starts recording a patrol route, and finishes it |
| Shift+F6 | Switches patrol on or off, also while PriestBot plays |
| F7 | Shows or hides the overlay |
| Shift+F7 | Marks this moment in the recording |
| F8 | Starts or stops PriestBot |
| F9 | Always stops at once |

The overlay is a small window on top of WoW with buttons for the same things and for choosing Practice or
Play for me. Drag it by its text. Clicking it leaves WoW active. Keep it off the coloured strip in the
corner. If it stays behind WoW, set WoW's display mode to Windowed (Fullscreen).

## Spell keys

Keys are read from your action bars. If one is wrong, click it on the **Spells** screen and press the
right key. Spells without a key are skipped. For the wand, a macro with `/cast !Shoot` is safest.
Food and water are found on an English client; elsewhere, set their keys yourself.

## Moving

The **Moving** screen has three switches. They need WoW as the active window.

- **Look around for enemies:** if Tab finds nothing, it turns 60 degrees and tries again, up to a full circle.
- **Walk to enemies:** the addon puts three small coloured squares on your target's nameplate. PriestBot
  finds them on the screen and walks there until your first spell is in range. It gives up after 10 seconds
  or three jumps. Enemy nameplates must be on (V in WoW). It never chases an enemy it is already fighting.
- **Patrol my route:** press **F6** in the game, walk the route, press **F6** again. PriestBot
  walks it back and forth, pressing Tab on the way, and looks all around every 60 yards. After a fight it goes
  back to the nearest point. It stops if something blocks the way or you are more than 45 yards away.

It walks in straight lines and cannot see walls, cliffs or water.

## Looting

After a kill PriestBot targets the body, walks to it, opens it, and the addon takes what the **Looting**
screen allows: money, quest items, whole qualities, and items by name, ID or `contains:text`.
It needs keys for **Target Last Target** and **Interact With Target** in WoW.

To walk to a body, the addon turns on WoW's click-to-move while an unlooted body is selected, then puts
your own setting back. If WoW does not move you, PriestBot walks up to 40 yards toward the place where
the enemy was last seen and tries to loot on the way. That needs a readable position and keys for turning
and moving forward. It gives up after 25 seconds, when something blocks the way, or when you are attacked.
**Walk to the body** on the Looting screen turns this off.

If another enemy attacks before a body is looted, PriestBot goes back to it after the fight, for up to two
minutes. For that the addon turns on WoW's Interact Key for two minutes after each fight, which opens the
nearest body without selecting it, and then puts your settings back.

The rules live in the addon, so after changing them type `/reload`. The addon switches off WoW's own Auto
Loot, which you can turn on again in WoW if you stop using this. If an item does not fit or cannot
be read, PriestBot says so, leaves that item and takes the rest, such as the money.

## Discord

**Settings** can send a message to your own Discord webhook when you die. The link is stored only in
`config.json` on your PC and never written to the log.

## The rotation

| When | Press |
|---|---|
| Before a pull | Rest if low, then Shadowform, Inner Fire, Fortitude, Power Word: Shield |
| In a fight, when Weakened Soul is gone | Power Word: Shield, unless saving mana or finishing with the wand |
| Always first | Mind Blast when ready |
| | Shadow Word: Pain when missing |
| Below 90% health | Vampiric Embrace |
| Target above 50% | Devouring Plague when ready |
| Filler | Mind Flay, always the full channel |
| Target below 20%, or mana below 30% | Wand (Pain stays up when only mana is low) |
| Target below 10% and you above 60% | Shadow Word: Death |
| Two or more enemies attack and you below 65% | Psychic Scream |
| You below 50% | Power Word: Shield, whatever your mana |
| You below 30%, no shield available | Leave Shadowform, Flash Heal |

## How timing works

The addon asks the game client whether the global cooldown is running and whether each spell is
ready, and follows your own cast and channel events. The bot looks about 20 times a second and
presses the next key only when nothing is running. After a press it waits until the game reacts.

If the client hides the cooldown, the addon times 1.5 seconds from the start of the cast, which is
when the real one starts. `/pb gcd` says which of the two is in use.

## If something goes wrong

Every decision is written to `priestbot.log` (**Help > Open log file**).

- **Strip not visible:** `/pb show`, or move it with `/pb topleft`, `topright`, `bottomleft`, `bottomright`.
- **Strip is a different version:** press **Install addon** on the Help screen, then `/reload`.

## Recorded sessions

PriestBot writes each session to `recordings` in its own folder: what it saw, what it decided and why, and
a score. When something goes wrong it saves pictures of the WoW window, including the ten seconds before.
It notices spinning or standing still in a fight, a strip it cannot read, an old addon, bodies left behind, full bags,
walking against something, the same error again and again, no food or drink, stopping by itself, and death.
**Shift+F7** marks anything else.

Everything stays on the PC. The oldest sessions are deleted above 500 MB. The Discord link is never recorded.
Pictures show what is on the screen in the WoW window, so also chat, and a window that lies on top of WoW.
The **Sessions** screen lists the scores and has a switch to turn recording off.

To see what the current code would have done in a recorded session:

```
python -m priestbot.replay recordings/2026-12-26_22-05-51
```

The recording cannot react to new decisions, so this compares moment by moment and does not predict how a
fight would have ended.

## Development

```
python -m pip install -r requirements.txt pytest lupa
python -m pytest -q
python tools/build_release.py
```

| File | Job |
|---|---|
| `addons/PriestBridge/PriestBridge.lua` | Reads the game and draws the strip |
| `priestbot/protocol.py` | Reads the strip from the screen |
| `priestbot/engine.py` | Chooses the next spell |
| `priestbot/movement.py`, `priestbot/patrol.py` | Decide where to turn and walk |
| `priestbot/motor.py` | Holds the movement keys and finds the nameplate |
| `priestbot/bot.py` | Connects screen, engine and keyboard |
| `priestbot/looting.py` | Gets to the body and opens it |
| `priestbot/loot.py` | Writes your loot rules into the addon |
| `priestbot/overlay.py` | The small window on top of WoW |
| `priestbot/flight.py`, `priestbot/recording.py` | Record a session, and the file format |
| `priestbot/problems.py`, `priestbot/scorecard.py` | Notice problems, and score a session |
| `priestbot/replay.py` | Compares a recorded session with the current code |
| `priestbot/setup_check.py` | The checklist |
| `priestbot/app.py`, `priestbot/widgets.py` | The window |

`tests/wow_sim.py` runs the real addon inside a small imitation of the game. It is not the real
client, so check changes in Practice first.
