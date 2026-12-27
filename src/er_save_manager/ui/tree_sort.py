"""Sort a ttk.Treeview by clicking a column heading; a second click on the
same heading reverses the order. The heading of the sorted column shows an
arrow. Child rows sort within their parent."""

from __future__ import annotations

import re

_UP = " ▲"
_DOWN = " ▼"


def _key(text: str) -> tuple:
    """Numbers (with thousands separators) sort by value and before text;
    digit runs inside text sort by value ("3/10" before "10/12"); a
    trailing staged mark " *" is ignored."""
    plain = text.removesuffix(" *").strip()
    try:
        return (0, float(plain.replace(",", "")), [])
    except ValueError:
        parts = re.split(r"(\d+)", plain.lower())
        return (1, 0.0, [int(p) if i % 2 else p for i, p in enumerate(parts)])


def _headings(tree) -> dict[str, str]:
    """Column ids to heading text; the tree column only when it has a heading."""
    labels = {col: tree.heading(col, "text") for col in tree["columns"]}
    if "tree" in str(tree.cget("show")) and tree.heading("#0", "text"):
        labels = {"#0": tree.heading("#0", "text"), **labels}
    return labels


class TreeSort:
    def __init__(self, tree, labels: dict[str, str] | None = None) -> None:
        """labels maps column ids to heading text; None takes the tree's
        current headings."""
        self.tree = tree
        self.labels = _headings(tree) if labels is None else labels
        self.column: str | None = None
        self.ascending = True
        for col in self.labels:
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
        self._sort("")
        for key, label in self.labels.items():
            mark = (_UP if self.ascending else _DOWN) if key == self.column else ""
            self.tree.heading(key, text=label + mark)

    def _text(self, iid: str) -> str:
        if self.column == "#0":
            return str(self.tree.item(iid, "text"))
        return str(self.tree.set(iid, self.column))

    def _sort(self, parent: str) -> None:
        tree = self.tree
        rows = sorted(
            tree.get_children(parent),
            key=lambda iid: _key(self._text(iid)),
            reverse=not self.ascending,
        )
        for index, iid in enumerate(rows):
            tree.move(iid, parent, index)
            if tree.get_children(iid):
                self._sort(iid)


def sortable(tree) -> TreeSort:
    """Attach a TreeSort on the tree's current headings as tree.sorter."""
    tree.sorter = TreeSort(tree)
    return tree.sorter
