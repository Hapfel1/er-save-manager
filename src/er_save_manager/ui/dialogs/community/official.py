"""Options dialog for an official character: name, class, appearance, body
type and attributes, written over the placeholders of the downloaded file."""

from __future__ import annotations

import threading
import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass

import customtkinter as ctk

from er_save_manager.preset_manager import PresetManager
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
AMOUNTS = ("Max held", "Max held + storage box")
LOADING = "Loading..."
OWN_APPEARANCE = "Character's own"
PREVIEW_SIZE = 120


def ask_options(
    parent,
    game: str,
    entry_name: str,
    body_type: int = 0,
    boss_choice: bool = False,
    burn_choice: bool = False,
) -> OfficialOptions | None:
    """Options the player picked, None when cancelled. boss_choice offers
    the bosses-alive file of the entry, burn_choice its file from before the
    Erdtree burns (ER, bosses defeated)."""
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
        "follows from the attributes. The equipment is picked after the "
        "download.",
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

    appearance_var = tk.StringVar(value=LOADING)
    row_label(2, "Appearance:")
    appearance_combo = ctk.CTkComboBox(
        form,
        variable=appearance_var,
        values=[LOADING],
        width=200,
        font=ds.FONT,
        dropdown_font=ds.FONT,
        state="disabled",
        command=lambda _v: on_appearance(),
    )
    appearance_combo.grid(row=2, column=1, sticky="w", pady=4)
    patch_combo_scroll(appearance_combo)
    preview = ctk.CTkLabel(
        form, text="", width=PREVIEW_SIZE, height=PREVIEW_SIZE, fg_color=ds.BOX
    )
    preview.grid(row=0, column=2, rowspan=6, sticky="ne", padx=(12, 0))

    body_var = tk.StringVar(value=spec.body_types[body_type])
    row_label(3, "Body type:")
    body_combo = ctk.CTkComboBox(
        form,
        variable=body_var,
        values=list(spec.body_types),
        width=200,
        font=ds.FONT,
        dropdown_font=ds.FONT,
        state="readonly",
    )
    body_combo.grid(row=3, column=1, sticky="w", pady=4)
    patch_combo_scroll(body_combo)

    boss_var = tk.StringVar(value=BOSS_STATES[0])
    if boss_choice:
        row_label(4, "Bosses:")
        boss_combo = ctk.CTkComboBox(
            form,
            variable=boss_var,
            values=list(BOSS_STATES),
            width=200,
            font=ds.FONT,
            dropdown_font=ds.FONT,
            state="readonly",
        )
        boss_combo.grid(row=4, column=1, sticky="w", pady=4)
        patch_combo_scroll(boss_combo)
        ctk.CTkLabel(
            form,
            text="Alive: items the bosses give are left out.",
            font=ds.SMALL,
            text_color=ds.MUTED,
            anchor="w",
        ).grid(row=5, column=1, sticky="w")

    lordvessel_var = tk.BooleanVar(value=True)
    if game == "ds1":
        row_label(6, "Lordvessel:")
        ctk.CTkCheckBox(
            form,
            text="Placed at Firelink (bonfire warping)",
            variable=lordvessel_var,
            font=ds.FONT,
        ).grid(row=6, column=1, sticky="w", pady=4)

    burned_var = tk.BooleanVar(value=True)
    if burn_choice:
        row_label(6, "Erdtree:")
        burned_box = ctk.CTkCheckBox(
            form,
            text="Burned (Maliketh and the bosses after him defeated)",
            variable=burned_var,
            font=ds.FONT,
        )
        burned_box.grid(row=6, column=1, sticky="w", pady=4)

        def on_boss_state(*_args) -> None:
            alive = boss_var.get() == BOSS_STATES[1]
            burned_box.configure(state="disabled" if alive else "normal")

        boss_var.trace_add("write", on_boss_state)

    souls_var = tk.StringVar(value="0")
    souls_label = "Runes" if game == "er" else "Souls"
    row_label(7, f"{souls_label}:")
    ctk.CTkEntry(form, textvariable=souls_var, width=200, height=32, font=ds.FONT).grid(
        row=7, column=1, sticky="w", pady=4
    )

    amounts_var = tk.StringVar(value=AMOUNTS[0])
    if game in official.STORAGE_GAMES:
        row_label(8, "Item amounts:")
        amounts_combo = ctk.CTkComboBox(
            form,
            variable=amounts_var,
            values=list(AMOUNTS),
            width=200,
            font=ds.FONT,
            dropdown_font=ds.FONT,
            state="readonly",
        )
        amounts_combo.grid(row=8, column=1, sticky="w", pady=4)
        patch_combo_scroll(amounts_combo)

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
        # A combo set from its dropdown empties its variable before writing
        # the new value, and the trace sees the empty text in between
        if class_var.get() not in by_name:
            return "Pick a starting class."
        if body_var.get() not in spec.body_types:
            return "Pick a body type."
        souls = souls_var.get().strip().replace(",", "")
        if not souls.isdigit() or int(souls) > official.MAX_SOULS:
            return f"{souls_label} must be a whole number up to {official.MAX_SOULS:,}."
        return OfficialOptions(
            name_var.get().strip(),
            by_name[class_var.get()],
            spec.body_types.index(body_var.get()),
            stats,
            bosses_alive=boss_var.get() == BOSS_STATES[1],
            lordvessel=game == "ds1" and lordvessel_var.get(),
            erdtree_burned=not burn_choice or burned_var.get(),
            appearance=chosen["appearance"],
            souls=int(souls),
            storage=amounts_var.get() == AMOUNTS[1],
        )

    # Community presets of the game by name, and the one picked
    manager = PresetManager(game)
    presets: dict[str, dict] = {}
    chosen: dict = {"appearance": None, "loading": True, "error": ""}

    def load_presets() -> None:
        try:
            index = manager.fetch_index()
            entries = index.get("presets", []) if isinstance(index, dict) else []
        except Exception:
            entries = []
        found = {
            p["name"]: p
            for p in entries
            if isinstance(p, dict) and isinstance(p.get("name"), str) and p.get("id")
        }
        dialog.after(0, lambda: presets_loaded(found))

    def presets_loaded(found: dict[str, dict]) -> None:
        if not dialog.winfo_exists():
            return
        presets.update(found)
        if not presets:
            appearance_var.set(OWN_APPEARANCE)
            appearance_combo.configure(values=[OWN_APPEARANCE])
            chosen.update(loading=False, error="")
            refresh()
            return
        names = sorted(presets, key=str.casefold)
        default_id = official.DEFAULT_APPEARANCE.get(game)
        default = next(
            (n for n, p in presets.items() if p.get("id") == default_id), names[0]
        )
        appearance_combo.configure(values=names, state="readonly")
        appearance_var.set(default)
        on_appearance()

    def on_appearance() -> None:
        entry = presets.get(appearance_var.get())
        if entry is None:
            return
        chosen.update(appearance=None, loading=True, error="")
        refresh()
        name = appearance_var.get()

        def work() -> None:
            appearance, body, image, error = None, None, None, ""
            try:
                data = manager.get_cached_preset(entry["id"]) or (
                    manager.download_preset(entry["id"], entry)
                )
                if not isinstance(data, dict):
                    raise ValueError("it could not be downloaded")
                appearance = data.get("appearance")
                body = official.appearance_body_type(game, appearance)
                path = data.get("screenshot_path")
                if path:
                    from PIL import Image

                    image = Image.open(path).copy()
                    image.thumbnail((PREVIEW_SIZE, PREVIEW_SIZE))
            except Exception as exc:
                error = f"Appearance '{name}' is unavailable: {exc}"
                appearance = None
            dialog.after(
                0, lambda: appearance_loaded(name, appearance, body, image, error)
            )

        threading.Thread(target=work, daemon=True).start()

    def appearance_loaded(name, appearance, body, image, error) -> None:
        if not dialog.winfo_exists() or appearance_var.get() != name:
            return
        chosen.update(appearance=appearance, loading=False, error=error)
        if image is not None:
            ctk_image = ctk.CTkImage(image, size=image.size)
            preview.configure(image=ctk_image, text="")
            preview.image = ctk_image
        else:
            preview.configure(image=None, text="")
        if body in (0, 1):
            body_var.set(spec.body_types[body])
        # A DS appearance is drawn for its own body type
        sets_body = (
            appearance is not None and game in official.APPEARANCE_SETS_BODY_TYPE
        )
        body_combo.configure(state="disabled" if sets_body else "readonly")
        refresh()

    def refresh(*_args) -> None:
        if chosen["loading"] or chosen["error"]:
            level_label.configure(text="Level: -")
            error_label.configure(text=chosen["error"] or "Loading the appearance...")
            create_btn.configure(state="disabled")
            return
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
        if chosen["loading"] or chosen["error"]:
            return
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
    for var in (name_var, body_var, souls_var, *stat_vars.values()):
        trace_variable(var, "w", refresh)
    on_class()
    threading.Thread(target=load_presets, daemon=True).start()
    dialog.bind("<Escape>", lambda _e: dialog.destroy())
    ds.finish(dialog, parent, min_width=480)
    name_entry.focus_set()
    dialog.wait_window()
    return result[0]
