"""
AC6 editor tabs: Save Inspector, Character Editor (Stats, Inventory, OS
Tuning, AC Data, Emblems), World State (Missions, Arena) and Event Flags.
Stats, mission ranks, tuning levels, arena and flags stage in the pending
bar; adding parts, imports and deletes write at once with one backup.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

import customtkinter as ctk

from er_save_manager.games.AC6 import catalog
from er_save_manager.games.AC6 import designs as D
from er_save_manager.games.AC6 import emblem_image as EI
from er_save_manager.games.AC6.container import ContainerError
from er_save_manager.games.AC6.save import NO_RANK, RANK_LABELS, AC6Save
from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui.flag_range import StagedFlagRange
from er_save_manager.ui.messagebox import CTkMessageBox
from er_save_manager.ui.pending import (
    FieldTracker,
    PendingPage,
    StageError,
    apply_edit,
    claim,
    var_state,
)
from er_save_manager.ui.tree_sort import TreeSort
from er_save_manager.ui.utils import number_entry, patch_combo_scroll, pick_file
from er_save_manager.validation.numbers import parse_whole

_HINT = ds.MUTED
_NO_RANK_LABEL = "-"
# Staged and saved value of a mission missing from the cleared list
_NOT_CLEARED = -1
_COAM_MAX = 999_999_999
_CYCLES_MAX = 99
_AC_FILES = [("AC6 AC data", "*.ac6design"), ("All files", "*.*")]
_EMBLEM_FILES = [("AC6 emblem", "*.ac6emblem"), ("All files", "*.*")]
_PICTURE_FILES = [
    ("Pictures", "*.png *.jpg *.jpeg *.webp *.bmp *.gif"),
    ("All files", "*.*"),
]
_EMBLEM_PAGES = (1, 2, 3, 4)
# Picture detail: (max layers, max shapes). The game's limits are not known.
_SHAPE_CHOICES = (32, 64, 128)
_BACKGROUNDS = {
    "Automatic": EI.AUTO,
    "Keep": EI.KEEP,
    "Remove outside": EI.REMOVE_OUTSIDE,
    "Remove everywhere": EI.REMOVE_ALL,
}
_BAY_NOTE = "Needs Weapon Bay (OS Tuning)"


@dataclass
class AC6Context:
    get_save: Callable[[], AC6Save | None]
    get_save_path: Callable[[], Path | None]
    reload: Callable[[], None]
    show_toast: Callable[..., None]
    register_pending: Callable[[str], Callable[[PendingPage], None]] | None = None
    # Top-level tab name -> CharacterPagesTab holding its pages
    holders: dict = field(default_factory=dict)
    pages: list = field(default_factory=list)
    # Staged values other pages need: "arena" won ids, "levels" tuning levels
    staged: dict = field(default_factory=dict)

    def arena_won(self, save: AC6Save) -> list[int]:
        """Won arena fights with staged changes applied."""
        get = self.staged.get("arena")
        return get(save) if get else save.arena_cleared()

    def os_levels(self, save: AC6Save) -> list[int]:
        """OS tuning levels with staged changes applied."""
        get = self.staged.get("levels")
        return get(save) if get else save.player.os_levels()

    def refresh_chips(self, page) -> None:
        """Refresh the other pages that show the OST chip count."""
        for other in self.pages:
            if other is not page and other.SHOWS_CHIPS:
                other.refresh_if_built()

    def register(self, top: str, sub: str, page: PendingPage) -> None:
        """Register a staged page; Show selects its top-level tab and sub-tab."""
        if self.register_pending is not None:
            holder = self.holders.get(top)
            show = (lambda: holder.select(sub)) if holder is not None else None
            self.register_pending(top)(replace(page, show=show))

    def loaded(self, parent) -> AC6Save | None:
        save = self.get_save()
        if save is None or self.get_save_path() is None:
            CTkMessageBox.showwarning(
                "No Save Loaded", "Load an AC6 save first.", parent=parent
            )
            return None
        return save

    def apply(
        self,
        parent,
        op: str,
        message: str | Callable[[], str],
        change: Callable[[AC6Save], object],
    ) -> bool:
        """Back up, run change on the loaded save and write it, through the
        window's shared write rules. message may be built after change ran."""
        from er_save_manager.backup.manager import BackupManager

        save = self.loaded(parent)
        if save is None:
            return False
        path = Path(self.get_save_path())

        def run() -> None:
            change(save)
            save.mark_player_changed()

        if not apply_edit(
            parent,
            "edit the save",
            run,
            backup=lambda: BackupManager(path).create_backup(operation=op, save=None),
            write=lambda: save.save_to_file(path),
            process=("armoredcore6.exe", "Armored Core VI"),
        ):
            return False
        self.reload()
        self.show_toast(message() if callable(message) else message, duration=3000)
        return True


def _page(parent, hint: str) -> ctk.CTkFrame:
    """Sub-tab body with the hint line other game pages use."""
    outer = ctk.CTkFrame(parent, fg_color="transparent")
    outer.pack(fill="both", expand=True)
    ds.wrap_to_width(
        ctk.CTkLabel(outer, text=hint, font=("Inter", 11), text_color=_HINT)
    ).pack(fill="x", padx=10, pady=(4, 6))
    return outer


def _tree(parent, columns: list[tuple[str, str, int]]):
    box, tree = ds.themed_tree(
        parent, columns=[c[0] for c in columns], show="headings", selectmode="extended"
    )
    for key, label, width in columns:
        tree.heading(key, text=label)
        tree.column(key, width=width, stretch=key == columns[1][0])
    box.pack(fill="both", expand=True, padx=10, pady=(0, 8))
    # _Tab.refresh sorts again after a refill
    tree.sorter = TreeSort(tree, {key: label for key, label, _w in columns})
    return tree


def _combo(parent, values: list[str], width: int = 160) -> ctk.CTkComboBox:
    combo = ctk.CTkComboBox(parent, values=values, width=width, state="readonly")
    combo.set(values[0])
    patch_combo_scroll(combo)
    return combo


class _Tab:
    SHOWS_CHIPS = False

    def __init_subclass__(cls, **kwargs) -> None:
        super().__init_subclass__(**kwargs)
        refresh = cls.__dict__.get("refresh")
        if refresh is None:
            return

        def sorted_refresh(self) -> None:
            refresh(self)
            sorter = getattr(getattr(self, "tree", None), "sorter", None)
            if sorter is not None:
                sorter.apply()

        cls.refresh = sorted_refresh

    def __init__(self, parent, ctx: AC6Context, top: str, sub: str) -> None:
        self.parent = parent
        self.ctx = ctx
        self.top = top
        self.sub = sub
        self.built = False
        ctx.pages.append(self)

    def load_slot(self, _slot: int) -> None:
        """CharacterPagesTab hook; the save holds one pilot, no slots."""
        self.refresh_if_built()

    def _register(self, page: PendingPage) -> None:
        self.ctx.register(self.top, self.sub, page)

    def setup_ui(self) -> None:
        self._build()
        self.built = True

    def _build(self) -> None:
        raise NotImplementedError

    def refresh(self) -> None:
        raise NotImplementedError

    def refresh_if_built(self) -> None:
        if self.built:
            self.refresh()


class _StagedRows:
    """Edits of one page held until Apply All: row key -> new value. Dropped
    when another save object is loaded."""

    def __init__(self) -> None:
        self.rows: dict[int, int] = {}
        self._save: AC6Save | None = None

    def sync(self, save: AC6Save | None, saved) -> None:
        """Drop all rows for another save, and rows the save already holds
        (after Apply All wrote them)."""
        if save is not self._save:
            self.rows.clear()
            self._save = save
        for key in [k for k, v in self.rows.items() if saved[k] == v]:
            del self.rows[key]

    def stage(self, key: int, value: int, saved: int) -> None:
        if value == saved:
            self.rows.pop(key, None)
        else:
            self.rows[key] = value


def _value_grid(parent, rows: tuple[str, ...], entries: tuple[str, ...] = ()):
    """Label column and value column; rows in entries get an entry field.
    Returns the value variables and the entry widgets, both by label."""
    grid = ctk.CTkFrame(parent, fg_color="transparent")
    grid.pack(fill="x", padx=10, pady=4)
    values: dict[str, tk.StringVar] = {}
    fields: dict[str, ctk.CTkEntry] = {}
    for i, label in enumerate(rows):
        ctk.CTkLabel(grid, text=label, font=ds.FONT).grid(
            row=i, column=0, sticky="w", padx=(0, 24), pady=2
        )
        var = tk.StringVar(value="-")
        values[label] = var
        if label in entries:
            widget = fields[label] = ctk.CTkEntry(grid, textvariable=var, width=140)
        else:
            widget = ctk.CTkLabel(grid, textvariable=var, font=ds.BOLD)
        widget.grid(row=i, column=1, sticky="w", pady=2)
    return values, fields


