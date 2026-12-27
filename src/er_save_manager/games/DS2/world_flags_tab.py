"""
DS2 Event Flags pages: named flags with a flag id row, doors, item and chest
respawn, and every flag id in a typed range. Changes are staged for Apply
All.
"""

from __future__ import annotations

import customtkinter as ctk

from er_save_manager.games.DS2.item_database import build_item_db
from er_save_manager.games.DS2.save import (
    CHEST_CLOSED_STATE,
    CHEST_OPEN_STATE,
    DS2Save,
    SlotState,
    Treasure,
    object_key,
    treasure_key,
)
from er_save_manager.games.DS2.staged import StagedPanel, marked
from er_save_manager.games.DS2.world_flags import (
    DOORS,
    INTERNAL_KIND,
    Door,
    DoorStatus,
    area_name,
    door_status,
    flag_infos,
    set_doors,
)
from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui.flag_range import StagedFlagRange
from er_save_manager.ui.messagebox import CTkMessageBox
from er_save_manager.ui.pending import Change, StageError
from er_save_manager.ui.tooltip import MULTI_SELECT_TIP, add_tooltip
from er_save_manager.ui.tree_sort import sortable
from er_save_manager.ui.utils import patch_combo_scroll
from er_save_manager.validation.numbers import parse_whole

_ALL_AREAS = "All areas"
_ALL_CATEGORIES = "All categories"


class _Page(StagedPanel):
    """Shared header, area filter and list of the pages.

    Args:
        parent: parent widget the panel is built into.
        get_save: callable returning the current DS2Save, or None if unloaded.
        get_slot_index: callable returning the currently selected slot index.
        register_pending: callable(PendingPage) that adds the page to the
            main window's Apply All bar.
    """

    title = ""

    def __init__(self, parent, get_save, get_slot_index, register_pending=None) -> None:
        self.parent = parent
        self.get_save = get_save
        self.get_slot_index = get_slot_index
        self._has_character = False
        self._init_staging(register_pending)

    def _header(self) -> ctk.CTkFrame:
        header = ctk.CTkFrame(self.parent, fg_color="transparent")
        header.pack(fill="x", padx=10, pady=(10, 4))
        ctk.CTkLabel(header, text=self.title, font=("Inter", 13, "bold")).pack(
            side="left"
        )
        self._summary_label = ctk.CTkLabel(header, text="")
        self._summary_label.pack(side="left", padx=(12, 0))
        return header

    def _area_filter(self, header: ctk.CTkFrame, tip: str) -> None:
        self._area_var = ctk.StringVar(value=_ALL_AREAS)
        self._area_combo = ctk.CTkComboBox(
            header,
            values=[_ALL_AREAS],
            variable=self._area_var,
            state="readonly",
            width=260,
            command=lambda _v: self.refresh(),
        )
        self._area_combo.pack(side="right")
        patch_combo_scroll(self._area_combo)
        add_tooltip(self._area_combo, tip)
        ctk.CTkLabel(header, text="Area:").pack(side="right", padx=(0, 6))

    def _set_areas(self, names: list[str]) -> None:
        values = [_ALL_AREAS, *names]
        self._area_combo.configure(values=values)
        if self._area_var.get() not in values:
            self._area_var.set(_ALL_AREAS)

    def _area_matches(self, map_id: int | None) -> bool:
        picked = self._area_var.get()
        if picked == _ALL_AREAS:
            return True
        return map_id is not None and area_name(map_id) == picked

    def _search_box(self, header: ctk.CTkFrame) -> None:
        # No textvariable: CTkEntry shows no placeholder while one is set
        self._search = ctk.CTkEntry(header, placeholder_text="Search names", width=200)
        self._search.pack(side="right", padx=(0, 12))
        self._search_text = ""
        for event in ("<KeyRelease>", "<<Paste>>", "<<Cut>>", "<FocusOut>"):
            self._search.bind(event, self._on_search, add="+")

    def _on_search(self, _event=None) -> None:
        # after_idle: a paste event fires before the text lands in the entry
        def check() -> None:
            text = self._search.get()
            if text != self._search_text:
                self._search_text = text
                self.refresh()

        self._search.after_idle(check)

    def _search_matches(self, text: str) -> bool:
        return self._search_text.strip().lower() in text.lower()

    def _note(self, text: str) -> None:
        ctk.CTkLabel(
            self.parent,
            text=text,
            text_color=("gray40", "gray60"),
            font=("Inter", 11),
            wraplength=900,
            justify="left",
        ).pack(side="bottom", anchor="w", padx=10)

    def _tree(self, columns: dict[str, tuple[str, int]]):
        box, tree = ds.themed_tree(
            self.parent,
            columns=tuple(columns),
            show="headings",
            height=10,
            selectmode="extended",
        )
        for key, (heading, width) in columns.items():
            tree.heading(key, text=heading)
            tree.column(key, width=width)
        box.pack(fill="both", expand=True, padx=10, pady=(0, 6))
        add_tooltip(tree, MULTI_SELECT_TIP)
        tree.bind("<<TreeviewSelect>>", lambda _e: self._update_buttons())
        sortable(tree)
        return tree

    def _button(self, row, text: str, command, first: bool = False):
        button = ctk.CTkButton(row, text=text, command=command, height=32)
        button.pack(side="left", fill="x", expand=True, padx=(0, 3) if first else 3)
        return button

    def _check_character(self, save: DS2Save | None) -> None:
        self._has_character = (
            save is not None
            and save.slot_state(self.get_slot_index()) is SlotState.CHARACTER
            and save.slot_lock_reason(self.get_slot_index()) is None
        )

    def _enable(self, *pairs) -> None:
        for button, enabled in pairs:
            button.configure(
                state="normal" if enabled and self._has_character else "disabled"
            )

    def _update_buttons(self) -> None:
        raise NotImplementedError

    def refresh(self) -> None:
        raise NotImplementedError


