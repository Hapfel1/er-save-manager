"""Settings tab for application configuration."""

from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path

import customtkinter as ctk

from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui import verbose_log
from er_save_manager.ui.dialogs.opt_out_warning import WARNINGS
from er_save_manager.ui.messagebox import CTkMessageBox
from er_save_manager.ui.settings import get_settings
from er_save_manager.ui.toast import notify
from er_save_manager.ui.utils import (
    bind_mousewheel,
    center_window,
    pick_file,
    resource_path,
)


class SettingsTab:
    """UI tab for application settings."""

    # Backup interval range: 1 minute to 24 hours
    MIN_INTERVAL_MINUTES = 1
    MAX_INTERVAL_MINUTES = 1440

    def __init__(
        self,
        parent,
        get_save_path_callback=None,
        get_default_save_path_callback=None,
        active_game: str = "elden_ring",
        root=None,
    ):
        self.parent = parent
        self.root = root
        self.settings = get_settings()
        self.get_save_path = get_save_path_callback
        self.get_default_save_path = get_default_save_path_callback
        self.active_game = active_game

        # Per-game auto-backup path vars - populated in setup_ui
        self._auto_backup_path_vars: dict[str, tk.StringVar] = {}
        self._auto_backup_enabled_vars: dict[str, tk.BooleanVar] = {}
        self._auto_backup_interval_enabled_vars: dict[str, tk.BooleanVar] = {}
        self._auto_backup_interval_minutes_vars: dict[str, tk.StringVar] = {}
        self._auto_backup_interval_widgets: dict[str, tuple] = {}

        # Keypress buffer for secret unlock sequence
        self._key_buffer: str = ""
        # Reference to the advanced section frame (created on unlock)
        self._advanced_frame: ctk.CTkFrame | None = None

    def _count_existing_backups(self) -> int:
        """Count backups on disk for the currently loaded save, if any."""
        if self.get_save_path is None:
            return 0
        save_path = self.get_save_path()
        if not save_path:
            return 0
        try:
            from er_save_manager.backup.manager import BackupManager

            return len(BackupManager(save_path).history.backups)
        except Exception:
            return 0

    def setup_ui(self):
        for _ in self.setup_steps():
            pass

    def setup_steps(self):
        """Build the UI in stages; each yield lets the window redraw and handle
        input between stages (gui.py resumes it one stage per turn)."""
        theme_value = self.settings.get("theme", None)
        if theme_value is None or theme_value == "dark":
            ctk.set_appearance_mode("dark")
        elif theme_value == "bright":
            ctk.set_appearance_mode("light")

        scroll_frame = ctk.CTkScrollableFrame(self.parent, corner_radius=12)
        scroll_frame.pack(fill="both", expand=True, padx=10, pady=10)
        bind_mousewheel(scroll_frame)
        self._scroll_frame = scroll_frame

        # Bind at the root level so keypresses are captured regardless of focus.
        # The handler checks that this tab's frame is currently visible before acting.
        bind_target = self.root if self.root is not None else self.parent
        bind_target.bind_all("<KeyPress>", self._on_key_press, add=True)

        title_frame = ctk.CTkFrame(scroll_frame, fg_color="transparent")
        title_frame.pack(fill="x", pady=(0, 20))

        ctk.CTkLabel(
            title_frame,
            text="Settings",
            font=("Inter", 16, "bold"),
        ).pack(side="left")

        ctk.CTkButton(
            title_frame,
            text="Reset to Defaults",
            command=self.reset_to_defaults,
            width=140,
        ).pack(side="right")

        self._create_game_running_settings(scroll_frame)
        self._create_general_settings(scroll_frame)
        yield
        self._create_backup_settings(scroll_frame)
        yield
        self._create_ui_settings(scroll_frame)
        yield
        self._create_launch_settings(scroll_frame)

        if self.settings.get("advanced_mode_unlocked", False):
            self._create_advanced_settings(scroll_frame)

    def _create_game_running_settings(self, parent) -> None:
        from er_save_manager.ui import game_mode, palette

        frame = ctk.CTkFrame(parent, corner_radius=12)
        frame.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(
            frame,
            text="Game running",
            font=("Inter", 12, "bold"),
        ).pack(anchor="w", padx=12, pady=(12, 6))
        row = ctk.CTkFrame(frame, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=5)
        ctk.CTkLabel(row, text="While the game runs:").pack(side="left", padx=(0, 10))
        self._game_mode_names = {
            game_mode.WAIT: "Wait for close",
            game_mode.READ_ONLY: "Read only",
            game_mode.SKIP: "Skip check",
        }
        self._game_mode_button = ctk.CTkSegmentedButton(
            row,
            values=list(self._game_mode_names.values()),
            command=self._on_game_mode_picked,
        )
        self._game_mode_button.set(self._game_mode_names[game_mode.mode()])
        self._game_mode_button.pack(side="left")
        ctk.CTkLabel(
            frame,
            text="Wait for close: loads and edits wait until the game has "
            "closed. Read only: shows the save with edits disabled until the "
            "game closes.",
            text_color=("gray40", "gray70"),
            font=("Inter", 11),
            wraplength=700,
            justify="left",
        ).pack(anchor="w", padx=12, pady=(2, 2))
        ctk.CTkLabel(
            frame,
            text="Skip check: allows edits while the game runs. Only edit at the "
            "title screen with no character loaded, else the game overwrites "
            "the edits or the save can break.",
            text_color=palette.WARNING_TEXT,
            font=("Inter", 11),
            wraplength=700,
            justify="left",
        ).pack(anchor="w", padx=12, pady=(0, 12))

    def _on_game_mode_picked(self, name: str) -> None:
        from er_save_manager.ui import game_mode
        from er_save_manager.ui.dialogs.game_running import confirm_skip

        value = next(k for k, v in self._game_mode_names.items() if v == name)
        if value == game_mode.mode():
            return
        if value == game_mode.SKIP and not confirm_skip(self.parent):
            self._game_mode_button.set(self._game_mode_names[game_mode.mode()])
            return
        game_mode.set_mode(value)

    def _create_general_settings(self, parent):
        frame = ctk.CTkFrame(parent, corner_radius=12)
        frame.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            frame,
            text="General",
            font=("Inter", 12, "bold"),
        ).pack(anchor="w", padx=12, pady=(12, 6))

        # Game selected when the application starts
        from er_save_manager.games.game_profiles import GAME_PROFILES

        self.default_game_var = tk.StringVar(value=self._default_game_name())
        default_game_row = ctk.CTkFrame(frame, fg_color="transparent")
        default_game_row.pack(fill="x", padx=12, pady=5)
        ctk.CTkLabel(default_game_row, text="Default game:").pack(
            side="left", padx=(0, 10)
        )
        self._default_game_combo = ctk.CTkComboBox(
            default_game_row,
            variable=self.default_game_var,
            values=[p.name for p in GAME_PROFILES],
            state="readonly",
            width=260,
            command=self._on_default_game_changed,
        )
        self._default_game_combo.pack(side="left")
        ctk.CTkLabel(
            frame,
            text="Game the editor opens on at startup.",
            text_color=("gray40", "gray70"),
            font=("Inter", 11),
        ).pack(anchor="w", padx=32, pady=(0, 10))
        self.settings.add_listener(self._on_setting_changed)

        self.remember_location_var = tk.BooleanVar(
            value=self.settings.get("remember_last_location", True)
        )
        ctk.CTkCheckBox(
            frame,
            text="Remember last opened save file location",
            variable=self.remember_location_var,
            command=lambda: self.settings.set(
                "remember_last_location", self.remember_location_var.get()
            ),
        ).pack(anchor="w", padx=12, pady=5)

        # Warnings and confirmations: one collapsed section, the list is long
        self._warning_vars: dict[str, tk.BooleanVar] = {}

        def build_warnings(box):
            # Online ban warning for vanilla saves, all games
            self.show_eac_warning_var = tk.BooleanVar(
                value=self.settings.get("show_eac_warning", True)
            )
            ctk.CTkCheckBox(
                box,
                text="Show online ban warning when loading vanilla saves",
                variable=self.show_eac_warning_var,
                command=lambda: self.settings.set(
                    "show_eac_warning", self.show_eac_warning_var.get()
                ),
            ).pack(anchor="w", padx=12, pady=5)
            ctk.CTkLabel(
                box,
                text="Disabling this will skip the ban warning for .sl2 and PlayStation saves.",
                text_color=("gray40", "gray70"),
                font=("Inter", 11),
            ).pack(anchor="w", padx=32, pady=(0, 10))

            self.show_linux_save_warning_var = tk.BooleanVar(
                value=self.settings.get("show_linux_save_warning", True)
            )
            ctk.CTkCheckBox(
                box,
                text="Show Linux save location warnings (non-default compatdata)",
                variable=self.show_linux_save_warning_var,
                command=lambda: self.settings.set(
                    "show_linux_save_warning", self.show_linux_save_warning_var.get()
                ),
            ).pack(anchor="w", padx=12, pady=5)
            ctk.CTkLabel(
                box,
                text="Linux: Warns when save is not in the default compatdata folder.",
                text_color=("gray40", "gray70"),
                font=("Inter", 11),
            ).pack(anchor="w", padx=32, pady=(0, 10))

            for key, text, hint in WARNINGS:
                var = tk.BooleanVar(value=self.settings.get(key, True))
                self._warning_vars[key] = var
                ctk.CTkCheckBox(
                    box,
                    text=text,
                    variable=var,
                    command=lambda k=key, v=var: self.settings.set(k, v.get()),
                ).pack(anchor="w", padx=12, pady=5)
                ctk.CTkLabel(
                    box,
                    text=hint,
                    text_color=("gray40", "gray70"),
                    font=("Inter", 11),
                ).pack(anchor="w", padx=32, pady=(0, 10))

        ds.collapsible(
            frame,
            f"Warnings and confirmations ({len(WARNINGS) + 2})",
            build_warnings,
            pady=(4, 10),
            fit=False,
        ).pack_configure(padx=12)

        self.show_update_notifications_var = tk.BooleanVar(
            value=self.settings.get("show_update_notifications", True)
        )
        ctk.CTkCheckBox(
            frame,
            text="Show update notifications on startup",
            variable=self.show_update_notifications_var,
            command=lambda: self.settings.set(
                "show_update_notifications",
                self.show_update_notifications_var.get(),
            ),
        ).pack(anchor="w", padx=12, pady=5)
        ctk.CTkLabel(
            frame,
            text="Check for new versions and show notification dialog.",
            text_color=("gray40", "gray70"),
            font=("Inter", 11),
        ).pack(anchor="w", padx=32, pady=(0, 12))

        self.external_file_change_var = tk.BooleanVar(
            value=self.settings.get("external_file_change_notification", True)
        )
        ctk.CTkCheckBox(
            frame,
            text="Notify when save file is modified externally",
            variable=self.external_file_change_var,
            command=lambda: self.settings.set(
                "external_file_change_notification",
                self.external_file_change_var.get(),
            ),
        ).pack(anchor="w", padx=12, pady=5)
        ctk.CTkLabel(
            frame,
            text="Shows a dialog when another program modifies the loaded save.",
            text_color=("gray40", "gray70"),
            font=("Inter", 11),
        ).pack(anchor="w", padx=32, pady=(0, 12))

        self.external_file_auto_reload_var = tk.BooleanVar(
            value=self.settings.get("external_file_change_auto_reload", False)
        )
        ctk.CTkCheckBox(
            frame,
            text="Reload automatically when save file is modified externally",
            variable=self.external_file_auto_reload_var,
            command=lambda: self.settings.set(
                "external_file_change_auto_reload",
                self.external_file_auto_reload_var.get(),
            ),
        ).pack(anchor="w", padx=12, pady=5)
        ctk.CTkLabel(
            frame,
            text="Reloads the save when the window regains focus, without asking.",
            text_color=("gray40", "gray70"),
            font=("Inter", 11),
        ).pack(anchor="w", padx=32, pady=(0, 12))

        # Verbose logging
        self.verbose_logging_var = tk.BooleanVar(
            value=self.settings.get("verbose_logging", False)
        )
        log_row = ctk.CTkFrame(frame, fg_color="transparent")
        log_row.pack(fill="x", padx=12, pady=5)
        ctk.CTkCheckBox(
            log_row,
            text="Verbose logging to file",
            variable=self.verbose_logging_var,
            command=self._on_verbose_logging_changed,
        ).pack(side="left")
        ctk.CTkButton(
            log_row,
            text="Open Log Folder",
            width=140,
            command=lambda: verbose_log.open_log_folder(self.parent),
        ).pack(side="left", padx=(16, 0))
        ctk.CTkLabel(
            frame,
            text="Writes er_save_manager.log next to errors.log. Attach both to a bug report.",
            text_color=("gray40", "gray70"),
            font=("Inter", 11),
        ).pack(anchor="w", padx=32, pady=(0, 12))

    def _default_game_name(self) -> str:
        """Return the display name of the saved default game."""
        from er_save_manager.games.game_profiles import PROFILES_BY_KEY

        key = self.settings.get("default_game", "elden_ring")
        return PROFILES_BY_KEY.get(key, PROFILES_BY_KEY["elden_ring"]).name

    def _on_default_game_changed(self, name: str) -> None:
        from er_save_manager.games.game_profiles import GAME_PROFILES

        profile = next((p for p in GAME_PROFILES if p.name == name), None)
        if profile is not None:
            self.settings.set("default_game", profile.key)

    def _on_setting_changed(self, key: str | None) -> None:
        """Mirror settings changed elsewhere (main window button, dialog checkboxes).

        The tab is rebuilt when the game changes, so drop the listener once
        its widgets are gone.
        """
        if key not in (
            "default_game",
            "game_running_mode",
            "external_file_change_notification",
            "external_file_change_auto_reload",
            *self._warning_vars,
            None,
        ):
            return
        try:
            if not self._default_game_combo.winfo_exists():
                self.settings.remove_listener(self._on_setting_changed)
                return
            self.default_game_var.set(self._default_game_name())
            self.external_file_change_var.set(
                self.settings.get("external_file_change_notification", True)
            )
            self.external_file_auto_reload_var.set(
                self.settings.get("external_file_change_auto_reload", False)
            )
            for warning_key, var in self._warning_vars.items():
                var.set(self.settings.get(warning_key, True))
            from er_save_manager.ui import game_mode

            self._game_mode_button.set(self._game_mode_names[game_mode.mode()])
        except tk.TclError:
            self.settings.remove_listener(self._on_setting_changed)

    def _create_backup_settings(self, parent):
        frame = ctk.CTkFrame(parent, corner_radius=12)
        frame.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            frame,
            text="Backups",
            font=("Inter", 12, "bold"),
        ).pack(anchor="w", padx=12, pady=(12, 6))

        self.compress_backups_var = tk.BooleanVar(
            value=self.settings.get("compress_backups", True)
        )
        ctk.CTkCheckBox(
            frame,
            text="Compress backups (zip) to save disk space",
            variable=self.compress_backups_var,
            command=lambda: self.settings.set(
                "compress_backups", self.compress_backups_var.get()
            ),
        ).pack(anchor="w", padx=12, pady=5)
        ctk.CTkLabel(
            frame,
            text="Reduces backup size by ~90% but takes slightly longer to create/restore.",
            text_color=("gray40", "gray70"),
            font=("Inter", 11),
        ).pack(anchor="w", padx=32, pady=(0, 10))

        max_backup_frame = ctk.CTkFrame(frame, fg_color="transparent")
        max_backup_frame.pack(fill="x", padx=12, pady=(0, 5))
        ctk.CTkLabel(max_backup_frame, text="Maximum backups to keep:").pack(
            side="left", padx=(0, 10)
        )
        self.max_backups_var = tk.StringVar(
            value=str(self.settings.get("max_backups", 50))
        )
        max_backups_entry = ctk.CTkEntry(
            max_backup_frame, textvariable=self.max_backups_var, width=80
        )
        max_backups_entry.pack(side="left")

        MIN_MAX_BACKUPS = 5

        def commit_backup_limit(*args):
            # Commits only on Enter/focus-out so a partially typed value
            # (e.g. "1" while changing 50 to 100) never gets saved and
            # triggers pruning down to that intermediate value.
            old_value = self.settings.get("max_backups", 50)
            raw = self.max_backups_var.get().strip()
            try:
                value = int(raw)
            except ValueError:
                value = None
            if value is None or value < MIN_MAX_BACKUPS:
                # Reset before the message: its focus change fires FocusOut,
                # which must see a valid value
                self.max_backups_var.set(str(old_value))
                CTkMessageBox.showerror(
                    "Invalid Backup Limit",
                    f"Maximum backups to keep must be a whole number of "
                    f'{MIN_MAX_BACKUPS} or more, not "{raw}".\n\n'
                    f"The limit stays at {old_value}.",
                    parent=self.root,
                )
                return

            if value < old_value:
                existing_count = self._count_existing_backups()
                if existing_count > value:
                    excess = existing_count - value
                    proceed = CTkMessageBox.askyesno(
                        "Lower Backup Limit",
                        f"You currently have {existing_count} backups for the "
                        f"loaded save.\n\nLowering the limit to {value} will "
                        f"delete the {excess} oldest backup(s) the next time "
                        "a backup is created.\n\nContinue?",
                        parent=self.root,
                    )
                    if not proceed:
                        self.max_backups_var.set(str(old_value))
                        return

            self.max_backups_var.set(str(value))
            self.settings.set("max_backups", value)

        max_backups_entry.bind("<Return>", commit_backup_limit)
        max_backups_entry.bind("<FocusOut>", commit_backup_limit)

        ctk.CTkLabel(
            frame,
            text="Older backups are automatically deleted when this limit is reached.",
            text_color=("gray40", "gray70"),
            font=("Inter", 11),
        ).pack(anchor="w", padx=32, pady=(0, 10))

        self.show_backup_pruning_warning_var = tk.BooleanVar(
            value=self.settings.get("show_backup_pruning_warning", True)
        )
        ctk.CTkCheckBox(
            frame,
            text="Show warning when backups are automatically deleted",
            variable=self.show_backup_pruning_warning_var,
            command=lambda: self.settings.set(
                "show_backup_pruning_warning",
                self.show_backup_pruning_warning_var.get(),
            ),
        ).pack(anchor="w", padx=12, pady=(0, 12))

        self._create_auto_backup_section(frame)

    def scroll_to_auto_backup(self) -> None:
        """Scroll the settings page so the auto-backup section is at the top."""
        header = getattr(self, "_auto_backup_header", None)
        frame = getattr(self, "_scroll_frame", None)
        if header is None or frame is None:
            return
        frame.update_idletasks()
        canvas = frame._parent_canvas
        bbox = canvas.bbox("all")
        if not bbox or bbox[3] <= 0:
            return
        # The scrollable frame is the content frame inside the canvas, so
        # this is the header's position within the content.
        y = header.winfo_rooty() - frame.winfo_rooty()
        canvas.yview_moveto(max(0.0, y - 10) / bbox[3])

    def _create_auto_backup_section(self, parent):
        """Auto-backup configuration for the currently active game only."""
        from er_save_manager.games.game_profiles import PROFILES_BY_KEY

        profile = PROFILES_BY_KEY.get(self.active_game)
        if profile is None:
            return

        sep = ctk.CTkFrame(parent, height=1, fg_color=("gray70", "gray35"))
        sep.pack(fill="x", padx=12, pady=(4, 10))

        self._auto_backup_header = ctk.CTkLabel(
            parent,
            text="Auto-backup on game launch",
            font=("Inter", 11, "bold"),
        )
        self._auto_backup_header.pack(anchor="w", padx=12, pady=(0, 4))

        ctk.CTkLabel(
            parent,
            text=(
                f"Automatically create a backup of your {profile.name} save "
                "whenever the game launches."
            ),
            text_color=("gray40", "gray70"),
            font=("Inter", 11),
            wraplength=520,
            justify="left",
        ).pack(anchor="w", padx=12, pady=(0, 8))

        auto_backup_cfg: dict = self.settings.get("auto_backup_games", {})
        game_cfg = auto_backup_cfg.get(profile.key, {})
        enabled = game_cfg.get("enabled", False)
        save_path_str = game_cfg.get("save_path", "")

        game_frame = ctk.CTkFrame(
            parent, corner_radius=8, fg_color=("gray90", "gray18")
        )
        game_frame.pack(fill="x", padx=12, pady=(0, 6))

        header_row = ctk.CTkFrame(game_frame, fg_color="transparent")
        header_row.pack(fill="x", padx=10, pady=(8, 4))

        enabled_var = tk.BooleanVar(value=enabled)
        self._auto_backup_enabled_vars[profile.key] = enabled_var

        ctk.CTkCheckBox(
            header_row,
            text=f"Enable auto-backup for {profile.name}",
            variable=enabled_var,
            font=("Inter", 11),
            command=lambda k=profile.key: self._on_game_auto_backup_toggle(k),
        ).pack(side="left")

        path_row = ctk.CTkFrame(game_frame, fg_color="transparent")
        path_row.pack(fill="x", padx=10, pady=(0, 8))

        path_var = tk.StringVar(value=save_path_str or "(not configured)")
        self._auto_backup_path_vars[profile.key] = path_var

        ctk.CTkLabel(
            path_row,
            text="Monitored save file:",
            font=("Inter", 10),
            text_color=("gray40", "gray70"),
        ).pack(anchor="w")

        file_row = ctk.CTkFrame(game_frame, fg_color="transparent")
        file_row.pack(fill="x", padx=10, pady=(0, 8))

        ctk.CTkLabel(
            file_row,
            textvariable=path_var,
            font=("Consolas", 10),
            text_color=("gray50", "gray60"),
            wraplength=420,
            justify="left",
            anchor="w",
        ).pack(side="left", fill="x", expand=True)

        ctk.CTkButton(
            file_row,
            text="Choose...",
            width=80,
            command=lambda k=profile.key, p=profile: self._choose_game_auto_backup_save(
                k, p
            ),
        ).pack(side="right", padx=(6, 0))

        notify_row = ctk.CTkFrame(game_frame, fg_color="transparent")
        notify_row.pack(fill="x", padx=10, pady=(0, 8))

        self.show_auto_backup_notification_var = tk.BooleanVar(
            value=self.settings.get("show_auto_backup_notification", True)
        )
        ctk.CTkCheckBox(
            notify_row,
            text="Show toast notification when a backup is created via game launch",
            variable=self.show_auto_backup_notification_var,
            font=("Inter", 11),
            command=lambda: self.settings.set(
                "show_auto_backup_notification",
                self.show_auto_backup_notification_var.get(),
            ),
        ).pack(anchor="w")

        # Interval backup - requires auto-backup on game launch to be enabled
        interval_row = ctk.CTkFrame(game_frame, fg_color="transparent")
        interval_row.pack(fill="x", padx=10, pady=(0, 10))

        interval_minutes = game_cfg.get("interval_minutes", 30)
        interval_enabled_var = tk.BooleanVar(
            value=game_cfg.get("interval_enabled", False)
        )
        interval_minutes_var = tk.StringVar(value=str(interval_minutes))
        self._auto_backup_interval_enabled_vars[profile.key] = interval_enabled_var
        self._auto_backup_interval_minutes_vars[profile.key] = interval_minutes_var

        interval_checkbox = ctk.CTkCheckBox(
            interval_row,
            text="Also back up every",
            variable=interval_enabled_var,
            font=("Inter", 11),
            state="normal" if enabled else "disabled",
            command=lambda k=profile.key: self._on_game_auto_backup_interval_toggle(k),
        )
        interval_checkbox.pack(side="left")

        interval_entry = ctk.CTkEntry(
            interval_row,
            width=50,
            textvariable=interval_minutes_var,
            state="normal" if enabled else "disabled",
        )
        interval_entry.pack(side="left", padx=(6, 4))
        # Restrict keystrokes to digits so non-numeric input is rejected
        # before it ever reaches the commit/parse step.
        vcmd = interval_entry.register(lambda s: s == "" or s.isdigit())
        interval_entry.configure(validate="key", validatecommand=(vcmd, "%P"))
        interval_entry.bind(
            "<FocusOut>",
            lambda e, k=profile.key: self._on_game_auto_backup_interval_minutes_changed(
                k
            ),
        )
        interval_entry.bind(
            "<Return>",
            lambda e, k=profile.key: self._on_game_auto_backup_interval_minutes_changed(
                k
            ),
        )

        ctk.CTkLabel(
            interval_row,
            text="minutes while the game is running",
            font=("Inter", 11),
        ).pack(side="left")

        self._auto_backup_interval_widgets[profile.key] = (
            interval_checkbox,
            interval_entry,
        )

    def _on_game_auto_backup_toggle(self, game_key: str):
        enabled = self._auto_backup_enabled_vars[game_key].get()

        if enabled and not self._game_auto_backup_path_valid(game_key):
            CTkMessageBox.showwarning(
                "Configure Save File",
                "Choose which save file to monitor for auto-backup.",
                parent=self.parent,
            )
            from er_save_manager.games.game_profiles import PROFILES_BY_KEY

            profile = PROFILES_BY_KEY.get(game_key)
            if profile:
                self._choose_game_auto_backup_save(game_key, profile)

            # Enabling without a valid path would silently never back up
            if not self._game_auto_backup_path_valid(game_key):
                self._auto_backup_enabled_vars[game_key].set(False)
                return

        # Read the config after the chooser ran, since it persists the path itself
        auto_backup_cfg: dict = dict(self.settings.get("auto_backup_games", {}))
        game_cfg = dict(auto_backup_cfg.get(game_key, {}))
        game_cfg["enabled"] = enabled

        if not enabled:
            # Interval backup requires auto-backup on game launch to be enabled
            game_cfg["interval_enabled"] = False
            if game_key in self._auto_backup_interval_enabled_vars:
                self._auto_backup_interval_enabled_vars[game_key].set(False)

        auto_backup_cfg[game_key] = game_cfg
        self.settings.set("auto_backup_games", auto_backup_cfg)

        if game_key in self._auto_backup_interval_widgets:
            checkbox, entry = self._auto_backup_interval_widgets[game_key]
            state = "normal" if enabled else "disabled"
            checkbox.configure(state=state)
            entry.configure(state=state)

    def _game_auto_backup_path_valid(self, game_key: str) -> bool:
        """Return True if the stored auto-backup save path exists on disk."""
        game_cfg = self.settings.get("auto_backup_games", {}).get(game_key, {})
        save_path = game_cfg.get("save_path", "")
        return bool(save_path) and Path(save_path).exists()

    def _on_game_auto_backup_interval_toggle(self, game_key: str):
        interval_enabled = self._auto_backup_interval_enabled_vars[game_key].get()
        auto_backup_cfg: dict = dict(self.settings.get("auto_backup_games", {}))
        game_cfg = dict(auto_backup_cfg.get(game_key, {}))
        game_cfg["interval_enabled"] = interval_enabled
        game_cfg.setdefault(
            "interval_minutes", self._parse_interval_minutes(game_key) or 30
        )
        auto_backup_cfg[game_key] = game_cfg
        self.settings.set("auto_backup_games", auto_backup_cfg)

    def _on_game_auto_backup_interval_minutes_changed(self, game_key: str):
        var = self._auto_backup_interval_minutes_vars[game_key]
        minutes = self._parse_interval_minutes(game_key)
        auto_backup_cfg: dict = dict(self.settings.get("auto_backup_games", {}))
        game_cfg = dict(auto_backup_cfg.get(game_key, {}))
        if minutes is None:
            raw = var.get().strip()
            old_value = game_cfg.get("interval_minutes", 30)
            # Reset before the message: its focus change fires FocusOut,
            # which must see a valid value
            var.set(str(old_value))
            CTkMessageBox.showerror(
                "Invalid Backup Interval",
                f"The backup interval must be a whole number of minutes from "
                f"{self.MIN_INTERVAL_MINUTES} to {self.MAX_INTERVAL_MINUTES}, "
                f'not "{raw}".\n\nThe interval stays at {old_value} minutes.',
                parent=self.parent,
            )
            return
        var.set(str(minutes))
        game_cfg["interval_minutes"] = minutes
        auto_backup_cfg[game_key] = game_cfg
        self.settings.set("auto_backup_games", auto_backup_cfg)

    def _parse_interval_minutes(self, game_key: str) -> int | None:
        """The interval entry as minutes, or None when it is not a whole
        number in MIN_INTERVAL_MINUTES..MAX_INTERVAL_MINUTES."""
        raw = self._auto_backup_interval_minutes_vars[game_key].get().strip()
        try:
            minutes = int(raw)
        except ValueError:
            return None
        if not self.MIN_INTERVAL_MINUTES <= minutes <= self.MAX_INTERVAL_MINUTES:
            return None
        return minutes

    def _choose_game_auto_backup_save(self, game_key: str, profile):
        from er_save_manager.platform.utils import PlatformUtils

        # Offer auto-detected saves first
        found = PlatformUtils.find_all_save_files(profile)
        if found:
            options = [str(p) for p in found]
            if len(options) == 1:
                choice = CTkMessageBox.askyesno(
                    "Use Detected Save",
                    f"Found save file:\n\n{options[0]}\n\nUse this for auto-backup?",
                    parent=self.parent,
                )
                if choice:
                    self._set_game_auto_backup_path(game_key, options[0])
                    return
            elif len(options) > 1:
                from er_save_manager.ui.dialogs.save_selector import (
                    SaveSelectorDialog,
                )

                selected = [
                    SaveSelectorDialog.show(
                        self.parent,
                        found,
                        lambda _p: None,
                        browse_callback=lambda: "__browse__",
                        browse_button_text="Browse...",
                        game_key=game_key,
                    )
                ]

                if selected[0] and selected[0] != "__browse__":
                    self._set_game_auto_backup_path(game_key, selected[0])
                    return

        # Fallback: file browser
        ext_str = " ".join(f"*{e}" for e in profile.extensions)
        file_path = pick_file(
            title=f"Choose Save File for Auto-Backup - {profile.name}",
            filetypes=[(f"{profile.name} Save", ext_str), ("All files", "*.*")],
        )
        if file_path:
            self._set_game_auto_backup_path(game_key, file_path)

    def _set_game_auto_backup_path(self, game_key: str, file_path: str):
        file_path = str(Path(file_path).resolve())
        auto_backup_cfg: dict = dict(self.settings.get("auto_backup_games", {}))
        game_cfg = dict(auto_backup_cfg.get(game_key, {}))
        game_cfg["save_path"] = file_path
        auto_backup_cfg[game_key] = game_cfg
        self.settings.set("auto_backup_games", auto_backup_cfg)
        if game_key in self._auto_backup_path_vars:
            self._auto_backup_path_vars[game_key].set(file_path)

    def _create_ui_settings(self, parent):
        frame = ctk.CTkFrame(parent, corner_radius=12)
        frame.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            frame,
            text="User interface",
            font=("Inter", 12, "bold"),
        ).pack(anchor="w", padx=12, pady=(12, 6))

        theme_frame = ctk.CTkFrame(frame, fg_color="transparent")
        theme_frame.pack(fill="x", padx=12, pady=5)

        ctk.CTkLabel(theme_frame, text="Theme:").pack(side="left", padx=(0, 10))

        theme_value = self.settings.get("theme", "dark")
        if theme_value == "default":
            theme_value = "bright"
        self.theme_var = tk.StringVar(value=theme_value)
        ctk.CTkComboBox(
            theme_frame,
            variable=self.theme_var,
            values=["bright", "dark"],
            state="readonly",
            width=150,
            command=self._on_theme_changed,
        ).pack(side="left")

        ctk.CTkLabel(
            frame,
            text="(Restart required for full theme application)",
            text_color=("gray40", "gray70"),
            font=("Inter", 11),
        ).pack(anchor="w", padx=32, pady=(0, 12))

        scale_frame = ctk.CTkFrame(frame, fg_color="transparent")
        scale_frame.pack(fill="x", padx=12, pady=5)

        ctk.CTkLabel(scale_frame, text="UI scale:").pack(side="left", padx=(0, 10))

        _SCALE_OPTIONS = [
            "100%",
            "125%",
            "150%",
            "175%",
            "200%",
            "250%",
            "300%",
            "Auto",
        ]
        _scale_to_str = {
            1.0: "100%",
            1.25: "125%",
            1.5: "150%",
            1.75: "175%",
            2.0: "200%",
            2.5: "250%",
            3.0: "300%",
        }
        _str_to_scale = {v: k for k, v in _scale_to_str.items()}
        saved_scale = self.settings.get("ui_scale", None)
        initial_str = (
            _scale_to_str.get(saved_scale, "100%")
            if saved_scale is not None
            else "Auto"
        )
        self.scale_var = tk.StringVar(value=initial_str)

        ctk.CTkComboBox(
            scale_frame,
            variable=self.scale_var,
            values=_SCALE_OPTIONS,
            state="readonly",
            width=150,
            command=lambda v: self._on_scale_changed(v, _str_to_scale),
        ).pack(side="left")

        ctk.CTkLabel(
            frame,
            text="Restart required to apply.",
            text_color=("gray40", "gray70"),
            font=("Inter", 11),
            wraplength=520,
            justify="left",
        ).pack(anchor="w", padx=32, pady=(0, 12))

        self.ignore_windows_dpi_var = tk.BooleanVar(
            value=self.settings.get("ignore_windows_dpi", True)
        )
        ctk.CTkCheckBox(
            frame,
            text="Ignore Windows display scaling",
            variable=self.ignore_windows_dpi_var,
            state="normal" if sys.platform == "win32" else "disabled",
            command=self._on_ignore_dpi_changed,
        ).pack(anchor="w", padx=12, pady=5)
        ctk.CTkLabel(
            frame,
            text=(
                "Windows only, on by default. Draws the app at its 100% size, "
                "even when Windows is set to 125% or more. UI Scale still "
                "applies on top; Auto then matches the Windows scale. "
                "Restart required to apply."
            ),
            text_color=("gray40", "gray70"),
            font=("Inter", 11),
            wraplength=520,
            justify="left",
        ).pack(anchor="w", padx=32, pady=(0, 12))

    def _on_scale_changed(self, value: str, str_to_scale: dict) -> None:
        if value == "Auto":
            self.settings.set("ui_scale", None)
        else:
            self.settings.set("ui_scale", str_to_scale.get(value, 1.0))
        CTkMessageBox.showinfo(
            "Scale Changed",
            f"UI scale set to {value}.\n\nRestart the application to apply.",
            parent=self.parent,
        )

    def _on_ignore_dpi_changed(self) -> None:
        self.settings.set("ignore_windows_dpi", self.ignore_windows_dpi_var.get())
        CTkMessageBox.showinfo(
            "Display Scaling Changed",
            "Restart the application to apply.",
            parent=self.parent,
        )

    def _on_key_press(self, event) -> None:
        """Accumulate keypresses and check for the unlock sequence STRAWBERRY.
        Only processes input when the Settings tab is the visible tab.
        """
        try:
            if not self.parent.winfo_ismapped():
                return
        except Exception:
            return
        ch = event.char
        if not ch or not ch.isprintable():
            return
        self._key_buffer = (self._key_buffer + ch.upper())[-10:]
        if self._key_buffer == "STRAWBERRY":
            self._key_buffer = ""
            if not self.settings.get("advanced_mode_unlocked", False):
                self.settings.set("advanced_mode_unlocked", True)
                self._show_unlock_popup()
                self._create_advanced_settings(self._scroll_frame)

    def _show_unlock_popup(self) -> None:
        """Show a small congratulations popup on first unlock."""
        root = self.root if self.root is not None else self.parent
        popup = ctk.CTkToplevel(root)
        popup.title("")
        popup.resizable(False, False)
        popup.transient(root)
        popup.grab_set()

        center_window(popup, 260, 130, parent=root)

        # Tk cannot draw color emoji on Linux, so the image is the primary source
        strawberry = resource_path("icon", "strawberry.png")
        if strawberry.exists():
            from PIL import Image

            ctk.CTkLabel(
                popup,
                text="",
                image=ctk.CTkImage(Image.open(strawberry), size=(48, 48)),
            ).pack(pady=(16, 4))
        else:
            ctk.CTkLabel(
                popup,
                text="\U0001f353",
                font=("Inter", 36),
            ).pack(pady=(16, 4))
        ctk.CTkLabel(
            popup,
            text="You found it",
            font=("Inter", 13, "bold"),
        ).pack()
        ctk.CTkButton(
            popup,
            text="OK",
            width=80,
            command=popup.destroy,
        ).pack(pady=(10, 0))

        popup.after(3000, lambda: popup.destroy() if popup.winfo_exists() else None)

    def _create_advanced_settings(self, parent) -> None:
        """Build the advanced/developer settings section."""
        if self._advanced_frame is not None:
            return

        frame = ctk.CTkFrame(
            parent, corner_radius=12, border_width=1, border_color=("gray60", "gray40")
        )
        frame.pack(fill="x", pady=(0, 10))
        self._advanced_frame = frame

        header = ctk.CTkFrame(frame, fg_color="transparent")
        header.pack(fill="x", padx=12, pady=(12, 6))

        ctk.CTkLabel(
            header,
            text="Advanced",
            font=("Inter", 12, "bold"),
        ).pack(side="left")

        ctk.CTkButton(
            header,
            text="Lock",
            width=60,
            fg_color=("gray70", "gray30"),
            hover_color=("gray60", "gray20"),
            command=self._lock_advanced,
        ).pack(side="right")

        ctk.CTkLabel(
            frame,
            text="These settings bypass safety checks. Use with care.",
            text_color=("gray40", "gray70"),
            font=("Inter", 11),
        ).pack(anchor="w", padx=12, pady=(0, 8))

        # Icon export in Visual Item Picker
        self._icon_export_var = tk.BooleanVar(
            value=self.settings.get("icon_export_enabled", False)
        )
        ctk.CTkCheckBox(
            frame,
            text="Enable icon export in Visual Item Picker",
            variable=self._icon_export_var,
            command=lambda: self.settings.set(
                "icon_export_enabled", self._icon_export_var.get()
            ),
        ).pack(anchor="w", padx=12, pady=5)
        ctk.CTkLabel(
            frame,
            text="Adds a Save Icon button to the Visual Item Picker for exporting item icons.",
            text_color=("gray40", "gray70"),
            font=("Inter", 11),
        ).pack(anchor="w", padx=32, pady=(0, 12))

        # Warped face sliders button in Appearance tab
        self._debug_warped_face_var = tk.BooleanVar(
            value=self.settings.get("debug_warped_face_sliders", False)
        )
        ctk.CTkCheckBox(
            frame,
            text="Show Warped Face Sliders button in Appearance tab",
            variable=self._debug_warped_face_var,
            command=lambda: self.settings.set(
                "debug_warped_face_sliders", self._debug_warped_face_var.get()
            ),
        ).pack(anchor="w", padx=12, pady=5)
        ctk.CTkLabel(
            frame,
            text="Adds a button to edit the hidden secondary face deformation sliders on a selected preset.",
            text_color=("gray40", "gray70"),
            font=("Inter", 11),
            wraplength=560,
            justify="left",
        ).pack(anchor="w", padx=32, pady=(0, 12))

        # Item IDs in the inventory editor lists
        self._show_item_ids_var = tk.BooleanVar(
            value=self.settings.get("show_item_ids", False)
        )
        ctk.CTkCheckBox(
            frame,
            text="Show item IDs in the Inventory editor",
            variable=self._show_item_ids_var,
            command=lambda: self.settings.set(
                "show_item_ids", self._show_item_ids_var.get()
            ),
        ).pack(anchor="w", padx=12, pady=5)
        ctk.CTkLabel(
            frame,
            text=(
                "Appends the full and base item ID to each row of the item browser and "
                "the current inventory. Items missing from the database are listed too."
            ),
            text_color=("gray40", "gray70"),
            font=("Inter", 11),
            wraplength=560,
            justify="left",
        ).pack(anchor="w", padx=32, pady=(0, 12))

        # Custom ID item adder in the inventory editor
        self._custom_item_adder_var = tk.BooleanVar(
            value=self.settings.get("custom_item_adder", False)
        )
        ctk.CTkCheckBox(
            frame,
            text="Enable custom ID item adder in the Inventory editor",
            variable=self._custom_item_adder_var,
            command=lambda: self.settings.set(
                "custom_item_adder", self._custom_item_adder_var.get()
            ),
        ).pack(anchor="w", padx=12, pady=5)
        ctk.CTkLabel(
            frame,
            text=(
                "Adds a Custom ID button to select an item by raw ID and category. "
                "IDs that do not exist in the game can crash it."
            ),
            text_color=("gray40", "gray70"),
            font=("Inter", 11),
            wraplength=560,
            justify="left",
        ).pack(anchor="w", padx=32, pady=(0, 12))

    def _create_launch_settings(self, parent) -> None:
        """CPU 0 exclusion settings - Windows only."""
        import sys

        if sys.platform != "win32":
            return

        frame = ctk.CTkFrame(parent, corner_radius=12)
        frame.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            frame,
            text="Performance",
            font=("Inter", 12, "bold"),
        ).pack(anchor="w", padx=12, pady=(12, 6))

        self._cpu0_exclude_var = tk.BooleanVar(
            value=self.settings.get("cpu0_exclude_on_launch", False)
        )
        ctk.CTkCheckBox(
            frame,
            text="Exclude CPU 0 from Elden Ring, Nightreign and DS3 affinity on launch",
            variable=self._cpu0_exclude_var,
            command=lambda: self.settings.set(
                "cpu0_exclude_on_launch", self._cpu0_exclude_var.get()
            ),
        ).pack(anchor="w", padx=12, pady=5)
        ctk.CTkLabel(
            frame,
            text=(
                "When eldenring.exe, nightreign.exe or darksoulsiii.exe is detected, "
                "CPU 0 is removed from its affinity mask. "
                "Can reduce stutter caused by Windows scheduling on core 0."
            ),
            text_color=("gray40", "gray70"),
            font=("Inter", 11),
            wraplength=560,
            justify="left",
        ).pack(anchor="w", padx=32, pady=(0, 12))

    def _on_verbose_logging_changed(self) -> None:
        enabled = self.verbose_logging_var.get()
        self.settings.set("verbose_logging", enabled)
        verbose_log.set_enabled(enabled)

    def _lock_advanced(self) -> None:
        """Hide the advanced section and clear the unlock flag."""
        self.settings.set("advanced_mode_unlocked", False)
        self.settings.set("icon_export_enabled", False)
        self.settings.set("debug_warped_face_sliders", False)
        self.settings.set("show_item_ids", False)
        self.settings.set("custom_item_adder", False)
        if self._advanced_frame is not None:
            self._advanced_frame.destroy()
            self._advanced_frame = None

    def reset_to_defaults(self):
        if CTkMessageBox.askyesno(
            "Reset Settings",
            "Are you sure you want to reset all settings to defaults?\n\nThis cannot be undone.",
            parent=self.parent,
        ):
            self.settings.reset_to_defaults()
            verbose_log.set_enabled(False)
            self.show_eac_warning_var.set(True)
            self.remember_location_var.set(True)
            self.show_linux_save_warning_var.set(True)
            self.show_update_notifications_var.set(True)
            self.show_backup_pruning_warning_var.set(True)
            for var in self._warning_vars.values():
                var.set(True)
            self.compress_backups_var.set(True)
            self.max_backups_var.set("50")
            self.theme_var.set("dark")
            if hasattr(self, "scale_var"):
                self.scale_var.set("100%")
            for var in self._auto_backup_enabled_vars.values():
                var.set(False)
            for var in self._auto_backup_path_vars.values():
                var.set("(not configured)")
            for var in self._auto_backup_interval_enabled_vars.values():
                var.set(False)
            for var in self._auto_backup_interval_minutes_vars.values():
                var.set("30")
            for checkbox, entry in self._auto_backup_interval_widgets.values():
                checkbox.configure(state="disabled")
                entry.configure(state="disabled")
            if self._advanced_frame is not None:
                self._advanced_frame.destroy()
                self._advanced_frame = None
            if hasattr(self, "verbose_logging_var"):
                self.verbose_logging_var.set(False)
            if hasattr(self, "_cpu0_exclude_var"):
                self._cpu0_exclude_var.set(False)
                self.settings.set("cpu0_exclude_on_launch", False)
            if hasattr(self, "_icon_export_var"):
                self._icon_export_var.set(False)
            if hasattr(self, "_debug_warped_face_var"):
                self._debug_warped_face_var.set(False)
            if hasattr(self, "_show_item_ids_var"):
                self._show_item_ids_var.set(False)
            if hasattr(self, "_custom_item_adder_var"):
                self._custom_item_adder_var.set(False)
            notify(self.parent, "Settings have been reset to defaults.", "success")

    def _on_theme_changed(self, value=None):
        theme = self.theme_var.get()
        self.settings.set("theme", theme)
        CTkMessageBox.showinfo(
            "Theme Changed",
            f"Theme changed to {theme}.\n\nRestart the application for full effect.",
            parent=self.parent,
        )
