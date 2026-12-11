"""Dark Souls Remastered (ds1), Dark Souls II (ds2) and Dark Souls III (ds3)
adapters for the community browser.

DS appearances belong to a character, so presets are read from and written
to character slots. Both write paths go through the main window: an
appearance is staged on the game's Appearance page and written by Apply
All, a character file through the Character Management tab's import, so
each keeps that tab's checks, backup and reload.
"""

from __future__ import annotations

import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from er_save_manager import community_fetch
from er_save_manager.transfer import official
from er_save_manager.ui.dialogs.community.appearance import AppearanceAdapter
from er_save_manager.ui.dialogs.community.characters import CharacterAdapter
from er_save_manager.ui.messagebox import CTkMessageBox
from er_save_manager.ui.pending import guard_before_write
from er_save_manager.ui.progress_dialog import ProgressDialog
from er_save_manager.ui.toast import notify


@dataclass
class DSHost:
    """What the DS adapters need from the main window."""

    get_save: Callable[[], Any]
    get_save_path: Callable[[], str | None]
    # Stage the appearance on the Appearance page of slot and Apply All
    apply_appearance: Callable[[int, Any], bool]
    # Character Management tab with import_file(path, slot, parent) -> bool
    character_tab: Any


# ---------------------------------------------------------------- per game ----
class _Game:
    """Save access of one DS game."""

    game = ""
    title = ""
    file_suffix = ""
    stat_names: list[str] = []

    @staticmethod
    def appearance_class():
        raise NotImplementedError

    def character(self, save, slot: int):
        """Character in slot, None when the slot is empty."""
        return save.characters[slot]

    def export(self, save, slot: int, path: Path) -> None:
        raise NotImplementedError

    def metadata(self, save, slot: int) -> dict[str, Any]:
        raise NotImplementedError


class _DSR(_Game):
    game = "ds1"
    title = "Dark Souls Remastered"
    file_suffix = ".dsrc"
    stat_names = [
        "vitality",
        "attunement",
        "endurance",
        "strength",
        "dexterity",
        "resistance",
        "intelligence",
        "faith",
    ]
    _keys = ("vit", "atn", "end", "str", "dex", "res", "int", "fth")

    @staticmethod
    def appearance_class():
        from er_save_manager.games.DSR.appearance import Appearance

        return Appearance

    def export(self, save, slot: int, path: Path) -> None:
        from er_save_manager.games.DSR import character_ops

        character_ops.export_character(save, slot, path)

    def metadata(self, save, slot: int) -> dict[str, Any]:
        from er_save_manager.games.DSR.save import DSRClass
        from er_save_manager.ui.character_list import format_playtime

        char = save.characters[slot]
        cls = int(char.player_class)
        try:
            class_name = DSRClass(cls).name
        except ValueError:
            class_name = f"Class {cls}"
        return {
            "game": self.game,
            "level": char.level,
            "class": class_name,
            # Stored 0 = Type B, 1 = Type A
            "body_type": "Type A" if char.body_type == 1 else "Type B",
            "stats": {
                name: char.get_stat(key)
                for name, key in zip(self.stat_names, self._keys, strict=True)
            },
            "ng_plus": char.ng_plus,
            "playtime": format_playtime(char.play_seconds),
            "playtime_seconds": int(char.play_seconds),
        }


class _DS2(_Game):
    game = "ds2"
    title = "Dark Souls II"
    file_suffix = ".ds2c"
    stat_names = [
        "vigor",
        "endurance",
        "vitality",
        "attunement",
        "strength",
        "dexterity",
        "adaptability",
        "intelligence",
        "faith",
    ]

    @staticmethod
    def appearance_class():
        from er_save_manager.games.DS2.appearance import Appearance

        return Appearance

    def character(self, save, slot: int):
        # Slots never created in game keep a junk name; only created ones count
        from er_save_manager.games.DS2.save import SlotState

        if save.slot_state(slot) is not SlotState.CHARACTER:
            return None
        return save.characters[slot]

    def export(self, save, slot: int, path: Path) -> None:
        from er_save_manager.games.DS2.character_ops import DS2CharacterOperations

        DS2CharacterOperations.export_character(save, slot, str(path))

    def metadata(self, save, slot: int) -> dict[str, Any]:
        from er_save_manager.games.DS2.character_ops import DS2CharacterOperations
        from er_save_manager.ui.character_list import format_playtime

        meta = DS2CharacterOperations.extract_character_metadata(save, slot)
        seconds = save.slot_play_seconds(slot)
        out = {
            "game": self.game,
            "level": meta["level"],
            "class": save.characters[slot].starting_class_name or "Unknown",
            "stats": meta["stats"],
            "ng_plus": meta["ng_plus"],
        }
        if seconds is not None:
            out["playtime"] = format_playtime(seconds)
            out["playtime_seconds"] = int(seconds)
        return out


