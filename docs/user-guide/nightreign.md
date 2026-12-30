# Elden Ring Nightreign

Save editing for Nightreign: player name, murk and Sovereign Sigils, relic spawning and editing, chalice relic loadouts and battle records.

## Overview

Nightreign support uses these tabs:

- Save Inspector
- Character Management
- Character Editor
- Relics
- Loadouts
- Records
- Event Flags
- SteamID Patcher
- Backup Manager (top-level button)
- Settings

Nightreign saves are AES-encrypted BND4 containers; the parser decrypts each slot before reading and re-encrypts on write, using the original IV. Decrypted PlayStation `memory.dat` saves are supported as well.

### Daybreak

Saves of the [Daybreak](https://www.nexusmods.com/eldenringnightreign/mods/578) mod use the `.db2` extension; Auto-Find lists them with a **Daybreak** tag. For these saves the Relics tab uses Daybreak's relics, effects and icons. A relic counts as valid if Daybreak or the base game can roll it.

---

## Selecting a Character and Applying Changes

The **Character** bar under the file row picks the character for every tab that edits one; switching tabs keeps the selection. The first character is loaded when a save opens.

Character Editor, Records, Event Flags and loadout slot edits are staged until they are applied: **Apply All** in the unapplied-changes bar writes them with one backup, **Discard** drops them. Relic actions (Spawn, Apply Edit, Remove, JSON import) write when clicked. Switching characters, loading another save, switching games or closing the window with unapplied changes asks whether to apply or discard them first.

---

## Save Inspector

Lists every character as a card with slot, Murk, play time, Sovereign Sigils and relic count, and a status on the right: **OK**, or the number of issues detected (hover for the list). Select a character and click **View All Issues** to list its issues and those of the save file; **Fix All Issues** repairs the fixable ones for that character and the save file after a backup, and leaves the other characters as stored. **Edit Character** opens the selected character in the editor tabs.

**Relics the game cannot roll** are listed as an issue. In a Daybreak save, that means neither Daybreak nor the base game can roll them. **Fix All Issues** removes them.

A slot whose data is all zero bytes is listed as **Wiped slot** (and as **(wiped)** in the Character bar). Its data is not in the file, so it is reported as not fixable and kept as stored on every write; only an older copy of the save restores it.

---

## Character Management

Copy, transfer, swap, export, import and delete character slots, within a save or between two saves.

---

## Character Editor

The character overview: player name, Murk and Sovereign Sigils.

---

## Relics

The character's relics as an icon grid, with a color and **Deep** filter and a search by name or ID. Selecting a relic shows its full effect texts in the detail pane, each with a status icon, and each deep relic curse below its effect.

- **Edit**: change the relic type, effects and curses with the pickers, then **Apply Edit**. **Remove** deletes the relic, **Copy to New Relic** loads it into the spawner.
- **New Relic** switches the detail pane to the spawner: pick the relic type from an icon grid (color, **Deep** and **Fixed** filters), then its effects and curses, and click **Spawn**.
- **Item Gib** (top bar) opens Relics in new-relic mode.
- **JSON** exports the character's relics or imports a list of relics.

**Roll rules**: relics are checked against the game's own roll tables. Each effect slot has its own effect pool, no effect appears twice, a relic holds at most one hero-specific effect, and on deep relics an effect from the curse pool carries a curse while other effects carry none. The pickers mark which effects and curses fit each slot. You can't spawn or import a relic the game can't roll, and an edit has to leave the relic valid.

**Invalid relics** get a colored outline and corner flag in the grid. Red means the game can't roll the relic, and the Inspector fix removes it. Orange means a smaller rule is broken, such as an effect outside its slot's pool; the Inspector keeps these. Hover a marked relic to see what is wrong. Select it to see the broken rules and the effects they apply to; **Fix in Inspector** opens the Save Inspector for red relics. Effects are stored in the game's own order.

---

## Loadouts

Each hero's chalices and custom presets as an icon grid (pick the hero above it). Selecting one shows a card per relic slot: click a slot to pick from the character's relics that fit the slot's color and type, or clear it. Presets can be renamed, saved as a new preset or deleted.

Loadouts with modded vessels or more presets than the game's loadout block holds are supported. A note above the grid shows when the block is missing, modded or over capacity.

---

## Records

The character's Visual Codex battle record, laid out like the game's Battle Record pages:

- **Summary** - play time, expedition time (both as H:MM:SS), total expeditions, wins, best and current win streak for normal expeditions and the Depths
- **Battle Record** and **Battle Record (Depths)** - all-time totals and personal bests, ending reached and greatest Depth conquered
- **Character Usage and Victories** - expeditions and wins per Nightfarer, victories per Nightlord

The game keeps total expeditions equal to the sum of the Nightfarer expeditions, and wins equal to both the Nightfarer wins and the Nightlord victories. The header shows the table sums; **Match Totals** sets total expeditions and wins from the Nightfarer table. Applying totals that differ from the sums asks first. Play time is also written to the load screen.

---

## Event Flags

- **Event flags** - the flags the game data names, by **Category** (Nightlords, Nightfarers, Remembrance) with a search, plus any other flag by id in the **Flag id** row (**Check**, **Set**, **Clear**). **Set Selected** and **Clear Selected** stage the selected flags for **Apply All**.
- **Chalices**, **Garbs**, **Gestures** - icon grids of every chalice, garb and gesture with its state, faded while locked. Filter by Nightfarer, search, or show **Locked only**. **Unlock Selected**, **Unlock All Shown** or a double-click stage the unlock for **Apply All**. Owned items can't be locked again. Garbs are worn through the game's Change Garb menu, which opens during normal play.
- **Flag range** - every flag id from **From** to **To** (at most 10,000 at a time) with its state, named or not.

Only flags whose place in the save is known can be changed; the others show as Not stored. The battle records and each Nightfarer's Remembrance chapter are stored apart and do not follow these flags.

---

## Data Tracked Per Slot

- Player name
- Murk and Sovereign Sigils
- Relic states (up to 5120 item state slots per slot, of which the first 84 are reserved)
- Chalice and preset relic loadouts
- Battle records: summary, normal and Depths totals and personal bests, per-Nightfarer and per-Nightlord tables
- Load-screen summary in the global entry: in-use flag, name, play time

---

## SteamID Patcher

Transfer a Nightreign save between Steam accounts, same mechanism as the Elden Ring version.

---

## Safety

Every edit creates a backup before writing, and the corrected slot is re-encrypted with its original IV so the save remains readable by the game.

---

## Related Features

- **[Backup Manager](backup-manager.md)**
- **[SteamID Patcher](steamid-patcher.md)**
