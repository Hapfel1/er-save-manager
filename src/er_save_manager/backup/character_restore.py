"""Restore one Elden Ring character from a backup into the current save.

The slot and its load screen summary are copied with
CharacterOperations.transfer_slot into the same slot of the save on disk;
every other slot keeps its current data.
"""

from __future__ import annotations

import gzip
import zipfile
from dataclasses import dataclass
from pathlib import Path

from er_save_manager.backup.manager import BackupManager


@dataclass(frozen=True)
class BackupCharacter:
    slot: int
    name: str
    level: int


def _backup_bytes(manager: BackupManager, backup_name: str) -> bytes:
    path = manager.backup_folder / backup_name
    if not path.exists():
        raise FileNotFoundError(f"Backup not found: {backup_name}")
    if backup_name.endswith(".zip"):
        with zipfile.ZipFile(path) as zipf:
            names = zipf.namelist()
            if len(names) == 1:
                return zipf.read(names[0])
            return _folder_bytes(zipf, names)
    if backup_name.endswith(".gz"):
        with gzip.open(path, "rb") as f:
            return f.read()
    return path.read_bytes()


def _folder_bytes(zipf: zipfile.ZipFile, names: list[str]) -> bytes:
    """A Switch 2 or Xbox backup's files joined the way Save.from_file reads the
    save folder."""
    from er_save_manager.games.ps_userdata import (
        SWITCH2,
        XBOX,
        entry_index,
        unpack_entry,
    )
    from er_save_manager.parser.platform import PS_HEADER

    platform = XBOX if entry_index(Path(names[0]).name, XBOX) is not None else SWITCH2
    indexed = {entry_index(Path(n).name, platform): n for n in names}
    if None in indexed or sorted(indexed) != list(range(len(indexed))):
        raise ValueError("The backup holds files of more than one save.")
    return PS_HEADER + b"".join(
        unpack_entry(zipf.read(indexed[i]), platform) for i in sorted(indexed)
    )


def _load_backup(manager: BackupManager, backup_name: str):
    from er_save_manager.parser import Save

    return Save.from_bytes(_backup_bytes(manager, backup_name))


def backup_characters(
    manager: BackupManager, backup_name: str
) -> list[BackupCharacter]:
    """The occupied slots of the backup."""
    save = _load_backup(manager, backup_name)
    return [
        BackupCharacter(i, slot.get_character_name(), slot.get_level())
        for i, slot in enumerate(save.character_slots)
        if not slot.is_empty()
    ]


def restore_character(manager: BackupManager, backup_name: str, slot: int) -> None:
    """Back up the current save, then replace its slot with the backup's."""
    from er_save_manager.parser import Save
    from er_save_manager.transfer.character_ops import CharacterOperations

    source = _load_backup(manager, backup_name)
    if source.character_slots[slot].is_empty():
        raise ValueError(f"Slot {slot + 1} of the backup holds no character.")
    target = Save.from_file(str(manager.save_path))
    manager.create_backup(
        description=f"before_restore_slot_{slot + 1}",
        operation=f"restore_slot_{slot + 1}_{backup_name}",
        save=target,
        keep=(backup_name,),
    )
    CharacterOperations.transfer_slot(source, slot, target, slot)
    target.recalculate_checksums()
    target.to_file(str(manager.save_path))
