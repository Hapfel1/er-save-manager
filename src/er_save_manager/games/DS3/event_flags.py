"""
Names of DS3 event flags, built from the data files the other DS3 tabs use.

bosses.json: dead flag, story progress flag and boss bonfire flag.
bonfires.json: lit flags, one per world state of the bonfire's map.
npcs.json: the common NPC state range (alive, hostile, provoked, dead). The
area is that of the NPC's first quest step, else that of its first map in
chr_bits (map mAA_BB uses flag range 1AAB).
quest_steps.json: a quest flag is named after the first step that sets it.
quest_triggers.json: a talk or reward flag is named after the first quest step
that needs it.
item_pickups.json: one-time item flags (ItemLotParam getItemFlagId) with their
items. Flags of a map (5AABxxxx) are pickups and drops there, the others are
rewards of NPCs, bosses and covenants.
Playthrough flags 50-56: the one-hot lap flags the NG+ counter keeps in step.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from er_save_manager.games.DS3.quest_triggers import trigger_flags, trigger_names

_DATA_DIR = Path(__file__).parent / "data"

# Lap flag of NG (50) to NG+6 and later (56)
_LAP_FLAGS = range(50, 57)
# 5AABxxxx: flag // 10000 minus this is the map's flag range 1AAB
_PICKUP_TO_MAP = 4000


@dataclass(frozen=True)
class FlagInfo:
    category: str
    area: str
    label: str


def _load(name: str):
    return json.loads((_DATA_DIR / name).read_text(encoding="utf-8"))


def _npc_area(npc: dict, steps, range_areas: dict[int, str]) -> str:
    if steps:
        return steps[0][1]
    for bits in npc["chr_bits"]:
        map_name = bits["map"]
        area = range_areas.get(1000 + int(map_name[1:3]) * 10 + int(map_name[4:6]))
        if area:
            return area
    return ""


@cache
def flag_infos() -> dict[int, FlagInfo]:
    """Flag id -> name, for every flag the data files name."""
    infos: dict[int, FlagInfo] = {}

    def add(flag, category: str, area: str, label: str) -> None:
        if flag and flag not in infos:
            infos[flag] = FlagInfo(category, area, label)

    for lap in _LAP_FLAGS:
        n = lap - _LAP_FLAGS[0]
        cycle = "NG" if n == 0 else f"NG+{n}" + (" and later" if lap == 56 else "")
        add(lap, "Playthrough", "", f"Current playthrough is {cycle}")

    for boss in _load("bosses.json"):
        area, name = boss["area"], boss["name"]
        add(boss["dead_flag"], "Boss", area, f"{name} defeated")
        add(boss.get("progress_flag"), "Boss", area, f"{name} defeated (story)")
        for flag in boss["quest_flags"]:
            add(flag, "Boss", area, f"{name} defeated (quests)")

    for bonfire in _load("bonfires.json"):
        flags = bonfire["flags"]
        for i, flag in enumerate(flags):
            state = f" (world state {i + 1})" if len(flags) > 1 else ""
            add(flag, "Bonfire", bonfire["area"], f"{bonfire['name']} lit{state}")

    for boss in _load("bosses.json"):
        add(
            boss.get("bonfire_flag"),
            "Bonfire",
            boss["area"],
            f"{boss['name']} bonfire lit",
        )

    quests = _load("quest_steps.json")
    range_areas = {
        flag // 10000: bonfire["area"]
        for bonfire in _load("bonfires.json")
        for flag in bonfire["flags"]
    }
    for npc in _load("npcs.json"):
        name, alive = npc["name"], npc["alive_flag"]
        area = _npc_area(npc, quests.get(name), range_areas)
        add(alive, "NPC", area, f"{name}: alive")
        add(alive + 1, "NPC", area, f"{name}: hostile")
        add(alive + 2, "NPC", area, f"{name}: hostile (provoked)")
        add(npc["dead_flag"], "NPC", area, f"{name}: dead")

    for npc, steps in quests.items():
        for step, area, states in steps:
            for flag, value in states:
                if value:
                    add(flag, "Quest", area, f"{npc}: {step}")

    for flag, (npc, label) in trigger_names().items():
        add(flag, "Quest trigger", quests[npc][0][1], f"{npc}: {label}")
    for flag, npc, state in trigger_flags():
        info = infos[state]
        step = info.label.removeprefix(f"{npc}: ")
        add(flag, "Quest trigger", info.area, f'{npc}: needed for "{step}"')

    for key, items in _load("item_pickups.json").items():
        flag = int(key)
        area = range_areas.get(flag // 10000 - _PICKUP_TO_MAP)
        add(flag, "Item pickup" if area else "Reward", area or "", items)

    return infos
