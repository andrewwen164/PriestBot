# PriestBot 1.0

Plays a level 40 Shadow Priest in WoW Forever: finds a target, runs the rotation, rests, repeats.
It stands still. It does not walk, loot or chase.

> Automating play breaks Blizzard's rules on official servers and can get the account banned.
> Nothing here hides the bot.

## Set up

1. Install: run `install_windows.bat` once, or use **Update from ZIP** in an existing PriestBot.
2. Type `/reload` in WoW. A small coloured strip appears in the bottom right corner. Keep it uncovered.
3. Put your spells on the action bars. PriestBot finds their keys by itself. `/pb keys` lists what it found.
4. Bind a key to **Target Nearest Enemy** (Tab by default).
5. Press **F8**. In test mode the bot only says what it would press.
6. Tick **Press keys for real** and press **F8** again. **F9** stops at once.

If a key is not found (for example with a bar addon), type it in the right-hand column.
Spells without a key are skipped. For the wand, a macro with `/cast !Shoot` is safest.
Food and water are found on an English client; elsewhere, type their keys in.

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

Every decision is written to `priestbot.log` (**Install and update > Open the log file**).

- **Strip not visible:** `/pb show`, or move it with `/pb topleft`, `topright`, `bottomleft`, `bottomright`.
- **Strip is a different version:** click **Install or repair the addon**, then `/reload`.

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
| `priestbot/app.py` | The window |

`tests/wow_sim.py` runs the real addon inside a small imitation of the game. It is not the real
client, so check changes in test mode first.
