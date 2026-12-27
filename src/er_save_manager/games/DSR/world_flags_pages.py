"""
DSR Event Flags sub-pages: doors, shortcuts and item pickups. The buttons
stage changes; Apply All writes them.
"""

from __future__ import annotations

import customtkinter as ctk

from er_save_manager.games.DSR.world_flags import (
    AREAS,
    DOORS,
    PICKUPS,
    SHORTCUTS,
    FlagState,
    flag_state,
    set_flags,
)
from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui.pending import Change, StageError, claim
from er_save_manager.ui.tooltip import MULTI_SELECT_TIP, add_tooltip
from er_save_manager.ui.tree_sort import sortable
from er_save_manager.ui.utils import patch_combo_scroll

_ALL_AREAS = "All areas"


class _FlagPage:
    """Header with area filter and search, a multi-select list and a button
    row. Subclasses list their rows and stage through _stage.

    Args:
        parent: frame the page is built into.
        get_char: callable returning the loaded character or None.
        name: the page's name in the Apply All bar.
    """

    def __init__(self, parent, get_char, name: str) -> None:
        self.parent = parent
        self._get_char = get_char
        self.name = name
        self._rows: list = []
        self._states: dict = {}
        # Entry -> staged value, only for entries whose flags differ from it
        self._staged: dict = {}
        self._built = False

    def build(self) -> None:
        self._built = True
        for w in self.parent.winfo_children():
            w.destroy()
        header = ctk.CTkFrame(self.parent, fg_color="transparent")
        header.pack(fill="x", padx=10, pady=(8, 4))
        self._summary = ctk.CTkLabel(header, text="", font=ds.BOLD)
        self._summary.pack(side="left")

        self._area_var = ctk.StringVar(value=_ALL_AREAS)
        combo = ctk.CTkComboBox(
            header,
            values=[_ALL_AREAS, *AREAS.values()],
            variable=self._area_var,
            state="readonly",
            width=280,
            command=lambda _v: self.refresh(),
        )
        combo.pack(side="right")
        patch_combo_scroll(combo)
        ctk.CTkLabel(header, text="Area:").pack(side="right", padx=(12, 6))

        self._search_var = ctk.StringVar()
        ctk.CTkEntry(header, textvariable=self._search_var, width=200).pack(
            side="right"
        )
        ctk.CTkLabel(header, text="Search:").pack(side="right", padx=(0, 6))
        self._search_var.trace_add("write", lambda *_: self.refresh())

        buttons = ctk.CTkFrame(self.parent, fg_color="transparent")
        buttons.pack(side="bottom", fill="x", padx=10, pady=(4, 10))
        self._buttons = self._make_buttons(buttons)
        ctk.CTkLabel(
            self.parent,
            text=self.note,
            text_color=("gray40", "gray60"),
            font=("Inter", 11),
            wraplength=900,
            justify="left",
        ).pack(side="bottom", anchor="w", padx=10)

        box, self._tree = ds.themed_tree(
            self.parent,
            columns=tuple(self.columns),
            show="headings",
            height=12,
            selectmode="extended",
        )
        for key, (heading, width) in self.columns.items():
            self._tree.heading(key, text=heading)
            self._tree.column(key, width=width)
        box.pack(fill="both", expand=True, padx=10, pady=(0, 6))
        add_tooltip(self._tree, MULTI_SELECT_TIP)
        self._tree.bind("<<TreeviewSelect>>", lambda _e: self._update_buttons())
        sortable(self._tree)

    def _button(self, row, text: str, command, first: bool = False):
        button = ctk.CTkButton(row, text=text, command=command, height=32)
        button.pack(side="left", fill="x", expand=True, padx=(0, 3) if first else 3)
        return button

    def _matches(self, area: str, text: str) -> bool:
        picked = self._area_var.get()
        if picked != _ALL_AREAS and area != picked:
            return False
        query = self._search_var.get().strip().lower()
        return not query or query in text.lower()

    def _shown(self, char, entry) -> FlagState:
        if entry in self._staged:
            return FlagState.SET if self._staged[entry] else FlagState.CLEAR
        return flag_state(char, entry.flags)

    def _row_values(self, entry) -> tuple:
        values = self.values(entry, self._states[entry])
        if entry in self._staged:
            values = (*values[:-1], f"{values[-1]} *")
        return values

    def refresh(self) -> None:
        """Rebuild the list from the save and the staged entries."""
        if not self._built:
            return
        tree = self._tree
        tree.delete(*tree.get_children())
        self._rows = []
        self._states = {}
        char = self._get_char()
        if char is None:
            self._summary.configure(text="No character loaded")
            self._update_buttons()
            return
        entries = self.entries()
        for entry in entries:
            self._states[entry] = self._shown(char, entry)
            if not self._matches(entry.area, self.search_text(entry)):
                continue
            tree.insert(
                "", "end", iid=str(len(self._rows)), values=self._row_values(entry)
            )
            self._rows.append(entry)
        tree.sorter.apply()
        self._update_summary()
        self._update_buttons()

    def refresh_states(self) -> None:
        """Update the state column in place; keeps the selection."""
        if not self._built:
            return
        char = self._get_char()
        if char is None:
            self.refresh()
            return
        for entry in self.entries():
            self._states[entry] = self._shown(char, entry)
        for i, entry in enumerate(self._rows):
            self._tree.item(str(i), values=self._row_values(entry))
        self._update_summary()
        self._update_buttons()

    def _update_summary(self) -> None:
        done = sum(state is FlagState.SET for state in self._states.values())
        self._summary.configure(text=self.summary(done, len(self.entries())))

    def _selected(self) -> list:
        return [self._rows[int(row)] for row in self._tree.selection()]

    def _enable(self, *pairs) -> None:
        char = self._get_char()
        for button, enabled in pairs:
            button.configure(
                state="normal" if enabled and char is not None else "disabled"
            )

    def _stage(self, entries, value: bool) -> None:
        """Stage the flags of entries as set or cleared; entries whose flags
        already hold value leave the staged set."""
        char = self._get_char()
        if char is None:
            return
        keys = set()
        for entry in entries:
            bits = char.flag_bits(entry.flags)
            # A newer edit replaces staged entries sharing a flag with it.
            for other in list(self._staged):
                if other != entry and char.flag_bits(other.flags) & bits:
                    del self._staged[other]
            if all(char.get_flag(f) == value for f in entry.flags):
                self._staged.pop(entry, None)
            else:
                self._staged[entry] = value
            keys |= bits
        self.refresh_states()
        claim(self.name, keys)

    # --- Apply All --------------------------------------------------------- #

    def changes(self) -> int:
        return len(self._staged) if self._get_char() is not None else 0

    def details(self) -> list[Change]:
        char = self._get_char()
        if char is None:
            return []
        return [
            (
                self.detail_name(entry),
                self._STATE_TEXT[flag_state(char, entry.flags)],
                self._STATE_TEXT[FlagState.SET if value else FlagState.CLEAR],
            )
            for entry, value in self._staged.items()
        ]

    def discard(self) -> None:
        self._staged.clear()
        self.refresh_states()

    def claims(self) -> set:
        char = self._get_char()
        if char is None:
            return set()
        return char.flag_bits(f for entry in self._staged for f in entry.flags)

    def drop_claims(self, keys: set) -> None:
        char = self._get_char()
        for entry in list(self._staged):
            if char is None or char.flag_bits(entry.flags) & keys:
                del self._staged[entry]
        self.refresh_states()

    def drop_staged(self, applied_only: bool) -> None:
        """Forget all staged entries, or with applied_only those the save
        already holds (after Apply All)."""
        char = self._get_char()
        if char is None or not applied_only:
            self._staged.clear()
            return
        for entry, value in list(self._staged.items()):
            if all(char.get_flag(f) == value for f in entry.flags):
                del self._staged[entry]

    def prepare(self):
        char = self._get_char()
        if char is None:
            raise StageError("No character loaded.")
        staged = list(self._staged.items())

        def commit() -> None:
            for entry, value in staged:
                set_flags(char, [entry], value)

        return commit


