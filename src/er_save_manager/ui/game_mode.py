"""What loads and writes do while the game runs, from the "game_running_mode"
setting.

WAIT shows the Close <game> First dialog. READ_ONLY loads the save and
disables edits until the game closes. SKIP allows edits, which the game keeps
only while it sits at the title screen with no character loaded: a loaded
character is held in memory and written back over the file.
"""

from __future__ import annotations

from er_save_manager import own_writes

WAIT = "wait"
READ_ONLY = "read_only"
SKIP = "skip"
MODES = (WAIT, READ_ONLY, SKIP)

# Name of the running game while edits are disabled, else None
_read_only: str | None = None


def mode() -> str:
    from er_save_manager.ui.settings import get_settings

    value = get_settings().get("game_running_mode", WAIT)
    return value if value in MODES else WAIT


def set_mode(value: str) -> None:
    from er_save_manager.ui.settings import get_settings

    if value != READ_ONLY:
        set_read_only(None)
    get_settings().set("game_running_mode", value)


def read_only_game() -> str | None:
    """Name of the running game while edits are disabled, else None."""
    return _read_only


def read_only_message(game_name: str) -> str:
    return f"{game_name} is running, edits are disabled."


def set_read_only(game_name: str | None) -> None:
    """Disable edits while game_name runs; None turns them back on."""
    global _read_only
    _read_only = game_name
    own_writes.block_loaded_writes(read_only_message(game_name) if game_name else None)


def _running(process_name: str) -> bool:
    from er_save_manager.backup.process_monitor import _is_process_running

    return bool(process_name) and _is_process_running(process_name)


def blocks_load(parent, process_name: str, game_name: str) -> bool:
    """True when a load must stop because the game runs and the user
    cancelled the Close <game> First dialog."""
    current = mode()
    if current == SKIP:
        return False
    if not _running(process_name):
        # A read-only state left by another game's save does not apply here
        set_read_only(None)
        return False
    if current == READ_ONLY:
        set_read_only(game_name)
        return False
    from er_save_manager.ui.dialogs.game_running import wait_for_game_close

    result = wait_for_game_close(parent, game_name, process_name, load=True)
    if result == READ_ONLY:
        set_mode(READ_ONLY)
        set_read_only(game_name)
    elif result == SKIP:
        set_mode(SKIP)
    return result is None


def blocks_write(parent, process_name: str, game_name: str) -> bool:
    """True when a write must be skipped because the game runs: the user
    cancelled the dialog, or kept edits disabled in read-only mode."""
    current = mode()
    if current == SKIP:
        return False
    if not _running(process_name):
        set_read_only(None)
        return False
    from er_save_manager.ui.dialogs import game_running

    if current == READ_ONLY:
        set_read_only(game_name)
        if not game_running.edits_disabled(parent, game_name):
            return True
        set_mode(SKIP)
        return False
    result = game_running.wait_for_game_close(parent, game_name, process_name)
    if result == SKIP:
        set_mode(SKIP)
    return result is None
