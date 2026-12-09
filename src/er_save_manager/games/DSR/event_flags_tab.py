"""
DSR Event Flags Tab.

Boss kills and NPC state flags are edited in the NPCs & Bosses tab.
Sub-tabs: Flags (named list and a flag id row) | Doors | Shortcuts |
Item Pickups | Range (every id in a typed range).

Session/cycle flags in Flags are marked with * and noted as set by event
scripts at session start. Their saved value is the between-session state.

Every page stages its changes (shown with " *" after the state); Apply All
writes them.
"""

from __future__ import annotations

import contextlib
import json
import tkinter as tk
from pathlib import Path

import customtkinter as ctk

from er_save_manager.games.DSR.world_flags import (
    DOORS,
    EVENTS,
    PICKUPS,
    SHORTCUTS,
    FlagState,
    flag_state,
)
from er_save_manager.games.DSR.world_flags_pages import (
    DSRDoorsPage,
    DSRPickupsPage,
    DSRShortcutsPage,
)
from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui import palette
from er_save_manager.ui.flag_range import StagedFlagRange
from er_save_manager.ui.pending import Change, PendingPage, StageError, claim
from er_save_manager.ui.utils import bind_mousewheel

_DATA_DIR = Path(__file__).parent / "data"
_FLAGS_DB: dict | None = None


def _load_flags_db() -> dict:
    global _FLAGS_DB
    if _FLAGS_DB is None:
        _FLAGS_DB = json.loads(
            (_DATA_DIR / "dsr_named_flags.json").read_text(encoding="utf-8")
        )
    return _FLAGS_DB


def _range_names() -> dict[int, str]:
    """Flag id -> name for the Range page, from every DSR flag list."""
    db = _load_flags_db()
    names = {f["id"]: f["name"] for f in (*db["utility"], *db["gestures"])}
    for group in (*EVENTS, *DOORS, *SHORTCUTS):
        for flag in group.flags:
            names.setdefault(flag, group.label)
    for pickup in PICKUPS:
        names.setdefault(pickup.flag, pickup.items)
        if pickup.chest_flag is not None:
            names.setdefault(pickup.chest_flag, f"{pickup.items} (chest)")
    return names


def _state_color(on: bool) -> tuple[str, str]:
    """Badge text color: green for set flags and taught gestures, else muted."""
    return ds.FOUND if on else ds.MUTED


class _StagedView:
    """A character's flags with the staged values in place, for flag_state."""

    def __init__(self, char, staged: dict[int, bool]) -> None:
        self._char = char
        self._staged = staged

    def get_flag(self, flag_id: int) -> bool:
        state = self._staged.get(flag_id)
        return self._char.get_flag(flag_id) if state is None else state


# Sub-tab -> Apply All page name
_PAGE_NAMES = {
    "Flags": "Event flags",
    "Doors": "Doors",
    "Shortcuts": "Shortcuts",
    "Item Pickups": "Item pickups",
    "Range": "Flag range",
}


