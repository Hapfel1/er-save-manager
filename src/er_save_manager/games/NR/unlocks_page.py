"""
Chalices, Garbs and Gestures pages of the Nightreign Event Flags tab: an icon
grid of every item with its state.

Unlocking is staged; Apply All writes the item and its shop flag. Owned items
cannot be locked again: the save may still use them.
"""

from __future__ import annotations

import customtkinter as ctk

from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui.pending import PendingPage, StageError, claim
from er_save_manager.ui.utils import patch_combo_scroll
from er_save_manager.ui.virtual_grid import GridEntry, VirtualIconGrid, no_image_icon

from . import unlocks as ul
from .icons import goods_icon, vessel_icon
from .parser import HERO_NAMES

_ALL_HEROES = "All Nightfarers"
_SHARED = "Shared"
_HINT = ("gray40", "gray60")
_LOCKED_OPACITY = 0.35
_PAGES = {
    ul.CHALICE: ("Chalices", "Chalices for the Relic Rites."),
    ul.GARB: ("Garbs", "Garbs each Nightfarer can wear."),
    ul.GESTURE: ("Gestures", "Gestures for the gesture menu."),
}
_GARB_MENU_NOTE = (
    "The Change Garb menu is not open for this character yet. Unlocked garbs "
    "can be worn once the game opens it."
)


def _icon(item: ul.Unlock, locked: bool):
    """Item icon, faded while the item is locked."""
    image = (vessel_icon if item.kind == ul.CHALICE else goods_icon)(item.id)
    if image is None:
        return no_image_icon()
    if locked:
        image = image.copy()
        image.putalpha(image.getchannel("A").point(lambda a: int(a * _LOCKED_OPACITY)))
    return image


