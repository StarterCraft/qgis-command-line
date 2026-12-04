"""Alias editor: a table of ALIAS → command id with live resolution, a search
field that offers to create or change aliases, and two sort orders."""

from qgis.PyQt.QtCore import QEvent, Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (
    QAbstractItemDelegate, QAbstractItemView, QComboBox, QCompleter, QDialog, QDialogButtonBox,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QStyledItemDelegate,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from .aliases import layout_swap, pair_order
from .commands import KIND_LOCATOR, norm
from .i18n import tr

COL_ALIAS, COL_ID, COL_TITLE = 0, 1, 2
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
    MIN_OFFER_SCORE = 400  # registry score: id/title substring or better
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
        self.search.textChanged.connect(self._apply_filter)
        self.search.installEventFilter(self)  # Enter runs the first offer
        self.sort = QComboBox(self)
        self.sort.addItem(tr("By command"), SORT_COMMAND)
        self.sort.addItem(tr("By alias"), SORT_ALIAS)
        self.sort.currentIndexChanged.connect(lambda _i: self._resort())
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(QLabel(tr("Sort:")))
        top.addWidget(self.sort)

        # offers shown under the search field --------------------------------
        self.offer_alias = QPushButton(self)
        self.offer_alias.clicked.connect(self._do_offer_alias)
        self.offer_cmd = QPushButton(self)
        self.offer_cmd.clicked.connect(self._do_offer_cmd)
        offers = QHBoxLayout()
        for b in (self.offer_alias, self.offer_cmd):
            b.setFlat(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.hide()
            offers.addWidget(b)
        offers.addStretch(1)
        self._offer_alias = None  # ("edit", row) | ("create", ALIAS)
        self._offer_cmd = None    # command id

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
        lay.addLayout(offers)
        lay.addWidget(self.table)
        lay.addLayout(btns)
        self._fill(self.aliases.items())
        self.search.setFocus()

    def eventFilter(self, obj, ev):
        # Enter in the search field runs the first offer. It is consumed here:
        # otherwise it would reach the dialog and press OK, which
        # QDialogButtonBox makes the default button when shown.
        if obj is self.search and ev.type() == QEvent.Type.KeyPress and ev.key() in (
                Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._run_first_offer()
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

    def _resort(self):
        self._fill(self._rows())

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
        elif item.column() == COL_ID:
            item.setText(item.text().strip())
            self.table.item(r, COL_TITLE).setText(self._resolve(item.text()))
        self.table.blockSignals(False)
        self._update_offers()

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
        self._update_offers()

    def _update_offers(self):
        """Typed an alias: offer to change it (exists) or to create it. Typed a
        command: offer an alias for the best match that has none yet."""
        self._offer_alias = self._offer_cmd = None
        q = self.search.text().strip()
        rows = self._rows()
        if q:
            exact = None
            for v in self._query_variants():
                for r, (a, _c) in enumerate(rows):
                    if a and a == v.upper():
                        exact = r
                        break
                if exact is not None:
                    break
            if exact is not None:
                self._offer_alias = ("edit", exact)
            elif valid_alias(q):
                self._offer_alias = ("create", q.upper())
            # only the best match, and only a real one (not a loose subsequence)
            with_alias = {c for a, c in rows if a and c}
            best = next(((sc, c) for sc, c, _al in self.registry.search(q)[:5]
                         if c.kind != KIND_LOCATOR and not c.hidden), None)
            if best is not None and best[0] >= self.MIN_OFFER_SCORE and best[1].id not in with_alias:
                self._offer_cmd = best[1].id

        if self._offer_alias is None:
            self.offer_alias.hide()
        else:
            kind, val = self._offer_alias
            if kind == "edit":
                a, cid = rows[val]
                self.offer_alias.setText(tr("Change alias {0} (→ {1})", a, self._title(cid)))
            else:
                self.offer_alias.setText(tr("Create alias {0}…", val))
            self.offer_alias.show()
        if self._offer_cmd is None:
            self.offer_cmd.hide()
        else:
            self.offer_cmd.setText(tr("Create an alias for “{0}”  ({1})…", self._title(self._offer_cmd), self._offer_cmd))
            self.offer_cmd.show()

    def _title(self, cid):
        c = self.registry.get(cid)
        return c.title if c is not None else cid

    def offers(self):
        """[(kind, value)] currently offered, in the order Enter would pick them."""
        out = []
        if self._offer_alias is not None and self._offer_alias[0] == "edit":
            out.append(self._offer_alias)
        if self._offer_cmd is not None:
            out.append(("command", self._offer_cmd))
        if self._offer_alias is not None and self._offer_alias[0] == "create":
            out.append(self._offer_alias)
        return out

    def _run_first_offer(self):
        offers = self.offers()
        if not offers:
            return
        kind, _v = offers[0]
        if kind == "command":
            self._do_offer_cmd()
        else:
            self._do_offer_alias()

    def _do_offer_alias(self):
        if self._offer_alias is None:
            return
        kind, val = self._offer_alias
        if kind == "edit":
            self._edit_cell(val, COL_ID)
        else:
            self._edit_cell(self._new_row(val, ""), COL_ID)

    def _do_offer_cmd(self):
        if self._offer_cmd is not None:
            self._edit_cell(self._new_row("", self._offer_cmd), COL_ALIAS)

    def _new_row(self, alias, cid):
        self.table.blockSignals(True)
        r = self._append_row(alias, cid)
        self.table.blockSignals(False)
        self._update_offers()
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
        self._update_offers()

    def _reset(self):
        if QMessageBox.question(self, self.windowTitle(),
                                tr("Reset all aliases to the defaults shipped with the plugin?")) \
                == QMessageBox.StandardButton.Yes:
            self.aliases.reset_defaults()
            self._fill(self.aliases.items())

    def pairs(self):
        return [(a, c) for a, c in self._rows() if a and c and valid_alias(a)]

    def accept(self):
        self.aliases.set_all(self.pairs())
        self.aliases.save()
        super().accept()
