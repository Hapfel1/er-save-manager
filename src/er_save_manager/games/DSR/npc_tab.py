"""
DSR NPCs & Bosses tab. Pages: NPCs | Bosses | NPC States.

Bosses: the global defeat flags in dsr_named_flags.json (boss_kills). They
are per playthrough, so bosses read as alive again after starting NG+.

NPCs: data/npcs.json lists each NPC's state range and its dead and hostile
flags, taken from the game's NPC death and hostility events. Kill and revive
do what those events do: clear the range, then set the dead flag or the
first state (alive). Quest progress outside the range is left alone.

NPC States: the per-NPC quest-state flags in dsr_named_flags.json
(npc_states), toggled one at a time.

The three pages stage their changes; Apply All writes them. Staging an edit
drops every other staged edit, on any page, that writes one of its bits.
"""

from __future__ import annotations

import json
from pathlib import Path

import customtkinter as ctk

from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui import palette
from er_save_manager.ui.messagebox import CTkMessageBox
from er_save_manager.ui.pending import (
    Change,
    PendingPage,
    StageError,
    claim,
    guard_before_write,
    save_writable,
    write_failed,
)
from er_save_manager.ui.toast import notify
from er_save_manager.ui.tooltip import MULTI_SELECT_TIP, add_tooltip
from er_save_manager.ui.tree_sort import sortable
from er_save_manager.ui.utils import game_blocks_write


def _game_blocks_write(parent) -> bool:
    return game_blocks_write(
        parent, "darksoulsremastered.exe", "Dark Souls: Remastered"
    )


_DATA_DIR = Path(__file__).parent / "data"
_HINT = ("gray40", "gray60")


def _load_bosses() -> list[dict]:
    bosses = json.loads(
        (_DATA_DIR / "dsr_named_flags.json").read_text(encoding="utf-8")
    )["boss_kills"]
    return [b for b in bosses if b.get("accessible", True)]


def _load_npc_states() -> dict[str, list[dict]]:
    return json.loads((_DATA_DIR / "dsr_named_flags.json").read_text(encoding="utf-8"))[
        "npc_states"
    ]


def _load_npcs() -> list[dict]:
    return json.loads((_DATA_DIR / "npcs.json").read_text(encoding="utf-8"))


def _backup_and_save(dsr_save, save_path: Path, op: str) -> None:
    from er_save_manager.backup.manager import BackupManager

    BackupManager(save_path).create_backup(operation=op, save=None)
    dsr_save.save_to_file(save_path)


def _on_off(on: bool) -> str:
    return "On" if on else "Off"