class _DS3(_Game):
    game = "ds3"
    title = "Dark Souls III"
    file_suffix = ".ds3c"
    stat_names = [
        "vigor",
        "attunement",
        "endurance",
        "vitality",
        "strength",
        "dexterity",
        "intelligence",
        "faith",
        "luck",
    ]
    _keys = ("vig", "atn", "end", "vit", "str", "dex", "int", "fth", "lck")

    @staticmethod
    def appearance_class():
        from er_save_manager.games.DS3.appearance import Appearance

        return Appearance

    def export(self, save, slot: int, path: Path) -> None:
        from er_save_manager.games.DS3 import character_ops

        character_ops.export_character(save, slot, path)

    def metadata(self, save, slot: int) -> dict[str, Any]:
        from er_save_manager.games.DS3 import catalog
        from er_save_manager.games.DS3.appearance import BODY_TYPES
        from er_save_manager.ui.character_list import format_playtime

        char = save.characters[slot]
        classes = catalog.starting_classes("vanilla")
        cls = char.starting_class
        return {
            "game": self.game,
            "level": char.level,
            "class": classes[cls].name if cls < len(classes) else f"Class {cls}",
            "body_type": BODY_TYPES[char.body_type],
            "stats": {
                name: char.get_stat(key)
                for name, key in zip(self.stat_names, self._keys, strict=True)
            },
            "ng_plus": char.ng_plus,
            "playtime": format_playtime(char.play_time_ms / 1000),
            "playtime_seconds": char.play_time_ms // 1000,
        }


GAMES: dict[str, _Game] = {g.game: g for g in (_DSR(), _DS2(), _DS3())}


def _slot_labels(spec: _Game, save) -> list[str]:
    if save is None:
        return []
    labels = []
    for i in range(len(save.characters)):
        char = spec.character(save, i)
        labels.append(f"{i + 1} - {char.name if char is not None else 'Empty'}")
    return labels


# ---------------------------------------------------------------- appearance ----
class DSAppearanceAdapter(AppearanceAdapter):
    slot_radios = False
    target_label = "Character:"
    target_width = 190
    apply_text = "Apply to Character"
    contribute_slot_title = "1) Select character"
    slot_hint = "The appearance of this character is shared"
    filter_values = ["Type A", "Type B"]
    reads_body_type = True
    contribute_tags = [
        "cosplay",
        "original",
        "fantasy",
        "realistic",
        "meme",
        "elder",
        "young",
    ]

    def __init__(self, host: DSHost, game: str):
        self.game = game
        self.spec = GAMES[game]
        self.host = host
        self.window_title = f"Community Appearance Presets - {self.spec.title}"
        super().__init__(None)

    def slot_labels(self) -> list[str]:
        return _slot_labels(self.spec, self.host.get_save())

    def save_loaded(self) -> bool:
        return self.host.get_save() is not None

    def read_slot(self, slot: int) -> dict[str, Any] | None:
        char = self.spec.character(self.host.get_save(), slot)
        if char is None:
            return None
        return self.spec.appearance_class().from_character(char).to_json()

    def appearance_problem(self, appearance: Any) -> str | None:
        try:
            self.spec.appearance_class().from_json(appearance)
        except ValueError as exc:
            return str(exc)
        return None

    def apply_prompt(self, name: str, slot: int) -> str:
        label = self.slot_labels()[slot].split(" - ", 1)[1]
        return (
            f"Apply '{name}' to {label} (slot {slot + 1})?\n\n"
            "The character's appearance is replaced. A backup is made first."
        )

    def applied_text(self, name: str, slot: int) -> str:
        return f"Applied '{name}' to slot {slot + 1}."

    def write_slot(self, appearance: dict[str, Any], slot: int) -> bool:
        if self.spec.character(self.host.get_save(), slot) is None:
            CTkMessageBox.showerror(
                "Apply Failed", f"Slot {slot + 1} is empty.", parent=self.dialog
            )
            return False
        app = self.spec.appearance_class().from_json(appearance)
        return self.host.apply_appearance(slot, app)


