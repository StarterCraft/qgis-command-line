"""Alias editor: a table of ALIAS → command id with live resolution, a search
field (Enter creates or opens the typed alias; matching commands without an
alias are listed at the bottom of the table, ready for an alias), and two sort
orders."""

from qgis.PyQt.QtCore import QEvent, Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QFont
from qgis.PyQt.QtWidgets import (
    QAbstractItemDelegate, QAbstractItemView, QComboBox, QCompleter, QDialog, QDialogButtonBox,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QStyledItemDelegate,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from .aliases import layout_swap, pair_order
from .commands import KIND_LOCATOR, norm
from .i18n import tr

COL_ALIAS, COL_ID, COL_TITLE = 0, 1, 2
CANDIDATE = Qt.ItemDataRole.UserRole + 1  # on the alias item: a suggested command, no alias yet
SORT_COMMAND, SORT_ALIAS = "command", "alias"


def alias_order(pair):
    """Sort key for (ALIAS, command id) by alias: Latin before Cyrillic, then
    alphabetically; rows still being filled in go last."""
    alias, cid = pair
    return (not alias, alias.upper(), cid.casefold())


def valid_alias(text):
    text = (text or "").strip()
    return bool(text) and not any(ch.isspace() for ch in text) and not any(ch in ",;#" for ch in text)


class _AliasDelegate(QStyledItemDelegate):
    """Enter or Tab after typing an alias moves on to that row's command cell."""

    def eventFilter(self, editor, ev):
        if ev.type() == QEvent.Type.KeyPress and ev.key() in (
                Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab):
            self.commitData.emit(editor)
            self.closeEditor.emit(editor, QAbstractItemDelegate.EndEditHint.EditNextItem)
            return True
        return super().eventFilter(editor, ev)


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
    MIN_CANDIDATE_SCORE = 400  # registry score: id/title substring or better
    MAX_CANDIDATES = 12
    def __init__(self, registry, aliases, theme, parent=None):
        super().__init__(parent)
        self.registry = registry
        self.aliases = aliases
        self.setWindowTitle(tr("Command Line Aliases"))
        self.resize(820, 560)

        # search + sort -------------------------------------------------------
        self.search = QLineEdit(self)
        self.search.setPlaceholderText(tr("Find an alias or a command…"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._on_search)
        self.search.installEventFilter(self)  # Enter creates/opens the typed alias
        self.sort = QComboBox(self)
        self.sort.addItem(tr("By command"), SORT_COMMAND)
        self.sort.addItem(tr("By alias"), SORT_ALIAS)
        self.sort.currentIndexChanged.connect(lambda _i: self._resort())
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(QLabel(tr("Sort:")))
        top.addWidget(self.sort)

        # what Enter will do, and where the matching commands are
        self.hint = QLabel(self)
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet(f"color: {theme.hex('comment')};")
        self.hint.hide()

        # table ---------------------------------------------------------------
        self.table = QTableWidget(0, 3, self)
        self.table.setHorizontalHeaderLabels([tr("Alias"), tr("Command id"), tr("Resolves to")])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(COL_TITLE, QHeaderView.ResizeMode.Stretch)
        hh.setSectionsClickable(True)
        hh.sectionClicked.connect(self._header_clicked)
        self.table.setColumnWidth(COL_ALIAS, 100)
        self.table.setColumnWidth(COL_ID, 280)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setFont(theme.font)
        self.table.setSortingEnabled(False)  # sorted on demand, never while editing
        self.table.setItemDelegateForColumn(COL_ALIAS, _AliasDelegate(self.table))
        ids = sorted(c.id for c in registry.all())
        self.table.setItemDelegateForColumn(COL_ID, _IdDelegate(ids, self.table))
        self.table.itemChanged.connect(self._changed)

        # buttons -------------------------------------------------------------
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
            b.setAutoDefault(False)
            btns.addWidget(b)
        btns.addStretch(1)
        btns.addWidget(bb)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.hint)
        lay.addWidget(self.table)
        lay.addLayout(btns)
        self._fill(self.aliases.items())
        self.search.setFocus()

    def eventFilter(self, obj, ev):
        # Enter in the search field creates or opens the typed alias. It is consumed here:
        # otherwise it would reach the dialog and press OK, which
        # QDialogButtonBox makes the default button when shown.
        if obj is self.search and ev.type() == QEvent.Type.KeyPress and ev.key() in (
                Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._enter()
            return True
        return super().eventFilter(obj, ev)

    # ---------------------------------------------------------------- rows
    def _rows(self):
        """All rows as (alias, command id), including half-filled ones."""
        out = []
        for r in range(self.table.rowCount()):
            a = self.table.item(r, COL_ALIAS)
            c = self.table.item(r, COL_ID)
            out.append(((a.text() if a else "").strip().upper(), (c.text() if c else "").strip()))
        return out

    def _sort_key(self):
        return alias_order if self.sort.currentData() == SORT_ALIAS else pair_order

    def _fill(self, pairs):
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        complete = [p for p in pairs if p[0] and p[1]]
        partial = [p for p in pairs if not (p[0] and p[1])]
        for alias, cid in sorted(complete, key=self._sort_key()) + partial:
            self._append_row(alias, cid)
        self.table.blockSignals(False)
        self._apply_filter()

    def _is_candidate(self, r):
        it = self.table.item(r, COL_ALIAS)
        return bool(it and it.data(CANDIDATE))

    def _resort(self):
        self._fill([p for r, p in enumerate(self._rows()) if not self._is_candidate(r)])
        self._refresh_candidates()

    def _header_clicked(self, section):
        if section == COL_ALIAS:
            self.sort.setCurrentIndex(self.sort.findData(SORT_ALIAS))
        elif section in (COL_ID, COL_TITLE):
            self.sort.setCurrentIndex(self.sort.findData(SORT_COMMAND))

    def _append_row(self, alias, cid):
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setItem(r, COL_ALIAS, QTableWidgetItem(alias))
        self.table.setItem(r, COL_ID, QTableWidgetItem(cid))
        res = QTableWidgetItem(self._resolve(cid))
        res.setFlags(res.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.table.setItem(r, COL_TITLE, res)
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
        if item.column() == COL_ALIAS:
            item.setText(item.text().strip().upper())
            if item.text() and item.data(CANDIDATE):
                self._style_row(r, candidate=False)  # got an alias: a regular row now
        elif item.column() == COL_ID:
            item.setText(item.text().strip())
            self.table.item(r, COL_TITLE).setText(self._resolve(item.text()))
        self.table.blockSignals(False)
        self._update_hint()

    def _style_row(self, r, candidate):
        self.table.item(r, COL_ALIAS).setData(CANDIDATE, candidate)
        dim = self.table.palette().placeholderText() if candidate else self.table.palette().text()
        for c in (COL_ID, COL_TITLE):
            it = self.table.item(r, c)
            f = QFont(self.table.font())
            f.setItalic(candidate)
            it.setFont(f)
            it.setForeground(dim)
        self.table.item(r, COL_ALIAS).setToolTip(tr("Type an alias for this command") if candidate else "")

    # --------------------------------------------------------------- search
    def _query_variants(self):
        q = self.search.text().strip()
        if not q:
            return []
        out = [q]
        sw = layout_swap(q)
        if sw:
            out.append(sw)
        return out

    def _on_search(self, *_args):
        self._apply_filter()
        self._refresh_candidates()

    def _refresh_candidates(self):
        """Commands that match the search and have no alias yet are listed at the
        bottom of the table, dimmed; typing an alias into one makes it a row."""
        self.table.blockSignals(True)
        for r in reversed(range(self.table.rowCount())):
            if self._is_candidate(r) and not self.table.item(r, COL_ALIAS).text().strip():
                self.table.removeRow(r)
        q = self.search.text().strip()
        if q:
            taken = {c for _a, c in self._rows() if c}
            n = 0
            for sc, c, _al in self.registry.search(q):
                if n >= self.MAX_CANDIDATES or sc < self.MIN_CANDIDATE_SCORE:
                    break
                if c.kind == KIND_LOCATOR or c.hidden or c.id in taken:
                    continue
                r = self._append_row("", c.id)
                self._style_row(r, candidate=True)
                taken.add(c.id)
                n += 1
        self.table.blockSignals(False)
        self._update_hint()

    def _apply_filter(self, *_args):
        variants = [norm(v) for v in self._query_variants()]
        rows = self._rows()
        for r in range(self.table.rowCount()):
            if not variants:
                self.table.setRowHidden(r, False)
                continue
            hay = " ".join(norm(self.table.item(r, c).text()) for c in (COL_ALIAS, COL_ID, COL_TITLE)
                           if self.table.item(r, c))
            alias, cid = rows[r]
            if not (alias and cid):
                self.table.setRowHidden(r, False)  # a row being filled in stays visible
                continue
            self.table.setRowHidden(r, not any(v in hay for v in variants))
        self._update_hint()

    def _exact_alias_row(self):
        """Row of the alias typed in the search field (also in the wrong layout)."""
        rows = self._rows()
        for v in self._query_variants():
            for r, (a, _c) in enumerate(rows):
                if a and a == v.upper():
                    return r
        return None

    def enter_action(self):
        """What Enter in the search field does: ("edit", row) for an existing
        alias, ("create", ALIAS) for a new one, None if the text can't be one."""
        q = self.search.text().strip()
        if not q:
            return None
        r = self._exact_alias_row()
        if r is not None:
            return ("edit", r)
        return ("create", q.upper()) if valid_alias(q) else None

    def candidates(self):
        return [self._rows()[r][1] for r in range(self.table.rowCount()) if self._is_candidate(r)]

    def _update_hint(self):
        parts = []
        act = self.enter_action()
        if act is not None:
            kind, val = act
            if kind == "edit":
                a, cid = self._rows()[val]
                parts.append(tr("Enter: change the command of {0} (now {1})", a, self._title(cid)))
            else:
                parts.append(tr("Enter: create alias {0}", val))
        if any(self._is_candidate(r) for r in range(self.table.rowCount())):
            parts.append(tr("Commands without an alias are at the bottom: type an alias in the first column"))
        self.hint.setText("   ·   ".join(parts))
        self.hint.setVisible(bool(parts))

    def _title(self, cid):
        c = self.registry.get(cid)
        return c.title if c is not None else cid

    def _enter(self):
        act = self.enter_action()
        if act is None:
            return
        kind, val = act
        if kind == "edit":
            self._edit_cell(val, COL_ID)
        else:
            self._edit_cell(self._new_row(val, ""), COL_ID)

    def _new_row(self, alias, cid):
        self.table.blockSignals(True)
        r = self._append_row(alias, cid)
        self.table.blockSignals(False)
        self._update_hint()
        return r

    def _edit_cell(self, row, col):
        self.table.setRowHidden(row, False)
        item = self.table.item(row, col)
        self.table.setCurrentItem(item)
        self.table.scrollToItem(item)
        self.table.setFocus()
        self.table.editItem(item)

    # -------------------------------------------------------------- buttons
    def _add(self):
        self._edit_cell(self._new_row("", ""), COL_ALIAS)

    def _remove(self):
        for r in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(r)
        self._update_hint()

    def _reset(self):
        if QMessageBox.question(self, self.windowTitle(),
                                tr("Reset all aliases to the defaults shipped with the plugin?")) \
                == QMessageBox.StandardButton.Yes:
            self.aliases.reset_defaults()
            self._fill(self.aliases.items())
            self._refresh_candidates()

    def pairs(self):
        return [(a, c) for a, c in self._rows() if a and c and valid_alias(a)]

    def accept(self):
        self.aliases.set_all(self.pairs())
        self.aliases.save()
        super().accept()
