"""Sekiro Save Inspector tab - shows all characters, click to edit."""

from __future__ import annotations

import customtkinter as ctk

from er_save_manager.games.Sekiro import catalog
from er_save_manager.games.Sekiro.slot import LayoutError
from er_save_manager.ui.character_list import (
    CharacterList,
    CharacterRow,
    columns,
    format_playtime,
)
from er_save_manager.ui.messagebox import CTkMessageBox


class SekiroInspectorTab:
    def __init__(self, parent, get_save, on_slot_selected=None) -> None:
        self.parent = parent
        self._get_save = get_save
        self._on_slot_selected = on_slot_selected
        self.selected_slot: int | None = None

    def setup_ui(self) -> None:
        outer = ctk.CTkFrame(self.parent, corner_radius=12)
        outer.pack(fill="both", expand=True, pady=(0, 10))

        header = ctk.CTkFrame(outer, fg_color="transparent")
        header.pack(fill="x", padx=10, pady=(10, 6))
        ctk.CTkLabel(header, text="Save Inspector", font=("Inter", 16, "bold")).pack(
            side="left"
        )
        ctk.CTkButton(
            header, text="Edit Character", command=self._edit_selected, width=160
        ).pack(side="right")

        ctk.CTkLabel(
            outer,
            text="Select a character and click 'Edit Character' to open the editor tabs.",
            font=("Inter", 11),
            text_color=("gray40", "gray70"),
        ).pack(anchor="w", padx=10, pady=(0, 4))

        self.list = CharacterList(outer, on_select=self._select)
        self.list.pack(fill="both", expand=True, padx=10, pady=(0, 10))

    def _select(self, slot_idx: int) -> None:
        self.selected_slot = slot_idx

    def refresh(self) -> None:
        self.selected_slot = None
        save = self._get_save()
        if save is None:
            self.list.message("No save file loaded.")
            return
        lookup = catalog.by_id()
        rows = []
        for slot_idx, char in enumerate(save.characters):
            if char is None:
                continue
            try:
                items = sum(
                    1
                    for e in char.held_items() + char.storage_items()
                    if e.item_id in lookup and not lookup[e.item_id]["hidden"]
                )
                item_text = str(items)
            except LayoutError:
                item_text = "?"
            values = {
                "currency": item_text,
                "ng": str(char.ng_cycle),
                "playtime": format_playtime(char.play_time_seconds),
            }
            rows.append(CharacterRow(slot_idx, char.name, values, None))
        self.list.show(
            columns("Items", level=False, char_class=False), rows, name=False
        )

    def _edit_selected(self) -> None:
        if self.selected_slot is None:
            CTkMessageBox.showwarning(
                "No Selection", "Select a character first.", parent=self.parent
            )
            return
        if self._on_slot_selected:
            self._on_slot_selected(self.selected_slot)
