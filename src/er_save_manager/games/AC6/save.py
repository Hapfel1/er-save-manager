"""
AC6 save file (one game per file, no character slots).

USER_DATA000 GameDataMan holds the progress sections used here:

  MissionAchieve  u32 n, n x (u32 mission id, u8 rank), then u32 0 and
                  u32 m, m x (u32 id, u8). Rank 0-4 = D-S, 0xFF = none.
                  A mission is listed once the game has offered it.
  NpcArena        u32 n, n x u32 cleared arena id
  PartsToken      u32 n, n x (u32 combat log id, u8 state)
  ClearInfo       u32

USER_DATA000 Event is the event flag bitfield: flag n is bit 7 - n % 8 of
byte n // 8.
"""

from __future__ import annotations

import struct
from pathlib import Path

from er_save_manager.own_writes import atomic_write

from .container import Container, ContainerError, Section
from .designs import AC_DATA_ENTRIES, EMBLEM_ENTRY, DesignList, EmblemList
from .player import PlayerData

RANK_LABELS = {0: "D", 1: "C", 2: "B", 3: "A", 4: "S"}
NO_RANK = 0xFF
_MISSION = struct.Struct("<IB")
_TOKEN = struct.Struct("<IB")
COMBAT_LOG_COLLECTED = 2
# Unlock section table indices: offered arena fights (UnlockParam_NpAcArena)
# and granted OST chips (UnlockParam_OsPoint, the won fights)
UNLOCK_ARENA = 3
UNLOCK_OS_POINT = 7