def _over_limit(record: D.EmblemRecord) -> bool:
    try:
        return EI.total_shapes(EI.parse(record.image())) > EI.MAX_SHAPES
    except EI.EmblemImageError:
        return False


class InspectorTab(_Tab):
    _ROWS = (
        "Pilot",
        "COAM",
        "Cleared cycles",
        "Mission ranks",
        "Arena",
        "OST chips",
        "Combat logs",
        "Archives",
        "Parts owned",
        "User emblems",
    )

    def _build(self) -> None:
        outer = _page(
            self.parent,
            "Progress read from the loaded save. Edit it in Character Editor and "
            "World State.",
        )
        self.values, _ = _value_grid(outer, self._ROWS)

    def refresh(self) -> None:
        save = self.ctx.get_save()
        if save is None:
            for var in self.values.values():
                var.set("-")
            return
        player = save.player
        ranks = save.mission_ranks()
        arena = save.arena_cleared()
        owned = {row.item_id for row in player.inventory()}
        levels = player.os_levels()
        self.values["Pilot"].set(player.pilot_name or "-")
        self.values["COAM"].set(f"{player.coam:,}")
        self.values["Cleared cycles"].set(str(save.clear_count))
        s_count = sum(1 for r in ranks.values() if r == 4)
        self.values["Mission ranks"].set(
            f"{s_count} of {len(ranks)} listed missions at S"
        )
        self.values["Arena"].set(f"{len(arena)} of {len(catalog.arena())} fights")
        self.values["OST chips"].set(
            f"{catalog.chips_free(arena, levels)} free of "
            f"{catalog.chips_earned(arena)} earned"
        )
        self.values["Combat logs"].set(
            f"{len(save.combat_logs())} of {len(catalog.combat_logs())}"
        )
        self.values["Archives"].set(
            f"{sum(1 for a in catalog.archives() if a in owned)} of "
            f"{len(catalog.archives())}"
        )
        self.values["Parts owned"].set(
            f"{sum(1 for p in catalog.parts() if p in owned)} of {len(catalog.parts())}"
        )
        records = save.emblems().records
        over = sum(1 for r in records if _over_limit(r))
        self.values["User emblems"].set(
            f"{len(records)}, {over} over {EI.MAX_SHAPES} shapes (the game cannot "
            "load the save; delete them in Emblems)"
            if over
            else str(len(records))
        )


class StatsTab(_Tab):
    _CYCLES = "Cleared cycles"

    def _build(self) -> None:
        outer = _page(
            self.parent,
            "Cleared cycles counts finished playthroughs; the garage script "
            "checks it for NG+ content.",
        )
        self.values, fields = _value_grid(
            outer, ("Pilot", "COAM", self._CYCLES), entries=("COAM", self._CYCLES)
        )
        self.values["COAM"].set("")
        self.values[self._CYCLES].set("")
        self.read_coam = number_entry(
            fields["COAM"], self.values["COAM"], 0, _COAM_MAX, grouping=True
        )
        self.read_cycles = number_entry(
            fields[self._CYCLES], self.values[self._CYCLES], 0, _CYCLES_MAX
        )
        self.fields = FieldTracker(
            var_state(
                {"coam": self.values["COAM"], "cycles": self.values[self._CYCLES]}
            ),
            labels={"coam": "COAM", "cycles": self._CYCLES},
        )
        self._register(
            PendingPage(
                "Stats",
                self.fields.changes,
                self._prepare,
                self.refresh,
                details=self.fields.details,
            )
        )

    def refresh(self) -> None:
        save = self.ctx.get_save()
        if save is None:
            self.values["Pilot"].set("-")
            self.values["COAM"].set("")
            self.values[self._CYCLES].set("")
            self.fields.clear()
            return
        self.values["Pilot"].set(save.player.pilot_name or "-")
        self.values["COAM"].set(f"{save.player.coam:,}")
        self.values[self._CYCLES].set(str(save.clear_count))
        self.fields.mark_clean()

    def _prepare(self):
        save = self.ctx.get_save()
        if save is None:
            raise StageError("No save loaded.")
        coam = self.read_coam()
        if coam is None:
            raise StageError(f"COAM must be a whole number from 0 to {_COAM_MAX:,}.")
        cycles = self.read_cycles()
        if cycles is None:
            raise StageError(
                f"Cleared cycles must be a whole number from 0 to {_CYCLES_MAX}."
            )

        def commit() -> None:
            save.player.coam = coam
            save.set_clear_count(cycles)
            save.mark_player_changed()

        return commit


class MissionsTab(_Tab):
    _RANKS = [*RANK_LABELS.values()][::-1] + [_NO_RANK_LABEL]

    def _build(self) -> None:
        outer = _page(
            self.parent,
            "Every mission and its best rank. Setting a rank or Mark Cleared on "
            "a mission not cleared yet adds it to the cleared missions; story "
            "progress of the playthrough is not changed and no reward is paid.",
        )
        bar = ctk.CTkFrame(outer, fg_color="transparent")
        bar.pack(fill="x", padx=10, pady=(0, 6))
        ctk.CTkLabel(bar, text="Rank").pack(side="left", padx=(0, 6))
        self.rank = _combo(bar, self._RANKS, width=80)
        self.rank.pack(side="left")
        ds.button(bar, "Set Selected", self._set_selected, width=120).pack(
            side="left", padx=8
        )
        ds.button(bar, "Set All to S", self._set_all, primary=False, width=120).pack(
            side="left"
        )
        ds.button(
            bar, "Mark Cleared", self._mark_cleared, primary=False, width=120
        ).pack(side="left", padx=8)
        self.search = tk.StringVar()
        self.search.trace_add("write", lambda *_: self.refresh())
        ctk.CTkEntry(bar, textvariable=self.search, width=200).pack(side="right")
        ctk.CTkLabel(bar, text="Search:").pack(side="right", padx=(12, 6))
        self.tree = _tree(
            outer,
            [
                ("id", "ID", 70),
                ("name", "Mission", 360),
                ("cleared", "Cleared", 80),
                ("rank", "Rank", 60),
            ],
        )
        self.staged = _StagedRows()
        self._register(
            PendingPage(
                "Mission Ranks",
                lambda: len(self.staged.rows),
                self._prepare,
                self._discard,
                details=self._details,
            ),
        )

    def _name(self, mid: int) -> str:
        info = catalog.missions().get(mid, {})
        name = info.get("name", f"Mission {mid}")
        return f"{name} (alternate)" if info.get("alt") else name

    @staticmethod
    def _saved(save: AC6Save) -> dict[int, int]:
        """Rank per mission; _NOT_CLEARED for missions missing from the
        cleared list. Training missions have their own list and are left out."""
        ranks = save.mission_ranks()
        training = set(save.training_missions())
        return {
            mid: ranks.get(mid, _NOT_CLEARED)
            for mid in sorted({*catalog.missions(), *ranks})
            if mid not in training
            and not catalog.missions().get(mid, {}).get("training")
        }

    def refresh(self) -> None:
        self.tree.delete(*self.tree.get_children())
        save = self.ctx.get_save()
        self.staged.sync(save, self._saved(save) if save else {})
        if save is None:
            return
        query = self.search.get().strip().lower()
        for mid, rank in self._saved(save).items():
            if query and query not in self._name(mid).lower() and query != str(mid):
                continue
            self.tree.insert(
                "",
                "end",
                iid=str(mid),
                values=(mid, self._name(mid), *self._cells(mid, rank)),
            )

    def _cells(self, mid: int, saved: int) -> tuple[str, str]:
        """Cleared and Rank column text, with the staged value when there is one."""
        staged = mid in self.staged.rows
        rank = self.staged.rows[mid] if staged else saved
        mark = " *" if staged else ""
        if rank == _NOT_CLEARED:
            return "No", ""
        cleared = "Yes" + (mark if saved == _NOT_CLEARED else "")
        return cleared, RANK_LABELS.get(rank, _NO_RANK_LABEL) + mark

    def _stage(self, mission_ids: list[int], rank: int) -> None:
        save = self.ctx.loaded(self.parent)
        if save is None:
            return
        saved = self._saved(save)
        for mid in mission_ids:
            self.staged.stage(mid, rank, saved[mid])
            if not self.tree.exists(str(mid)):
                continue
            self.tree.item(
                str(mid), values=(mid, self._name(mid), *self._cells(mid, saved[mid]))
            )

    def _mark_cleared(self) -> None:
        save = self.ctx.loaded(self.parent)
        if save is None:
            return
        saved = self._saved(save)
        selected = [int(i) for i in self.tree.selection()]
        if not selected:
            CTkMessageBox.showwarning(
                "No Mission Selected",
                "Select one or more missions.",
                parent=self.parent,
            )
            return
        self._stage(
            [m for m in selected if self.staged.rows.get(m, saved[m]) == _NOT_CLEARED],
            NO_RANK,
        )

    def _set_selected(self) -> None:
        choice = self.rank.get()
        rank = next((k for k, v in RANK_LABELS.items() if v == choice), NO_RANK)
        selected = [int(i) for i in self.tree.selection()]
        if not selected:
            CTkMessageBox.showwarning(
                "No Mission Selected",
                "Select one or more missions.",
                parent=self.parent,
            )
            return
        self._stage(selected, rank)

    def _set_all(self) -> None:
        """S on every cleared mission."""
        save = self.ctx.get_save()
        if save is not None:
            self._stage(list(save.mission_ranks()), 4)

    @staticmethod
    def _text(rank: int) -> str:
        if rank == _NOT_CLEARED:
            return "Not cleared"
        return RANK_LABELS.get(rank, "Cleared, no rank")

    def _details(self):
        save = self.ctx.get_save()
        saved = self._saved(save) if save else {}
        return [
            (
                f"{self._name(mid)} ({mid})",
                self._text(saved.get(mid, _NOT_CLEARED)),
                self._text(rank),
            )
            for mid, rank in sorted(self.staged.rows.items())
        ]

    def _discard(self) -> None:
        self.staged.rows.clear()
        self.refresh()

    def _prepare(self):
        save = self.ctx.get_save()
        if save is None:
            raise StageError("No save loaded.")
        rows = dict(self.staged.rows)

        def commit() -> None:
            for mid, rank in rows.items():
                save.set_mission_rank(mid, rank)

        return commit


