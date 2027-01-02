# Armored Core VI

Save editing for Armored Core VI: Fires of Rubicon: COAM, missions, parts, OS tuning, AC data, emblems, arena and event flags.

## Overview

Armored Core VI support uses these tabs:

- Save Inspector
- Character Editor (Stats, Inventory, OS Tuning, AC Data, Emblems)
- World State (Missions, Arena)
- Event Flags (Flags, Range)
- SteamID Patcher
- Backup Manager (top-level button)
- Settings

Both vanilla `.sl2` saves and Seamless Co-op `.co2` saves load. The save holds one pilot, so there is no Character bar or Character Management.

Stats, Missions, OS Tuning, Arena and Event Flags edits are staged until they are applied: **Apply All** in the unapplied-changes bar writes them with one backup, **Discard** drops them. Inventory, AC Data and Emblems actions write when clicked.

---

## Save Inspector

Shows the pilot name, COAM, cleared cycles, mission ranks, arena wins, OST chips, combat logs, archives, parts owned and user emblems.

---

## Character Editor

### Stats

COAM and **Cleared cycles**. Cleared cycles counts finished playthroughs; the game checks it for NG+ content.

### Inventory

Every part, archive and combat log with the owned count, filtered by category, with **Missing only** to hide owned entries. **Add Selected** adds one of each selected entry.

### OS Tuning

Every OS tuning with its level, maximum and total cost. **Set Selected** sets the level of the selected tunings. Levels cost OST chips, which come from arena wins, so the levels cannot cost more chips than the save has earned.

### AC Data

The AC designs of each page. **Export...** saves a design to an `.ac6design` file and **Import...** loads one into the page. An imported AC needs its parts owned: **Add Missing Parts** adds them. An AC with an arm unit on a back slot also needs Weapon Bay in OS Tuning. **Delete** removes a design.

### Emblems

The user emblems of each page. **Export...** saves an emblem to an `.ac6emblem` file, **Import...** loads one, and **Import Picture...** turns a picture (PNG, JPEG, WebP, BMP, GIF) into an emblem, with a choice of shape count and a preview. **Background** keeps the picture's background colour, removes it around the subject, or removes it everywhere, also inside letters and rings. Automatic removes a white background around the subject and keeps any other. Clicking the picture picks the colour to remove, and the tolerance sets how much a colour may differ from it. Letters, symbols, mirrored halves and gradients in the picture use the game's own pieces where that comes closer. A quick version shows first, a closer one traced along the outlines follows, and the closest is kept. The quick one can be added at any time. **Try Again** makes another version and keeps the closer one. Flat logos with few colours convert best. **Delete** removes an emblem.

---

## World State

### Missions

Every mission with its cleared state and best rank. **Set Selected** sets the rank, **Set All to S** sets S on every cleared mission, and **Mark Cleared** adds missions to the cleared list. Setting a rank on a mission not cleared yet also marks it cleared. Story progress is not changed and no mission reward is paid.

### Arena

Every arena fight with its OST chips. **Mark Won** and **Mark All Won** count the chips and part unlocks of the fight, and newly won fights can pay the game's first-win COAM. Only unlocked fights can be marked won; **Unlock** makes the game offer a fight.

---

## Event Flags

- **Flags** - the flags the game data names, plus set flags it does not name (story, garage talk and other script flags), and any flag by id in the **Flag id** row (**Check**, **Set**, **Clear**). Set and Clear change one flag alone: a pickup flag without its item hides the map pickup, a shop flag stocks the shop.
- **Range** - every flag id in a range with its state, named or not.
