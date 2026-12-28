# Settings

Configure application behavior, backup options, and UI preferences.

## Overview

The Settings tab provides control over:

- General application settings
- Backup configuration (including auto-backup on game launch)
- UI theme and appearance
- Warning dialogs
- Update notifications

---

## Interface Layout

### Sections

**Five main sections:**

1. Game Running
2. General Settings
3. Backup Settings
4. UI Settings
5. Performance

**Reset to Defaults:**

- Button at top-right
- Restores all settings to default values

---

## Game Running

**Setting:** While the game runs

**Default:** Wait for close

**What it does:** decides what happens when a save is loaded or written while its game is running.

| Option | Load | Edits |
|--------|------|-------|
| Wait for close | waits for the game to close ("Close <game> First" dialog) | wait for the game to close |
| Read only | loads the save | disabled until the game closes |
| Skip check | loads the save | allowed |

**Read only:** an orange **Read only** chip in the status bar shows while edits are disabled. Clicking it, or **Allow Edits** in the dialog a blocked edit shows, switches to Skip check. Edits turn back on by themselves once the game closes.

**Skip check:** only edit while the game is at the title screen with no character loaded. With a character loaded, the game keeps its own copy of the save: it writes over the edits, and writes can be refused or break the save. Picking Skip check shows this warning first and needs it confirmed.

The "Close <game> First" dialog offers the same choices: **Open Read Only** (when loading) and **Skip Check**. Either one changes this setting until it is changed here again.

---

## General Settings

### Default Game

**Setting:** Default game

**What it does:** picks the game the editor opens on at startup.

### Online Ban Warning

**Setting:** Show online ban warning when loading vanilla saves

**Default:** ON (checked)

**What it does:**

- Shows a per-game warning before a vanilla `.sl2`, PlayStation `memory.dat`, PS4 `userdata`, Switch 2 or Xbox save is loaded
- Lists the edits that can get the account banned online
- Prevents accidental online play with modified save

**When to disable:**

- You always play offline
- Understand EAC risks
- Don't want repeated warnings

### Remember Last Location

**Setting:** Remember last opened save file location

**Default:** ON (checked)

**What it does:**

- Saves last used folder
- Auto-navigates to last location when browsing
- Speeds up file selection

### Linux Save Location Warning

**Setting:** Show Linux save location warnings (non-default compatdata)

**Default:** ON (checked)

**What it does:**

- Warns when save file not in default Proton location
- Linux-specific warning
- Helps identify non-standard Steam installations

**When to disable:**

- Using custom Proton prefix intentionally
- Non-standard Steam location known and correct

**Platform:** Linux only

### Warning Dialogs

Warnings with a **Don't show this warning again** checkbox each have a setting here, on by default.
They are listed, with the online ban warning and the Linux save location warning, in the collapsed **Warnings and confirmations** section of General.
Unchecking one (here or in the dialog) skips that warning; **Reset to Defaults** turns them all back on.

| Setting | Game | Warns about |
|---------|------|-------------|
| Show warning before teleporting to a map pin | Elden Ring | a spot picked on the world map can be under the ground or out of bounds |
| Show warning before teleporting to custom coordinates | Elden Ring | an invalid map ID or position can break the save |
| Show warning before teleporting into the DLC without owning it | Elden Ring | the game is stuck loading without Shadow of the Erdtree |
| Show ban warning before teleporting to the Ashen Capital early | Elden Ring | vanilla saves in the Ashen Capital with Maliketh alive can get banned online |
| Show warning before teleporting past a living boss | Elden Ring | graces that only appear after their boss, and boss arenas |
| Show warning before teleporting to the bloodstain | Elden Ring | dying again at the death spot loses the runes |
| Show warning before respawning a reward on the world map | Elden Ring | boss, enemy and NPC rewards are not placed back on the map |
| Show ban warning before adding a second flask | Elden Ring | the game keeps one flask of each kind |
| Show ban warning before adding a second copy of a one-copy item | Elden Ring | goods the game keeps one copy of, across inventory and storage box |
| Show ban warning before adding more than the game hands out | Elden Ring | vanilla saves: Golden Seeds, Scadutree Fragments and other limited items past what one playthrough yields |
| Show ban warning before adding a DLC spell without the DLC | Elden Ring | Shadow of the Erdtree spells on a character not loaded with the DLC |
| Ask to patch a save from another Steam account | All games with a SteamID in the save | after loading a save whose SteamID is not the one of its SteamID folder; Patch to My SteamID writes the folder's SteamID into it |
| Show warning before spawning cut content | Dark Souls III, Remastered | cut items are likely to be flagged online |
| Show ban warning before adding an unsafe item | Dark Souls II | unsafe items can get the account soft-banned online |
| Show warning before writing into an empty slot | Dark Souls III, Remastered, Nightreign | a slot never created in game stays blank |
| Show warning before applying a relic with unknown effects | Nightreign | effects from mod data or an older game version |