class AC6Save:
    def __init__(self, raw: bytes) -> None:
        self.container = Container(raw)
        self._game = self.container.entries[0]
        self._pgd = self._find("GameDataMan/PlayerGameData")
        self.player = PlayerData(bytes(self._pgd.data))

    @classmethod
    def from_file(cls, path: str | Path) -> AC6Save:
        return cls(Path(path).read_bytes())

    def _find(self, path: str) -> Section:
        sec = self._game.find(path)
        if sec is None or sec.data is None:
            raise ContainerError(f"USER_DATA000 has no {path}")
        return sec

    def _changed(self) -> None:
        self._game.dirty = True

    # Missions

    def mission_ranks(self) -> dict[int, int]:
        """Mission id -> rank (NO_RANK when played without a rank)."""
        data = self._find("GameDataMan/MissionAchieve").data
        (n,) = struct.unpack_from("<I", data, 0)
        return dict(_MISSION.unpack_from(data, 4 + i * _MISSION.size) for i in range(n))

    def training_missions(self) -> list[int]:
        """Training mission ids, held in their own list after the cleared
        missions: u32, u32 count, then (u32 id, u8) rows."""
        data = self._find("GameDataMan/MissionAchieve").data
        (n,) = struct.unpack_from("<I", data, 0)
        tail = 4 + n * _MISSION.size
        if len(data) < tail + 8:
            return []
        (count,) = struct.unpack_from("<I", data, tail + 4)
        return [
            _MISSION.unpack_from(data, tail + 8 + i * _MISSION.size)[0]
            for i in range(count)
        ]

    def set_mission_rank(self, mission_id: int, rank: int) -> None:
        """Set the best rank; a mission missing from the cleared list is
        added to it."""
        if rank != NO_RANK and rank not in RANK_LABELS:
            raise ValueError(f"rank {rank} out of range")
        if mission_id in self.training_missions():
            raise ValueError(f"mission {mission_id} is a training mission")
        sec = self._find("GameDataMan/MissionAchieve")
        data = sec.data
        (n,) = struct.unpack_from("<I", data, 0)
        for i in range(n):
            off = 4 + i * _MISSION.size
            if _MISSION.unpack_from(data, off)[0] == mission_id:
                data[off + 4] = rank
                self._changed()
                return
        # The game adds a row, kept sorted by id, the first time a mission is
        # cleared; the training list after the rows stays as it is
        ranks = self.mission_ranks()
        ranks[mission_id] = rank
        rows = b"".join(_MISSION.pack(m, ranks[m]) for m in sorted(ranks))
        tail = bytes(data[4 + n * _MISSION.size :])
        sec.data = bytearray(struct.pack("<I", len(ranks)) + rows + tail)
        self._changed()

    @property
    def clear_count(self) -> int:
        """Finished playthroughs (ClearInfo)."""
        return struct.unpack_from("<I", self._find("GameDataMan/ClearInfo").data)[0]

    def set_clear_count(self, count: int) -> None:
        struct.pack_into("<I", self._find("GameDataMan/ClearInfo").data, 0, count)
        self._changed()

    # Arena and combat logs

    def arena_cleared(self) -> list[int]:
        data = self._find("GameDataMan/NpcArena").data
        (n,) = struct.unpack_from("<I", data, 0)
        return list(struct.unpack_from(f"<{n}I", data, 4))

    def set_arena_cleared(self, arena_ids) -> None:
        """Write the won fights: u32 count, then the arena ids ascending.
        The granted OST chip rows (UnlockParam_OsPoint, one per won fight)
        follow the list, and a won fight counts as offered."""
        ids = sorted(set(arena_ids))
        sec = self._find("GameDataMan/NpcArena")
        sec.data = bytearray(struct.pack(f"<I{len(ids)}I", len(ids), *ids))
        tables = self.unlock_tables()
        tables[UNLOCK_OS_POINT] = ids
        tables[UNLOCK_ARENA] = sorted({*tables[UNLOCK_ARENA], *ids})
        self._set_unlock_tables(tables)
        self._changed()

    def offer_arena(self, arena_ids) -> None:
        """Record fights as offered (UnlockParam_NpAcArena rows)."""
        tables = self.unlock_tables()
        tables[UNLOCK_ARENA] = sorted({*tables[UNLOCK_ARENA], *arena_ids})
        self._set_unlock_tables(tables)
        self._changed()

    def unlock_tables(self) -> list[list[int]]:
        """Granted UnlockParam rows, one id list per unlock table: u32 table
        count, then per table u32 count and the row ids."""
        data = self._find("GameDataMan/Unlock").data
        (count,) = struct.unpack_from("<I", data, 0)
        tables, pos = [], 4
        for _ in range(count):
            (n,) = struct.unpack_from("<I", data, pos)
            tables.append(list(struct.unpack_from(f"<{n}I", data, pos + 4)))
            pos += 4 + 4 * n
        if pos != len(data) or count <= UNLOCK_OS_POINT:
            raise ContainerError("Unlock section does not match its tables")
        return tables

    def _set_unlock_tables(self, tables: list[list[int]]) -> None:
        out = struct.pack("<I", len(tables))
        for ids in tables:
            out += struct.pack(f"<I{len(ids)}I", len(ids), *ids)
        self._find("GameDataMan/Unlock").data = bytearray(out)

    def combat_logs(self) -> dict[int, int]:
        data = self._find("GameDataMan/PartsToken").data
        (n,) = struct.unpack_from("<I", data, 0)
        return dict(_TOKEN.unpack_from(data, 4 + i * _TOKEN.size) for i in range(n))

    def add_combat_log(self, log_id: int) -> bool:
        """Insert a collected log, keeping the list sorted by id as the game
        does; False when the save has it already."""
        sec = self._find("GameDataMan/PartsToken")
        logs = self.combat_logs()
        if log_id in logs:
            return False
        logs[log_id] = COMBAT_LOG_COLLECTED
        rows = b"".join(_TOKEN.pack(k, logs[k]) for k in sorted(logs))
        sec.data = bytearray(struct.pack("<I", len(logs)) + rows)
        self._changed()
        return True

    # Event flags

    def flag_count(self) -> int:
        return len(self._find("Event").data) * 8

    def get_flag(self, flag: int) -> bool:
        """Raises ValueError for ids past the Event bitfield."""
        data = self._find("Event").data
        if not 0 <= flag < len(data) * 8:
            raise ValueError(f"flag {flag} is not stored in the save")
        return bool(data[flag // 8] >> (7 - flag % 8) & 1)

    def set_flag(self, flag: int, state: bool) -> None:
        data = self._find("Event").data
        if not 0 <= flag < len(data) * 8:
            raise ValueError(f"flag {flag} is not stored in the save")
        bit = 1 << (7 - flag % 8)
        data[flag // 8] = data[flag // 8] | bit if state else data[flag // 8] & ~bit
        self._changed()

    # AC data and emblems

    def ac_data(self, page: int) -> DesignList:
        """AC data page 1-4."""
        return DesignList(self.container.entries[AC_DATA_ENTRIES[page]])

    def emblems(self) -> EmblemList:
        return EmblemList(self.container.entries[EMBLEM_ENTRY])

    # Writing

    def mark_player_changed(self) -> None:
        self._changed()

    def to_bytes(self) -> bytes:
        if self._game.dirty:
            self._pgd.data = bytearray(self.player.to_bytes())
        return self.container.to_bytes()

    def save_to_file(self, path: str | Path) -> None:
        atomic_write(Path(path), self.to_bytes(), loaded=True)
