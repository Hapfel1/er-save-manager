# Character Management

Manage characters across slots and save files - export, import, move, and delete.

---

## Overview

The Character Management tab provides complete control over your character slots:

- Export characters to standalone `.erc` files
- Import characters from `.erc` files
- Move characters between slots
- Copy characters to different save files
- Delete characters permanently
- Copy the save to another extension (vanilla, Seamless Co-op, Convergence) or platform (PlayStation, Switch 2)
- Open the community Character Browser (**Browse Character Library**)

The operations pick their own slots, so the **Character** bar is not used on this tab.

**When to Use:**

- Backing up favorite characters
- Sharing builds with friends
- Reorganizing character slots
- Transferring characters between saves
- Creating character templates

---

## Interface Layout

### Operation Selection

**Dropdown menu for all actions available**

- Copy Character
- Transfer to Another Save
- Swap Slots
- Export Character
- Import Character
- Delete Character
- Copy to Another Extension

**Operation details**

- Displays buttons related to the selected operation

Slot lists mark characters deleted in game with **(deleted)**. The game only clears the slot's active flag on delete, so the character data stays until the slot is reused; operations on such a slot work as on any other.

---

## Copy Character

Copy a complete character to a different slot in the Save file

### Steps

1. Load your save file
2. Go to **Character Management** tab
3. Select **Copy Character** in the dropdown menu
4. Pick the **From slot** and **To slot**
5. Click **Copy Character**

---

## Export Character

Save a complete character to a standalone file.

### What Gets Exported

**Complete character data (~2.6MB):**

- All stats (Vigor, Mind, Endurance, etc.)
- Runes held
- Character name and level
- All equipment (weapons, armor, talismans)
- Complete inventory (held + storage)
- Appearance (FaceData)
- Gestures unlocked
- Regions discovered
- Event flags (boss defeats, graces, quests)
- World state
- Torrent data
- DLC progress
- Original SteamID

### Steps