### Update Notifications

**Setting:** Show update notifications on startup

**Default:** ON (checked)

**What it does:**

- Checks for new versions on startup
- Shows notification if update available
- Links to download page
- Marks the version in the status bar with "update available"

The app version is shown at the right end of the status bar. Clicking it checks for updates (also with this setting off), or opens the update dialog once a newer version is known.

### External Changes

**Setting:** Notify when save file is modified externally

**What it does:** shows a dialog when another program (for example the game) modifies the loaded save, so the editor can reload it instead of writing over the newer file.

**Setting:** Reload automatically when save file is modified externally (off by default)

**What it does:** reloads the save without asking when the editor window regains focus after another program changed it. The Save File Modified dialog has the same choice as **Always reload automatically**. With unapplied edits, the editor still asks first, since reloading discards them.

A save that changed on disk since it was loaded is never written over: **Apply All** and the tabs that write directly offer **Reload** instead. A deleted or moved save shows a notice once.

---

## Backup Settings

### Compress Backups

**Setting:** Compress backups (zip) to save disk space

**Default:** ON (checked)

**What it does:**

- Compresses backup files with zip
- Reduces size by ~90%
- Takes slightly longer to create/restore

**Storage Impact:**

- Uncompressed: ~26MB per backup
- Compressed: ~2-3MB per backup

**When to disable:**

- Prefer faster backup/restore
- Have plenty of disk space
- Want simple file handling

### Auto-Backup on Game Launch

**Setting:** Auto-backup when Elden Ring launches

**Default:** OFF (unchecked)

**What it does:**

- Monitors for Elden Ring process
- Creates automatic backup when game starts
- Protects against in-game corruption
- Runs in background

**How it works:**

1. Enable setting
2. Select save file to monitor
3. Tool monitors for game launch
4. Backup created when Elden Ring detected
5. Continues monitoring until disabled

**Requirements:**

- Save file must be selected
- Tool must be running
- Game process detectable

**Backup naming:**
```
ER0000_2026-02-15_18-30-00_game_launch.bak
```

### Save File Selection (Auto-Backup)

**Only visible when Auto-Backup enabled:**

- Dropdown showing current save path
- Select different save file
- Must be set for auto-backup to work

**Configuration:**

1. Enable "Auto-backup when Elden Ring launches"
2. Save file selection appears
3. Shows currently loaded save
4. Or select different save from dropdown
5. Backup monitors selected save

---

## UI Settings

### Theme

**Setting:** Application theme/appearance mode

**Options:**

- **Dark** (default)
- **Bright**

**What it does:**

- Changes entire UI color scheme
- Dark: Dark background, light text
- Bright: Light background, dark text

**Applied:** Application restart needed

### UI Scale

**Setting:** UI scale (Auto, 100% to 300%)

**What it does:** scales the whole interface, for high-resolution screens and handhelds such as the Steam Deck. Auto follows the system scale.

**Applied:** Application restart needed

### Ignore Windows Display Scaling

**Setting:** Ignore Windows display scaling (Windows only)

**Default:** ON (checked)

**What it does:** draws the app at its 100% size even when Windows is set to 125% or more, so windows fit on screen and buttons stay inside them. UI scale still applies on top; Auto then matches the Windows scale.

**Applied:** Application restart needed

---

## Performance

### Exclude CPU 0

**Setting:** Exclude CPU 0 from Elden Ring, Nightreign and DS3 affinity on launch

**What it does:** when eldenring.exe, nightreign.exe or darksoulsiii.exe is detected, CPU 0 is removed from its affinity mask. This can reduce stutter caused by Windows scheduling on core 0.

---

## Settings Persistence

### How Settings Are Saved

**Storage location:**

- Windows: `%APPDATA%\ER Save Manager\settings.json`
- macOS: `~/Library/Application Support/ER Save Manager/settings.json`
- Linux: `~/.local/share/er-save-manager/settings.json` (or `$XDG_DATA_HOME/er-save-manager/settings.json` if set)

**Format:** JSON file

**When saved:**

- Immediately on change
- Persists between sessions
- Survives app updates

