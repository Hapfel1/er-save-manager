"""
Sekiro inventory editor.

Left: item spawner (category, search, visual picker with icons).
Right: held items, key items and the idol storage.

Both lists take several rows at once, and every action applies to all of
them with one backup and one save. Item names, limits, icons and the
companion entries a skill or upgraded tool comes with are from catalog.py;
slot writes go through SekiroSlot (see slot.py). Internal entries (fists,
the katana, hidden companions, unnamed items) are not listed.
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path

import customtkinter as ctk
from PIL import ImageTk

from er_save_manager.games.Sekiro import catalog
from er_save_manager.games.Sekiro.slot import (
    TYPE_GOODS,
    InventoryEntry,
    LayoutError,
    SekiroSlot,
    item_type,
)
from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui.messagebox import CTkMessageBox
from er_save_manager.ui.pending import commit_edit, edit_allowed
from er_save_manager.ui.tooltip import MULTI_SELECT_TIP, add_tooltip
from er_save_manager.ui.tree_sort import sortable
from er_save_manager.ui.utils import (
    number_entry,
    patch_combo_scroll,
    raise_existing_window,
)

LOCATIONS = ("Inventory", "Storage")
WHERE_HELD = "Held"
WHERE_KEY = "Key"
WHERE_STORAGE = "Storage"
_ALL = "All"
_HINT = ("gray40", "gray60")
_ERROR_TEXT = ("#b00020", "#ff6b6b")
_ROW_ICON = 22
# Reasons listed in a result message before the rest are summarised.
_MAX_REASONS = 4


_PROCESS = ("sekiro.exe", "Sekiro")


def _summary(done: str, count: int, skipped: list[str]) -> str:
    text = done if count else "Nothing changed"
    if skipped:
        shown = "; ".join(skipped[:_MAX_REASONS])
        more = len(skipped) - _MAX_REASONS
        text += f". Skipped: {shown}" + (f" and {more} more" if more > 0 else "")
    return text


def spawn_item(char: SekiroSlot, item: dict, quantity: int, to_storage: bool) -> str:
    """
    Add item and its companions to char. Returns "" when added, otherwise
    the reason it was skipped, also when every stack was already at its
    limit. Weapon-type items (skills, tools) are added once; companions
    always go to the held inventory.
    """
    if to_storage and (item["key_item"] or not item["storable"]):
        return f"{item['name']} cannot be stored"
    held_ids = {e.item_id for e in char.held_items()}
    if item_type(item["id"]) != TYPE_GOODS and item["id"] in held_ids:
        return f"{item['name']} is already held"
    limit = item["max_storage"] if to_storage else item["max_quantity"]
    before = bytes(char.data)
    char.add_item(
        item["id"],
        quantity,
        sort_id=item["sort_id"],
        key_item=item["key_item"],
        max_quantity=max(1, limit),
        to_storage=to_storage,
        register_replenish=item["auto_replenish"],
    )
    for comp_id in item["companions"]:
        comp = catalog.by_id().get(comp_id)
        if comp is None or comp_id in held_ids:
            continue
        char.add_item(
            comp_id,
            1,
            sort_id=comp["sort_id"],
            key_item=comp["key_item"],
            max_quantity=max(1, comp["max_quantity"]),
            register_replenish=comp["auto_replenish"],
        )
    if bytes(char.data) == before:
        return f"{item['name']} is already at its limit"
    return ""


def remove_with_companions(char: SekiroSlot, entry: InventoryEntry) -> None:
    """Remove a held entry and the companions it came with."""
    item = catalog.by_id().get(entry.item_id)
    char.remove_item(entry)
    if item is None or entry.in_storage:
        return
    for comp_id in item["companions"]:
        for e in char.held_items():
            if e.item_id == comp_id and not char.is_equipped(e):
                char.remove_item(e)


class SekiroInventoryTab:
    def __init__(self, parent, get_save, get_save_path, show_toast) -> None:
        self.parent = parent
        self._get_save = get_save
        self._get_save_path = get_save_path
        self._show_toast = show_toast
        self._current_slot = -1
        self._spawn_rows: dict[str, dict] = {}
        # (offset, name, category label, quantity, location, icon id)
        self._all_items: list[tuple] = []
        self._photos: dict[int, ImageTk.PhotoImage | None] = {}
        self._picker_win = None

    # --- Layout ------------------------------------------------------------ #

    def setup_ui(self) -> None:
        for _ in self.setup_steps():
            pass

    def setup_steps(self):
        outer = ctk.CTkFrame(self.parent, fg_color="transparent")
        outer.pack(fill="both", expand=True)
        self._error_label = ctk.CTkLabel(
            outer, text="", text_color=_ERROR_TEXT, anchor="w", justify="left"
        )
        body = ctk.CTkFrame(outer, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self._body = body
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)
        self._build_spawner_panel(body)
        yield
        self._build_inventory_panel(body)
        self._refresh_spawn_tree()

    @staticmethod
    def category_options() -> list[str]:
        return [_ALL, *catalog.CATEGORY_LABELS.values()]

    def _combo(self, parent, var, values, width, command=None):
        combo = ctk.CTkComboBox(
            parent,
            variable=var,
            values=values,
            state="readonly",
            width=width,
            command=command,
        )
        patch_combo_scroll(combo)
        return combo

    def _build_spawner_panel(self, parent) -> None:
        left = ctk.CTkFrame(parent, corner_radius=10)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        left.grid_rowconfigure(2, weight=1)
        left.grid_columnconfigure(0, weight=1)

        head = ctk.CTkFrame(left, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 4))
        ctk.CTkLabel(head, text="Spawn items", font=("Inter", 12, "bold")).pack(
            side="left"
        )
        ctk.CTkButton(
            head, text="Visual Picker", width=110, command=self._open_visual_picker
        ).pack(side="right")

        frow = ctk.CTkFrame(left, fg_color="transparent")
        frow.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 4))
        self.spawn_category_var = tk.StringVar(value=_ALL)
        self._combo(
            frow,
            self.spawn_category_var,
            self.category_options(),
            150,
            lambda _: self._refresh_spawn_tree(),
        ).pack(side="left", padx=(0, 6))
        self.spawn_search_var = tk.StringVar()
        self.spawn_search_var.trace_add("write", lambda *_: self._refresh_spawn_tree())
        # A CTkEntry with a textvariable shows no placeholder, hence the label
        ctk.CTkLabel(frow, text="Search:").pack(side="left", padx=(0, 6))
        ctk.CTkEntry(frow, textvariable=self.spawn_search_var).pack(
            side="left", fill="x", expand=True
        )

        box, self._spawn_tree = ds.themed_tree(
            left,
            columns=("name", "type"),
            show="tree",
            height=10,
            selectmode="extended",
        )
        self._spawn_tree.column("#0", width=_ROW_ICON + 14, stretch=False)
        self._spawn_tree.column("name", width=220, anchor="w")
        self._spawn_tree.column("type", width=110, anchor="w")
        box.grid(row=2, column=0, sticky="nsew", padx=8, pady=(0, 4))
        self._spawn_tree.bind(
            "<<TreeviewSelect>>", lambda _e: self._update_spawn_info()
        )
        add_tooltip(self._spawn_tree, MULTI_SELECT_TIP)

        ctrl = ctk.CTkFrame(left, fg_color="transparent")
        ctrl.grid(row=3, column=0, sticky="ew", padx=8, pady=(0, 8))
        ctk.CTkLabel(ctrl, text="Qty:").grid(row=0, column=0, padx=(0, 2), pady=4)
        self.spawn_qty_var = tk.StringVar(value="1")
        entry = ctk.CTkEntry(ctrl, textvariable=self.spawn_qty_var, width=50)
        entry.grid(row=0, column=1, padx=(0, 8), pady=4)
        self._qty_readers = {
            str(self.spawn_qty_var): self._qty_entry(entry, self.spawn_qty_var)
        }
        self.location_var = tk.StringVar(value=LOCATIONS[0])
        self._combo(ctrl, self.location_var, list(LOCATIONS), 120).grid(
            row=0, column=2, padx=(0, 8), pady=4
        )
        ctk.CTkButton(
            ctrl, text="Spawn Selected", width=130, command=self._spawn_selected_rows
        ).grid(row=0, column=3, pady=4)
        self._spawn_info = ctk.CTkLabel(
            ctrl, text="", font=("Inter", 9), text_color=_HINT, anchor="w"
        )
        self._spawn_info.grid(row=1, column=0, columnspan=4, sticky="w", pady=(0, 4))

    def _build_inventory_panel(self, parent) -> None:
        right = ctk.CTkFrame(parent, corner_radius=10)
        right.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        right.grid_rowconfigure(2, weight=1)
        right.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(right, text="Inventory", font=("Inter", 12, "bold")).grid(
            row=0, column=0, sticky="w", padx=10, pady=(10, 4)
        )
        frow = ctk.CTkFrame(right, fg_color="transparent")
        frow.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 4))
        self._inv_search_var = tk.StringVar()
        self._inv_search_var.trace_add(
            "write", lambda *_: self._refresh_inventory_tree()
        )
        ctk.CTkLabel(frow, text="Search:").pack(side="left", padx=(0, 6))
        ctk.CTkEntry(frow, textvariable=self._inv_search_var).pack(
            side="left", fill="x", expand=True, padx=(0, 6)
        )
        self._inv_cat_var = tk.StringVar(value=_ALL)
        self._combo(
            frow,
            self._inv_cat_var,
            self.category_options(),
            140,
            lambda _: self._refresh_inventory_tree(),
        ).pack(side="left", padx=(0, 6))
        self._inv_where_var = tk.StringVar(value=_ALL)
        self._combo(
            frow,
            self._inv_where_var,
            [_ALL, WHERE_HELD, WHERE_KEY, WHERE_STORAGE],
            100,
            lambda _: self._refresh_inventory_tree(),
        ).pack(side="left")

        box, self._inv_tree = ds.themed_tree(
            right,
            columns=("name", "type", "qty", "where"),
            show="tree headings",
            height=10,
            selectmode="extended",
        )
        self._inv_tree.column("#0", width=_ROW_ICON + 14, stretch=False)
        for col, heading, width in (
            ("name", "Item", 200),
            ("type", "Type", 110),
            ("qty", "Qty", 45),
            ("where", "Location", 70),
        ):
            self._inv_tree.heading(col, text=heading)
            self._inv_tree.column(
                col, width=width, anchor="w" if col in ("name", "type") else "center"
            )
        box.grid(row=2, column=0, sticky="nsew", padx=8, pady=(0, 4))
        self._inv_tree.bind("<<TreeviewSelect>>", self._on_inv_select)
        sortable(self._inv_tree)
        add_tooltip(self._inv_tree, MULTI_SELECT_TIP)

        edits = ctk.CTkFrame(right, fg_color="transparent")
        edits.grid(row=3, column=0, sticky="ew", padx=8, pady=(0, 2))
        ctk.CTkLabel(edits, text="Qty:").pack(side="left", padx=(0, 4))
        self._edit_qty_var = tk.StringVar(value="1")
        entry = ctk.CTkEntry(edits, textvariable=self._edit_qty_var, width=55)
        entry.pack(side="left", padx=(0, 6))
        self._qty_readers[str(self._edit_qty_var)] = self._qty_entry(
            entry, self._edit_qty_var
        )
        ctk.CTkButton(
            edits, text="Set Quantity", width=110, command=self._set_quantity_rows
        ).pack(side="left")

        btn_row = ctk.CTkFrame(right, fg_color="transparent")
        btn_row.grid(row=4, column=0, sticky="ew", padx=8, pady=(2, 2))
        ctk.CTkButton(
            btn_row,
            text="To Storage",
            width=100,
            command=lambda: self.move_entries(self.selected_offsets(), True),
        ).pack(side="left", padx=(0, 4))
        ctk.CTkButton(
            btn_row,
            text="To Inventory",
            width=100,
            command=lambda: self.move_entries(self.selected_offsets(), False),
        ).pack(side="left", padx=(0, 4))
        ctk.CTkButton(
            btn_row,
            text="Remove Selected",
            width=130,
            fg_color=("gray60", "gray35"),
            hover_color=("gray50", "gray25"),
            command=lambda: self.remove_entries(self.selected_offsets()),
        ).pack(side="left")
        self._edit_info = ctk.CTkLabel(
            right, text="", font=("Inter", 9), text_color=_HINT, anchor="w"
        )
        self._edit_info.grid(row=5, column=0, sticky="ew", padx=10, pady=(0, 8))

    # --- Icons -------------------------------------------------------------- #

    def row_icon(self, icon_id: int) -> ImageTk.PhotoImage | None:
        if icon_id not in self._photos:
            img = catalog.get_icon(icon_id) if icon_id else None
            self._photos[icon_id] = (
                ImageTk.PhotoImage(img.resize((_ROW_ICON, _ROW_ICON)))
                if img is not None
                else None
            )
        return self._photos[icon_id]

    # --- Loading ------------------------------------------------------------ #

    def refresh(self) -> None:
        self.load_slot(self._current_slot)

    def load_slot(self, slot_idx: int) -> None:
        self._current_slot = slot_idx
        self._reload_inventory()

    def current_character(self) -> SekiroSlot | None:
        save = self._get_save()
        if save is None or not 0 <= self._current_slot < save.CHARACTER_SLOTS:
            return None
        return save.characters[self._current_slot]

    def _set_error(self, message: str | None) -> None:
        if not hasattr(self, "_body"):
            return
        if message:
            self._error_label.configure(text=message)
            self._error_label.pack(fill="x", padx=12, pady=(4, 0), before=self._body)
        else:
            self._error_label.pack_forget()

    def _reload_inventory(self) -> None:
        self._all_items = []
        char = self.current_character()
        error = None
        if char is not None:
            try:
                entries = char.held_items() + char.storage_items()
            except LayoutError as e:
                entries, error = [], f"The inventory of this slot cannot be read: {e}"
            lookup = catalog.by_id()
            for e in entries:
                item = lookup.get(e.item_id)
                if item is None or item["hidden"]:
                    continue
                where = (
                    WHERE_STORAGE
                    if e.in_storage
                    else WHERE_KEY
                    if e.is_key
                    else WHERE_HELD
                )
                self._all_items.append(
                    (
                        e.offset,
                        item["name"],
                        catalog.CATEGORY_LABELS.get(item["category"], ""),
                        e.quantity,
                        where,
                        item["icon_id"],
                    )
                )
        self._set_error(error)
        self._refresh_inventory_tree()

    def _refresh_inventory_tree(self) -> None:
        if not hasattr(self, "_inv_tree"):
            return
        tree = self._inv_tree
        tree.delete(*tree.get_children())
        query = self._inv_search_var.get().lower().strip()
        cat = self._inv_cat_var.get()
        where = self._inv_where_var.get()
        for offset, name, label, qty, loc, icon_id in self._all_items:
            if query and query not in name.lower():
                continue
            if cat != _ALL and label != cat:
                continue
            if where != _ALL and loc != where:
                continue
            tree.insert(
                "",
                "end",
                iid=str(offset),
                image=self.row_icon(icon_id) or "",
                values=(name, label, qty, loc),
            )
        tree.sorter.apply()

    def _refresh_spawn_tree(self) -> None:
        if not hasattr(self, "_spawn_tree"):
            return
        tree = self._spawn_tree
        tree.delete(*tree.get_children())
        self._spawn_rows = {}
        for item in self.visible_spawn_items():
            iid = str(item["id"])
            self._spawn_rows[iid] = item
            tree.insert(
                "",
                "end",
                iid=iid,
                image=self.row_icon(item["icon_id"]) or "",
                values=(item["name"], catalog.CATEGORY_LABELS[item["category"]]),
            )
        self._update_spawn_info()
        if self._picker_win is not None and self._picker_win.winfo_exists():
            self._picker_win.reload()

    def visible_spawn_items(self) -> list[dict]:
        query = self.spawn_search_var.get().lower().strip()
        cat = self.spawn_category_var.get()
        return [
            item
            for item in catalog.spawnable()
            if (cat == _ALL or catalog.CATEGORY_LABELS[item["category"]] == cat)
            and (not query or query in item["name"].lower())
        ]

    def _update_spawn_info(self) -> None:
        rows = [self._spawn_rows[i] for i in self._spawn_tree.selection()]
        if len(rows) == 1:
            item = rows[0]
            text = f"Max held {item['max_quantity']}"
            text += (
                f", max stored {item['max_storage']}"
                if item["storable"]
                else ", cannot be stored"
            )
            if item["companions"]:
                text += ", adds its linked entries"
            self._spawn_info.configure(text=text)
        else:
            self._spawn_info.configure(
                text=f"{len(rows)} items selected" if rows else ""
            )

    # --- Selection ---------------------------------------------------------- #

    def selected_offsets(self) -> list[int]:
        return [int(i) for i in self._inv_tree.selection()]

    def _on_inv_select(self, _event) -> None:
        char = self.current_character()
        offsets = self.selected_offsets()
        if char is None or len(offsets) != 1:
            self._edit_info.configure(
                text=f"{len(offsets)} rows selected" if offsets else ""
            )
            return
        entry = char.entry_at(offsets[0])
        item = catalog.by_id().get(entry.item_id) if entry else None
        if entry is None or item is None:
            return
        self._edit_qty_var.set(str(entry.quantity))
        limit = item["max_storage"] if entry.in_storage else item["max_quantity"]
        text = f"Limit {limit}"
        if char.is_equipped(entry):
            text += ", equipped"
        self._edit_info.configure(text=text)

    # --- Writes ------------------------------------------------------------- #

    def _begin(self, parent) -> tuple | None:
        char = self.current_character()
        save = self._get_save()
        path = self._get_save_path()
        if char is None or save is None or path is None:
            CTkMessageBox.showwarning(
                "No Character", "Select a character first.", parent=parent
            )
            return None
        if not edit_allowed(parent, "edit the inventory", _PROCESS):
            return None
        return save, char, Path(path)

    def _finish(
        self, save, path: Path, op: str, message: str, changed: int, parent
    ) -> bool:
        if changed:
            from er_save_manager.backup.manager import BackupManager

            if not commit_edit(
                parent,
                lambda: BackupManager(path).create_backup(operation=op, save=None),
                lambda: save.save_to_file(path),
            ):
                return False
        self._reload_inventory()
        self._show_toast(message, duration=3500)
        return bool(changed)

    @staticmethod
    def _qty_entry(entry, var):
        """Quantity entry limited to 1 up to the largest limit of any item;
        each write still caps it at the item's own limit."""
        top = max(
            max(i["max_quantity"], i["max_storage"]) for i in catalog.by_id().values()
        )
        return number_entry(entry, var, 1, top)

    def _read_int(self, var: tk.StringVar, parent) -> int | None:
        value = self._qty_readers[str(var)]()
        if value is None:
            CTkMessageBox.showerror(
                "Invalid Quantity",
                "Enter a whole number from 1 to the item's limit.",
                parent=parent,
            )
        return value

    def spawn_items(self, items: list[dict], parent=None) -> bool:
        parent = parent or self.parent
        if not items:
            return False
        quantity = self._read_int(self.spawn_qty_var, parent)
        if quantity is None:
            return False
        ctx = self._begin(parent)
        if ctx is None:
            return False
        save, char, path = ctx
        to_storage = self.location_var.get() == LOCATIONS[1]
        added, skipped = 0, []
        for item in items:
            try:
                reason = spawn_item(char, item, quantity, to_storage)
            except ValueError as e:
                reason = f"{item['name']}: {e}"
            if reason:
                skipped.append(reason)
            else:
                added += 1
        return self._finish(
            save,
            path,
            "spawn_items",
            _summary(f"Added {added} item(s)", added, skipped),
            added,
            parent,
        )

    def _spawn_selected_rows(self) -> None:
        self.spawn_items([self._spawn_rows[i] for i in self._spawn_tree.selection()])

    def _entries(self, char: SekiroSlot, offsets: list[int]) -> list[InventoryEntry]:
        return [e for e in (char.entry_at(o) for o in offsets) if e is not None]

    def _set_quantity_rows(self) -> None:
        quantity = self._read_int(self._edit_qty_var, self.parent)
        if quantity is None:
            return
        ctx = self._begin(self.parent)
        if ctx is None:
            return
        save, char, path = ctx
        changed, skipped = 0, []
        for entry in self._entries(char, self.selected_offsets()):
            item = catalog.by_id()[entry.item_id]
            limit = item["max_storage"] if entry.in_storage else item["max_quantity"]
            if item_type(entry.item_id) != TYPE_GOODS or limit <= 1:
                skipped.append(f"{item['name']} has no quantity")
                continue
            char.set_quantity(entry, min(quantity, limit))
            changed += 1
        self._finish(
            save,
            path,
            "set_quantity",
            _summary(f"Set quantity on {changed} item(s)", changed, skipped),
            changed,
            self.parent,
        )

    def move_entries(self, offsets: list[int], to_storage: bool, parent=None) -> bool:
        parent = parent or self.parent
        ctx = self._begin(parent)
        if ctx is None:
            return False
        save, char, path = ctx
        moved, skipped = 0, []
        for entry in self._entries(char, offsets):
            item = catalog.by_id()[entry.item_id]
            if entry.in_storage == to_storage:
                continue
            if to_storage and not item["storable"]:
                skipped.append(f"{item['name']} cannot be stored")
                continue
            limit = item["max_storage"] if to_storage else item["max_quantity"]
            try:
                char.move_item(entry, max(1, limit))
                moved += 1
            except ValueError as e:
                skipped.append(f"{item['name']}: {e}")
        where = "storage" if to_storage else "the inventory"
        return self._finish(
            save,
            path,
            "move_items",
            _summary(f"Moved {moved} item(s) to {where}", moved, skipped),
            moved,
            parent,
        )

    def remove_entries(self, offsets: list[int], parent=None) -> bool:
        parent = parent or self.parent
        entries = None
        char = self.current_character()
        if char is not None:
            entries = self._entries(char, offsets)
        if not entries:
            return False
        if not CTkMessageBox.askyesno(
            "Remove Items",
            f"Remove {len(entries)} item(s) from this character?\n\n"
            "A backup is made first.",
            parent=parent,
        ):
            return False
        ctx = self._begin(parent)
        if ctx is None:
            return False
        save, char, path = ctx
        removed, skipped = 0, []
        for entry in self._entries(char, offsets):
            item = catalog.by_id()[entry.item_id]
            try:
                remove_with_companions(char, entry)
                removed += 1
            except ValueError as e:
                skipped.append(f"{item['name']}: {e}")
        return self._finish(
            save,
            path,
            "remove_items",
            _summary(f"Removed {removed} item(s)", removed, skipped),
            removed,
            parent,
        )

    # --- Visual picker ------------------------------------------------------ #

    def _open_visual_picker(self) -> None:
        if raise_existing_window(self._picker_win):
            return
        from er_save_manager.games.Sekiro.icon_picker import SekiroIconPicker

        self._picker_win = SekiroIconPicker(self.parent.winfo_toplevel(), self)
