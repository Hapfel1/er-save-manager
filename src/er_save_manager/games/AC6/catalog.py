"""
AC6 game data from data/ac6_data.json (built by scripts/build_ac6_data.py)
and the OS tuning chip count the game shows: chips of every cleared arena
fight minus the cost of each level held.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path

_DATA = Path(__file__).parent / "data" / "ac6_data.json"

SLOT_LABELS = {
    "r_arm": "R-Arm Unit",
    "l_arm": "L-Arm Unit",
    "r_back": "R-Back Unit",
    "l_back": "L-Back Unit",
    "head": "Head",
    "core": "Core",
    "arms": "Arms",
    "legs": "Legs",
    "booster": "Booster",
    "fcs": "FCS",
    "generator": "Generator",
    "expansion": "Core Expansion",
}

# Assemble indices of the back unit slots (L, R); an arm unit there is
# carried in the weapon bay
BACK_SLOTS = (10, 11)
ARM_SLOTS = ("l_arm", "r_arm")
# NIGHTFALL: the arena lists it only once every lower arena id is won
FINAL_ARENA = 208
# Flags the garage script sets together with an arena unlock flag:
# 3130 opens OS tuning and the arena in one step (3131 = OS tuning menu), 3151
# also sets menu command flag 3133
ARENA_UNLOCK_WITH = {3130: (3131,), 3151: (3133,)}
# Unlock flags the garage script clears and sets again from story state
ARENA_UNLOCK_RESET = frozenset({6015, 6016, 6017})
# OS tuning "Unlocks: Weapon Bay"; the garage refuses AC data that uses the
# weapon bay while it is locked
WEAPON_BAY_TUNING = 5070


@dataclass(frozen=True)
class TuningNode:
    index: int
    tuning_id: int
    name: str
    costs: tuple[int, ...]

    def spent(self, level: int) -> int:
        return sum(self.costs[:level])

    @property
    def label(self) -> str:
        """Menu text without the per-level value tag the game fills in."""
        if "<?" in self.name:
            return self.name.split(":", 1)[0]
        return self.name


@cache
def data() -> dict:
    return json.loads(_DATA.read_text(encoding="utf-8"))


def _int_keys(name: str) -> dict[int, dict]:
    return {int(k): v for k, v in data()[name].items()}


@cache
def parts() -> dict[int, dict]:
    return _int_keys("parts")


@cache
def missions() -> dict[int, dict]:
    return _int_keys("missions")


@cache
def arena() -> dict[int, dict]:
    return _int_keys("arena")


@cache
def archives() -> dict[int, dict]:
    return _int_keys("archives")


@cache
def goods() -> dict[int, dict]:
    return _int_keys("goods")


@cache
def combat_logs() -> dict[int, dict]:
    return _int_keys("combat_logs")


@cache
def flag_labels() -> dict[int, list[str]]:
    return _int_keys("flags")


@cache
def tuning() -> tuple[TuningNode, ...]:
    return tuple(
        TuningNode(i, n["id"], n["name"], tuple(n["costs"]))
        for i, n in enumerate(data()["os_tuning"])
    )


def chips_earned(arena_cleared: list[int]) -> int:
    table = arena()
    return sum(table.get(a, {}).get("chips", 0) for a in arena_cleared)


def chips_spent(levels: list[int]) -> int:
    return sum(node.spent(levels[node.index]) for node in tuning())


def chips_free(arena_cleared: list[int], levels: list[int]) -> int:
    return chips_earned(arena_cleared) - chips_spent(levels)


def uses_weapon_bay(assemble: list[int]) -> bool:
    table = parts()
    return any(
        i < len(assemble) and table.get(assemble[i], {}).get("slot") in ARM_SLOTS
        for i in BACK_SLOTS
    )


def weapon_bay_unlocked(levels: list[int]) -> bool:
    node = next(n for n in tuning() if n.tuning_id == WEAPON_BAY_TUNING)
    return levels[node.index] > 0


def arena_unlock_flags(arena_id: int) -> tuple[int, ...]:
    """Event flags that make the arena offer arena_id, as the garage sets them."""
    flag = arena()[arena_id].get("flag")
    if flag is None:
        return ()
    return (flag, *ARENA_UNLOCK_WITH.get(flag, ()))


def arena_prerequisites(arena_id: int) -> set[int]:
    """Fights that must be won before arena_id is offered."""
    if arena_id != FINAL_ARENA:
        return set()
    return {aid for aid in arena() if aid < FINAL_ARENA}