class DS2DoorsPanel(_Page):
    title = "Doors"
    page_name = "Doors"

    def setup_ui(self) -> None:
        header = self._header()
        self._area_filter(
            header, "Lists only the areas that have doors this page can open."
        )
        self._search_box(header)
        buttons = ctk.CTkFrame(self.parent, fg_color="transparent")
        buttons.pack(side="bottom", fill="x", padx=10, pady=(6, 10))
        self._open_button = self._button(
            buttons, "Open Selected", lambda: self._on_set(True), first=True
        )
        self._close_button = self._button(
            buttons, "Close Selected", lambda: self._on_set(False)
        )
        self._note(
            "Opening a door sets its event flag and the door object's open "
            "state, as the game does when it is unlocked; the key is not "
            "used up. Closing returns both to their initial values. Partly "
            "open means only one of the two is set."
        )
        self._tree_widget = self._tree(
            {
                "area": ("Area", 200),
                "door": ("Door", 340),
                "near": ("Near Bonfire", 220),
                "state": ("State", 120),
            }
        )
        self._rows: list[Door] = []
        self.refresh()

    def refresh(self) -> None:
        save = self._sync_staged()
        tree = self._tree_widget
        tree.delete(*tree.get_children())
        self._rows = []
        self._statuses: dict[Door, DoorStatus] = {}
        slot = self.get_slot_index()
        flags = save.event_flags(slot) if save is not None else None
        objects = save.world_objects(slot) if save is not None else None
        self._check_character(save)
        if flags is None or objects is None:
            self._summary_label.configure(text="No door data in this slot")
            self._set_areas([])
            self._update_buttons()
            return
        self._statuses = {door: door_status(door, flags, objects) for door in DOORS}
        present = [d for d, s in self._statuses.items() if s is not DoorStatus.MISSING]
        self._set_areas(list(dict.fromkeys(area_name(d.map_id) for d in present)))
        for door in present:
            if not self._area_matches(door.map_id) or not self._search_matches(
                f"{door.label} {door.near or ''}"
            ):
                continue
            tree.insert(
                "",
                "end",
                iid=str(len(self._rows)),
                values=(
                    area_name(door.map_id),
                    door.label,
                    door.near or "",
                    self._state_text(door),
                ),
            )
            self._rows.append(door)
        self._present = present
        self._update_summary()
        self._update_buttons()
        tree.sorter.apply()

    def _shown(self, door: Door) -> DoorStatus:
        if door in self._staged:
            return DoorStatus.OPEN if self._staged[door] else DoorStatus.CLOSED
        return self._statuses[door]

    def _state_text(self, door: Door) -> str:
        return marked(self._shown(door).value, door in self._staged)

    def _update_summary(self) -> None:
        opened = sum(1 for d in self._present if self._shown(d) is DoorStatus.OPEN)
        self._summary_label.configure(text=f"{opened} of {len(self._present)} open")

    def _selected(self) -> list[Door]:
        tree = self._tree_widget
        return [self._rows[int(row)] for row in tree.selection()]

    def _update_buttons(self) -> None:
        picked = [d for d in self._selected() if d in self._statuses]
        self._enable(
            (
                self._open_button,
                any(self._shown(d) is not DoorStatus.OPEN for d in picked),
            ),
            (
                self._close_button,
                any(self._shown(d) is not DoorStatus.CLOSED for d in picked),
            ),
        )

    def _row_keys(self, view, row: Door, value) -> set:
        return {row.flag, object_key(row.object_id)}

    def _on_set(self, opened: bool) -> None:
        target = DoorStatus.OPEN if opened else DoorStatus.CLOSED
        acted = {}
        for door in self._selected():
            if self._statuses.get(door) == target:
                self._staged.pop(door, None)
            elif door in self._statuses:
                self._staged[door] = opened
            else:
                continue
            acted[door] = opened
        self._claim(acted)
        tree = self._tree_widget
        for index, door in enumerate(self._rows):
            tree.set(str(index), "state", self._state_text(door))
        self._update_summary()
        self._update_buttons()

    def _drop_applied(self, save: DS2Save, slot: int) -> None:
        flags = save.event_flags(slot)
        objects = save.world_objects(slot)
        if flags is None or objects is None:
            self._staged.clear()
            return
        for door, opened in list(self._staged.items()):
            target = DoorStatus.OPEN if opened else DoorStatus.CLOSED
            if door_status(door, flags, objects) is target:
                del self._staged[door]

    def staged_details(self) -> list[Change]:
        if self.get_save() is None:
            return []
        return [
            (
                f"{door.label} ({area_name(door.map_id)})",
                self._statuses[door].value,
                self._shown(door).value,
            )
            for door in self._staged
            if door in self._statuses
        ]

    def _commit(self, save: DS2Save, slot: int):
        flags = save.event_flags(slot)
        objects = save.world_objects(slot)
        if flags is None or objects is None:
            raise StageError("No door data in this slot.")
        staged = dict(self._staged)

        def commit() -> None:
            for opened in (True, False):
                doors = [d for d, o in staged.items() if o is opened]
                set_doors(doors, opened, flags, objects)

        return commit


