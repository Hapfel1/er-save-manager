"""
Quest Progress Dialog
View and modify NPC quest progress via event flags.
Each quest step shows its completion state and can be applied individually.
"""

import contextlib
import tkinter as tk

import customtkinter as ctk

from er_save_manager.data.quest_moves import state_name
from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui import palette
from er_save_manager.ui.messagebox import CTkMessageBox
from er_save_manager.ui.tree_sort import sortable
from er_save_manager.ui.utils import bind_mousewheel

# Step rows built before the dialog shows a quest; the rest follow in idle
# chunks of _ROW_CHUNK.
_FIRST_ROWS = 12
_ROW_CHUNK = 8


def last_complete_index(steps, is_complete) -> int:
    """Index of the furthest step whose flags all match, -1 if none."""
    return max((i for i, s in enumerate(steps) if is_complete(s)), default=-1)


def steps_up_to(steps, target: int, is_complete) -> list[dict]:
    """Steps after the furthest complete one up to and including target, in
    table order. A table whose map events build on the previous state (DS3)
    needs every step in between applied, not only the target."""
    start = last_complete_index(steps, is_complete) + 1
    return steps[min(start, target) : target + 1]


def is_tracked(step) -> bool:
    """A step that only clears flags matches a quest that never reached it
    as well, so its state cannot be read from the save."""
    return any(f["value"] for f in step["flags"])


