"""Settings management for ER Save Manager."""

import json
import platform
from collections.abc import Callable
from pathlib import Path
from typing import Any


class Settings:
    """Application settings manager."""

    def __init__(self, settings_file: Path | None = None):
        """Initialize settings."""
        if settings_file is None:
            # Store in platform-appropriate AppData directory to persist across reinstalls
            settings_file = self._get_default_settings_path()
            settings_file.parent.mkdir(parents=True, exist_ok=True)

        self.settings_file = settings_file
        self.settings = self._load_settings()
        self._listeners: list[Callable[[str | None], None]] = []

    @staticmethod
    def get_data_dir() -> Path:
        """Get platform-appropriate data directory for settings, loadouts, etc."""
        system = platform.system()

        if system == "Windows":
            # Windows: %APPDATA%\ER Save Manager
            import os

            appdata = os.getenv("APPDATA")
            if appdata:
                return Path(appdata) / "ER Save Manager"
        elif system == "Darwin":
            # macOS: ~/Library/Application Support/ER Save Manager
            return Path.home() / "Library" / "Application Support" / "ER Save Manager"
        elif system == "Linux":
            # Linux: ~/.local/share/er-save-manager or $XDG_DATA_HOME
            import os

            xdg_data = os.getenv("XDG_DATA_HOME")
            if xdg_data:
                return Path(xdg_data) / "er-save-manager"
            return Path.home() / ".local" / "share" / "er-save-manager"

        # Fallback to program directory if platform unknown
        program_dir = Path(__file__).parent.parent.parent.parent
        return program_dir / "data"

    @staticmethod
    def _get_default_settings_path() -> Path:
        """Get platform-appropriate settings file path."""
        return Settings.get_data_dir() / "settings.json"

    @staticmethod
    def get_loadouts_path() -> Path:
        """Get platform-appropriate loadouts file path."""
        return Settings.get_data_dir() / "loadouts.json"

    def _load_settings(self) -> dict:
        """Load settings from file."""
        if not self.settings_file.exists():
            return self._get_default_settings()

        try:
            with open(self.settings_file, encoding="utf-8") as f:
                data = json.load(f)
            # Older files hold the Skip check mode as the advanced
            # "skip_game_running_check" switch
            if data.pop("skip_game_running_check", False) and (
                "game_running_mode" not in data
            ):
                data["game_running_mode"] = "skip"
            # Merge with defaults so new keys are always present
            defaults = self._get_default_settings()
            for key, value in defaults.items():
                if key not in data:
                    data[key] = value
            # Migrate legacy single-game auto-backup into per-game format
            if data.get("auto_backup_on_game_launch") and not data.get(
                "auto_backup_games"
            ):
                legacy_path = data.get("auto_backup_save_path", "")
                if legacy_path:
                    data["auto_backup_games"] = {
                        "elden_ring": {"enabled": True, "save_path": legacy_path}
                    }
            return data
        except Exception:
            return self._get_default_settings()

    def _get_default_settings(self) -> dict:
        """Get default settings."""
        return {
            "show_eac_warning": True,
            "auto_backup": True,
            "backup_on_save": True,
            "max_backups": 50,
            "remember_last_location": True,
            "last_save_path": "",
            "theme": "dark",
            "show_linux_save_warning": True,
            "show_backup_pruning_warning": True,
            "show_pin_teleport_warning": True,
            "show_dlc_teleport_warning": True,
            "show_custom_teleport_warning": True,
            "show_ashen_teleport_warning": True,
            "show_boss_gate_teleport_warning": True,
            "show_bloodstain_teleport_warning": True,
            "show_reward_respawn_warning": True,
            "show_second_flask_warning": True,
            "show_item_supply_warning": True,
            "show_second_copy_warning": True,
            "show_dlc_spell_warning": True,
            "show_steamid_mismatch_warning": True,
            "show_cut_content_warning": True,
            "show_unsafe_item_warning": True,
            "show_empty_slot_warning": True,
            "show_update_notifications": True,
            "compress_backups": True,
            # Legacy single-game auto-backup (kept for migration)
            "auto_backup_on_game_launch": False,
            "auto_backup_save_path": "",
            "auto_backup_first_run_check": True,
            # Per-game first-run tracking: list of game keys that have been shown the wizard
            "auto_backup_first_run_done": [],
            # Per-game auto-backup: {game_key: {enabled: bool, save_path: str}}
            "auto_backup_games": {},
            # Advanced settings (unlocked via secret key sequence in Settings tab)
            "advanced_mode_unlocked": False,
            "verbose_logging": False,
            # Debug: show Warped Face Sliders button in Appearance tab
            "debug_warped_face_sliders": False,
            # Dev: append item IDs to item names in the inventory editor lists
            "show_item_ids": False,
            # Dev: show the custom ID item adder in the inventory editor
            "custom_item_adder": False,
            # Notify when the loaded save file is modified externally
            "external_file_change_notification": True,
            # Reload the save on refocus instead of showing that notification
            "external_file_change_auto_reload": False,
            # Show a toast when auto-backup creates a backup on game launch
            "show_auto_backup_notification": True,
            # UI scaling factor applied via CTk widget/window scaling APIs.
            # None means auto-detect from the system on startup.
            "ui_scale": 1.0,
            # Windows: draw at 100% size instead of the monitor's DPI scale
            "ignore_windows_dpi": True,
            # Main window size, position and maximized state from the last close
            "window_state": {},
            # Game key (see game_profiles.py) selected when the application starts
            "default_game": "elden_ring",
            # Loads and writes while the game runs: wait, read_only or skip
            # (ui/game_mode.py)
            "game_running_mode": "wait",
        }

    def save(self):
        """Save settings to file."""
        try:
            self.settings_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.settings_file, "w", encoding="utf-8") as f:
                json.dump(self.settings, f, indent=2)
        except Exception as e:
            print(f"Failed to save settings: {e}")

    def get(self, key: str, default: Any = None) -> Any:
        """Get a setting value."""
        return self.settings.get(key, default)

    def set(self, key: str, value: Any):
        """Set a setting value."""
        self.settings[key] = value
        self.save()
        self._notify(key)

    def add_listener(self, callback: Callable[[str | None], None]) -> None:
        """Register a callback invoked with the changed key after every set().

        reset_to_defaults() calls it with None, meaning any key may have changed.
        """
        self._listeners.append(callback)

    def remove_listener(self, callback: Callable[[str | None], None]) -> None:
        """Unregister a callback added with add_listener(); ignores unknown ones."""
        if callback in self._listeners:
            self._listeners.remove(callback)

    def _notify(self, key: str | None) -> None:
        for callback in list(self._listeners):
            try:
                callback(key)
            except Exception as e:
                print(f"Settings listener failed: {e}")

    def reset_to_defaults(self):
        """Reset all settings to defaults."""
        self.settings = self._get_default_settings()
        self.save()
        self._notify(None)