class DSRNPCTab:
    def __init__(
        self, parent, get_dsr_save, get_save_path, show_toast, register_pending=None
    ) -> None:
        self.parent = parent
        self._get_dsr_save = get_dsr_save
        self._get_save_path = get_save_path
        self._show_toast = show_toast
        self._register_pending = register_pending
        self._current_slot = -1
        self._bosses = _load_bosses()
        self._npcs = _load_npcs()
        # flag id -> (NPC name, description) of the NPC States rows
        self._state_flags = {
            entry["id"]: (npc, entry["label"])
            for npc, entries in _load_npc_states().items()
            for entry in entries
        }
        # Staged changes, only for rows that differ from the save: NPC row ->
        # alive, boss row -> killed, NPC States flag -> on.
        self._npc_staged: dict[int, bool] = {}
        self._boss_staged: dict[int, bool] = {}
        self._flag_staged: dict[int, bool] = {}

    # --- Layout ------------------------------------------------------------ #

    def setup_ui(self) -> None:
        outer = ctk.CTkFrame(self.parent, corner_radius=12)
        outer.pack(fill="both", expand=True, pady=(0, 10))

        header = ctk.CTkFrame(outer, fg_color="transparent")
        header.pack(fill="x", padx=10, pady=(10, 6))
        ctk.CTkLabel(header, text="NPCs & Bosses", font=("Inter", 16, "bold")).pack(
            side="left"
        )
        ctk.CTkButton(
            header, text="Quest Progress", width=130, command=self._open_quests
        ).pack(side="right")

        self._tabs = ctk.CTkTabview(
            outer,
            fg_color=("gray90", "gray20"),
            segmented_button_fg_color=("gray80", "gray35"),
            segmented_button_selected_color=palette.PURPLE,
            segmented_button_unselected_color=("gray70", "gray30"),
            command=self._on_tab_change,
        )
        self._tabs.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        self._npc_tree = self._panel(
            self._tabs.add("NPCs"),
            "Kill or revive. Quest progress outside the NPC's state is kept.",
            [("name", "NPC", 260, "w")],
            (("Revive Selected", False), ("Kill Selected", True)),
            self._set_npcs,
        )
        for i, npc in enumerate(self._npcs):
            self._npc_tree.insert("", "end", iid=str(i), values=(npc["name"], "--"))

        self._boss_tree = self._panel(
            self._tabs.add("Bosses"),
            "Defeat flags are per playthrough; NG+ starts them alive again.",
            [("name", "Boss", 200, "w"), ("area", "Area", 170, "w")],
            (("Respawn Selected", False), ("Kill Selected", True)),
            self._set_bosses,
        )
        for i, boss in enumerate(self._bosses):
            self._boss_tree.insert(
                "", "end", iid=str(i), values=(boss["name"], boss.get("area", ""), "--")
            )

        self._states_parent = self._tabs.add("NPC States")
        self._states_built = False
        ctk.CTkLabel(
            self._states_parent,
            text="Load a character to view NPC state flags.",
            text_color=("gray50", "gray60"),
        ).pack(pady=40)

        if self._register_pending is None:
            return
        for name, tab, changes, prepare, discard, details, claims, drop in (
            (
                "NPCs",
                "NPCs",
                lambda: self._count(self._npc_staged),
                self._prepare_npcs,
                self._discard_npcs,
                self._npc_details,
                self._npc_claims,
                self._drop_npc_claims,
            ),
            (
                "Bosses",
                "Bosses",
                lambda: self._count(self._boss_staged),
                self._prepare_bosses,
                self._discard_bosses,
                self._boss_details,
                self._boss_claims,
                self._drop_boss_claims,
            ),
            (
                "NPC states",
                "NPC States",
                lambda: self._count(self._flag_staged),
                self._prepare_flags,
                self._discard_flags,
                self._flag_details,
                self._flag_claims,
                self._drop_flag_claims,
            ),
        ):
            self._register_pending(
                PendingPage(
                    name,
                    changes,
                    prepare,
                    discard,
                    show=lambda t=tab: self._show(t),
                    details=details,
                    claims=claims,
                    drop_claims=drop,
                )
            )

    def _show(self, tab: str) -> None:
        self._tabs.set(tab)
        self._on_tab_change()

    def _panel(self, parent, hint, columns, actions, setter):
        panel = ctk.CTkFrame(parent, fg_color="transparent")
        panel.pack(fill="both", expand=True)
        ctk.CTkLabel(
            panel,
            text=hint + " Double-click toggles; Apply All writes the changes.",
            font=("Inter", 10),
            text_color=_HINT,
            justify="left",
        ).pack(anchor="w", padx=12, pady=(8, 4))
        row = ctk.CTkFrame(panel, fg_color="transparent")
        # Packed before the list so a short window shrinks the list, not this.
        row.pack(side="bottom", fill="x", padx=12, pady=(2, 8))
        cols = [*columns, ("state", "State", 80, "center")]
        frame, tree = ds.themed_tree(
            panel,
            columns=[c[0] for c in cols],
            show="headings",
            height=8,
            selectmode="extended",
        )
        frame.pack(fill="both", expand=True, padx=12, pady=(0, 4))
        for col, text, width, anchor in cols:
            tree.heading(col, text=text)
            tree.column(col, width=width, anchor=anchor, stretch=col == "name")
        sortable(tree)
        for text, kill in actions:
            ctk.CTkButton(
                row,
                text=text,
                width=140,
                command=lambda t=tree, k=kill: self._apply(t, setter, k),
            ).pack(side="left", padx=(0, 10))
        tree.bind("<Double-1>", lambda e, t=tree: self._toggle(t, e, setter))
        add_tooltip(tree, MULTI_SELECT_TIP)
        return tree

    def _on_tab_change(self) -> None:
        char = self._char()
        if char is None or self._tabs.get() != "NPC States":
            return
        if not self._states_built:
            self._build_states_ui()
        self._refresh_states(char)

    # --- NPC States ----------------------------------------------------------- #

    def _build_states_ui(self) -> None:
        self._states_built = True
        for w in self._states_parent.winfo_children():
            w.destroy()

        ctk.CTkLabel(
            self._states_parent,
            text="Individual quest-state flags for all major NPCs. Select a row and "
            "click Toggle; Apply All writes the changes.",
            font=("Inter", 10),
            text_color=("gray40", "gray70"),
        ).pack(anchor="w", padx=12, pady=(8, 4))

        btn_row = ctk.CTkFrame(self._states_parent, fg_color="transparent")
        # Packed before the list so a short window shrinks the list, not this.
        btn_row.pack(side="bottom", fill="x", padx=12, pady=(2, 8))
        tf, self._states_tree = ds.themed_tree(
            self._states_parent,
            columns=("flag_id", "label", "state"),
            show="tree headings",
            selectmode="browse",
        )
        tf.pack(fill="both", expand=True, padx=12, pady=(0, 4))
        self._states_tree.heading("#0", text="NPC")
        self._states_tree.heading("flag_id", text="ID")
        self._states_tree.heading("label", text="Description")
        self._states_tree.heading("state", text="State")
        self._states_tree.column("#0", width=180, minwidth=120)
        self._states_tree.column("flag_id", width=80, minwidth=60, anchor="center")
        self._states_tree.column("label", width=260, minwidth=140)
        self._states_tree.column("state", width=60, minwidth=50, anchor="center")
        self._states_tree.bind("<<TreeviewSelect>>", self._on_states_select)
        sortable(self._states_tree)

        ctk.CTkButton(
            btn_row, text="Toggle Selected", command=self._toggle_state, width=140
        ).pack(side="left", padx=(0, 10))
        self._states_sel_label = ctk.CTkLabel(
            btn_row, text="", font=("Inter", 10), text_color=("gray40", "gray70")
        )
        self._states_sel_label.pack(side="left")
        self._states_iid_map: dict[str, tuple[int, dict]] = {}

    def _refresh_states(self, char) -> None:
        self._states_tree.delete(*self._states_tree.get_children())
        self._states_iid_map.clear()
        for npc_name, flags in _load_npc_states().items():
            parent_iid = self._states_tree.insert(
                "", "end", text=npc_name, values=("", "", ""), open=False
            )
            for flag_entry in flags:
                fid = flag_entry["id"]
                iid = f"f{fid}"
                self._states_tree.insert(
                    parent_iid,
                    "end",
                    iid=iid,
                    values=(fid, flag_entry["label"], self._flag_text(char, fid)),
                )
                self._states_iid_map[iid] = (fid, flag_entry)
        self._states_tree.sorter.apply()
        self._states_sel_label.configure(text="")

    def _on_states_select(self, _event=None) -> None:
        sel = self._states_tree.selection()
        if not sel or sel[0] not in self._states_iid_map:
            self._states_sel_label.configure(text="")
            return
        fid, entry = self._states_iid_map[sel[0]]
        char = self._char()
        state = self._flag_text(char, fid) if char is not None else "OFF"
        self._states_sel_label.configure(
            text=f"Flag {fid}  -  {entry['label']}  -  {state}"
        )

    def _toggle_state(self) -> None:
        sel = self._states_tree.selection()
        if not sel or sel[0] not in self._states_iid_map:
            notify(self.parent, "Select a flag row to toggle.", "warning")
            return
        char = self._char()
        if char is None:
            return
        fid, _entry = self._states_iid_map[sel[0]]
        on = not self._shown_flag(char, fid)
        if on == char.get_flag(fid):
            self._flag_staged.pop(fid, None)
        else:
            self._flag_staged[fid] = on
        self._states_tree.set(sel[0], "state", self._flag_text(char, fid))
        self._on_states_select()
        claim("NPC states", char.flag_bits((fid,)))

    def _shown_flag(self, char, fid: int) -> bool:
        on = self._flag_staged.get(fid)
        return char.get_flag(fid) if on is None else on

    def _flag_text(self, char, fid: int) -> str:
        text = "ON" if self._shown_flag(char, fid) else "OFF"
        return f"{text} *" if fid in self._flag_staged else text

    # --- Refresh ----------------------------------------------------------- #

    def refresh(self) -> None:
        self.load_slot(self._current_slot)

    def load_slot(self, slot_idx: int) -> None:
        """Show the character in slot_idx; -1 or an empty slot clears the tab."""
        save = self._get_dsr_save()
        if save is None or not (
            0 <= slot_idx < len(save.characters) and save.characters[slot_idx]
        ):
            slot_idx = -1
        same = slot_idx == self._current_slot
        self._current_slot = slot_idx
        self._drop_staged(applied_only=same)
        self._update_states()
        self._on_tab_change()

    def _char(self):
        save = self._get_dsr_save()
        if save is None or not 0 <= self._current_slot < len(save.characters):
            return None
        return save.characters[self._current_slot]

    def _boss_state(self, char, row: int) -> str:
        killed = self._boss_staged.get(row)
        if killed is None:
            return "Killed" if char.get_flag(self._bosses[row]["id"]) else "Alive"
        return ("Killed" if killed else "Alive") + " *"

    def _npc_state(self, char, row: int) -> str:
        alive = self._npc_staged.get(row)
        if alive is None:
            return char.npc_state(self._npcs[row])
        return ("Alive" if alive else "Dead") + " *"

    def _update_states(self) -> None:
        char = self._char()
        try:
            for i in range(len(self._bosses)):
                state = "--" if char is None else self._boss_state(char, i)
                self._boss_tree.set(str(i), "state", state)
            for i in range(len(self._npcs)):
                state = "--" if char is None else self._npc_state(char, i)
                self._npc_tree.set(str(i), "state", state)
        except ValueError:
            for tree in (self._boss_tree, self._npc_tree):
                for iid in tree.get_children():
                    tree.set(iid, "state", "--")

    # --- Staging ---------------------------------------------------------- #

    def _toggle(self, tree, event, setter) -> None:
        row = tree.identify_row(event.y)
        if not row:
            return
        state = tree.set(row, "state").removesuffix(" *")
        if state in ("Alive", "Killed", "Dead", "Hostile"):
            setter([int(row)], state == "Alive")

    def _apply(self, tree, setter, kill: bool) -> None:
        rows = [int(i) for i in tree.selection()]
        if not rows:
            notify(self.parent, "Select one or more entries first.", "warning")
            return
        setter(rows, kill)

    def _set_bosses(self, rows: list[int], killed: bool) -> None:
        char = self._char()
        if char is None:
            notify(self.parent, "Load a character first.", "warning")
            return
        for i in rows:
            if char.get_flag(self._bosses[i]["id"]) == killed:
                self._boss_staged.pop(i, None)
            else:
                self._boss_staged[i] = killed
        self._update_states()
        claim("Bosses", char.flag_bits(self._bosses[i]["id"] for i in rows))

    def _set_npcs(self, rows: list[int], killed: bool) -> None:
        char = self._char()
        if char is None:
            notify(self.parent, "Load a character first.", "warning")
            return
        # NPCs without a dead flag cannot be killed; they are left out so the
        # other rows still stage.
        if killed:
            skipped = [self._npcs[i]["name"] for i in rows if not self._npcs[i]["dead"]]
            rows = [i for i in rows if self._npcs[i]["dead"]]
        else:
            skipped = []
        if not rows:
            CTkMessageBox.showerror(
                "Unavailable",
                f"{', '.join(skipped)} {'has' if len(skipped) == 1 else 'have'} "
                "no death state.",
                parent=self.parent,
            )
            return
        keys = set()
        try:
            for i in rows:
                npc = self._npcs[i]
                bits = char.npc_state_bits(npc, not killed)
                # A newer kill or revive replaces staged rows of other NPCs
                # that write the same bits.
                for other in list(self._npc_staged):
                    if other != i and self._npc_bits(char, other) & bits:
                        del self._npc_staged[other]
                if char.npc_state(npc) == ("Dead" if killed else "Alive"):
                    self._npc_staged.pop(i, None)
                else:
                    self._npc_staged[i] = not killed
                keys |= bits
        except ValueError as exc:
            CTkMessageBox.showerror("Unavailable", str(exc), parent=self.parent)
            return
        self._update_states()
        self._on_tab_change()
        claim("NPCs", keys)
        if skipped:
            notify(
                self.parent,
                f"Skipped (no death state): {', '.join(skipped)}.",
                "warning",
            )

    # --- Apply All --------------------------------------------------------- #

    def _count(self, staged: dict) -> int:
        return len(staged) if self._char() is not None else 0

    def _npc_bits(self, char, row: int) -> set:
        return char.npc_state_bits(self._npcs[row], self._npc_staged[row])

    def _npc_claims(self) -> set:
        char = self._char()
        if char is None:
            return set()
        return set().union(*(self._npc_bits(char, row) for row in self._npc_staged))

    def _boss_claims(self) -> set:
        char = self._char()
        if char is None:
            return set()
        return char.flag_bits(self._bosses[row]["id"] for row in self._boss_staged)

    def _flag_claims(self) -> set:
        char = self._char()
        return set() if char is None else char.flag_bits(self._flag_staged)

    def _drop_npc_claims(self, keys: set) -> None:
        char = self._char()
        for row in list(self._npc_staged):
            if char is None or self._npc_bits(char, row) & keys:
                del self._npc_staged[row]
        self._redraw()

    def _drop_boss_claims(self, keys: set) -> None:
        char = self._char()
        for row in list(self._boss_staged):
            if char is None or char.flag_bits((self._bosses[row]["id"],)) & keys:
                del self._boss_staged[row]
        self._redraw()

    def _drop_flag_claims(self, keys: set) -> None:
        char = self._char()
        for fid in list(self._flag_staged):
            if char is None or char.flag_bits((fid,)) & keys:
                del self._flag_staged[fid]
        self._redraw()

    def _drop_staged(self, applied_only: bool) -> None:
        """Forget every staged change, or with applied_only those the save
        already holds (after Apply All)."""
        char = self._char()
        if char is None or not applied_only:
            self._npc_staged.clear()
            self._boss_staged.clear()
            self._flag_staged.clear()
            return
        try:
            for row, alive in list(self._npc_staged.items()):
                if char.npc_state(self._npcs[row]) == ("Alive" if alive else "Dead"):
                    del self._npc_staged[row]
            for row, killed in list(self._boss_staged.items()):
                if char.get_flag(self._bosses[row]["id"]) == killed:
                    del self._boss_staged[row]
            for fid, on in list(self._flag_staged.items()):
                if char.get_flag(fid) == on:
                    del self._flag_staged[fid]
        except ValueError:
            self._drop_staged(applied_only=False)

    def _npc_details(self) -> list[Change]:
        char = self._char()
        if char is None:
            return []
        return [
            (
                self._npcs[row]["name"],
                char.npc_state(self._npcs[row]),
                "Alive" if alive else "Dead",
            )
            for row, alive in self._npc_staged.items()
        ]

    def _boss_details(self) -> list[Change]:
        if self._char() is None:
            return []
        return [
            (
                self._bosses[row]["name"],
                "Alive" if killed else "Killed",
                "Killed" if killed else "Alive",
            )
            for row, killed in self._boss_staged.items()
        ]

    def _flag_details(self) -> list[Change]:
        if self._char() is None:
            return []
        rows = []
        for fid, on in self._flag_staged.items():
            npc, label = self._state_flags.get(fid, ("", f"Flag {fid}"))
            name = f"{npc}: {label} ({fid})" if npc else label
            rows.append((name, _on_off(not on), _on_off(on)))
        return rows

    def _redraw(self) -> None:
        self._update_states()
        self._on_tab_change()

    def _discard_npcs(self) -> None:
        self._npc_staged.clear()
        self._redraw()

    def _discard_bosses(self) -> None:
        self._boss_staged.clear()
        self._redraw()

    def _discard_flags(self) -> None:
        self._flag_staged.clear()
        self._redraw()

    def _staged_char(self):
        char = self._char()
        if char is None:
            raise StageError("No character loaded.")
        return char

    def _prepare_npcs(self):
        char = self._staged_char()
        staged = [(self._npcs[row], alive) for row, alive in self._npc_staged.items()]

        def commit() -> None:
            for npc, alive in staged:
                char.set_npc_state(npc, alive)

        return commit

    def _prepare_bosses(self):
        char = self._staged_char()
        staged = [(self._bosses[row]["id"], k) for row, k in self._boss_staged.items()]

        def commit() -> None:
            for fid, killed in staged:
                char.set_flag(fid, killed)

        return commit

    def _prepare_flags(self):
        char = self._staged_char()
        staged = dict(self._flag_staged)

        def commit() -> None:
            for fid, on in staged.items():
                char.set_flag(fid, on)

        return commit

    def _open_quests(self) -> None:
        from er_save_manager.data.quest_flags_db import load_quest_table
        from er_save_manager.games.DSR.quest_triggers import quest_moves
        from er_save_manager.ui.quest_progress_dialog import QuestProgressDialog

        # The dialog writes the file itself; unapplied edits of any page
        # would be written later over its result.
        if not guard_before_write("open Quest Progress"):
            return
        save = self._get_dsr_save()
        save_path = self._get_save_path()
        char = self._char()
        if char is None or save_path is None:
            notify(self.parent, "Load a character first.", "warning")
            return
        if _game_blocks_write(self.parent) or not save_writable():
            return
        slot = self._current_slot

        def commit(_description: str) -> None:
            if self._get_dsr_save() is not save:
                raise RuntimeError(
                    "The save was reloaded. Close this window and open it again."
                )
            try:
                _backup_and_save(save, save_path, f"quest_progress_slot_{slot + 1}")
            except Exception as exc:
                write_failed(exc, self.parent)
                raise RuntimeError(
                    "The save was reloaded from disk. Close this window and "
                    "open it again."
                ) from exc
            self._update_states()
            self._on_tab_change()

        QuestProgressDialog.open(
            self.parent,
            char,
            save,
            save_path,
            slot,
            None,
            self._show_toast,
            quest_flags=load_quest_table(_DATA_DIR / "quest_steps.json"),
            commit=commit,
            apply_all=False,
            quest_moves=quest_moves(),
            boss_names={b["id"]: b["name"] for b in self._bosses},
            boss_page="NPCs & Bosses > Bosses",
        )
