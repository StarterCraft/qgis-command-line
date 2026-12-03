"""Suggestion list: an overlay child of the main window (never steals focus)."""

from qgis.PyQt.QtCore import QAbstractListModel, QModelIndex, QPoint, QRect, QSize, Qt, pyqtSignal, QEvent
from qgis.PyQt.QtGui import QColor, QFontMetrics, QPen
from qgis.PyQt.QtWidgets import QAbstractItemView, QListView, QStyle, QStyledItemDelegate

from .compat import enum_value
from .commands import KIND_ALG, KIND_LOCATOR, KIND_META, KIND_PAGE

ROLE_ITEM = Qt.ItemDataRole.UserRole + 1

KIND_COLOR = {KIND_ALG: "method", KIND_PAGE: "string", KIND_META: "class", KIND_LOCATOR: "number"}


class Suggestion:
    __slots__ = ("command", "aliases", "score", "header")

    def __init__(self, command, aliases=(), score=0, header=None):
        self.command = command
        self.aliases = list(aliases)
        self.score = score
        self.header = header  # non-selectable info row text


class SuggestionModel(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = []

    def set_items(self, items):
        self.beginResetModel()
        self.items = list(items)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        it = self.items[index.row()]
        if role == ROLE_ITEM:
            return it
        if role == Qt.ItemDataRole.DisplayRole:
            return it.header or it.command.title
        if role == Qt.ItemDataRole.ToolTipRole and it.command is not None:
            c = it.command
            return f"{c.title}\n{c.id}\n{c.context}".strip()
        return None

    def flags(self, index):
        if index.isValid() and self.items[index.row()].header:
            return Qt.ItemFlag.ItemIsEnabled
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable


class SuggestionDelegate(QStyledItemDelegate):
    ALIAS_CHARS = 8

    def __init__(self, theme, parent=None):
        super().__init__(parent)
        self.theme = theme

    def sizeHint(self, option, index):
        fm = QFontMetrics(self.theme.font)
        return QSize(200, fm.height() + 6)

    def paint(self, painter, option, index):
        it = index.data(ROLE_ITEM)
        t = self.theme
        r = option.rect
        painter.save()
        painter.setFont(t.font)
        fm = QFontMetrics(t.font)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if selected:
            painter.fillRect(r, t.c["sel_bg"])
        elif hover:
            painter.fillRect(r, t.c["caret"])

        def text(x, w, s, color, align=Qt.AlignmentFlag.AlignLeft):
            painter.setPen(QPen(color))
            s = fm.elidedText(s, Qt.TextElideMode.ElideRight, max(0, w))
            painter.drawText(QRect(x, r.top(), w, r.height()), enum_value(align) | enum_value(Qt.AlignmentFlag.AlignVCenter), s)
            return fm.horizontalAdvance(s)

        cw = fm.horizontalAdvance("M")
        x = r.left() + 6
        if it.header:
            text(x, r.width() - 12, it.header, t.c["comment"])
            painter.restore()
            return

        c = it.command
        dim = t.c["comment"]

        def col(key):
            """Syntax colour, or the selection foreground on a selected row."""
            if not selected:
                return t.c[key]
            q = QColor(t.c["sel_fg"])
            q.setAlphaF(0.75)
            return q

        # The kind of command is told by the colour of its title (no text tag):
        # QGIS action = default, algorithm = method, settings page = string,
        # command line = class, QGIS search result = number.
        if selected:
            fg = t.c["sel_fg"]
        elif not c.is_enabled():
            fg = dim
        else:
            fg = t.c[KIND_COLOR.get(c.kind, "fg")]

        # icon
        if c.icon is not None and not c.icon.isNull():
            sz = min(16, r.height() - 4)
            c.icon.paint(painter, QRect(x, r.top() + (r.height() - sz) // 2, sz, sz))
        x += 20

        # alias column: the single most relevant alias (ordered by the registry)
        alias = it.aliases[0] if it.aliases else ""
        text(x, cw * self.ALIAS_CHARS, alias, t.c["sel_fg"] if selected else t.c["keyword"])
        x += cw * (self.ALIAS_CHARS + 1)

        # right part: shortcut + id
        right = r.right() - 6
        right_txt = c.id if c.kind != KIND_LOCATOR else ""
        if c.shortcut:
            right_txt = f"{c.shortcut}  {right_txt}".strip()
        max_right = min(fm.horizontalAdvance(right_txt), int(r.width() * 0.3))
        if right_txt:
            text(right - max_right, max_right, right_txt, col("margin_fg"), Qt.AlignmentFlag.AlignRight)
            right -= max_right + cw * 2

        avail = right - x
        used = text(x, int(avail * 0.6) if c.context else avail, c.title, fg)
        if c.context:
            text(x + used + cw * 2, avail - used - cw * 2, c.context, col("comment"))
        painter.restore()


class SuggestionPopup(QListView):
    activated_item = pyqtSignal(object)
    context_requested = pyqtSignal(object, QPoint)

    MAX_ROWS = 12

    def __init__(self, theme, parent):
        super().__init__(parent)
        self.setObjectName("CmdLinePopup")
        self.theme = theme
        self.anchor = None
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.model_ = SuggestionModel(self)
        self.setModel(self.model_)
        self.setItemDelegate(SuggestionDelegate(theme, self))
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._ctx)
        self.clicked.connect(self._clicked)
        self.hide()

    # -- content ---------------------------------------------------------
    def set_items(self, items):
        self.model_.set_items(items)
        self.select_row(self._first_selectable(0, 1))

    def items(self):
        return self.model_.items

    def current(self):
        idx = self.currentIndex()
        if not idx.isValid():
            return None
        it = self.model_.items[idx.row()]
        return None if it.header else it

    def _first_selectable(self, start, step):
        n = len(self.model_.items)
        i = start
        while 0 <= i < n:
            if not self.model_.items[i].header:
                return i
            i += step
        return -1

    def select_row(self, row):
        if row < 0:
            self.setCurrentIndex(QModelIndex())
            return
        idx = self.model_.index(row, 0)
        self.setCurrentIndex(idx)
        self.scrollTo(idx)

    def move_selection(self, step):
        n = len(self.model_.items)
        if not n:
            return
        cur = self.currentIndex().row()
        start = (cur + step) % n if cur >= 0 else (0 if step > 0 else n - 1)
        row = self._first_selectable(start, 1 if step > 0 else -1)
        if row < 0:
            row = self._first_selectable(0 if step > 0 else n - 1, 1 if step > 0 else -1)
        self.select_row(row)

    def page(self, step):
        self.move_selection(step * (self.MAX_ROWS - 1))

    # -- placement -------------------------------------------------------
    def show_at(self, anchor):
        """Show above (or below) `anchor`, inside anchor's top-level window."""
        self.anchor = anchor
        host = anchor.window()
        if self.parentWidget() is not host:
            self.setParent(host)
            host.installEventFilter(self)
        n = len(self.model_.items)
        if not n:
            self.hide()
            return
        row_h = self.sizeHintForRow(0) if n else 20
        h = row_h * min(n, self.MAX_ROWS) + 2 * self.frameWidth()
        top_left = anchor.mapTo(host, QPoint(0, 0))
        w = anchor.width()
        above = top_left.y() - h
        if above < 0:
            y = top_left.y() + anchor.height()
            h = min(h, host.height() - y)
        else:
            y = above
        self.setGeometry(top_left.x(), y, w, h)
        self.show()
        self.raise_()

    def eventFilter(self, obj, event):
        if obj is self.parentWidget() and event.type() in (QEvent.Type.Resize, QEvent.Type.Move):
            if self.isVisible() and self.anchor is not None:
                self.show_at(self.anchor)
        return False

    # -- mouse -----------------------------------------------------------
    def _clicked(self, index):
        it = self.model_.items[index.row()]
        if not it.header:
            self.activated_item.emit(it)

    def _ctx(self, pos):
        idx = self.indexAt(pos)
        if idx.isValid():
            it = self.model_.items[idx.row()]
            if not it.header:
                self.select_row(idx.row())
                self.context_requested.emit(it, self.viewport().mapToGlobal(pos))
