"""Unapplied edits of the DS2 world, event flag, NPC and boss panels.

An action records the wanted state of its rows in the panel's _staged dict
and redraws; the save is changed only by the commit the panel's PendingPage
returns to Apply All. A row staged back to its saved state leaves the dict.

Every action claims the stored values its rows write (save.py claim keys):
staged rows of this and the other pages that write any of them are dropped,
so the newest action decides each value whatever order Apply All commits
the pages in.
"""

from __future__ import annotations

from collections.abc import Callable

from er_save_manager.games.DS2.save import DS2Save
from er_save_manager.ui.pending import Change, PendingPage, StageError, claim

# Appended to the state of a row with an unapplied change
STAGED_MARK = " *"


def marked(text: str, staged: bool) -> str:
    return text + STAGED_MARK if staged else text


class StagedPanel:
    """Base of a panel whose actions wait for Apply All.

    Subclasses set page_name, provide get_save, get_slot_index and refresh(),
    call _init_staging from __init__ and _sync_staged at the start of
    refresh(), call _claim after each action, and implement _row_keys,
    _drop_applied, _commit and staged_details.
    """

    page_name = ""

    def _init_staging(self, register_pending) -> None:
        self._staged: dict = {}
        self._staged_slot = -1
        if register_pending is not None:
            register_pending(
                PendingPage(
                    self.page_name,
                    self.staged_changes,
                    self.prepare_staged,
                    self.discard_staged,
                    details=self.staged_details,
                    claims=self.staged_claims,
                    drop_claims=self.drop_claims,
                )
            )

    def _sync_staged(self) -> DS2Save | None:
        """Drop staged rows of another slot and rows the save already holds
        (after Apply All). Returns the save."""
        save: DS2Save | None = self.get_save()
        slot = self.get_slot_index()
        if save is None or slot != self._staged_slot:
            self._clear_staged()
        self._staged_slot = slot
        if save is not None and self.staged_changes():
            self._drop_applied(save, slot)
        return save

    def _clear_staged(self) -> None:
        self._staged.clear()

    def _drop_applied(self, save: DS2Save, slot: int) -> None:
        raise NotImplementedError

    def _claim_view(self, save: DS2Save, slot: int) -> object:
        """View of the save that _row_keys reads, built once per call."""
        return None

    def _row_keys(self, view, row, value) -> set:
        """Claim keys of what staging row with value writes."""
        raise NotImplementedError

    def _keys_of(self, rows: dict) -> list[tuple[object, set]]:
        save: DS2Save | None = self.get_save()
        if save is None:
            return []
        view = self._claim_view(save, self.get_slot_index())
        return [(row, self._row_keys(view, row, v)) for row, v in rows.items()]

    def staged_claims(self) -> set:
        keys: set = set()
        for _row, row_keys in self._keys_of(self._staged):
            keys |= row_keys
        return keys

    def _drop_rows(self, keys: set, keep=()) -> None:
        """Unstage the rows, other than keep, that write any of keys."""
        for row, row_keys in self._keys_of(self._staged):
            if row not in keep and row_keys & keys:
                del self._staged[row]

    def drop_claims(self, keys: set) -> None:
        self._drop_rows(keys)
        self.refresh()

    def _claim(self, actions: dict) -> None:
        """Claim what an action writes. actions maps each row the action
        staged or returned to its saved state to the value it acted with."""
        keys: set = set()
        for _row, row_keys in self._keys_of(actions):
            keys |= row_keys
        self._drop_rows(keys, keep=actions)
        claim(self.page_name, keys)

    def _commit(self, save: DS2Save, slot: int) -> Callable[[], None]:
        """Validate the staged rows and return the function that writes them
        into the in-memory save."""
        raise NotImplementedError

    def staged_details(self) -> list[Change]:
        raise NotImplementedError

    def staged_changes(self) -> int:
        return len(self._staged) if self.get_save() is not None else 0

    def discard_staged(self) -> None:
        self._clear_staged()
        self.refresh()

    def prepare_staged(self) -> Callable[[], None]:
        save: DS2Save | None = self.get_save()
        slot = self.get_slot_index()
        if save is None or slot < 0:
            raise StageError("No character loaded.")
        reason = save.slot_lock_reason(slot)
        if reason:
            raise StageError(reason)
        return self._commit(save, slot)
