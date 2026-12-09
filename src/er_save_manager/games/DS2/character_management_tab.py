"""
DS2 character management tab.

Copy, transfer, swap, export, import, and delete character slots.
"""

from __future__ import annotations

import contextlib
import tkinter as tk
from pathlib import Path

import customtkinter as ctk

from er_save_manager.games.DS2.character_ops import DS2CharacterOperations
from er_save_manager.games.DS2.save import DS2Save, SlotState
from er_save_manager.games.game_profiles import PROFILES_BY_KEY, find_save_paths
from er_save_manager.games.ps_userdata import save_identity
from er_save_manager.ui.dialogs.save_selector import SaveSelectorDialog
from er_save_manager.ui.messagebox import CTkMessageBox
from er_save_manager.ui.pending import guard_before_write, save_writable, write_failed
from er_save_manager.ui.toast import notify
from er_save_manager.ui.utils import bind_mousewheel, pick_file

# Shown after any operation that writes a character into a slot that
# already had cached load-screen info (copy, swap, transfer, import).
# DS2's character-select screen reads its own cached summary (see
# save.py: entry 0 / entry 22) which this tool keeps in sync for the
# name, but the game itself only fully refreshes that summary the next
# time it actually loads the save, same as on DSR and DS3.
STALE_SUMMARY_NOTE = (
    "In-game, this slot may still show the old character until you load it once."
)


class _BackupFailed(Exception):
    """A backup before an operation failed. Kept apart from RuntimeError,
    which the operations raise for a never-created target slot."""


_DS2_FILETYPES = [("DS2 Character", "*.ds2c"), ("All files", "*.*")]
_SAVE_FILETYPES = [("DS2 save files", "*.sl2 userdata*"), ("All files", "*.*")]