class DS2ItemsPanel(_Page):
    title = "Item Pickups"
    page_name = "Item pickups"

    def setup_ui(self) -> None:
        self._items = build_item_db()
        header = self._header()
        self._area_filter(
            header,
            "Areas appear here once the character has entered them. The game "
            "records an area's pickups on the first visit; lighting its "
            "bonfires in an editor does not count.",
        )
        self._search_box(header)
        buttons = ctk.CTkFrame(self.parent, fg_color="transparent")
        buttons.pack(side="bottom", fill="x", padx=10, pady=(6, 10))
        self._respawn_button = self._button(
            buttons, "Respawn Selected", self._on_respawn_selected, first=True
        )
        self._respawn_all_button = self._button(
            buttons, "Respawn All in Area", self._on_respawn_all
        )
        self._note(
            "Lists the item pickups and chest contents of the areas the "
            "character has entered. Respawn puts a taken pickup back where it "
            "lay and closes its chest, so it can be picked up again. Enemy "
            "drops are not included."
        )
        self._tree_widget = self._tree(
            {
                "area": ("Area", 200),
                "items": ("Items", 420),
                "kind": ("Category", 90),
                "state": ("State", 100),
            }
        )
        self._rows: list[Treasure] = []
        self.refresh()

    def _item_names(self, save: DS2Save, treasure: Treasure) -> list[str]:
        names = []
        for item_id, count in save.regulation.treasure_items(treasure.instance_id):
            name = self._items.get(item_id, (f"Item {item_id}", ""))[0]
            names.append(f"{name} x{count}" if count > 1 else name)
        return names or [f"Treasure {treasure.instance_id}"]

    def _has_key_item(self, save: DS2Save, treasure: Treasure) -> bool:
        return any(
            self._items.get(item_id, ("", ""))[1] == "keys"
            for item_id, _count in save.regulation.treasure_items(treasure.instance_id)
        )

    def refresh(self) -> None:
        save = self._sync_staged()
        tree = self._tree_widget
        tree.delete(*tree.get_children())
        self._rows = []
        self._treasures: dict[int, Treasure] = {}
        objects = save.world_objects(self.get_slot_index()) if save else None
        self._check_character(save)
        if objects is None:
            self._summary_label.configure(text="No pickup data in this slot")
            self._set_areas([])
            self._update_buttons()
            return
        treasures = objects.treasures()
        self._treasures = {t.instance_id: t for t in treasures}
        self._names = {t.instance_id: self._item_names(save, t) for t in treasures}
        self._keys = {t.instance_id for t in treasures if self._has_key_item(save, t)}
        self._set_areas(list(dict.fromkeys(area_name(t.map_id) for t in treasures)))
        for treasure in treasures:
            if not self._area_matches(treasure.map_id) or not self._search_matches(
                ", ".join(self._names[treasure.instance_id])
            ):
                continue
            chest = objects.object_state(treasure.instance_id) in (
                CHEST_CLOSED_STATE,
                CHEST_OPEN_STATE,
            )
            tree.insert(
                "",
                "end",
                iid=str(len(self._rows)),
                values=(
                    area_name(treasure.map_id),
                    ", ".join(self._names[treasure.instance_id]),
                    "Chest" if chest else "Pickup",
                    self._state_text(treasure),
                ),
            )
            self._rows.append(treasure)
        self._update_summary()
        self._update_buttons()
        tree.sorter.apply()

    def _taken(self, treasure: Treasure) -> bool:
        """Taken and not staged to respawn."""
        return treasure.taken and treasure.instance_id not in self._staged

    def _state_text(self, treasure: Treasure) -> str:
        staged = treasure.instance_id in self._staged
        text = "Taken" if treasure.taken and not staged else "In place"
        return marked(text, staged)

    def _update_summary(self) -> None:
        taken = sum(1 for t in self._treasures.values() if self._taken(t))
        self._summary_label.configure(text=f"{taken} of {len(self._treasures)} taken")

    def _selected(self) -> list[Treasure]:
        tree = self._tree_widget
        return [self._rows[int(row)] for row in tree.selection()]

    def _update_buttons(self) -> None:
        self._enable(
            (self._respawn_button, any(self._taken(t) for t in self._selected())),
            (self._respawn_all_button, any(self._taken(t) for t in self._rows)),
        )

    def _respawn(self, treasures: list[Treasure]) -> None:
        treasures = [t for t in treasures if self._taken(t)]
        if not treasures:
            return
        keys = [t for t in treasures if t.instance_id in self._keys]
        if keys:
            names = ", ".join(", ".join(self._names[t.instance_id]) for t in keys)
            if not CTkMessageBox.askyesno(
                "Respawn Key Items",
                f"This includes key items ({names}). Picking one up again "
                "gives a second copy, and the game's records of the first "
                "pickup stay set.\n\nRespawn them anyway?",
                parent=self.parent,
            ):
                return
        for treasure in treasures:
            self._staged[treasure.instance_id] = True
        self._claim(dict.fromkeys((t.instance_id for t in treasures), True))
        tree = self._tree_widget
        for index, treasure in enumerate(self._rows):
            tree.set(str(index), "state", self._state_text(treasure))
        self._update_summary()
        self._update_buttons()

    def _row_keys(self, view, row: int, value) -> set:
        # Respawning a chest also closes it
        return {treasure_key(row), object_key(row)}

    def _on_respawn_selected(self) -> None:
        self._respawn(self._selected())

    def _on_respawn_all(self) -> None:
        self._respawn(list(self._rows))

    def _drop_applied(self, save: DS2Save, slot: int) -> None:
        objects = save.world_objects(slot)
        if objects is None:
            self._staged.clear()
            return
        taken = {t.instance_id for t in objects.treasures() if t.taken}
        for instance_id in list(self._staged):
            if instance_id not in taken:
                del self._staged[instance_id]

    def staged_details(self) -> list[Change]:
        if self.get_save() is None:
            return []
        return [
            (
                f"{', '.join(self._names[i])} ({area_name(self._treasures[i].map_id)})",
                "Taken",
                "In place",
            )
            for i in self._staged
            if i in self._treasures
        ]

    def _commit(self, save: DS2Save, slot: int):
        objects = save.world_objects(slot)
        if objects is None:
            raise StageError("No pickup data in this slot.")
        ids = list(self._staged)

        def commit() -> None:
            objects.respawn(ids)

        return commit


