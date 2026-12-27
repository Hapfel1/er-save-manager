"""Dialogs shown while the game blocks a load or write: waiting for the game
to close (continues by itself, Force Close as the fallback), the Skip Check
warning and the read-only notice."""

from __future__ import annotations

import threading
import time

import customtkinter as ctk

from er_save_manager.ui import dialog_style as ds
from er_save_manager.ui import palette

# Process check interval while waiting
_POLL_MS = 1000
# How long Force Close waits for the process to end before reporting failure
_FORCE_TIMEOUT_S = 10.0


class _ProcessWatch:
    """Runs the process check on a worker thread; the UI reads the result.

    Tk calls stay on the UI thread: the worker only sets attributes.
    """

    def __init__(self, process_name: str):
        self.process_name = process_name
        self.running: bool | None = None
        self.busy = False

    def check(self) -> None:
        if self.busy:
            return
        self.busy = True

        def work():
            from er_save_manager.platform import PlatformUtils

            try:
                self.running = PlatformUtils.is_game_running(self.process_name)
            finally:
                self.busy = False

        threading.Thread(target=work, daemon=True).start()


def wait_for_game_close(
    parent, game_name: str, process_name: str, *, load: bool = False
) -> str | None:
    """Wait for game_name to close.

    Returns "closed" once it has, game_mode.SKIP or (load only)
    game_mode.READ_ONLY when the user picked that mode, None on Cancel.
    """
    from er_save_manager.ui import game_mode

    dialog = ds.create(parent, f"Close {game_name} First")
    result: dict[str, str | None] = {"value": None}
    watch = _ProcessWatch(process_name)
    force = {"started": 0.0, "failed": False}

    def close(value: str | None):
        result["value"] = value
        if dialog.winfo_exists():
            dialog.destroy()

    def skip():
        if confirm_skip(dialog):
            close(game_mode.SKIP)

    dialog.protocol("WM_DELETE_WINDOW", lambda: close(None))
    main = ctk.CTkFrame(dialog, fg_color="transparent")
    main.pack(fill="both", expand=True, padx=20, pady=16)
    buttons = [
        {"text": "Skip Check...", "command": skip, "primary": False, "width": 120}
    ]
    if load:
        buttons.append(
            {
                "text": "Open Read Only",
                "command": lambda: close(game_mode.READ_ONLY),
                "width": 130,
            }
        )
    buttons += [
        {
            "text": "Force Close",
            "command": lambda: force_close(),
            "primary": False,
            "width": 110,
        },
        {"text": "Cancel", "command": lambda: close(None), "primary": False},
    ]
    _row, widgets = ds.button_row(main, buttons)
    force_btn = widgets[-2]
    ds.header(main, f"Close {game_name} First", font=ds.TITLE_LARGE)
    ctk.CTkLabel(
        main,
        text=(
            f"{game_name} is running, and it overwrites the save while it "
            "runs. Quit to the desktop from the game's menu: this continues "
            "by itself once the game has closed."
        ),
        font=ds.FONT,
        wraplength=440,
        justify="left",
    ).pack(anchor="w", pady=(10, 8))
    status = ctk.CTkLabel(
        main,
        text="Waiting for the game to close...",
        font=ds.FONT,
        text_color=palette.PURPLE_TEXT,
        wraplength=440,
        justify="left",
    )
    status.pack(anchor="w")
    modes = (
        "Open Read Only shows the save with edits disabled until the game "
        "closes. Skip Check allows edits at the title screen. "
        if load
        else "Skip Check allows edits at the title screen. "
    )
    ctk.CTkLabel(
        main,
        text=modes + "This stays on until it is changed in Settings.",
        font=ds.SMALL,
        text_color=ds.MUTED,
        wraplength=440,
        justify="left",
    ).pack(anchor="w", pady=(8, 0))
    ctk.CTkLabel(
        main,
        text="Force Close ends the game at once and loses progress since its "
        "last autosave.",
        font=ds.SMALL,
        text_color=ds.MUTED,
        wraplength=440,
        justify="left",
    ).pack(anchor="w", pady=(8, 0))

    def force_close():
        from er_save_manager.platform import PlatformUtils

        force_btn.configure(state="disabled")
        status.configure(text="Closing the game...", text_color=palette.PURPLE_TEXT)
        force["started"] = time.monotonic()
        force["failed"] = False
        threading.Thread(
            target=PlatformUtils.kill_game_process, args=(process_name,), daemon=True
        ).start()

    def tick():
        if not dialog.winfo_exists():
            return
        if watch.running is False:
            close("closed")
            return
        started = force["started"]
        if started and time.monotonic() - started > _FORCE_TIMEOUT_S:
            force["started"] = 0.0
            force_btn.configure(state="normal")
            status.configure(
                text=(
                    f"Could not close {game_name}. Quit from the game's menu "
                    "instead; anti-cheat or missing permissions can block "
                    "closing it from here."
                ),
                text_color=palette.WARNING_TEXT,
            )
        watch.check()
        dialog.after(_POLL_MS, tick)

    ds.finish(dialog, parent, min_width=560 if load else 480)
    watch.check()
    dialog.after(_POLL_MS, tick)
    dialog.wait_window()
    return result["value"]


