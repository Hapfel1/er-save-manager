"""Community browser window: Browse and Contribute tabs around an adapter.

The window owns the grid, search/filter/sort, thumbnail loading, metrics and
the like/report row. The adapter (see adapter.py) supplies the content kind
(appearance presets or characters) and the game.
"""

from __future__ import annotations

import queue
import threading
from typing import TYPE_CHECKING, Any

import customtkinter as ctk

from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui.dialogs.community_dialogs import (
    ask_report,
    like_report_row,
    metrics_text,
)
from er_save_manager.ui.progress_dialog import ProgressDialog
from er_save_manager.ui.utils import trace_variable
from er_save_manager.ui.virtual_grid import GridEntry, VirtualIconGrid, no_image_icon

if TYPE_CHECKING:
    from er_save_manager.ui.dialogs.community.adapter import BrowserAdapter

try:
    from PIL import Image  # noqa: F401

    HAS_PIL = True
except ImportError:
    HAS_PIL = False


class CommunityBrowser:
    def __init__(self, parent, adapter: BrowserAdapter):
        self.parent = parent
        self.adapter = adapter
        adapter.browser = self
        self.current: dict[str, Any] | None = None
        self.all_entries: list[dict[str, Any]] = []
        self.filtered: list[dict[str, Any]] = []
        # Grid thumbnails by entry id; no_image_icon() once a download found none
        self._thumbs: dict[str, Any] = {}
        self._thumb_jobs: set[str] = set()
        self._thumb_done: queue.SimpleQueue[str] = queue.SimpleQueue()
        self._by_id: dict[str, dict[str, Any]] = {}
        # Metrics rows keyed by metrics id (game prefix + entry id)
        self.metrics_cache: dict[str, dict] = {}

    def show(self) -> None:
        a = self.adapter
        self.dialog = ds.create(self.parent, a.window_title)
        self.dialog.resizable(True, True)

        def on_close():
            self.dialog.grab_release()
            self.dialog.destroy()

        self.dialog.protocol("WM_DELETE_WINDOW", on_close)

        self.tabview = ctk.CTkTabview(self.dialog)
        self.tabview.pack(fill=ctk.BOTH, expand=True, padx=12, pady=(4, 12))
        self.browse_tab = self.tabview.add(a.browse_tab_name)
        a.build_extra_tabs(self.tabview)
        self.contribute_tab = self.tabview.add(a.contribute_tab_name)

        self._build_browse_tab()
        a.build_contribute_tab(self.contribute_tab)
        ds.finish(self.dialog, self.parent, width=1240, height=860)
        self.dialog.after(50, self.refresh)

    # ---------------------- Browse tab ----------------------
    def _build_browse_tab(self) -> None:
        a = self.adapter
        main_frame = ctk.CTkFrame(self.browse_tab, fg_color="transparent")
        main_frame.pack(fill=ctk.BOTH, expand=True, padx=8, pady=4)

        top_frame = ctk.CTkFrame(main_frame, fg_color="transparent")
        top_frame.pack(fill=ctk.X)
        ctk.CTkLabel(top_frame, text=a.browse_title, font=ds.TITLE_LARGE).pack(
            side=ctk.LEFT
        )
        ds.button(top_frame, "Refresh", self.refresh, primary=False).pack(
            side=ctk.RIGHT
        )

        filter_frame = ctk.CTkFrame(main_frame, fg_color="transparent")
        filter_frame.pack(fill=ctk.X, pady=(10, 12))

        ctk.CTkLabel(filter_frame, text="Search:", font=ds.FONT).pack(
            side=ctk.LEFT, padx=(0, 8)
        )
        self.search_var = ctk.StringVar(value="")
        trace_variable(self.search_var, "w", lambda *args: self.apply_filters())
        ctk.CTkEntry(
            filter_frame,
            textvariable=self.search_var,
            width=240,
            height=32,
            font=ds.FONT,
        ).pack(side=ctk.LEFT)

        ctk.CTkLabel(filter_frame, text="Filter:", font=ds.FONT).pack(
            side=ctk.LEFT, padx=(18, 8)
        )
        self.filter_var = ctk.StringVar(value="All")
        ctk.CTkComboBox(
            filter_frame,
            variable=self.filter_var,
            values=["All", *a.filter_values],
            width=a.filter_width,
            font=ds.FONT,
            dropdown_font=ds.FONT,
            state="readonly",
            command=lambda _value=None: self.apply_filters(),
        ).pack(side=ctk.LEFT)

        ctk.CTkLabel(filter_frame, text="Sort:", font=ds.FONT).pack(
            side=ctk.LEFT, padx=(18, 8)
        )
        self.sort_var = ctk.StringVar(value="Recent")
        ctk.CTkComboBox(
            filter_frame,
            variable=self.sort_var,
            values=a.sort_values,
            width=140,
            font=ds.FONT,
            dropdown_font=ds.FONT,
            state="readonly",
            command=lambda _value=None: self.apply_filters(),
        ).pack(side=ctk.LEFT)

        self.status_label = ctk.CTkLabel(
            filter_frame, text=a.status_loading, font=ds.SMALL, text_color=ds.MUTED
        )
        self.status_label.pack(side=ctk.RIGHT)

        content = ctk.CTkFrame(main_frame, fg_color="transparent")
        content.pack(fill=ctk.BOTH, expand=True)
        content.columnconfigure(0, weight=1)
        content.columnconfigure(1, weight=0)
        content.rowconfigure(0, weight=1)

        self.grid = VirtualIconGrid(
            content,
            self._on_grid_select,
            cell_w=170,
            cell_h=a.cell_height,
            icon_size=a.icon_size,
            fg_color=ds.LIST_BG,
            corner_radius=8,
        )
        self.grid.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        self._poll_thumbnails()

        panel = ctk.CTkFrame(
            content, width=a.panel_width, fg_color=ds.BOX, corner_radius=8
        )
        panel.grid(row=0, column=1, sticky="nsew")
        panel.pack_propagate(False)
        a.build_preview_panel(panel)

    def set_status(self, text: str, error: bool = False) -> None:
        self.status_label.configure(
            text=text, text_color=ds.ERROR if error else ds.MUTED
        )

    # ---------------------- Loading ----------------------
    def refresh(self) -> None:
        a = self.adapter
        self.set_status(a.status_loading)
        progress = ProgressDialog(self.dialog, a.progress_title, a.progress_text)

        def load_in_background():
            try:
                entries = a.fetch_entries()
                self.all_entries = entries
                self.dialog.after(
                    0,
                    lambda: progress.update_status(
                        "Loading metrics...", f"Fetched {len(entries)} {a.noun_plural}"
                    ),
                )
                ids = [a.metrics_id(e["id"]) for e in entries]
                metrics = a.metrics.fetch_metrics(ids) if ids else {}

                def finalize():
                    progress.close()
                    self.metrics_cache = metrics
                    self.apply_filters()
                    if self.dialog.winfo_exists():
                        a.entries_loaded(entries)

                self.dialog.after(0, finalize)
            except Exception as exc:
                print(f"[Community Browser] Failed to refresh: {exc}")

                def show_error(err=exc):
                    progress.close()
                    self.set_status(a.status_error.format(err), error=a.error_in_red)

                self.dialog.after(0, show_error)

        threading.Thread(target=load_in_background, daemon=True).start()

    def apply_filters(self) -> None:
        a = self.adapter
        search = self.search_var.get().lower()
        filter_value = self.filter_var.get()
        self.filtered = [
            entry
            for entry in self.all_entries
            if a.matches(entry, search, filter_value)
        ]
        a.sort_entries(self.filtered, self.sort_var.get())
        self._display()

    def _display(self) -> None:
        # The window may have closed while the index was loading
        if not self.grid.winfo_exists():
            return
        a = self.adapter
        self._by_id = {e["id"]: e for e in self.filtered}
        entries = [
            GridEntry(e["id"], a.card_text(e), "", lambda e=e: self._thumbnail(e))
            for e in self.filtered
        ]
        self.grid.set_entries(entries, keep_selection=True)
        if entries:
            self.set_status(a.status_loaded.format(len(self.all_entries)))
        elif self.all_entries:
            self.set_status(a.status_no_match)
        else:
            self.set_status(a.status_empty)

    # ---------------------- Thumbnails ----------------------
    def _thumbnail(self, entry: dict[str, Any]):
        """Cached grid thumbnail, or None while it downloads in the background."""
        entry_id = entry["id"]
        if entry_id in self._thumbs or not HAS_PIL:
            return self._thumbs.get(entry_id)
        if entry_id not in self._thumb_jobs:
            self._thumb_jobs.add(entry_id)

            def work():
                try:
                    img = self.adapter.load_thumbnail(entry)
                except Exception:
                    img = None
                self._thumbs[entry_id] = img or no_image_icon()
                # Tk is only touched from the main thread (_poll_thumbnails)
                self._thumb_done.put(entry_id)

            threading.Thread(target=work, daemon=True).start()
        return None

    def retry_thumbnail(self, entry_id: str) -> None:
        """Load the grid thumbnail again if the first download found none."""
        thumb = self._thumbs.get(entry_id)
        if thumb is None or thumb is no_image_icon():
            self._thumbs.pop(entry_id, None)
            self._thumb_jobs.discard(entry_id)
            self.grid.refresh_icon(entry_id)

    def _poll_thumbnails(self) -> None:
        if not self.grid.winfo_exists():
            return
        while True:
            try:
                key = self._thumb_done.get_nowait()
            except queue.Empty:
                break
            self.grid.refresh_icon(key)
        self.grid.after(100, self._poll_thumbnails)

    # ---------------------- Preview ----------------------
    def _on_grid_select(self, keys: list) -> None:
        if keys and keys[0] in self._by_id:
            self.preview(self._by_id[keys[0]])

    def preview(self, entry: dict[str, Any]) -> None:
        self.adapter.render_preview(entry)

    def entry_metrics(self, entry: dict[str, Any]) -> dict:
        return self.metrics_cache.get(self.adapter.metrics_id(entry.get("id", "")), {})

    def metrics_label_text(self, entry: dict[str, Any]) -> str:
        metrics = self.entry_metrics(entry)
        return metrics_text(
            metrics.get(self.adapter.like_field, 0), metrics.get("downloads", 0)
        )

    def update_metrics(self, entry_id: str) -> None:
        metrics_id = self.adapter.metrics_id(entry_id)
        fresh = self.adapter.metrics.fetch_metrics([metrics_id])
        if fresh:
            self.metrics_cache.update(fresh)

    def add_metrics_row(self, parent, entry: dict[str, Any], pady) -> None:
        """Like/download counts plus the Like and Report buttons."""
        a = self.adapter
        ctk.CTkLabel(
            parent,
            text=self.metrics_label_text(entry),
            font=ds.SMALL,
            text_color=ds.MUTED,
            anchor="w",
        ).pack(fill=ctk.X, pady=pady)

        metrics_id = a.metrics_id(entry.get("id", ""))
        has_liked = a.metrics.has_user_liked(metrics_id)

        def vote_like():
            if has_liked:
                return
            a.metrics.like(metrics_id)
            self.update_metrics(entry.get("id", ""))
            self.preview(entry)

        def report():
            message = ask_report(
                self.dialog,
                a.noun_title,
                entry.get("name", a.unnamed),
                entry.get("author", "Unknown"),
            )
            if message:
                a.report(entry, message)

        like_report_row(parent, has_liked, vote_like, report).pack(anchor=ctk.W)