class PartsTab(_Tab):
    _ARCHIVES = "Archives"
    _LOGS = "Combat Logs"

    def _build(self) -> None:
        outer = _page(
            self.parent,
            "Add parts, archives and combat logs. Each part is added once per click.",
        )
        bar = ctk.CTkFrame(outer, fg_color="transparent")
        bar.pack(fill="x", padx=10, pady=(0, 6))
        categories = [
            "All Parts",
            *catalog.SLOT_LABELS.values(),
            self._ARCHIVES,
            self._LOGS,
        ]
        self.category = _combo(bar, categories, width=170)
        self.category.configure(command=lambda _v: self.refresh())
        self.category.pack(side="left")
        self.missing_only = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            bar, text="Missing only", variable=self.missing_only, command=self.refresh
        ).pack(side="left", padx=10)
        ds.button(bar, "Add Selected", self._add_selected, width=120).pack(side="right")
        self.status = tk.StringVar(value="")
        ctk.CTkLabel(outer, textvariable=self.status, text_color=_HINT).pack(
            anchor="w", padx=10
        )
        self.tree = _tree(
            outer,
            [("kind", "Category", 130), ("name", "Name", 320), ("owned", "Owned", 70)],
        )

    def _rows(self, save: AC6Save) -> list[tuple[str, str, str, int]]:
        choice = self.category.get()
        inventory = save.player.inventory()
        counts: dict[int, int] = {}
        for row in inventory:
            counts[row.item_id] = counts.get(row.item_id, 0) + row.quantity
        rows = []
        if choice == self._LOGS:
            have = save.combat_logs()
            for lid, info in catalog.combat_logs().items():
                name = info.get("name", f"Combat log {lid}")
                rows.append((f"log:{lid}", "Combat Log", name, int(lid in have)))
            return rows
        if choice == self._ARCHIVES:
            for gid, info in catalog.archives().items():
                rows.append(
                    (f"item:{gid}", "Archive", info["name"], counts.get(gid, 0))
                )
            return rows
        for pid, info in catalog.parts().items():
            label = catalog.SLOT_LABELS[info["slot"]]
            if choice not in ("All Parts", label):
                continue
            rows.append((f"item:{pid}", label, info["name"], counts.get(pid, 0)))
        return rows

    def refresh(self) -> None:
        self.tree.delete(*self.tree.get_children())
        save = self.ctx.get_save()
        if save is None:
            return
        rows = self._rows(save)
        shown = 0
        for key, kind, name, owned in rows:
            if self.missing_only.get() and owned:
                continue
            self.tree.insert("", "end", iid=key, values=(kind, name, owned))
            shown += 1
        self.status.set(
            "The save already has every entry in this category."
            if rows and not shown
            else ""
        )

    def _add_selected(self) -> None:
        selected = list(self.tree.selection())
        if not selected:
            CTkMessageBox.showwarning(
                "Nothing Selected", "Select one or more entries.", parent=self.parent
            )
            return
        added = 0

        def change(s: AC6Save) -> None:
            nonlocal added
            for key in selected:
                kind, raw_id = key.split(":")
                item_id = int(raw_id)
                if kind == "log":
                    added += s.add_combat_log(item_id)
                    continue
                s.player.add_item(item_id)
                flag = catalog.archives().get(item_id, {}).get("flag")
                if flag:
                    s.set_flag(flag, True)
                added += 1

        self.ctx.apply(
            self.parent, "ac6_add_items", lambda: f"Added {added} entries", change
        )


class TuningTab(_Tab):
    SHOWS_CHIPS = True

    def _build(self) -> None:
        outer = _page(
            self.parent,
            "Levels cost OST chips. Chips come from arena wins, so levels cannot "
            "exceed the chips the save has earned.",
        )
        self.chips = tk.StringVar(value="")
        ctk.CTkLabel(outer, textvariable=self.chips, font=ds.BOLD).pack(
            anchor="w", padx=10, pady=(0, 6)
        )
        bar = ctk.CTkFrame(outer, fg_color="transparent")
        bar.pack(fill="x", padx=10, pady=(0, 6))
        ctk.CTkLabel(bar, text="Level").pack(side="left", padx=(0, 6))
        self.level = _combo(bar, ["0"], width=70)
        self.level.pack(side="left")
        ds.button(bar, "Set Selected", self._set_selected, width=120).pack(
            side="left", padx=8
        )
        self.tree = _tree(
            outer,
            [
                ("level", "Level", 60),
                ("name", "Tuning", 320),
                ("max", "Max", 50),
                ("cost", "Total Cost", 90),
            ],
        )
        self.tree.bind("<<TreeviewSelect>>", self._limit_levels, add="+")
        self.staged = _StagedRows()
        self.ctx.staged["levels"] = self._levels
        self._register(
            PendingPage(
                "OS Tuning",
                lambda: len(self.staged.rows),
                self._prepare,
                self._discard,
                details=self._details,
            ),
        )

    def _levels(self, save: AC6Save) -> list[int]:
        """Saved levels with the staged ones applied."""
        levels = save.player.os_levels()
        for index, level in self.staged.rows.items():
            levels[index] = level
        return levels

    def refresh(self) -> None:
        self.tree.delete(*self.tree.get_children())
        save = self.ctx.get_save()
        self.staged.sync(save, save.player.os_levels() if save else [])
        if save is None:
            self.chips.set("")
            return
        saved = save.player.os_levels()
        levels = self._levels(save)
        arena = self.ctx.arena_won(save)
        self.chips.set(
            f"OST chips: {catalog.chips_free(arena, levels)} free of "
            f"{catalog.chips_earned(arena)} earned"
        )
        for node in catalog.tuning():
            # Rows without menu text are not shown in the game's tuning menu
            if not node.name:
                continue
            mark = " *" if levels[node.index] != saved[node.index] else ""
            self.tree.insert(
                "",
                "end",
                iid=str(node.index),
                values=(
                    f"{levels[node.index]}{mark}",
                    node.label,
                    len(node.costs),
                    sum(node.costs),
                ),
            )

    def _limit_levels(self, _event=None) -> None:
        """Offer levels up to the highest maximum among the selected rows."""
        nodes = catalog.tuning()
        top = max((len(nodes[int(i)].costs) for i in self.tree.selection()), default=0)
        self.level.configure(values=[str(n) for n in range(top + 1)])
        if int(self.level.get() or 0) > top:
            self.level.set(str(top))

    def _set_selected(self) -> None:
        selected = [int(i) for i in self.tree.selection()]
        if not selected:
            CTkMessageBox.showwarning(
                "No Tuning Selected", "Select one or more tunings.", parent=self.parent
            )
            return
        save = self.ctx.loaded(self.parent)
        if save is None:
            return
        target = int(self.level.get())
        nodes = catalog.tuning()
        levels = self._levels(save)
        for index in selected:
            levels[index] = min(target, len(nodes[index].costs))
        free = catalog.chips_free(self.ctx.arena_won(save), levels)
        if free < 0:
            CTkMessageBox.showerror(
                "Not Enough OST Chips",
                f"These levels need {-free} more OST chips than the save has earned.",
                parent=self.parent,
            )
            return
        saved = save.player.os_levels()
        for index in selected:
            self.staged.stage(index, levels[index], saved[index])
        self.refresh()
        self.ctx.refresh_chips(self)

    def _details(self):
        save = self.ctx.get_save()
        if save is None:
            return []
        saved = save.player.os_levels()
        nodes = catalog.tuning()
        return [
            (nodes[i].label, str(saved[i]), str(level))
            for i, level in sorted(self.staged.rows.items())
        ]

    def _discard(self) -> None:
        self.staged.rows.clear()
        self.refresh()
        self.ctx.refresh_chips(self)

    def _prepare(self):
        save = self.ctx.get_save()
        if save is None:
            raise StageError("No save loaded.")
        levels = self._levels(save)
        free = catalog.chips_free(self.ctx.arena_won(save), levels)
        if free < 0:
            raise StageError(f"The levels need {-free} more OST chips than earned.")
        rows = dict(self.staged.rows)

        def commit() -> None:
            for index, level in rows.items():
                save.player.set_os_level(index, level)
            save.mark_player_changed()

        return commit


