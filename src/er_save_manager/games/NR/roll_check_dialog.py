"""Check Roll dialog: pick effects (and curses on deep relics), optionally a
relic type, and see whether the game can roll them and on which relics."""

from __future__ import annotations

from collections.abc import Callable

import customtkinter as ctk

from er_save_manager.games.NR import roll_check
from er_save_manager.games.NR.roll_check import EMPTY
from er_save_manager.ui import dialog_style as ds

_NORMAL, _DEEP = "Normal", "Deep"


class RollCheckDialog(ctk.CTkToplevel):
    """pick_relic(parent, current), pick_effect(parent, title, deep, current)
    and pick_curse(parent, title, current) return the picked id or None.
    create(relic_id, effects, curses) opens New Relic with the rows."""

    def __init__(
        self,
        parent,
        pick_relic: Callable[[object, int], int | None],
        pick_effect: Callable[[object, str, bool, int], int | None],
        pick_curse: Callable[[object, str, int], int | None],
        create: Callable[[int, list[int], list[int]], None],
        icon: Callable[[str, int, int], object],
    ):
        super().__init__(parent)
        self.withdraw()
        self.attributes("-alpha", 0)
        self.title("Check Roll")
        self.transient(parent)
        self.resizable(False, False)
        self._pick_relic = pick_relic
        self._pick_effect = pick_effect
        self._pick_curse = pick_curse
        self._create = create
        self._icon = icon
        self._relic: int | None = None
        self._effects = [EMPTY] * 3
        self._curses = [EMPTY] * 3
        self._verdict: roll_check.Verdict | None = None

        main = ctk.CTkFrame(self, fg_color="transparent")
        main.pack(fill="both", expand=True, padx=20, pady=16)
        ctk.CTkLabel(main, text="Check Roll", font=ds.TITLE_LARGE, anchor="w").pack(
            fill="x"
        )
        ctk.CTkLabel(
            main,
            text="Pick up to three effects. With no relic chosen, every relic "
            "type that can roll them is listed.",
            font=ds.SMALL,
            text_color=ds.MUTED,
            anchor="w",
            justify="left",
            wraplength=560,
        ).pack(fill="x", pady=(4, 12))

        card = ctk.CTkFrame(main, fg_color=ds.BOX, corner_radius=8)
        card.pack(fill="x")
        line = ctk.CTkFrame(card, fg_color="transparent")
        line.pack(fill="x", padx=8, pady=8)
        self._relic_icon = ctk.CTkLabel(line, text="", width=40)
        self._relic_icon.pack(side="left")
        self._relic_clear = ds.button(
            line, "Clear", self._clear_relic, primary=False, width=70
        )
        self._relic_clear.pack(side="right")
        ds.button(line, "Change...", self._change_relic, primary=False, width=84).pack(
            side="right", padx=(0, 8)
        )
        text = ctk.CTkFrame(line, fg_color="transparent")
        text.pack(side="left", fill="x", expand=True, padx=8)
        self._relic_name = ctk.CTkLabel(text, text="", font=ds.BOLD, anchor="w")
        self._relic_name.pack(fill="x")
        self._relic_hint = ctk.CTkLabel(
            text, text="", font=ds.SMALL, text_color=ds.MUTED, anchor="w"
        )
        self._relic_hint.pack(fill="x")

        kind = ctk.CTkFrame(main, fg_color="transparent")
        kind.pack(fill="x", pady=(10, 0))
        ctk.CTkLabel(kind, text="Relic type:", width=80, anchor="w").pack(side="left")
        self._kind = ctk.CTkSegmentedButton(
            kind, values=[_NORMAL, _DEEP], command=lambda _v: self._update()
        )
        self._kind.set(_NORMAL)
        self._kind.pack(side="left")
        self._kind_hint = ctk.CTkLabel(
            kind, text="", font=ds.SMALL, text_color=ds.MUTED
        )
        self._kind_hint.pack(side="left", padx=(10, 0))

        ctk.CTkLabel(main, text="Effects", font=ds.BOLD, anchor="w").pack(
            fill="x", pady=(12, 4)
        )
        self._rows = [self._build_row(main, j) for j in range(3)]

        box = ctk.CTkFrame(main, fg_color=ds.BOX, corner_radius=8)
        box.pack(fill="x", pady=(12, 0))
        self._head = ctk.CTkLabel(box, text="", font=ds.BOLD, anchor="w")
        self._head.pack(fill="x", padx=12, pady=(10, 2))
        self._body = ctk.CTkLabel(
            box, text="", font=ds.FONT, anchor="w", justify="left", wraplength=540
        )
        self._body.pack(fill="x", padx=12, pady=(0, 10))

        btns = ctk.CTkFrame(main, fg_color="transparent")
        btns.pack(fill="x", pady=(16, 0))
        ds.button(btns, "Close", self.destroy, primary=False, width=90).pack(
            side="right"
        )
        self._create_btn = ds.button(
            btns, "Create Relic...", self._on_create, width=120
        )
        self.bind("<Escape>", lambda _e: self.destroy())

        self._update()
        ds.finish(self, parent, width=600)

    def _build_row(self, parent, j: int) -> dict:
        card = ctk.CTkFrame(parent, fg_color=ds.BOX, corner_radius=8)
        card.pack(fill="x", pady=3)
        line = ctk.CTkFrame(card, fg_color="transparent")
        line.pack(fill="x", padx=8, pady=6)
        icon = ctk.CTkLabel(line, text="", width=28)
        icon.pack(side="left")
        clear = ds.button(
            line, "Clear", lambda: self._set_effect(j, EMPTY), primary=False, width=70
        )
        clear.pack(side="right")
        ds.button(
            line,
            "Change...",
            lambda: self._change_effect(j),
            primary=False,
            width=84,
        ).pack(side="right", padx=(0, 8))
        name = ctk.CTkLabel(
            line, text="", font=ds.FONT, anchor="w", justify="left", wraplength=330
        )
        name.pack(side="left", fill="x", expand=True, padx=8)

        curse = ctk.CTkFrame(card, fg_color="transparent")
        c_icon = ctk.CTkLabel(curse, text="", width=22)
        c_icon.pack(side="left")
        c_clear = ds.button(
            curse,
            "Clear",
            lambda: self._set_curse(j, EMPTY),
            primary=False,
            width=70,
            height=26,
        )
        c_clear.pack(side="right")
        ds.button(
            curse,
            "Change...",
            lambda: self._change_curse(j),
            primary=False,
            width=84,
            height=26,
        ).pack(side="right", padx=(0, 8))
        c_name = ctk.CTkLabel(
            curse, text="", font=ds.SMALL, anchor="w", justify="left", wraplength=300
        )
        c_name.pack(side="left", fill="x", expand=True, padx=8)
        return {
            "icon": icon,
            "name": name,
            "clear": clear,
            "curse": curse,
            "c_icon": c_icon,
            "c_name": c_name,
            "c_clear": c_clear,
        }

    # --- state ----------------------------------------------------------

    def _deep(self) -> bool:
        if self._relic is not None:
            from er_save_manager.games.NR.item_db import get_relic

            row = get_relic(self._relic)
            return bool(row and row["deep"])
        return self._kind.get() == _DEEP

    def _regrab(self) -> None:
        # A picker takes the grab while it is open
        if self.winfo_exists():
            self.grab_set()
            self.focus_set()

    def _change_relic(self) -> None:
        picked = self._pick_relic(self, self._relic if self._relic is not None else -1)
        self._regrab()
        if picked is not None and picked != EMPTY:
            self._relic = picked
            self._update()

    def _clear_relic(self) -> None:
        self._relic = None
        self._update()

    def _change_effect(self, j: int) -> None:
        picked = self._pick_effect(
            self, f"Select Effect {j + 1}", self._deep(), self._effects[j]
        )
        self._regrab()
        if picked is not None:
            self._set_effect(j, picked)

    def _change_curse(self, j: int) -> None:
        picked = self._pick_curse(self, f"Select Curse {j + 1}", self._curses[j])
        self._regrab()
        if picked is not None:
            self._set_curse(j, picked)

    def _set_effect(self, j: int, effect: int) -> None:
        self._effects[j] = effect
        if effect == EMPTY:
            self._curses[j] = EMPTY
        self._update()

    def _set_curse(self, j: int, curse: int) -> None:
        self._curses[j] = curse
        self._update()

    def _rows_for_create(self) -> tuple[list[int], list[int]]:
        """Filled rows first, as New Relic shows one card per relic slot."""
        deep = self._deep()
        rows = [
            (e, c if deep else EMPTY)
            for e, c in zip(self._effects, self._curses, strict=True)
            if e != EMPTY
        ]
        rows += [(EMPTY, EMPTY)] * (3 - len(rows))
        return [e for e, _ in rows], [c for _, c in rows]

    def _on_create(self) -> None:
        if self._verdict is None or not self._verdict.ok:
            return
        effects, curses = self._rows_for_create()
        relic = self._verdict.relics[0]
        self.destroy()
        self._create(relic, effects, curses)

    # --- view -----------------------------------------------------------

    def _update(self) -> None:
        from er_save_manager.games.NR.item_db import effect_name, relic_name

        deep = self._deep()
        if self._relic is not None:
            self._relic_icon.configure(image=self._icon("relic", self._relic, 40))
            self._relic_name.configure(text=relic_name(self._relic))
            self._relic_hint.configure(text="Checks this relic only")
            self._relic_clear.configure(state="normal")
            self._kind.set(_DEEP if deep else _NORMAL)
            self._kind.configure(state="disabled")
            self._kind_hint.configure(text="Set by the chosen relic")
        else:
            self._relic_icon.configure(image=None)
            self._relic_name.configure(text="Any relic")
            self._relic_hint.configure(
                text="Every deep relic type" if deep else "Every normal relic type"
            )
            self._relic_clear.configure(state="disabled")
            self._kind.configure(state="normal")
            self._kind_hint.configure(
                text="Deep relics can carry curse effects" if deep else ""
            )

        for j, row in enumerate(self._rows):
            e, c = self._effects[j], self._curses[j]
            row["icon"].configure(
                image=self._icon("effect", e, 26) if e != EMPTY else None
            )
            row["name"].configure(text=effect_name(e) if e != EMPTY else "(empty)")
            row["clear"].configure(state="normal" if e != EMPTY else "disabled")
            if deep:
                row["curse"].pack(fill="x", padx=(44, 8), pady=(0, 6))
            else:
                row["curse"].pack_forget()
            row["c_icon"].configure(
                image=self._icon("effect", c, 20) if c != EMPTY else None
            )
            row["c_name"].configure(
                text=f"Curse: {effect_name(c)}" if c != EMPTY else "Curse: (none)",
                text_color=ds.ERROR if c != EMPTY else ds.MUTED,
            )
            row["c_clear"].configure(state="normal" if c != EMPTY else "disabled")

        self._verdict = roll_check.check_roll(
            self._effects, self._curses, deep, self._relic
        )
        v = self._verdict
        if v is None:
            self._head.configure(text="Pick an effect to check.", text_color=ds.MUTED)
            self._body.configure(text="")
            self._body.pack_forget()
        else:
            if v.ok:
                self._head.configure(
                    text="The game can roll these effects", text_color=ds.FOUND
                )
                names = [relic_name(r) for r in v.relics]
                self._body.configure(text=f"On {', '.join(names)}.")
            else:
                self._head.configure(
                    text="The game cannot roll these effects", text_color=ds.ERROR
                )
                self._body.configure(text="\n".join(f"• {m}" for m in v.reasons))
            self._body.pack(fill="x", padx=12, pady=(0, 10))
        if v is not None and v.ok:
            self._create_btn.pack(side="right", padx=(0, 8))
        else:
            self._create_btn.pack_forget()
        if self.winfo_ismapped():
            ds.refit(self)
