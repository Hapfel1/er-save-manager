"""Options dialog for an official character: name, class, body type and
attributes, written over the placeholders of the downloaded file."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass

import customtkinter as ctk

from er_save_manager.transfer import official
from er_save_manager.transfer.official import OfficialOptions
from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui.editors.inventory_editor import BAN_NO_GUARANTEE
from er_save_manager.ui.utils import patch_combo_scroll, trace_variable


@dataclass
class OfficialSpec:
    stats: tuple[str, ...]
    classes: Callable[[], dict[int, dict]]
    body_types: tuple[str, ...]  # index = stored value
    level: Callable[[OfficialOptions], int]
    problem: Callable[[OfficialOptions], str | None]
    default_class: int
    stat_names: dict[str, str] | None = None


SPECS: dict[str, OfficialSpec] = {
    "er": OfficialSpec(
        official.ER_STATS,
        official.er_classes,
        official.ER_BODY_TYPES,
        official.er_level,
        official.er_problem,
        default_class=9,
    ),
    "ds2": OfficialSpec(
        official.DS2_STATS,
        official.ds2_classes,
        ("Type A", "Type B"),
        official.ds2_level,
        official.ds2_problem,
        default_class=10,
    ),
    "ds3": OfficialSpec(
        official.DS3_STATS,
        official.ds3_classes,
        official.DS_BODY_TYPES,
        official.ds3_level,
        official.ds3_problem,
        default_class=9,
        stat_names=official.DS3_STAT_NAMES,
    ),
    "ds1": OfficialSpec(
        official.DSR_STATS,
        official.dsr_classes,
        official.DS_BODY_TYPES,
        official.dsr_level,
        official.dsr_problem,
        default_class=9,
        stat_names=official.DSR_STAT_NAMES,
    ),
}

BOSS_STATES = ("Defeated", "Alive")


def ask_options(
    parent, game: str, entry_name: str, body_type: int = 0, boss_choice: bool = False
) -> OfficialOptions | None:
    """Options the player picked, None when cancelled. boss_choice offers
    the bosses-alive file of the entry."""
    spec = SPECS[game]
    classes = spec.classes()
    by_name = {c["name"]: k for k, c in classes.items()}
    result: list[OfficialOptions | None] = [None]

    dialog = ds.create(parent, "Create Official Character")
    main = ctk.CTkFrame(dialog, fg_color="transparent")
    main.pack(fill=tk.BOTH, expand=True, padx=20, pady=16)

    ctk.CTkLabel(main, text=entry_name, font=ds.TITLE, anchor="w").pack(fill=tk.X)
    ctk.CTkLabel(
        main,
        text="The character comes with every item. Pick who it is; level "
        "follows from the attributes.",
        font=ds.SMALL,
        text_color=ds.INFO,
        anchor="w",
        justify=tk.LEFT,
        wraplength=420,
    ).pack(fill=tk.X, pady=(2, 0))
    ctk.CTkLabel(
        main,
        text=BAN_NO_GUARANTEE,
        font=ds.SMALL,
        text_color=ds.MUTED,
        anchor="w",
        justify=tk.LEFT,
        wraplength=420,
    ).pack(fill=tk.X, pady=(2, 12))

    form = ctk.CTkFrame(main, fg_color="transparent")
    form.pack(fill=tk.X)
    form.columnconfigure(1, weight=1)

    def row_label(row: int, text: str) -> None:
        ctk.CTkLabel(form, text=text, font=ds.FONT, anchor="w").grid(
            row=row, column=0, sticky="w", padx=(0, 12), pady=4
        )

    name_var = tk.StringVar()
    row_label(0, "Character name:")
    name_entry = ctk.CTkEntry(form, textvariable=name_var, height=32, font=ds.FONT)
    name_entry.grid(row=0, column=1, sticky="ew", pady=4)

    class_var = tk.StringVar(value=classes[spec.default_class]["name"])
    row_label(1, "Starting class:")
    class_combo = ctk.CTkComboBox(
        form,
        variable=class_var,
        values=[c["name"] for c in classes.values()],
        width=200,
        font=ds.FONT,
        dropdown_font=ds.FONT,
        state="readonly",
        command=lambda _v: on_class(),
    )
    class_combo.grid(row=1, column=1, sticky="w", pady=4)
    patch_combo_scroll(class_combo)

    body_var = tk.StringVar(value=spec.body_types[body_type])
    row_label(2, "Body type:")
    body_combo = ctk.CTkComboBox(
        form,
        variable=body_var,
        values=list(spec.body_types),
        width=200,
        font=ds.FONT,
        dropdown_font=ds.FONT,
        state="readonly",
    )
    body_combo.grid(row=2, column=1, sticky="w", pady=4)
    patch_combo_scroll(body_combo)

    boss_var = tk.StringVar(value=BOSS_STATES[0])
    if boss_choice:
        row_label(3, "Bosses:")
        boss_combo = ctk.CTkComboBox(
            form,
            variable=boss_var,
            values=list(BOSS_STATES),
            width=200,
            font=ds.FONT,
            dropdown_font=ds.FONT,
            state="readonly",
        )
        boss_combo.grid(row=3, column=1, sticky="w", pady=4)
        patch_combo_scroll(boss_combo)
        ctk.CTkLabel(
            form,
            text="Alive: items the bosses give are left out.",
            font=ds.SMALL,
            text_color=ds.MUTED,
            anchor="w",
        ).grid(row=4, column=1, sticky="w")

    box = ds.box(main, pady=(12, 0))
    stat_vars: dict[str, tk.StringVar] = {}
    min_labels: dict[str, ctk.CTkLabel] = {}

    def stat_label(stat: str) -> str:
        return (spec.stat_names or {}).get(stat, stat.capitalize())

    for i, stat in enumerate(spec.stats):
        r, c = divmod(i, 2)
        cell = ctk.CTkFrame(box, fg_color="transparent")
        cell.grid(row=r, column=c, sticky="w", padx=12, pady=(8 if r == 0 else 2, 2))
        ctk.CTkLabel(
            cell, text=f"{stat_label(stat)}:", font=ds.FONT, width=100, anchor="w"
        ).pack(side=tk.LEFT)
        var = tk.StringVar()
        ctk.CTkEntry(cell, textvariable=var, width=56, height=28, font=ds.FONT).pack(
            side=tk.LEFT
        )
        label = ctk.CTkLabel(cell, text="", font=ds.SMALL, text_color=ds.MUTED)
        label.pack(side=tk.LEFT, padx=(6, 0))
        stat_vars[stat] = var
        min_labels[stat] = label

    level_label = ctk.CTkLabel(main, text="", font=ds.BOLD, anchor="w")
    level_label.pack(fill=tk.X, pady=(10, 0))
    error_label = ctk.CTkLabel(
        main, text="", font=ds.SMALL, text_color=ds.ERROR, anchor="w", justify=tk.LEFT
    )
    error_label.pack(fill=tk.X)

    def read() -> OfficialOptions | str:
        stats = {}
        for stat, var in stat_vars.items():
            text = var.get().strip()
            if not text.isdigit():
                return f"{stat_label(stat)} must be a whole number."
            stats[stat] = int(text)
        return OfficialOptions(
            name_var.get().strip(),
            by_name[class_var.get()],
            spec.body_types.index(body_var.get()),
            stats,
            bosses_alive=boss_var.get() == BOSS_STATES[1],
        )

    def refresh(*_args) -> None:
        options = read()
        if isinstance(options, str):
            level_label.configure(text="Level: -")
            error_label.configure(text=options)
            create_btn.configure(state="disabled")
            return
        base = classes[options.class_id]
        for stat, label in min_labels.items():
            label.configure(
                text=f"min {base[stat]}",
                text_color=ds.ERROR if options.stats[stat] < base[stat] else ds.MUTED,
            )
        problem = spec.problem(options)
        level_label.configure(text=f"Level: {spec.level(options)}")
        error_label.configure(text=problem or "")
        create_btn.configure(state="disabled" if problem else "normal")

    def on_class() -> None:
        base = classes[by_name[class_var.get()]]
        for stat, var in stat_vars.items():
            var.set(str(base[stat]))
        refresh()

    def confirm() -> None:
        options = read()
        if isinstance(options, str) or spec.problem(options):
            return
        result[0] = options
        dialog.destroy()

    _row, (create_btn, _cancel) = ds.button_row(
        main,
        [
            {"text": "Create Character", "command": confirm, "width": 150},
            {"text": "Cancel", "command": dialog.destroy, "primary": False},
        ],
    )
    for var in (name_var, body_var, *stat_vars.values()):
        trace_variable(var, "w", refresh)
    on_class()
    dialog.bind("<Escape>", lambda _e: dialog.destroy())
    ds.finish(dialog, parent, min_width=480)
    name_entry.focus_set()
    dialog.wait_window()
    return result[0]