class ACDataTab(_Tab):
    def _build(self) -> None:
        outer = _page(
            self.parent,
            "Export AC data to a file or import one into a page. Imported ACs "
            "need their parts owned, which Add Missing Parts does, and an AC "
            "with an arm unit on a back slot needs Weapon Bay in OS Tuning.",
        )
        bar = ctk.CTkFrame(outer, fg_color="transparent")
        bar.pack(fill="x", padx=10, pady=(0, 6))
        self.page = _combo(bar, [f"Page {n}" for n in D.AC_DATA_ENTRIES], width=100)
        self.page.configure(command=lambda _v: self.refresh())
        self.page.pack(side="left")
        for text, cmd in (
            ("Export...", self._export),
            ("Import...", self._import),
            ("Add Missing Parts", self._add_missing),
            ("Delete", self._delete),
        ):
            ds.button(bar, text, cmd, primary=text == "Import...", width=120).pack(
                side="left", padx=(8, 0)
            )
        self.tree = _tree(
            outer,
            [
                ("slot", "Slot", 50),
                ("name", "Data Name", 240),
                ("ac", "AC Name", 200),
                ("note", "Garage", 260),
            ],
        )

    def _page(self) -> int:
        return int(self.page.get().split()[1])

    @staticmethod
    def _bay_locked(save: AC6Save, record: D.DesignRecord) -> bool:
        return catalog.uses_weapon_bay(
            record.assemble()
        ) and not catalog.weapon_bay_unlocked(save.player.os_levels())

    def refresh(self) -> None:
        self.tree.delete(*self.tree.get_children())
        save = self.ctx.get_save()
        if save is None:
            return
        for i, record in enumerate(save.ac_data(self._page()).records):
            note = _BAY_NOTE if self._bay_locked(save, record) else ""
            self.tree.insert(
                "",
                "end",
                iid=str(i),
                values=(i + 1, record.data_name, record.ac_name, note),
            )

    def _selected(self) -> list[int]:
        return sorted(int(i) for i in self.tree.selection())

    def _export(self) -> None:
        save = self.ctx.get_save()
        rows = self._selected()
        if save is None or len(rows) != 1:
            CTkMessageBox.showwarning(
                "Select One AC", "Select one AC to export.", parent=self.parent
            )
            return
        record = save.ac_data(self._page()).records[rows[0]]
        path = pick_file(
            "Export AC Data",
            filetypes=_AC_FILES,
            save=True,
            defaultextension=".ac6design",
            initialfile=f"{record.ac_name or record.data_name}.ac6design",
        )
        if path:
            Path(path).write_bytes(D.export_design(record))
            self.ctx.show_toast(f"Exported {record.ac_name}", duration=2500)

    def _import(self) -> None:
        path = pick_file("Import AC Data", filetypes=_AC_FILES)
        if not path:
            return
        try:
            record = D.import_design(Path(path).read_bytes())
        except (ContainerError, OSError) as exc:
            CTkMessageBox.showerror("Import Failed", str(exc), parent=self.parent)
            return
        save = self.ctx.loaded(self.parent)
        if save is None:
            return
        page = self._page()
        if not save.ac_data(page).has_room(record.raw):
            CTkMessageBox.showerror(
                "AC Data Page Full",
                f"Page {page} has no room for this AC. Delete an entry first.",
                parent=self.parent,
            )
            return
        locked = self._bay_locked(save, record)
        if not self.ctx.apply(
            self.parent,
            "ac6_import_ac",
            f"Imported {record.ac_name}",
            lambda s: s.ac_data(page).add(record, page),
        ):
            return
        if locked:
            CTkMessageBox.showinfo(
                "Weapon Bay Locked",
                f"{record.ac_name} carries an arm unit on a back slot. The garage "
                "loads it once Weapon Bay is unlocked in OS Tuning.",
                parent=self.parent,
            )

    def _add_missing(self) -> None:
        save = self.ctx.get_save()
        rows = self._selected()
        if save is None or not rows:
            CTkMessageBox.showwarning(
                "No AC Selected", "Select one or more ACs.", parent=self.parent
            )
            return
        records = save.ac_data(self._page()).records
        owned = {r.item_id for r in save.player.inventory()}
        missing = []
        for i in rows:
            for item_id in records[i].assemble():
                if item_id in catalog.parts() and item_id not in owned:
                    missing.append(item_id)
                    owned.add(item_id)
        if not missing:
            self.ctx.show_toast("All parts are owned", duration=2500)
            return

        def change(s: AC6Save) -> None:
            for item_id in missing:
                s.player.add_item(item_id)

        self.ctx.apply(
            self.parent, "ac6_add_items", f"Added {len(missing)} parts", change
        )

    def _delete(self) -> None:
        rows = self._selected()
        if not rows:
            return
        if not CTkMessageBox.askyesno(
            "Delete AC Data",
            f"Delete {len(rows)} AC data entries? A backup is made first.",
            parent=self.parent,
        ):
            return
        page_no = self._page()

        def change(s: AC6Save) -> None:
            page = s.ac_data(page_no)
            for i in reversed(rows):
                page.remove(i)

        self.ctx.apply(
            self.parent, "ac6_delete_ac", f"Deleted {len(rows)} entries", change
        )


