# PriestBot 1.1

Plays a level 40 Shadow Priest in WoW Forever: finds a target, runs the rotation, loots, rests, repeats.
It stands still. It does not walk or chase.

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

Keys are read from your action bars. If one is wrong, click it on the **Spells** screen and press the
right key. Spells without a key are skipped. For the wand, a macro with `/cast !Shoot` is safest.
Food and water are found on an English client; elsewhere, set their keys yourself.

## Looting

After a kill PriestBot targets the corpse, interacts with it, and the addon takes what the **Looting**
screen allows: money, quest items, whole qualities, and items by name, ID or `contains:text`. It never
walks to a corpse. It needs keys for **Target Last Target** and **Interact With Target** in WoW.
The rules live in the addon, so after changing them type `/reload`. The addon switches off WoW's own Auto
Loot, which you can turn on again in WoW if you stop using this. If an item does not fit or cannot
be read, PriestBot says so and looting pauses until your bags change.

## Discord

**Settings** can send a message to your own Discord webhook when you die. The link is stored only in
`config.json` on your PC and never written to the log.

## The rotation

| When | Press |
|---|---|
| Before a pull | Rest if low, then Shadowform, Inner Fire, Fortitude, Power Word: Shield |
| Always first | Mind Blast when ready |
| | Shadow Word: Pain when missing |
| Below 90% health | Vampiric Embrace |
| Target above 50% | Devouring Plague when ready |
| Filler | Mind Flay, always the full channel |
| Target below 20%, or mana below 30% | Wand (Pain stays up when only mana is low) |
| Target below 10% and you above 60% | Shadow Word: Death |
| You below 50% | Power Word: Shield |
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
| `priestbot/bot.py` | Connects screen, engine and keyboard |
| `priestbot/loot.py` | Writes your loot rules into the addon |
| `priestbot/setup_check.py` | The checklist |
| `priestbot/app.py`, `priestbot/widgets.py` | The window |

`tests/wow_sim.py` runs the real addon inside a small imitation of the game. It is not the real
client, so check changes in Practice first.
