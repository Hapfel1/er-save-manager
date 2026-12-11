"""Character kind: CharacterAdapter and the Elden Ring game adapter."""

from __future__ import annotations

import contextlib
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from typing import Any

import customtkinter as ctk

from er_save_manager import community_fetch
from er_save_manager.character_manager import CharacterManager
from er_save_manager.character_metrics import CharacterMetrics
from er_save_manager.transfer import official
from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui.dialogs.community.adapter import BrowserAdapter
from er_save_manager.ui.dialogs.community_dialogs import (
    github_notice,
    show_submission_link,
    terms_check,
)
from er_save_manager.ui.messagebox import CTkMessageBox
from er_save_manager.ui.pending import guard_before_write
from er_save_manager.ui.progress_dialog import ProgressDialog
from er_save_manager.ui.toast import notify
from er_save_manager.ui.utils import bind_mousewheel, pick_file

try:
    from PIL import Image

    HAS_PIL = True
except ImportError:
    HAS_PIL = False


def _settings_path() -> Path:
    return Path.home() / ".er-save-manager" / "data" / "settings.json"


def _ng_text(character: dict[str, Any], hide_ng: bool) -> str:
    """ " (NG+n)" suffix from ng_level or ng_plus; hide_ng drops a plain "NG"."""
    ng_level = character.get("ng_level")
    if ng_level and not (hide_ng and ng_level == "NG"):
        return f" ({ng_level})"
    ng_plus = character.get("ng_plus", 0)
    return f" (NG+{ng_plus})" if ng_plus > 0 else ""


SEAMLESS = "Seamless Co-op"
MODS_MAX, MOD_NAME_MAX = 8, 40
OFFICIAL_TAB = "100% Characters"
OFFICIAL_INTRO = (
    "A character with every item of the game, ready to play. You pick the "
    "name, class, appearance and attributes when you create it, and whether "
    "the bosses are already beaten."
)


def entry_mods(character: dict[str, Any]) -> list[str]:
    """Mods an index entry or its metadata lists."""
    mods = character.get("mods")
    if not isinstance(mods, list):
        return []
    return [m for m in mods if isinstance(m, str) and m]


def parse_mods(text: str, seamless: bool) -> list[str]:
    """Mod list of a submission: Seamless Co-op first for a .co2 save, then
    the typed names, without duplicates."""
    mods = [SEAMLESS] if seamless else []
    for name in text.split(","):
        name = " ".join(name.split())[:MOD_NAME_MAX]
        if name and name.lower() not in {m.lower() for m in mods}:
            mods.append(name)
    return mods[:MODS_MAX]


