<div align="center">

# Elden Ring Save Manager

A save editor, backup manager and corruption fixer for **Elden Ring**, **Nightreign**, **Dark Souls Remastered**, **Dark Souls II: Scholar of the First Sin**, **Dark Souls III** and **Sekiro**, with community character and preset browsers, ItemGib and more.

[User Guide](https://elden-ring-save-manager.readthedocs.io/en/main/) | [Technical Docs](https://elden-ring-save-manager.readthedocs.io/en/main/technical/save-format/) | [Download Latest Release](https://github.com/Hapfel1/er-save-manager/releases/latest) | [Discord](https://discord.gg/ZJ9wZksZ3k) | [Nexus Mods](https://www.nexusmods.com/eldenring/mods/9271) | [Support me on Ko-fi](https://ko-fi.com/hapfell)

[Video guide](https://www.youtube.com/watch?v=OHhM7BF72eg) made by [Ghostlyswat12](https://github.com/Ghostlyswat12)

</div>

---

## Save Still Broken After a Fix?

Join the [Discord](https://discord.gg/ZJ9wZksZ3k) and send your save file there, so I can take a look.

---

## Getting Started

### Installation

Download the [latest release](https://github.com/Hapfel1/er-save-manager/releases/latest), or pick an older version from [Releases](https://github.com/Hapfel1/er-save-manager/releases).

- **Windows**: executable
- **Linux**: AppImage, GPG-signed with key `9CAED4DC1293EB8F344228F6644FB84F88035787` ([public key](resources/linux/appimage-signing-key.asc))
  - Supports Steam (standard and Flatpak) and the Steam Deck
  - Finds Proton compatdata folders and warns about non-default save locations
  - Uses the desktop's own file dialogs (zenity or kdialog)
- **PlayStation / Switch**: decrypted console saves: PlayStation `memory.dat` and PS4 `userdata` folders, and Elden Ring Switch 2 `ER_____0000_userdata` folders

### Usage

1. Run `Elden Ring Save Manager`
2. Select the game
3. Use **Auto-Find** or **Browse** to pick your save file, it loads automatically
4. Pick the character in the **Character** bar; every tab that edits a character uses it
5. Make your edits in the tabs
6. Click **Apply All** in the unapplied-changes bar to write the edits of every tab at once, with one backup. Switching characters, games or saves, or closing the window, asks first when edits are not applied

### Quality of Life

- Undo after edits that write the save, in every game
- Waits for the game to close instead of refusing, with Force Close
- Save picker shows the save type, last change and character names; starred saves are listed first
- Offers to patch a save from another Steam account to your SteamID
- UI scale setting (Auto, 100% to 300%); on Windows the app ignores the Windows display scale by default so it fits on screen
- Online ban warning before a vanilla save is loaded, adjusted for each game, listing the edits that can get you banned online and which of them the editor already blocks

---

## Supported Games

| Game | Features |
|------|----------|
| **Elden Ring** | Save Fixer, Character Management, Character, Inventory, Equipment and Appearance Editors, World Map and Teleportation, Bosses, NPCs, Quests, Event Flags, community characters and presets, Backup Manager, SteamID Patcher, Troubleshooter. Supports Seamless Co-op and Convergence |
| **Nightreign** | Relic spawning and editing with game icons and the game's roll rules, invalid relic checks, Chalice Loadouts and Presets, Battle Records, Murk and Sovereign Sigils, Event Flags, Character Management, Save Fixer, decrypted PlayStation saves, Daybreak saves (`.db2`) |
| **Dark Souls Remastered** | Stats, Equipment, Appearance, Item Spawning, Character Management, Save Fixer, Bosses, NPCs, Quests, Bonfires and Teleport, Doors, Shortcuts, Item Pickups, Event Flags, PS4 saves, Seamless Co-op |
| **Dark Souls II SotFS** | Stats, Equipment, Appearance, Item Spawning, Souls Planner build import, Character Management, Save Fixer, Bonfires and Teleport, Bosses, NPCs, Invaders, Quests, Doors, Item Pickups, Event Flags, PS4 saves, Seamless Co-op |
| **Dark Souls III** | Stats, Equipment, Appearance, Item Spawning, Character Management, Save Fixer, Bosses, NPCs, Quests, Bonfires and Teleport, Gestures, Event Flags, PS4 saves. Supports Convergence, Cinders and Seamless Co-op |
| **Sekiro** | Character Management, Item Spawning and Inventory Editing, Backup Manager, SteamID Patcher. Supports Seamless Co-op |
| **Armored Core 6** | Backup Manager and SteamID Patcher |

---

## Elden Ring Features

<details>
<summary><b>Save File Fixer</b></summary>

Detects and fixes common save corruption and infinite loading screens:

- **Torrent Bug**: infinite loading when Torrent has 0 HP while active
- **Torn Save Files**: torn writes, mostly caused by game crashes
- **Event Flag Splices**: repairs saves where bytes were cut from or added to the event flags, also at several points at once, and tells you what the repair had to reset
- **Ranni Softlock**: Ranni's Tower softlock
- **Warp Sickness**: stuck warps (Radahn, Morgott, Radagon, Sealing Tree)
- **Missing Romina**: resets the Sealing Tree state so Romina spawns again
- **Ruins of Unte Golem**: destroys the wall when the golem event is stuck (Seamless Co-op)
- **Erdtree State**: corrects an Erdtree state that does not match your progress
- **Stuck at DLC coordinates**: teleports you to the Roundtable if you tried entering the DLC without owning it
- **DLC Flag**: clears the Shadow of the Erdtree entry flag if set by accident
- **Tarnished Pack Flag**: clears the Tarnished Edition pack entry flag if set without owning it
- **Invalid DLC Data**: clears garbage data in unused DLC slots
- **SteamID Mismatch**: syncs the character's SteamID with the save's
- **Weather and Time**: fixes a weather area or in-game time that does not match the character
- **Checksums**: recalculates invalid slot checksums
- **Inventory Counters**: fixes item counters that cause "no space" messages or crashes on load
- **Leaked Item Records**: removes unused item records that can crash the game when a second character is loaded in one session
- **Save/Game Version Mismatch**: lowers the save's version stamps so an older game version loads it
- **Teleport Fallback**: teleports you to the Roundtable for any other invalid coordinates that cause an infinite loading screen
- **Character List**: each character shows OK or the number of issues found, and the death count for Elden Ring

</details>

<details>
<summary><b>Character Management</b></summary>

- Export characters to `.erc` files and import them into any slot
- Move characters between slots and copy them between saves
- Delete a character
- **Copy to Another Extension**: copy the save to `.sl2`, `.co2` (Seamless Co-op), `.cnv` or `.cnvco2` (Convergence); characters with content the target setup lacks are skipped
- **Console copies**: copy a PC save to PlayStation or Switch 2 and back

</details>

<details>
<summary><b>Community Character Browser</b></summary>

- Browse and download characters from the community, with likes and download tracking
- Submit your own characters, no account needed
- Image preview (face and body), search and filters, including a mod filter
- Supports Convergence and any other overhaul mod for submissions
- Report inappropriate content
- Local cache for fast loading
- Character libraries for Dark Souls Remastered, II and III too
- **100% Characters** tab: every item of the game, made to your choices (name, class, appearance, body type, attributes, bosses defeated or alive; Elden Ring before or after the Erdtree burns; DSR with the Lordvessel placed)

</details>

<details>
<summary><b>Character Editor</b></summary>

- Base stats (Vigor, Mind, Endurance, Strength, Dexterity, Intelligence, Faith, Arcane)
- Name, level, runes held and NG+ level

</details>

<details>
<summary><b>Inventory and Equipment Editor</b></summary>

**Inventory**

- Edit your inventory, remove items, spawn in items
- Full item validation that blocks invalid items, so item spawning works on vanilla saves
- Supports Seamless Co-op and Convergence items; unobtainable items are left out of the item spawner
- Visual Item Picker and Visual Inventory Editor with full icon support
- Batch add a whole category, limited to items the game can produce and, on vanilla saves, to what the world hands out, optionally skipping items you already own
- Build import from the Elden Ring Build & Inventory Planner
- Auto-refill: choose which items the game refills from the chest
- Loadout mode for creating, renaming and sharing loadouts via a unique code

**Equipment**

- Edit your equipped items with a visual equipment viewer and item picker
- Save loadouts and share them via JSON or a unique code

</details>

<details>
<summary><b>Appearance Editor and Community Presets</b></summary>

**Appearance Editor**

- View a preset's details, delete presets, copy a preset to another save
- Export and import presets as `.json` (also from Elden Bling and Elden Sliders)
- Paste a preset from copied JSON, such as Copy JSON on [Elden Sliders](https://eldensliders.com)
- Share presets via a unique code
- Apply a preset to the character's face, or save the current face as a preset
- Eye overrides: Frenzied Flame, Bloody Finger or Dragon Communion eyes, the Frenzied Flame mark and the Eye Alterations option

**Community Preset Browser**

- Browse and download appearance presets from the community, with likes and download tracking
- 103 NPC appearance presets from the game's data
- Submit your own presets, no account needed
- Image preview (face and body), search and filters
- Report inappropriate content
- Local cache for fast loading
- Preset browsers for Dark Souls Remastered, II and III too

</details>

<details>
<summary><b>World Map and Teleportation</b></summary>

- Shows your current location
- 875 known locations to teleport to, including every Site of Grace
- Interactive world map (Lands Between, Underground, Realm of Shadow), with the Convergence map, graces and locations on Convergence saves
- Teleport to any spot on the map (snapped to the floor, with a choice between stacked floors), or to a pickup, boss, NPC or your bloodstain
- Lock and unlock graces, unlock a map area or a whole map, picking which map pieces and graces
- Reset the map fog, optionally hiding its map fragments again
- Warnings before teleports into boss arenas, to graces that only appear after their boss, into the DLC without owning it, and into the Ashen Capital early on vanilla saves
- Map layers for item pickups, NPCs, invaders, bosses, merchants, quest steps, crafting material nodes, summoning pools, imp seals and paintings, read from the character's flags: respawn or collect pickups, revive or calm NPCs, kill or respawn bosses, restock merchants, move a quest to a step
- Completion per region, exportable as a text file
- Map markers and beacons: place, move, delete, export, import and copy to another character
- Custom coordinate teleport, checked against the game's map data with a snap to the nearest floor
- Move your bloodstain to the player

</details>

<details>
<summary><b>Bosses, NPCs and Quests</b></summary>

- **Bosses**: check boss status, respawn or kill any main game or DLC boss in one click
- **NPCs**: respawn NPCs in one click
- **Quests**: check NPC quest progress (Shadow of the Erdtree NPCs included), change steps or reset progress

</details>

<details>
<summary><b>Event Flags, Pickups and Merchants</b></summary>

- Search and toggle event flags, documented and custom, or browse any id range
- **Item Pickup Checklist**: which items were collected or missed, with location and nearest Site of Grace; respawn world pickups (vanilla and Convergence)
- **Merchant Restock**: how much of a merchant's limited stock was bought, and restock it (vanilla and Convergence)

</details>

<details>
<summary><b>Gestures, Graces, Regions, Summoning Pools and More</b></summary>

- **Gestures**: unlock gestures and edit the gesture wheel
- **Sites of Grace**: unlock or lock them
- **Regions**: unlock map regions
- **Summoning Pools**: manage summoning pool states (vanilla game)
- **Message Manager**: list, protect and delete your own and cached messages
- **Item History**: Legendary trophy progress and every item type the character has picked up
- **Game Settings**

</details>

<details>
<summary><b>Backup Manager, SteamID Patcher and Troubleshooter</b></summary>

**Backup Manager**

- Automatic backup before any edit
- Manual backups with custom names
- Browse and restore backups, one-click restore with confirmation
- Batch delete via Ctrl/Shift multi-select
- Pruning with configurable retention; lock backups to keep them
- Auto-backup on game launch and at an interval while the game runs
- Restore a save that was deleted or moved from its backup folder
- Restore one Elden Ring character from a backup into its slot, keeping the other characters
- Also for Nightreign, Armored Core 6, Sekiro, Dark Souls III, Dark Souls II SotFS and Dark Souls Remastered

**SteamID Patcher**

- Move saves between Steam accounts
- Patch the SteamID by ID or by resolving a custom profile link
- Accepts SteamID64, SteamID3, SteamID2 and Steam32 IDs
- Also for Nightreign, Armored Core 6, Sekiro, Dark Souls III and Dark Souls II SotFS (Dark Souls Remastered saves hold no SteamID)

**Troubleshooter**

Checks your game installation, your save file and software that could cause issues:

- Scans and validates game files
- Checks for Steam elevation
- Checks for software that may stop the modded game from launching
- Checks for VPNs

</details>

---

## Other Games

<details>
<summary><b>Nightreign</b></summary>

- **Relics tab**: icon grid of the character's relics with color and Deep filters, full effect texts, relic spawning and editing with icon pickers
- Item Gib opens the relic spawner
- Copy a relic to the spawner, JSON import and export of relics
- Relic checks against the game's roll tables: relics the game can't roll can't be spawned, imported or edited in. Invalid relics are marked in the grid, and the Save Inspector removes them
- **Loadouts tab**: chalice and preset icon grid per hero, one card per relic slot, custom presets, including modded and over-capacity loadouts
- **Records tab**: every value of the Visual Codex Battle Record pages, expeditions and wins per Nightfarer, victories per Nightlord
- Daybreak saves (`.db2`), with the mod's relics, effects and icons
- Murk and Sovereign Sigils
- Event Flags (Nightlords, Nightfarers, Chalices, Remembrance)
- Character Management
- Save Fixer (checksums, leftover bytes from older relic spawns; wiped slots are reported and kept as stored)
- Decrypted PlayStation `memory.dat` saves, including transfer between PlayStation and PC

</details>

<details>
<summary><b>Dark Souls Remastered</b></summary>

- Stats (validated against the starting class)
- Identity (name, class, covenant, NG+, starting gift shown) and covenant offering counts
- Equipment Editor (weapons, armor, rings, ammo, quick items) and Attunement
- Appearance Editor (body, face, hair and colors from the creation menu, copy and share)
- Character Management
- Save Fixer (checksums, load screen name and level)
- Item Spawning that stores items the way the game does, with item data, upgrade caps and icons from the game files; Seamless Co-op items for `.co2` saves
- Visual Item Picker and Visual Inventory Editor, batch editing of quantity, upgrade level, infusion, removal and repair
- Equipped items are protected from removal; cut content is hidden by default and confirmed before spawning
- Boss Revival, NPC Revival (kill or revive, quest progress kept), NPC quest-state flags, Quest Progress per NPC
- Bonfires: light or unlight (keeps kindling), kindle level, teleport to any lit bonfire in any map
- Event Flags: named flags with a flag id row, open or close doors, mark levers used, respawn item pickups and chests
- NG+ cycle editing
- Community character and preset browsers
- PS4 saves (decrypted `userdata` folders), including transfer between PS4 and PC

</details>

<details>
<summary><b>Dark Souls II SotFS</b></summary>

- Stats (Soul Memory follows level and souls edits; repairs missing cycle Soul Memory on NG characters, which locks the Shrine of Winter)
- Name, NG+ cycle and torch time
- Equipment Editor (weapons, armor, rings, ammo, belt items) and Attunement
- Appearance Editor (body type, build, physique, hairstyle, colors, copy and share)
- Item Spawning (weapon upgrades and infusions, Seamless Co-op items for `.co2` saves)
- Visual Item Picker and Visual Inventory Editor with full icon support and multi-select batch editing
- Equipped items are protected from removal and storing
- Build import from [Souls Planner](https://soulsplanner.com) links (stats and items, optionally equipping the build's loadout)
- Character Management
- Save Fixer (load screen name, level and class, over-upgraded items, boss records, Soul Memory; checksum mismatches are reported as damaged data)
- Bonfires: light or unlight, bonfire intensity including the NG+ cycle, teleport to any bonfire, last rested bonfire
- Bosses: check boss states, repair bosses killed in another world that block Bonfire Ascetic use, respawn, kill and set defeat counts; respawn also resets the spawn-once enemies of group fights, so the fight can be won again
- NPC Revival and calming hostile NPCs
- Invaders: reset NPC invaders so their invasions come back
- Quest Progress: set or undo each NPC's quest steps
- Event Flags: read and set named event flags or any flag by id, open or close doors, respawn item pickups and chests
- Seamless Co-op names up to 31 characters
- Community character and preset browsers
- PS4 saves (decrypted `userdata` folders), including transfer between PS4 and PC

</details>

<details>
<summary><b>Dark Souls III</b></summary>

- Stats (level follows the attributes, validated against the starting class), name and NG+ cycle
- Warning when the selected game data (vanilla, Convergence, Cinders) does not fit the character's class or level
- Equipment Editor (weapons, armor, ammo, rings, covenant, quick items) and Attunement
- Appearance Editor (body, face sliders, hair, eyes and tattoo with the game's icons, copy and share)
- Character Management
- Save Fixer (checksums, load screen name and level, slot layout)
- Item Spawning that stores items the way the game does, into the inventory or the storage box
- Item data, limits and icons from the game files of vanilla, Convergence and Cinders, with infusion selection and infusion icons; Seamless Co-op items for `.co2` saves
- Visual Item Picker and Visual Inventory Editor with infused weapon badges
- Batch spawning and editing: quantity, upgrade level, infusion, moving between inventory and storage box, removal
- Equipped items are protected from removal; cut content is hidden by default and confirmed before spawning
- Boss Revival (all bosses including DLC), NPC Revival (revive or kill), Quest Progress per NPC
- Matchmaking weapon level shown in Stats and kept in step with upgrade edits
- Soul Memory shown in Stats and the Save Inspector
- Bonfires: light or unlight by area, teleport to any bonfire
- Event Flags (named flags by category, flag id row), Gestures (unlock or lock), NG+ cycle editing
- Community character and preset browsers
- PS4 saves (decrypted `userdata` folders), including transfer between PS4 and PC

</details>

<details>
<summary><b>Sekiro</b></summary>

- Character Management: copy, transfer, swap, export (`.sekc`), import and delete characters
- Item Spawning with Visual Item Picker
- Inventory editor with batch editing
- Supports Seamless Co-op

</details>

**Work in progress:** save editing for other FromSoftware games (AC6)

---

## Building from Source

See [DEVELOPMENT.md](DEVELOPMENT.md)

## License

Source Available License, see [LICENSE](LICENSE)

Release builds include THIRD_PARTY_NOTICES.txt with the licences of the bundled third-party software.

## Credits

**Testers:** [2Pz](https://github.com/2Pz), [Ghostlyswat12](https://github.com/Ghostlyswat12)
**Help with item spawning:** [alfizari](https://github.com/alfizari)

### Research, Data and Assets

- [ER-Save-Lib](https://github.com/ClayAmore/ER-Save-Lib): Rust implementation and reverse engineering research
- [ER-Save-Editor](https://github.com/ClayAmore/ER-Save-Editor): save structure layout and eventflag_bst.txt (MIT)
- [Sayuri](https://github.com/Umgak) for allowing me to use her contributions to the [TGA Cheat Table](https://github.com/The-Grand-Archives/Elden-Ring-CT-TGA), specifically the Event Flag Manager's tables
- Elden Ring event flag, boss, gesture and summoning pool data from the Cheat Engine scripts by Dasaav and Sayuri ([TGA Cheat Table](https://github.com/The-Grand-Archives/Elden-Ring-CT-TGA))
- [?WikiName?](https://soulsmodding.com/doku.php?id=er-refmat:main) for the available documentation
- [SimpleSekiroSavegameHelper](https://github.com/uberhalit/SimpleSekiroSavegameHelper) for offsets and constants for the Sekiro SteamID patcher
- DS3 AES encryption key found by Atvaark, published in [DS3SaveUnpacker](https://github.com/tremwil/DS3SaveUnpacker) by tremwil
- Nightreign AES encryption key: TKGP and EonaCat
- [Daybreak](https://www.nexusmods.com/eldenringnightreign/mods/578) mod team for the Daybreak relic and effect icons
- DS2 save format research based on [Dark-Souls-2-Save-Editor-PS4-PC](https://github.com/alfizari/Dark-Souls-2-Save-Editor-PS4-PC)
- DS2 AES encryption key from [souls_givifier](https://github.com/jtesta/souls_givifier)
- [Smithbox](https://github.com/vawser/Smithbox) param CSV exports, used to derive the DS2 param field layout; param definitions, icon layouts and community row names, used for DS3 and DS2 item and icon data
- [UXM Selective Unpack](https://github.com/Nordgaren/UXM-Selective-Unpack) archive keys and file name dictionaries, used to read DS3 item, bonfire, boss, NPC and gesture data
- [cpypwn](https://github.com/cpypwn) for the Elden Ring Switch 2 save export to test Switch 2 support

### Community

- All preset contributors

### Special Thanks

- [2Pz](https://github.com/2Pz) for the automated build and release workflow
- [Sayuri](https://github.com/Umgak) for her help with save file research and item spawning validation and her patience in answering questions
