"""Alias editor: a table of ALIAS → command id with live resolution."""

from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QCompleter, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLineEdit,
    QMessageBox, QPushButton, QStyledItemDelegate, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from .aliases import pair_order
from .i18n import tr


class _IdDelegate(QStyledItemDelegate):
    def __init__(self, ids, parent=None):
        super().__init__(parent)
        self.ids = ids

    def createEditor(self, parent, option, index):
        ed = QLineEdit(parent)
        comp = QCompleter(self.ids, ed)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        ed.setCompleter(comp)
        return ed


class AliasDialog(QDialog):
    def __init__(self, registry, aliases, theme, parent=None):
        super().__init__(parent)
        self.registry = registry
        self.aliases = aliases
        self.setWindowTitle(tr("Command Line Aliases"))
        self.resize(760, 520)

        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels([tr("Alias"), tr("Command id"), tr("Resolves to")])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 90)
        self.table.setColumnWidth(1, 260)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setFont(theme.font)
        self.table.setSortingEnabled(False)
        ids = sorted(c.id for c in registry.all())
        self.table.setItemDelegateForColumn(1, _IdDelegate(ids, self.table))
        self.table.itemChanged.connect(self._changed)

        add = QPushButton(tr("Add"))
        add.clicked.connect(self._add)
        rem = QPushButton(tr("Remove"))
        rem.clicked.connect(self._remove)
        openf = QPushButton(tr("Open file"))
        openf.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.aliases.path)))
        reset = QPushButton(tr("Reset to defaults"))
        reset.clicked.connect(self._reset)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)

        btns = QHBoxLayout()
        for b in (add, rem, openf, reset):
            btns.addWidget(b)
        btns.addStretch(1)
        btns.addWidget(bb)
        lay = QVBoxLayout(self)
        lay.addWidget(self.table)
        lay.addLayout(btns)
        self._fill(self.aliases.items())

    def _fill(self, pairs):
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for alias, cid in sorted(pairs, key=pair_order):
            self._append_row(alias, cid)
        self.table.blockSignals(False)

    def _append_row(self, alias, cid):
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setItem(r, 0, QTableWidgetItem(alias))
        self.table.setItem(r, 1, QTableWidgetItem(cid))
        res = QTableWidgetItem(self._resolve(cid))
        res.setFlags(res.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.table.setItem(r, 2, res)
        return r

    def _resolve(self, cid):
        if not cid:
            return ""
        c = self.registry.get(cid)
        if c is None:
            return "⚠ " + tr("not found")
        return f"{c.title}   [{c.context}]" if c.context else c.title

    def _changed(self, item):
        r = item.row()
        self.table.blockSignals(True)
        if item.column() == 0:
            item.setText(item.text().strip().upper())
        elif item.column() == 1:
            item.setText(item.text().strip())
            self.table.item(r, 2).setText(self._resolve(item.text()))
        self.table.blockSignals(False)

    def _add(self):
        self.table.blockSignals(True)
        r = self._append_row("", "")
        self.table.blockSignals(False)
        self.table.scrollToBottom()
        self.table.editItem(self.table.item(r, 0))

    def _remove(self):
        for r in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(r)

    def _reset(self):
        if QMessageBox.question(self, self.windowTitle(),
                                tr("Reset all aliases to the defaults shipped with the plugin?")) \
                == QMessageBox.StandardButton.Yes:
            self.aliases.reset_defaults()
            self._fill(self.aliases.items())

    def pairs(self):
        out = []
        for r in range(self.table.rowCount()):
            a = (self.table.item(r, 0).text() if self.table.item(r, 0) else "").strip().upper()
            c = (self.table.item(r, 1).text() if self.table.item(r, 1) else "").strip()
            if a and c and " " not in a:
                out.append((a, c))
        return out

    def accept(self):
        self.aliases.set_all(self.pairs())
        self.aliases.save()
        super().accept()
