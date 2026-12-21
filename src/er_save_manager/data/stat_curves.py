"""Base max HP, FP and stamina for an attribute value.

CalcCorrectGraph rows 100 (HP from Vigor), 101 (FP from Mind) and 104
(stamina from Endurance) of regulation.bin. Stage s spans stage[s] to
stage[s + 1]; the value grows from grow[s] to grow[s + 1] along t ** adj[s]
for adj > 0 and 1 - (1 - t) ** -adj[s] for adj < 0, truncated to an integer.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

_CURVES = {
    "hp": ((1, 25, 40, 60, 99), (300, 800, 1450, 1900, 2100), (1.5, 1.1, -1.2, -1.2)),
    "fp": ((1, 15, 35, 60, 99), (50, 95, 200, 350, 450), (1.0, 1.0, -1.2, 1.0)),
    "sp": ((1, 15, 30, 50, 99), (80, 105, 130, 155, 170), (1.0, 1.0, 1.0, 1.0)),
}


def base_resource(kind: str, value: int) -> int:
    """Base max for kind "hp" (Vigor), "fp" (Mind) or "sp" (Endurance)."""
    stage, grow, adj = _CURVES[kind]
    s = next((i for i in range(3) if value <= stage[i + 1]), 3)
    t = min(max((value - stage[s]) / (stage[s + 1] - stage[s]), 0.0), 1.0)
    if adj[s] > 0:
        t = t ** adj[s]
    elif adj[s] < 0:
        t = 1 - (1 - t) ** -adj[s]
    return int(grow[s] + (grow[s + 1] - grow[s]) * t)


_TALISMAN_SLOTS = ("talisman1", "talisman2", "talisman3", "talisman4")
_ARMOR_SLOTS = ("head", "chest", "arms", "legs")
_ID_MASK = 0x0FFFFFFF
# Attribute each resource follows, as named in PlayerGameData
RESOURCE_STATS = {"hp": "vigor", "fp": "mind", "sp": "endurance"}


@cache
def _bonus_items(convergence: bool) -> dict:
    path = Path(__file__).parent / "equip_stat_bonus.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["convergence" if convergence else "vanilla"]


def equipment_bonus(item_ids, convergence: bool = False) -> dict[str, int]:
    """Vigor, Mind and Endurance that equipped talismans and armor add, from
    an EquippedItemsItemIds. The game stores base max HP, FP and stamina for
    the attribute plus this bonus.

    equip_stat_bonus.json holds, per regulation, the talismans
    (EquipParamAccessory refId) and armor (EquipParamProtector
    residentSpEffectId*) whose SpEffect has addLifeForceStatus,
    addWillpowerStatus or addEndureStatus."""
    items = _bonus_items(convergence)
    out = dict.fromkeys(RESOURCE_STATS.values(), 0)
    for group, slots in (("talismans", _TALISMAN_SLOTS), ("armor", _ARMOR_SLOTS)):
        for slot in slots:
            item = getattr(item_ids, slot) & _ID_MASK
            for stat, value in items[group].get(str(item), {}).items():
                out[stat] += value
    return out
