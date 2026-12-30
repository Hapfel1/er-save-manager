# Dark Souls Remastered

Save editing for Dark Souls Remastered (DSR): stats, identity, covenants, equipment and attunement, inventory, appearance, bonfires, NG+, bosses, NPCs and event flags.

## Overview

DSR support uses these tabs:

- Save Inspector
- Character Management
- Character Editor (Stats, Identity, Covenants, Equipment and Inventory sub-tabs)
- Appearance
- World State (bonfires and NG+)
- NPCs & Bosses (NPCs, Bosses and NPC States pages)
- Event Flags (Flags, Doors, Shortcuts, Item Pickups and Range pages)
- Backup Manager (top-level button)
- Settings

DSR saves hold no SteamID, so there is no SteamID Patcher.

---

## PlayStation 4 and Xbox Saves

A PS4 save, or an Xbox save exported from the cloud, is a folder of `userdata` files: `userdata0000` to `userdata0009` hold the ten character slots and `userdata0010` holds the system data with the load-screen character list. Open any of them and the whole folder is loaded; all 11 files must be there (the console's own `backup` files are not needed). When one is missing or has the wrong size, loading stops and names it.

On the console the files are encrypted. The files as copied off the console or exported from Xbox load, and so do decrypted PS4 files. Each file is written back in the form it was read in, with a valid checksum, and only files that changed are written. Files in decrypted form must be encrypted again, with a new MD5 hash, before they go back to the PS4; files in console form can be imported as they are.

Transfer and `.dsrc` export/import also move characters between a PS4 or Xbox folder and a PC save, and **Change Extension** makes a new PC save from the folder.

Auto-Find does not find console saves; use **Browse**. The **Console Save?** button in the file row repeats these steps.

---

## Selecting a Character and Applying Changes

The **Character** bar under the file row picks the character for every tab that edits one; switching tabs keeps the selection. The first character is loaded when a save opens.

Edits are staged until they are applied. The unapplied-changes bar names the changed fields, and **Review** lists each one with its old and new value: **Apply All** writes all of them in one save write with one backup, **Discard** drops them. Switching characters, loading another save, switching games or closing the window with unapplied changes asks whether to apply or discard them first.

The buttons and toggles of World State, NPCs & Bosses and Event Flags stage their change the same way: the row shows ` *` after its state until **Apply All** writes it. When two pages stage the same stored data, such as one event flag staged on NPC States and in the flag id row of Flags, the newest edit replaces the older one and a message names the page and rows that were unstaged. **Quest Progress** writes at once, so opening it with unapplied changes asks to apply or discard them first.

---

## Save Inspector

Lists every character as a card with slot, level, class, souls, NG+ and play time, and a status on the right: **OK**, or the number of issues detected (hover for the list). Select a character and click **View All Issues** to list its issues and those of the save file; **Fix All Issues** repairs the fixable ones for that character and the save file after a backup, and leaves the other characters as stored. **Edit Character** opens the selected character in the editor tabs.

---

## Character Management

Copy, transfer, swap, export, import and delete character slots, within a save or between two saves. The load-screen character list is kept in step.

**Browse Character Library** opens the community characters for Dark Souls Remastered, including the 100% characters: see [Character Browser](character-browser.md).

---

## Character Editor

### Stats

The eight attributes (Vitality, Attunement, Endurance, Strength, Dexterity, Intelligence, Faith, Resistance) and the resources:

- **Level** - recalculated from the attribute total and starting class whenever an attribute changes
- **Souls** - current soul count
- **Humanity** - humanity count

Saving **Vitality** updates max HP; saving **Endurance** updates max Stamina.

### Identity

- **Name** - up to 13 characters (the in-game limit), written to both name fields stored in the save
- **Class** - starting class
- **Covenant** - current covenant
- **NG+** - New Game+ cycle (0-7)
- **Play time** - read-only
- **Starting gift** - read-only

### Covenants

Offering counts for the seven covenants that take offerings (Warrior of Sunlight, Darkwraith, Path of the Dragon, Gravelord Servant, Forest Hunter, Darkmoon Blade, Chaos Servant). Rank 1, 2 and 3 are reached at 10, 30 and 80 offerings; Forest Hunter has no ranks. Changing a count does not add the rank rewards.

### Equipment

Every equipment slot of the character: right and left hand weapons 1-2, the four armor pieces, arrows and bolts 1-2, two rings and five quick items. Click a slot to pick from the items the character carries that fit it, with icons, categories and search. Emptying a hand or armor slot puts the game's bare-hand or bare-body placeholder in it.

**Attunement** lists the attuned spells in slot order, packed from the first slot as the game stores them. **Add Spell** picks from the carried spells; **Remove**, **Move Up** and **Move Down** change the list.

### Inventory

The item spawner is on the left and the character's inventory on the right. The item list, upgrade caps, durability and icons come from the game's own files.

- **Spawning** stores items the way the game does: key items in the key item slots, goods and ammo stacked, weapons with their infusion and upgrade level. Infused weapons are listed once with an **Infusion** choice.
- **Visual Picker** shows the spawn list as an icon grid.
- **Editing**: quantity, upgrade level and infusion, removal and **Repair All**. Select several items (Ctrl or Shift click) to edit them in one go; each item is capped at its own limits. Equipped items cannot be removed.
- **Visual Editor** shows the inventory as an icon grid with the same editing options.
- **Catalysts and talismans** cannot be upgraded (only the Pyromancy Flame can). A save where an earlier version of this editor gave a catalyst or talisman an upgrade level, which the game shows as `?WikiName?`, is repaired on load after a backup, and a dialog lists the repaired characters.
- **Cut content** (for example the Mage Smith Coat and the Elite Cleric Helm and Armor) is hidden by default, shown by **Cut content** or by searching for it by name, and asks for confirmation before spawning. A character keeps a single Estus Flask.
- **SeamlessCoop items** are offered only when a SeamlessCoop `.co2` save is loaded.

---

## Appearance

- **Body and hair** - body type (Type A / Type B), physique, face type and hairstyle, with the names from the character creation menu. Picking a face type replaces the face sliders with that face, as in the game.
- **Colors** - the color preset sets hair and eye color together; the Red, Green and Blue sliders change each color afterwards.
- **Face** - the game's face controls, split into Shape and Skin. Moving one slider can move related ones. Values are relative: 0 is the average face, and the slider ends reach past the most extreme faces the game ships.
- **Copy and share** (top of the tab) - load the appearance of another character from the same save or from another DSR save file (**From Another Save...**), or export and import it as a JSON file.

**Revert** reloads the saved appearance. Applying also updates the copy of the face, colors and hairstyle kept with the load-screen character list.

**Browse Community Presets** opens the community appearances for Dark Souls Remastered; **Apply to Character** stages the chosen one for **Apply All**, and the **Contribute Preset** tab submits a character's appearance.

---

## World State

### Bonfires

Light or unlight bonfires, one, several or all at once (double-click toggles one). A bonfire can only be lit once the character has visited its map; lighting keeps any kindling already done. Lit bonfires are warp destinations once warping is unlocked. Bonfires are named by their area.

**Set Kindle Level** sets how many Estus a rest at the bonfire refills: lit (5), then kindled to 10, 15 or 20. Bonfires with a Fire Keeper start at 10 Estus.

**Teleport to Selected** moves the character to a lit bonfire, in any map, and makes it the last rested bonfire, so death returns the character there. The load screen shows the bonfire's place.

### New Game+ Counter

Shows the current NG+ cycle and sets it to any value 0-7 (0 = NG, 1 = NG+, 2 = NG++, etc.).

---

## NPCs & Bosses

- **NPCs**: **Revive Selected** or **Kill Selected** (double-click toggles one). Only the NPC's alive/hostile/dead state changes, the way the game's own NPC death event does it; quest progress is kept.
- **Bosses**: **Respawn Selected** or **Kill Selected** (double-click toggles one). Defeat flags are per playthrough, so bosses show as alive again after starting NG+.
- **NPC States**: the individual quest-state flags of every major NPC; select a row and click **Toggle Selected**.
- **Quest Progress** (tab header): each NPC's quest states (where they are, which path they took) with the current one marked. **Apply** moves the NPC to that state the way the game's events do: the NPC's other states are cleared. A defeated boss or a talk flag from later in the quest can make the game leave the chosen state again. When that would happen, a warning names the cause and the state the NPC ends up in: **Apply with Fix** also revives the boss, closes the door or clears the talk flag behind it, **Apply Anyway** changes only the quest state, **Cancel** changes nothing. Causes without such a fix, such as story events, are named as well. A backup is made first.
- Kingseeker Frampt and Darkstalker Kaathe cannot be killed. Attacking them makes them leave (shown as Hostile); Revive brings them back.

---

## Event Flags

- **Flags** - persistent world flags (Rite of Kindling, Bottomless Box, Sin flags), world events and the gesture CanLearn flags (1 = not yet taught by the NPC, 0 = taught; they reset on NG+), each with **Toggle**. Flags marked * in front of the name are reset on NG+ or set by event scripts at load. Any other flag can be read with the **Flag id** row: **Check** shows its state, **Set** and **Clear** change it.
- **Doors** - doors with their key and state. **Open Selected** sets every flag the game sets when the door is unlocked; the key is not used up. **Close Selected** clears them, which brings the prompt back so the door can be unlocked in the game again. **Partly open** means some of the flags are set but not the one that holds the door open.
- **Shortcuts** - levers, ladders and handles whose state the game keeps once used, with **Mark Used** and **Reset Selected**. Elevator call levers reset on their own and are not listed.
- **Item Pickups** - item pickups and chest contents placed in the maps, taken or available. **Respawn Selected** and **Respawn All in Area** clear the pickup flag and close the chest, so the item lies there again the next time the area loads. Enemy drops are not listed.

- **Range** - every flag id from **From** to **To** (at most 10,000 at a time) with its state, named or not, with **Set Selected** and **Clear Selected**. Ids the save does not store are listed as Not stored and cannot be changed.

Doors, Shortcuts and Item Pickups have an **Area** filter and a search field.

---

## Safety

Every write creates a backup first via the Backup Manager, tagged with the operation performed, so any change can be rolled back.

---

## Related Features

- **[Backup Manager](backup-manager.md)**
