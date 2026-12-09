"""Pages that stage the same stored bits: the newest edit drops the others."""

from __future__ import annotations

from types import SimpleNamespace

from er_save_manager.ui.pending import PendingBar, PendingPage


def _page(name: str, staged: dict) -> PendingPage:
    def drop(keys: set) -> None:
        for key in keys:
            staged.pop(key, None)

    return PendingPage(
        name,
        changes=lambda: len(staged),
        prepare=lambda: lambda: None,
        discard=staged.clear,
        details=lambda: [(f"Flag {k}", "Off", str(v)) for k, v in staged.items()],
        claims=lambda: set(staged),
        drop_claims=drop,
    )


def test_claim_drops_other_pages_edits_on_the_same_bits():
    bosses, flags = {100: True, 101: True}, {100: False, 200: True}
    toasts = []
    bar = SimpleNamespace(
        _pages=[_page("Bosses", bosses), _page("Event flags", flags)],
        _update=lambda: None,
        _field_names=PendingBar._field_names,
        _show_toast=lambda text, **_k: toasts.append(text),
    )
    PendingBar._claim(bar, "Event flags", {100})
    assert bosses == {101: True} and flags == {100: False, 200: True}
    assert toasts == [
        "Unstaged on Bosses: Flag 100. The edit on Event flags changes the same data."
    ]