def confirm_skip(parent) -> bool:
    """Warn that edits are kept only at the title screen. True when the user
    ticked the confirmation and chose Skip Check."""
    dialog = ds.create(parent, "Skip Game Running Check")
    result = {"ok": False}

    def close(ok: bool):
        result["ok"] = ok
        if dialog.winfo_exists():
            dialog.destroy()

    dialog.protocol("WM_DELETE_WINDOW", lambda: close(False))
    main = ctk.CTkFrame(dialog, fg_color="transparent")
    main.pack(fill="both", expand=True, padx=20, pady=16)
    _row, (skip_btn, _back) = ds.button_row(
        main,
        [
            {"text": "Skip Check", "command": lambda: close(True), "width": 110},
            {"text": "Back", "command": lambda: close(False), "primary": False},
        ],
    )
    skip_btn.configure(state="disabled")
    ds.header(main, "Skip Game Running Check", icon="⚠", font=ds.TITLE_LARGE)
    warning = ctk.CTkFrame(
        main,
        fg_color=palette.WARNING_TINT,
        border_color=palette.WARNING_TEXT,
        border_width=1,
        corner_radius=8,
    )
    warning.pack(fill="x", pady=(12, 8))
    ctk.CTkLabel(
        warning,
        text="Only edit while the game is at the title screen with no "
        "character loaded.",
        font=ds.BOLD,
        text_color=palette.WARNING_TEXT,
        wraplength=460,
        justify="left",
    ).pack(anchor="w", padx=12, pady=(10, 2))
    ctk.CTkLabel(
        warning,
        text="With a character loaded, the game keeps its own copy of the "
        "save: it writes over your edits, and writes can be refused or break "
        "the save.",
        font=ds.FONT,
        text_color=palette.WARNING_TEXT,
        wraplength=460,
        justify="left",
    ).pack(anchor="w", padx=12, pady=(0, 10))
    ctk.CTkLabel(
        main,
        text="This stays on for every game until it is changed in Settings, "
        "Game running. Backups are still made before each write.",
        font=ds.FONT,
        wraplength=480,
        justify="left",
    ).pack(anchor="w")
    agreed = ctk.BooleanVar(value=False)
    ctk.CTkCheckBox(
        main,
        text="I have read this and only edit at the title screen",
        variable=agreed,
        font=ds.FONT,
        command=lambda: skip_btn.configure(
            state="normal" if agreed.get() else "disabled"
        ),
    ).pack(anchor="w", pady=(12, 0))
    ds.finish(dialog, parent, min_width=520)
    dialog.wait_window()
    return result["ok"]


def edits_disabled(parent, game_name: str) -> bool:
    """Tell the user a write was stopped by read-only mode. True when they
    switched to Skip Check through Allow Edits."""
    from er_save_manager.ui import game_mode

    dialog = ds.create(parent, "Edits Disabled")
    result = {"ok": False}

    def close(ok: bool):
        result["ok"] = ok
        if dialog.winfo_exists():
            dialog.destroy()

    def allow():
        if confirm_skip(dialog):
            close(True)

    dialog.protocol("WM_DELETE_WINDOW", lambda: close(False))
    main = ctk.CTkFrame(dialog, fg_color="transparent")
    main.pack(fill="both", expand=True, padx=20, pady=16)
    ds.button_row(
        main,
        [
            {"text": "Allow Edits...", "command": allow, "width": 120},
            {"text": "Cancel", "command": lambda: close(False), "primary": False},
        ],
    )
    ds.header(main, "Edits Disabled", icon="⚠", font=ds.TITLE_LARGE)
    ctk.CTkLabel(
        main,
        text=f"{game_mode.read_only_message(game_name)} Nothing was written. "
        "Edits turn back on when the game closes.",
        font=ds.FONT,
        wraplength=440,
        justify="left",
    ).pack(anchor="w", pady=(10, 0))
    ds.finish(dialog, parent, min_width=480)
    dialog.wait_window()
    return result["ok"]