# ---------------------------------------------------------------- characters ----
class DSCharacterAdapter(CharacterAdapter):
    def __init__(self, host: DSHost, game: str):
        self.game = game
        self.spec = GAMES[game]
        self.host = host
        self.stat_names = self.spec.stat_names
        self.file_url_field = "file_url"
        self.file_suffix = self.spec.file_suffix
        self.window_title = f"Community Character Library - {self.spec.title}"
        super().__init__(host.character_tab, host.get_save())

    def save_path(self) -> str:
        return str(self.host.get_save_path() or "")

    def slot_display_names(self) -> list[str]:
        labels = _slot_labels(self.spec, self.host.get_save())
        return labels or ["1"]

    def slot_is_empty(self, slot: int) -> bool:
        return self.spec.character(self.host.get_save(), slot) is None

    def slot_character_name(self, slot: int) -> str:
        char = self.spec.character(self.host.get_save(), slot)
        return char.name if char is not None else ""

    def extract_metadata(self, slot: int) -> dict[str, Any]:
        return self.spec.metadata(self.host.get_save(), slot)

    def export_character(self, slot: int, path: Path) -> None:
        self.spec.export(self.host.get_save(), slot, path)

    def import_to_slot(self, character=None, slot: int | None = None) -> None:
        """Download, then import through the Character Management tab."""
        if not guard_before_write("import the character"):
            return
        character = character or self.browser.current
        if not character:
            notify(self.dialog, "Select a character to import", "warning")
            return
        if self.host.get_save() is None:
            notify(
                self.dialog, "No save file loaded. Load a save file first.", "warning"
            )
            return
        char_id = character["id"]
        target_slot = self.target_slot_var.get() - 1 if slot is None else slot
        options = None
        if character.get("official"):
            options = self.ask_official(character)
            if options is None:
                return
        progress = ProgressDialog(
            self.dialog,
            "Importing Character",
            f"Downloading '{character.get('name', 'Unnamed')}'...",
        )

        def download():
            error = None
            path = None
            try:
                url = (
                    official.file_url(character, self.file_url_field, options)
                    if options is not None
                    else character.get(self.file_url_field)
                )
                if not url:
                    raise ValueError("The entry has no character file")
                temp_dir = Path(tempfile.gettempdir()) / "er_character_downloads"
                temp_dir.mkdir(exist_ok=True)
                path = temp_dir / (
                    f"{self.game}_{community_fetch.safe_id(char_id)}{self.file_suffix}"
                )
                if not self.manager.stream_character_download(char_id, url, path):
                    raise RuntimeError("Failed to download the character file")
                if options is not None:
                    official.apply_file(self.game, path, options)
            except Exception as exc:
                error = str(exc)
            self.dialog.after(0, lambda: finish(path, error))

        def finish(path, error):
            progress.close()
            if error:
                CTkMessageBox.showerror(
                    "Import Failed",
                    f"Failed to import character:\n{error}",
                    parent=self.dialog,
                )
                return
            try:
                if options is not None and not self._equip_official(path, options):
                    return
                imported = self.host.character_tab.import_file(
                    path, target_slot, parent=self.dialog
                )
            finally:
                path.unlink(missing_ok=True)
            if not imported:
                return
            self.metrics.record_download(self.metrics_id(char_id))
            self.browser.update_metrics(char_id)
            self.save_file = self.host.get_save()
            self.refresh_slot_names()
            if self.browser.current and self.browser.current.get("id") == char_id:
                self.browser.preview(self.browser.current)

        threading.Thread(target=download, daemon=True).start()

    def _equip_official(self, path: Path, options) -> bool:
        """Equipment step of an official character, False when cancelled."""
        from er_save_manager.ui.dialogs.community.official_equipment import (
            equip_file,
        )

        try:
            return equip_file(self.dialog, self.game, path, options.class_id)
        except ValueError as exc:
            CTkMessageBox.showerror(
                "Equipment Not Set",
                f"The equipment could not be written:\n{exc}",
                parent=self.dialog,
            )
            return False
