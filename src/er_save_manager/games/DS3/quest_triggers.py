"""
Flags that move a DS3 quest on by themselves (format: data/quest_moves.py).

quest_triggers.json "names": labels of flags whose effect a quest step does
not describe.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from functools import cache
from pathlib import Path

from er_save_manager.data.quest_moves import Fix, QuestMoves, leaves

_DATA_FILE = Path(__file__).parent / "data" / "quest_triggers.json"
# Leading digit of talk (7AABxxxx) and one-time reward (5AABxxxx) flags. Other
# flags in a condition are bosses, bonfires or other NPCs' states.
_CLEARABLE = (5, 7)


@cache
def quest_moves() -> QuestMoves:
    return QuestMoves(_DATA_FILE, lambda flag: flag // 10_000_000 in _CLEARABLE)


def trigger_flags() -> Iterator[tuple[int, str, int]]:
    """(flag, NPC, state it is needed for) of every clearable flag."""
    moves = quest_moves()
    for npc, transitions in moves.data["transitions"].items():
        for state, cond in transitions:
            for flag, value in leaves(cond):
                if value and moves.is_clearable(flag):
                    yield flag, npc, state


def trigger_names() -> dict[int, tuple[str, str]]:
    """flag -> (NPC, label) of the flags with a label of their own."""
    names = quest_moves().data["names"]
    return {int(f): (npc, label) for f, (npc, label) in names.items()}


@cache
def quest_fixes() -> dict[int, Fix]:
    """Flag a quest reads -> the boss revival or bonfire edit that clears it."""

    def load(name: str) -> list[dict]:
        return json.loads(_DATA_FILE.with_name(name).read_text(encoding="utf-8"))

    fixes = {}
    for bonfire in load("bonfires.json"):
        fix = Fix(f"Unlight the {bonfire['name']} bonfire", tuple(bonfire["flags"]))
        fixes |= dict.fromkeys(fix.flags, fix)
    for boss in load("bosses.json"):
        flags = (boss["dead_flag"], boss["progress_flag"], *boss["quest_flags"])
        fix = Fix(f"Revive {boss['name']}", tuple(f for f in flags if f), boss=True)
        fixes |= dict.fromkeys(fix.flags, fix)
    return fixes
