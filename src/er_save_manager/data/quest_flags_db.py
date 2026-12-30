"""
Quest progress flag database for Elden Ring NPCs.
Derived from community-translated event flag spreadsheet.

Structure:
    QUEST_FLAGS: dict[str, list[dict]]
    Each NPC maps to a list of quest steps.
    Each step: {description, location, flags: [{id, value}]}
    flags[].value is the target state (0 or 1) for that step to be considered complete.

Data lives in quest_flags.json as rows of [description, location, [[id, value], ...]].
The DS3, DSR and DS2 quest_steps.json tables use the same row format.
"""

import json
from functools import cache
from pathlib import Path

from er_save_manager.data.boss_data import BOSSES
from er_save_manager.data.event_flags_db import get_flag_info
from er_save_manager.data.quest_moves import Fix, QuestMoves

_DATA_FILE = Path(__file__).parent / "quest_flags.json"


def load_quest_table(path: Path) -> dict[str, list[dict]]:
    """NPC -> steps from a quest table file in the row format above."""
    return {
        npc: [
            {
                "description": description,
                "location": location,
                "flags": [{"id": flag_id, "value": value} for flag_id, value in flags],
            }
            for description, location, flags in steps
        ]
        for npc, steps in json.loads(path.read_text(encoding="utf-8")).items()
    }


QUEST_FLAGS: dict[str, list[dict]] = load_quest_table(_DATA_FILE)


def _is_talk_flag(flag: int) -> bool:
    """Map-local flags (AABBnnnn, 10XXYYnnnn, 20XXYYnnnn) from 9000 up are the
    ones dialogue sets."""
    return flag >= 10_000_000 and flag % 10_000 >= 9000


@cache
def er_quest_moves() -> QuestMoves:
    """Steps the Elden Ring map events leave by themselves."""
    return QuestMoves(Path(__file__).parent / "quest_triggers.json", _is_talk_flag)


def er_flag_label(flag: int) -> str:
    info = get_flag_info(flag)
    return info["name"] if info else er_quest_moves().label(flag, QUEST_FLAGS)


@cache
def er_quest_fixes() -> dict[int, Fix]:
    """Boss defeat flag -> its revival, which clears what Boss Respawn does."""
    fixes = {}
    for name, boss in BOSSES.items():
        fix = Fix(f"Revive {name}", tuple(boss["flags"]), boss=True)
        for flag in boss["flags"]:
            if (
                9100 <= flag < 9200
                or flag == 9412  # Radahn
                or (flag >= 10_000_000 and flag % 1000 in (800, 850))
            ):
                fixes[flag] = fix
    return fixes