class DSREventFlagsTab:
    def __init__(self, parent, get_dsr_save, register_pending=None) -> None:
        self.parent = parent
        self._get_dsr_save = get_dsr_save
        self._register_pending = register_pending
        self._current_slot = -1
        self._world_built = False
        # Flags page row (its flags: one, or a world event's) -> staged
        # state, only for rows whose flags differ from it in the save
        self._staged: dict[tuple[int, ...], bool] = {}
        # Flag id -> name in the Apply All list; gesture flags read inverted
        self._flag_names: dict[int, str] = {}
        self._gesture_ids: set[int] = set()
        # (flags, gesture, badge) per Flags row
        self._badges: list[tuple[tuple[int, ...], bool, ctk.CTkLabel]] = []
        self._lookup_id_var: tk.StringVar | None = None
        self._lookup_result_var: tk.StringVar | None = None

    def setup_ui(self) -> None:
        outer = ctk.CTkFrame(self.parent, corner_radius=12)
        outer.pack(fill="both", expand=True, pady=(0, 10))

        header = ctk.CTkFrame(outer, fg_color="transparent")
        header.pack(fill="x", padx=10, pady=(10, 6))
        ctk.CTkLabel(header, text="Event Flags", font=("Inter", 16, "bold")).pack(
            side="left"
        )

        self._tabs = ctk.CTkTabview(
            outer,
            fg_color=("gray90", "gray20"),
            segmented_button_fg_color=("gray80", "gray35"),
            segmented_button_selected_color=palette.PURPLE,
            segmented_button_unselected_color=("gray70", "gray30"),
            command=self._on_tab_change,
        )
        self._tabs.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        self._world_parent = self._tabs.add("Flags")
        self._pages = {
            name: page(self._tabs.add(name), self._char, _PAGE_NAMES[name])
            for name, page in (
                ("Doors", DSRDoorsPage),
                ("Shortcuts", DSRShortcutsPage),
                ("Item Pickups", DSRPickupsPage),
            )
        }
        # Flag ids of different groups can name the same bit: claims are the
        # stored bits, as on the other pages
        self._range = StagedFlagRange(
            self._tabs.add("Range"),
            _PAGE_NAMES["Range"],
            self._range_flags,
            _range_names(),
            keys=lambda char, ids: char.flag_bits(ids),
            register_pending=self._register_pending,
            show=lambda: self._show("Range"),
        )
        for p, t in [
            (self._world_parent, "Load a character to view event flags."),
            *(
                (page.parent, f"Load a character to view {name.lower()}.")
                for name, page in self._pages.items()
            ),
        ]:
            ctk.CTkLabel(p, text=t, text_color=("gray50", "gray60")).pack(pady=40)
        # The Quest Progress dialog writes flags to the save at once
        self.parent.bind("<Map>", lambda _e: self._refresh_states(), add="+")

        if self._register_pending is None:
            self._range.setup_ui()
            return
        self._register_pending(
            PendingPage(
                _PAGE_NAMES["Flags"],
                self._flag_changes,
                self._prepare_flags,
                self._discard_flags,
                show=lambda: self._show("Flags"),
                details=self._flag_details,
                claims=self._flag_claims,
                drop_claims=self._drop_flag_claims,
            )
        )
        for tab, page in self._pages.items():
            self._register_pending(
                PendingPage(
                    _PAGE_NAMES[tab],
                    page.changes,
                    page.prepare,
                    page.discard,
                    show=lambda t=tab: self._show(t),
                    details=page.details,
                    claims=page.claims,
                    drop_claims=page.drop_claims,
                )
            )
        self._range.setup_ui()

    def _show(self, tab: str) -> None:
        self._tabs.set(tab)
        self._on_tab_change()

    def _on_tab_change(self) -> None:
        char = self._char()
        if char is None:
            return
        tab = self._tabs.get()
        if tab == "Flags":
            if not self._world_built:
                self._build_world_ui()
            self._refresh_world(char)
        elif tab in self._pages:
            page = self._pages[tab]
            if not page._built:
                page.build()
            page.refresh()

    # --- Flags ---------------------------------------------------------------- #

    def _build_world_ui(self) -> None:
        self._world_built = True
        for w in self._world_parent.winfo_children():
            w.destroy()

        ctk.CTkLabel(
            self._world_parent,
            text=(
                "Persistent: Rite of Kindling, Bottomless Box, Sin flags.\n"
                "Session/cycle flags (*): reset on NG+ or set by event scripts at load. "
                "Editing still takes effect in-game.\n"
                "Toggle stages a change, marked * after its state; Apply All writes it."
            ),
            font=("Inter", 10),
            text_color=("gray40", "gray70"),
            justify="left",
        ).pack(anchor="w", padx=12, pady=(8, 4))

        self._build_id_row()
        self._world_scroll = ctk.CTkScrollableFrame(
            self._world_parent, corner_radius=10
        )
        self._world_scroll.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        bind_mousewheel(self._world_scroll)

    def _refresh_world(self, char) -> None:
        for w in self._world_scroll.winfo_children():
            w.destroy()
        self._badges = []
        db = _load_flags_db()
        self._flag_names = {
            **{f["id"]: f["name"] for f in db["utility"]},
            **{f: e.label for e in EVENTS for f in e.flags},
            **{g["id"]: g["name"] for g in db["gestures"]},
        }
        self._gesture_ids = {g["id"] for g in db["gestures"]}

        by_group: dict[str, list] = {}
        for f in db["utility"]:
            by_group.setdefault(f.get("group", "Other"), []).append(f)

        for group_name, entries in by_group.items():
            ctk.CTkLabel(
                self._world_scroll, text=group_name, font=("Inter", 11, "bold")
            ).pack(anchor="w", padx=12, pady=(10, 2))
            for entry in entries:
                session = entry.get("session", False)
                note = entry.get("note", "")
                display = ("* " if session else "") + entry["name"]
                self._world_row(char, entry["id"], display, note)

        ctk.CTkLabel(
            self._world_scroll, text="World Events", font=("Inter", 11, "bold")
        ).pack(anchor="w", padx=12, pady=(10, 2))
        for entry in EVENTS:
            self._event_row(char, entry)

        ctk.CTkLabel(
            self._world_scroll,
            text="Gestures (CanLearn flags)",
            font=("Inter", 11, "bold"),
        ).pack(anchor="w", padx=12, pady=(10, 2))
        ctk.CTkLabel(
            self._world_scroll,
            text="1 = not yet taught by NPC.  0 = NPC has taught it.  Resets on NG+.",
            font=("Inter", 9),
            text_color=("gray50", "gray60"),
        ).pack(anchor="w", padx=12, pady=(0, 4))
        for entry in db["gestures"]:
            self._gesture_row(char, entry)

    def _world_row(self, char, flag_id: int, name: str, note: str = "") -> None:
        row = ctk.CTkFrame(self._world_scroll, fg_color=ds.ROW, corner_radius=6)
        row.pack(fill="x", padx=4, pady=2)
        row.grid_columnconfigure(2, weight=1)

        ctk.CTkLabel(
            row,
            text=f"{flag_id}",
            font=ds.SMALL,
            text_color=ds.MUTED,
            width=65,
        ).grid(row=0, column=0, padx=(8, 4), pady=(6, 0 if note else 6))
        badge = ctk.CTkLabel(row, text="", width=50, font=ds.BOLD)
        badge.grid(row=0, column=1, padx=(0, 6), pady=(6, 0 if note else 6))
        self._add_badge((flag_id,), False, badge)
        ctk.CTkLabel(
            row,
            text=name,
            anchor="w",
            font=ds.FONT,
            text_color=ds.ROW_TEXT,
        ).grid(row=0, column=2, sticky="w", padx=4, pady=(6, 0 if note else 6))
        ctk.CTkButton(
            row,
            text="Toggle",
            width=65,
            command=lambda fid=flag_id: self._toggle_flags((fid,)),
        ).grid(row=0, column=3, rowspan=(2 if note else 1), padx=(0, 8), pady=6)
        if note:
            ctk.CTkLabel(
                row,
                text=note,
                anchor="w",
                font=ds.SMALL,
                text_color=ds.MUTED,
            ).grid(row=1, column=0, columnspan=3, sticky="w", padx=(8, 4), pady=(0, 4))

    def _event_row(self, char, entry) -> None:
        """A world event row; Toggle sets or clears all of its flags."""
        row = ctk.CTkFrame(self._world_scroll, fg_color=ds.ROW, corner_radius=6)
        row.pack(fill="x", padx=4, pady=2)
        row.grid_columnconfigure(2, weight=1)
        ctk.CTkLabel(
            row,
            text=" + ".join(str(f) for f in entry.flags),
            font=ds.SMALL,
            text_color=ds.MUTED,
            width=65,
        ).grid(row=0, column=0, padx=(8, 4), pady=6)
        badge = ctk.CTkLabel(row, text="", width=50, font=ds.BOLD)
        badge.grid(row=0, column=1, padx=(0, 6), pady=6)
        self._add_badge(entry.flags, False, badge)
        ctk.CTkLabel(
            row, text=entry.label, anchor="w", font=ds.FONT, text_color=ds.ROW_TEXT
        ).grid(row=0, column=2, sticky="w", padx=4, pady=6)
        ctk.CTkButton(
            row,
            text="Toggle",
            width=65,
            command=lambda e=entry: self._toggle_flags(e.flags),
        ).grid(row=0, column=3, padx=(0, 8), pady=6)

    def _gesture_row(self, char, entry: dict) -> None:
        fid = entry["id"]
        row = ctk.CTkFrame(self._world_scroll, fg_color=ds.ROW, corner_radius=6)
        row.pack(fill="x", padx=4, pady=2)
        row.grid_columnconfigure(2, weight=1)
        ctk.CTkLabel(
            row,
            text=f"{fid}",
            font=ds.SMALL,
            text_color=ds.MUTED,
            width=65,
        ).grid(row=0, column=0, padx=(8, 4), pady=6)
        badge = ctk.CTkLabel(row, text="", width=90, font=ds.BOLD)
        badge.grid(row=0, column=1, padx=(0, 6), pady=6)
        self._add_badge((fid,), True, badge)
        ctk.CTkLabel(
            row,
            text=f"{entry['name']}  ({entry['teacher']})",
            anchor="w",
            font=ds.FONT,
            text_color=ds.ROW_TEXT,
        ).grid(row=0, column=2, sticky="w", padx=4, pady=6)
        ctk.CTkButton(
            row,
            text="Toggle",
            width=65,
            command=lambda f=fid: self._toggle_flags((f,)),
        ).grid(row=0, column=3, padx=(0, 8), pady=6)

    # --- Flags staging ------------------------------------------------------ #

    def _add_badge(self, flags: tuple[int, ...], gesture: bool, badge) -> None:
        self._badges.append((flags, gesture, badge))
        char = self._char()
        if char is not None:
            self._show_badge(char, flags, gesture, badge)

    def _show_badge(self, char, flags, gesture: bool, badge) -> None:
        on = flag_state(self._view(char), flags) is FlagState.SET
        if gesture:
            text, color = ("AVAILABLE", ds.MUTED) if on else ("TAUGHT", ds.FOUND)
        else:
            text, color = ("ON", ds.FOUND) if on else ("OFF", ds.MUTED)
        if self._staged_flags().keys() & set(flags):
            text += " *"
        badge.configure(text=text, text_color=color)

    def _update_badges(self) -> None:
        char = self._char()
        if char is None:
            return
        for flags, gesture, badge in self._badges:
            self._show_badge(char, flags, gesture, badge)

    def _staged_flags(self) -> dict[int, bool]:
        return {flag: on for row, on in self._staged.items() for flag in row}

    def _view(self, char) -> _StagedView:
        return _StagedView(char, self._staged_flags())

    def _shown(self, char, flag_id: int) -> bool:
        return self._view(char).get_flag(flag_id)

    def _stage_flags(self, char, flags: tuple[int, ...], value: bool) -> None:
        """Stage a row's flags as value; a row whose flags hold it in the
        save leaves the staged set. Staged rows sharing a bit with it, also
        through a flag id of another group, are replaced."""
        keys = char.flag_bits(flags)
        for row in list(self._staged):
            if row != flags and char.flag_bits(row) & keys:
                del self._staged[row]
        if all(char.get_flag(flag) == value for flag in flags):
            self._staged.pop(flags, None)
        else:
            self._staged[flags] = value
        self._update_badges()
        claim(_PAGE_NAMES["Flags"], keys)

    def _toggle_flags(self, flags: tuple[int, ...]) -> None:
        """Toggle one flag or a world event's flags as a group."""
        char = self._char()
        if char is None:
            return
        on = flag_state(self._view(char), flags) is FlagState.SET
        self._stage_flags(char, flags, not on)

    def _flag_text(self, flag_id: int, on: bool) -> str:
        if flag_id in self._gesture_ids:
            return "Available" if on else "Taught"
        return "On" if on else "Off"

    def _flag_changes(self) -> int:
        return len(self._staged) if self._char() is not None else 0

    def _flag_details(self) -> list[Change]:
        char = self._char()
        if char is None:
            return []
        rows = []
        for flags, on in self._staged.items():
            flag = flags[0]
            if len(flags) > 1:
                saved = flag_state(char, flags) is FlagState.SET
                name = f"{self._flag_names.get(flag, 'Flags')} ({' + '.join(map(str, flags))})"
            else:
                saved = char.get_flag(flag)
                label = self._flag_names.get(flag)
                name = f"{label} ({flag})" if label else f"Flag {flag}"
            rows.append((name, self._flag_text(flag, saved), self._flag_text(flag, on)))
        return rows

    def _discard_flags(self) -> None:
        self._staged.clear()
        self._update_badges()

    def _flag_claims(self) -> set:
        char = self._char()
        if char is None:
            return set()
        return char.flag_bits(flag for row in self._staged for flag in row)

    def _drop_flag_claims(self, keys: set) -> None:
        char = self._char()
        for row in list(self._staged):
            if char is None or char.flag_bits(row) & keys:
                del self._staged[row]
        self._update_badges()
        if char is not None and self._lookup_id_var is not None:
            with contextlib.suppress(ValueError):
                fid = int(self._lookup_id_var.get().strip())
                if self._lookup_result_var.get().startswith(f"Flag {fid} "):
                    self._show_lookup(char, fid)

    def _prepare_flags(self):
        char = self._char()
        if char is None:
            raise StageError("No character loaded.")
        staged = self._staged_flags()

        def commit() -> None:
            for flag, on in staged.items():
                char.set_flag(flag, on)

        return commit

    # --- Flag id row ------------------------------------------------------- #

    def _build_id_row(self) -> None:
        """Check, set or clear any flag by id; packed below the named list."""
        row = ctk.CTkFrame(self._world_parent, fg_color="transparent")
        row.pack(side="bottom", fill="x", padx=12, pady=(0, 8))
        ctk.CTkLabel(row, text="Flag id:").pack(side="left", padx=(0, 4))
        self._lookup_id_var = tk.StringVar()
        entry = ctk.CTkEntry(
            row,
            textvariable=self._lookup_id_var,
            width=130,
            placeholder_text="e.g. 11010000",
        )
        entry.pack(side="left")
        entry.bind("<Return>", lambda _e: self._lookup_read())
        ctk.CTkButton(row, text="Check", width=80, command=self._lookup_read).pack(
            side="left", padx=(6, 0)
        )
        self._lookup_result_var = tk.StringVar(value="")
        ctk.CTkLabel(row, textvariable=self._lookup_result_var, anchor="w").pack(
            side="left", padx=8
        )
        ctk.CTkButton(
            row, text="Clear", width=80, command=lambda: self._lookup_write(False)
        ).pack(side="right")
        ctk.CTkButton(
            row, text="Set", width=80, command=lambda: self._lookup_write(True)
        ).pack(side="right", padx=6)

    def _lookup_id(self, char) -> int | None:
        """The typed flag id when the character can read it, else None after
        showing why."""
        if char is None:
            self._lookup_result_var.set("No character loaded.")
            return None
        try:
            fid = int(self._lookup_id_var.get().strip())
        except ValueError:
            self._lookup_result_var.set("Invalid flag ID.")
            return None
        try:
            char.get_flag(fid)
        except Exception as exc:
            self._lookup_result_var.set(f"{exc}.")
            return None
        return fid

    def _show_lookup(self, char, fid: int) -> None:
        state = "ON (1)" if self._shown(char, fid) else "OFF (0)"
        tail = " (unapplied)" if fid in self._staged_flags() else ""
        self._lookup_result_var.set(f"Flag {fid}  ->  {state}{tail}")

    def _lookup_read(self) -> None:
        char = self._char()
        fid = self._lookup_id(char)
        if fid is not None:
            self._show_lookup(char, fid)

    def _lookup_write(self, value: bool) -> None:
        char = self._char()
        fid = self._lookup_id(char)
        if fid is None:
            return
        if fid == 0:
            # Map scripts test flag 0 as an always-off condition; no event
            # sets it.
            self._lookup_result_var.set("Flag 0 is reserved by the game.")
            return
        self._stage_flags(char, (fid,), value)
        self._show_lookup(char, fid)

    # --- Refresh / helpers ---------------------------------------------------- #

    def refresh(self) -> None:
        self.load_slot(self._current_slot)

    def load_slot(self, slot_idx: int) -> None:
        """Show the character in slot_idx; -1 or an empty slot clears the tab.
        Staged changes are dropped when the slot changes; the save's values
        replace staged ones it already holds (after Apply All)."""
        save = self._get_dsr_save()
        if save is None or not (
            0 <= slot_idx < len(save.characters) and save.characters[slot_idx]
        ):
            slot_idx = -1
        same = slot_idx == self._current_slot
        self._current_slot = slot_idx
        char = self._char()
        if char is None or not same:
            self._staged.clear()
        else:
            for row, on in list(self._staged.items()):
                if all(char.get_flag(flag) == on for flag in row):
                    del self._staged[row]
        for page in self._pages.values():
            page.drop_staged(applied_only=same)
        self._range.load_slot(slot_idx)
        self._on_tab_change()

    def _refresh_states(self) -> None:
        """Show the save's current values on the visible page in place."""
        tab = self._tabs.get()
        if tab == "Flags":
            self._update_badges()
        elif tab in self._pages:
            self._pages[tab].refresh_states()
        elif tab == "Range":
            self._range.view.refresh_states()

    def _range_flags(self):
        char = self._char()
        if char is None:
            raise StageError("No character loaded.")
        if char.flag_base() < 0:
            raise StageError("Event flag data not found in this character.")
        return char

    def _char(self):
        save = self._get_dsr_save()
        if save is None or not 0 <= self._current_slot < len(save.characters):
            return None
        return save.characters[self._current_slot]