1. Load your save file
2. Go to **Character Management** tab
3. Select **Export Character** in the dropdown menu
4. Pick the **Slot** (the slot list shows each character's name)
5. Click **Export Character...**
6. Choose save location and filename
7. Click Save

**Result:** `.erc` file created containing all character data

### Use Cases

**Backup:** Export before risky operations
**Sharing:** Share builds with community
**Templates:** Create starter characters
**Cross-Save:** Transfer to other PCs
**Archival:** Store favorite builds

---

## Import Character

Load a character from `.erc` file into any slot.

### What Gets Imported

Everything from the `.erc` file:

- Complete character data
- Inventory and equipment
- Quest progress
- World state

### Automatic Adjustments

**SteamID Patching:**

- Original SteamID detected
- Automatically replaced with target save's SteamID
- Prevents corruption

**Profile Summary:**

- Character added to save's profile list
- Active slot flag set
- Load screen entry (name, level, playtime, equipment) rebuilt from the character data

**Checksums:**

- Recalculated for target slot
- USER_DATA_10 checksum updated
- Save integrity maintained

### Steps

1. Load target save file
2. Go to **Character Management** tab
3. Select **Import Character** from the dropdown menu
4. Select target slot (empty or occupied)
5. Click **Import Character...**
6. Browse to `.erc` file
7. **If slot occupied:** Confirm overwrite

**Result:** Character loaded into slot, ready to play

### Safety Features

**Validation:**

- Checks `.erc` file format
- Verifies checksum
- Validates data integrity
- Confirms compatibility

**Backup:**

- Automatic backup before import
- Original save preserved
- Easy rollback if needed

**Warnings:**

- Shows if overwriting existing character
- Displays character being replaced
- Requires explicit confirmation

### Troubleshooting

**"Invalid .erc file"**

- File corrupted during download/transfer
- Wrong file type
- Incompatible version

**"Import failed"**

- Save file not loaded
- Target save corrupted
- File system error

**Character won't load in-game**

- SteamID patching failed (try SteamID Patcher)
- Event flag corruption (use Save Fixer)
- Restore from backup

---

## Swap Slots

Reorganize characters within the same save file.

### How It Works

**Process:**
2 character slots get swapped

### Steps

1. Select **Swap Slots** from the dropdown menu
2. Select Slot A and B
3. Click **Swap Slots**
4. Confirm

**Automatic backup created before move**

---

## Transfer to Another Save

Transfer character to another save file.

### Steps

1. Select **Transfer to Another Save** in the dropdown menu
2. Select your character
3. Click **Select Target Save...** and select your target save file
4. Select the slot in your target save file
5. Confirm

### Automatic Adjustments

**SteamID:**

- Patched to target save's SteamID
- No manual patching needed

**Profile Summary:**

- Added to target save's profiles
- Load screen entry rebuilt from the character data
- Active slot marked

### Use Cases

- **Multiple Characters:** Spread across saves
- **Co-op:** Different saves for different groups
- **NG+ Prep:** Fresh save with prepared character
- **Backup Save:** Copy to backup save file

---

## Delete Character

Permanently remove character from slot.

### What Gets Deleted

**Character Data:**

- All stats and inventory
- Equipment and appearance
- Quest progress
- World state
- Event flags

**Profile Entry:**

- Removed from profile summary
- Active slot flag cleared
- Playtime data removed

**Result:** Slot becomes completely empty

### Steps

1. Select **Delete Character** from the dropdown
2. Select character slot to delete
3. Click **Delete Character**
4. Confirm

**Automatic backup created before deletion**

### Safety Features

**Confirmation Required:**

- Yes/No confirmation naming the slot
- Prevents accidental deletion

**Automatic Backup:**

- Full save backup created
- Easy restore if mistake
- Stored in backup folder

**Validation:**

- Checks slot isn't already empty
- Verifies save is loaded
- Confirms write permission

### Recovery

**If deleted by mistake:**

1. Go to **Backup Manager** tab
2. Find backup before deletion
3. Click **Restore Backup**
4. Character restored

**Backup naming:**
```
ER0000_2026-02-15_14-30-00_delete.bak
```

---

## Copy to Another Extension

The game, or the mod loader, picks the save file by its extension: `.sl2` for the unmodded game, `.co2` for Seamless Co-op, `.cnv` for Convergence, `.cnvco2` for Convergence with Seamless Co-op and, for Nightreign, `.db2` for Daybreak. **Change Extension** in the file row, or **Copy to Another Extension** in the operation menu and then **Choose Extension...**, copies the loaded save to another extension, for Elden Ring, Nightreign, Dark Souls III, Dark Souls Remastered and Dark Souls II. **Custom** is for an extension set in the mod's own settings.

- The loaded file is never changed. An existing target file is backed up before it is changed.
- **Copy** puts the chosen characters into the target file: each goes into a free slot or replaces one character, and the others in the target stay. **Replace Whole File** overwrites the target with the loaded save.
- Characters holding content the target setup lacks are not copied: Convergence items or flags going to an extension without Convergence, Seamless Co-op items going to `.sl2` or a console, and weapons above +15 going to Convergence. Daybreak relics the base game cannot roll block a copy to `.sl2` or a console; a copy to `.co2` warns that their Daybreak effects stop working without the mod.

### Other platforms

The list also holds the console formats of the game, and a console save lists the PC extensions:

| Game | Console target |
|---|---|
| Elden Ring | PlayStation `memory.dat`, Switch 2 folder (`ER_____0000_userdata0000` to `0011`) |
| Nightreign | PlayStation `memory.dat` |
| Dark Souls III, Dark Souls Remastered, Dark Souls II | PS4 `userdata` folder |

- An Elden Ring Xbox save (a folder of `userdata0000` to `userdata0011`) can be copied to PC, PlayStation or Switch 2. A Dark Souls Remastered Xbox save can be copied to PC. Copying to Xbox is not available.
- A copy to another platform goes into a folder chosen with **Change Folder** (the save's own folder until then) and is rebuilt in that platform's layout. Consoles count as vanilla, so Seamless Co-op items block a character.
- A PC copy of a console save needs the Steam account it is for: pick one of the accounts signed in on this PC or choose **Other SteamID...** and enter a SteamID in any format or a Steam profile link. Dark Souls Remastered saves hold no SteamID; the save folder name sets the account.
- Elden Ring and Nightreign PC copies of a console save get the default PC options (window size and keyboard keys).
- A Dark Souls III PS4 save cannot become a new PC save (the PC file also holds regulation data), and a Dark Souls Remastered PC save cannot become a new PS4 save (the PS4 system file holds data the PC file lacks). For these, choose a folder holding an existing save of the target platform: the characters are copied into its slots.

---

## Safety & Backups

### Automatic Backups

**Created for:**

- Every import operation
- Every delete operation
- Every move operation
- Copy operations (source save)

**Backup naming:**
```
{save_name}_{date}_{time}_{operation}.bak
```

### Manual Backup

Before major operations:

1. Go to Backup Manager
2. Create manual backup
3. Add description
4. Proceed with operation

### Restore

If something goes wrong:

1. Open Backup Manager
2. Select backup before operation
3. Click Restore
4. Confirm restoration

---

## Troubleshooting

### Export Issues

**"Failed to export character"**

- Slot is empty (select different slot)
- Save file not fully loaded
- Write permission denied

**Exported file is corrupted**

- Try exporting again
- Check disk space
- Run disk check

### Import Issues

**"SteamID mismatch after import"**

- Use SteamID Patcher on imported character
- Or re-import (SteamID should auto-patch)

**"Character won't load in-game"**

1. Check with Save Fixer
2. Verify checksums
3. Try different slot
4. Restore from backup

### Move Issues

**"Destination slot not empty"**

- Slot contains character
- Export destination character first
- Or confirm overwrite

**"Move failed"**

- Source or destination corrupted
- Save not fully loaded
- Try export/import instead

---

## Related Features

- **[Backup Manager](backup-manager.md)** - Manage automatic backups
- **[SteamID Patcher](steamid-patcher.md)** - Fix SteamID issues
- **[Community Browser](character-browser.md)** - Share/download characters
- **[Save File Fixer](save-file-fixer.md)** - Fix corruption

---

## FAQ

**Q: Can I import a character multiple times?**  
A: Yes, into different slots or even different saves.

**Q: Can I edit .erc files?**  
A: Not directly.

**Q: What happens to quest flags?**  
A: Preserved in .erc, imported to new save. May cause quest issues.


---

[← Back to User Guide](../index.md) | [Next: Character Browser →](character-browser.md)