"""
DS3 Character Editor tab.

Sub-tabs: Stats | Identity | Equipment | Inventory.
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path

import customtkinter as ctk

from er_save_manager.games.DS3 import attunement, catalog
from er_save_manager.games.DS3.character_ops import (
    _sync_dir_name_level,
    sync_dir_equipment,
)
from er_save_manager.games.DS3.slot import (
    ATTUNE_SLOTS,
    MAX_SOULS,
    MAX_STAT,
    NAME_MAX_CHARS,
)
from er_save_manager.games.DS3.tabs.equipment import DS3EquipAdapter, equip_slots
from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui import palette
from er_save_manager.ui.editors.ds_equipment import AttunementSection, EquipmentPanel
from er_save_manager.ui.pending import (
    FieldTracker,
    PendingPage,
    StageError,
    show_value,
    var_state,
)
from er_save_manager.ui.tooltip import add_tooltip
from er_save_manager.ui.utils import (
    bind_mousewheel,
    game_blocks_write,
    patch_combo_scroll,
)
from er_save_manager.validation.names import name_problem

# NG+ text for a character whose NG+ counter cannot be located
_NG_UNKNOWN = "--"
# Attribute that sets each resource's base max
_RESOURCE_STAT = {"vig": "hp", "atn": "fp", "end": "stamina"}


def _game_blocks_write(parent) -> bool:
    return game_blocks_write(parent, "darksoulsiii.exe", "Dark Souls III")


def _backup_and_save(ds3_save, save_path: Path, operation: str) -> None:
    from er_save_manager.backup.manager import BackupManager

    BackupManager(save_path).create_backup(operation=operation, save=None)
    ds3_save.save_to_file(save_path)


class DS3EditorTab:
    def __init__(
        self,
        parent,
        get_save,
        get_save_path,
        show_toast,
        source_var=None,
        register_pending=None,
    ) -> None:
        self.parent = parent
        self._register_pending = register_pending
        self._get_save = get_save
        self._get_save_path = get_save_path
        self._show_toast = show_toast
        self._current_slot = -1
        self._stat_vars: dict[str, tk.StringVar] = {}
        self._name_var = tk.StringVar()
        # NG+ is shown here and edited in World State only.
        self._ng_var = tk.StringVar(value=_NG_UNKNOWN)
        self._class_var = tk.StringVar()
        # Game data source (vanilla or a mod), shared with the Inventory tab;
        # it selects the class table.
        self._source_var = source_var or tk.StringVar(value=catalog.SOURCES["vanilla"])
        self._source_var.trace_add("write", lambda *_: self._on_source_change())
        # Source whose class table the Class box shows; lags the source
        # variable until _on_source_change has re-selected the class.
        self._class_source = self._source
        # False when the loaded stats sit below their own class's base
        # (modded or edited character); class minimums are then not enforced.
        self._enforce_class_min = True
        self._playtime_var = tk.StringVar(value="--")
        # Level and attribute sum as loaded, for a class index the source has
        # no row for: the level then moves by the change in the sum.
        self._loaded_level = 0
        self._loaded_sum = 0
        # Base max HP, FP and stamina as loaded
        self._loaded_resources = {"hp": 0, "fp": 0, "stamina": 0}
        self.inventory = None
        # Stat key -> label, filled while the Stats page is built
        self._stat_labels: dict[str, str] = {}
        self._stats_tracker = FieldTracker(
            self._stats_state, self._stat_labels, self._show_stat
        )
        self._identity_tracker = FieldTracker(var_state({"name": self._name_var}))

    def setup_ui(self) -> None:
        for _ in self.setup_steps():
            pass

    def setup_steps(self):
        """Build the UI in stages; each yield lets the window redraw and handle
        input between stages (gui.py resumes it one stage per turn)."""
        outer = ctk.CTkFrame(self.parent, corner_radius=12)
        outer.pack(fill="both", expand=True, pady=(0, 10))

        header = ctk.CTkFrame(outer, fg_color="transparent")
        header.pack(fill="x", padx=10, pady=(10, 6))
        ctk.CTkLabel(header, text="Character Editor", font=("Inter", 16, "bold")).pack(
            side="left"
        )
        ctk.CTkLabel(header, text="Game data:").pack(side="left", padx=(20, 6))
        ctk.CTkSegmentedButton(
            header, values=list(catalog.SOURCES.values()), variable=self._source_var
        ).pack(side="left")
        # Shown while the Stats banner reports a class or level mismatch
        self._source_warning = ctk.CTkLabel(
            header,
            text="⚠",
            font=("Inter", 18, "bold"),
            text_color=palette.WARNING_TEXT,
        )
        add_tooltip(self._source_warning, "Wrong game data? See the note in Stats.")

        tabs = ctk.CTkTabview(
            outer,
            command=self._on_subtab,
            fg_color=("gray90", "gray20"),
            segmented_button_fg_color=("gray80", "gray35"),
            segmented_button_selected_color=palette.PURPLE,
            segmented_button_unselected_color=("gray70", "gray30"),
        )
        tabs.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self._tabs = tabs
        self._build_stats_tab(tabs.add("Stats"))
        yield
        self._build_identity_tab(tabs.add("Identity"))
        yield
        self._attunement = AttunementSection(ATTUNE_SLOTS)
        self._equip_panel = EquipmentPanel(
            tabs.add("Equipment"), self._attunement.build
        )
        self._attunement.attach(self._equip_panel)
        yield
        yield from self._equip_panel.prebuild(equip_slots())
        from er_save_manager.games.DS3.tabs.inventory import DS3InventoryTab

        self.inventory = DS3InventoryTab(
            tabs.add("Inventory"),
            get_save=self._get_save,
            get_save_path=self._get_save_path,
            show_toast=self._show_toast,
            source_var=self._source_var,
        )
        yield from self.inventory.setup_steps()
        # Set Upgrade can move the weapon level shown in Stats.
        self.inventory.listeners.append(self._refresh_weapon_level)
        # A save or character may have been loaded while the tab was building.
        self.inventory.load_slot(self._current_slot)
        self._register_pages()

    # --- Stats tab ----------------------------------------------------------- #

    def _build_stats_tab(self, parent) -> None:
        frame = ctk.CTkScrollableFrame(parent, fg_color="transparent")
        frame.pack(fill="both", expand=True)
        bind_mousewheel(frame)

        # Packed above the stats only while there is a class or level note
        self._class_banner = ctk.CTkFrame(
            frame,
            corner_radius=8,
            border_width=1,
            border_color=palette.WARNING_TEXT,
            fg_color=palette.WARNING_TINT,
        )
        ctk.CTkLabel(
            self._class_banner,
            text="⚠",
            font=("Inter", 16, "bold"),
            text_color=palette.WARNING_TEXT,
        ).pack(side="left", anchor="n", padx=(10, 6), pady=6)
        self._class_note = ds.wrap_to_width(
            ctk.CTkLabel(
                self._class_banner,
                text="",
                font=("Inter", 12),
                text_color=palette.WARNING_TEXT,
            )
        )
        self._class_note.pack(side="left", fill="x", expand=True, padx=(0, 10), pady=6)

        top = ctk.CTkFrame(frame, fg_color="transparent")
        top.pack(fill="x", pady=5, padx=10)
        self._stats_top = top

        af = ctk.CTkFrame(top, fg_color="transparent")
        af.pack(side="left", fill="both", expand=True, padx=(0, 5))
        ctk.CTkLabel(af, text="Attributes", font=("Inter", 12, "bold")).pack(
            anchor="w", padx=5, pady=(5, 0)
        )
        ag = ctk.CTkFrame(af, fg_color="transparent")
        ag.pack(fill="x", padx=5, pady=5)
        for i, (label, key) in enumerate(
            [
                ("Vigor", "vig"),
                ("Attunement", "atn"),
                ("Endurance", "end"),
                ("Vitality", "vit"),
                ("Strength", "str"),
                ("Dexterity", "dex"),
                ("Intelligence", "int"),
                ("Faith", "fth"),
                ("Luck", "lck"),
            ]
        ):
            self._stat_labels[key] = label
            ctk.CTkLabel(ag, text=f"{label}:").grid(
                row=i, column=0, sticky="w", padx=5, pady=5
            )
            var = tk.StringVar(value="10")
            self._stat_vars[key] = var
            ctk.CTkEntry(ag, textvariable=var, width=120).grid(
                row=i, column=1, padx=5, pady=5
            )

        rf = ctk.CTkFrame(top, fg_color="transparent")
        rf.pack(side="left", fill="both", expand=True, padx=(5, 0))
        ctk.CTkLabel(rf, text="Resources", font=("Inter", 12, "bold")).pack(
            anchor="w", padx=5, pady=(5, 0)
        )
        rg = ctk.CTkFrame(rf, fg_color="transparent")
        rg.pack(fill="x", padx=5, pady=5)
        for i, (label, key) in enumerate(
            [
                ("Level", "level"),
                ("Souls", "souls"),
                ("HP", "hp"),
                ("FP", "fp"),
                ("Stamina", "stamina"),
                ("Weapon level", "weapon_level"),
            ]
        ):
            self._stat_labels[key] = label
            ctk.CTkLabel(rg, text=f"{label}:").grid(
                row=i, column=0, sticky="w", padx=5, pady=5
            )
            var = tk.StringVar(value="0")
            self._stat_vars[key] = var
            # HP, FP and stamina follow vigor, attunement and endurance
            # (written on apply), level follows the class and the attributes,
            # weapon level follows Set Upgrade in the Inventory tab.
            derived = key in ("level", "hp", "fp", "stamina", "weapon_level")
            entry = ctk.CTkEntry(
                rg,
                textvariable=var,
                width=120,
                state="disabled" if derived else "normal",
            )
            entry.grid(row=i, column=1, padx=5, pady=5)
            if key == "weapon_level":
                add_tooltip(
                    entry,
                    "Highest weapon upgrade level reached, used for weapon level "
                    "matchmaking. Weapons that max at +5 count double.",
                )
        row = i + 1
        ctk.CTkLabel(rg, text="Class:").grid(
            row=row, column=0, sticky="w", padx=5, pady=5
        )
        self._class_combo = ctk.CTkComboBox(
            rg,
            variable=self._class_var,
            values=[c.name for c in self._classes()],
            state="readonly",
            width=160,
            command=lambda _v: self._auto_recalc_level(),
        )
        self._class_combo.grid(row=row, column=1, padx=5, pady=5)
        patch_combo_scroll(self._class_combo)
        ctk.CTkLabel(rg, text="Soul memory:").grid(
            row=row + 1, column=0, sticky="w", padx=5, pady=5
        )
        # Total souls gained; the game raises it, the editor only shows it
        self._soul_memory_label = ctk.CTkLabel(rg, text="")
        self._soul_memory_label.grid(row=row + 1, column=1, sticky="w", padx=5, pady=5)

    # --- Identity tab -------------------------------------------------------- #

    def _build_identity_tab(self, parent) -> None:
        frame = ctk.CTkScrollableFrame(parent, fg_color="transparent")
        frame.pack(fill="both", expand=True)
        bind_mousewheel(frame)

        cf = ctk.CTkFrame(frame, fg_color="transparent")
        cf.pack(fill="x", pady=5, padx=10)
        ctk.CTkLabel(cf, text="Character identity", font=("Inter", 12, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=5, pady=(5, 0)
        )
        ctk.CTkLabel(cf, text="Name:").grid(row=1, column=0, sticky="w", padx=5, pady=5)
        ctk.CTkEntry(cf, textvariable=self._name_var, width=200).grid(
            row=1, column=1, padx=5, pady=5, sticky="w"
        )
        ctk.CTkLabel(cf, text="NG+:").grid(row=2, column=0, sticky="w", padx=5, pady=5)
        ng_row = ctk.CTkFrame(cf, fg_color="transparent")
        ng_row.grid(row=2, column=1, padx=5, pady=5, sticky="w")
        ctk.CTkLabel(
            ng_row, textvariable=self._ng_var, font=("Inter", 11, "bold")
        ).pack(side="left")
        ctk.CTkLabel(
            ng_row,
            text="Change it in World State.",
            font=("Inter", 10),
            text_color=("gray40", "gray70"),
        ).pack(side="left", padx=(10, 0))

        ctk.CTkLabel(
            frame,
            text="Name supports up to 16 characters.",
            font=("Inter", 10),
            text_color=("gray40", "gray70"),
        ).pack(anchor="w", padx=15, pady=(4, 0))

    # --- Refresh ------------------------------------------------------------- #

    def refresh(self) -> None:
        # A new save: the loaded character belongs to the old one.
        self.load_slot(-1)

    def load_slot(self, slot_idx: int) -> None:
        """Show the character in slot_idx; -1 or an empty slot clears the tab."""
        save = self._get_save()
        if self.inventory is not None:
            self.inventory.load_slot(slot_idx)
        if (
            save is None
            or not 0 <= slot_idx < len(save.characters)
            or save.characters[slot_idx] is None
        ):
            self._current_slot = -1
            self._clear()
            return
        self._current_slot = slot_idx
        self._populate(slot_idx)

    def _clear(self) -> None:
        self._stats_tracker.clear()
        self._identity_tracker.clear()
        for var in self._stat_vars.values():
            var.set("")
        self._name_var.set("")
        self._ng_var.set(_NG_UNKNOWN)
        self._class_var.set("")
        if hasattr(self, "_soul_memory_label"):
            self._soul_memory_label.configure(text="")
        if hasattr(self, "_class_note"):
            self._set_class_note([])
        self._load_equipment()

    def _populate(self, slot_idx: int) -> None:
        save = self._get_save()
        if save is None:
            return
        char = save.characters[slot_idx]
        if char is None:
            return
        self._fill_stats(char)
        self._fill_identity(char)
        self._load_equipment()

    def _fill_stats(self, char) -> None:
        # Remove traces before writing to avoid premature recalc
        for key in catalog.STAT_KEYS:
            for tid in self._stat_vars[key].trace_info():
                self._stat_vars[key].trace_remove(tid[0], tid[1])

        for key in catalog.STAT_KEYS:
            self._stat_vars[key].set(str(char.get_stat(key)))
        self._stat_vars["level"].set(str(char.level))
        self._loaded_level = char.level
        self._loaded_sum = sum(char.get_stat(k) for k in catalog.STAT_KEYS)

        # Bind traces so any stat change auto-updates the level field
        for key in catalog.STAT_KEYS:
            self._stat_vars[key].trace_add(
                "write", lambda *_: self._auto_recalc_level()
            )
        for key in _RESOURCE_STAT:
            self._stat_vars[key].trace_add(
                "write", lambda *_: self._auto_recalc_resources()
            )
        self._stat_vars["souls"].set(str(char.souls))
        self._soul_memory_label.configure(text=f"{char.soul_memory:,}")
        self._loaded_resources = {
            "hp": char.hp,
            "fp": char.fp,
            "stamina": char.stamina,
        }
        self._stat_vars["hp"].set(str(char.hp))
        self._stat_vars["fp"].set(str(char.fp))
        self._stat_vars["stamina"].set(str(char.stamina))
        self._stat_vars["weapon_level"].set(f"+{char.weapon_level}")
        self._show_loaded_class()
        self._stats_tracker.mark_clean()

    def _refresh_weapon_level(self) -> None:
        char = self.inventory.current_character()
        if char is not None:
            self._stat_vars["weapon_level"].set(f"+{char.weapon_level}")

    def _fill_identity(self, char) -> None:
        self._name_var.set(char.name)
        # NG+ sits behind the slot's offset chain; a broken chain hides it.
        self._ng_var.set(_NG_UNKNOWN if char.layout_error else f"NG+{char.ng_plus}")
        self._identity_tracker.mark_clean()

    def _stats_state(self) -> dict:
        state = var_state(
            {k: self._stat_vars[k] for k in (*catalog.STAT_KEYS, "souls")}
        )()
        # By index: a game data switch shows another name for the same class.
        name = self._class_var.get()
        state["class"] = next(
            (
                i
                for i, c in enumerate(catalog.starting_classes(self._class_source))
                if c.name == name
            ),
            None,
        )
        return state

    # --- Equipment ----------------------------------------------------------- #

    def select(self, name: str) -> None:
        """Show the sub-tab called name."""
        self._tabs.set(name)
        self._on_subtab()

    def _on_subtab(self) -> None:
        # Inventory edits change what the equipment pickers offer.
        panel = getattr(self, "_equip_panel", None)
        if (
            self._tabs.get() == "Equipment"
            and panel is not None
            and not panel.staged
            and not self._attunement.changed()
        ):
            self._load_equipment()

    def _load_equipment(self) -> None:
        panel = getattr(self, "_equip_panel", None)
        if panel is None:
            return
        char = self._loaded_char()
        if char is None:
            panel.load(None)
            return
        error = char.layout_error or char.inventory_error
        if error:
            panel.load(None, f"Equipment cannot be edited: {error}")
            return
        panel.load(DS3EquipAdapter(char, self._source))

    def _reload_equipment_keeping_staged(self) -> None:
        """Reload the equipment page for another game data source and stage
        the same picks and spells again; only their names change."""
        panel = getattr(self, "_equip_panel", None)
        old = panel.adapter if panel is not None else None
        staged = panel.staged if panel is not None else {}
        spells = list(old.spells) if old is not None else None
        self._load_equipment()
        new = panel.adapter if panel is not None else None
        if new is None or old is None or new.char is not old.char:
            return
        new.spells = spells
        for slot_key, choice in staged.items():
            # A pick whose entry is gone keeps its old choice; prepare reports it.
            if choice is not None:
                choice = new.choice_for(choice.key) or choice
            panel._stage(slot_key, choice)
        self._attunement.refresh()

    def _equipment_changes(self) -> int:
        panel = getattr(self, "_equip_panel", None)
        if panel is None or panel.adapter is None:
            return 0
        return len(panel.staged) + (1 if self._attunement.changed() else 0)

    def _equipment_details(self):
        panel = getattr(self, "_equip_panel", None)
        if panel is None or panel.adapter is None:
            return []
        return panel.details() + self._attunement.details()

    def _prepare_equipment(self):
        adapter = self._equip_panel.adapter
        staged = self._equip_panel.staged
        save, slot = self._get_save(), self._current_slot
        if adapter is None or save is None:
            raise StageError("No character loaded.")
        # Inventory edits since the picks were staged can leave a pick
        # pointing at a removed or moved entry.
        try:
            adapter.check(staged)
        except ValueError as exc:
            raise StageError(str(exc)) from None

        def commit() -> None:
            adapter.apply(staged)
            sync_dir_equipment(save, slot)

        return commit

    # --- Class and level ----------------------------------------------------- #

    @property
    def _source(self) -> str:
        label = self._source_var.get()
        return next(k for k, v in catalog.SOURCES.items() if v == label)

    def _classes(self) -> list[catalog.StartingClass]:
        return catalog.starting_classes(self._source)

    def _selected_class(self) -> catalog.StartingClass | None:
        name = self._class_var.get()
        return next((c for c in self._classes() if c.name == name), None)

    def _loaded_char(self):
        save = self._get_save()
        if save is None or self._current_slot < 0:
            return None
        return save.characters[self._current_slot]

    def _on_source_change(self) -> None:
        self._reload_equipment_keeping_staged()
        if not hasattr(self, "_class_combo"):
            self._class_source = self._source
            return
        self._class_combo.configure(values=[c.name for c in self._classes()])
        clean = self._stats_tracker.changes() == 0
        self._show_loaded_class()
        self._auto_recalc_resources()
        self._class_source = self._source
        # The class and level from the other class table are no edit, as on load
        if clean:
            self._stats_tracker.mark_clean()

    def _show_loaded_class(self) -> None:
        """Select the loaded character's class in the current source's table,
        explain any mismatch, and derive the level."""
        char = self._loaded_char()
        if char is None:
            return
        classes = self._classes()
        index = char.starting_class
        notes = []
        if index < len(classes):
            cls = classes[index]
            self._class_var.set(cls.name)
            self._enforce_class_min = all(
                char.get_stat(k) >= v for k, v in cls.stats.items()
            )
            if not self._enforce_class_min:
                notes.append(
                    "Stats are below this class's starting values (wrong game "
                    "data or an edited character), so class minimums are not "
                    "enforced."
                )
            derived = cls.level_for({k: char.get_stat(k) for k in catalog.STAT_KEYS})
            if derived != char.level:
                notes.append(
                    f"The stored level {char.level} does not match the class and "
                    "attributes (wrong game data or an edited level). Apply "
                    f"All writes level {derived}."
                )
        else:
            self._class_var.set("")
            self._enforce_class_min = False
            notes.append(
                f"The character's class (index {index}) is not a "
                f"{self._source_var.get()} class. "
                "Select the game data the character was made with."
            )
        self._set_class_note(notes)
        self._auto_recalc_level()

    def _set_class_note(self, notes: list[str]) -> None:
        """Show the notes in the Stats banner and flag the Game data selector,
        or hide both when there are none."""
        self._class_note.configure(text="\n".join(notes))
        if notes:
            self._class_banner.pack(
                fill="x", padx=10, pady=(8, 0), before=self._stats_top
            )
            self._source_warning.pack(side="left", padx=(8, 0))
        else:
            self._class_banner.pack_forget()
            self._source_warning.pack_forget()

    def _derived_level(self, stats: dict[str, int]) -> int:
        """Class level plus the attribute points above the class base; without
        a class, the loaded level moved by the change in the attribute sum."""
        cls = self._selected_class()
        if cls is not None:
            return cls.level_for(stats)
        return self._loaded_level + sum(stats.values()) - self._loaded_sum

    def _auto_recalc_level(self) -> None:
        """Show the level the attributes give; the loaded level while any
        attribute is not a number from 1 to MAX_STAT."""
        try:
            stats = {k: int(self._stat_vars[k].get()) for k in catalog.STAT_KEYS}
        except ValueError:
            stats = None
        if stats is None or not all(1 <= v <= MAX_STAT for v in stats.values()):
            self._stat_vars["level"].set(str(self._loaded_level))
            return
        self._stat_vars["level"].set(str(self._derived_level(stats)))

    def _resource_values(self, char) -> dict[str, int]:
        """Base max HP, FP and stamina for the entered vigor, attunement and
        endurance plus the equipment bonus; the stored value where the
        attribute is unchanged or not a valid number."""
        values = dict(self._loaded_resources)
        bonus = attunement.resource_bonus(char.equipped_bonus_ids(), self._source)
        for stat, kind in _RESOURCE_STAT.items():
            try:
                v = int(self._stat_vars[stat].get())
            except ValueError:
                continue
            if 1 <= v <= MAX_STAT and v != char.get_stat(stat):
                values[kind] = catalog.base_resource(
                    self._source, kind, v + bonus[stat]
                )
        return values

    def _auto_recalc_resources(self) -> None:
        char = self._loaded_char()
        if char is None:
            return
        for kind, v in self._resource_values(char).items():
            self._stat_vars[kind].set(str(v))

    # --- Pending changes ----------------------------------------------------- #

    def _register_pages(self) -> None:
        if self._register_pending is None:
            return

        def page(name, changes, prepare, discard, details):
            return PendingPage(
                name, changes, prepare, discard, lambda: self._tabs.set(name), details
            )

        self._register_pending(
            page(
                "Stats",
                self._stats_tracker.changes,
                self._prepare_stats,
                lambda: self._refill(self._fill_stats),
                self._stats_tracker.details,
            )
        )
        self._register_pending(
            page(
                "Identity",
                self._identity_tracker.changes,
                self._prepare_identity,
                lambda: self._refill(self._fill_identity),
                self._identity_tracker.details,
            )
        )
        self._register_pending(
            page(
                "Equipment",
                self._equipment_changes,
                self._prepare_equipment,
                self._load_equipment,
                self._equipment_details,
            )
        )

    def _show_stat(self, key, value) -> str:
        """Display text of a Stats value; the class is tracked by index."""
        if key == "class" and value is not None:
            classes = self._classes()
            return classes[value].name if value < len(classes) else str(value)
        return show_value(value)

    def _refill(self, fill) -> None:
        char = self._loaded_char()
        if char is not None:
            fill(char)

    def _prepare_stats(self):
        save, char = self._get_save(), self._loaded_char()
        if char is None:
            raise StageError("No character loaded.")
        slot = self._current_slot
        cls = self._selected_class()
        class_idx = self._classes().index(cls) if cls is not None else None
        try:
            stats = {key: int(self._stat_vars[key].get()) for key in catalog.STAT_KEYS}
            souls = int(self._stat_vars["souls"].get())
        except ValueError:
            raise StageError("Stats and souls must be numbers.") from None
        level = self._derived_level(stats)
        problems = [
            f"{key.upper()} above {MAX_STAT}"
            for key, v in stats.items()
            if v > MAX_STAT
        ]
        if cls is not None and self._enforce_class_min:
            problems += [
                f"{key.upper()} below the {cls.name} minimum of {cls.stats[key]}"
                for key, v in stats.items()
                if v < cls.stats[key]
            ]
        else:
            problems += [f"{key.upper()} below 1" for key, v in stats.items() if v < 1]
        if level < 1:
            problems.append(f"Level must be at least 1 (got {level})")
        if not 0 <= souls <= MAX_SOULS:
            problems.append(f"Souls must be 0-{MAX_SOULS:,}")
        if problems:
            raise StageError("\n".join(problems))

        resources = {
            kind: v
            for kind, v in self._resource_values(char).items()
            if v != self._loaded_resources[kind]
        }

        def commit() -> None:
            for kind, v in resources.items():
                char.set_base_resource(kind, v)
            for key, v in stats.items():
                char.set_stat(key, v)
            char.level = level
            char.souls = souls
            if class_idx is not None:
                char.starting_class = class_idx
            # The load screen reads name and level from its own directory copy.
            _sync_dir_name_level(save, slot, char.name, char.level)

        return commit

    def _prepare_identity(self):
        save, char = self._get_save(), self._loaded_char()
        if char is None:
            raise StageError("No character loaded.")
        slot = self._current_slot
        name = self._name_var.get().strip()
        problem = name_problem(name, NAME_MAX_CHARS)
        if problem:
            raise StageError(problem)

        def commit() -> None:
            char.name = name
            _sync_dir_name_level(save, slot, char.name, char.level)

        return commit
