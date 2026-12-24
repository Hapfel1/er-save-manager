"""Copy Loadouts dialog: pick chalices and presets of a character or a
loadout file and copy them to a character of this or another save, or to a
loadout file."""

from __future__ import annotations

import json
import tkinter as tk
from collections.abc import Callable
from pathlib import Path

import customtkinter as ctk

from er_save_manager.games.NR import loadout_copy as lc
from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui.messagebox import CTkMessageBox

_FROM_SLOT = "This character"
_FROM_FILE = "Loadout file"
_TO_SAVE = "Character in this save"
_TO_OTHER = "Character in another save"
_TO_FILE = "Loadout file"


def _slot_choices(save, exclude: int | None) -> list[tuple[str, int]]:
    """(label, slot index) of the characters loadouts can be written to."""
    out = []
    for i, slot in enumerate(save.slots):
        if i == exclude or slot.is_empty() or slot.loadout is None or slot.is_legacy:
            continue
        out.append((f"Slot {i + 1} - {slot.player_name}", i))
    return out


def _count(n: int, word: str) -> str:
    return f"{n} {word}{'s' if n != 1 else ''}"


def report_text(report: lc.CopyReport) -> str:
    parts = [_count(report.chalices, "chalice")]
    if report.presets_added:
        parts.append(f"{_count(report.presets_added, 'preset')} added")
    if report.presets_updated:
        parts.append(f"{_count(report.presets_updated, 'preset')} replaced")
    if report.presets_unchanged:
        parts.append(f"{_count(report.presets_unchanged, 'preset')} already there")
    text = (
        f"Copied {', '.join(parts)}.\nCreated {_count(report.relics_created, 'relic')}, "
        f"reused {report.relics_reused}."
    )
    if report.skipped:
        text += "\n\nNot copied:\n" + "\n".join(report.skipped)
    return text


