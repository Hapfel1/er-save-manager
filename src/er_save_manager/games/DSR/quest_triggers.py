"""What moves a DSR quest on by itself (format: data/quest_moves.py)."""

from __future__ import annotations

from functools import cache
from pathlib import Path

from er_save_manager.data.quest_moves import QuestMoves

_DATA_FILE = Path(__file__).parent / "data" / "quest_triggers.json"


def _is_talk_flag(flag: int) -> bool:
    """Dialogue sets the map flags 1AABB580-1AABB699. Other flags in a
    condition are bosses, doors, items or other NPCs' states."""
    return flag >= 11_000_000 and 580 <= flag % 1000 < 700


@cache
def quest_moves() -> QuestMoves:
    return QuestMoves(_DATA_FILE, _is_talk_flag)
