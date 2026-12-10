"""
Visual spawn popup for Sekiro.

An icon grid over the inventory tab's spawn list: search, category,
quantity and location are the tab's own variables, and spawning goes
through the tab, so limits, companions and the backup step are shared with
the text list. Click selects, Ctrl click adds or removes, Shift click
selects a range.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import customtkinter as ctk

from er_save_manager.games.DS3.icon_browser import IconGrid, open_popup, search_row
from er_save_manager.games.Sekiro import catalog
from er_save_manager.games.Sekiro.inventory_tab import LOCATIONS
from er_save_manager.ui import palette
from er_save_manager.ui.tooltip import MULTI_SELECT_TIP, add_tooltip
from er_save_manager.ui.utils import patch_combo_scroll
from er_save_manager.ui.virtual_grid import GridEntry

if TYPE_CHECKING:
    from er_save_manager.games.Sekiro.inventory_tab import SekiroInventoryTab

_IDLE_TEXT = ("gray50", "gray60")


class SekiroIconPicker(ctk.CTkToplevel):
    def __init__(self, parent, tab: SekiroInventoryTab) -> None:
        super().__init__(parent)
        self._tab = tab
        self._rows: dict[int, dict] = {}
        open_popup(self, parent, "Spawn Items")
        self._build_ui()
        self.reload()

    def _build_ui(self) -> None:
        search_row(self, var=self._tab.spawn_search_var)

        cat_row = ctk.CTkFrame(self, fg_color="transparent")
        cat_row.pack(fill="x", padx=10, pady=(0, 6))
        ctk.CTkLabel(cat_row, text="Category:", width=68).pack(side="left")
        patch_combo_scroll(
            ctk.CTkComboBox(
                cat_row,
                variable=self._tab.spawn_category_var,
                values=self._tab.category_options(),
                state="readonly",
                command=lambda _: self._tab._refresh_spawn_tree(),
            )
        ).pack(side="left", fill="x", expand=True)

        self._grid = IconGrid(self, self._on_select)
        self._grid.pack(fill="both", expand=True, padx=6, pady=(0, 4))
        add_tooltip(self._grid._canvas, MULTI_SELECT_TIP)

        panel = ctk.CTkFrame(self, fg_color=("gray88", "gray18"), corner_radius=8)
        panel.pack(fill="x", padx=6, pady=(0, 8))
        self._sel_lbl = ctk.CTkLabel(
            panel,
            text="No item selected",
            font=("Inter", 10, "bold"),
            anchor="w",
            text_color=_IDLE_TEXT,
        )
        self._sel_lbl.pack(fill="x", padx=10, pady=(8, 4))
        opts = ctk.CTkFrame(panel, fg_color="transparent")
        opts.pack(fill="x", padx=10, pady=(0, 4))
        ctk.CTkLabel(opts, text="Quantity:").pack(side="left", padx=(0, 6))
        ctk.CTkEntry(opts, textvariable=self._tab.spawn_qty_var, width=60).pack(
            side="left", padx=(0, 14)
        )
        ctk.CTkLabel(opts, text="Location:").pack(side="left", padx=(0, 6))
        patch_combo_scroll(
            ctk.CTkComboBox(
                opts,
                variable=self._tab.location_var,
                values=list(LOCATIONS),
                width=130,
                state="readonly",
            )
        ).pack(side="left")
        self._spawn_btn = ctk.CTkButton(
            panel,
            text="Spawn Selected",
            height=34,
            font=("Inter", 11, "bold"),
            state="disabled",
            command=self._do_spawn,
        )
        self._spawn_btn.pack(fill="x", padx=10, pady=(6, 10))

    def reload(self) -> None:
        self._rows = dict(enumerate(self._tab.visible_spawn_items()))

        def make(entry):
            index, item = entry
            return GridEntry(
                index,
                item["name"],
                item["name"].lower(),
                lambda icon_id=item["icon_id"]: catalog.get_icon(icon_id),
            )

        self._grid.load(list(self._rows.items()), make)

    def _on_select(self, keys: list) -> None:
        self._spawn_btn.configure(state="normal" if keys else "disabled")
        if len(keys) == 1:
            text = f"Selected: {self._rows[keys[0]]['name']}"
        else:
            text = f"{len(keys)} items selected" if keys else "No item selected"
        self._sel_lbl.configure(
            text=text, text_color=palette.PURPLE_TEXT if keys else _IDLE_TEXT
        )

    def _do_spawn(self) -> None:
        items = [self._rows[k] for k in self._grid.selected]
        self._tab.spawn_items(items, parent=self)