class EmblemsTab(_Tab):
    _PREVIEW = 256

    def _build(self) -> None:
        outer = _page(
            self.parent,
            "User emblems by page. Export one to a file, import an emblem file, "
            "or turn a picture into an emblem.",
        )
        bar = ctk.CTkFrame(outer, fg_color="transparent")
        bar.pack(fill="x", padx=10, pady=(0, 6))
        self.page = _combo(bar, [f"Page {n}" for n in _EMBLEM_PAGES], width=100)
        self.page.configure(command=lambda _v: self.refresh())
        self.page.pack(side="left", padx=(0, 8))
        for text, cmd, primary in (
            ("Export...", self._export, False),
            ("Import...", self._import, True),
            ("Import Picture...", self._import_picture, True),
            ("Delete", self._delete, False),
        ):
            ds.button(bar, text, cmd, primary=primary, width=130).pack(
                side="left", padx=(0, 8)
            )
        body = ctk.CTkFrame(outer, fg_color="transparent")
        body.pack(fill="both", expand=True)
        side = ctk.CTkFrame(body, fg_color="transparent")
        side.pack(side="right", fill="y", padx=(0, 12))
        self.preview = ctk.CTkLabel(
            side,
            text="",
            width=self._PREVIEW,
            height=self._PREVIEW,
            fg_color=ds.BOX,
            corner_radius=8,
        )
        self.preview.pack(anchor="n")
        self.preview_note = tk.StringVar(value="")
        self.note_label = ctk.CTkLabel(
            side,
            textvariable=self.preview_note,
            font=ds.SMALL,
            text_color=_HINT,
            wraplength=self._PREVIEW,
            justify="left",
        )
        self.note_label.pack(anchor="w", pady=(4, 0))
        self.tree = _tree(
            body,
            [("slot", "Slot", 50), ("layers", "Layers", 80), ("shapes", "Shapes", 80)],
        )
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._show_preview())

    def _page(self) -> int:
        return int(self.page.get().split()[1])

    def _records(self) -> list[tuple[int, D.EmblemRecord]]:
        """(index in the user list, record) on the selected page."""
        save = self.ctx.get_save()
        if save is None:
            return []
        page = self._page()
        return [
            (i, r) for i, r in enumerate(save.emblems().records) if r.category == page
        ]

    def refresh(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for slot, (i, record) in enumerate(self._records(), 1):
            try:
                layers = EI.parse(record.image())
                shapes = EI.total_shapes(layers)
                over = " (too many)" if shapes > EI.MAX_SHAPES else ""
                counts = (len(layers), f"{shapes}{over}")
            except EI.EmblemImageError:
                counts = ("?", "?")
            self.tree.insert("", "end", iid=str(i), values=(slot, *counts))
        self._show_preview()

    def _set_preview(self, picture, note: str, warn: bool = False) -> None:
        if picture is None:
            self.preview.configure(image=None)
            self._image = None
        else:
            self._image = ctk.CTkImage(
                light_image=picture, dark_image=picture, size=picture.size
            )
            self.preview.configure(image=self._image)
        self.preview_note.set(note)
        self.note_label.configure(text_color=ds.WARNING if warn else _HINT)

    def _show_preview(self) -> None:
        rows = self._selected()
        save = self.ctx.get_save()
        if save is None or len(rows) != 1:
            self._set_preview(None, "")
            return
        record = save.emblems().records[rows[0]]
        try:
            picture = EI.render(EI.parse(record.image()), self._PREVIEW)
        except EI.EmblemImageError as exc:
            self._set_preview(None, f"Cannot show this emblem: {exc}")
            return
        if EI.total_shapes(EI.parse(record.image())) > EI.MAX_SHAPES:
            note = (
                f"Over {EI.MAX_SHAPES} shapes: the game cannot load this save "
                "until the emblem is deleted."
            )
            self._set_preview(picture, note, warn=True)
            return
        note = "" if EI.pieces_available() else "Shape textures are missing."
        self._set_preview(picture, note)

    def _selected(self) -> list[int]:
        return sorted(int(i) for i in self.tree.selection())

    def _export(self) -> None:
        save = self.ctx.get_save()
        rows = self._selected()
        if save is None or len(rows) != 1:
            CTkMessageBox.showwarning(
                "Select One Emblem", "Select one emblem to export.", parent=self.parent
            )
            return
        record = save.emblems().records[rows[0]]
        path = pick_file(
            "Export Emblem",
            filetypes=_EMBLEM_FILES,
            save=True,
            defaultextension=".ac6emblem",
            initialfile=f"emblem_page{self._page()}.ac6emblem",
        )
        if path:
            Path(path).write_bytes(D.export_emblem(record))
            self.ctx.show_toast("Emblem exported", duration=2500)

    def _add(self, record: D.EmblemRecord, op: str, message: str) -> None:
        save = self.ctx.loaded(self.parent)
        if save is None:
            return
        shapes = EI.total_shapes(EI.parse(record.image()))
        if shapes > EI.MAX_SHAPES:
            CTkMessageBox.showerror(
                "Too Many Shapes",
                f"This emblem has {shapes} shapes. The game cannot load a save "
                f"with an emblem over {EI.MAX_SHAPES} shapes.",
                parent=self.parent,
            )
            return
        if not save.emblems().has_room(record.raw):
            CTkMessageBox.showerror(
                "No Room for Emblem",
                "The save has no room for this emblem. Delete an emblem first.",
                parent=self.parent,
            )
            return
        self.ctx.apply(self.parent, op, message, lambda s: s.emblems().add(record))

    def _import(self) -> None:
        path = pick_file("Import Emblem", filetypes=_EMBLEM_FILES)
        if not path:
            return
        try:
            record = D.import_emblem(Path(path).read_bytes())
            EI.parse(record.image())
        except (ContainerError, EI.EmblemImageError, OSError) as exc:
            CTkMessageBox.showerror("Import Failed", str(exc), parent=self.parent)
            return
        page = self._page()
        self._add(
            record.with_category(page),
            "ac6_import_emblem",
            f"Emblem imported to page {page}",
        )

    def _import_picture(self) -> None:
        path = pick_file("Import Picture", filetypes=_PICTURE_FILES)
        if not path:
            return
        try:
            from PIL import Image

            with Image.open(path) as img:
                picture = img.convert("RGBA")
        except OSError as exc:
            CTkMessageBox.showerror(
                "Picture Not Read",
                f"The picture could not be read:\n{exc}",
                parent=self.parent,
            )
            return
        layers = _PictureDialog(self.parent, picture).show()
        if layers is None:
            return
        page = self._page()
        record = D.EmblemRecord.new(EI.build(layers), page)
        self._add(record, "ac6_import_picture", f"Picture added to page {page}")

    def _delete(self) -> None:
        rows = self._selected()
        if not rows:
            return
        if not CTkMessageBox.askyesno(
            "Delete Emblems",
            f"Delete {len(rows)} emblems? A backup is made first.",
            parent=self.parent,
        ):
            return

        def change(s: AC6Save) -> None:
            emblems = s.emblems()
            for i in reversed(rows):
                emblems.remove(i)

        self.ctx.apply(
            self.parent, "ac6_delete_emblem", f"Deleted {len(rows)} emblems", change
        )


class _PictureDialog:
    """Shape count and background choice next to the picture and a preview
    of the converted emblem. The conversion runs in a worker thread; a newer
    one replaces an older."""

    _SIDE = 256

    def __init__(self, parent, picture) -> None:
        self.picture = picture
        self.result: list[EI.Node] | None = None
        self._best: EI.Conversion | None = None
        self._colour: tuple[int, int, int] | None = None
        self._run = 0
        self._tries = 0
        self._state = None
        self.dialog = ds.create(parent, "Import Picture")
        main = ctk.CTkFrame(self.dialog, fg_color="transparent")
        main.pack(fill="both", expand=True, padx=20, pady=16)
        ds.header(main, "Import Picture", font=ds.TITLE_LARGE)
        ctk.CTkLabel(
            main,
            text=f"The picture is rebuilt from up to {EI.MAX_SHAPES} shapes, the "
            "most an emblem can hold.\nClick the picture to pick the colour to "
            "remove.",
            font=ds.SMALL,
            text_color=ds.MUTED,
            anchor="w",
            justify="left",
        ).pack(fill="x", pady=(2, 10))
        row = ctk.CTkFrame(main, fg_color="transparent")
        row.pack(fill="x")
        ctk.CTkLabel(row, text="Shapes").pack(side="left", padx=(0, 6))
        self.count = _combo(row, [str(n) for n in _SHAPE_CHOICES], width=80)
        self.count.set(str(EI.MAX_SHAPES))
        self.count.configure(command=lambda _v: self._convert())
        self.count.pack(side="left")
        ctk.CTkLabel(row, text="Background").pack(side="left", padx=(16, 6))
        self.background = _combo(row, list(_BACKGROUNDS), width=170)
        self.background.set("Automatic")
        self.background.configure(command=self._background_chosen)
        self.background.pack(side="left")
        self.swatch = ctk.CTkLabel(row, text="", width=24, height=24, corner_radius=4)
        self.swatch.pack(side="left", padx=(8, 0))
        row = ctk.CTkFrame(main, fg_color="transparent")
        row.pack(fill="x", pady=(8, 0))
        ctk.CTkLabel(row, text="Background tolerance").pack(side="left", padx=(0, 6))
        self.tolerance = ctk.CTkSlider(row, from_=0, to=120, width=200)
        self.tolerance.set(EI.TOLERANCE)
        self.tolerance.bind("<ButtonRelease-1>", lambda _e: self._tolerance_set())
        self.tolerance.pack(side="left")
        row = ctk.CTkFrame(main, fg_color="transparent")
        row.pack(pady=10)
        side = self._SIDE
        thumb = picture.copy()
        thumb.thumbnail((side, side))
        self._thumb = thumb
        self._source_image = ctk.CTkImage(
            light_image=thumb, dark_image=thumb, size=thumb.size
        )
        self.source = ctk.CTkLabel(
            row,
            text="",
            image=self._source_image,
            width=side,
            height=side,
            fg_color=ds.BOX,
            corner_radius=0,
            cursor="crosshair",
        )
        self.source.pack(side="left", padx=(0, 10))
        self.source.bind("<Button-1>", self._pick)
        self.preview = ctk.CTkLabel(
            row, text="", width=side, height=side, fg_color=ds.BOX, corner_radius=0
        )
        self.preview.pack(side="left")
        self.bar = ctk.CTkProgressBar(main, height=8)
        self.bar.set(0)
        self.bar.pack(fill="x", pady=(0, 4))
        self.note = tk.StringVar(value="")
        ctk.CTkLabel(main, textvariable=self.note, font=ds.SMALL).pack(anchor="w")
        _, (self.again_button, _, self.add_button) = ds.button_row(
            main,
            [
                {"text": "Try Again", "command": self._again, "primary": False},
                {"text": "Cancel", "command": self._close, "primary": False},
                {"text": "Add Emblem", "command": self._accept},
            ],
        )
        self.dialog.protocol("WM_DELETE_WINDOW", self._close)
        self._convert()
        ds.finish(self.dialog, parent)

    def _background_chosen(self, _value) -> None:
        if _BACKGROUNDS[self.background.get()] in (EI.AUTO, EI.KEEP):
            self._set_colour(None)
        self._convert()

    def _set_colour(self, colour) -> None:
        self._colour = colour
        self.swatch.configure(
            fg_color="transparent" if colour is None else "#" + bytes(colour).hex()
        )

    def _tolerance_set(self) -> None:
        if _BACKGROUNDS[self.background.get()] != EI.KEEP:
            self._convert()

    def _pick(self, event) -> None:
        # The event comes from the label's inner widget, the picture is centred
        widget, thumb = event.widget, self._thumb
        scale = widget.winfo_width() / self._SIDE
        x = int(((event.x - widget.winfo_width() / 2) / scale) + thumb.width / 2)
        y = int(((event.y - widget.winfo_height() / 2) / scale) + thumb.height / 2)
        if not (0 <= x < thumb.width and 0 <= y < thumb.height):
            return
        pixel = thumb.getpixel((x, y))
        if pixel[3] < 128:
            return
        self._set_colour(pixel[:3])
        if _BACKGROUNDS[self.background.get()] in (EI.AUTO, EI.KEEP):
            self.background.set("Remove everywhere")
        self._convert()

    def _again(self) -> None:
        self._convert(self._best)

    def _convert(self, best: EI.Conversion | None = None) -> None:
        import threading

        self._run += 1
        run = self._run
        self._tries = self._tries + 1 if best else 0
        seed = self._tries + 1 if best else 0
        options = {
            "shapes": int(self.count.get()),
            "background": _BACKGROUNDS[self.background.get()],
            "colour": self._colour,
            "tolerance": round(self.tolerance.get()),
            "cancelled": lambda: run != self._run,
        }
        # Written by the worker, read by _poll: share done, newest version with
        # its preview, error text, finished
        state = self._state = {"share": 0.0, "found": None, "error": "", "done": False}
        if best is None:
            self._best = None
            self.add_button.configure(state="disabled")
        self.again_button.configure(state="disabled")

        def work() -> None:
            try:
                for found in EI.versions(
                    self.picture,
                    best,
                    seed,
                    lambda share: state.update(share=share),
                    **options,
                ):
                    state["found"] = found, EI.render(found.layers, self._SIDE)
            except EI.EmblemImageError as exc:
                state["error"] = str(exc)
            state["done"] = True

        threading.Thread(target=work, daemon=True).start()
        self._poll(run, retry=best is not None)

    def _poll(self, run: int, retry: bool) -> None:
        from PIL import Image

        if run != self._run or not self.dialog.winfo_exists():
            return
        state = self._state
        done, found = state["done"], state["found"]
        if found is not None and found[0] is not self._best:
            self._show(*found)
        self.bar.set(1 if done else state["share"])
        if not done:
            share = f"{state['share']:.0%}"
            self.note.set(
                f"{self._best.shapes} shapes, looking for a closer version... {share}"
                if self._best
                else f"Converting... {share}"
            )
            self.dialog.after(100, self._poll, run, retry)
            return
        if state["error"]:
            self.bar.set(0)
            blank = Image.new("RGBA", (1, 1))
            self._image = ctk.CTkImage(light_image=blank, dark_image=blank, size=(1, 1))
            self.preview.configure(image=self._image)
            self.note.set(state["error"])
            return
        self.again_button.configure(state="normal")
        text = f"{self._best.shapes} shapes"
        if retry and found is None:
            text += ", the new version was not closer and is not used"
        self.note.set(text)

    def _show(self, found: EI.Conversion, image) -> None:
        self._best = found
        side = self._SIDE
        self._image = ctk.CTkImage(
            light_image=image, dark_image=image, size=(side, side)
        )
        self.preview.configure(image=self._image)
        self.add_button.configure(state="normal")

    def _close(self) -> None:
        self._run += 1
        self.dialog.destroy()

    def _accept(self) -> None:
        if self._best is None:
            return
        self.result = self._best.layers
        self._close()

    def show(self) -> list[EI.Node] | None:
        self.dialog.wait_window()
        return self.result


class ArenaTab(_Tab):
    SHOWS_CHIPS = True
    _WON = "Won"
    _NOT_WON = "Not won"
    _LOCKED = "Not unlocked"

    def _build(self) -> None:
        outer = _page(
            self.parent,
            "Arena fights and the OST chips the first win of each gives. A won "
            "fight counts its chips and its part unlocks, and newly won fights "
            "can pay the game's first-win COAM. Only unlocked fights can be "
            "marked won, and NIGHTFALL only after every other fight. Unlock "
            "opens the fight's rank without its announcement; the first rank "
            "opens OS tuning with it.",
        )
        bar = ctk.CTkFrame(outer, fg_color="transparent")
        bar.pack(fill="x", padx=10, pady=(0, 6))
        ds.button(bar, "Mark Won", lambda: self._set_selected(True), width=120).pack(
            side="left"
        )
        ds.button(
            bar, "Mark Not Won", lambda: self._set_selected(False), width=120
        ).pack(side="left", padx=8)
        ds.button(bar, "Mark All Won", self._set_all, primary=False, width=120).pack(
            side="left"
        )
        ds.button(bar, "Unlock", self._unlock_selected, primary=False, width=100).pack(
            side="left", padx=8
        )
        self.pay = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            bar, text="Pay first-win COAM", variable=self.pay, command=self.refresh
        ).pack(side="left", padx=16)
        self.chips = tk.StringVar(value="")
        ctk.CTkLabel(bar, textvariable=self.chips, font=ds.BOLD).pack(
            side="left", padx=8
        )
        self.tree = _tree(
            outer,
            [
                ("id", "ID", 60),
                ("name", "Opponent", 320),
                ("chips", "Chips", 70),
                ("cash", "First Win", 100),
                ("won", "Won", 90),
            ],
        )
        # Arena id -> 1 won, 0 not won
        self.staged = _StagedRows()
        # Unlock flag -> 1
        self.unlocks = _StagedRows()
        self.ctx.staged["arena"] = self._won
        self._register(
            PendingPage(
                "Arena",
                lambda: len(self.staged.rows) + len(self._unlocked_fights()),
                self._prepare,
                self._discard,
                details=self._details,
                claims=lambda: set(self.unlocks.rows),
                drop_claims=self._drop_claims,
            ),
        )

    def _saved(self, save: AC6Save) -> dict[int, int]:
        won = set(save.arena_cleared())
        return {aid: int(aid in won) for aid in catalog.arena()}

    @staticmethod
    def _saved_flags(save: AC6Save) -> dict[int, int]:
        return {
            flag: int(save.get_flag(flag))
            for aid in catalog.arena()
            for flag in catalog.arena_unlock_flags(aid)
        }

    def _unlocked_fights(self) -> list[int]:
        """Fights whose unlock flag is staged."""
        arena = catalog.arena()
        return [a for a in sorted(arena) if arena[a].get("flag") in self.unlocks.rows]

    def _won(self, save: AC6Save) -> list[int]:
        """Won fights with the staged rows applied."""
        state = self._saved(save) | self.staged.rows
        return sorted(aid for aid, won in state.items() if won)

    def refresh(self) -> None:
        self.tree.delete(*self.tree.get_children())
        save = self.ctx.get_save()
        self.staged.sync(save, self._saved(save) if save else {})
        self.unlocks.sync(save, self._saved_flags(save) if save else {})
        if save is None:
            self.chips.set("")
            return
        won = set(self._won(save))
        self._show_chips(save)
        unlocked = set(self._unlocked_fights())
        for aid, info in sorted(catalog.arena().items()):
            mark = " *" if aid in self.staged.rows or aid in unlocked else ""
            self.tree.insert(
                "",
                "end",
                iid=str(aid),
                values=(
                    aid,
                    info["name"],
                    info.get("chips", 0),
                    f"{info.get('first_cash', 0):,}",
                    self._state(save, aid, aid in won) + mark,
                ),
            )

    def _state(self, save: AC6Save, arena_id: int, won: bool) -> str:
        if won:
            return self._WON
        return self._NOT_WON if self._available(save, arena_id) else self._LOCKED

    def _show_chips(self, save: AC6Save) -> None:
        won = self._won(save)
        free = catalog.chips_free(won, self.ctx.os_levels(save))
        text = f"OST chips: {free} free of {catalog.chips_earned(won)} earned"
        if cash := self._first_cash(save):
            text += f"    COAM: +{cash:,}"
        self.chips.set(text)

    def _first_cash(self, save: AC6Save) -> int:
        """First-win COAM of the fights the staged rows newly win."""
        if not self.pay.get():
            return 0
        saved = set(save.arena_cleared())
        arena = catalog.arena()
        return sum(
            arena[aid].get("first_cash", 0)
            for aid in self._won(save)
            if aid not in saved
        )

    def _available(self, save: AC6Save, arena_id: int) -> bool:
        """The fight's unlock flag is set or staged, so the game offers it."""
        flag = catalog.arena()[arena_id].get("flag")
        return flag is None or flag in self.unlocks.rows or save.get_flag(flag)

    def _unlock_selected(self) -> None:
        selected = [int(i) for i in self.tree.selection()]
        if not selected:
            CTkMessageBox.showwarning(
                "No Fight Selected", "Select one or more fights.", parent=self.parent
            )
            return
        save = self.ctx.loaded(self.parent)
        if save is None:
            return
        arena = catalog.arena()
        saved = self._saved_flags(save)
        skipped = []
        for aid in selected:
            flag = arena[aid].get("flag")
            if self._available(save, aid):
                continue
            if flag in catalog.ARENA_UNLOCK_RESET:
                skipped.append(
                    f"{arena[aid]['name']} opens with the story and cannot be "
                    "unlocked here"
                )
                continue
            flags = catalog.arena_unlock_flags(aid)
            for f in flags:
                self.unlocks.stage(f, 1, saved[f])
            claim("Arena", set(flags))
        self.refresh()
        if skipped:
            CTkMessageBox.showinfo(
                "Fights Not Unlocked", "\n".join(skipped), parent=self.parent
            )

    def _stage(self, arena_ids: list[int], won: bool) -> None:
        save = self.ctx.loaded(self.parent)
        if save is None:
            return
        saved = self._saved(save)
        before = dict(self.staged.rows)
        names = catalog.arena()
        skipped = []
        if won:
            for aid in sorted(arena_ids, key=lambda a: a == catalog.FINAL_ARENA):
                if not self._available(save, aid):
                    skipped.append(f"{names[aid]['name']} is not unlocked in this save")
                elif not catalog.arena_prerequisites(aid) <= set(self._won(save)):
                    skipped.append(
                        f"{names[aid]['name']} needs every other fight won first"
                    )
                else:
                    self.staged.stage(aid, 1, saved[aid])
        else:
            for aid in arena_ids:
                self.staged.stage(aid, 0, saved[aid])
            # A lost prerequisite takes the final fight with it
            won_now = set(self._won(save))
            for aid in won_now:
                if not catalog.arena_prerequisites(aid) <= won_now:
                    self.staged.stage(aid, 0, saved[aid])
        free = catalog.chips_free(self._won(save), self.ctx.os_levels(save))
        if free < 0:
            self.staged.rows = before
            CTkMessageBox.showerror(
                "Not Enough OST Chips",
                f"The OS tuning levels need {-free} more OST chips than these "
                "wins give. Lower the levels in OS Tuning first.",
                parent=self.parent,
            )
            return
        self.refresh()
        self.ctx.refresh_chips(self)
        if skipped:
            CTkMessageBox.showinfo(
                "Fights Not Marked", "\n".join(skipped), parent=self.parent
            )

    def _set_selected(self, won: bool) -> None:
        selected = [int(i) for i in self.tree.selection()]
        if not selected:
            CTkMessageBox.showwarning(
                "No Fight Selected", "Select one or more fights.", parent=self.parent
            )
            return
        self._stage(selected, won)

    def _set_all(self) -> None:
        save = self.ctx.loaded(self.parent)
        if save is None:
            return
        won = set(save.arena_cleared())
        self._stage(
            [a for a in catalog.arena() if a not in won and self._available(save, a)],
            True,
        )

    def _details(self):
        save = self.ctx.get_save()
        if save is None:
            return []
        saved = self._saved(save)
        arena = catalog.arena()

        def label(won: int) -> str:
            return self._WON if won else self._NOT_WON

        rows = [
            (f"{arena[aid]['name']} ({aid})", self._LOCKED, "Unlocked")
            for aid in self._unlocked_fights()
        ]
        rows += [
            (f"{arena[aid]['name']} ({aid})", label(saved[aid]), label(won))
            for aid, won in sorted(self.staged.rows.items())
        ]
        if cash := self._first_cash(save):
            rows.append(("First-win COAM", "", f"+{cash:,}"))
        return rows

    def _drop_claims(self, keys: set) -> None:
        for flag in keys:
            self.unlocks.rows.pop(flag, None)
        self.refresh_if_built()

    def _discard(self) -> None:
        self.staged.rows.clear()
        self.unlocks.rows.clear()
        self.refresh()
        self.ctx.refresh_chips(self)

    def _prepare(self):
        save = self.ctx.get_save()
        if save is None:
            raise StageError("No save loaded.")
        won = self._won(save)
        free = catalog.chips_free(won, self.ctx.os_levels(save))
        if free < 0:
            raise StageError(
                f"The OS tuning levels need {-free} more OST chips than the "
                "won fights give."
            )

        cash = self._first_cash(save)
        flags = sorted(self.unlocks.rows)
        offered = self._unlocked_fights()

        def commit() -> None:
            for flag in flags:
                save.set_flag(flag, True)
            save.offer_arena(offered)
            save.set_arena_cleared(won)
            if cash:
                # Added after Stats, so it applies to a staged COAM value too
                save.player.coam = min(save.player.coam + cash, _COAM_MAX)
                save.mark_player_changed()

        return commit