class DSRDoorsPage(_FlagPage):
    columns = {
        "area": ("Area", 230),
        "door": ("Door", 280),
        "key": ("Key", 260),
        "state": ("State", 100),
    }
    note = (
        "Opening a door sets every flag the game sets when it is unlocked; "
        "the key is not used up. Closing clears them. Partly open: some of "
        "the flags are set but not the one that holds the door open, for "
        "example a door that stays shut with no prompt after co-op. Close "
        "Selected brings the prompt back so the door can be unlocked in the "
        "game again; Open Selected sets the rest."
    )
    _STATE_TEXT = {
        FlagState.SET: "Open",
        FlagState.CLEAR: "Closed",
        FlagState.PARTLY: "Partly open",
    }

    def entries(self):
        return DOORS

    def detail_name(self, entry) -> str:
        return f"{entry.label} ({entry.area})"

    def search_text(self, entry) -> str:
        return f"{entry.label} {' '.join(entry.keys)}"

    def values(self, entry, state):
        return (
            entry.area,
            entry.label,
            " or ".join(entry.keys),
            self._STATE_TEXT[state],
        )

    def summary(self, done: int, total: int) -> str:
        return f"{done} of {total} doors open"

    def _make_buttons(self, row):
        self._open = self._button(row, "Open Selected", lambda: self._set(True), True)
        self._close = self._button(row, "Close Selected", lambda: self._set(False))
        return (self._open, self._close)

    def _update_buttons(self) -> None:
        picked = self._selected()
        states = getattr(self, "_states", {})
        self._enable(
            (self._open, any(states.get(d) is not FlagState.SET for d in picked)),
            (self._close, any(states.get(d) is not FlagState.CLEAR for d in picked)),
        )

    def _set(self, opened: bool) -> None:
        self._stage(self._selected(), opened)


