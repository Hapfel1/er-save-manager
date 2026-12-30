"""Wiped character slot detection and recovery sources."""

import shutil
import sys
from datetime import datetime

from er_save_manager.fixes.wiped_slot import (
    SLOT_SIZE,
    RecoverySource,
    extract_copy,
    find_game_backups,
    find_shadow_copies,
    is_wiped_slot,
)
from er_save_manager.parser import Save


def test_zeroed_slot_is_wiped_only_while_active(sanitized_save):
    assert not any(is_wiped_slot(sanitized_save, i) for i in range(10))
    off = sanitized_save.slot_data_offset(0)
    sanitized_save._raw_data[off : off + SLOT_SIZE] = bytes(SLOT_SIZE)
    assert is_wiped_slot(sanitized_save, 0)
    sanitized_save.user_data_10_parsed.profile_summary.active_profiles[0] = False
    assert not is_wiped_slot(sanitized_save, 0)


def test_game_backup_reports_the_character(sanitized_save_path, tmp_path, monkeypatch):
    save_path = tmp_path / sanitized_save_path.name
    shutil.copy(sanitized_save_path, save_path)
    shutil.copy(sanitized_save_path, tmp_path / (save_path.name + ".bak"))
    pgd = Save.from_file(str(save_path)).character_slots[0].player_game_data

    (source,) = find_game_backups(save_path, 0)
    assert source.path.name == save_path.name + ".bak"
    assert source.character == (pgd.character_name, pgd.level)

    monkeypatch.setattr(sys, "platform", "linux")
    assert find_shadow_copies(save_path, 0) == []


def test_extract_copy_writes_next_to_save(tmp_path):
    save_path = tmp_path / "ER0000.sl2"
    save_path.write_bytes(b"current")
    source = RecoverySource(
        "shadow", ("Tarnished", 10), datetime(2026, 10, 1, 9, 5), b"old"
    )
    target = extract_copy(source, save_path)
    assert target == tmp_path / "ER0000 (Previous Version 2026-10-01 09-05).sl2"
    assert target.read_bytes() == b"old"
    assert save_path.read_bytes() == b"current"


def test_launcher_backups_listed_restored_and_scanned(sanitized_save_path, tmp_path):
    import zipfile

    import pytest

    from er_save_manager.backup.manager import BackupManager
    from er_save_manager.fixes.wiped_slot import find_launcher_backup

    save_path = tmp_path / "ER0000.cnv"
    shutil.copy(sanitized_save_path, save_path)
    folder = tmp_path / "ConvergenceBackups"
    folder.mkdir()
    name = "ER0000_Convergence_cnv_09-10-2026_17-53-05.zip"
    with zipfile.ZipFile(folder / name, "w", zipfile.ZIP_DEFLATED) as zipf:
        zipf.write(save_path, arcname=save_path.name)
    with zipfile.ZipFile(
        folder / "ER0000_Convergence_co2_09-10-2026_17-53-05.zip", "w"
    ):
        pass
    pgd = Save.from_file(str(save_path)).character_slots[0].player_game_data

    count, source = find_launcher_backup(save_path, 0)
    assert count == 1
    assert source.character == (pgd.character_name, pgd.level)
    assert source.modified == datetime(2026, 10, 9, 17, 53, 5)

    manager = BackupManager(save_path)
    (entry,) = manager.list_backups()
    assert entry.filename == name and entry.source
    assert manager.get_backups_to_prune(keep_count=0) == []
    with pytest.raises(ValueError):
        manager.delete_backup(name)

    save_path.write_bytes(b"broken")
    manager.restore_backup(name)
    assert save_path.read_bytes() == sanitized_save_path.read_bytes()
    assert (folder / name).exists()
    assert BackupManager(tmp_path / "ER0000.sl2").list_backups() == []
