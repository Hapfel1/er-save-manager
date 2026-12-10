# Sekiro

Save editing for Sekiro: Shadows Die Twice: character slots and inventory.

## Overview

Sekiro support uses these tabs:

- Save Inspector
- Character Management
- Character Editor (Inventory sub-tab)
- SteamID Patcher
- Backup Manager (top-level button)
- Settings

Both vanilla `.sl2` saves and Seamless Co-op `.co2` saves load.

---

## Save Inspector

Lists every character with its name, play time and item count. Select a character and click **Edit Character** to open it in the Character Editor.

---

## Character Management

Copy, transfer, swap, export, import and delete character slots, within a save or between two saves. Characters are exported as `.sekc` files. The load screen tells characters apart by name and play time, so slots are listed the same way, and the load-screen summary is kept in step.

---

## Character Editor

### Inventory

The item spawner is on the left; the character's held items, key items and the idol storage are on the right.

- **Spawning**: pick a category (Consumables, Materials, Key Items, Prosthetic Tools, Combat Arts, Shinobi Arts, Latent Skills, Ninjutsu, Other Goods), search, and **Spawn Selected** to the inventory or the storage. **Visual Picker** shows the list as an icon grid. Each item shows how many can be held and stored; items that come with linked entries (a skill or an upgraded prosthetic tool) get them added too.
- **Editing**: **Set Quantity**, **To Storage**, **To Inventory** and **Remove Selected** act on every selected row (Ctrl or Shift click). Quantities are capped at the item's limit.

Every action makes one backup and writes once.

---

## SteamID Patcher

Transfer a Sekiro save between Steam accounts, same mechanism as the Elden Ring version.

---

## Related Features

- **[Backup Manager](backup-manager.md)**
- **[SteamID Patcher](steamid-patcher.md)**
