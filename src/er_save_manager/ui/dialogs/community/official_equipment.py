"""Equipment step of an official character: the shared equipment panel over
the character, with the starting class's gear staged."""

from __future__ import annotations

import json
import tkinter as tk
from collections.abc import Callable, Hashable
from functools import cache

import customtkinter as ctk

from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui.editors.ds_equipment import (
    EquipChoice,
    EquipmentPanel,
    EquipSlot,
)

# official_class_gear.json slot names to each game's equip slot keys
_ER_HANDS = {
    "right1": "right_hand_armament1",
    "right2": "right_hand_armament2",
    "right3": "right_hand_armament3",
    "left1": "left_hand_armament1",
    "left2": "left_hand_armament2",
    "left3": "left_hand_armament3",
}
SLOT_KEYS: dict[str, dict[str, Hashable]] = {
    "er": {
        **_ER_HANDS,
        "head": "head",
        "chest": "chest",
        "hands": "arms",
        "legs": "legs",
    },
    # DS3 and DSR equip slots: hands alternate left, right; armor follows
    "ds3": {
        "right1": 1,
        "right2": 3,
        "right3": 5,
        "left1": 0,
        "left2": 2,
        "left3": 4,
        "head": 12,
        "chest": 13,
        "hands": 14,
        "legs": 15,
    },
    "ds1": {
        "right1": 1,
        "right2": 3,
        "left1": 0,
        "left2": 2,
        "head": 8,
        "chest": 9,
        "hands": 10,
        "legs": 11,
    },
    "ds2": {
        "right1": ("weapons", 1),
        "right2": ("weapons", 3),
        "right3": ("weapons", 5),
        "left1": ("weapons", 0),
        "left2": ("weapons", 2),
        "left3": ("weapons", 4),
        "head": ("armor", 0),
        "chest": ("armor", 1),
        "hands": ("armor", 2),
        "legs": ("armor", 3),
    },
}


@cache
def _class_gear() -> dict:
    from importlib.resources import files

    path = files("er_save_manager.data") / "official_class_gear.json"
    return json.loads(path.read_text(encoding="utf-8"))


def class_gear(game: str, class_id: int) -> dict[Hashable, int]:
    """{slot key: item id} the class starts with, empty when unknown."""
    gear = _class_gear().get(game, {}).get(str(class_id), {})
    keys = SLOT_KEYS[game]
    return {keys[name]: item for name, item in gear.items() if name in keys}


def stage_defaults(
    panel: EquipmentPanel,
    game: str,
    gear: dict[Hashable, int],
    item_id: Callable[[Hashable], int | None],
) -> None:
    """Stage the closest carried match of each gear item: the same id, else
    the lowest id of the item at another upgrade or infusion. Hand and armor
    slots without a carried gear item are emptied where the slot allows it;
    nothing is staged when the class gear is unknown."""
    adapter = panel.adapter
    if not gear:
        return
    for slot_key in SLOT_KEYS[game].values():
        try:
            panel.stage(slot_key, adapter.clear_choice(slot_key))
        except ValueError:
            pass
    used: set[Hashable] = set()
    for slot_key, want in gear.items():
        best = None
        for choice in adapter.choices(slot_key):
            if choice.key in used:
                continue
            have = item_id(choice.key)
            if have is None:
                continue
            rank = (
                0
                if have == want
                else 1
                if have // 10_000 == want // 10_000 and have > want
                else None
            )
            if rank is not None and (best is None or (rank, have) < best[0]):
                best = ((rank, have), choice)
        if best is not None:
            used.add(best[1].key)
            panel.stage(slot_key, best[1])


def choose_equipment(
    parent,
    game: str,
    adapter,
    gear: dict[Hashable, int],
    item_id: Callable[[Hashable], int | None],
    confirm_text: str,
    cancel_text: str,
) -> dict | None:
    """Staged picks after the player confirms, None on cancel."""
    result: list[dict | None] = [None]
    dialog = ds.create(parent, "Choose Equipment")
    main = ctk.CTkFrame(dialog, fg_color="transparent")
    main.pack(fill=tk.BOTH, expand=True, padx=20, pady=16)
    ctk.CTkLabel(
        main,
        text="The starting class's gear is picked. Click a slot to pick "
        "another item the character carries.",
        font=ds.SMALL,
        text_color=ds.INFO,
        anchor="w",
        justify=tk.LEFT,
        wraplength=860,
    ).pack(fill=tk.X, pady=(0, 8))
    holder = ctk.CTkFrame(main, fg_color="transparent", height=420, width=900)
    holder.pack(fill=tk.BOTH, expand=True)
    holder.pack_propagate(False)
    panel = EquipmentPanel(holder)
    panel.load(adapter)
    stage_defaults(panel, game, gear, item_id)

    def confirm() -> None:
        result[0] = panel.staged
        dialog.destroy()

    ds.button_row(
        main,
        [
            {"text": confirm_text, "command": confirm, "width": 150},
            {"text": cancel_text, "command": dialog.destroy, "primary": False},
        ],
    )
    dialog.bind("<Escape>", lambda _e: dialog.destroy())
    ds.finish(dialog, parent, min_width=940)
    dialog.wait_window()
    return result[0]


# ------------------------------------------------------------------ ER ----
_ER_LABELS = {
    "right_hand_armament1": ("Right hand 1", "Weapons"),
    "right_hand_armament2": ("Right hand 2", "Weapons"),
    "right_hand_armament3": ("Right hand 3", "Weapons"),
    "left_hand_armament1": ("Left hand 1", "Weapons"),
    "left_hand_armament2": ("Left hand 2", "Weapons"),
    "left_hand_armament3": ("Left hand 3", "Weapons"),
    "head": ("Head", "Armor"),
    "chest": ("Chest", "Armor"),
    "arms": ("Arms", "Armor"),
    "legs": ("Legs", "Armor"),
}
# gaitem handle prefix per slot kind
_ER_WEAPON_HANDLE = 0x80000000
_ER_ARMOR_HANDLE = 0x90000000
_ER_ARMOR_ID = 0x10000000


