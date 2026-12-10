"""Adapter interface between CommunityBrowser and one content kind of one game.

Kind adapters (appearance.py, characters.py) hold the UI and flow of their
content kind; game adapters subclass them with the game's data: repository
folder, slots, stats, file format and save functions.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any

from er_save_manager.community_fetch import metrics_prefix
from er_save_manager.ui.messagebox import CTkMessageBox
from er_save_manager.ui.progress_dialog import ProgressDialog

if TYPE_CHECKING:
    from er_save_manager.ui.dialogs.community.browser import CommunityBrowser


class BrowserAdapter:
    browser: CommunityBrowser
    game = "er"

    # Window and tab text
    window_title = ""
    browse_tab_name = ""
    contribute_tab_name = ""
    browse_title = ""
    noun_title = ""
    noun_plural = ""
    unnamed = "Unknown"

    # Browse tab layout
    filter_values: list[str] = []
    filter_width = 140
    sort_values = ["Recent", "Likes", "Downloads", "Name"]
    cell_height = 214
    icon_size = 128
    panel_width = 460

    # Status line and progress text; status_error takes the exception
    progress_title = ""
    progress_text = ""
    status_loading = ""
    status_loaded = ""
    status_empty = ""
    status_no_match = ""
    status_error = "{}"
    error_in_red = False

    # Index field holding the submission date, and the metrics field for likes
    created_field = "created"
    like_field = "likes"

    # Content kind as the Supabase submission and report RPCs name it
    kind = ""

    metrics: Any

    @property
    def dialog(self):
        return self.browser.dialog

    def metrics_id(self, entry_id: str) -> str:
        return metrics_prefix(self.game) + entry_id

    def build_extra_tabs(self, tabview) -> None:
        """Tabs between Browse and Contribute."""

    def entries_loaded(self, entries: list[dict[str, Any]]) -> None:
        """Called on the UI thread with every fetched entry."""

    # ---------------------- Index ----------------------
    def fetch_entries(self) -> list[dict[str, Any]]:
        """Index entries with a string id (runs in a worker thread)."""
        raise NotImplementedError

    def matches(self, entry: dict[str, Any], search: str, filter_value: str) -> bool:
        raise NotImplementedError

    def sort_key(self, mode: str, entry: dict[str, Any]):
        if mode == "Likes" or mode == "Downloads":
            field = self.like_field if mode == "Likes" else "downloads"
            metrics = self.browser.entry_metrics(entry)
            return (metrics.get(field, 0), entry.get(self.created_field, ""))
        if mode == "Name":
            return entry.get("name", "").lower()
        return entry.get(self.created_field, "")

    def sort_entries(self, entries: list[dict[str, Any]], mode: str) -> None:
        entries.sort(key=lambda e: self.sort_key(mode, e), reverse=mode != "Name")

    def card_text(self, entry: dict[str, Any]) -> str:
        raise NotImplementedError

    def load_thumbnail(self, entry: dict[str, Any]):
        """PIL image for the grid, or None (runs in a worker thread)."""
        raise NotImplementedError

    # ---------------------- UI ----------------------
    def build_preview_panel(self, panel) -> None:
        raise NotImplementedError

    def render_preview(self, entry: dict[str, Any]) -> None:
        raise NotImplementedError

    def build_contribute_tab(self, tab) -> None:
        raise NotImplementedError

    def report(self, entry: dict[str, Any], message: str) -> None:
        """Send a report to the Supabase reports table."""
        from er_save_manager import community_dropbox

        try:
            community_dropbox.report(self.game, self.kind, entry.get("id", ""), message)
        except community_dropbox.DropBoxError as exc:
            CTkMessageBox.showerror("Report Not Sent", str(exc), parent=self.dialog)
            return
        CTkMessageBox.showinfo(
            "Report Sent",
            "Thanks. The report goes to the maintainer for review.",
            parent=self.dialog,
        )

    def run_submit(self, submission) -> None:
        """Upload a community_dropbox.Submission in a worker thread."""
        from er_save_manager import community_dropbox

        progress = ProgressDialog(
            self.dialog, "Submitting", "Uploading to the community library..."
        )

        def work():
            try:
                community_dropbox.submit(submission)
                error = None
            except community_dropbox.DropBoxError as exc:
                error = str(exc)
            except Exception as exc:  # pragma: no cover - UI path
                error = f"Unexpected error: {exc}"

            def done():
                progress.close()
                if error:
                    CTkMessageBox.showerror(
                        "Submission Failed", error, parent=self.dialog
                    )
                    return
                CTkMessageBox.showinfo(
                    "Submission Sent",
                    f"'{submission.name.strip()}' is waiting for review. It shows "
                    "up in the browser once it is published.",
                    parent=self.dialog,
                )

            self.dialog.after(0, done)

        threading.Thread(target=work, daemon=True).start()
