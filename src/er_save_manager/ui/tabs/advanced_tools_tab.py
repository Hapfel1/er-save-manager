"""Advanced Tools Tab (customtkinter version)."""

import contextlib
import tkinter as tk
from pathlib import Path

import customtkinter as ctk

from er_save_manager.backup.manager import BackupManager
from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui.messagebox import CTkMessageBox
from er_save_manager.ui.pending import save_writable, write_failed
from er_save_manager.ui.popups import reopenable
from er_save_manager.ui.toast import notify


class AdvancedToolsTab:
    """Tab for advanced save file operations (customtkinter version)."""

    def __init__(
        self,
        parent,
        get_save_file_callback,
        get_save_path_callback,
        reload_callback,
        show_toast_callback,
    ):
        """
        Initialize advanced tools tab

        Args:
            parent: Parent widget
            get_save_file_callback: Function that returns current save file
            get_save_path_callback: Function that returns save file path
            reload_callback: Function to reload save file
        """
        self.parent = parent
        self.get_save_file = get_save_file_callback
        self.get_save_path = get_save_path_callback
        self.show_toast = show_toast_callback
        self.reload_save = reload_callback
        self.save_info_text = None

    def setup_ui(self):
        """Setup the advanced tools tab UI."""
        scroll_frame = ctk.CTkScrollableFrame(self.parent, fg_color="transparent")
        scroll_frame.pack(fill=tk.BOTH, expand=True)
        from er_save_manager.ui.utils import bind_mousewheel

        bind_mousewheel(scroll_frame)

        ctk.CTkLabel(
            scroll_frame,
            text="Advanced Tools",
            font=("Inter", 14, "bold"),
        ).pack(pady=10)

        info_frame = ctk.CTkFrame(scroll_frame, corner_radius=12)
        info_frame.pack(fill="x", padx=20, pady=10)

        ctk.CTkLabel(
            info_frame,
            text="Save information",
            font=("Inter", 12, "bold"),
        ).pack(anchor="w", padx=12, pady=(12, 6))

        self.save_info_text = ctk.CTkTextbox(
            info_frame,
            height=150,
            font=("Consolas", 12),
            wrap="word",
            fg_color=ds.LIST_BG,
            corner_radius=8,
        )
        self.save_info_text.configure(state="disabled")
        self.save_info_text.pack(fill="x", padx=12, pady=(0, 12))

        tools_frame = ctk.CTkFrame(scroll_frame, corner_radius=12)
        tools_frame.pack(fill="x", padx=20, pady=10)

        ctk.CTkLabel(
            tools_frame,
            text="Tools",
            font=("Inter", 12, "bold"),
        ).pack(anchor="w", padx=12, pady=(12, 6))

        ctk.CTkButton(
            tools_frame,
            text="Validate Save File",
            command=self.validate_save,
            width=200,
        ).pack(pady=5, padx=12)

        ctk.CTkButton(
            tools_frame,
            text="Recalculate All Checksums",
            command=self.recalculate_checksums,
            width=200,
        ).pack(pady=5, padx=12)

        ctk.CTkButton(
            tools_frame,
            text="Game Settings...",
            command=self.open_game_settings,
            width=200,
        ).pack(pady=5, padx=12)

        ctk.CTkButton(
            tools_frame,
            text="Refresh Information",
            command=self.update_save_info,
            width=200,
        ).pack(pady=5, padx=12)

        ctk.CTkButton(
            tools_frame,
            text="Open Log Folder",
            command=self._open_log_folder,
            width=200,
        ).pack(pady=(5, 12), padx=12)

    def _open_log_folder(self):
        from er_save_manager.ui import verbose_log

        verbose_log.open_log_folder(self.parent)

    @reopenable
    def open_game_settings(self):
        """Edit the in-game options stored in the save."""
        from er_save_manager.ui.dialogs.game_settings import open_game_settings

        open_game_settings(
            self.parent, self.get_save_file(), self.get_save_path(), self.show_toast
        )

    def update_save_info(self):
        """Update save information display."""
        save_file = self.get_save_file()
        if not save_file:
            self.save_info_text.configure(state="normal")
            self.save_info_text.delete("1.0", tk.END)
            self.save_info_text.insert("1.0", "No save file loaded")
            self.save_info_text.configure(state="disabled")
            return

        try:
            info = []
            info.append("SAVE FILE INFORMATION")
            info.append("=" * 40)
            platform = getattr(save_file, "platform", "pc")
            info.append(
                "Platform: "
                + {"ps": "PlayStation", "switch2": "Switch 2", "xbox": "Xbox"}.get(
                    platform, "PC"
                )
            )
            info.append(f"Magic: {save_file.magic.hex()}")

            if save_file.user_data_10_parsed and not getattr(save_file, "is_ps", False):
                ud10 = save_file.user_data_10_parsed
                info.append(f"SteamID: {ud10.steam_id}")

            active_slots = save_file.get_active_slots()
            info.append(f"Active Characters: {len(active_slots)}")

            save_path = self.get_save_path()
            if save_path:
                try:
                    size_mb = Path(save_path).stat().st_size / (1024 * 1024)
                    info.append(f"File Size: {size_mb:.2f} MB")
                except OSError:
                    info.append("File Size: file not found on disk")

            self.save_info_text.configure(state="normal")
            self.save_info_text.delete("1.0", tk.END)
            self.save_info_text.insert("1.0", "\n".join(info))
            self.save_info_text.configure(state="disabled")

        except Exception as e:
            self.save_info_text.configure(state="normal")
            self.save_info_text.delete("1.0", tk.END)
            self.save_info_text.insert("1.0", f"Error loading info: {str(e)}")
            self.save_info_text.configure(state="disabled")

    def validate_save(self):
        """Validate save file integrity."""
        save_file = self.get_save_file()
        if not save_file:
            notify(self.parent, "Load a save file first.", "warning")
            return

        try:
            issues = []

            # Basic header presence check (avoid strict magic comparisons)
            try:
                _ = save_file.magic  # raises when the header is missing
            except Exception:
                issues.append("- Missing/invalid file header (magic bytes)")

            active_slots = save_file.get_active_slots()
            if len(active_slots) == 0:
                issues.append("- No active character slots found")

            # Check file size against in-memory data length instead of a fixed constant
            save_path = self.get_save_path()
            size = None
            if save_path:
                try:
                    size = Path(save_path).stat().st_size
                except OSError:
                    issues.append(f"- The save file is no longer on disk: {save_path}")
            if size is not None:
                try:
                    expected_size = len(save_file._raw_data)
                except Exception:
                    expected_size = None

                if expected_size is not None and size != expected_size:
                    issues.append(
                        f"- File size {size} bytes (expected {expected_size})"
                    )

            # PS saves have no per-slot checksums
            if not getattr(save_file, "is_ps", False):
                try:
                    from er_save_manager.fixes.checksum import check_slot_checksum

                    for i, slot in enumerate(save_file.character_slots):
                        if slot.is_empty():
                            continue
                        valid, stored, computed = check_slot_checksum(save_file, i)
                        if not valid:
                            issues.append(
                                f"- Slot {i + 1}: Invalid checksum (stored {stored[:8]}... computed {computed[:8]}...)"
                            )
                except Exception:
                    pass

            # Check character data safely via accessors on UserDataX
            for i, slot in enumerate(save_file.characters):
                try:
                    if slot.is_empty():
                        continue
                except Exception:
                    continue

                name = None
                with contextlib.suppress(Exception):
                    name = slot.get_character_name()
                if not name:
                    issues.append(f"- Slot {i + 1}: Character has no name")

                level = None
                with contextlib.suppress(Exception):
                    level = slot.get_level()
                if level is None or level <= 0:
                    issues.append(f"- Slot {i + 1}: Character level is 0")

            if not issues:
                notify(
                    self.parent,
                    "Save file validation passed.\n\nNo critical issues detected.",
                    "success",
                )
            else:
                message = "Validation found potential issues:\n\n" + "\n".join(issues)
                CTkMessageBox.showwarning(
                    "Validation Results", message, parent=self.parent
                )

        except Exception as e:
            CTkMessageBox.showerror(
                "Validation Error",
                f"Failed to validate save:\n{e}",
                parent=self.parent,
            )

    def recalculate_checksums(self):
        """Recalculate all checksums in save file."""
        save_file = self.get_save_file()
        if not save_file:
            notify(self.parent, "Load a save file first.", "warning")
            return

        if getattr(save_file, "is_ps", False):
            notify(self.parent, "Console saves do not use slot checksums.", "info")
            return

        save_path = self.get_save_path()
        if not save_path:
            CTkMessageBox.showerror(
                "No Save File", "Save path not available", parent=self.parent
            )
            return
        if not save_writable():
            return

        try:
            BackupManager(Path(save_path)).create_backup(
                description="before_checksum_recalc",
                operation="advanced_recalculate_checksums",
                save=save_file,
            )
        except Exception as e:
            CTkMessageBox.showerror(
                "Recalculation Error",
                f"Could not back up the save, nothing was changed:\n{e}",
                parent=self.parent,
            )
            return

        save_file.recalculate_checksums()
        try:
            save_file.to_file(save_path)
        except OSError as exc:
            write_failed(exc, self.parent)
            return
        self.reload_save()
        self.update_save_info()
        self.show_toast("Checksums recalculated successfully", duration=2500)
