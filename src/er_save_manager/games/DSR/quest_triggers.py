"""What moves a DSR quest on by itself (format: data/quest_moves.py)."""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

from er_save_manager.data.quest_moves import Fix, QuestMoves
from er_save_manager.games.DSR.world_flags import DOORS

_DATA_FILE = Path(__file__).parent / "data" / "quest_triggers.json"


def _is_talk_flag(flag: int) -> bool:
    """Dialogue sets the map flags 1AABB580-1AABB699. Other flags in a
    condition are bosses, doors, items or other NPCs' states."""
    return flag >= 11_000_000 and 580 <= flag % 1000 < 700


@cache
def quest_moves() -> QuestMoves:
    return QuestMoves(_DATA_FILE, _is_talk_flag)


@cache
def quest_fixes() -> dict[int, Fix]:
    """Flag a quest reads -> the boss revival or door edit that clears it."""
    names = json.loads(
        _DATA_FILE.with_name("dsr_named_flags.json").read_text(encoding="utf-8")
    )
    fixes = {}
    for door in DOORS:
        fix = Fix(f"Close the door: {door.label} ({door.area})", door.flags)
        fixes |= dict.fromkeys(fix.flags, fix)
    for boss in names["boss_kills"]:
        if boss.get("accessible", True):
            fixes[boss["id"]] = Fix(f"Revive {boss['name']}", (boss["id"],), boss=True)
    return fixes