class DS2FlagsPanel(_Page):
    title = "Flags"
    page_name = "Event flags"

    def setup_ui(self) -> None:
        self._infos = flag_infos()
        header = self._header()
        self._area_filter(
            header,
            "Lists only the areas that have named flags. Global flags used in "
            "more than one area show under All areas. Any other flag can be "
            "read and changed with the flag id field.",
        )
        self._search_box(header)

        filters = ctk.CTkFrame(self.parent, fg_color="transparent")
        filters.pack(fill="x", padx=10, pady=(0, 6))
        ctk.CTkLabel(filters, text="Category:").pack(side="left", padx=(0, 6))
        kinds = list(dict.fromkeys(info.kind for info in self._infos.values()))
        self._kind_var = ctk.StringVar(value=_ALL_CATEGORIES)
        kind_combo = ctk.CTkComboBox(
            filters,
            values=[_ALL_CATEGORIES, *kinds],
            variable=self._kind_var,
            state="readonly",
            width=160,
            command=lambda _v: self.refresh(),
        )
        kind_combo.pack(side="left")
        patch_combo_scroll(kind_combo)
        self._internal_var = ctk.BooleanVar(value=False)
        internal_box = ctk.CTkCheckBox(
            filters,
            text="Show internal flags",
            variable=self._internal_var,
            command=self.refresh,
        )
        internal_box.pack(side="left", padx=(12, 0))
        add_tooltip(
            internal_box,
            "Internal flags are script state: cutscenes played, map connections, "
            "set up steps and flags a script only reads. Changing one rarely has "
            "a visible effect and can leave an event half done.",
        )

        # Selection buttons share the filter row so the list keeps its rows
        # in a short window
        self._clear_button = ctk.CTkButton(
            filters,
            text="Clear Selected",
            width=130,
            command=lambda: self._on_set_selected(False),
        )
        self._clear_button.pack(side="right")
        self._set_button = ctk.CTkButton(
            filters,
            text="Set Selected",
            width=130,
            command=lambda: self._on_set_selected(True),
        )
        self._set_button.pack(side="right", padx=6)

        id_row = ctk.CTkFrame(self.parent, fg_color="transparent")
        id_row.pack(side="bottom", fill="x", padx=10, pady=(0, 10))
        ctk.CTkLabel(id_row, text="Flag id:").pack(side="left", padx=(0, 4))
        self._id_var = ctk.StringVar()
        self._id_var.trace_add("write", lambda *_: self._on_id_typed())
        self._checked_id: int | None = None
        id_entry = ctk.CTkEntry(id_row, textvariable=self._id_var, width=130)
        id_entry.pack(side="left")
        id_entry.bind("<Return>", lambda _e: self._on_check_id())
        ctk.CTkButton(id_row, text="Check", width=80, command=self._on_check_id).pack(
            side="left", padx=(6, 0)
        )
        self._id_state = ctk.CTkLabel(id_row, text="")
        self._id_state.pack(side="left", padx=8)
        self._id_clear = ctk.CTkButton(
            id_row, text="Clear", width=80, command=lambda: self._on_set_id(False)
        )
        self._id_clear.pack(side="right")
        self._id_set = ctk.CTkButton(
            id_row, text="Set", width=80, command=lambda: self._on_set_id(True)
        )
        self._id_set.pack(side="right", padx=6)

        self._tree_widget = self._tree(
            {
                "flag": ("Flag", 110),
                "area": ("Area", 200),
                "kind": ("Category", 90),
                "name": ("Name", 400),
                "state": ("State", 80),
            }
        )
        self._rows: list[int] = []
        self.refresh()

    def _flags(self):
        save: DS2Save | None = self.get_save()
        return save.event_flags(self.get_slot_index()) if save is not None else None

    def refresh(self) -> None:
        save = self._sync_staged()
        tree = self._tree_widget
        tree.delete(*tree.get_children())
        self._rows = []
        flags = self._flags()
        self._check_character(save)
        if flags is None:
            self._summary_label.configure(text="No event flag data in this slot")
            self._set_areas([])
            self._update_buttons()
            self._update_id()
            return
        stored = [
            f
            for f, info in self._infos.items()
            if flags.is_stored(f) and self._kind_matches(info.kind)
        ]
        stored.sort(key=self._row_order)
        self._set_areas(
            list(
                dict.fromkeys(
                    area_name(m) for f in stored if (m := self._infos[f].map_id)
                )
            )
        )
        for flag in stored:
            info = self._infos[flag]
            map_id = info.map_id
            label = info.label
            if not self._area_matches(map_id) or not self._search_matches(label):
                continue
            tree.insert(
                "",
                "end",
                iid=str(len(self._rows)),
                values=(
                    flag,
                    area_name(map_id) if map_id is not None else "Global",
                    info.kind,
                    label,
                    self._state_text(flags, flag),
                ),
            )
            self._rows.append(flag)
        tree.sorter.apply()
        self._summary_label.configure(text=f"{len(self._rows)} named flags")
        self._update_buttons()
        self._update_id()

    def _row_order(self, flag: int) -> tuple[bool, str, int]:
        """Area by area, global flags last."""
        map_id = self._infos[flag].map_id
        return map_id is None, area_name(map_id) if map_id is not None else "", flag

    def _kind_matches(self, kind: str) -> bool:
        picked = self._kind_var.get()
        if picked != _ALL_CATEGORIES:
            return kind == picked
        return kind != INTERNAL_KIND or self._internal_var.get()

    def _selected(self) -> list[int]:
        tree = self._tree_widget
        return [self._rows[int(row)] for row in tree.selection()]

    def _shown(self, flags, flag: int) -> bool:
        state = self._staged.get(flag)
        return flags.get_flag(flag) if state is None else state

    def _state_text(self, flags, flag: int) -> str:
        return marked(
            "Set" if self._shown(flags, flag) else "Clear", flag in self._staged
        )

    def _update_buttons(self) -> None:
        flags = self._flags()
        picked = self._selected()
        shown = [self._shown(flags, f) for f in picked] if flags is not None else []
        self._enable(
            (self._set_button, any(not on for on in shown)),
            (self._clear_button, any(shown)),
        )

    def _id_value(self) -> int | None:
        try:
            return parse_whole(self._id_var.get())
        except ValueError:
            return None

    def _on_id_typed(self) -> None:
        self._checked_id = None
        self._update_id()

    def _on_check_id(self) -> None:
        self._checked_id = self._id_value()
        if self._checked_id is None and self._id_var.get().strip():
            self._id_state.configure(text="Not a flag id")
            return
        self._update_id()

    def _update_id(self) -> None:
        """Show the checked flag's state; Set and Clear act on it."""
        flags = self._flags()
        flag = self._checked_id
        stored = flags is not None and flag is not None and flags.is_stored(flag)
        if flag is None or flags is None:
            text = ""
        elif not stored:
            text = "Not stored in the save"
        else:
            text = "Set" if self._shown(flags, flag) else "Clear"
            if flag in self._staged:
                text += " (unapplied)"
            if flag in self._infos:
                text += f" - {self._infos[flag].label}"
        self._id_state.configure(text=text)
        on = stored and self._shown(flags, flag)
        self._enable(
            (self._id_set, stored and not on),
            (self._id_clear, on),
        )

    def _stage(self, ids: list[int], value: bool) -> None:
        flags = self._flags()
        if flags is None:
            return
        for flag in ids:
            if flags.get_flag(flag) == value:
                self._staged.pop(flag, None)
            else:
                self._staged[flag] = value
        self._claim(dict.fromkeys(ids, value))
        tree = self._tree_widget
        for index, flag in enumerate(self._rows):
            tree.set(str(index), "state", self._state_text(flags, flag))
        self._update_buttons()
        self._update_id()

    def _row_keys(self, view, row: int, value) -> set:
        return {row}

    def _on_set_selected(self, value: bool) -> None:
        self._stage(self._selected(), value)

    def _on_set_id(self, value: bool) -> None:
        if self._checked_id is not None:
            self._stage([self._checked_id], value)

    def _drop_applied(self, save: DS2Save, slot: int) -> None:
        flags = save.event_flags(slot)
        if flags is None:
            self._staged.clear()
            return
        for flag, value in list(self._staged.items()):
            if flags.get_flag(flag) == value:
                del self._staged[flag]

    def staged_details(self) -> list[Change]:
        if self._flags() is None:
            return []
        rows = []
        for flag, value in self._staged.items():
            info = self._infos.get(flag)
            name = f"{info.label} ({flag})" if info else f"Flag {flag}"
            rows.append(
                (name, "Clear" if value else "Set", "Set" if value else "Clear")
            )
        return rows

    def _commit(self, save: DS2Save, slot: int):
        flags = save.event_flags(slot)
        if flags is None:
            raise StageError("No event flag data in this slot.")
        staged = dict(self._staged)

        def commit() -> None:
            for flag, value in staged.items():
                flags.set_flag(flag, value)

        return commit


class DS2RangePanel:
    """Every flag id in a typed range, staged like the Flags page."""

    def __init__(self, parent, get_save, get_slot_index, register_pending=None) -> None:
        self.get_save = get_save
        self.get_slot_index = get_slot_index
        self._range = StagedFlagRange(
            parent,
            "Flag range",
            self._flags,
            {flag: info.label for flag, info in flag_infos().items()},
            register_pending=register_pending,
            on_text="Set",
            off_text="Clear",
        )

    def _flags(self):
        save: DS2Save | None = self.get_save()
        slot = self.get_slot_index()
        if save is None or save.slot_state(slot) is not SlotState.CHARACTER:
            raise StageError("No character loaded.")
        reason = save.slot_lock_reason(slot)
        if reason:
            raise StageError(reason)
        flags = save.event_flags(slot)
        if flags is None:
            raise StageError("No event flag data in this slot.")
        return flags

    def setup_ui(self) -> None:
        self._range.setup_ui()

    def refresh(self) -> None:
        self._range.load_slot(self.get_slot_index())
