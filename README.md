# Elden Ring Save Manager

A save file editor, backup manager and corruption fixer for Elden Ring, with community browsers, ItemGib and more. Also supports editing Dark Souls Remastered, Dark Souls 2: Scholar of the first Sin, Dark Souls 3, Nightreign and Sekiro Save Files.

## Documentation and User Guides

[https://elden-ring-save-manager.readthedocs.io/en/main/](https://elden-ring-save-manager.readthedocs.io/en/main/)

## Features

### Working Features

- **Save File Fixer**: Automatically detect and fix save corruption issues and infinite loading screens
- **Character Management**: Export, import, and move characters between saves, copy a save to another extension (vanilla, Seamless Co-op, Convergence) or platform (PlayStation, Switch 2)
- **Community Character Browser**: Browse, download, and contribute characters with likes and download tracking, for Elden Ring and Dark Souls Remastered, II and III, with a mod filter
- **100% Characters**: Create a character with every item of the game, with your name, class, appearance and attributes, bosses defeated or alive
- **Character Editor**: Edit stats, runes, name, level, and build attributes
- **Inventory Editor**: Edit your inventory, spawn in items, import builds
- **Equipment Editor**: Edit your current equipped items, save and share loadouts
- **Appearance Editor**: View, export and import Presets, apply a preset to the character's face, save the current face as a preset, edit eye overrides (Frenzied Flame, Bloody Finger, Dragon Communion eyes)
- **Community Preset Browser**: Browse, download, and contribute character appearance presets with likes and download tracking
- **World State / Teleportation**: 875 known safe locations to warp to as well as custom coordinate teleportation. Interactive world map for teleporting to any spot, unlocking graces, areas and whole maps, and editing map markers and beacons, with the Convergence map on Convergence saves
- **World Map Progress**: Item pickups, NPCs, invaders, bosses, merchants, quest routes, crafting material nodes, summoning pools, imp seals and paintings on the map, with respawn, revive, kill, restock and completion per region
- **Message Manager**: List, protect and delete the character's own and cached messages
- **Item History**: Legendary trophy progress and every item type the character has picked up
- **SteamID Patcher**: Transfer saves between Steam accounts
- **Event Flags Editor**: Read and toggle event flags, browse any id range
- **Item Pickup Checklist**: See collected and missed item pickups and respawn world pickups
- **Merchant Restock**: Restock limited merchant items
- **Boss Respawner**: Respawn/Kill any boss for repeated fights
- **NPC Respawner**: Respawn NPCs
- **NPC Quest Tracker**
- **Gestures**: Unlock gestures and edit the gesture wheel
- **Sites of Grace**: Unlock or lock Sites of Grace
- **Regions**: Unlock map regions
- **Summoning Pools**: Manage Summoning Pool States for the Vanilla Game
- **Game Settings**
- **Backup Manager**: Automatic and manual backups with restore functionality, restore one character from a backup
- **Troubleshooting**: Troubleshooter for checking game launch/connection related issues
- **Online Ban Warning**: Per-game warning before editing vanilla saves, listing which edits can get you banned online
- **Backup Manager and SteamID Patcher for**: Elden Ring, Elden Ring Nightreign, Armored Core 6, Sekiro, Dark Souls III, Dark Souls II SotfS (Dark Souls Remastered: Backup Manager only, its saves hold no SteamID)
- **DSR**: Stats Editing, Covenants, Equipment and Attunement, Appearance, Character Management, Save Fixer, Event Flags, Doors, Shortcuts, Item Pickup Respawn, Boss Revival, NPC Revival, Bonfire Lighting and Kindling, Bonfire Teleport, NG+, Item Spawning and Inventory Editing with Visual Item Picker and Visual Inventory Editor, PS4 saves, Supports SeamlessCoop
- **DS3**: Stats Editing, Equipment and Attunement, Appearance, Character Management, Save Fixer, Item Spawning and Inventory Editing with Visual Item Picker and Visual Inventory Editor, Boss Revival, NPC Revival, Quest Progress, Bonfires and Bonfire Teleport, Gestures, NG+, Event Flags, PS4 saves, Supports Convergence, Cinders and SeamlessCoop
- **Nightreign**: Relic spawning and editing with game icons and the game's roll rules, invalid relics marked and removed by the Save Inspector, Daybreak mod saves (`.db2`), Chalice Loadouts and Presets, Battle Records, Event Flags, Editing Murk and Sovereign Sigils, Character Management, Save Fixer, Supports decrypted PlayStation saves
- **DS2**: Stats Editing, Equipment and Attunement, Appearance, Item Spawning and Inventory Editing with Visual Item Picker and Visual Inventory Editor, Build Import from Souls Planner, Character Management, Save Fixer, Bonfire Editing and Teleport, Doors, Item Pickup Respawn, Event Flags, Boss Editing, NPC Revival, Quest Progress, PS4 saves, Supports SeamlessCoop
- **Sekiro**: Character Management, Item Spawning and Inventory Editing with Visual Item Picker, Supports SeamlessCoop

### Work in Progress

- **Implementing Save Editing for other Fromsoft Games**

## Installation

Download the latest release from [Releases](https://github.com/Hapfel1/er-save-manager/releases).

### Platform Support

- **Windows**: Executable
- **Linux**: AppImage, GPG-signed with key `9CAED4DC1293EB8F344228F6644FB84F88035787` ([public key](resources/linux/appimage-signing-key.asc))
  - Supports Steam (standard and Flatpak)
  - Supports SteamDeck fully
  - Auto-detects Proton compatdata locations
  - Warns about non-default save locations
  - Uses the desktop's own file dialogs (zenity or kdialog)
- **Display scaling**: UI scale setting (Auto, 100% to 300%); on Windows the app ignores the Windows display scale by default so it fits on screen
- **Undo**: after edits that write the save, in every game
- **Game running**: waits for the game to close instead of refusing, with Force Close
- **Save picker**: shows the save type, last change and character names; starred saves are listed first
- **SteamID**: offers to patch a save from another Steam account to your SteamID
- **PlayStation/Switch Saves**: Supports editing decrypted console Save Files: PlayStation `memory.dat` and PS4 `userdata` folders, and Elden Ring Switch 2 `ER_____0000_userdata` folders.

## Usage

1. Run `Elden Ring Save Manager`
2. Select the game
3. Use Auto-Find or Browse to select your Save File, it loads automatically
4. Pick the character in the **Character** bar; every tab that edits a character uses it
5. Use the tabs to access different features
6. Click **Apply All** in the unapplied-changes bar to write the edits of every tab at once, with one backup. Switching characters, games or saves, or closing the window, asks first when edits are not applied

## Feature Details

### Save File Fixer

Automatically detects and fixes common save corruption issues:

- **Torrent Bug**: Fixes infinite loading when Torrent HP=0 with state=ACTIVE
- **Torn Save Files**: Detects and fixes torn writes in save files mostly caused by game crashes and fixes them.
- **Event Flag Splices**: Repairs saves where bytes were cut from or added to the event flags, also at several points at once, and tells you what the repair had to reset
- **Ranni Softlock**: Fixes Ranni's Tower softlock
- **Warp Sickness**: Fixes stuck warps (Radahn, Morgott, Radagon, Sealing Tree)
- **Missing Romina**: Resets the Sealing Tree state so Romina spawns again
- **Ruins of Unte Golem**: Destroys the wall when the golem event is stuck (Seamless Co-op)
- **Erdtree State**: Corrects an Erdtree state that does not match your progress
- **Stuck at DLC coordinates**: Teleports your character to the Roundtable if you tried accessing the DLC without owning it.
- **DLC Flag**: Clears Shadow of the Erdtree entry flag if accidentally set
- **Tarnished Pack Flag**: Clears the Tarnished Edition pack entry flag if set without owning it
- **Invalid DLC Data**: Clears garbage data in unused DLC slots
- **SteamID Mismatch**: Syncs the character's SteamID with the save's
- **Weather and Time**: Fixes a weather area or in-game time that does not match the character
- **Checksums**: Recalculates invalid slot checksums
- **Inventory Counters**: Fixes item counters that cause "no space" messages or crashes on load
- **Save/Game Version Mismatch**: Lowers the save's version stamps so an older game version loads it
- **Teleport Fallback**: Teleports your character to the roundtable for any other invalid coordinates that cause an infinite loading screen
- **Character List**: each character shows OK or the number of issues detected, and the death count for Elden Ring

### Troubleshooting

Automatically detects issues with your game installation, your save file and any software that could cause issues

- Scans and validates game files
- Checks for Steam Elevation
- Checks for interfering software that may stop the modded game from launching
- Checks for VPNs

### Character Management

- **Export Characters**: Save individual characters to `.erc` files
- **Import Characters**: Load characters from `.erc` into any slot
- **Move Between Slots**: Reorganize characters within a save
- **Copy Between Saves**: Transfer characters to different save files
- **Delete a Character**
- **Copy to Another Extension**: Copy the save to `.sl2`, `.co2`, `.cnv` or `.cnvco2`, or to a PlayStation or Switch 2 save in a chosen folder; characters with content the target setup lacks are skipped

### Community Character Browser

- Browse characters from the community and download characters from others
- Like your favorite characters
- Download tracking
- Submit your own characters to share with others
- Image preview (face and body)
- Search and filter functionality
- Report inappropriate content
- Local cache for fast loading
- Supports Convergence Mod for character submission
- Allows specifying and contributing any overhaul mod character

### Character Editor

- Edit base stats (Vigor, Mind, Endurance, Strength, Dexterity, Intelligence, Faith, Arcane)
- Modify character name and level
- Adjust runes held
- Edit NG level

### Inventory Editor

- Edit your inventory, remove items, spawn in items
- Full Item Validation to avoid any invalid items and allow Item Spawning for Vanilla Saves
- Supports SeamlessCoop and Convergence Items
- Unobtainable items are left out of the item spawner
- Visual Item Picker and Visual Inventory Editor with full Icon Support
- Loadout Mode for creating, renaming and sharing loadouts
- Share Loadouts via unique code
- Batch Adding Category functionality, limited to items the game can produce and, on vanilla saves, to what the world hands out
- Build Import Functionality from the Elden Ring Build & Inventory Planner
- Auto-refill: choose which items the game refills from the chest

### Equipment Editor

- Edit your current equipped items
- Save Loadouts and share them via JSON or unique Code
- Visual Equipment Viewer and Item Picker

### Appearance Editor

- View Details of a Preset
- Export/Import a Preset from/to a `.json` file (Supports importing from Elden Bling and Elden Sliders)
- Paste a Preset from copied JSON, such as Copy JSON on [Elden Sliders](https://eldensliders.com)
- Share Presets via unique Code
- Delete a Preset
- Copy a Preset to a different Save file
- Browse Community presets
- Eye overrides: Frenzied Flame, Bloody Finger or Dragon Communion eyes, the Frenzied Flame mark and the Eye Alterations option

### Community Preset Browser

- Browse character appearance presets from the community
- 103 NPC Appearance Presets from the Game's Data
- Like your favorite presets
- Download tracking
- Submit your own presets to share with others
- Image preview (face and body)
- Search and filter functionality
- Report inappropriate content
- Local cache for fast loading

### World State / Teleportation

- Display of current location
- 875 known locations to teleport to, including every Site of Grace
- Interactive world map (Lands Between, Underground, Realm of Shadow) for teleporting, with the Convergence map, graces and locations on Convergence saves
- Teleport to any spot picked on the map (snapped to the floor, with a choice between stacked floors), or to a pickup, boss, NPC or the bloodstain
- Lock and unlock graces, unlock a map area or a whole map, picking which map pieces and graces
- Warnings before teleports into boss arenas, to graces that only appear after their boss, into the DLC without owning it and into the Ashen Capital early on vanilla saves
- Map layers for item pickups, NPCs, bosses, merchants, quest steps, summoning pools, imp seals and paintings, read from the character's flags: respawn or collect pickups, revive or calm NPCs, kill or respawn bosses, restock merchants, move a quest to a step
- Completion per region, exportable as a text file
- Map markers and beacons: place, move, delete, export, import and copy to another character
- Custom Coordinate Teleportation, checked against the game's map data with a snap to the nearest floor
- "Move Bloodstain to Player" function
- Message Manager: list, protect and delete own and cached messages
- Item History: Legendary trophy progress and every item type the character has picked up

### SteamID Patcher

- Transfer saves between Steam accounts
- Patch the SteamID of the save file using ID or custom profile link resolution
- Accepts SteamID64, SteamID3, SteamID2 and Steam32 IDs

### Event Flags

- Search and toggle event flags
- Documented and Custom
- Item Pickup Checklist: see which items were collected or missed, with location and nearest Site of Grace, and respawn world pickups (Vanilla and Convergence)
- Merchant Restock: see how much of a merchant's limited stock was bought and restock it (Vanilla and Convergence)

### Boss Respawner

- Respawn any boss for repeated fights
- Kill any boss
- Supports all main game and DLC bosses
- One-click respawn functionality
- Check Boss Status

### NPC Respawner

- Respawn NPCs
- One-click respawn functionality

### NPC Quest Tracker

- Check NPC quest progress, including the Shadow of the Erdtree NPCs
- Modify steps, reset progress

### Gestures

- Unlock gestures
- Edit the gesture wheel

### Online Ban Warning

- Shown before a vanilla save is loaded, adjusted for each game
- Lists the edits that can get you banned online and which of them the editor already blocks

### Backup Manager

- Automatic backups before any edit
- Manual backup creation with custom names
- Browse and restore previous backups
- Batch delete via Ctrl/Shift multi-select
- Backup pruning with configurable retention
- One-click restore with confirmation
- Function for Auto-Backup Creation on Game Launch and at an interval while the game runs
- Lock backups to keep them from being pruned
- Restore a save that was deleted or moved from its backup folder
- Restore one Elden Ring character from a backup into its slot, keeping the other characters

### Backup Manager and SteamID Patcher for other Fromsoftware Games

- Elden Ring Nightreign
- Armored Core 6
- Sekiro
- Dark Souls III
- Dark Souls II SotfS
- Dark Souls Remastered (Backup Manager only, its saves hold no SteamID)

### DSR

- Stats Editing (stats validated against the starting class)
- Identity (name, class, covenant, NG+, starting gift shown) and covenant offering counts
- Equipment Editor (weapons, armor, rings, ammo, quick items) and Attunement
- Appearance Editor (body, face, hair and colors from the creation menu, copy and share)
- Character Management
- Save Fixer (checksums, load screen name and level)
- Event Flags (named flags with a flag id row, doors, shortcuts, item pickup respawn)
- NPC States: toggle each NPC's quest-state flags
- Boss Revival
- NPC Revival (kill or revive, quest progress kept)
- Quest Progress: set each NPC's quest state the way the game's events do
- Bonfire Lighting (light/unlight, keeps kindling)
- NG+ cycle editing
- Item Spawning that stores items the way the game does, with item data, upgrade caps and icons read from the game files
- SeamlessCoop items for `.co2` saves
- Visual Item Picker and Visual Inventory Editor
- Batch editing: quantity, upgrade level, infusion, removal, repair
- Equipped items are protected from removal, cut content is hidden by default and confirmed before spawning
- PS4 saves (decrypted `userdata` folders), including transfer between PS4 and PC

### DS3

- Stats Editing (level follows the attributes, stats validated against the starting class), name and NG+ cycle
- Warning when the selected game data (Vanilla, Convergence, Cinders) does not fit the character's class or level
- Equipment Editor (weapons, armor, ammo, rings, covenant, quick items) and Attunement
- Appearance Editor (body, face sliders, hair, eyes and tattoo with the game's icons, copy and share)
- Character Management
- Save Fixer (checksums, load screen name and level, slot layout)
- Item Spawning that stores items the way the game does, into the inventory or the storage box
- Item data, limits and icons read from the game files of Vanilla, Convergence and Cinders, with infusion selection and infusion icons
- SeamlessCoop items for `.co2` saves
- Visual Item Picker and Visual Inventory Editor with infused weapon badges
- Batch spawning and editing: quantity, upgrade level, infusion, moving between inventory and storage box, removal
- Equipped items are protected from removal, cut content is hidden by default and confirmed before spawning
- Boss Revival (all bosses including DLC)
- NPC Revival (revive or kill)
- Quest Progress: set each NPC's quest state the way the game's events do
- Matchmaking weapon level shown in Stats and kept in step with upgrade edits
- Soul Memory shown in Stats and the Save Inspector
- PS4 saves (decrypted `userdata` folders), including transfer between PS4 and PC
- Bonfires (light/unlight by area)
- Gestures (unlock/lock)
- NG+ cycle editing
- Event Flags (named flags by category, flag id row)

### Nightreign 

- Relics tab: icon grid of the character's relics with color and Deep filters, full effect texts, relic spawning and editing with icon pickers
- Item Gib opens the relic spawner
- Copy a relic to the spawner, JSON import/export of relics
- Loadouts tab: chalice and preset icon grid per hero, one card per relic slot, custom presets, including modded and over-capacity loadouts
- Records tab: every value of the Visual Codex Battle Record pages, expeditions and wins per Nightfarer, victories per Nightlord
- Relic validation from the game's roll tables: spawning, importing or editing into relics the game cannot roll is refused; invalid relics are marked in the grid and the Save Inspector removes the ones the game cannot roll
- Daybreak mod saves (`.db2`) with the mod's relics, effects, icons and roll rules
- Editing Murk and Sovereign Sigils
- Character Management
- Save Fixer (checksums, leftover bytes from older relic spawns; wiped slots are reported and kept as stored)
- Decrypted PlayStation `memory.dat` saves, including transfer between PlayStation and PC

### DS2

- Stats Editing (Soul Memory follows level and souls edits, repair of missing cycle Soul Memory on NG characters, which locks the Shrine of Winter)
- Save Fixer (load screen name, level and class, over-upgraded items, boss records, Soul Memory; checksum mismatches are reported as damaged data)
- Name, NG+ cycle and torch time editing
- Item Spawning (weapon upgrades and infusions, SeamlessCoop items for `.co2` saves)
- Visual Item Picker and Visual Inventory Editor with full Icon Support
- Multi-select batch editing in the visual picker and inventory
- Equipped items are protected from removal and storing
- Equipment Editor (weapons, armor, rings, ammo, belt items) and Attunement
- Appearance Editor (body type, build, physique, hairstyle, colors, copy and share)
- Build Import from [Souls Planner](https://soulsplanner.com) links (stats and items, optionally equipping the build's loadout)
- Character Management
- Bonfire Editing (light/unlight, bonfire intensity including the NG+ cycle)
- Boss Editing: check boss states, repair bosses killed in another world that block Bonfire Ascetic use, respawn, kill and set defeat counts
- Boss respawn also resets the spawn-once enemies of group fights, so the fight can be won again
- NPC Revival and calming hostile NPCs
- Invader reset, so NPC invasions happen again
- Quest Progress: set or undo each NPC's quest steps
- Event Flags: read and set named event flags or any flag by id, open or close doors, respawn item pickups and chests
- Last rested bonfire
- Seamless Co-op names up to 31 characters
- PS4 saves (decrypted `userdata` folders), including transfer between PS4 and PC

## Building from Source

See [DEVELOPMENT.md](DEVELOPMENT.md)

## License

Source Available License - see [LICENSE](LICENSE)

Release builds include THIRD_PARTY_NOTICES.txt with the licences of the bundled third-party software.

## Credits

### Save File Research
- [ER-Save-Lib](https://github.com/ClayAmore/ER-Save-Lib) - Rust implementation and reverse engineering research
- [ER-Save-Editor](https://github.com/ClayAmore/ER-Save-Editor) - Save structure layout and eventflag_bst.txt (MIT)
- [Sayuri](https://github.com/Umgak) for allowing me to use her contributions to the [TGA Cheat Table](https://github.com/The-Grand-Archives/Elden-Ring-CT-TGA), specifically the Event Flag Manager's tables
- [?WikiName?](https://soulsmodding.com/doku.php?id=er-refmat:main) for the available documentation
- [SimpleSekiroSavegameHelper](https://github.com/uberhalit/SimpleSekiroSavegameHelper) for offsets and constants for Sekiro steamid patcher
- DS3 AES encryption key found by Atvaark, published in [DS3SaveUnpacker](https://github.com/tremwil/DS3SaveUnpacker) by tremwil
- Nightreign AES encryption key: TKGP and EonaCat
- DS2 Save format research based on the [Dark-Souls-2-Save-Editor-PS4-PC](https://github.com/alfizari/Dark-Souls-2-Save-Editor-PS4-PC)
- DS2 AES encryption key from [souls_givifier](https://github.com/jtesta/souls_givifier)
- [Smithbox](https://github.com/vawser/Smithbox) param CSV exports, used to derive the DS2 param field layout
- Elden Ring event flag, boss, gesture and summoning pool data from the Cheat Engine scripts by Dasaav and Sayuri ([TGA Cheat Table](https://github.com/The-Grand-Archives/Elden-Ring-CT-TGA))
- [UXM Selective Unpack](https://github.com/Nordgaren/UXM-Selective-Unpack) archive keys and file name dictionaries, used to read DS3 game data for item, bonfire, boss, NPC and gesture data
- Smithbox param definitions, icon layouts and community row names, used for DS3 and DS2 item and icon data
- [cpypwn](https://github.com/cpypwn) for the Elden Ring Switch 2 save export to test switch 2 support
- The Daybreak team (Gladius) for permission to use the Daybreak relic and effect icons


### Community
- All preset contributors
- Testers: [2Pz](https://github.com/2Pz), [Ghostlyswat12](https://github.com/Ghostlyswat12)

### Special Thanks
- [2Pz](https://github.com/2Pz) for implementing an automated build/release workflow
- [Sayuri](https://github.com/Umgak) for her invaluable help on save file research and item spawning validation and her patience in answering questions.