**Error log:** unexpected errors are shown in an Unexpected Error dialog and appended to `errors.log` in the same folder (moved to `errors.log.1` past 1 MB). Attach it when reporting a bug.

**Verbose log:** with **Verbose logging to file** ticked in the General section of the Settings tab, save loads, writes, backups, restores, character transfers and errors are written to `er_save_manager.log` in the same folder (moved to `er_save_manager.log.1` past 1 MB). Attach it when reporting a bug.

**Open Log Folder**, next to the verbose log setting and in **Advanced Tools**, opens this folder in the file manager.

### Settings File Structure

```json
{
  "show_eac_warning": true,
  "auto_backup": true,
  "backup_on_save": true,
  "max_backups": 50,
  "remember_last_location": true,
  "last_save_path": "",
  "theme": "dark",
  "show_linux_save_warning": true,
  "show_backup_pruning_warning": true,
  "show_update_notifications": true,
  "compress_backups": true,
  "auto_backup_on_game_launch": false,
  "auto_backup_save_path": "",
  "auto_backup_first_run_check": true,
  "auto_backup_first_run_done": [],
  "auto_backup_games": {},
  "advanced_mode_unlocked": false,
  "game_running_mode": "wait",
  "verbose_logging": false,
  "external_file_change_notification": true,
  "external_file_change_auto_reload": false,
  "ui_scale": 1.0
}
```

`game_running_mode` is `"wait"`, `"read_only"` or `"skip"`. Older files with `"skip_game_running_check": true` start in `"skip"`.

`auto_backup_games` holds per-game auto-backup config, keyed by game (e.g. `"elden_ring"`, `"dark_souls_3"`), each with its own `enabled` flag and `save_path`. `auto_backup_on_game_launch` and `auto_backup_save_path` are kept for migrating older single-game settings and are not used once `auto_backup_games` is populated.

---

## Reset to Defaults

### How to Reset

**Steps:**

1. Click **Reset to Defaults** button (top-right)
2. Confirm reset
3. All settings restored to defaults
4. Application may refresh UI

**What gets reset:**

- All general settings
- All backup settings
- All UI settings

**What doesn't reset:**

- Recent file history
- Backup files themselves
- Cache data

---

## Auto-Backup on Game Launch (Detailed)

### Setup

**Steps:**

1. Load your save file normally
2. Go to Settings tab
3. Check "Auto-backup when Elden Ring launches"
4. Select the save file you want to target
5. Setting saved

**Verification:**

- Checkbox stays checked
- Save path shows in dropdown
- Ready for monitoring

### How It Works

**Monitoring Process:**

1. Tool checks for Elden Ring process
2. When `eldenring.exe` is detected:
   - Creates backup of monitored save
   - Timestamps backup
   - Tags as "game_launch"
3. One backup per game session
4. Continues monitoring after game closes

**Background Operation:**

- Tool must remain running
- Minimized to tray works
- Works while tool in background

### Backup Location

**Same as manual backups:**
```
{save_name}.backups/
├── ER0000_2026-02-15_18-30-00_game_launch.bak
├── ER0000_2026-02-15_20-15-00_game_launch.bak
└── ...
```

### Disabling

**To stop auto-backup:**

1. Uncheck "Auto-backup when Elden Ring launches"
2. Monitoring stops immediately
3. Existing backups remain

---

## Troubleshooting

### "Settings not saving"

**Cause:** Permission issue or corrupted file

**Solutions:**

- Check write permissions
- Delete settings.json and restart
- Run without admin

### "Auto-backup not working"

**Cause:** Game not detected or save path wrong

**Solutions:**

- Verify save file selected
- Check game process name (eldenring.exe)
- Ensure tool running when game starts
- Try re-enabling setting

### "Theme not changing"

**Cause:** UI not refreshing

**Solution:**

- Restart application
- Force refresh (close/reopen tabs)
- Check theme setting persisted

---

## Related Features

- **[Backup Manager](backup-manager.md)** - Manage created backups
- **[Troubleshooting](troubleshooting-tab.md)** - Diagnose issues

---

## FAQ

**Q: Do settings sync across computers?**  
A: No, settings are local to each installation.

**Q: Can I backup settings file?**  
A: Yes, copy settings.json from application data folder.

**Q: Will reset delete my backups?**  
A: No, only resets settings. Backups untouched.

**Q: Does auto-backup work with modded game?**  
A: Yes, detects any Elden Ring process.

**Q: Can I set different themes per tab?**  
A: No, theme applies to entire application.

---

[← Gestures](gestures.md) | [Next: Troubleshooting →](troubleshooting-tab.md)