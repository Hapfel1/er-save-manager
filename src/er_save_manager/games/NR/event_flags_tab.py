"""
Nightreign Event Flags tab: pages Flags (named flags and a lookup by flag id),
Chalices, Garbs and Gestures (unlocks_page) and Range (every id in a typed
range).

Set and Clear stage the change; Apply All writes it with the other edits.
Staging claims the flag id (pending.claim), so the newest staged edit of a
flag wins over another page's.
"""

from __future__ import annotations

import customtkinter as ctk

from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui import palette
from er_save_manager.ui.flag_range import StagedFlagRange
from er_save_manager.ui.pending import PendingPage, StageError, claim
from er_save_manager.ui.tree_sort import sortable
from er_save_manager.ui.utils import patch_combo_scroll
from er_save_manager.validation.numbers import parse_whole

from . import unlocks
from .event_flags import FlagInfo, flag_infos, flag_stored
from .unlocks_page import UnlocksPage

_ALL_CATEGORIES = "All categories"
_HINT = ("gray40", "gray60")
_PAGE = "Event flags"
_RANGE_PAGE = "Flag range"


def _state_text(on: bool) -> str:
    return "On" if on else "Off"


class NREventFlagsTab:
    def __init__(self, parent, get_nr_save, register_pending=None) -> None:
        self.parent = parent
        self._get_nr_save = get_nr_save
        self._register_pending = register_pending
        self._current_slot = -1
        # Named flags by id; the items on the unlock pages are left out of the
        # Flags list, since their flag alone does not hand out the item
        self._infos = dict(flag_infos())
        self._unlock_flags = set()
        for kind in (unlocks.CHALICE, unlocks.GARB, unlocks.GESTURE):
            for item in unlocks.unlocks(kind):
                if item.flag:
                    self._unlock_flags.add(item.flag)
                    owner = f"{item.hero_name}: " if kind == unlocks.GARB else ""
                    name = f"{owner}{item.name} unlocked"
                    self._infos.setdefault(item.flag, FlagInfo(kind, name))
        # Flag id -> staged state, only for flags that differ from the save
        self._staged: dict[int, bool] = {}
        self._rows: dict[int, str] = {}
        self._checked_id: int | None = None

    # --- Layout ------------------------------------------------------------ #

    def setup_ui(self) -> None:
        outer = ctk.CTkFrame(self.parent, corner_radius=12)
        outer.pack(fill="both", expand=True, pady=(0, 10))

        header = ctk.CTkFrame(outer, fg_color="transparent")
        header.pack(fill="x", padx=10, pady=(10, 0))
        ctk.CTkLabel(header, text="Event Flags", font=("Inter", 16, "bold")).pack(
            side="left"
        )
        self._tabs = ctk.CTkTabview(
            outer,
            fg_color=("gray90", "gray20"),
            segmented_button_fg_color=("gray80", "gray35"),
            segmented_button_selected_color=palette.PURPLE,
            segmented_button_unselected_color=("gray70", "gray30"),
        )
        self._tabs.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        page = self._tabs.add("Flags")
        self._unlock_pages = []
        for kind, title in (
            (unlocks.CHALICE, "Chalices"),
            (unlocks.GARB, "Garbs"),
            (unlocks.GESTURE, "Gestures"),
        ):
            unlock_page = UnlocksPage(
                self._tabs.add(title),
                kind,
                self._char,
                self._unavailable_text,
                show=lambda title=title: self._tabs.set(title),
            )
            self._unlock_pages.append(unlock_page)
        self._range = StagedFlagRange(
            self._tabs.add("Range"),
            _RANGE_PAGE,
            self._range_flags,
            {flag: info.name for flag, info in self._infos.items()},
            register_pending=self._register_pending,
            show=lambda: self._tabs.set("Range"),
        )
        ds.wrap_to_width(
            ctk.CTkLabel(
                page,
                text="Flags the game data names, plus any other flag by id. "
                "Set and Clear change one flag; Apply All writes them. The "
                "battle records and the Remembrance chapter of each "
                "Nightfarer are stored apart and do not follow these flags.",
                font=("Inter", 10),
                text_color=_HINT,
                justify="left",
            )
        ).pack(fill="x", padx=10, pady=(2, 6))

        filters = ctk.CTkFrame(page, fg_color="transparent")
        filters.pack(fill="x", padx=10, pady=(0, 6))
        ctk.CTkLabel(filters, text="Category:").pack(side="left", padx=(0, 6))
        categories = list(
            dict.fromkeys(
                info.category
                for flag, info in self._infos.items()
                if flag not in self._unlock_flags
            )
        )
        self._category_var = ctk.StringVar(value=_ALL_CATEGORIES)
        category_combo = ctk.CTkComboBox(
            filters,
            values=[_ALL_CATEGORIES, *categories],
            variable=self._category_var,
            state="readonly",
            width=160,
            command=lambda _v: self._fill(),
        )
        category_combo.pack(side="left")
        patch_combo_scroll(category_combo)
        self._search_var = ctk.StringVar()
        self._search_var.trace_add("write", lambda *_: self._fill())
        ctk.CTkLabel(filters, text="Search:").pack(side="left", padx=(12, 6))
        ctk.CTkEntry(filters, textvariable=self._search_var, width=220).pack(
            side="left"
        )
        self._count_label = ctk.CTkLabel(
            filters, text="", font=("Inter", 10), text_color=_HINT
        )
        self._count_label.pack(side="right")

        # Packed before the list so a short window shrinks the list
        id_row = ctk.CTkFrame(page, fg_color="transparent")
        id_row.pack(side="bottom", fill="x", padx=10, pady=(0, 10))
        ctk.CTkLabel(id_row, text="Flag id:").pack(side="left", padx=(0, 4))
        self._id_var = ctk.StringVar()
        self._id_var.trace_add("write", lambda *_: self._on_id_typed())
        id_entry = ctk.CTkEntry(id_row, textvariable=self._id_var, width=130)
        id_entry.pack(side="left")
        id_entry.bind("<Return>", lambda _e: self._on_check_id())
        ctk.CTkButton(id_row, text="Check", width=80, command=self._on_check_id).pack(
            side="left", padx=(6, 0)
        )
        self._id_state = ctk.CTkLabel(id_row, text="", anchor="w")
        self._id_state.pack(side="left", fill="x", expand=True, padx=8)
        self._id_clear = ctk.CTkButton(
            id_row, text="Clear", width=80, command=lambda: self._on_set_id(False)
        )
        self._id_clear.pack(side="right")
        self._id_set = ctk.CTkButton(
            id_row, text="Set", width=80, command=lambda: self._on_set_id(True)
        )
        self._id_set.pack(side="right", padx=6)

        buttons = ctk.CTkFrame(page, fg_color="transparent")
        buttons.pack(side="bottom", fill="x", padx=10, pady=(0, 6))
        self._set_button = ctk.CTkButton(
            buttons,
            text="Set Selected",
            width=120,
            command=lambda: self._on_set_selected(True),
        )
        self._set_button.pack(side="left")
        self._clear_button = ctk.CTkButton(
            buttons,
            text="Clear Selected",
            width=120,
            command=lambda: self._on_set_selected(False),
        )
        self._clear_button.pack(side="left", padx=6)
        self._status = ctk.CTkLabel(
            buttons, text="", font=("Inter", 10), text_color=_HINT
        )
        self._status.pack(side="left", padx=8)

        frame, self._tree = ds.themed_tree(
            page,
            columns=("name", "flag", "category", "state"),
            show="headings",
            height=14,
            selectmode="extended",
        )
        for key, heading, width, anchor in (
            ("name", "Name", 420, "w"),
            ("flag", "Flag", 100, "center"),
            ("category", "Category", 120, "w"),
            ("state", "State", 70, "center"),
        ):
            self._tree.heading(key, text=heading)
            self._tree.column(key, width=width, anchor=anchor, stretch=key == "name")
        frame.pack(fill="both", expand=True, padx=10, pady=(0, 6))
        sortable(self._tree)
        self._tree.bind("<<TreeviewSelect>>", lambda _e: self._update_buttons())
        self._tree.bind("<Double-1>", self._on_double_click)
        # Other tabs write the save directly; Apply All writes staged flags
        self.parent.bind("<Map>", lambda _e: self._on_map(), add="+")

        if self._register_pending is not None:
            self._register_pending(
                PendingPage(
                    _PAGE,
                    self.flag_changes,
                    self.prepare_flags,
                    self.discard_flags,
                    show=lambda: self._tabs.set("Flags"),
                    details=self.flag_details,
                    claims=lambda: set(self._staged),
                    drop_claims=self._drop_flags,
                )
            )
        for unlock_page in self._unlock_pages:
            unlock_page.setup_ui(self._register_pending)
        self._range.setup_ui()
        self._fill()

    # --- Loading ----------------------------------------------------------- #

    def refresh(self) -> None:
        self.load_slot(self._current_slot)

    def load_slot(self, slot_idx: int) -> None:
        """Show the character in slot_idx; -1 or an empty slot clears the tab.
        Staged flags are dropped when the slot changes."""
        save = self._get_nr_save()
        if save is None or not (
            0 <= slot_idx < len(save.slots) and not save.slots[slot_idx].is_empty()
        ):
            slot_idx = -1
        same_slot = slot_idx == self._current_slot
        if not same_slot:
            self._staged.clear()
        self._current_slot = slot_idx
        self._drop_applied()
        self._fill()
        for unlock_page in self._unlock_pages:
            unlock_page.load(keep_staged=same_slot)
        self._range.load_slot(self._current_slot)

    def _loaded(self):
        """The selected slot, or None."""
        save = self._get_nr_save()
        if save is None or not 0 <= self._current_slot < len(save.slots):
            return None
        return save.slots[self._current_slot]

    def _char(self):
        """The selected slot when its flags can be read, else None."""
        slot = self._loaded()
        if slot is None or slot.flags_error:
            return None
        return slot

    def _unavailable_text(self) -> str:
        slot = self._loaded()
        error = slot.flags_error if slot is not None else None
        return f"Unavailable: {error}." if error else "No character loaded."

    def _range_flags(self):
        slot = self._loaded()
        if slot is None:
            raise StageError("No character loaded.")
        if slot.flags_error:
            raise StageError(f"Unavailable: {slot.flags_error}.")
        return slot

    def _drop_applied(self) -> None:
        """Forget staged states the save already holds (after Apply All or a
        write from another tab)."""
        char = self._char()
        if char is None:
            self._staged.clear()
            return
        for flag, state in list(self._staged.items()):
            if char.get_flag(flag) == state:
                del self._staged[flag]

    def _shown(self, char, flag: int) -> bool:
        state = self._staged.get(flag)
        return char.get_flag(flag) if state is None else state

    def _fill(self) -> None:
        tree = self._tree
        tree.delete(*tree.get_children())
        self._rows = {}
        char = self._char()
        if char is None:
            self._count_label.configure(text="")
            self._status.configure(text=self._unavailable_text())
            self._update_buttons()
            self._update_id()
            return
        self._status.configure(text="")
        category = self._category_var.get()
        query = self._search_var.get().strip().lower()
        for flag, info in self._infos.items():
            if flag in self._unlock_flags:
                continue
            if category != _ALL_CATEGORIES and info.category != category:
                continue
            if query and query not in info.name.lower() and query != str(flag):
                continue
            self._rows[flag] = tree.insert(
                "",
                "end",
                iid=str(flag),
                values=(info.name, flag, info.category, self._row_state(char, flag)),
            )
        tree.sorter.apply()
        self._count_label.configure(text=f"{len(self._rows)} flags")
        self._update_buttons()
        self._update_id()

    def _on_map(self) -> None:
        self._drop_applied()
        self._refresh_states()
        self._range.view.refresh_states()
        for unlock_page in self._unlock_pages:
            unlock_page.refresh_states()

    def _refresh_states(self) -> None:
        char = self._char()
        if char is None:
            return
        for flag, row in self._rows.items():
            self._tree.set(row, "state", self._row_state(char, flag))
        self._update_buttons()
        self._update_id()

    def _row_state(self, char, flag: int) -> str:
        text = _state_text(self._shown(char, flag))
        return f"{text} *" if flag in self._staged else text

    # --- Staging ----------------------------------------------------------- #

    def _stage(self, flags: list[int], on: bool) -> None:
        char = self._char()
        if char is None:
            return
        for flag in flags:
            if char.get_flag(flag) == on:
                self._staged.pop(flag, None)
            else:
                self._staged[flag] = on
            row = self._rows.get(flag)
            if row is not None:
                self._tree.set(row, "state", self._row_state(char, flag))
        self._update_buttons()
        self._update_id()
        claim(_PAGE, set(flags))

    def _drop_flags(self, keys: set) -> None:
        for flag in keys:
            self._staged.pop(flag, None)
        self._refresh_states()

    def _selected(self) -> list[int]:
        return [int(iid) for iid in self._tree.selection()]

    def _on_set_selected(self, on: bool) -> None:
        self._stage(self._selected(), on)

    def _on_double_click(self, event) -> None:
        row = self._tree.identify_row(event.y)
        char = self._char()
        if row and char is not None:
            flag = int(row)
            self._stage([flag], not self._shown(char, flag))

    def _update_buttons(self) -> None:
        char = self._char()
        picked = self._selected() if char is not None else []
        shown = [self._shown(char, f) for f in picked]
        self._set_button.configure(
            state="normal" if any(not s for s in shown) else "disabled"
        )
        self._clear_button.configure(state="normal" if any(shown) else "disabled")

    # --- Flag id lookup ---------------------------------------------------- #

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
        """Show the checked flag's state and name; Set and Clear act on it."""
        char = self._char()
        flag = self._checked_id
        stored = char is not None and flag is not None and flag_stored(flag)
        if flag is None or char is None:
            text = ""
        elif not stored:
            text = "Not stored in the save"
        else:
            text = _state_text(self._shown(char, flag))
            if flag in self._staged:
                text += " (unapplied)"
            if flag in self._infos:
                text += f" - {self._infos[flag].name}"
        self._id_state.configure(text=text)
        on = stored and self._shown(char, flag)
        self._id_set.configure(state="normal" if stored and not on else "disabled")
        self._id_clear.configure(state="normal" if on else "disabled")

    def _on_set_id(self, on: bool) -> None:
        if self._checked_id is not None:
            self._stage([self._checked_id], on)

    # --- Apply All --------------------------------------------------------- #

    def flag_changes(self) -> int:
        return len(self._staged) if self._char() is not None else 0

    def flag_details(self):
        if self._char() is None:
            return []
        rows = []
        for flag, on in self._staged.items():
            info = self._infos.get(flag)
            name = f"{info.name} ({flag})" if info else f"Flag {flag}"
            rows.append((name, _state_text(not on), _state_text(on)))
        return rows

    def discard_flags(self) -> None:
        self._staged.clear()
        self._fill()

    def prepare_flags(self):
        char = self._char()
        if char is None:
            raise StageError("No event flags loaded.")
        staged = dict(self._staged)

        def commit() -> None:
            for flag, on in staged.items():
                char.set_flag(flag, on)

        return commit