# Label prefix in the flag data -> category shown, and the name for an id
_FLAG_KINDS = {
    "shop": ("Shop stock", "{}"),
    "pickup": ("Pickups", "{}"),
    "arena unlock": ("Arena", "{}"),
    "menu unlock": ("Menus", "Menu command {}"),
    "decal unlock": ("Decals", "Decal {}"),
    "trophy unlock": ("Trophies", "Trophy {}"),
}
_OTHER_FLAGS = "Other set flags"
_UNNAMED = (_OTHER_FLAGS, "No name in the game data", "")
_ALL_FLAGS = "All categories"
_FLAG_PAGE = "Event flags"
_RANGE_PAGE = "Flag range"


def _flag_infos() -> dict[int, tuple[str, str, str]]:
    """Flag id -> (category, shown name, all names) for the flags the game
    data names."""
    infos = {}
    for flag, labels in catalog.flag_labels().items():
        category = None
        names = []
        for text in labels:
            kind, _, ref = text.partition(": ")
            cat, fmt = _FLAG_KINDS.get(kind, (kind.capitalize(), "{}"))
            if kind == "pickup" and ref.isdigit():
                # Item lot of an item without a name text
                continue
            category = category or cat
            names.append(fmt.format(ref))
        if not names:
            continue
        name = ", ".join(names[:3])
        if len(names) > 3:
            name += f" and {len(names) - 3} more"
        infos[flag] = (category, name, ", ".join(names))
    return infos


