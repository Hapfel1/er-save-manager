"""Flag range page: every event flag id between two numbers, with the name
the game's flag data gives it and its state.

Ids the save has no storage for are listed as "Not stored" and never
written: each game's get_flag raises ValueError for them.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

import customtkinter as ctk

from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui import palette
from er_save_manager.ui.pending import Change, PendingPage, StageError, claim
from er_save_manager.ui.tooltip import MULTI_SELECT_TIP, add_tooltip
from er_save_manager.ui.tree_sort import sortable
from er_save_manager.validation.numbers import parse_whole

# Most ids one range lists; a larger list takes seconds to build
MAX_SPAN = 10_000
NOT_STORED = "Not stored"
_STAGED_MARK = " *"


def parse_range(first: str, last: str) -> range:
    """Ids from first to last, both included. Raises ValueError with the
    message for the user."""
    if not first.strip() or not last.strip():
        raise ValueError("Type the first and last flag id.")
    try:
        start = parse_whole(first)
    except ValueError:
        raise ValueError("From is not a flag id.") from None
    try:
        end = parse_whole(last)
    except ValueError:
        raise ValueError("To is not a flag id.") from None
    if end < start:
        raise ValueError("To is lower than From.")
    count = end - start + 1
    if count > MAX_SPAN:
        raise ValueError(
            f"The range holds {count:,} ids. Show at most {MAX_SPAN:,} at a time."
        )
    return range(start, end + 1)


def read_flag(flags, flag: int) -> bool | None:
    """State of flag, or None when the save does not store it."""
    try:
        return flags.get_flag(flag)
    except ValueError:
        return None


class FlagRangeView:
    """From / To row with Set Selected and Clear Selected, the list, and a
    status line.

    Args:
        parent: frame the view is built into.
        unavailable: returns why no flags can be shown, or None.
        states: (shown state or None when not stored, staged) per id.
        name: the flag's name, or "" when the game's data has none.
        stage: stages the ids (all stored) with the value.
        on_text, off_text: state column text.
    """

    def __init__(
        self,
        parent,
        *,
        unavailable: Callable[[], str | None],
        states: Callable[[range], list[tuple[bool | None, bool]]],
        name: Callable[[int], str],
        stage: Callable[[list[int], bool], None],
        on_text: str = "On",
        off_text: str = "Off",
    ) -> None:
        self.parent = parent
        self._unavailable = unavailable
        self._states = states
        self._name = name
        self._stage = stage
        self._texts = {True: on_text, False: off_text}
        self._range: range | None = None
        self._tree = None
        # Shown state per listed id; None for ids the save does not store
        self._shown: dict[int, bool | None] = {}

    def build(self) -> None:
        row = ctk.CTkFrame(self.parent, fg_color="transparent")
        row.pack(fill="x", padx=10, pady=(10, 6))
        ctk.CTkLabel(row, text="From:").pack(side="left", padx=(0, 4))
        self._from = ctk.CTkEntry(row, width=120)
        self._from.pack(side="left")
        ctk.CTkLabel(row, text="To:").pack(side="left", padx=(10, 4))
        self._to = ctk.CTkEntry(row, width=120)
        self._to.pack(side="left")
        show = ctk.CTkButton(row, text="Show", width=80, command=self.show_typed)
        show.pack(side="left", padx=(8, 0))
        tip = (
            f"Lists every id from From to To, at most {MAX_SPAN:,}. Ids the "
            "save does not store are listed as Not stored and cannot be changed."
        )
        for widget in (self._from, self._to, show):
            add_tooltip(widget, tip)
        for entry in (self._from, self._to):
            entry.bind("<Return>", lambda _e: self.show_typed())
        self._clear_button = ctk.CTkButton(
            row,
            text="Clear Selected",
            width=130,
            command=lambda: self._on_set(False),
        )
        self._clear_button.pack(side="right")
        self._set_button = ctk.CTkButton(
            row, text="Set Selected", width=130, command=lambda: self._on_set(True)
        )
        self._set_button.pack(side="right", padx=6)

        # Packed before the list so a short window shrinks the list
        self._status = ctk.CTkLabel(
            self.parent, text="", font=ds.SMALL, text_color=ds.MUTED, anchor="w"
        )
        self._status.pack(side="bottom", fill="x", padx=10, pady=(0, 8))

        box, self._tree = ds.themed_tree(
            self.parent,
            columns=("flag", "name", "state"),
            show="headings",
            height=12,
            selectmode="extended",
        )
        for key, heading, width, anchor in (
            ("flag", "Flag", 110, "w"),
            ("name", "Name", 480, "w"),
            ("state", "State", 110, "center"),
        ):
            self._tree.heading(key, text=heading)
            self._tree.column(key, width=width, anchor=anchor)
        self._tree.tag_configure("missing", foreground=palette.pick(ds.MUTED))
        box.pack(fill="both", expand=True, padx=10, pady=(0, 4))
        add_tooltip(self._tree, MULTI_SELECT_TIP)
        self._tree.bind("<<TreeviewSelect>>", lambda _e: self._update_buttons())
        sortable(self._tree)
        self.refresh()

    def show_typed(self) -> None:
        try:
            ids = parse_range(self._from.get(), self._to.get())
        except ValueError as exc:
            self._status.configure(text=str(exc), text_color=ds.WARNING)
            return
        self._range = ids
        self.refresh()

    def show_range(self, first: int, last: int) -> None:
        for entry, value in ((self._from, first), (self._to, last)):
            entry.delete(0, "end")
            entry.insert(0, str(value))
        self.show_typed()

    def _state_text(self, state: bool | None, staged: bool) -> str:
        if state is None:
            return NOT_STORED
        text = self._texts[state]
        return text + _STAGED_MARK if staged else text

    def refresh(self) -> None:
        """Rebuild the list from the save and the staged edits."""
        tree = self._tree
        if tree is None:
            return
        tree.delete(*tree.get_children())
        self._shown = {}
        reason = self._unavailable()
        if reason is not None or self._range is None:
            self._status.configure(
                text=reason or "Type a range of flag ids and click Show.",
                text_color=ds.MUTED,
            )
            self._update_buttons()
            return
        for flag, (state, staged) in zip(
            self._range, self._states(self._range), strict=True
        ):
            self._shown[flag] = state
            tree.insert(
                "",
                "end",
                iid=str(flag),
                values=(flag, self._name(flag), self._state_text(state, staged)),
                tags=("missing",) if state is None else (),
            )
        tree.sorter.apply()
        stored = sum(state is not None for state in self._shown.values())
        ids = len(self._range)
        text = f"{ids:,} ids, {stored:,} stored in the save"
        self._status.configure(text=text, text_color=ds.MUTED)
        self._update_buttons()

    def refresh_states(self) -> None:
        """Update the state column in place; keeps the selection."""
        if self._tree is None:
            return
        if not self._shown or self._unavailable() is not None:
            self.refresh()
            return
        for flag, (state, staged) in zip(
            self._range, self._states(self._range), strict=True
        ):
            self._shown[flag] = state
            self._tree.set(str(flag), "state", self._state_text(state, staged))
        self._update_buttons()

    def _selected(self) -> list[int]:
        """Selected ids the save stores."""
        picked = (int(iid) for iid in self._tree.selection())
        return [f for f in picked if self._shown.get(f) is not None]

    def _update_buttons(self) -> None:
        shown = [self._shown[f] for f in self._selected()]
        self._set_button.configure(
            state="normal" if any(not s for s in shown) else "disabled"
        )
        self._clear_button.configure(state="normal" if any(shown) else "disabled")

    def _on_set(self, value: bool) -> None:
        flags = self._selected()
        if flags:
            self._stage(flags, value)


class StagedFlagRange:
    """Range page of a DS game: its own staged flags, written by Apply All
    and claimed like the game's Flags page.

    Args:
        parent: frame the page is built into.
        page_name: name in the Apply All bar.
        get_flags: returns the loaded character's flags (get_flag and
            set_flag); raises StageError with the reason when none can be
            edited.
        names: flag id -> name for the flags the game's data names.
        keys: claim keys of the stored bits a set of ids writes; the ids
            themselves by default.
        register_pending, show: as for the other pages of the tab.
    """

    def __init__(
        self,
        parent,
        page_name: str,
        get_flags: Callable[[], object],
        names: dict[int, str],
        *,
        keys: Callable[[object, Iterable[int]], set] | None = None,
        register_pending: Callable[[PendingPage], None] | None = None,
        show: Callable[[], None] | None = None,
        on_text: str = "On",
        off_text: str = "Off",
    ) -> None:
        self.parent = parent
        self.page_name = page_name
        self._get_flags = get_flags
        self._names = names
        self._keys = keys or (lambda _flags, ids: set(ids))
        self._register_pending = register_pending
        self._show = show
        self._texts = {True: on_text, False: off_text}
        # Flag id -> staged state, only for flags that differ from the save
        self._staged: dict[int, bool] = {}
        self._slot: object = None
        self.view = FlagRangeView(
            parent,
            unavailable=self._unavailable,
            states=self._states,
            name=lambda flag: self._names.get(flag, ""),
            stage=self.stage,
            on_text=on_text,
            off_text=off_text,
        )

    def setup_ui(self) -> None:
        self.view.build()
        if self._register_pending is not None:
            self._register_pending(
                PendingPage(
                    self.page_name,
                    self.changes,
                    self.prepare,
                    self.discard,
                    show=self._show,
                    details=self.details,
                    claims=self.claims,
                    drop_claims=self.drop_claims,
                )
            )

    def load_slot(self, slot: object) -> None:
        """Staged flags are dropped when the slot changes; the save's values
        replace staged ones it already holds (after Apply All)."""
        if slot != self._slot:
            self._staged.clear()
        self._slot = slot
        flags = self._flags()
        for flag, value in list(self._staged.items()):
            if flags is None or read_flag(flags, flag) == value:
                del self._staged[flag]
        self.view.refresh()

    def _flags(self):
        try:
            return self._get_flags()
        except StageError:
            return None

    def _unavailable(self) -> str | None:
        try:
            self._get_flags()
        except StageError as exc:
            return str(exc)
        return None

    def _states(self, ids: range) -> list[tuple[bool | None, bool]]:
        flags = self._flags()
        out = []
        for flag in ids:
            staged = self._staged.get(flag)
            state = read_flag(flags, flag) if staged is None else staged
            out.append((state, staged is not None))
        return out

    def stage(self, ids: list[int], value: bool) -> None:
        flags = self._flags()
        if flags is None:
            return
        acted = [f for f in ids if read_flag(flags, f) is not None]
        keys = self._keys(flags, acted)
        # Staged ids that name the same bit through another id are replaced
        for other in list(self._staged):
            if other not in acted and self._keys(flags, [other]) & keys:
                del self._staged[other]
        for flag in acted:
            if flags.get_flag(flag) == value:
                self._staged.pop(flag, None)
            else:
                self._staged[flag] = value
        self.view.refresh_states()
        claim(self.page_name, keys)

    # --- Apply All --------------------------------------------------------- #

    def changes(self) -> int:
        return len(self._staged) if self._flags() is not None else 0

    def details(self) -> list[Change]:
        if self._flags() is None:
            return []
        rows = []
        for flag, value in self._staged.items():
            label = self._names.get(flag)
            name = f"{label} ({flag})" if label else f"Flag {flag}"
            rows.append((name, self._texts[not value], self._texts[value]))
        return rows

    def claims(self) -> set:
        flags = self._flags()
        return set() if flags is None else self._keys(flags, self._staged)

    def drop_claims(self, keys: set) -> None:
        flags = self._flags()
        for flag in list(self._staged):
            if flags is None or self._keys(flags, [flag]) & keys:
                del self._staged[flag]
        self.view.refresh_states()

    def discard(self) -> None:
        self._staged.clear()
        self.view.refresh_states()

    def prepare(self):
        flags = self._get_flags()
        staged = dict(self._staged)

        def commit() -> None:
            for flag, value in staged.items():
                flags.set_flag(flag, value)

        return commit