class ERGearAdapter:
    """Weapon and armor slots of an ER character slot, over held items.
    Choice keys are (item id without category bits, gaitem handle)."""

    def __init__(self, save, slot_idx: int, seamless: bool) -> None:
        from er_save_manager.ui.editors import equipment_editor as ee

        self.save = save
        self.slot_idx = slot_idx
        slot = save.character_slots[slot_idx]
        held = {it.gaitem_handle for it in slot.inventory_held.common_items}
        cnv = bool(getattr(save, "is_convergence", False))
        self._choices: dict[str, list[EquipChoice]] = {}
        for key in _ER_LABELS:
            weapon = key in _ER_HANDS.values()
            owned = ee._owned_gaitem_items(
                slot,
                _ER_WEAPON_HANDLE if weapon else _ER_ARMOR_HANDLE,
                set(ee._SLOT_CATS[key]),
                key,
                cnv,
                seamless,
            )
            self._choices[key] = [
                EquipChoice(
                    (raw, handle),
                    name,
                    category,
                    lambda k=key, r=raw: ee._resolve_icon(k, r, cnv),
                )
                for raw, handle, name, category in owned
                if handle in held
            ]

    def slots(self) -> list[EquipSlot]:
        return [EquipSlot(k, label, group) for k, (label, group) in _ER_LABELS.items()]

    def current(self, slot_key: Hashable) -> EquipChoice | None:
        slot = self.save.character_slots[self.slot_idx]
        handle = getattr(slot.equipped_items_gaitem_handle, slot_key, 0)
        return next((c for c in self._choices[slot_key] if c.key[1] == handle), None)

    def choices(self, slot_key: Hashable) -> list[EquipChoice]:
        return list(self._choices[slot_key])

    def clear_choice(self, slot_key: Hashable) -> EquipChoice | None:
        return None

    def shared(self, choice_key: Hashable) -> bool:
        return False

    def apply(self, staged: dict) -> None:
        from er_save_manager.parser import equip_ops
        from er_save_manager.ui.editors.equipment_editor import _find_equip_index

        if isinstance(self.save._raw_data, bytes):
            self.save._raw_data = bytearray(self.save._raw_data)
        # The game fills an empty armor slot with a held bare entry
        bare = {}
        for key, choice in staged.items():
            slot = self.save.character_slots[self.slot_idx]
            if choice is None and key in equip_ops.ARMOR_PLACEHOLDERS:
                if not equip_ops.empty_form(slot, key)[2]:
                    bare[key] = equip_ops.add_bare(self.save, self.slot_idx, key)
        slot = self.save.character_slots[self.slot_idx]
        for key, choice in staged.items():
            if choice is None:
                raw, mirror, handle = equip_ops.empty_form(
                    slot, key, bare.get(key) or 0
                )
                if key in equip_ops.ARMOR_PLACEHOLDERS and not handle:
                    continue
            else:
                raw, handle = choice.key
                mirror = raw if key in _ER_HANDS.values() else raw | _ER_ARMOR_ID
            setattr(slot.equipped_items_item_id, key, raw)
            setattr(slot.equipped_armaments_and_items, key, mirror)
            setattr(slot.equipped_items_gaitem_handle, key, handle)
            index = slot.equipped_items_equip_index
            setattr(index, key, _find_equip_index(slot, handle, getattr(index, key)))
        equip_ops._patch_equipment(self.save, self.slot_idx, slot)


# --------------------------------------------------------------- flows ----
def _ds_adapter(game: str, char):
    """(adapter, item id of a choice key) over a DS character."""
    if game == "ds3":
        from er_save_manager.games.DS3.tabs.equipment import DS3EquipAdapter

        adapter = DS3EquipAdapter(char, "vanilla")

        def item_id(key):
            entry = adapter._by_key.get(key)
            return None if entry is None else entry.item_id & 0x0FFFFFFF

        return adapter, item_id
    if game == "ds1":
        from er_save_manager.games.DSR.equipment_tab import DSREquipAdapter

        return DSREquipAdapter(char), lambda key: key[1]
    from er_save_manager.games.DS2.equipment_tab import DS2EquipAdapter

    return DS2EquipAdapter(char), lambda key: key[1]


def equip_file(parent, game: str, path, class_id: int) -> bool:
    """Let the player pick the equipment of a downloaded DS character file
    and write it in. False when the player cancels the import."""
    from er_save_manager.transfer.official import read_file_char, write_file_char

    char, rest = read_file_char(game, path)
    adapter, item_id = _ds_adapter(game, char)
    staged = choose_equipment(
        parent, game, adapter, class_gear(game, class_id), item_id, "Import", "Cancel"
    )
    if staged is None:
        return False
    adapter.apply(staged)
    write_file_char(game, path, char, rest)
    return True


def equip_er_slot(parent, save, slot_idx: int, class_id: int, seamless: bool) -> bool:
    """Let the player pick the weapons and armor of an imported ER character.
    False when the player keeps the file's equipment."""
    adapter = ERGearAdapter(save, slot_idx, seamless)
    staged = choose_equipment(
        parent,
        "er",
        adapter,
        class_gear("er", class_id),
        lambda key: key[0],
        "Equip",
        "Keep Current",
    )
    if not staged:
        return False
    adapter.apply(staged)
    return True
