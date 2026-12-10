# Dark Souls II

Save editing for Dark Souls II: Scholar of the First Sin: stats, equipment and attunement, inventory with visual item picker and editor, appearance, Souls Planner build import, bonfires, bosses, NPCs, invaders, quest progress, doors, item pickup respawn and event flags.

## Overview

DS2 support uses these tabs:

- Save Inspector
- Character Management
- Character Editor (Stats, Equipment and Inventory sub-tabs)
- Appearance
- World State (Bonfires page)
- NPCs & Bosses (NPCs, Invaders and Bosses pages)
- Event Flags (Flags, Doors, Item Pickups and Range pages)
- SteamID Patcher
- Backup Manager (top-level button)
- Settings

---

## PlayStation 4 Saves

A decrypted PS4 export is a folder of `userdata` files, `userdata0000` to `userdata0022`, one per entry of the PC save. Open any of them and the whole folder is loaded; all 23 files must be there (the console's own `backup` files are not needed). When one is missing or has the wrong size, loading stops and names it. Edits write back only the files that changed, in the same format, so the folder can be imported to the console as it is.

Transfer and `.ds2c` export/import also move characters between a PS4 folder and a PC save. The owning account is stored once per save, not per character, so a moved character takes on the target save's account.

Auto-Find does not find PS4 saves; use **Browse**. The **PS4 Save?** button in the file row repeats these steps.

---

## Selecting a Character and Applying Changes

The **Character** bar under the file row picks the character for every tab that edits one; switching tabs keeps the selection. The first character is loaded when a save opens.

Edits are staged until they are applied. The unapplied-changes bar names the changed fields, and **Review** lists each one with its old and new value: **Apply All** writes all of them in one save write with one backup, **Discard** drops them. Switching characters, loading another save, switching games or closing the window with unapplied changes asks whether to apply or discard them first.

The buttons of World State, NPCs & Bosses and Event Flags stage their change the same way: the row shows ` *` after its state until **Apply All** writes it. When two pages stage the same stored data, such as a door on Doors and its flag on Flags, the newest edit replaces the older one and a message names the page and rows that were unstaged. **Quest Progress** writes at once, so opening it with unapplied changes asks to apply or discard them first.

---

## Save Inspector

Lists every character as a card with slot, level, class, souls, NG+ and play time, and a status on the right: **OK**, or the number of issues detected (hover for the list). Select a character and click **View All Issues** to list its issues and those of the save file; **Fix All Issues** repairs the fixable ones for that character and the save file after a backup, and leaves the other characters as stored. **Edit Character** opens the selected character in the Character Editor.

Besides the load-screen copies and over-upgraded items, the check covers boss records that block Bonfire Ascetic use (fixed as **Repair Selected** on the Bosses page does) and Soul Memory below what the level and souls need or a cycle Soul Memory short of the total (fixed as the Character Editor does; both only raise values). A checksum mismatch is reported as possibly damaged data and is not fixable; a damaged character is not checked further and stays locked for edits.

---

## Character Management

Copy, transfer, swap, export, import and delete character slots, within a save or between two saves.

**Browse Character Library** opens the community characters for Dark Souls II, including the 100% characters: see [Character Browser](character-browser.md).

---

## Character Editor

### Stats

Edit name, class, Souls, NG+ cycle (up to NG+7), HP, torch time and the attributes. Level is recalculated from the attributes, and Soul Memory follows level and Souls edits. **Fix Cycle Soul Memory** repairs NG characters whose cycle Soul Memory is missing, which locks the Shrine of Winter. A slot that was never created in game can be edited, but the edits do not show on the load screen.

Names can be up to 14 characters, or 31 on a Seamless Co-op `.co2` save.

An attribute edit that changes max HP keeps the same share of the HP bar filled.

### Equipment

Every equipment slot of the character: right and left hand weapons 1-3, the four armor pieces, four rings, arrows and bolts 1-2 and ten belt items. Click a slot to pick from the items the character carries that fit it, with icons, categories and search.

**Attunement** lists the attuned spells in slot order, packed from the first slot as the game stores them. **Add Spell** picks from the carried spells; **Remove**, **Move Up** and **Move Down** change the list.

### Inventory

The item spawner is on the left and the character's items on the right.

- **Add Item**: pick a category, search, and add one item, several (Ctrl or Shift click) or **Add All Listed**. Quantity, upgrade level and infusion are capped per item, and fields that do not apply to the selection are greyed out. Items can be added to the inventory or the item box.
- **Visual Picker** shows the spawn list as an icon grid by category, with the same options and multi-select.
- **Editing**: set quantity, upgrade level or infusion, move items between the inventory and the item box, or remove them. Equipped items cannot be removed or stored; unequip them first.
- **Visual View** shows the character's items as an icon grid with the same editing options.
- **Seamless Co-op items** are offered only when a Seamless Co-op `.co2` save is loaded.
- **Unsafe items** (items that can get an account soft-banned online) ask for confirmation before being added. They are safe on Seamless Co-op saves.

### Souls Planner Build Import

**Import Soulsplanner Build** in the Character Editor takes a [soulsplanner.com](https://soulsplanner.com) Dark Souls II build link and applies it to the selected character:

1. Choose **Stats Only**, **Items Only** or **Stats and Items**, and whether to equip the build's loadout afterwards.
2. For items the character already owns, choose to add the build's copies anyway or only the copies still missing.
3. Builds do not store upgrade levels or amounts, so these are picked per item (with All Min and All Max shortcuts).

---

## Appearance

DS2 has no way to change a character's look after creation; this tab does it for created characters (a slot before character creation gets its look from the creation menu).

- **Copy and share** - load the look of another character from the same save or from another DS2 save file (**From Another Save...**), or export and import it as a JSON file. A copy carries the face, hair and all colors.
- **Body and face** - body type, build, physique, hairstyle, eyebrow, beard and tattoo, numbered in the creation menu's order (left to right, top to bottom). Changing the body type keeps the build's and the hairstyle's place in the list.
- **Colors** - hair, eyebrow, eye, beard and tattoo color with Red, Green and Blue sliders.

**Revert** reloads the saved appearance. Applying also updates the copies kept with the load-screen character list.

**Browse Community Presets** opens the community appearances for Dark Souls II; **Apply to Character** stages the chosen one for **Apply All**, and the **Contribute Preset** tab submits a character's appearance.

---

## World State

### Bonfires

Light or unlight bonfires, set their intensity (1 to 8), or **Unlock All Bonfires**. Intensity is what Bonfire Ascetics raise, plus 1 per NG+ cycle the game adds itself; it is kept when lighting or unlighting, and **Set Intensity** also lights unlit bonfires. The bonfire the character last rested at always stays lit. **Set as Last Rested** makes the selected bonfire the one death and the Homeward Bone return the character to (it is lit if needed; the character still loads where they saved). **Teleport to Selected** moves the character to a bonfire, in any map, and makes it the last rested bonfire. **Visual View** shows every bonfire as its picture, with unlit ones greyed out.

---

## NPCs & Bosses

### NPCs

Lists each NPC with its state (alive, hostile or dead). **Revive Selected** clears the NPC's dead and hostile flags and the kill counts that keep a killed NPC from spawning; **Calm Selected** clears only the hostile flags. Quest progress is left as it is.

**Quest Progress** (NPCs page header) lists each NPC's quest steps (moves to Majula, places they can appear, rescues, rewards) and shows which are done. **Apply** sets one step; **Undo** clears an applied step. DS2 steps do not depend on each other, so each one is set on its own. A backup is made first.

### Invaders

Lists the NPC invaders and Forlorn with their area and whether they are marked killed. **Reset Selected** clears the invader's kill count in that area, so the invasion can happen again; in game, rest at a bonfire or reload the area, then enter it in human form.

### Bosses

Lists each boss with its state, defeat count and the Ascetic bonfire of its area. **Respawn Selected** returns defeated bosses to their arenas, **Kill Selected** marks them defeated and **Set Defeats** sets the defeat count. **Repair Selected** and **Repair All Invalid** fix boss records that block Bonfire Ascetic use, such as bosses killed in another player's world. A bonfire accepts an Ascetic only once every boss listed with it is defeated (the Pursuer and the Last Giant both belong to Cardinal Tower); the Ascetic bonfire column names the bosses still missing.

Some fights include enemies that only spawn a limited number of times (for example in the Prowling Magus and Congregation fight). Respawn also resets their kill counts, so they return with the boss; a boss whose adds are counted as killed while the boss is alive is listed as invalid, and Repair resets them.

---

## Event Flags

Each page has an **Area** filter.

- **Flags** - the named flags (doors, fog gates and other named events) by area, with a **Category** filter, name search and **Show internal flags** for script state flags, and **Set Selected** and **Clear Selected**. Any other flag can be read with the **Flag id** row: **Check** shows its state, **Set** and **Clear** change it.
- **Doors** - every door, gate and bridge the game opens with a key, lever or event, with its
  state. **Open Selected** sets the door's event flag and its open state, as the game does when it
  is unlocked; the key is not used up. **Close Selected** returns both to their initial values.
  **Partly open** means only one of the two is set.
- **Item Pickups** - the item pickups and chest contents of every area the character has entered
  (the game records an area's pickups on its first visit), taken or in place. **Respawn Selected**
  and **Respawn All in Area** put taken pickups back and close their chests, so they can be picked
  up again. Enemy drops are not listed.
- **Range** - every flag id from **From** to **To** (at most 10,000 at a time) with its state, named or not, with **Set Selected** and **Clear Selected**. Ids the save does not store are listed as Not stored and cannot be changed.

---

## SteamID Patcher

Transfer a DS2 save between Steam accounts, same mechanism as the Elden Ring version. PS4 saves hold no SteamID, so the patcher does not apply to them.

---

## Safety

Every write creates a backup first, and the game must be closed while editing.

---

## Related Features

- **[Backup Manager](backup-manager.md)**
- **[SteamID Patcher](steamid-patcher.md)**