class LoadoutCopyDialog(ctk.CTkToplevel):
    """copy_here(slot_index, loadouts) writes into the loaded save and
    returns a CopyReport or None; copy_other(path, slot_index, loadouts)
    does the same for another save file."""

    def __init__(
        self,
        parent,
        save,
        slot_index: int,
        preselected: list,
        copy_here: Callable[[int, list], lc.CopyReport | None],
        copy_other: Callable[[Path, int, list], lc.CopyReport | None],
        show_toast: Callable[[str], None],
    ):
        super().__init__(parent)
        from er_save_manager.ui.utils import patch_combo_scroll

        self.withdraw()
        self.attributes("-alpha", 0)
        self.title("Copy Loadouts")
        self.transient(parent)
        self._save = save
        self._slot_index = slot_index
        self._copy_here = copy_here
        self._copy_other = copy_other
        self._show_toast = show_toast
        self._other_path: Path | None = None
        self._other_save = None
        slot = save.slots[slot_index]
        targets = [
            v for h in slot.heroes.values() for v in h.vessels if any(v.relics)
        ] + slot.all_presets()
        pre = {id(t) for t in preselected}
        # One heading per hero: chalices, then presets
        rows = sorted(
            zip(lc.from_slot(slot, targets), targets, strict=True),
            key=lambda row: row[0].hero,
        )
        self._slot_loadouts = [lo for lo, _ in rows]
        self._slot_checked = [id(t) in pre for _, t in rows]
        self._loadouts: list[lc.Loadout] = []
        self._vars: list[tk.BooleanVar] = []

        main = ctk.CTkFrame(self, fg_color="transparent")
        main.pack(fill="both", expand=True, padx=20, pady=16)
        btn_row = ctk.CTkFrame(main, fg_color="transparent")
        btn_row.pack(side="bottom", fill="x", pady=(12, 0))
        ds.header(main, "Copy Loadouts", font=ds.TITLE_LARGE)
        ctk.CTkLabel(
            main,
            text="Relics the target character lacks are created there. A chalice "
            "replaces the relics of the same chalice. A preset replaces the "
            "target hero's preset of the same name, else it is added.",
            font=ds.SMALL,
            text_color=ds.MUTED,
            anchor="w",
            justify="left",
            wraplength=620,
        ).pack(fill="x", pady=(4, 10))

        src = ctk.CTkFrame(main, fg_color="transparent")
        src.pack(fill="x")
        ctk.CTkLabel(src, text="From:", width=50, anchor="w").pack(side="left")
        self._from = ctk.CTkSegmentedButton(
            src, values=[_FROM_SLOT, _FROM_FILE], command=self._on_from
        )
        self._from.set(_FROM_SLOT)
        self._from.pack(side="left")
        self._from_browse = ds.button(
            src, "Browse...", self._browse_file, primary=False, width=100
        )
        self._from_label = ctk.CTkLabel(src, text="", text_color=ds.MUTED)
        self._from_label.pack(side="left", padx=(10, 0))

        sel = ctk.CTkFrame(main, fg_color="transparent")
        sel.pack(fill="x", pady=(10, 4))
        ctk.CTkLabel(sel, text="Loadouts to copy", font=ds.BOLD).pack(side="left")
        ds.button(
            sel, "Select None", lambda: self._set_all(False), primary=False, width=100
        ).pack(side="right")
        ds.button(
            sel, "Select All", lambda: self._set_all(True), primary=False, width=100
        ).pack(side="right", padx=(0, 8))
        self._list = ctk.CTkScrollableFrame(main, fg_color=ds.LIST_BG, height=320)
        self._list.pack(fill="both", expand=True)

        dst = ctk.CTkFrame(main, fg_color="transparent")
        dst.pack(fill="x", pady=(12, 0))
        ctk.CTkLabel(dst, text="To:", width=50, anchor="w").pack(side="left")
        self._to = ctk.CTkSegmentedButton(
            dst, values=[_TO_SAVE, _TO_OTHER, _TO_FILE], command=self._on_to
        )
        self._to.set(_TO_SAVE)
        self._to.pack(side="left")
        target = ctk.CTkFrame(main, fg_color="transparent")
        # Under the To buttons, past the 50 px "To:" label
        target.pack(fill="x", padx=(50, 0), pady=(6, 0))
        self._browse_btn = ds.button(
            target, "Browse...", self._browse_other, primary=False, width=100
        )
        self._target_var = tk.StringVar()
        self._target_combo = ctk.CTkComboBox(
            target,
            variable=self._target_var,
            values=[],
            state="readonly",
            width=320,
            height=ds.BUTTON_HEIGHT,
        )
        patch_combo_scroll(self._target_combo)
        # Same height as Browse..., so the row keeps its height in every mode
        self._target_label = ctk.CTkLabel(
            target, text="", text_color=ds.MUTED, height=ds.BUTTON_HEIGHT
        )
        self._target_row = target
        self._choices: list[tuple[str, int]] = []

        ds.button(btn_row, "Cancel", self.destroy, primary=False).pack(side="right")
        self._go = ds.button(btn_row, "Copy", self._run)
        self._go.pack(side="right", padx=(0, 8))
        self.bind("<Escape>", lambda _e: self.destroy())

        self._fill(self._slot_loadouts, self._slot_checked)
        self._on_to(_TO_SAVE)
        ds.finish(self, parent, width=720, height=720)

    # --- source ---------------------------------------------------------

    def _fill(
        self,
        loadouts: list[lc.Loadout],
        checked: list[bool],
        empty: str = "No chalice or preset holds relics.",
    ) -> None:
        for w in self._list.winfo_children():
            w.destroy()
        self._loadouts = loadouts
        self._vars = []
        hero = None
        for lo, on in zip(loadouts, checked, strict=True):
            if lo.hero != hero:
                hero = lo.hero
                ctk.CTkLabel(
                    self._list, text=lo.label().split(" ")[0], font=ds.BOLD, anchor="w"
                ).pack(fill="x", padx=8, pady=(8, 2))
            var = tk.BooleanVar(value=on)
            self._vars.append(var)
            n = sum(k is not None for k in lo.relics)
            ctk.CTkCheckBox(
                self._list,
                text=f"{self._item_text(lo)}, {n} relic{'s' if n != 1 else ''}",
                variable=var,
            ).pack(fill="x", padx=20, pady=2)
        if not loadouts:
            ctk.CTkLabel(
                self._list,
                text=empty,
                text_color=ds.MUTED,
            ).pack(fill="x", pady=20)

    @staticmethod
    def _item_text(lo: lc.Loadout) -> str:
        from er_save_manager.games.NR.editor_tab import _short_vessel_name
        from er_save_manager.games.NR.item_db import vessel_name

        chalice = _short_vessel_name(vessel_name(lo.vessel))
        if lo.kind == "preset":
            return f"Preset {lo.name or '(unnamed)'} ({chalice})"
        return f"Chalice {chalice}"

    def _set_all(self, on: bool) -> None:
        for var in self._vars:
            var.set(on)

    def _on_from(self, value: str) -> None:
        self._from_browse.pack_forget()
        if value == _FROM_SLOT:
            self._from_label.configure(text="")
            self._fill(self._slot_loadouts, self._slot_checked)
            self._on_to(self._to.get())
            return
        self._from_browse.pack(side="left", padx=(10, 0), before=self._from_label)
        self._from_label.configure(text="Choose a loadout file.")
        self._fill([], [], "Choose a loadout file to list its loadouts.")
        if self._to.get() == _TO_FILE:
            self._to.set(_TO_SAVE)
        self._on_to(self._to.get())

    def _browse_file(self) -> None:
        from er_save_manager.ui.utils import pick_file

        path = pick_file("Open Loadout File", filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            loadouts = lc.from_json(json.loads(Path(path).read_text("utf-8")))
        except (OSError, ValueError) as e:
            CTkMessageBox.showerror("Loadout File Not Read", str(e), parent=self)
            return
        loadouts.sort(key=lambda lo: lo.hero)
        self._from_label.configure(text=Path(path).name)
        self._fill(loadouts, [True] * len(loadouts))
        if self._to.get() == _TO_FILE:
            self._to.set(_TO_SAVE)
        self._on_to(self._to.get())

    # --- target ---------------------------------------------------------

    def _on_to(self, value: str) -> None:
        if value == _TO_FILE and self._from.get() == _FROM_FILE:
            self._to.set(_TO_SAVE)
            value = _TO_SAVE
        for w in (self._browse_btn, self._target_combo, self._target_label):
            w.pack_forget()
        if value == _TO_FILE:
            self._go.configure(text="Export...")
            self._target_label.configure(
                text="Export asks where to save the .json loadout file."
            )
            self._target_label.pack(side="left")
            return
        self._go.configure(text="Copy")
        if value == _TO_OTHER:
            self._browse_btn.pack(side="left", padx=(0, 8))
            save = self._other_save
            exclude = None
        else:
            save = self._save
            exclude = self._slot_index if self._from.get() == _FROM_SLOT else None
        self._choices = _slot_choices(save, exclude) if save is not None else []
        labels = [label for label, _ in self._choices]
        self._target_combo.configure(values=labels)
        self._target_var.set(labels[0] if labels else "")
        if value == _TO_OTHER and save is None:
            self._target_label.configure(text="Choose a save file.")
            self._target_label.pack(side="left")
        elif not labels:
            self._target_label.configure(
                text="No character to copy to. Empty slots and characters with "
                "an older save layout cannot take loadouts. Load an older "
                "character in game once to update it.",
                wraplength=560,
                justify="left",
            )
            self._target_label.pack(side="left")
        else:
            self._target_combo.pack(side="left")

    def _browse_other(self) -> None:
        from er_save_manager.games.NR.parser import NightreignSave
        from er_save_manager.ui.utils import pick_file

        path = pick_file(
            "Open Nightreign Save",
            filetypes=[("Nightreign save files", "*.sl2 *.co2 *.db2")],
        )
        if not path:
            return
        try:
            self._other_save = NightreignSave.from_file(path)
            self._other_path = Path(path)
        except Exception as e:
            CTkMessageBox.showerror("Save Not Read", str(e), parent=self)
            return
        self._on_to(_TO_OTHER)
        self._target_label.configure(text=Path(path).name)
        self._target_label.pack(side="left", padx=(8, 0))

    # --- run ------------------------------------------------------------

    def _selected(self) -> list[lc.Loadout]:
        return [lo for lo, v in zip(self._loadouts, self._vars, strict=True) if v.get()]

    def _run(self) -> None:
        loadouts = self._selected()
        if not loadouts:
            CTkMessageBox.showerror(
                "Nothing Selected", "Select at least one loadout.", parent=self
            )
            return
        to = self._to.get()
        if to == _TO_FILE:
            self._export(loadouts)
            return
        label = self._target_var.get()
        index = next((i for lab, i in self._choices if lab == label), None)
        if index is None:
            CTkMessageBox.showerror(
                "No Target Character", "Choose the character to copy to.", parent=self
            )
            return
        if to == _TO_OTHER:
            report = self._copy_other(self._other_path, index, loadouts)
        else:
            report = self._copy_here(index, loadouts)
        if report is None:
            return
        CTkMessageBox.showinfo("Loadouts Copied", report_text(report), parent=self)
        self.destroy()

    def _export(self, loadouts: list[lc.Loadout]) -> None:
        from er_save_manager.ui.utils import pick_file

        name = self._save.slots[self._slot_index].player_name or "slot"
        path = pick_file(
            "Export Loadouts",
            filetypes=[("JSON", "*.json")],
            save=True,
            defaultextension=".json",
            initialfile=f"nr_loadouts_{name}.json",
        )
        if not path:
            return
        try:
            Path(path).write_text(
                json.dumps(lc.to_json(loadouts), indent=2), encoding="utf-8"
            )
        except OSError as e:
            CTkMessageBox.showerror("Export Failed", str(e), parent=self)
            return
        self._show_toast(f"Exported {len(loadouts)} loadouts.")
        self.destroy()