class DSRShortcutsPage(_FlagPage):
    columns = {
        "area": ("Area", 230),
        "shortcut": ("Lever or Shortcut", 320),
        "state": ("State", 100),
    }
    note = (
        "Levers, ladders and handles whose state the game keeps once used. "
        "Elevator call levers reset on their own and are not listed."
    )
    _STATE_TEXT = {
        FlagState.SET: "Used",
        FlagState.CLEAR: "Not used",
        FlagState.PARTLY: "Partly used",
    }

    def entries(self):
        return SHORTCUTS

    def detail_name(self, entry) -> str:
        return f"{entry.label} ({entry.area})"

    def search_text(self, entry) -> str:
        return entry.label

    def values(self, entry, state):
        return (entry.area, entry.label, self._STATE_TEXT[state])

    def summary(self, done: int, total: int) -> str:
        return f"{done} of {total} used"

    def _make_buttons(self, row):
        self._use = self._button(row, "Mark Used", lambda: self._set(True), True)
        self._reset = self._button(row, "Reset Selected", lambda: self._set(False))
        return (self._use, self._reset)

    def _update_buttons(self) -> None:
        picked = self._selected()
        states = getattr(self, "_states", {})
        self._enable(
            (self._use, any(states.get(s) is not FlagState.SET for s in picked)),
            (self._reset, any(states.get(s) is not FlagState.CLEAR for s in picked)),
        )

    def _set(self, used: bool) -> None:
        self._stage(self._selected(), used)


class DSRPickupsPage(_FlagPage):
    columns = {
        "area": ("Area", 230),
        "items": ("Items", 340),
        "flag": ("Flag", 100),
        "state": ("State", 100),
    }
    note = (
        "Item pickups and chest contents placed in the maps. Respawn clears "
        "the pickup flag (and closes its chest), so the item lies there again "
        "the next time the area loads. Enemy drops are not included."
    )
    _STATE_TEXT = {
        FlagState.SET: "Taken",
        FlagState.CLEAR: "Available",
        FlagState.PARTLY: "Available",
    }

    def entries(self):
        return PICKUPS

    def detail_name(self, entry) -> str:
        return f"{entry.items} ({entry.flag})"

    def search_text(self, entry) -> str:
        return f"{entry.items} {entry.flag}"

    def values(self, entry, state):
        return (entry.area, entry.items, entry.flag, self._STATE_TEXT[state])

    def summary(self, done: int, total: int) -> str:
        return f"{done} of {total} taken"

    def _make_buttons(self, row):
        self._respawn = self._button(row, "Respawn Selected", self._on_selected, True)
        self._respawn_area = self._button(row, "Respawn All in Area", self._on_area)
        return (self._respawn, self._respawn_area)

    def _update_buttons(self) -> None:
        picked = self._selected()
        states = getattr(self, "_states", {})
        self._enable(
            (self._respawn, any(states.get(p) is not FlagState.CLEAR for p in picked)),
            (self._respawn_area, bool(self._taken_in_area())),
        )

    def _taken_in_area(self) -> list:
        """Taken pickups of the picked area, ignoring the search text."""
        area = self._area_var.get()
        if area == _ALL_AREAS:
            return []
        states = getattr(self, "_states", {})
        return [
            p
            for p in PICKUPS
            if p.area == area and states.get(p) is not FlagState.CLEAR
        ]

    def _on_selected(self) -> None:
        self._stage(self._selected(), False)

    def _on_area(self) -> None:
        self._stage(self._taken_in_area(), False)