class DS2CharacterManagementTab:
    """
    Args:
        parent: parent widget the tab content is built into.
        get_save: callable returning the current DS2Save, or None if unloaded.
        get_save_path: callable returning the current save file path.
        reload_save: callable to reload the save file after a write.
        show_toast: callable(message, duration) for transient status messages.
        is_game_running: optional callable() -> bool.
    """

    def __init__(
        self,
        parent,
        get_save,
        get_save_path,
        reload_save,
        show_toast,
        is_game_running=None,
        open_community=None,
    ) -> None:
        self.parent = parent
        self.get_save = get_save
        self.get_save_path = get_save_path
        self.reload_save = reload_save
        self.show_toast = show_toast
        # Opens the community character browser, None to leave the bar out
        self._open_community = open_community
        self.is_game_running = is_game_running

        self.operation_var = None
        self.operation_map: dict[str, str] = {}
        self.ops_scrollable = None

        self.copy_from_var = None
        self.copy_to_var = None
        self.transfer_from_var = None
        self.swap_a_var = None
        self.swap_b_var = None
        self.export_slot_var = None
        self.import_slot_var = None
        self.delete_slot_var = None

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------

    def setup_ui(self) -> None:
        scroll_frame = ctk.CTkScrollableFrame(self.parent, fg_color="transparent")
        scroll_frame.pack(fill="both", expand=True)
        bind_mousewheel(scroll_frame)

        ctk.CTkLabel(
            scroll_frame, text="Character Management", font=("Inter", 16, "bold")
        ).pack(pady=10)

        if self._open_community is not None:
            from er_save_manager.ui.dialogs.community_dialogs import library_bar

            library_bar(scroll_frame, self._open_community)

        selector_frame = ctk.CTkFrame(scroll_frame, corner_radius=10)
        selector_frame.pack(fill="x", padx=20, pady=10)
        ctk.CTkLabel(
            selector_frame, text="Select operation", font=("Inter", 12, "bold")
        ).pack(anchor="w", padx=15, pady=(10, 5))

        selector_controls = ctk.CTkFrame(selector_frame, fg_color="transparent")
        selector_controls.pack(fill="x", padx=15, pady=(5, 15))

        operations = [
            ("Copy Character", "copy"),
            ("Transfer to Another Save", "transfer"),
            ("Swap Slots", "swap"),
            ("Export Character", "export"),
            ("Import Character", "import"),
            ("Delete Character", "delete"),
            ("Copy to Another Extension", "extension"),
        ]
        self.operation_map = dict(operations)
        self.operation_var = tk.StringVar(value=operations[0][0])

        ctk.CTkComboBox(
            selector_controls,
            variable=self.operation_var,
            values=[label for label, _ in operations],
            state="readonly",
            width=280,
            command=lambda _v: self._update_panel(),
        ).pack(side="left")

        self.ops_panel = ctk.CTkFrame(scroll_frame, corner_radius=10)
        self.ops_panel.pack(fill="both", expand=True, padx=20, pady=10)
        self.ops_scrollable = ctk.CTkScrollableFrame(
            self.ops_panel, fg_color="transparent"
        )
        self.ops_scrollable.pack(fill="both", expand=True, padx=15, pady=15)
        bind_mousewheel(self.ops_scrollable)

        self._update_panel()

    def refresh(self) -> None:
        """Rebuild the current operation panel so slot dropdowns reflect
        the just-loaded save. Called after loading or reloading a save."""
        if self.ops_scrollable is not None:
            self._update_panel()

    def _update_panel(self) -> None:
        for widget in self.ops_scrollable.winfo_children():
            widget.destroy()

        operation = self.operation_map.get(self.operation_var.get(), "copy")
        {
            "copy": self._setup_copy_panel,
            "transfer": self._setup_transfer_panel,
            "swap": self._setup_swap_panel,
            "export": self._setup_export_panel,
            "import": self._setup_import_panel,
            "delete": self._setup_delete_panel,
            "extension": self._setup_extension_panel,
        }[operation]()

    def _slot_display_names(self, save: DS2Save | None = None) -> list[str]:
        save = save or self.get_save()
        if save is None:
            return [f"Slot {i + 1} - (no save loaded)" for i in range(10)]

        names = []
        for i in range(10):
            state = save.slot_state(i)
            if state is SlotState.CHARACTER:
                names.append(f"Slot {i + 1} - {save.slot_display_name(i)}")
            else:
                names.append(f"Slot {i + 1} - ({state.value})")
        return names

    def _character_slot_names(self, save: DS2Save | None = None) -> list[str]:
        """Labels of the slots holding a named character, the sources for copy
        and the targets for delete. A slot that was never created or is still
        before character creation has nothing to copy or delete. With no such
        slot every slot is listed, so the picker is never empty and the
        operation reports the empty slot."""
        save = save or self.get_save()
        names = self._slot_display_names(save)
        if save is None:
            return names
        sources = [
            name
            for i, name in enumerate(names)
            if save.slot_state(i) is SlotState.CHARACTER
        ]
        return sources or names

    @staticmethod
    def _slot_index_from_display(value: str) -> int:
        """0-based slot index of a "Slot N - ..." label."""
        return int(value.split(" - ")[0].removeprefix("Slot ")) - 1

    # ------------------------------------------------------------------
    # Panels
    # ------------------------------------------------------------------

    def _labeled_slot_combo(self, parent, label_text, values, initial_index=0):
        ctk.CTkLabel(parent, text=label_text).pack(side="left", padx=(0, 5))
        var = tk.StringVar(value=values[initial_index])
        ctk.CTkComboBox(
            parent, variable=var, values=values, state="readonly", width=220
        ).pack(side="left", padx=5)
        return var

    def _setup_copy_panel(self) -> None:
        ctk.CTkLabel(
            self.ops_scrollable,
            text="Copy a character from one slot to another in the same save file.",
            text_color=("gray40", "gray70"),
        ).pack(anchor="w", pady=(0, 10))

        row = ctk.CTkFrame(self.ops_scrollable, fg_color="transparent")
        row.pack(fill="x", pady=5)

        sources = self._character_slot_names()
        names = self._slot_display_names()
        self.copy_from_var = self._labeled_slot_combo(row, "From:", sources, 0)
        # Default the destination to a slot other than the source.
        to_index = 1 if self._slot_index_from_display(sources[0]) != 1 else 0
        self.copy_to_var = self._labeled_slot_combo(row, "To:", names, to_index)
        ctk.CTkButton(row, text="Copy Character", command=self._copy_character).pack(
            side="left", padx=15
        )

    def _setup_transfer_panel(self) -> None:
        ctk.CTkLabel(
            self.ops_scrollable,
            text="Transfer a character to a slot in a different save file.",
            text_color=("gray40", "gray70"),
        ).pack(anchor="w", pady=(0, 10))

        row = ctk.CTkFrame(self.ops_scrollable, fg_color="transparent")
        row.pack(fill="x", pady=5)

        names = self._slot_display_names()
        self.transfer_from_var = self._labeled_slot_combo(row, "From:", names, 0)
        ctk.CTkButton(
            row, text="Select Target Save...", command=self._transfer_character
        ).pack(side="left", padx=15)

    def _setup_swap_panel(self) -> None:
        ctk.CTkLabel(
            self.ops_scrollable,
            text="Exchange two character slots in the same save file.",
            text_color=("gray40", "gray70"),
        ).pack(anchor="w", pady=(0, 10))

        row = ctk.CTkFrame(self.ops_scrollable, fg_color="transparent")
        row.pack(fill="x", pady=5)

        names = self._slot_display_names()
        self.swap_a_var = self._labeled_slot_combo(row, "Slot A:", names, 0)
        self.swap_b_var = self._labeled_slot_combo(row, "Slot B:", names, 1)
        ctk.CTkButton(row, text="Swap Slots", command=self._swap_characters).pack(
            side="left", padx=15
        )

    def _setup_export_panel(self) -> None:
        ctk.CTkLabel(
            self.ops_scrollable,
            text="Save a character to a standalone .ds2c file for backup or sharing.",
            text_color=("gray40", "gray70"),
        ).pack(anchor="w", pady=(0, 10))

        row = ctk.CTkFrame(self.ops_scrollable, fg_color="transparent")
        row.pack(fill="x", pady=5)

        names = self._slot_display_names()
        self.export_slot_var = self._labeled_slot_combo(row, "Slot:", names, 0)
        ctk.CTkButton(
            row, text="Export Character...", command=self._export_character
        ).pack(side="left", padx=15)

    def _setup_import_panel(self) -> None:
        ctk.CTkLabel(
            self.ops_scrollable,
            text="Load a character from a .ds2c file into a slot.",
            text_color=("gray40", "gray70"),
        ).pack(anchor="w", pady=(0, 10))

        row = ctk.CTkFrame(self.ops_scrollable, fg_color="transparent")
        row.pack(fill="x", pady=5)

        names = self._slot_display_names()
        self.import_slot_var = self._labeled_slot_combo(row, "To Slot:", names, 0)
        ctk.CTkButton(
            row, text="Import Character...", command=self._import_character
        ).pack(side="left", padx=15)

    def _setup_extension_panel(self) -> None:
        ctk.CTkLabel(
            self.ops_scrollable,
            text=(
                "Copy this save to another extension (vanilla or Seamless Co-op). "
                "The current file is not changed."
            ),
            font=("Inter", 11),
            text_color=("gray40", "gray70"),
        ).pack(anchor=tk.W, pady=10)
        ctk.CTkButton(
            self.ops_scrollable,
            text="Choose Extension...",
            command=self._open_extension_copy,
            width=180,
        ).pack(anchor=tk.W, pady=10)

    def _open_extension_copy(self) -> None:
        from er_save_manager.ui.dialogs.extension_copy import open_extension_copy

        open_extension_copy(
            self.parent,
            "dark_souls_2",
            self.get_save_path(),
            on_done=lambda message: self.show_toast(message, duration=4000),
            is_game_running=self.is_game_running,
        )

    def _setup_delete_panel(self) -> None:
        ctk.CTkLabel(
            self.ops_scrollable,
            text="Clear a character slot (creates a backup first).",
            text_color=("red", "red"),
        ).pack(anchor="w", pady=(0, 10))

        row = ctk.CTkFrame(self.ops_scrollable, fg_color="transparent")
        row.pack(fill="x", pady=5)

        names = self._character_slot_names()
        self.delete_slot_var = self._labeled_slot_combo(row, "Slot:", names, 0)
        ctk.CTkButton(
            row,
            text="Delete Character",
            command=self._delete_character,
            fg_color=("red", "darkred"),
            hover_color=("darkred", "red"),
        ).pack(side="left", padx=15)

    # ------------------------------------------------------------------
    # Shared helpers
    # ------------------------------------------------------------------

    def _check_game_not_running(self) -> bool:
        if self.is_game_running and self.is_game_running():
            return False
        return True

    def _require_save(self) -> DS2Save | None:
        save = self.get_save()
        if save is None:
            notify(self.parent, "Load a save file first.", "warning")
        return save

    def _backup(self, save_path, description: str, operation: str) -> None:
        """Raises when the backup fails, so the operation does not go ahead."""
        if not save_path:
            return
        from er_save_manager.backup.manager import BackupManager

        try:
            BackupManager(Path(save_path)).create_backup(
                description=description, operation=operation
            )
        except Exception as exc:
            raise _BackupFailed(f"Backup failed: {exc}") from exc

    def _confirm_uninitialized_override(self, message: str) -> bool:
        """Show the uninitialized-slot warning and ask whether to proceed
        anyway."""
        return CTkMessageBox.askyesno(
            "Slot Never Created In-Game",
            message + "\n\nWrite anyway?",
            parent=self.parent,
        )

    def _write(self, save: DS2Save) -> bool:
        """Write the loaded save; a failure reloads it from disk, which drops
        the operation's in-memory change."""
        save_path = self.get_save_path()
        if not save_path:
            return True
        try:
            save.save_to_file(save_path)
        except Exception as exc:
            write_failed(exc, self.parent)
            return False
        return True

    def _write_and_reload(self, save: DS2Save, toast_message: str) -> bool:
        if not self._write(save):
            return False
        if self.reload_save:
            self.reload_save()
        self.show_toast(f"{toast_message} {STALE_SUMMARY_NOTE}", duration=4000)
        return True

    # ------------------------------------------------------------------
    # Operations
    # ------------------------------------------------------------------

    def _copy_character(self) -> None:
        if not guard_before_write("copy the character"):
            return
        if not self._check_game_not_running():
            return
        save = self._require_save()
        if save is None:
            return

        from_slot = self._slot_index_from_display(self.copy_from_var.get())
        to_slot = self._slot_index_from_display(self.copy_to_var.get())
        if from_slot == to_slot:
            CTkMessageBox.showerror(
                "Same Slot",
                "Source and destination slots must differ.",
                parent=self.parent,
            )
            return

        from_name = save.characters[from_slot].name
        if not from_name:
            notify(self.parent, f"Slot {from_slot + 1} is empty.", "warning")
            return

        to_name = save.characters[to_slot].name
        if to_name and not CTkMessageBox.askyesno(
            "Overwrite?",
            f"Slot {to_slot + 1} contains '{to_name}'.\n\n"
            f"Overwrite with '{from_name}'?",
            parent=self.parent,
        ):
            return
        if not save_writable():
            return

        try:
            self._backup(
                self.get_save_path(),
                f"before_copy_{from_name}_slot{from_slot + 1}_to_slot{to_slot + 1}",
                "copy_character",
            )
            DS2CharacterOperations.copy_slot(save, from_slot, to_slot)
        except RuntimeError as warning:
            if not self._confirm_uninitialized_override(str(warning)):
                return
            DS2CharacterOperations.copy_slot(save, from_slot, to_slot, force=True)
        except Exception as e:
            CTkMessageBox.showerror(
                "Copy Failed", f"Copy failed:\n{e}", parent=self.parent
            )
            return

        self._write_and_reload(
            save, f"Character '{from_name}' copied to Slot {to_slot + 1}."
        )

    def _swap_characters(self) -> None:
        if not guard_before_write("swap the characters"):
            return
        if not self._check_game_not_running():
            return
        save = self._require_save()
        if save is None:
            return

        slot_a = self._slot_index_from_display(self.swap_a_var.get())
        slot_b = self._slot_index_from_display(self.swap_b_var.get())
        if slot_a == slot_b:
            CTkMessageBox.showerror(
                "Same Slot", "Slots must differ.", parent=self.parent
            )
            return
        if not save_writable():
            return

        try:
            self._backup(
                self.get_save_path(),
                f"before_swap_{slot_a + 1}_and_{slot_b + 1}",
                "swap_characters",
            )
            DS2CharacterOperations.swap_slots(save, slot_a, slot_b)
        except RuntimeError as warning:
            if not self._confirm_uninitialized_override(str(warning)):
                return
            DS2CharacterOperations.swap_slots(save, slot_a, slot_b, force=True)
        except Exception as e:
            CTkMessageBox.showerror(
                "Swap Failed", f"Swap failed:\n{e}", parent=self.parent
            )
            return

        self._write_and_reload(
            save, f"Swapped Slot {slot_a + 1} and Slot {slot_b + 1}."
        )

    def _export_character(self) -> None:
        if not guard_before_write("export the character"):
            return
        save = self._require_save()
        if save is None:
            return

        slot = self._slot_index_from_display(self.export_slot_var.get())
        character = save.characters[slot]
        if not character.name:
            notify(self.parent, f"Slot {slot + 1} is empty.", "warning")
            return

        save_path = self.get_save_path()
        initialdir = str(Path(save_path).parent) if save_path else None
        output_path = pick_file(
            title="Export Character",
            initialdir=initialdir,
            filetypes=_DS2_FILETYPES,
            save=True,
            defaultextension=".ds2c",
            initialfile=f"{character.name}.ds2c",
        )
        if not output_path:
            return

        try:
            DS2CharacterOperations.export_character(save, slot, output_path)
        except Exception as e:
            CTkMessageBox.showerror(
                "Export Failed", f"Export failed:\n{e}", parent=self.parent
            )
            return

        notify(
            self.parent,
            f"Character '{character.name}' exported to:\n{output_path}",
            "success",
        )

    @contextlib.contextmanager
    def _dialogs_on(self, parent):
        """Parent this tab's prompts to parent (a window over the main one)."""
        own = self.parent
        self.parent = parent or own
        try:
            yield
        finally:
            self.parent = own

    def _import_character(self) -> None:
        if not guard_before_write("import a character"):
            return
        if not self._check_game_not_running():
            return
        save = self._require_save()
        if save is None:
            return

        save_path = self.get_save_path()
        initialdir = str(Path(save_path).parent) if save_path else None
        input_path = pick_file(
            title="Import Character", initialdir=initialdir, filetypes=_DS2_FILETYPES
        )
        if not input_path:
            return
        self.import_file(
            input_path, self._slot_index_from_display(self.import_slot_var.get())
        )

    def import_file(self, input_path, to_slot: int, parent=None) -> bool:
        """Import a .ds2c file into to_slot with the same checks, backup and
        reload as Import Character; True once written."""
        with self._dialogs_on(parent):
            return self._import_file(input_path, to_slot)

    def _import_file(self, input_path, to_slot: int) -> bool:
        if not self._check_game_not_running():
            return False
        save = self._require_save()
        if save is None:
            return False
        save_path = self.get_save_path()
        try:
            profile_data, big_data = DS2CharacterOperations.read_export(input_path)
            DS2CharacterOperations.check_export_fits(
                save, to_slot, profile_data, big_data
            )
        except ValueError as e:
            CTkMessageBox.showerror(
                "Import Failed",
                f"{Path(input_path).name} cannot be imported.\n\n{e}",
                parent=self.parent,
            )
            return False
        to_name = save.characters[to_slot].name
        if to_name and not CTkMessageBox.askyesno(
            "Overwrite?",
            f"Slot {to_slot + 1} contains '{to_name}'.\n\nOverwrite?",
            parent=self.parent,
        ):
            return False
        if not save_writable():
            return False

        try:
            self._backup(
                save_path, f"before_import_to_slot_{to_slot + 1}", "import_character"
            )
            name = DS2CharacterOperations.import_character(save, to_slot, input_path)
        except RuntimeError as warning:
            if not self._confirm_uninitialized_override(str(warning)):
                return False
            name = DS2CharacterOperations.import_character(
                save, to_slot, input_path, force=True
            )
        except Exception as e:
            CTkMessageBox.showerror(
                "Import Failed", f"Import failed:\n{e}", parent=self.parent
            )
            return False

        return self._write_and_reload(
            save, f"Character '{name}' imported to Slot {to_slot + 1}."
        )

    def _delete_character(self) -> None:
        if not guard_before_write("delete the character"):
            return
        if not self._check_game_not_running():
            return
        save = self._require_save()
        if save is None:
            return

        slot = self._slot_index_from_display(self.delete_slot_var.get())
        character = save.characters[slot]
        if not character.name:
            notify(self.parent, f"Slot {slot + 1} is already empty.", "info")
            return

        name = save.slot_display_name(slot)
        shown = f"'{name}'" if name else "(no name)"
        if not CTkMessageBox.askyesno(
            "Delete Character",
            f"Delete character {shown} from Slot {slot + 1}?\n\n"
            "This will create a backup first.",
            parent=self.parent,
        ):
            return
        if not save_writable():
            return

        try:
            self._backup(
                self.get_save_path(),
                f"before_delete_{name}_slot_{slot + 1}",
                "delete_character",
            )
            DS2CharacterOperations.delete_slot(save, slot)
        except Exception as e:
            CTkMessageBox.showerror(
                "Delete Failed", f"Delete failed:\n{e}", parent=self.parent
            )
            return

        if not self._write(save):
            return
        if self.reload_save:
            self.reload_save()
        self.show_toast(f"Character deleted from Slot {slot + 1}.", duration=2500)

    # ------------------------------------------------------------------
    # Transfer (cross-save, with auto-find)
    # ------------------------------------------------------------------

    def _browse_target_save_manually(self) -> str | None:
        save_path = self.get_save_path()
        initialdir = str(Path(save_path).parent) if save_path else None
        return pick_file(
            title="Select target save file",
            initialdir=initialdir,
            filetypes=_SAVE_FILETYPES,
        )

    def _select_target_save_file(self) -> str | None:
        """Auto-find DS2 saves in common locations, offer a picker with a
        manual browse fallback, same pattern as the ER management tab."""
        profile = PROFILES_BY_KEY["dark_souls_2"]
        found_saves = find_save_paths(profile)

        current_path = self.get_save_path()
        if current_path:
            current_resolved = Path(current_path).resolve()
            found_saves = [p for p in found_saves if p.resolve() != current_resolved]

        if found_saves:
            return SaveSelectorDialog.show(
                self.parent,
                found_saves,
                lambda path: None,
                browse_callback=self._browse_target_save_manually,
                browse_button_text="Browse Manually",
                game_key="dark_souls_2",
            )
        return self._browse_target_save_manually()

    def _select_target_slot(self, target_save: DS2Save, target_path: str) -> int | None:
        from er_save_manager.ui.dialogs.slot_picker import pick_target_slot

        return pick_target_slot(
            self.parent,
            target_path,
            self._slot_display_names(target_save),
            self._slot_index_from_display,
        )

    def _transfer_character(self) -> None:
        if not guard_before_write("transfer the character"):
            return
        if not self._check_game_not_running():
            return
        save = self._require_save()
        if save is None:
            return

        from_slot = self._slot_index_from_display(self.transfer_from_var.get())
        from_character = save.characters[from_slot]
        if not from_character.name:
            notify(self.parent, f"Slot {from_slot + 1} is empty.", "warning")
            return

        target_path = self._select_target_save_file()
        if not target_path:
            return

        current_path = self.get_save_path()
        if current_path and save_identity(target_path) == save_identity(current_path):
            notify(self.parent, "Select a different target save file.", "warning")
            return

        try:
            target_save = DS2Save.from_file(target_path)
        except Exception as e:
            CTkMessageBox.showerror(
                "Load Failed", f"Failed to load target save:\n{e}", parent=self.parent
            )
            return

        to_slot = self._select_target_slot(target_save, target_path)
        if to_slot is None:
            return

        try:
            self._backup(
                current_path,
                f"before_transfer_slot_{from_slot + 1}_to_other_save",
                "transfer_character",
            )
            self._backup(
                target_path,
                f"before_receive_character_to_slot_{to_slot + 1}",
                "receive_character",
            )
            DS2CharacterOperations.transfer_slot(save, from_slot, target_save, to_slot)
        except RuntimeError as warning:
            if not self._confirm_uninitialized_override(str(warning)):
                return
            DS2CharacterOperations.transfer_slot(
                save, from_slot, target_save, to_slot, force=True
            )
        except Exception as e:
            CTkMessageBox.showerror(
                "Transfer Failed", f"Transfer failed:\n{e}", parent=self.parent
            )
            return

        try:
            target_save.save_to_file(target_path)
        except Exception as e:
            CTkMessageBox.showerror(
                "Transfer Failed",
                f"The target save was not written:\n{e}",
                parent=self.parent,
            )
            return
        if self.reload_save:
            self.reload_save()
        self.show_toast(
            f"Character transferred to Slot {to_slot + 1} in target save. "
            f"{STALE_SUMMARY_NOTE}",
            duration=4000,
        )