class CharacterAdapter(BrowserAdapter):
    """Character files: stats preview, import into a slot, contribute a slot."""

    window_title = "Community Character Library"
    browse_tab_name = "Browse Characters"
    contribute_tab_name = "Contribute Character"
    browse_title = "Browse Community Characters"
    noun_title = "Character"
    noun_plural = "characters"
    unnamed = "Unnamed"

    filter_values = ["Vanilla", SEAMLESS, "Other mods"]
    filter_width = 150
    sort_values = ["Recent", "Likes", "Downloads", "Name", "Level"]
    cell_height = 214
    icon_size = 128
    panel_width = 500

    progress_title = "Loading Characters"
    progress_text = "Fetching characters from GitHub..."
    status_empty = "No characters found"
    status_no_match = "No characters found"
    status_error = "Failed to load characters: {}"
    error_in_red = True

    created_field = "created_at"
    like_field = "likes"
    kind = "character"

    # Game data
    num_slots = 10
    stat_names: list[str] = []
    file_url_field = ""
    file_suffix = ""

    def __init__(self, character_tab, save_file):
        self.character_tab = character_tab
        self.save_file = save_file
        self.manager = CharacterManager(self.game)
        self.metrics = CharacterMetrics(_settings_path())
        self.face_image_path: str | None = None
        self.body_image_path: str | None = None
        self.preview_image_path: str | None = None

    # ---------------------- Game hooks ----------------------
    def slot_display_names(self) -> list[str]:
        """ "<n> - <name>" per character slot of the loaded save."""
        raise NotImplementedError

    def slot_is_empty(self, slot: int) -> bool:
        raise NotImplementedError

    def slot_character_name(self, slot: int) -> str:
        raise NotImplementedError

    def extract_metadata(self, slot: int) -> dict[str, Any]:
        """Index metadata for a submission of the character in slot."""
        raise NotImplementedError

    def export_character(self, slot: int, path: Path) -> None:
        raise NotImplementedError

    def import_character(self, slot: int, path: Path) -> str:
        """Write the character file into slot, return the character name."""
        raise NotImplementedError

    def save_path(self) -> str:
        """Path of the loaded save; a .co2 file means Seamless Co-op."""
        return ""

    def card_tags(self, character: dict[str, Any]) -> list[str]:
        """Short labels for the grid card (DLC, mods)."""
        mods = entry_mods(character)
        return [", ".join(mods)] if mods else []

    def notes(self, character: dict[str, Any]) -> list[tuple[str, str]]:
        """(text, color) lines shown under the preview and in the import prompt."""
        notes = []
        mods = entry_mods(character)
        if mods:
            notes.append((f"Made with mods: {', '.join(mods)}", ds.WARNING))
        return notes

    def official_supported(self) -> bool:
        from er_save_manager.ui.dialogs.community.official import SPECS

        return self.game in SPECS

    def build_contribute_extra(self, parent) -> None:
        """Game-specific fields above the submit button."""

    def contribute_ready(self) -> None:
        """Called once the contribute tab, submit button included, is packed."""

    def contribute_metadata(self, metadata: dict[str, Any]) -> None:
        """Add the game-specific contribute fields to metadata."""

    # ---------------------- Index ----------------------
    def fetch_entries(self) -> list[dict[str, Any]]:
        """Community entries, plus the index's official list where this game
        has an options dialog for it."""
        index = self.manager.fetch_index(force_refresh=True)
        entries = [
            c for c in index.get("characters", []) if isinstance(c.get("id"), str)
        ]
        if self.official_supported():
            seen = {c["id"] for c in entries}
            entries += [
                {**c, "official": True}
                for c in index.get("official", [])
                if isinstance(c, dict)
                and isinstance(c.get("id"), str)
                and c["id"] not in seen
            ]
        return entries

    def matches(self, entry: dict[str, Any], search: str, filter_value: str) -> bool:
        if search:
            searchable = (
                entry.get("name", "").lower()
                + entry.get("author", "").lower()
                + " ".join(entry.get("tags", [])).lower()
            )
            if search not in searchable:
                return False
        # Official entries have their own tab
        if entry.get("official"):
            return False
        mods = entry_mods(entry)
        if filter_value == "Vanilla":
            return not mods
        if filter_value == SEAMLESS:
            return SEAMLESS in mods
        if filter_value == "Other mods":
            return any(m != SEAMLESS for m in mods)
        return True

    def sort_key(self, mode: str, entry: dict[str, Any]):
        if mode == "Level":
            return entry.get("level", 0)
        return super().sort_key(mode, entry)

    def card_text(self, character: dict[str, Any]) -> str:
        lines = [
            character.get("name", "Unnamed"),
            f"Level {character.get('level', '?')} • "
            f"{character.get('class', 'Unknown')}{_ng_text(character, True)}",
        ]
        tags = self.card_tags(character)
        if tags:
            lines.append(" • ".join(tags))
        lines.append(self.browser.metrics_label_text(character))
        return "\n".join(lines)

    def load_thumbnail(self, character: dict[str, Any]):
        char_id = character["id"]
        screenshots = character.get("screenshots", {})
        if isinstance(screenshots, dict):
            thumbnail_url = screenshots.get("thumbnail_url")
            face_url = screenshots.get("face_url")
        else:
            thumbnail_url = character.get("thumbnail_url")
            face_url = None
        path = None
        if thumbnail_url:
            path = self.manager.download_thumbnail(char_id, thumbnail_url)
        if (not path or not path.exists()) and face_url:
            path = self.manager.download_thumbnail(char_id, face_url)
        if path and path.exists():
            img = Image.open(path)
            img.load()
            return img
        return None

    # ---------------------- Browse tab ----------------------
    def build_preview_panel(self, panel) -> None:
        slot_frame = ctk.CTkFrame(panel, fg_color="transparent")
        slot_frame.pack(side=ctk.BOTTOM, fill=ctk.X, padx=12, pady=12)
        ctk.CTkLabel(slot_frame, text="Target slot:", font=ds.FONT).pack(
            side=ctk.LEFT, padx=(0, 8)
        )
        self.target_slot_var = tk.IntVar(value=1)
        slot_names = self.slot_display_names()
        self.target_slot_combo = ctk.CTkComboBox(
            slot_frame,
            values=slot_names,
            width=190,
            font=ds.FONT,
            dropdown_font=ds.FONT,
            state="readonly",
            command=lambda v: self.target_slot_var.set(int(v.split(" - ")[0])),
        )
        self.target_slot_combo.set(slot_names[0])
        self.target_slot_combo.pack(side=tk.LEFT)
        ds.button(slot_frame, "Download & Import", self.import_to_slot, width=150).pack(
            side=ctk.RIGHT
        )

        preview_scroll = ctk.CTkScrollableFrame(panel, fg_color="transparent")
        preview_scroll.pack(fill=ctk.BOTH, expand=True, padx=4, pady=(6, 0))
        bind_mousewheel(preview_scroll)

        self.preview_area = ctk.CTkFrame(preview_scroll, fg_color="transparent")
        self.preview_area.pack(fill=ctk.X, padx=6)
        ctk.CTkLabel(
            self.preview_area,
            text="Select a character to preview it.",
            font=ds.FONT,
            text_color=ds.MUTED,
        ).pack(pady=40)

        self.details_frame = ctk.CTkFrame(preview_scroll, fg_color="transparent")
        self.details_frame.pack(fill=ctk.X, padx=6, pady=(0, 6))

    def refresh_slot_names(self) -> None:
        slot_names = self.slot_display_names()
        for combo in (
            getattr(self, "target_slot_combo", None),
            getattr(self, "contrib_slot_combo", None),
            getattr(self, "official_slot_combo", None),
        ):
            if combo is not None:
                combo.configure(values=slot_names)
                combo.set(slot_names[0])

    def render_preview(self, character: dict[str, Any]) -> None:
        """Fill the preview panel; metadata not cached yet loads in the background."""
        char_id = character.get("id")
        metadata_url = character.get("metadata_url")
        cached = (
            self.manager.get_cached_metadata(char_id)
            if char_id and metadata_url
            else None
        )
        if cached:
            character = {**character, **cached}
        self.browser.current = character

        if char_id and metadata_url and not cached:

            def fetch_and_rerender():
                metadata = self.manager.download_metadata(char_id, metadata_url)
                current = self.browser.current
                if metadata and current and current.get("id") == char_id:
                    self.dialog.after(
                        0, lambda: self.render_preview({**current, **metadata})
                    )

            threading.Thread(target=fetch_and_rerender, daemon=True).start()

        for widget in self.preview_area.winfo_children():
            widget.destroy()
        for widget in self.details_frame.winfo_children():
            widget.destroy()

        ctk.CTkLabel(
            self.preview_area,
            text=character.get("name", "Unnamed"),
            font=ds.TITLE_LARGE,
            anchor="w",
        ).pack(fill=ctk.X, pady=(4, 0))
        ctk.CTkLabel(
            self.preview_area,
            text=f"by {character.get('author', 'Unknown')}",
            font=ds.SMALL,
            text_color=ds.MUTED,
            anchor="w",
        ).pack(fill=ctk.X, pady=(0, 10))

        if HAS_PIL:
            self._show_screenshots(character)

        ctk.CTkLabel(
            self.details_frame,
            text=f"Level {character.get('level', '?')} "
            f"{character.get('class', 'Unknown')}{_ng_text(character, False)}",
            font=ds.TITLE,
            anchor="w",
        ).pack(fill=ctk.X)

        playtime = character.get("playtime")
        if playtime:
            ctk.CTkLabel(
                self.details_frame,
                text=f"Playtime: {playtime}",
                font=ds.SMALL,
                text_color=ds.MUTED,
                anchor="w",
            ).pack(fill=ctk.X)

        self.render_details(character)

        description = character.get("description", "")
        if description:
            ctk.CTkLabel(
                self.details_frame, text="Description:", font=ds.BOLD, anchor="w"
            ).pack(fill=ctk.X, pady=(10, 2))
            ctk.CTkLabel(
                self.details_frame,
                text=description,
                font=ds.FONT,
                wraplength=440,
                justify=ctk.LEFT,
                anchor="w",
            ).pack(fill=ctk.X)

        tags = character.get("tags", [])
        if tags:
            ctk.CTkLabel(
                self.details_frame,
                text=f"Tags: {', '.join(tags)}",
                font=ds.SMALL,
                text_color=ds.MUTED,
                anchor="w",
                wraplength=440,
                justify=ctk.LEFT,
            ).pack(fill=ctk.X, pady=(10, 0))

        notes = self.notes(character)
        if notes:
            box = ds.box(self.details_frame, pady=(12, 0))
            for i, (text, color) in enumerate(notes):
                ctk.CTkLabel(
                    box, text=text, font=ds.FONT, text_color=color, anchor="w"
                ).pack(
                    fill=ctk.X,
                    padx=12,
                    pady=(8 if i == 0 else 1, 8 if i == len(notes) - 1 else 1),
                )

        self.browser.add_metrics_row(self.details_frame, character, pady=(12, 6))

    def section(self, title: str) -> ctk.CTkFrame:
        ctk.CTkLabel(self.details_frame, text=title, font=ds.BOLD, anchor="w").pack(
            fill=ctk.X, pady=(10, 0)
        )
        return ds.box(self.details_frame, pady=(4, 0))

    @staticmethod
    def value_grid(box, pairs, cols) -> None:
        rows = (len(pairs) + cols - 1) // cols
        for i, (name, value) in enumerate(pairs):
            row, col = divmod(i, cols)
            pady = (8 if row == 0 else 1, 8 if row == rows - 1 else 1)
            ctk.CTkLabel(
                box, text=name, font=ds.FONT, text_color=ds.MUTED, anchor="w"
            ).grid(row=row, column=col * 2, sticky="w", padx=(12, 6), pady=pady)
            ctk.CTkLabel(box, text=str(value), font=ds.BOLD, anchor="w").grid(
                row=row, column=col * 2 + 1, sticky="w", padx=(0, 12), pady=pady
            )

    @staticmethod
    def bullets(box, lines) -> None:
        for i, text in enumerate(lines):
            ctk.CTkLabel(
                box,
                text=text,
                font=ds.FONT,
                anchor="w",
                justify=ctk.LEFT,
                wraplength=420,
            ).pack(
                fill=ctk.X,
                padx=12,
                pady=(8 if i == 0 else 1, 8 if i == len(lines) - 1 else 1),
            )

    def render_details(self, character: dict[str, Any]) -> None:
        """Attribute, resource, progression and equipment sections."""
        stats = character.get("stats", {})
        if stats and self.stat_names:
            self.value_grid(
                self.section("Attributes"),
                [
                    (f"{stat.capitalize()[:3]}:", stats.get(stat, 0))
                    for stat in self.stat_names
                ],
                4,
            )

        resources = [
            (name, value)
            for name, value in (
                ("HP:", character.get("max_hp")),
                ("FP:", character.get("max_fp")),
                ("Stamina:", character.get("max_stamina")),
            )
            if value
        ]
        if resources:
            self.value_grid(self.section("Max Resources:"), resources, 3)

        progression = []
        if character.get("ng_level"):
            progression.append(("Playthrough:", character["ng_level"]))
        if character.get("bosses_defeated") is not None:
            progression.append(("Bosses Defeated:", character["bosses_defeated"]))
        if character.get("graces_unlocked") is not None:
            progression.append(("Graces Unlocked:", character["graces_unlocked"]))
        if progression:
            self.value_grid(self.section("Progression:"), progression, 1)

        self.render_extra_details(character)

        equipment = character.get("equipment", {})
        if equipment and isinstance(equipment, dict):
            lines = [
                f"• {slot_name.replace('_', ' ').title()}: {item.get('name', 'Unknown')}"
                for slot_name, item in equipment.items()
                if isinstance(item, dict) and item.get("name")
            ]
            if lines:
                self.bullets(self.section("Equipment:"), lines)

    def render_extra_details(self, character: dict[str, Any]) -> None:
        """Game-specific sections between Progression and Equipment."""

    def _show_screenshots(self, character: dict[str, Any]) -> None:
        char_id = character["id"]
        screenshots = character.get("screenshots") or {}
        face_url = screenshots.get("face_url")
        body_url = screenshots.get("body_url")
        if not (face_url or body_url):
            return
        container = ctk.CTkFrame(self.preview_area, fg_color="transparent")
        container.pack(pady=(0, 10))
        for url, suffix, text in (
            (face_url, "_face", "Loading face..."),
            (body_url, "_body", "Loading body..."),
        ):
            if not url:
                continue
            label = ctk.CTkLabel(
                container, text=text, font=ds.SMALL, text_color=ds.MUTED
            )
            label.pack(side=ctk.LEFT, padx=4)
            self._load_screenshot(char_id, url, label, suffix, (220, 220))

    def _load_screenshot(
        self, char_id: str, url: str, label, suffix: str, size: tuple[int, int]
    ) -> None:
        """Download and decode off the main thread, then set the label image."""

        def work():
            path = self.manager.download_screenshot(char_id, url, suffix)
            if not path or not path.exists():
                self.dialog.after(0, lambda: label.configure(text="No image"))
                return
            try:
                img = Image.open(path)
                img.thumbnail(size, Image.Resampling.LANCZOS)
                ctk_img = ctk.CTkImage(img, size=img.size)

                def apply():
                    with contextlib.suppress(Exception):
                        label.configure(image=ctk_img, text="")
                        label.image = ctk_img

                self.dialog.after(0, apply)
            except Exception:
                self.dialog.after(0, lambda: label.configure(text="Failed to load"))

        threading.Thread(target=work, daemon=True).start()

    def import_warnings(self, character: dict[str, Any]) -> list[str]:
        return [text for text, _color in self.notes(character)]

    def ask_official(self, character: dict[str, Any]):
        """OfficialOptions from the options dialog, None when cancelled."""
        from er_save_manager.ui.dialogs.community.official import ask_options

        body = character.get("body_type_id", 0)
        edition = character.get("edition")
        return ask_options(
            self.dialog,
            self.game,
            f"100% Character ({edition})" if edition else "100% Character",
            body if body in (0, 1) else 0,
            official.has_alive_variant(character),
            official.has_variant(character, "preburn"),
        )

    def apply_official(self, slot: int, options) -> None:
        """Write the dialog's options over the imported placeholders."""
        raise NotImplementedError

    def equip_official(self, slot: int, options) -> None:
        """Equipment step after an official character is imported."""

    # ---------------------- 100% Characters tab ----------------------
    def build_extra_tabs(self, tabview) -> None:
        if not self.official_supported():
            return
        tab = tabview.add(OFFICIAL_TAB)
        main = ctk.CTkFrame(tab, fg_color="transparent")
        main.pack(fill=ctk.BOTH, expand=True, padx=8, pady=4)
        ctk.CTkLabel(main, text=OFFICIAL_TAB, font=ds.TITLE_LARGE, anchor="w").pack(
            fill=ctk.X
        )
        ctk.CTkLabel(
            main,
            text=OFFICIAL_INTRO,
            font=ds.FONT,
            text_color=ds.INFO,
            anchor="w",
            justify=tk.LEFT,
            wraplength=900,
        ).pack(fill=ctk.X, pady=(4, 10))

        slot_row = ctk.CTkFrame(main, fg_color="transparent")
        slot_row.pack(fill=ctk.X, pady=(0, 10))
        ctk.CTkLabel(slot_row, text="Target slot:", font=ds.FONT).pack(
            side=ctk.LEFT, padx=(0, 8)
        )
        slot_names = self.slot_display_names()
        self.official_slot_combo = ctk.CTkComboBox(
            slot_row,
            values=slot_names,
            width=190,
            font=ds.FONT,
            dropdown_font=ds.FONT,
            state="readonly",
        )
        self.official_slot_combo.set(slot_names[0])
        self.official_slot_combo.pack(side=ctk.LEFT)

        self.official_list = ctk.CTkScrollableFrame(main, fg_color="transparent")
        self.official_list.pack(fill=ctk.BOTH, expand=True)
        bind_mousewheel(self.official_list)
        ctk.CTkLabel(
            self.official_list, text="Loading...", font=ds.FONT, text_color=ds.MUTED
        ).pack(pady=30)

    def entries_loaded(self, entries: list[dict[str, Any]]) -> None:
        if getattr(self, "official_list", None) is None:
            return
        for child in self.official_list.winfo_children():
            child.destroy()
        found = [e for e in entries if e.get("official")]
        if not found:
            ctk.CTkLabel(
                self.official_list,
                text="No 100% characters for this game yet.",
                font=ds.FONT,
                text_color=ds.MUTED,
            ).pack(pady=30)
            return
        for entry in found:
            self._official_card(entry)

    def _official_card(self, entry: dict[str, Any]) -> None:
        # No picture: the player picks the appearance when creating it
        card = ds.box(self.official_list, pady=(0, 10))
        text = ctk.CTkFrame(card, fg_color="transparent")
        text.pack(side=ctk.LEFT, fill=ctk.BOTH, expand=True, padx=12, pady=12)
        ctk.CTkLabel(
            text, text=entry.get("edition") or entry.get("name", ""), font=ds.TITLE
        ).pack(anchor="w")
        if entry.get("description"):
            ctk.CTkLabel(
                text,
                text=entry["description"],
                font=ds.FONT,
                anchor="w",
                justify=tk.LEFT,
                wraplength=760,
            ).pack(fill=ctk.X, pady=(2, 0))
        contents = entry.get("contents")
        if isinstance(contents, dict):
            parts = [
                f"{k}: {v:,}" if isinstance(v, int) else f"{k}: {v}"
                for k, v in contents.items()
                if isinstance(v, int | str)
            ]
            ctk.CTkLabel(
                text, text="   ".join(parts), font=ds.SMALL, text_color=ds.MUTED
            ).pack(anchor="w", pady=(4, 0))
        ds.button(
            card,
            "Create Character",
            lambda e=entry: self._create_official(e),
            width=150,
        ).pack(side=ctk.RIGHT, padx=12, pady=12, anchor="s")

    def _create_official(self, entry: dict[str, Any]) -> None:
        slot = int(self.official_slot_combo.get().split(" - ")[0]) - 1
        self.import_to_slot(entry, slot)

    def import_to_slot(self, character=None, slot: int | None = None) -> None:
        """Import character (the selected entry when None) into slot (the
        target slot picker's when None)."""
        if not guard_before_write("import the character"):
            return
        character = character or self.browser.current
        if not character:
            notify(self.dialog, "Select a character to import", "warning")
            return
        if not self.save_file:
            notify(
                self.dialog, "No save file loaded. Load a save file first.", "warning"
            )
            return

        char_name = character.get("name", "Unnamed")
        char_id = character["id"]
        target_slot = self.target_slot_var.get() - 1 if slot is None else slot

        options = None
        if character.get("official"):
            options = self.ask_official(character)
            if options is None:
                return
            char_name = options.name

        warnings = self.import_warnings(character)
        message = f"Import '{char_name}' to Slot {target_slot + 1}?"
        if warnings:
            message += "\n\n" + "\n".join(warnings)
        if not self.slot_is_empty(target_slot):
            message += (
                f"\n\nWARNING: Slot {target_slot + 1} is occupied by "
                f"'{self.slot_character_name(target_slot)}'.\n"
                "This will DELETE that character."
            )
        message += "\n\nThe character's SteamID will be automatically synced to match your save file."

        if not CTkMessageBox.askyesno(
            "Import Character", message, parent=self.dialog, font_size=12
        ):
            return

        progress = ProgressDialog(
            self.dialog, "Importing Character", f"Importing '{char_name}'..."
        )

        def status(title: str, detail: str) -> None:
            self.dialog.after(0, lambda: progress.update_status(title, detail))

        def import_in_background():
            try:
                status("Downloading character file...", "This may take a moment")
                file_url = (
                    official.file_url(character, self.file_url_field, options)
                    if options is not None
                    else character.get(self.file_url_field)
                )
                if not file_url:
                    raise ValueError(
                        f"Character does not have a {self.file_suffix} download URL"
                    )
                temp_dir = Path(tempfile.gettempdir()) / "er_character_downloads"
                temp_dir.mkdir(exist_ok=True)
                temp_file = (
                    temp_dir / f"{community_fetch.safe_id(char_id)}{self.file_suffix}"
                )
                if not self.manager.stream_character_download(
                    char_id, file_url, temp_file
                ):
                    raise RuntimeError("Failed to download character file")

                status("Creating backup...", "Saving current slot data")
                try:
                    from er_save_manager.backup.manager import BackupManager

                    BackupManager(self.save_file._original_filepath).create_backup(
                        description=f"Before importing '{char_name}' to Slot {target_slot + 1}",
                        operation="character_import",
                        save=self.save_file,
                    )
                except Exception:
                    pass

                status("Importing character...", "Processing character data")
                imported_name = self.import_character(target_slot, temp_file)
                if options is not None:
                    self.apply_official(target_slot, options)
                    imported_name = options.name

                status("Saving changes...", "Writing to save file")
                self.save_file.save()

                status("Finalizing...", "Updating metrics")
                self.metrics.record_download(self.metrics_id(char_id))
                with contextlib.suppress(Exception):
                    temp_file.unlink()
                with contextlib.suppress(Exception):
                    self.browser.update_metrics(char_id)

                def show_success():
                    progress.close()
                    if options is not None:
                        self.equip_official(target_slot, options)
                    if self.character_tab and hasattr(
                        self.character_tab, "reload_save"
                    ):
                        self.character_tab.reload_save()
                    if (
                        self.browser.current
                        and self.browser.current.get("id") == char_id
                    ):
                        self.browser.preview(self.browser.current)
                    self.dialog.update_idletasks()
                    self.refresh_slot_names()
                    notify(
                        self.dialog,
                        f"'{imported_name}' has been imported to Slot {target_slot + 1}.",
                        "success",
                    )

                self.dialog.after(0, show_success)

            except Exception as e:
                print(f"[Character Browser] Import failed: {e}")

                def show_error(error_msg=e):
                    progress.close()
                    CTkMessageBox.showerror(
                        "Import Failed",
                        f"Failed to import character:\n{error_msg}",
                        parent=self.dialog,
                    )

                self.dialog.after(0, show_error)

        threading.Thread(target=import_in_background, daemon=True).start()

    # ---------------------- Contribute tab ----------------------
    def build_contribute_tab(self, tab) -> None:
        scroll_frame = ctk.CTkScrollableFrame(tab, fg_color="transparent")
        scroll_frame.pack(fill=ctk.BOTH, expand=True, padx=8, pady=4)
        bind_mousewheel(scroll_frame)

        main_frame = ctk.CTkFrame(scroll_frame, fg_color="transparent")
        main_frame.pack(fill=ctk.BOTH, expand=True, padx=(0, 8))

        ctk.CTkLabel(
            main_frame,
            text="Contribute Your Character",
            font=ds.TITLE_LARGE,
            anchor="w",
        ).pack(fill=ctk.X)
        ctk.CTkLabel(
            main_frame,
            text="Share your character build with the community. Provide screenshots and details.",
            font=ds.SMALL,
            text_color=ds.MUTED,
            anchor="w",
        ).pack(fill=ctk.X, pady=(2, 10))
        if self.game == "er":
            github_notice(
                main_frame,
                "using Submit via GitHub",
                retry="\nIf the GitHub home page opens, log in first then submit again.",
                title="Submit via GitHub needs a GitHub account",
                pady=(0, 16),
            )

        form = ctk.CTkFrame(main_frame, fg_color="transparent")
        form.pack(fill=ctk.BOTH, expand=True)
        form.columnconfigure(0, weight=1)
        form.columnconfigure(1, weight=1)
        left = ctk.CTkFrame(form, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 24))
        right = ctk.CTkFrame(form, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew")

        ctk.CTkLabel(left, text="Character slot:", font=ds.FONT).pack(
            anchor=ctk.W, pady=(0, 4)
        )
        self.contrib_slot_var = tk.IntVar(value=1)
        slot_names = self.slot_display_names()
        self.contrib_slot_combo = ctk.CTkComboBox(
            left,
            values=slot_names,
            width=220,
            font=ds.FONT,
            dropdown_font=ds.FONT,
            state="readonly",
            command=lambda v: self.contrib_slot_var.set(int(v.split(" - ")[0])),
        )
        self.contrib_slot_combo.set(slot_names[0])
        self.contrib_slot_combo.pack(anchor=ctk.W, pady=(0, 12))

        self.char_name_var = ctk.StringVar()
        self.labeled_entry(left, "Character name:", self.char_name_var)
        self.char_author_var = ctk.StringVar()
        self.labeled_entry(left, "Author (your name):", self.char_author_var)

        ctk.CTkLabel(left, text="Description:", font=ds.FONT).pack(
            anchor=ctk.W, pady=(0, 4)
        )
        self.char_desc_text = ctk.CTkTextbox(left, height=100, font=ds.FONT)
        self.char_desc_text.pack(fill=ctk.X, pady=(0, 12))

        self.char_tags_var = ctk.StringVar()
        self.labeled_entry(left, "Tags (comma-separated):", self.char_tags_var)

        self.other_mods_var = ctk.StringVar()
        self.labeled_entry(
            left, "Other mods (comma-separated, optional):", self.other_mods_var
        )
        if self.seamless_save():
            ctk.CTkLabel(
                left,
                text=f"{SEAMLESS} is listed as a mod: the save is a .co2 file.",
                font=ds.SMALL,
                text_color=ds.MUTED,
                anchor="w",
            ).pack(fill=ctk.X, pady=(0, 12))

        ctk.CTkLabel(right, text="Screenshots (required):", font=ds.TITLE).pack(
            anchor=ctk.W, pady=(0, 6)
        )
        self.face_image_label = self._file_selector(
            right, "Face screenshot:", "face_image_path", "Select Face Screenshot"
        )
        self.body_image_label = self._file_selector(
            right, "Body screenshot:", "body_image_path", "Select Body Screenshot"
        )
        self.preview_image_label = self._file_selector(
            right,
            "Preview screenshot:",
            "preview_image_path",
            "Select Preview Screenshot",
            placeholder="Optional",
        )

        self.submit_frame = ctk.CTkFrame(right, fg_color="transparent")
        self.build_contribute_extra(right)
        self.submit_frame.pack(fill=ctk.X, pady=(16, 4))
        self.terms_var = ctk.BooleanVar(value=False)
        terms_check(self.submit_frame, self.terms_var).pack(fill=ctk.X)
        buttons = ctk.CTkFrame(self.submit_frame, fg_color="transparent")
        buttons.pack(fill=ctk.X, pady=(12, 0))
        ds.button(buttons, "Submit", self.submit_contribution, width=150).pack(
            side=ctk.RIGHT
        )
        if self.game == "er":
            ds.button(
                buttons,
                "Submit via GitHub",
                lambda: self.submit_contribution(via_github=True),
                primary=False,
                width=150,
            ).pack(side=ctk.RIGHT, padx=(0, 8))
        self.contribute_ready()

    def _file_selector(
        self,
        parent,
        label: str,
        attr: str,
        title: str,
        placeholder: str = "No file selected",
    ):
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        frame.pack(fill=ctk.X, pady=4)

        def browse():
            path = pick_file(
                title=title, filetypes=[("Image Files", "*.png *.jpg *.jpeg")]
            )
            if path:
                setattr(self, attr, path)
                file_label.configure(
                    text=Path(path).name,
                    text_color=ctk.ThemeManager.theme["CTkLabel"]["text_color"],
                )

        ds.button(frame, "Browse...", browse, primary=False, width=90).pack(
            side=ctk.RIGHT, padx=(12, 0)
        )
        ctk.CTkLabel(frame, text=label, font=ds.FONT, width=150, anchor=ctk.W).pack(
            side=ctk.LEFT
        )
        file_label = ctk.CTkLabel(
            frame, text=placeholder, font=ds.SMALL, text_color=ds.MUTED, anchor=ctk.W
        )
        file_label.pack(side=ctk.LEFT, fill=ctk.X, expand=True)
        return file_label

    def seamless_save(self) -> bool:
        return self.save_path().lower().endswith(".co2")

    @staticmethod
    def labeled_entry(parent, label: str, var: ctk.StringVar) -> None:
        ctk.CTkLabel(parent, text=label, font=ds.FONT).pack(anchor=ctk.W, pady=(0, 4))
        ctk.CTkEntry(parent, textvariable=var, height=32, font=ds.FONT).pack(
            fill=ctk.X, pady=(0, 12)
        )

    def submit_contribution(self, via_github: bool = False) -> None:
        char_name = self.char_name_var.get().strip()
        author = self.char_author_var.get().strip()
        description = self.char_desc_text.get("1.0", "end").strip()
        tags = self.char_tags_var.get().strip()

        missing = [
            label
            for label, value in (
                ("Name", char_name),
                ("Author", author),
                ("Description", description),
                ("Face screenshot", self.face_image_path),
                ("Body screenshot", self.body_image_path),
                ("Accepted terms", self.terms_var.get()),
            )
            if not value
        ]
        if missing:
            CTkMessageBox.showwarning(
                "Missing Information",
                "Provide the following:\n\n• " + "\n• ".join(missing),
                parent=self.dialog,
            )
            return

        if not self.save_file:
            notify(
                self.dialog, "No save file loaded. Load a save file first.", "warning"
            )
            return

        slot_index = self.contrib_slot_var.get() - 1
        if self.slot_is_empty(slot_index):
            notify(
                self.dialog,
                f"Slot {slot_index + 1} is empty. Select a slot with a character.",
                "warning",
            )
            return

        try:
            from er_save_manager.ui.dialogs.character_browser_submission import (
                submit_character_via_browser,
            )

            metadata = self.extract_metadata(slot_index)
            self.contribute_metadata(metadata)
            metadata["mods"] = parse_mods(
                self.other_mods_var.get(), self.seamless_save()
            )

            temp_dir = Path(tempfile.gettempdir()) / "er_character_export"
            temp_dir.mkdir(exist_ok=True)
            safe_name = "".join(
                c for c in char_name if c.isalnum() or c in (" ", "-", "_")
            )
            safe_name = safe_name.strip().replace(" ", "_")
            file_path = temp_dir / f"{safe_name}{self.file_suffix}"
            self.export_character(slot_index, file_path)

            if not via_github:
                from er_save_manager import community_dropbox

                data = community_dropbox.character_package(file_path, metadata)
                with contextlib.suppress(OSError):
                    file_path.unlink()
                self.run_submit(
                    community_dropbox.Submission(
                        game=self.game,
                        kind=self.kind,
                        name=char_name,
                        contributor=author,
                        description=description,
                        tags=[t.strip() for t in tags.split(",") if t.strip()],
                        face_image=self.face_image_path or "",
                        body_image=self.body_image_path or "",
                        preview_image=self.preview_image_path,
                        data=data,
                        terms_accepted=True,
                    )
                )
                return

            success, url = submit_character_via_browser(
                char_name=char_name,
                author=author,
                description=description,
                tags=tags,
                erc_path=str(file_path),
                metadata=metadata,
                face_image_path=self.face_image_path,
                body_image_path=self.body_image_path,
                preview_image_path=self.preview_image_path,
            )
            if not success:
                show_submission_link(self.dialog, url)

        except Exception as e:
            print(f"[Character Submission] Failed: {e}")
            import traceback

            traceback.print_exc()
            CTkMessageBox.showerror(
                "Submission Failed",
                f"Failed to prepare character submission:\n\n{str(e)}",
                parent=self.dialog,
            )


def _mod_text(character: dict[str, Any], convergence_prefix: str) -> str | None:
    """Mod requirement text: Convergence detection first, then a named overhaul."""
    convergence = character.get("convergence")
    if convergence and convergence.get("convergence_detected") is True:
        version = convergence.get("version", "")
        return f"{convergence_prefix}{f' v{version}' if version else ''}"
    mod_info = character.get("overhaul_mod") or character.get("mod_info")
    if mod_info and mod_info.get("name"):
        version = mod_info.get("version", "")
        return (
            f"Uses overhaul mod: {mod_info.get('name', 'Unknown mod')}"
            f"{f' v{version}' if version else ''}"
        )
    return None


def _has_overhaul(character: dict[str, Any]) -> bool:
    mod_info = character.get("overhaul_mod") or character.get("mod_info")
    return bool(mod_info and mod_info.get("name"))


class ERCharacterAdapter(CharacterAdapter):
    game = "er"
    filter_values = ["Overhaul Mod", "No Overhaul", SEAMLESS, "Other mods"]
    stat_names = [
        "vigor",
        "mind",
        "endurance",
        "strength",
        "dexterity",
        "intelligence",
        "faith",
        "arcane",
    ]
    file_url_field = "erc_url"
    file_suffix = ".erc"

    def slot_display_names(self) -> list[str]:
        if not self.save_file:
            return [str(i) for i in range(1, self.num_slots + 1)]
        profiles = None
        with contextlib.suppress(Exception):
            if self.save_file.user_data_10_parsed:
                profiles = self.save_file.user_data_10_parsed.profile_summary.profiles
        # Deleted characters keep their slot data until the slot is reused;
        # the profile summary active flag tells them apart.
        active = set(self.save_file.get_active_slots())

        names = []
        for i in range(self.num_slots):
            if self.save_file.characters[i].is_empty():
                names.append(f"{i + 1} - Empty")
                continue
            char_name = "Unknown"
            if profiles and i < len(profiles):
                with contextlib.suppress(Exception):
                    char_name = profiles[i].character_name or "Unknown"
            if i not in active:
                char_name += " (deleted)"
            names.append(f"{i + 1} - {char_name}")
        return names

    def slot_is_empty(self, slot: int) -> bool:
        return self.save_file.character_slots[slot].is_empty()

    def slot_character_name(self, slot: int) -> str:
        return self.save_file.character_slots[slot].get_character_name()

    def matches(self, entry: dict[str, Any], search: str, filter_value: str) -> bool:
        if not super().matches(entry, search, filter_value):
            return False
        if filter_value == "Overhaul Mod":
            return _has_overhaul(entry)
        if filter_value == "No Overhaul":
            return not _has_overhaul(entry)
        return True

    def save_path(self) -> str:
        return str(getattr(self.save_file, "_original_filepath", "") or "")

    def card_tags(self, character: dict[str, Any]) -> list[str]:
        tags = []
        if character.get("has_dlc"):
            tags.append("DLC")
        convergence = character.get("convergence")
        if convergence and convergence.get("convergence_detected"):
            version = convergence.get("version", "")
            tags.append(f"Convergence {version}" if version else "Convergence")
        elif _has_overhaul(character):
            mod_info = character.get("overhaul_mod") or character.get("mod_info")
            version = mod_info.get("version", "")
            name = mod_info.get("name", "Mod")
            tags.append(f"{name} {version}" if version else name)
        return tags + super().card_tags(character)

    def notes(self, character: dict[str, Any]) -> list[tuple[str, str]]:
        notes = []
        if character.get("has_dlc"):
            notes.append(("Character has Shadow of the Erdtree DLC", ds.INFO))
        mod_text = _mod_text(character, "Requires Convergence mod")
        if mod_text:
            notes.append((mod_text, ds.WARNING))
        return notes + super().notes(character)

    def import_warnings(self, character: dict[str, Any]) -> list[str]:
        warnings = super().import_warnings(character)
        char_ng = character.get("ng_plus", 0)
        if char_ng > 0:
            warnings.append(
                f"Character is from NG+{char_ng} (may have issues on lower NG cycles)"
            )
        return warnings

    def render_extra_details(self, character: dict[str, Any]) -> None:
        convergence = character.get("convergence")
        if not (convergence and convergence.get("custom_items")):
            return
        lines = []
        for category, items in convergence.get("custom_items", {}).items():
            if items:
                items_text = ", ".join(items[:5])
                if len(items) > 5:
                    items_text += f" (+{len(items) - 5} more)"
                lines.append(f"• {category.capitalize()}: {items_text}")
        if lines:
            self.bullets(self.section("Convergence Mod Items:"), lines)

    def extract_metadata(self, slot: int) -> dict[str, Any]:
        from er_save_manager.data.convergence_items import (
            get_convergence_items_for_submission,
        )
        from er_save_manager.transfer.character_ops import CharacterOperations

        metadata = CharacterOperations.extract_character_metadata(self.save_file, slot)
        save_path = getattr(self.save_file, "_original_filepath", None) or getattr(
            self.save_file, "file_path", None
        )
        convergence_data = get_convergence_items_for_submission(
            self.save_file, save_path
        )
        if convergence_data:
            metadata["convergence"] = convergence_data
        return metadata

    def export_character(self, slot: int, path: Path) -> None:
        from er_save_manager.transfer.character_ops import CharacterOperations

        CharacterOperations.export_character(self.save_file, slot, str(path))

    def import_character(self, slot: int, path: Path) -> str:
        from er_save_manager.transfer.character_ops import CharacterOperations

        return CharacterOperations.import_character(self.save_file, slot, str(path))

    def apply_official(self, slot: int, options) -> None:
        official.apply_er(self.save_file, slot, options)

    def equip_official(self, slot: int, options) -> None:
        from er_save_manager.data.convergence_items import is_seamless_save
        from er_save_manager.ui.dialogs.community.official_equipment import (
            equip_er_slot,
        )

        path = self.save_file._original_filepath
        try:
            if equip_er_slot(
                self.dialog,
                self.save_file,
                slot,
                options.class_id,
                is_seamless_save(path or ""),
            ):
                self.save_file.save()
        except (ValueError, OSError) as exc:
            CTkMessageBox.showerror(
                "Equipment Not Set",
                f"The equipment could not be written:\n{exc}",
                parent=self.dialog,
            )

    # ---------------------- Overhaul fields ----------------------
    def build_contribute_extra(self, parent) -> None:
        ctk.CTkLabel(parent, text="Overhaul mod:", font=ds.TITLE).pack(
            anchor=ctk.W, pady=(16, 6)
        )
        self.overhaul_used_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            parent,
            text="Uses an overhaul mod",
            font=ds.FONT,
            variable=self.overhaul_used_var,
            command=self._toggle_overhaul_details,
        ).pack(anchor=ctk.W, pady=(0, 8))

        self.overhaul_details_frame = ctk.CTkFrame(
            parent, fg_color=ds.BOX, corner_radius=8
        )
        details = ctk.CTkFrame(self.overhaul_details_frame, fg_color="transparent")
        details.pack(fill=ctk.X, padx=12, pady=(10, 0))
        name_frame = ctk.CTkFrame(details, fg_color="transparent")
        name_frame.pack(fill=ctk.X, pady=(0, 12))
        ctk.CTkLabel(name_frame, text="Overhaul:", font=ds.FONT).pack(
            side=ctk.LEFT, padx=(0, 8)
        )
        self.overhaul_name_var = ctk.StringVar(value="Convergence")
        ctk.CTkComboBox(
            name_frame,
            variable=self.overhaul_name_var,
            values=["Convergence", "Elden Ring Reforged", "Other"],
            width=200,
            font=ds.FONT,
            dropdown_font=ds.FONT,
            state="readonly",
        ).pack(side=ctk.LEFT)

        self.overhaul_custom_var = ctk.StringVar()
        self.labeled_entry(
            details, "Custom mod name (optional):", self.overhaul_custom_var
        )
        self.overhaul_version_var = ctk.StringVar()
        self.labeled_entry(details, "Mod version:", self.overhaul_version_var)

    def contribute_ready(self) -> None:
        # Convergence saves carry ".cnv" in their file name
        path = getattr(self.save_file, "_original_filepath", "") or ""
        if ".cnv" in path.lower():
            self.overhaul_used_var.set(True)
        self._toggle_overhaul_details()

    def _toggle_overhaul_details(self) -> None:
        if self.overhaul_used_var.get():
            self.overhaul_details_frame.pack(
                fill=ctk.X, pady=(0, 10), before=self.submit_frame
            )
        else:
            self.overhaul_details_frame.pack_forget()

    def contribute_metadata(self, metadata: dict[str, Any]) -> None:
        if not self.overhaul_used_var.get():
            return
        custom_name = self.overhaul_custom_var.get().strip()
        mod_name = custom_name or self.overhaul_name_var.get().strip()
        version = self.overhaul_version_var.get().strip()
        metadata["overhaul_mod"] = {"name": mod_name, "version": version}
        metadata["requires_mod"] = True
        metadata["mod_info"] = {"name": mod_name, "version": version, "required": True}