class QuestProgressDialog:
    """
    Dialog for viewing and modifying NPC quest progress.

    Reads/writes event flags via an accessor that has get_flag(id) -> bool
    and set_flag(id, state) methods.
    """

    @staticmethod
    def open(
        parent,
        event_flag_accessor,
        save_file,
        save_path,
        slot_idx,
        reload_callback,
        show_toast,
        quest_flags=None,
        commit=None,
        apply_steps_between=False,
        undo=False,
        apply_all=True,
        quest_moves=None,
        flag_label=None,
        quest_fixes=None,
    ):
        """quest_flags: NPC -> steps table (default: the Elden Ring table).
        commit(description): backs up and writes the save for games other
        than Elden Ring; raises on failure. A failure it already reported
        (write_failed, which reloads the save) is raised chained to the
        original error (raise ... from exc): the dialog, now editing a
        stale save, then closes without a second message. Without commit
        the Elden Ring slot buffer is written back. apply_steps_between: Apply also applies the
        steps between the furthest complete step and the chosen one.
        undo: applied steps get an Undo button that clears the flags they
        set, for tables whose steps are independent flags (DS2).
        apply_all: show Apply All Steps to Here; it re-applies every step up
        to the furthest complete one, which only helps a table whose steps
        keep their flags as the quest moves on (Elden Ring).
        quest_moves: a QuestMoves that tells when the game leaves the chosen
        step by itself. Apply and Reset then warn, and offer to turn off what
        causes it where that is possible.
        flag_label(flag) names those flags (default: from the table).
        quest_fixes: flag -> Fix that turns it off (boss, bonfire, door)."""
        if quest_flags is None:
            from er_save_manager.data.quest_flags_db import (
                QUEST_FLAGS,
                er_flag_label,
                er_quest_fixes,
                er_quest_moves,
            )

            quest_flags = QUEST_FLAGS
            quest_moves = er_quest_moves()
            flag_label = er_flag_label
            quest_fixes = er_quest_fixes()
        QUEST_FLAGS = quest_flags

        dialog = ds.create(parent, "Quest Progress")
        dialog.resizable(True, True)
        main = ctk.CTkFrame(dialog, fg_color="transparent")
        main.pack(fill=tk.BOTH, expand=True, padx=20, pady=16)

        # ---- Bottom bar (packed first so a short window shrinks the lists) ----
        bottom = ctk.CTkFrame(main, fg_color="transparent")
        bottom.pack(side=tk.BOTTOM, fill=tk.X, pady=(12, 0))
        apply_all_btn = ds.button(
            bottom, "Apply All Steps to Here", None, width=180, state="disabled"
        )
        if apply_all:
            apply_all_btn.pack(side=tk.LEFT, padx=(0, 8))
        reset_btn = ds.button(
            bottom,
            "Reset All Quest Flags",
            None,
            primary=False,
            width=160,
            state="disabled",
        )
        reset_btn.pack(side=tk.LEFT)
        ds.button(bottom, "Close", dialog.destroy, primary=False).pack(side=tk.RIGHT)

        # ---- Header ----
        top_frame = ctk.CTkFrame(main, fg_color="transparent")
        top_frame.pack(fill=tk.X)
        ctk.CTkLabel(top_frame, text="Quest Progress", font=ds.TITLE_LARGE).pack(
            side=tk.LEFT
        )
        search_var = tk.StringVar()
        search_entry = ctk.CTkEntry(
            top_frame,
            textvariable=search_var,
            placeholder_text="Search NPCs or steps...",
            width=240,
            height=32,
            font=ds.FONT,
        )
        search_entry.pack(side=tk.RIGHT)

        # ---- Main split layout ----
        split = ctk.CTkFrame(main, fg_color="transparent")
        split.pack(fill=tk.BOTH, expand=True, pady=(12, 0))
        split.columnconfigure(0, weight=0, minsize=240)
        split.columnconfigure(1, weight=1)
        split.rowconfigure(0, weight=1)

        # ---- NPC list (left panel) ----
        npc_box, npc_tree = ds.themed_tree(
            split, columns=("npc", "steps"), show="headings", selectmode="browse"
        )
        npc_tree.heading("npc", text="NPC")
        npc_tree.heading("steps", text="Steps")
        npc_tree.column("npc", width=170, anchor="w")
        npc_tree.column("steps", width=60, anchor="e", stretch=False)
        npc_tree.tag_configure("done", foreground=palette.pick(palette.GREEN_TEXT))
        sortable(npc_tree)
        npc_box.grid(row=0, column=0, sticky="nsew", padx=(0, 10))

        # ---- Steps panel (right panel) ----
        steps_outer = ctk.CTkFrame(split, corner_radius=8, fg_color=ds.BOX)
        steps_outer.grid(row=0, column=1, sticky="nsew")
        steps_outer.rowconfigure(1, weight=1)
        steps_outer.columnconfigure(0, weight=1)

        npc_header = ctk.CTkLabel(
            steps_outer, text="Select an NPC", font=ds.TITLE, anchor="w"
        )
        npc_header.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 6))

        steps_scroll = ctk.CTkScrollableFrame(
            steps_outer, corner_radius=0, fg_color="transparent"
        )
        steps_scroll.grid(row=1, column=0, sticky="nsew", padx=6, pady=(0, 6))
        bind_mousewheel(steps_scroll)

        # ---- State ----
        selected_npc = tk.StringVar(value="")
        # (frame, number, description, meta, button) per step row, reused
        # across NPCs and re-renders
        step_rows = []
        render_job = [None]
        # Bosses revived by the edit being written
        revived = []

        def _safe_get_flag(flag_id):
            try:
                return event_flag_accessor.get_flag(flag_id)
            except (ValueError, KeyError):
                return False

        def _step_is_complete(step):
            return is_tracked(step) and all(
                bool(_safe_get_flag(f["id"])) == bool(f["value"]) for f in step["flags"]
            )

        def _count_complete(npc_name):
            steps = QUEST_FLAGS[npc_name]
            done = sum(1 for s in steps if _step_is_complete(s))
            return done, sum(1 for s in steps if is_tracked(s))

        def _make_row():
            frame = ctk.CTkFrame(steps_scroll, corner_radius=8, fg_color=ds.ROW)
            frame.columnconfigure(1, weight=1)
            number = ctk.CTkLabel(frame, text="", font=ds.BOLD, width=28)
            number.grid(row=0, column=0, rowspan=2, padx=(8, 4), pady=8, sticky="n")
            desc = ctk.CTkLabel(
                frame,
                text="",
                font=ds.FONT,
                anchor="w",
                justify="left",
                wraplength=470,
            )
            desc.grid(row=0, column=1, sticky="ew", padx=(0, 8), pady=(8, 0))
            meta = ctk.CTkLabel(
                frame, text="", font=ds.SMALL, text_color=ds.MUTED, anchor="w"
            )
            meta.grid(row=1, column=1, sticky="ew", padx=(0, 8), pady=(0, 8))
            btn = ds.button(frame, "", None, width=80)
            btn.grid(row=0, column=2, rowspan=2, padx=8, pady=8)
            return frame, number, desc, meta, btn

        def _fill_row(row, i, step, npc_name):
            frame, number, desc, meta, btn = row
            complete = _step_is_complete(step)
            # Step number, or a check mark once every flag of the step is set
            number.configure(
                text="✓" if complete else str(i + 1),
                text_color=ds.FOUND if complete else ds.MUTED,
            )
            desc.configure(text=step["description"])
            meta_parts = []
            if step["location"]:
                meta_parts.append(step["location"])
            meta_parts.append(f"{len(step['flags'])} flag(s)")
            if not is_tracked(step):
                meta_parts.append("not tracked")
            meta.configure(text="  |  ".join(meta_parts))
            if undo and complete:
                text, primary, state = "Undo", False, "normal"

                def command(s=step, npc=npc_name):
                    _undo_step(s, npc)
            else:
                text = "Applied" if complete else "Apply"
                primary = not complete
                state = "disabled" if complete else "normal"

                def command(idx=i, npc=npc_name):
                    _apply_step(idx, npc)

            btn.configure(
                text=text,
                command=command,
                state=state,
                fg_color=ctk.ThemeManager.theme["CTkButton"]["fg_color"]
                if primary
                else ds.SECONDARY,
            )
            if not frame.winfo_manager():
                frame.pack(fill=tk.X, pady=3, padx=2)

        def _fill_rows(npc_name, start):
            """Fill the step rows from start on, building missing ones. Rows
            past the first screenful follow in idle chunks."""
            render_job[0] = None
            if not dialog.winfo_exists():
                return
            steps = QUEST_FLAGS[npc_name]
            end = min(len(steps), start + (_ROW_CHUNK if start else _FIRST_ROWS))
            for i in range(start, end):
                if i == len(step_rows):
                    step_rows.append(_make_row())
                _fill_row(step_rows[i], i, steps[i], npc_name)
            if end < len(steps):
                render_job[0] = dialog.after(1, _fill_rows, npc_name, end)

        longest = max((len(s) for s in QUEST_FLAGS.values()), default=0)

        def _prebuild():
            """Build the hidden rows of the longest quest ahead of time, two
            per idle slot, so the first NPC selection only fills them."""
            if not dialog.winfo_exists():
                return
            for _ in range(2):
                if len(step_rows) >= longest:
                    return
                step_rows.append(_make_row())
            dialog.after(1, _prebuild)

        def _render_steps(npc_name, keep_scroll=False):
            if render_job[0] is not None:
                dialog.after_cancel(render_job[0])
                render_job[0] = None
            steps = QUEST_FLAGS[npc_name]
            for row in step_rows[len(steps) :]:
                row[0].pack_forget()
            if not keep_scroll:
                steps_scroll._parent_canvas.yview_moveto(0)

            done, total = _count_complete(npc_name)
            npc_header.configure(text=f"{npc_name}  ({done}/{total} steps complete)")
            _fill_rows(npc_name, 0)

            apply_all_btn.configure(
                state="normal",
                command=lambda: _apply_up_to_last_complete(npc_name),
            )
            reset_btn.configure(
                state="normal",
                command=lambda: _reset_quest(npc_name),
            )

        def _safe_set_flag(flag_id, value):
            with contextlib.suppress(ValueError, KeyError):
                event_flag_accessor.set_flag(flag_id, value)

        def _label(flag_id):
            fix = (quest_fixes or {}).get(flag_id)
            if fix and fix.boss:
                return f"{fix.text.removeprefix('Revive ')} defeated"
            if flag_label is not None:
                return flag_label(flag_id)
            return quest_moves.label(flag_id, QUEST_FLAGS)

        def _flags_to_clear(npc_name, states, action):
            """Flags to clear along with writing states (flag -> on), as the
            user decides. None cancels the whole edit. action: Apply or
            Reset, for the buttons."""
            if quest_moves is None:
                return []

            def is_on(flag_id):
                return states.get(flag_id, bool(_safe_get_flag(flag_id)))

            move = quest_moves.move_on(npc_name, states, is_on)
            if move.to is None and not move.clear:
                return []
            step = state_name(move.to, QUEST_FLAGS[npc_name])
            target = f' to "{step}"' if step else " on"
            because = move.because or [(f, True) for f in move.clear]
            listed = "\n".join(
                f"- {_label(f)} ({f}){'' if on else ': off'}" for f, on in because
            )
            text = (
                f"{npc_name} will not stay at this step. The game moves the "
                f"quest{target} because of:\n\n{listed}\n\n"
            )
            plan = quest_moves.fixes_for(npc_name, states, is_on, quest_fixes or {})
            if plan is None:
                go_on = CTkMessageBox._create_dialog(
                    dialog,
                    "Quest Will Move On",
                    text + "Quest Progress cannot prevent this.",
                    icon_type="question",
                    buttons=[(f"{action} Anyway", True), ("Cancel", False)],
                )
                return [] if go_on else None
            fixes, clear = plan
            edits = [fix.text for fix in fixes]
            edits += [f"Clear flag {f}: {_label(f)}" for f in clear]
            text += f"{action} with Fix also does this to keep the step:\n\n"
            text += "\n".join(f"- {edit}" for edit in edits)
            if clear:
                text += (
                    "\n\nDialogue or rewards tied to a cleared flag can become "
                    "available again."
                )
            if commit is None and any(fix.boss for fix in fixes):
                text += "\n\nThe character is moved to Roundtable Hold."
            answer = CTkMessageBox._create_dialog(
                dialog,
                "Quest Will Move On",
                text,
                icon_type="question",
                buttons=[
                    (f"{action} with Fix", True),
                    (f"{action} Anyway", False),
                    ("Cancel", None),
                ],
            )
            if answer is None:
                return None
            if not answer:
                return []
            revived.extend(fix for fix in fixes if fix.boss)
            return [f for fix in fixes for f in fix.flags] + clear

        def _apply_step(index, npc_name):
            """Apply a quest step's flags, after the steps in between when
            apply_steps_between is set."""
            steps = QUEST_FLAGS[npc_name]
            step = steps[index]
            chain = (
                steps_up_to(steps, index, _step_is_complete)
                if apply_steps_between
                else [step]
            )
            states = {f["id"]: bool(f["value"]) for s in chain for f in s["flags"]}
            extra = _flags_to_clear(npc_name, states, "Apply")
            if extra is None:
                return
            for flag_id in extra:
                _safe_set_flag(flag_id, False)
            for flag_id, on in states.items():
                _safe_set_flag(flag_id, on)
            if len(chain) > 1:
                toast = f"Applied {len(chain)} steps up to: {step['description'][:50]}"
            else:
                toast = f"Applied: {step['description'][:60]}"
            _save_and_refresh(npc_name, toast)

        def _undo_step(step, npc_name):
            """Clear the flags a step sets."""
            for f in step["flags"]:
                if f["value"]:
                    _safe_set_flag(f["id"], False)
            _save_and_refresh(npc_name, f"Undid: {step['description'][:60]}")

        def _apply_up_to_last_complete(npc_name):
            """
            Apply all steps up to and including the last currently-complete step,
            effectively syncing the save to the furthest known progress point.
            Asks confirmation first.
            """
            steps = QUEST_FLAGS[npc_name]
            last_complete = -1
            for i, step in enumerate(steps):
                if _step_is_complete(step):
                    last_complete = i

            if last_complete < 0:
                # None complete - ask if user wants to apply all or just the first
                if not CTkMessageBox.askyesno(
                    "No Complete Steps",
                    f"No steps are currently complete for {npc_name}.\n\nApply the first step only?",
                    parent=dialog,
                ):
                    return
                last_complete = 0

            target = last_complete
            steps_to_apply = steps[: target + 1]
            if not CTkMessageBox.askyesno(
                "Apply Quest Progress",
                f'Apply {len(steps_to_apply)} step(s) for {npc_name} up to:\n\n"{steps[target]["description"][:80]}"\n\nA backup will be created.',
                parent=dialog,
            ):
                return

            for step in steps_to_apply:
                for f in step["flags"]:
                    _safe_set_flag(f["id"], bool(f["value"]))

            _save_and_refresh(
                npc_name, f"Applied {len(steps_to_apply)} quest step(s) for {npc_name}"
            )

        def _reset_quest(npc_name):
            """Reset all flags for this NPC's quest to 0."""
            if not CTkMessageBox.askyesno(
                "Reset Quest",
                f"Reset ALL event flags for {npc_name}'s quest to 0?\n\nThis will undo all tracked quest progress. A backup will be created. Some steps may stay applied even if you reset all flags. This is because those steps only use flags that the game clears back to 0, so they're indistinguishable from never happened in a save.",
                parent=dialog,
            ):
                return

            steps = QUEST_FLAGS[npc_name]
            states = {f["id"]: False for step in steps for f in step["flags"]}
            # An empty range gets the first state when the game loads.
            first = quest_moves.first_states(npc_name, steps) if quest_moves else {}
            extra = _flags_to_clear(npc_name, states | first, "Reset")
            if extra is None:
                return
            for flag_id in [*states, *extra]:
                _safe_set_flag(flag_id, False)

            _save_and_refresh(npc_name, f"Reset quest flags for {npc_name}")

        def _save_and_refresh(npc_name, toast_msg):
            """Write changes, recalculate checksums, save, and re-render."""
            from er_save_manager.backup.manager import BackupManager

            if commit is not None:
                try:
                    commit(toast_msg)
                except Exception as exc:
                    if exc.__cause__ is not None:
                        dialog.destroy()
                    else:
                        CTkMessageBox.showerror("Save Failed", str(exc), parent=dialog)
                    return
                if show_toast:
                    show_toast(toast_msg, duration=2500)
                _render_steps(npc_name, keep_scroll=True)
                _rebuild_npc_list(search_var.get())
                return

            if save_path and save_path.is_file():
                with contextlib.suppress(Exception):
                    BackupManager(save_path).create_backup(
                        description=f"before_quest_edit_slot_{slot_idx + 1}",
                        operation="quest_progress_edit",
                        save=save_file,
                    )

            # Write event flags buffer back to raw data
            slot = save_file.character_slots[slot_idx]
            if hasattr(slot, "event_flags_offset") and slot.event_flags_offset > 0:
                off = slot.event_flags_offset
                size = 0x1BF99F
                save_file._raw_data[off : off + size] = slot.event_flags

            # The character may stand in the arena of a revived boss.
            if revived:
                from er_save_manager.fixes.teleport import TeleportFix

                revived.clear()
                TeleportFix("roundtable").apply(save_file, slot_idx)

            save_file.recalculate_checksums()
            if save_path and save_path.is_file():
                save_file.to_file(save_path)

            if reload_callback:
                reload_callback()

            if show_toast:
                show_toast(toast_msg, duration=2500)

            # Re-render step list with fresh flag states
            _render_steps(npc_name, keep_scroll=True)
            _rebuild_npc_list(search_var.get())

        # ---- NPC button rendering ----
        def _rebuild_npc_list(query=""):
            npc_tree.delete(*npc_tree.get_children())
            query = query.lower().strip()
            for npc_name in sorted(QUEST_FLAGS.keys()):
                if query and query not in npc_name.lower():
                    # Also check if any step description matches
                    steps = QUEST_FLAGS[npc_name]
                    if not any(
                        query in (s["description"] or "").lower() for s in steps
                    ):
                        continue
                done, total = _count_complete(npc_name)
                npc_tree.insert(
                    "",
                    "end",
                    iid=npc_name,
                    values=(npc_name, f"{done}/{total}"),
                    tags=("done",) if total and done == total else (),
                )
            npc_tree.sorter.apply()
            active = selected_npc.get()
            if npc_tree.exists(active):
                npc_tree.selection_set(active)
                npc_tree.see(active)

        def _select_npc(npc_name):
            if npc_name == selected_npc.get():
                return
            selected_npc.set(npc_name)
            _render_steps(npc_name)

        npc_tree.bind(
            "<<TreeviewSelect>>",
            lambda _e: npc_tree.selection() and _select_npc(npc_tree.selection()[0]),
        )

        def _on_search(*_):
            _rebuild_npc_list(search_var.get())

        search_var.trace_add("write", _on_search)
        _rebuild_npc_list()
        ds.finish(dialog, parent, width=920, height=660)
        dialog.after(1, _prebuild)