def _flag_state(on: bool) -> str:
    return "On" if on else "Off"


def _flags_of(ctx: AC6Context) -> AC6Save:
    save = ctx.get_save()
    if save is None:
        raise StageError("No save loaded.")
    return save


class FlagsTab(_Tab):
    def _build(self) -> None:
        self.infos = _flag_infos()
        # Flag id -> staged state, only for flags that differ from the save
        self.staged: dict[int, bool] = {}
        self._save: AC6Save | None = None
        self._checked: int | None = None
        outer = _page(
            self.parent,
            "Flags the game data names, plus set flags it does not name (story, "
            "garage talk and other script flags) and any flag by id. Set and Clear change one flag alone: a pickup flag without "
            "its item hides the map pickup, a shop flag stocks the shop.",
        )
        bar = ctk.CTkFrame(outer, fg_color="transparent")
        bar.pack(fill="x", padx=10, pady=(0, 6))
        ctk.CTkLabel(bar, text="Category:").pack(side="left", padx=(0, 6))
        cats = list(dict.fromkeys(info[0] for info in self.infos.values()))
        self.category = _combo(bar, [_ALL_FLAGS, *cats, _OTHER_FLAGS], width=170)
        self.category.configure(command=lambda _v: self.refresh())
        self.category.pack(side="left")
        ctk.CTkLabel(bar, text="Search:").pack(side="left", padx=(12, 6))
        self.search = tk.StringVar()
        self.search.trace_add("write", lambda *_: self.refresh())
        ctk.CTkEntry(bar, textvariable=self.search, width=220).pack(side="left")
        self.count = tk.StringVar(value="")
        ctk.CTkLabel(bar, textvariable=self.count, text_color=_HINT).pack(side="right")

        # Packed before the list so a short window shrinks the list
        id_row = ctk.CTkFrame(outer, fg_color="transparent")
        id_row.pack(side="bottom", fill="x", padx=10, pady=(0, 10))
        ctk.CTkLabel(id_row, text="Flag id:").pack(side="left", padx=(0, 4))
        self.flag_id = tk.StringVar()
        self.flag_id.trace_add("write", lambda *_: self._id_typed())
        entry = ctk.CTkEntry(id_row, textvariable=self.flag_id, width=130)
        entry.pack(side="left")
        entry.bind("<Return>", lambda _e: self._check_id())
        ds.button(id_row, "Check", self._check_id, width=80).pack(
            side="left", padx=(6, 0)
        )
        self.id_state = tk.StringVar(value="")
        ctk.CTkLabel(id_row, textvariable=self.id_state, anchor="w").pack(
            side="left", fill="x", expand=True, padx=8
        )
        self.id_clear = ds.button(
            id_row, "Clear", lambda: self._set_id(False), primary=False, width=80
        )
        self.id_clear.pack(side="right")
        self.id_set = ds.button(id_row, "Set", lambda: self._set_id(True), width=80)
        self.id_set.pack(side="right", padx=6)

        buttons = ctk.CTkFrame(outer, fg_color="transparent")
        buttons.pack(side="bottom", fill="x", padx=10, pady=(0, 6))
        ds.button(
            buttons, "Set Selected", lambda: self._set_selected(True), width=120
        ).pack(side="left")
        ds.button(
            buttons,
            "Clear Selected",
            lambda: self._set_selected(False),
            primary=False,
            width=120,
        ).pack(side="left", padx=8)

        self.tree = _tree(
            outer,
            [
                ("flag", "Flag", 90),
                ("name", "Name", 420),
                ("category", "Category", 130),
                ("state", "State", 80),
            ],
        )
        self.tree.bind("<Double-1>", self._toggle_row)
        self._register(
            PendingPage(
                _FLAG_PAGE,
                lambda: len(self.staged),
                self._prepare,
                self._discard,
                details=self._details,
                claims=lambda: set(self.staged),
                drop_claims=self._drop_claims,
            )
        )

    def _sync(self, save: AC6Save | None) -> None:
        """Drop staged flags for another save and those the save holds."""
        if save is not self._save:
            self.staged.clear()
            self._save = save
        if save is not None:
            for flag, on in list(self.staged.items()):
                if save.get_flag(flag) == on:
                    del self.staged[flag]

    def _shown(self, save: AC6Save, flag: int) -> bool:
        on = self.staged.get(flag)
        return save.get_flag(flag) if on is None else on

    def _row_state(self, save: AC6Save, flag: int) -> str:
        text = _flag_state(self._shown(save, flag))
        return f"{text} *" if flag in self.staged else text

    def refresh(self) -> None:
        self.tree.delete(*self.tree.get_children())
        save = self.ctx.get_save()
        self._sync(save)
        if save is None:
            self.count.set("")
            self._update_id()
            return
        limit = save.flag_count()
        rows = {f: info for f, info in self.infos.items() if f < limit}
        choice = self.category.get()
        if choice in (_ALL_FLAGS, _OTHER_FLAGS):
            data = save._find("Event").data
            for i, byte in enumerate(data):
                for bit in range(8) if byte else ():
                    flag = i * 8 + bit
                    if byte >> (7 - bit) & 1 and flag not in rows:
                        rows[flag] = _UNNAMED
            for flag in self.staged:
                rows.setdefault(flag, _UNNAMED)
        query = self.search.get().strip().lower()
        shown = 0
        for flag, (cat, name, full) in sorted(rows.items()):
            if choice != _ALL_FLAGS and cat != choice:
                continue
            if query and query not in full.lower() and query != str(flag):
                continue
            self.tree.insert(
                "",
                "end",
                iid=str(flag),
                values=(flag, name, cat, self._row_state(save, flag)),
            )
            shown += 1
        self.count.set(f"{shown} flags")
        self._update_id()

    def _stage(self, flags: list[int], on: bool) -> None:
        save = self.ctx.loaded(self.parent)
        if save is None:
            return
        for flag in flags:
            if save.get_flag(flag) == on:
                self.staged.pop(flag, None)
            else:
                self.staged[flag] = on
            if self.tree.exists(str(flag)):
                self.tree.set(str(flag), "state", self._row_state(save, flag))
        claim(_FLAG_PAGE, set(flags))
        self._update_id()

    def _set_selected(self, on: bool) -> None:
        selected = [int(i) for i in self.tree.selection()]
        if not selected:
            CTkMessageBox.showwarning(
                "No Flag Selected", "Select one or more flags.", parent=self.parent
            )
            return
        self._stage(selected, on)

    def _toggle_row(self, event) -> None:
        row = self.tree.identify_row(event.y)
        save = self.ctx.get_save()
        if row and save is not None:
            self._stage([int(row)], not self._shown(save, int(row)))

    def _drop_claims(self, keys: set) -> None:
        for flag in keys:
            self.staged.pop(flag, None)
        self.refresh_if_built()

    # Flag id lookup

    def _id_typed(self) -> None:
        self._checked = None
        self._update_id()

    def _check_id(self) -> None:
        try:
            self._checked = parse_whole(self.flag_id.get())
        except ValueError:
            self._checked = None
            if self.flag_id.get().strip():
                self.id_state.set("Not a flag id")
                return
        self._update_id()

    def _update_id(self) -> None:
        """State and name of the checked flag; Set and Clear act on it."""
        save = self.ctx.get_save()
        flag = self._checked
        stored = save is not None and flag is not None and flag < save.flag_count()
        if flag is None or save is None:
            text = ""
        elif not stored:
            text = "Not stored in the save"
        else:
            text = _flag_state(self._shown(save, flag))
            if flag in self.staged:
                text += " (unapplied)"
            if flag in self.infos:
                text += f" - {self.infos[flag][1]}"
        self.id_state.set(text)
        on = stored and self._shown(save, flag)
        self.id_set.configure(state="normal" if stored and not on else "disabled")
        self.id_clear.configure(state="normal" if on else "disabled")

    def _set_id(self, on: bool) -> None:
        if self._checked is not None:
            self._stage([self._checked], on)

    # Apply All

    def _details(self):
        rows = []
        for flag, on in sorted(self.staged.items()):
            name = self.infos.get(flag, ("", "", ""))[1]
            label = f"{name} ({flag})" if name else f"Flag {flag}"
            rows.append((label, _flag_state(not on), _flag_state(on)))
        return rows

    def _discard(self) -> None:
        self.staged.clear()
        self.refresh_if_built()

    def _prepare(self):
        save = _flags_of(self.ctx)
        staged = dict(self.staged)

        def commit() -> None:
            for flag, on in staged.items():
                save.set_flag(flag, on)

        return commit


class FlagRangeTab(_Tab):
    def _build(self) -> None:
        names = {flag: info[1] for flag, info in _flag_infos().items()}
        frame = ctk.CTkFrame(self.parent, fg_color="transparent")
        frame.pack(fill="both", expand=True)
        self.range = StagedFlagRange(
            frame,
            _RANGE_PAGE,
            lambda: _flags_of(self.ctx),
            names,
            register_pending=self._register,
        )
        self.range.setup_ui()

    def refresh(self) -> None:
        self.range.load_slot(self.ctx.get_save())


# (top-level tab, ((sub-tab, page class), ...)) in the layout of the other games
LAYOUT = (
    ("Save Inspector", (("Save Inspector", InspectorTab),)),
    (
        "Character Editor",
        (
            ("Stats", StatsTab),
            ("Inventory", PartsTab),
            ("OS Tuning", TuningTab),
            ("AC Data", ACDataTab),
            ("Emblems", EmblemsTab),
        ),
    ),
    ("World State", (("Missions", MissionsTab), ("Arena", ArenaTab))),
    ("Event Flags", (("Flags", FlagsTab), ("Range", FlagRangeTab))),
)
