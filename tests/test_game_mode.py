"""Tests for the game running mode: setting migration, read-only write block
and the load/write checks without dialogs."""

from __future__ import annotations

import json

import pytest

from er_save_manager import own_writes
from er_save_manager.ui import game_mode
from er_save_manager.ui.settings import Settings


@pytest.fixture
def settings(tmp_path, monkeypatch):
    current = Settings(tmp_path / "settings.json")
    monkeypatch.setattr("er_save_manager.ui.settings.get_settings", lambda: current)
    yield current
    game_mode.set_read_only(None)
    own_writes.record_load(None, None)


def test_old_skip_switch_migrates(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"skip_game_running_check": True}))
    assert Settings(path).get("game_running_mode") == game_mode.SKIP
    path.write_text(json.dumps({"skip_game_running_check": False}))
    assert Settings(path).get("game_running_mode") == game_mode.WAIT


def test_read_only_blocks_only_the_loaded_save(settings, tmp_path, monkeypatch):
    save = tmp_path / "ER0000.sl2"
    other = tmp_path / "ER0000.sl2.bak"
    save.write_bytes(b"a")
    own_writes.record_load(save, own_writes.file_signature(save))
    monkeypatch.setattr(game_mode, "_running", lambda name: True)
    game_mode.set_mode(game_mode.READ_ONLY)

    assert not game_mode.blocks_load(None, "eldenring.exe", "Elden Ring")
    assert game_mode.read_only_game() == "Elden Ring"
    with pytest.raises(own_writes.SaveWriteError, match="edits are disabled"):
        own_writes.atomic_write(save, b"b", loaded=True)
    own_writes.atomic_write(other, b"b")

    # Loading a save of a game that does not run clears the state
    monkeypatch.setattr(game_mode, "_running", lambda name: name == "eldenring.exe")
    assert not game_mode.blocks_load(None, "darksoulsiii.exe", "Dark Souls III")
    assert game_mode.read_only_game() is None
    own_writes.atomic_write(save, b"b", loaded=True)
    monkeypatch.setattr(game_mode, "_running", lambda name: True)

    game_mode.set_mode(game_mode.SKIP)
    assert game_mode.read_only_game() is None
    assert not game_mode.blocks_write(None, "eldenring.exe", "Elden Ring")
    own_writes.atomic_write(save, b"c", loaded=True)
    assert save.read_bytes() == b"c"
