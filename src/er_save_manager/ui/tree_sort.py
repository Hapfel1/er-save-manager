"""Sort a ttk.Treeview by clicking a column heading; a second click on the
same heading reverses the order. The heading of the sorted column shows an
arrow."""

from __future__ import annotations

_UP = " ▲"
_DOWN = " ▼"


def _key(text: str) -> tuple[int, float, str]:
    """Numbers (with thousands separators) sort by value and before text;
    a trailing staged mark " *" is ignored."""
    plain = text.removesuffix(" *").strip()
    try:
        return (0, float(plain.replace(",", "")), "")
    except ValueError:
        return (1, 0.0, plain.lower())


class TreeSort:
    def __init__(self, tree, labels: dict[str, str]) -> None:
        self.tree = tree
        self.labels = labels
        self.column: str | None = None
        self.ascending = True
        for col in labels:
            tree.heading(col, command=lambda c=col: self.toggle(c))

    def toggle(self, column: str) -> None:
        if column == self.column:
            self.ascending = not self.ascending
        else:
            self.column, self.ascending = column, True
        self.apply()

    def apply(self) -> None:
        """Sort the current rows; call after the tree is refilled."""
        if self.column is None:
            return
        tree, col = self.tree, self.column
        rows = sorted(
            tree.get_children(),
            key=lambda iid: _key(str(tree.set(iid, col))),
            reverse=not self.ascending,
        )
        for index, iid in enumerate(rows):
            tree.move(iid, "", index)
        for key, label in self.labels.items():
            mark = (_UP if self.ascending else _DOWN) if key == col else ""
            tree.heading(key, text=label + mark)
