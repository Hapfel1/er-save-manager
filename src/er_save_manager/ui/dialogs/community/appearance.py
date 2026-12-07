"""Appearance preset kind: AppearanceAdapter and the Elden Ring game adapter."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from typing import Any

import customtkinter as ctk

from er_save_manager.preset_manager import PresetManager
from er_save_manager.preset_metrics import PresetMetrics
from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui.dialogs.community.adapter import BrowserAdapter
from er_save_manager.ui.dialogs.community_dialogs import (
    github_notice,
    show_submission_link,
)
from er_save_manager.ui.messagebox import CTkMessageBox
from er_save_manager.ui.pending import guard_before_write
from er_save_manager.ui.toast import notify
from er_save_manager.ui.utils import bind_mousewheel, patch_combo_scroll, pick_file

try:
    from PIL import Image

    HAS_PIL = True
except ImportError:
    HAS_PIL = False

# Shared preset tags keep the stored "male"/"female"; the UI shows body types.
_TAG_LABELS = {"male": "Type A", "female": "Type B"}


def tag_label(tag: str) -> str:
    return _TAG_LABELS.get(tag.strip().lower(), tag)


def label_tag(label: str) -> str:
    for tag, text in _TAG_LABELS.items():
        if text == label:
            return tag
    return label.lower()


def _settings_path() -> Path:
    return Path.home() / ".er-save-manager" / "data" / "settings.json"


class AppearanceAdapter(BrowserAdapter):
    """Appearance presets: preview images, apply to a preset slot, contribute a slot."""

    window_title = "Community Appearance Presets"
    browse_tab_name = "Browse Presets"
    contribute_tab_name = "Contribute Preset"
    browse_title = "Browse Community Presets"
    noun_title = "Preset"
    noun_plural = "presets"
    unnamed = "Preset"

    filter_values = ["Type A", "Type B", "Cosplay", "Original"]
    cell_height = 232
    icon_size = 150
    panel_width = 460

    progress_title = "Loading Presets"
    progress_text = "Fetching presets from GitHub..."
    status_loading = "Loading presets..."
    status_loaded = "Loaded {} presets"
    status_empty = "No presets available yet"
    status_no_match = "No presets match your search"
    status_error = "Error loading presets: {}"

    created_field = "created"
    like_field = "thumbs_up"
    report_repo = "er-character-presets"

    contribute_tags = [
        "male",
        "female",
        "cosplay",
        "original",
        "fantasy",
        "realistic",
        "anime",
        "meme",
        "elder",
        "young",
    ]

    # Game data
    num_slots = 15
    slot_hint = "Slots from the in-game 'Detailed Appearance' menu"

    def __init__(self, appearance_tab):
        self.appearance_tab = appearance_tab
        self.manager = PresetManager(self.game)
        self.metrics = PresetMetrics(_settings_path())
        self.face_image_path: str | None = None
        self.body_image_path: str | None = None
        self.preview_image_path: str | None = None

    # ---------------------- Game hooks ----------------------
    def read_slot(self, save_file, slot_index: int) -> dict[str, Any] | None:
        """Appearance dict of a preset slot, None when the slot does not exist."""
        raise NotImplementedError

    def appearance_problem(self, appearance: Any) -> str | None:
        """Why the downloaded appearance cannot be written, None if it can."""
        raise NotImplementedError

    def write_slot(self, save_file, appearance: dict[str, Any], slot: int) -> bool:
        """Write the appearance into the save; False when nothing was written."""
        raise NotImplementedError

    # ---------------------- Index ----------------------
    def fetch_entries(self) -> list[dict[str, Any]]:
        index = self.manager.fetch_index(force_refresh=True)
        return [p for p in index.get("presets", []) if isinstance(p.get("id"), str)]

    def matches(self, entry: dict[str, Any], search: str, filter_value: str) -> bool:
        if search and not (
            search in entry.get("name", "").lower()
            or search in entry.get("author", "").lower()
        ):
            return False
        filter_tag = label_tag(filter_value)
        if filter_tag == "all":
            return True
        raw_tags = entry.get("tags", [])
        if isinstance(raw_tags, str):
            tags = [t.strip().lower() for t in raw_tags.split(",") if t.strip()]
        else:
            tags = [t.lower() for t in raw_tags]
        return filter_tag in tags

    def card_text(self, entry: dict[str, Any]) -> str:
        return (
            f"{entry.get('name', 'Unknown')}\n"
            f"by {entry.get('author', 'Unknown')}\n"
            + self.browser.metrics_label_text(entry)
        )

    def load_thumbnail(self, entry: dict[str, Any]):
        cached = self.manager.get_cached_preset(entry["id"])
        if not (cached and "screenshot_path" in cached):
            cached = self.manager.download_preset(entry["id"], entry)
        if cached and "screenshot_path" in cached:
            img = Image.open(cached["screenshot_path"])
            img.thumbnail((150, 150))
            return img
        return None

    # ---------------------- Browse tab ----------------------
    def build_preview_panel(self, panel) -> None:
        slot_frame = ctk.CTkFrame(panel, fg_color="transparent")
        slot_frame.pack(side=ctk.BOTTOM, fill=ctk.X, padx=12, pady=12)
        ctk.CTkLabel(slot_frame, text="Preset slot:", font=ds.FONT).pack(
            side=ctk.LEFT, padx=(0, 8)
        )
        self.target_slot_var = ctk.StringVar(value="Slot 1")
        patch_combo_scroll(
            ctk.CTkComboBox(
                slot_frame,
                variable=self.target_slot_var,
                values=[f"Slot {i + 1}" for i in range(self.num_slots)],
                width=110,
                font=ds.FONT,
                dropdown_font=ds.FONT,
                state="readonly",
            )
        ).pack(side=ctk.LEFT)
        self.apply_button = ds.button(
            slot_frame,
            "Apply to Slot",
            self.apply_to_slot,
            width=130,
            state="disabled",
        )
        self.apply_button.pack(side=ctk.RIGHT)

        ctk.CTkLabel(panel, text="Preview", font=ds.TITLE).pack(
            anchor=ctk.W, padx=12, pady=(10, 0)
        )
        self.preview_area = ctk.CTkFrame(panel, fg_color="transparent")
        self.preview_area.pack(fill=ctk.BOTH, expand=True, padx=12, pady=(6, 0))
        ctk.CTkLabel(
            self.preview_area,
            text="Select a preset to preview it.",
            font=ds.FONT,
            text_color=ds.MUTED,
        ).pack(pady=40)

        self.details_frame = ctk.CTkFrame(panel, fg_color="transparent")
        self.details_frame.pack(fill=ctk.X, padx=12, pady=(0, 4))

    def _make_ctk_image(self, img, size: tuple[int, int]) -> ctk.CTkImage | None:
        try:
            return ctk.CTkImage(light_image=img, dark_image=img, size=size)
        except Exception as e:
            # PIL/Tk image handoff fails in some AppImage builds
            print(f"[Image] Failed to create CTkImage: {e}")
            return None

    def render_preview(self, preset: dict[str, Any]) -> None:
        browser = self.browser
        browser.current = preset
        browser.set_status(f"Loading {preset.get('name', 'Preset')}...")
        self.dialog.update_idletasks()

        cached = self.manager.get_cached_preset(preset["id"])
        if not cached:
            cached = self.manager.download_preset(preset["id"], preset)

        if not cached:
            CTkMessageBox.showerror(
                "Download Failed", "Failed to download preset", parent=self.dialog
            )
            return

        # The preview download may have brought a thumbnail the grid lacked
        browser.retry_thumbnail(preset["id"])

        for widget in self.preview_area.winfo_children():
            widget.destroy()

        def placeholder(text: str) -> None:
            ctk.CTkLabel(
                self.preview_area, text=text, font=ds.FONT, text_color=ds.MUTED
            ).pack(pady=10)

        if HAS_PIL:
            try:
                face_img = self._load_cached_image(
                    preset, suffix="_face", key="face_url", size=(210, 260)
                )
                body_img = self._load_cached_image(
                    preset, suffix="_body", key="body_url", size=(210, 260)
                )

                if face_img or body_img:
                    img_row = ctk.CTkFrame(self.preview_area, fg_color="transparent")
                    img_row.pack(pady=(4, 0))
                    for image, caption in ((face_img, "Face"), (body_img, "Body")):
                        if not image:
                            continue
                        col = ctk.CTkFrame(img_row, fg_color="transparent")
                        col.pack(side=ctk.LEFT, padx=4)
                        ctk.CTkLabel(col, image=image, text="").pack()
                        ctk.CTkLabel(
                            col, text=caption, font=ds.SMALL, text_color=ds.MUTED
                        ).pack()
                elif "screenshot_path" in cached:
                    try:
                        img = Image.open(cached["screenshot_path"])
                        img.thumbnail((320, 320))
                        ctk_img = self._make_ctk_image(img, img.size)
                        if ctk_img:
                            ctk.CTkLabel(
                                self.preview_area, image=ctk_img, text=""
                            ).pack(pady=(4, 0))
                        else:
                            placeholder("Preview not available")
                    except Exception:
                        placeholder("Preview not available")
                else:
                    placeholder("No preview available")
            except Exception as e:
                print(f"[Preview] Image display error: {e}")
                placeholder("Preview not available")
        else:
            placeholder("Install Pillow for previews")

        for widget in self.details_frame.winfo_children():
            widget.destroy()

        ctk.CTkLabel(
            self.details_frame,
            text=preset.get("name", "Preset"),
            font=ds.TITLE,
            anchor="w",
        ).pack(fill=ctk.X)
        ctk.CTkLabel(
            self.details_frame,
            text=f"Author: {preset.get('author', 'Unknown')}",
            font=ds.FONT,
            anchor="w",
        ).pack(fill=ctk.X, pady=(2, 0))
        ctk.CTkLabel(
            self.details_frame,
            text=f"Tags: {', '.join(tag_label(t) for t in preset.get('tags', []))}",
            font=ds.FONT,
            anchor="w",
            wraplength=420,
            justify=ctk.LEFT,
        ).pack(fill=ctk.X, pady=(2, 0))

        if "description" in preset:
            ctk.CTkLabel(
                self.details_frame,
                text=preset["description"],
                font=ds.FONT,
                wraplength=420,
                justify=ctk.LEFT,
                anchor="w",
            ).pack(fill=ctk.X, pady=(6, 0))

        browser.add_metrics_row(self.details_frame, preset, pady=(10, 6))

        self.apply_button.configure(state="normal")
        browser.set_status(f"Previewing: {preset.get('name', 'Preset')}")

    def _load_cached_image(
        self, preset: dict[str, Any], suffix: str, key: str, size: tuple[int, int]
    ) -> ctk.CTkImage | None:
        cache_dir = self.manager.cache_dir / preset["id"]
        if cache_dir.exists():
            for img_file in cache_dir.glob(f"*{suffix}.*"):
                try:
                    img = Image.open(img_file).copy()
                    img.thumbnail(size, Image.LANCZOS)
                    return self._make_ctk_image(img, img.size)
                except Exception:
                    continue

        if key in preset:
            try:
                path = self.manager.download_image(preset["id"], preset[key], suffix)
                if path and path.exists():
                    img = Image.open(path).copy()
                    img.thumbnail(size, Image.LANCZOS)
                    return self._make_ctk_image(img, img.size)
            except Exception:
                return None
        return None

    def apply_to_slot(self) -> None:
        preset = self.browser.current
        if not preset:
            return

        target_slot = int(self.target_slot_var.get().split()[1]) - 1
        name = preset.get("name", "preset")

        save_file = self.appearance_tab.get_save_file()
        if not save_file or not self.appearance_tab.get_save_path():
            notify(self.dialog, "No save file loaded", "warning")
            return

        if target_slot >= self.num_slots:
            CTkMessageBox.showerror(
                "Invalid Slot",
                f"Preset slot {target_slot + 1} is invalid (max {self.num_slots})",
                parent=self.dialog,
            )
            return

        text = (
            f"Apply '{name}' to Preset Slot {target_slot + 1}?\n\n"
            "Presets are shared by all characters in this save."
        )
        if self.appearance_tab.occupied_slots(save_file, [target_slot]):
            text += f"\nThe preset in slot {target_slot + 1} will be replaced."
        if not CTkMessageBox.askyesno("Apply Preset", text, parent=self.dialog):
            return
        if not guard_before_write("apply the preset"):
            return
        try:
            preset_id = preset.get("id", "")
            preset_data = self.manager.get_cached_preset(preset_id)
            if not preset_data:
                preset_data = self.manager.download_preset(preset_id, preset)

            if not preset_data:
                CTkMessageBox.showerror(
                    "Preset Unavailable",
                    f"'{name}' could not be downloaded. Check your connection.",
                    parent=self.dialog,
                )
                return
            appearance = (
                preset_data.get("appearance") if isinstance(preset_data, dict) else None
            )
            problem = self.appearance_problem(appearance)
            if problem:
                CTkMessageBox.showerror(
                    "Preset Unavailable",
                    f"'{name}' cannot be applied: {problem}",
                    parent=self.dialog,
                )
                return

            # Applying pending edits reloads the save
            save_file = self.appearance_tab.get_save_file()
            if not save_file:
                return
            if not self.write_slot(save_file, appearance, target_slot):
                return

            if preset_id:
                self.metrics.record_download(self.metrics_id(preset_id))
                self.browser.update_metrics(preset_id)
                self.browser.preview(preset)

            notify(
                self.dialog,
                f"Applied '{name}' to Preset Slot {target_slot + 1}.",
                "success",
            )

        except Exception as exc:  # pragma: no cover - UI path
            CTkMessageBox.showerror(
                "Apply Failed", f"Failed to apply preset:\n{exc}", parent=self.dialog
            )

    def report_body(self, entry: dict[str, Any], message: str) -> str:
        return f"""**Reported Preset:** {entry.get("name", "Unknown Preset")}