class UnlocksPage:
    """One kind of unlock. get_char returns the selected slot when its flags
    can be read, else None; get_error says why it is None."""

    def __init__(self, parent, kind: str, get_char, get_error, show) -> None:
        self.parent = parent
        self.kind = kind
        self.title, self._text = _PAGES[kind]
        self._get_char = get_char
        self._get_error = get_error
        self._show = show
        self._items: dict[int, ul.Unlock] = {}
        self._owned: set[int] = set()
        self._staged: set[int] = set()

    # --- Layout ------------------------------------------------------------ #

    def setup_ui(self, register_pending=None) -> None:
        self._hint = ds.wrap_to_width(
            ctk.CTkLabel(
                self.parent,
                text="",
                font=("Inter", 10),
                text_color=_HINT,
                justify="left",
            )
        )
        self._hint.pack(fill="x", padx=10, pady=(2, 6))

        filters = ctk.CTkFrame(self.parent, fg_color="transparent")
        filters.pack(fill="x", padx=10, pady=(0, 6))
        self._hero_var = ctk.StringVar(value=_ALL_HEROES)
        if self.kind != ul.GESTURE:
            shared = [_SHARED] if self.kind == ul.CHALICE else []
            ctk.CTkLabel(filters, text="Nightfarer:").pack(side="left", padx=(0, 6))
            combo = ctk.CTkComboBox(
                filters,
                values=[_ALL_HEROES, *HERO_NAMES, *shared],
                variable=self._hero_var,
                state="readonly",
                width=160,
                command=lambda _v: self._fill(),
            )
            combo.pack(side="left", padx=(0, 12))
            patch_combo_scroll(combo)
        ctk.CTkLabel(filters, text="Search:").pack(side="left", padx=(0, 6))
        self._search_var = ctk.StringVar()
        self._search_var.trace_add("write", lambda *_: self._on_search())
        ctk.CTkEntry(filters, textvariable=self._search_var, width=200).pack(
            side="left"
        )
        self._locked_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            filters,
            text="Locked only",
            variable=self._locked_var,
            command=self._fill,
        ).pack(side="left", padx=12)
        self._count_label = ctk.CTkLabel(
            filters, text="", font=("Inter", 10), text_color=_HINT
        )
        self._count_label.pack(side="right")

        # Packed before the grid so a short window shrinks the grid
        buttons = ctk.CTkFrame(self.parent, fg_color="transparent")
        buttons.pack(side="bottom", fill="x", padx=10, pady=(0, 10))
        self._unlock_btn = ctk.CTkButton(
            buttons,
            text="Unlock Selected",
            width=130,
            command=lambda: self._stage(self._grid.selected, True),
        )
        self._unlock_btn.pack(side="left")
        self._undo_btn = ctk.CTkButton(
            buttons,
            text="Undo Selected",
            width=130,
            command=lambda: self._stage(self._grid.selected, False),
        )
        self._undo_btn.pack(side="left", padx=6)
        self._all_btn = ctk.CTkButton(
            buttons,
            text="Unlock All Shown",
            width=140,
            command=lambda: self._stage(self._grid.visible_keys(), True),
        )
        self._all_btn.pack(side="right")

        self._grid = VirtualIconGrid(
            self.parent,
            lambda _keys: self._update_buttons(),
            multi=True,
            on_activate=lambda key: self._stage([key], key not in self._staged),
            tooltip=self._tooltip,
            cell_w=124,
            cell_h=140,
            icon_size=72,
            fg_color=ds.LIST_BG,
            corner_radius=8,
        )
        self._grid.pack(fill="both", expand=True, padx=10, pady=(0, 6))

        if register_pending is not None:
            register_pending(
                PendingPage(
                    self.title,
                    self.changes,
                    self.prepare,
                    self.discard,
                    show=self._show,
                    details=self.details,
                    claims=lambda: self._flags(self._staged),
                    drop_claims=self._drop_flags,
                )
            )

    # --- Loading ----------------------------------------------------------- #

    def load(self, keep_staged: bool) -> None:
        """Show the selected character again."""
        if not keep_staged:
            self._staged.clear()
        self._read()
        self._fill()

    def refresh_states(self) -> None:
        """Follow writes of other tabs."""
        before = (self._owned, set(self._staged))
        self._read()
        if before != (self._owned, self._staged):
            self._fill()

    def _read(self) -> None:
        char = self._get_char()
        self._items = {u.id: u for u in ul.unlocks(self.kind)}
        self._owned = ul.owned_ids(char, self.kind) if char is not None else set()
        self._staged = (
            (self._staged & self._items.keys()) - self._owned
            if char is not None
            else set()
        )

    def _hero_name(self, item: ul.Unlock) -> str:
        return item.hero_name or _SHARED

    def _state(self, key: int) -> str:
        if key in self._staged:
            return "Unlocked *"
        return "Unlocked" if key in self._owned else "Locked"

    def _fill(self) -> None:
        char = self._get_char()
        if char is None:
            self._grid.set_entries([])
            self._count_label.configure(text="")
            self._hint.configure(text=self._get_error())
            self._update_buttons()
            return
        note = self._text + " Double-click or Unlock Selected, then Apply All."
        if self.kind == ul.GARB and not char.get_flag(ul.CHANGE_GARB_FLAG):
            note += " " + _GARB_MENU_NOTE
        self._hint.configure(text=note)

        hero = self._hero_var.get()
        entries = []
        for key, item in self._items.items():
            if hero != _ALL_HEROES and self._hero_name(item) != hero:
                continue
            if self._locked_var.get() and key in self._owned:
                continue
            name = item.name
            search = name
            if self.kind == ul.GARB:
                name = f"{self._hero_name(item)}: {name}"
                search = name
            locked = key not in self._owned and key not in self._staged
            entries.append(
                GridEntry(
                    key,
                    f"{name}\n{self._state(key)}",
                    search.lower(),
                    lambda item=item, locked=locked: _icon(item, locked),
                )
            )
        self._grid.set_entries(entries, keep_selection=True)
        self._count_label.configure(
            text=f"{len(self._owned)} of {len(self._items)} unlocked"
        )
        self._update_buttons()

    def _on_search(self) -> None:
        self._grid.apply_filter(self._search_var.get())
        self._update_buttons()

    def _tooltip(self, key: int) -> str:
        item = self._items.get(key)
        if item is None:
            return ""
        lines = [item.name]
        if self.kind != ul.GESTURE:
            lines.append(self._hero_name(item))
        lines.append(self._state(key))
        if item.flag:
            lines.append(f"Flag {item.flag}")
        return "\n".join(lines)

    def _update_buttons(self) -> None:
        def state(on: bool) -> str:
            return "normal" if on else "disabled"

        done = self._owned | self._staged
        picked = set(self._grid.selected)
        self._unlock_btn.configure(state=state(bool(picked - done)))
        self._undo_btn.configure(state=state(bool(picked & self._staged)))
        self._all_btn.configure(
            state=state(bool(set(self._grid.visible_keys()) - done))
        )

    # --- Staging ----------------------------------------------------------- #

    def _flags(self, keys) -> set[int]:
        return {self._items[k].flag for k in keys if self._items[k].flag}

    def _stage(self, keys, on: bool) -> None:
        if self._get_char() is None:
            return
        keys = set(keys) - self._owned
        if not keys:
            return
        if on:
            self._staged |= keys
        else:
            self._staged -= keys
        self._fill()
        self._grid.see(next(k for k in self._items if k in keys))
        claim(self.title, self._flags(keys))

    def _drop_flags(self, flags: set) -> None:
        dropped = {k for k in self._staged if self._items[k].flag in flags}
        if dropped:
            self._staged -= dropped
            self._fill()

    # --- Apply All --------------------------------------------------------- #

    def changes(self) -> int:
        return len(self._staged) if self._get_char() is not None else 0

    def details(self):
        rows = []
        for key in sorted(self._staged):
            item = self._items[key]
            name = item.name
            if self.kind == ul.GARB:
                name = f"{self._hero_name(item)}: {name}"
            rows.append((name, "Locked", "Unlocked"))
        return rows

    def discard(self) -> None:
        self._staged.clear()
        self._fill()

    def prepare(self):
        char = self._get_char()
        if char is None:
            raise StageError("No character loaded.")
        items = [self._items[k] for k in sorted(self._staged)]
        problem = ul.unlock_problem(char, items)
        if problem:
            raise StageError(problem)
        return lambda: ul.unlock(char, items)