_settings: Settings | None = None


def get_settings() -> Settings:
    """Get global settings instance."""
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def get_loadouts_path() -> Path:
    """Get global loadouts.json file path instance."""
    return Settings.get_loadouts_path()


def detect_system_scale(ignore_windows_dpi: bool = False) -> float:
    """Return the UI scale for the "Auto" setting, or 1.0 as fallback.

    Linux: reads GDK_SCALE then QT_SCALE_FACTOR (set by Plasma global scale).
    Windows: the system DPI scale (GetDpiForSystem / 96) when Windows display
    scaling is ignored, so "Auto" matches the Windows setting; otherwise 1.0,
    because CTk already applies the monitor DPI and a factor would scale twice.
    macOS: 1.0.
    Returns 1.0 when detection fails or the value is out of the 0.5-4.0 range.
    """
    import os
    import sys

    if sys.platform == "win32":
        if not ignore_windows_dpi:
            return 1.0
        try:
            import ctypes

            dpi = ctypes.windll.user32.GetDpiForSystem()
            if 0.5 <= dpi / 96.0 <= 4.0:
                return dpi / 96.0
        except (AttributeError, OSError):
            pass
        return 1.0

    if not sys.platform.startswith("linux"):
        return 1.0

    for var in ("GDK_SCALE", "QT_SCALE_FACTOR"):
        raw = os.environ.get(var, "").strip()
        if raw:
            try:
                value = float(raw)
                if 0.5 <= value <= 4.0:
                    return value
            except ValueError:
                pass
    return 1.0