**Author:** {entry.get("author", "Unknown")}
**Preset ID:** {entry.get("id", "unknown")}

---

**Reason for Report:**
{message}

---

*Submitted via ER Save Manager Preset Browser*
"""

    # ---------------------- Contribute tab ----------------------
    def build_contribute_tab(self, tab) -> None:
        scrollable_frame = ctk.CTkScrollableFrame(tab, fg_color="transparent")
        scrollable_frame.pack(fill=ctk.BOTH, expand=True, padx=8, pady=4)
        bind_mousewheel(scrollable_frame)

        main_frame = ctk.CTkFrame(scrollable_frame, fg_color="transparent")
        main_frame.pack(fill=ctk.BOTH, expand=True, padx=(0, 8))

        ctk.CTkLabel(
            main_frame,
            text="Contribute Your Character Preset",
            font=ds.TITLE_LARGE,
            anchor="w",
        ).pack(fill=ctk.X, pady=(0, 10))
        github_notice(
            main_frame,
            "submitting",
            retry="\nIf the GitHub home page opens, log in first then submit again.",
            pady=(0, 16),
        )

        content = ctk.CTkFrame(main_frame, fg_color="transparent")
        content.pack(fill=ctk.BOTH, expand=True)
        content.columnconfigure(0, weight=1)
        content.columnconfigure(1, weight=1)

        left_col = ctk.CTkFrame(content, fg_color="transparent")
        left_col.grid(row=0, column=0, sticky="nsew", padx=(0, 24))

        ctk.CTkLabel(
            left_col, text="1) Select appearance preset slot", font=ds.TITLE
        ).pack(anchor=ctk.W)
        ctk.CTkLabel(
            left_col, text=self.slot_hint, font=ds.SMALL, text_color=ds.MUTED
        ).pack(anchor=ctk.W, pady=(0, 8))

        self.contrib_slot_var = ctk.StringVar(value="Slot 1")
        slot_grid = ds.box(left_col, pady=(0, 20))
        last_row = (self.num_slots - 1) // 5
        for slot_num in range(1, self.num_slots + 1):
            row, col = divmod(slot_num - 1, 5)
            ctk.CTkRadioButton(
                slot_grid,
                text=f"{slot_num}",
                variable=self.contrib_slot_var,
                value=f"Slot {slot_num}",
                font=ds.FONT,
                width=60,
            ).grid(
                row=row,
                column=col,
                sticky="w",
                padx=(12, 0),
                pady=(10 if row == 0 else 4, 10 if row == last_row else 4),
            )

        ctk.CTkLabel(
            left_col, text="2) Add images (face & body required)", font=ds.TITLE
        ).pack(anchor=ctk.W, pady=(0, 6))
        self.face_image_label = self._file_selector(
            left_col, "Face screenshot", "face_image_path", "Select Face Screenshot"
        )
        self.body_image_label = self._file_selector(
            left_col,
            "Full body screenshot",
            "body_image_path",
            "Select Full Body Screenshot",
        )
        self.preview_image_label = self._file_selector(
            left_col,
            "Preview thumbnail (optional)",
            "preview_image_path",
            "Select Preview Thumbnail",
            placeholder="Uses face if not set",
        )

        meta_section = ctk.CTkFrame(content, fg_color="transparent")
        meta_section.grid(row=0, column=1, sticky="nsew")
        ctk.CTkLabel(meta_section, text="3) Preset information", font=ds.TITLE).pack(
            anchor=ctk.W, pady=(0, 8)
        )

        self.preset_name_var = ctk.StringVar(value="")
        self.author_var = ctk.StringVar(value="")
        self.custom_tags_var = ctk.StringVar(value="")

        self._labeled_entry(meta_section, "Preset name", self.preset_name_var)
        self._labeled_entry(meta_section, "Your name", self.author_var)

        ctk.CTkLabel(meta_section, text="Description:", font=ds.FONT).pack(
            anchor=ctk.W, pady=(0, 4)
        )
        self.description_text = ctk.CTkTextbox(meta_section, height=100, font=ds.FONT)
        self.description_text.pack(fill=ctk.X, pady=(0, 12))

        ctk.CTkLabel(
            meta_section, text="Tags (select all that apply)", font=ds.FONT
        ).pack(anchor=ctk.W, pady=(0, 4))
        tags_box = ds.box(meta_section, pady=(0, 12))
        self.tag_vars: dict[str, ctk.BooleanVar] = {}
        last_tag_row = (len(self.contribute_tags) - 1) // 2
        for i, tag in enumerate(self.contribute_tags):
            var = ctk.BooleanVar(value=False)
            self.tag_vars[tag] = var
            row, col = divmod(i, 2)
            ctk.CTkCheckBox(
                tags_box, text=tag_label(tag), variable=var, font=ds.FONT
            ).grid(
                row=row,
                column=col,
                sticky="w",
                padx=12,
                pady=(10 if row == 0 else 3, 10 if row == last_tag_row else 3),
            )

        ctk.CTkLabel(
            meta_section, text="Custom tags (comma-separated)", font=ds.FONT
        ).pack(anchor=ctk.W, pady=(0, 4))
        ctk.CTkEntry(
            meta_section, textvariable=self.custom_tags_var, height=32, font=ds.FONT
        ).pack(fill=ctk.X)

        self.submit_button = ds.button(
            meta_section, "Submit Preset", self.submit_contribution, width=140
        )
        self.submit_button.pack(anchor=ctk.E, pady=(16, 4))

    def _file_selector(
        self,
        parent,
        label: str,
        attr: str,
        title: str,
        placeholder: str = "No file selected",
    ):
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill=ctk.X, pady=4)

        def browse():
            path = pick_file(
                title=title,
                filetypes=[
                    ("Image files", "*.png *.jpg *.jpeg"),
                    ("All files", "*.*"),
                ],
            )
            if path:
                setattr(self, attr, path)
                value_label.configure(text=Path(path).name)

        ds.button(row, "Browse...", browse, primary=False, width=90).pack(
            side=ctk.RIGHT, padx=(12, 0)
        )
        ctk.CTkLabel(row, text=f"{label}:", font=ds.FONT, width=200, anchor=ctk.W).pack(
            side=ctk.LEFT
        )
        value_label = ctk.CTkLabel(
            row, text=placeholder, font=ds.SMALL, text_color=ds.MUTED, anchor=ctk.W
        )
        value_label.pack(side=ctk.LEFT, expand=True, fill=ctk.X)
        return value_label

    def _labeled_entry(self, parent, label: str, var: ctk.StringVar) -> None:
        ctk.CTkLabel(parent, text=f"{label}:", font=ds.FONT).pack(
            anchor=ctk.W, pady=(0, 4)
        )
        ctk.CTkEntry(parent, textvariable=var, height=32, font=ds.FONT).pack(
            fill=ctk.X, pady=(0, 12)
        )

    def submit_contribution(self) -> None:
        preset_name = self.preset_name_var.get().strip()
        if not preset_name:
            CTkMessageBox.showerror(
                "Missing Information", "Preset name is required", parent=self.dialog
            )
            return

        author = self.author_var.get().strip()
        if not author:
            CTkMessageBox.showerror(
                "Missing Information", "Author name is required", parent=self.dialog
            )
            return

        description = self.description_text.get("1.0", tk.END).strip()
        if not description:
            CTkMessageBox.showerror(
                "Missing Information", "Description is required", parent=self.dialog
            )
            return

        selected_tags = [tag for tag, var in self.tag_vars.items() if var.get()]
        selected_tags.extend(
            t.strip() for t in self.custom_tags_var.get().split(",") if t.strip()
        )
        if not selected_tags:
            CTkMessageBox.showerror(
                "Missing Information",
                "At least one tag is required",
                parent=self.dialog,
            )
            return

        slot_index = int(self.contrib_slot_var.get().split()[1]) - 1

        try:
            save_file = self.appearance_tab.get_save_file()
            if not save_file:
                notify(self.dialog, "No save file loaded", "warning")
                return

            appearance_data = self.read_slot(save_file, slot_index)
            if appearance_data is None:
                CTkMessageBox.showerror(
                    "Preset Not Found",
                    f"Character slot {slot_index + 1} preset doesn't exist",
                    parent=self.dialog,
                )
                return

            from er_save_manager.ui.dialogs.browser_submission import (
                submit_preset_via_browser,
            )

            success, submission_url = submit_preset_via_browser(
                preset_name=preset_name,
                author=author,
                description=description,
                tags=", ".join(selected_tags),
                appearance_data=appearance_data,
                face_image_path=self.face_image_path,
                body_image_path=self.body_image_path,
                preview_image_path=self.preview_image_path,
            )

            if not success:
                show_submission_link(self.dialog, submission_url)
        except Exception as exc:  # pragma: no cover - UI path
            CTkMessageBox.showerror(
                "Submission Failed",
                f"Failed to create submission:\n{exc}",
                parent=self.dialog,
            )


class ERAppearanceAdapter(AppearanceAdapter):
    game = "er"

    def read_slot(self, save_file, slot_index: int) -> dict[str, Any] | None:
        presets_data = save_file.get_character_presets()
        if not presets_data or slot_index >= len(presets_data.presets):
            return None
        return presets_data.presets[slot_index].to_dict()

    def appearance_problem(self, appearance: Any) -> str | None:
        from er_save_manager.parser.character_presets import FacePreset

        return FacePreset.dict_problem(appearance)

    def write_slot(self, save_file, appearance: dict[str, Any], slot: int) -> bool:
        # Presets live in USER_DATA_10 and are shared by every character
        return self.appearance_tab.write_presets(
            save_file,
            lambda: save_file.import_preset(appearance, slot),
            f"before_applying_preset_to_slot_{slot + 1}",
            "apply_community_preset",
            self.dialog,
        )
