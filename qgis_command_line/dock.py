"""The command line panel: history log + prompt + input, CAD style."""

import html
import re
import time
import traceback

from qgis.core import Qgis, QgsMessageLog
from qgis.gui import QgsDockWidget
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QRect, QRectF, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFontMetrics, QGuiApplication, QPainter, QRegion, QTextCursor
from qgis.PyQt.QtWidgets import (
    QApplication, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu, QMessageBox,
    QPlainTextEdit, QSizePolicy, QVBoxLayout, QWidget,
)

from .aliases import layout_swap
from .busy import BusyIndicator
from .commands import KIND_LOCATOR, CommandUnavailable
from .i18n import tr
from .popup import Suggestion, SuggestionPopup

LOG_TAG = "Command Line"


class CommandInput(QLineEdit):
    """Line edit that forwards navigation keys to the dock controller."""

    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.setObjectName("CmdLineInput")

    def keyPressEvent(self, e):
        if self.controller.handle_key(e):
            e.accept()
            return
        super().keyPressEvent(e)

    def event(self, e):
        # Tab never moves focus out of the command line.
        if e.type() == QEvent.Type.KeyPress and e.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            self.keyPressEvent(e)
            return True
        return super().event(e)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.controller.on_focus_out()

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self.controller.on_focus_in()


class LogView(QPlainTextEdit):
    """The history log.

    * Fills bottom-up, like a CAD command line: while the lines don't fill the
      view, an empty top margin pushes them down to the input.
    * In the light (overlay) mode the background is painted only behind the text
      of each line, subtitle-like: older lines are more transparent, and all of
      them get nearly opaque while the command line is hovered or focused.
      ``line_rects()`` is also used as the mouse mask, so the map stays
      clickable between and beside the lines.
    """

    layout_changed = pyqtSignal()
    PAD_X = 6
    ALPHA_NEWEST, ALPHA_OLDEST, ALPHA_STEP, ALPHA_EMPHASIS = 0.82, 0.38, 0.09, 0.95

    def __init__(self, theme, parent=None):
        super().__init__(parent)
        self.theme = theme
        self.overlay = False
        self.emphasis = False
        self._top_margin = -1
        self.textChanged.connect(self._contents_changed)
        self.verticalScrollBar().valueChanged.connect(lambda _v: self.layout_changed.emit())

    def set_overlay(self, on):
        self.overlay = on
        self.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff if on else Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._contents_changed()

    def set_wrap(self, on):
        mode = QPlainTextEdit.LineWrapMode.WidgetWidth if on else QPlainTextEdit.LineWrapMode.NoWrap
        if self.lineWrapMode() != mode:
            self.setLineWrapMode(mode)
            self._contents_changed()

    def set_emphasis(self, on):
        if on != self.emphasis:
            self.emphasis = on
            self.viewport().update()

    # -- bottom-up filling --------------------------------------------------
    def _contents_changed(self):
        self._update_top_margin()
        self.layout_changed.emit()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._update_top_margin()
        self.layout_changed.emit()

    def _update_top_margin(self):
        avail = self.contentsRect().height()
        doc = self.document()
        need = 2 * doc.documentMargin()
        block = doc.lastBlock()
        while block.isValid() and need < avail:
            need += self.blockBoundingRect(block).height()
            block = block.previous()
        top = max(0, int(avail - need))
        if top != self._top_margin:
            self._top_margin = top
            self.setViewportMargins(0, top, 0, 0)
            sb = self.verticalScrollBar()
            sb.setValue(sb.maximum())

    # -- light mode --------------------------------------------------------
    def line_rects(self):
        """Background rectangles of the visible non-empty lines, top to bottom,
        in viewport coordinates."""
        out = []
        vp_h = self.viewport().height()
        offset = self.contentOffset()
        block = self.firstVisibleBlock()
        while block.isValid():
            geo = self.blockBoundingGeometry(block).translated(offset)
            if geo.top() > vp_h:
                break
            if block.isVisible() and geo.bottom() >= 0 and block.text().strip():
                layout = block.layout()  # one rectangle per line, wrapped lines included
                n = layout.lineCount()
                for i in range(n):
                    r = layout.lineAt(i).naturalTextRect().translated(geo.topLeft() + layout.position())
                    top = geo.top() if i == 0 else r.top()
                    bottom = geo.bottom() if i == n - 1 else r.bottom()  # the block's padding too
                    if r.width() <= 0 or bottom < 0 or top > vp_h:
                        continue
                    out.append(QRect(int(r.left()) - self.PAD_X, int(top),
                                     int(r.width()) + 2 * self.PAD_X, int(bottom - top)))
            block = block.next()
        return out

    def paintEvent(self, e):
        if self.overlay:
            rects = self.line_rects()
            p = QPainter(self.viewport())
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            n = len(rects)
            for i, r in enumerate(rects):
                if self.emphasis:
                    a = self.ALPHA_EMPHASIS
                else:
                    a = max(self.ALPHA_OLDEST, self.ALPHA_NEWEST - (n - 1 - i) * self.ALPHA_STEP)
                col = QColor(self.theme.c["bg"])
                col.setAlphaF(a)
                p.setBrush(col)
                p.drawRoundedRect(QRectF(r), 3, 3)
            p.end()
        super().paintEvent(e)

    def wheelEvent(self, e):
        super().wheelEvent(e)
        e.accept()  # at the ends of the history, don't zoom the map underneath


class CommandLineDock(QgsDockWidget):
    command_executed = pyqtSignal(str)

    def __init__(self, iface, registry, aliases, locator, theme, parent=None):
        super().__init__(tr("Command Line"), parent)
        self.setObjectName("QgisCommandLineDock")
        self.iface = iface
        self.registry = registry
        self.aliases = aliases
        self.locator = locator
        self.theme = theme
        self.last_command_id = None
        self._user_moved = False
        self._executing = False
        self._activity = ("idle", "")
        self._last_echo = ("", 0.0)
        self._last_tool_echo = ("", 0.0)
        self.echo_enabled = True
        self.scroll_left_on_message = True

        self.mode = "dock"
        self._last_plain = None
        self._repeat = 1
        self._placeholder = None

        root = QWidget(self)
        root.setObjectName("CmdLineRoot")
        self.root = root
        lay = QVBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.history = QWidget(root)
        self.history.setObjectName("CmdLineHistory")
        hl = QVBoxLayout(self.history)
        hl.setContentsMargins(0, 0, 0, 0)
        self.log = LogView(theme, self.history)
        self.log.setObjectName("CmdLineLog")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(500)
        self.log.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.log.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.log.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        hl.addWidget(self.log)
        lay.addWidget(self.history, 1)

        row = QWidget(root)
        row.setObjectName("CmdLineInputRow")
        self.input_row = row
        rl = QHBoxLayout(row)
        rl.setContentsMargins(4, 2, 4, 2)
        rl.setSpacing(6)
        self.badge = QLabel(row)
        self.badge.setObjectName("CmdLineBadge")
        self.prompt = QLabel(tr("Command:"), row)
        self.prompt.setObjectName("CmdLinePrompt")
        self.input = CommandInput(self, row)
        self.input.setPlaceholderText(tr("Type in… . for space key suppress. ? searches QGIS. F1 help."))
        self.status = QLabel(row)
        self.status.setObjectName("CmdLineStatus")
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status.hide()
        self._status_text = ""
        rl.addWidget(self.badge)
        rl.addWidget(self.prompt)
        rl.addWidget(self.input, 1)
        rl.addWidget(self.status)
        lay.addWidget(row, 0)
        self.setWidget(root)
        self.busy = BusyIndicator(iface.mainWindow())

        # light mode: mouse mask over the visible parts + hover emphasis
        self._hovered = False
        self._mask_timer = QTimer(self)
        self._mask_timer.setSingleShot(True)
        self._mask_timer.timeout.connect(self._update_mask)
        self.log.layout_changed.connect(lambda: self._mask_timer.start(0))
        root.installEventFilter(self)
        self._history_timer = QTimer(self)
        self._history_timer.setSingleShot(True)
        self._history_timer.timeout.connect(self._hide_history)
        self.toggleViewAction().triggered.connect(self._on_toggle_action)

        self.popup = SuggestionPopup(theme, iface.mainWindow())
        self.popup.activated_item.connect(lambda it: self.execute(it.command))
        self.popup.context_requested.connect(self._popup_menu)

        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.timeout.connect(self.refresh)
        self.input.textEdited.connect(self._on_edited)
        self.locator.results_changed.connect(self._locator_results)

        self.apply_theme()
        self.set_activity("idle", "")
        self.info(tr("HELP_TEXT").splitlines()[0] + "  —  F1")

    # ------------------------------------------------------------------ look
    def apply_theme(self):
        self.theme.reload()
        for w in (self.log, self.badge, self.prompt, self.input, self.popup, self.status):
            w.setFont(self.theme.font)
        self.root.setStyleSheet(self.theme.stylesheet(self.mode))
        self.popup.setStyleSheet(self.theme.stylesheet())
        self.log.viewport().setAutoFillBackground(self.mode != "overlay")
        fm = QFontMetrics(self.theme.font)
        self.log.setMinimumHeight(fm.lineSpacing() * 2 + 6)
        self.input_row.setFixedHeight(fm.lineSpacing() + 10)
        self._show_status()
        if self.mode == "overlay":
            self._place_overlay()

    # ------------------------------------------------------------ display mode
    OVERLAY_LINES = 6
    OVERLAY_MARGIN = 12

    def set_mode(self, mode):
        """'dock': classic panel. 'overlay': light line floating over the map,
        opaque only where the command is typed, history fading out above it."""
        mode = "overlay" if mode == "overlay" else "dock"
        if mode == self.mode:
            return
        canvas = self.iface.mapCanvas()
        self.mode = mode
        if mode == "overlay":
            self._placeholder = QWidget()
            self.setWidget(self._placeholder)
            self.root.setParent(canvas)
            canvas.installEventFilter(self)
            self.log.set_overlay(True)
            self.hide()
            self.root.show()
            if not self._has_focus():
                self._history_timer.start(self.HISTORY_HIDE_MS)
        else:
            canvas.removeEventFilter(self)
            self.log.set_overlay(False)
            self._hovered = False
            self.root.clearMask()
            self.setWidget(self.root)
            if self._placeholder is not None:
                self._placeholder.deleteLater()
                self._placeholder = None
            self._history_timer.stop()
            self.log.show()
            self.root.show()
            self.show()
        self.apply_theme()

    def setVisible(self, visible):
        # In the light mode the panel itself always stays hidden; its toggle
        # action (View > Panels, the plugin menu, a command) shows/hides the
        # floating line instead, see _on_toggle_action.
        if visible and self.mode == "overlay":
            visible = False
        super().setVisible(visible)

    def _on_toggle_action(self, _checked=False):
        if self.mode != "overlay":
            return
        if self.root.isVisible():
            self.hide_popup()
            self._history_timer.stop()
            self.root.hide()
            self.iface.mapCanvas().setFocus()
        else:
            self.activate()
        self.toggleViewAction().setChecked(self.root.isVisible())

    def is_open(self):
        return self.root.isVisible() if self.mode == "overlay" else self.isVisible()

    # ------------------------------------------------- light mode: history
    HISTORY_HIDE_MS = 7000

    def _has_focus(self):
        fw = QApplication.focusWidget()
        return fw is not None and (fw is self.root or self.root.isAncestorOf(fw))

    def _hide_history(self):
        """Light mode: the history goes away 7 s after the line loses focus."""
        if self.mode == "overlay" and not self._has_focus():
            self.log.hide()
            self._mask_timer.start(0)

    def _show_history(self):
        """...and comes back with the focus, or for a while with a new message."""
        if self.mode != "overlay":
            return
        if self.log.isHidden():
            self.log.show()
            self._mask_timer.start(0)
        if self._has_focus():
            self._history_timer.stop()
        else:
            self._history_timer.start(self.HISTORY_HIDE_MS)

    def _place_overlay(self):
        canvas = self.iface.mapCanvas()
        fm = QFontMetrics(self.theme.font)
        m = self.OVERLAY_MARGIN
        h = fm.lineSpacing() * self.OVERLAY_LINES + 8 + self.input_row.height()
        w = max(200, canvas.width() - 2 * m)
        self.root.setGeometry(m, max(0, canvas.height() - h - m), w, h)
        self.root.raise_()
        self._mask_timer.start(0)

    def _update_mask(self):
        """Light mode: the root only exists (for painting and for the mouse)
        where something is drawn: the input row and the text of the history
        lines. Everywhere else clicks, drags and the wheel reach the map."""
        if self.mode != "overlay":
            return
        region = QRegion(self.input_row.geometry())
        vp = self.log.viewport()
        origin = vp.mapTo(self.root, vp.rect().topLeft())
        clip = QRect(origin, vp.size())
        for r in (self.log.line_rects() if self.log.isVisible() else []):
            region = region.united(QRegion(r.translated(origin).intersected(clip)))
        self.root.setMask(region)

    def _update_emphasis(self):
        self.log.set_emphasis(self.mode == "overlay" and (self._hovered or self.input.hasFocus()))

    def eventFilter(self, obj, ev):
        t = ev.type()
        if self.mode == "overlay" and obj is self.iface.mapCanvas() and t == QEvent.Type.Resize:
            self._place_overlay()
        elif obj is self.root and t in (QEvent.Type.Enter, QEvent.Type.Leave):
            self._hovered = t == QEvent.Type.Enter
            self._update_emphasis()
        return super().eventFilter(obj, ev)

    # ------------------------------------------------------------- logging
    def _append(self, parts, group=True):
        """parts: [(text, color_key|None)]. Identical consecutive lines are
        grouped into one line with a counter (×N)."""
        plain_text = "".join(t for t, _k in parts)
        if group and plain_text == self._last_plain and self.log.document().blockCount() > 0:
            self._repeat += 1
            self._remove_last_line()
            parts = list(parts) + [(f"  ×{self._repeat}", "keyword")]
        else:
            self._repeat = 1
        self._last_plain = plain_text
        self.log.appendHtml(self._html(parts))
        sb = self.log.verticalScrollBar()
        sb.setValue(sb.maximum())
        self._scroll_left()
        self._show_history()

    def _scroll_left(self):
        if self.scroll_left_on_message:
            self.log.horizontalScrollBar().setValue(0)

    def set_log_wrap(self, on):
        self.log.set_wrap(on)
        if self.mode == "overlay":
            self._mask_timer.start(0)

    # Spaces are kept as typed (non-breaking), but the last one of each run stays
    # an ordinary space, so that wrapped lines break between words.
    _SPACES = re.compile(r" +")

    def _html(self, parts):
        out = []
        for n, (text, key) in enumerate(parts):
            t = self._SPACES.sub(
                lambda m: "&nbsp;" * len(m.group()) if n == 0 and m.start() == 0
                else "&nbsp;" * (len(m.group()) - 1) + " ", html.escape(text))
            out.append(f'<span style="color:{self.theme.hex(key)}">{t}</span>' if key else t)
        return "".join(out)

    def _remove_last_line(self):
        doc = self.log.document()
        if doc.blockCount() <= 1:
            self.log.clear()
            return
        cur = QTextCursor(doc.lastBlock())
        cur.select(QTextCursor.SelectionType.BlockUnderCursor)
        cur.removeSelectedText()

    def notify(self, level, title, text):
        """A message bar notification, shown as a log line."""
        styles = {
            Qgis.MessageLevel.Warning: ("⚠ ", "class"),
            Qgis.MessageLevel.Critical: ("✖ ", "error"),
            Qgis.MessageLevel.Success: ("✔ ", "string"),
        }
        glyph, key = styles.get(level, ("i ", "method"))
        parts = [(glyph, key)]
        if title:
            parts.append((title + (": " if text else ""), key))
        if text:
            parts.append((text, "fg"))
        self._append(parts)

    def set_status(self, text):
        """Transient status text (rendering, running algorithm …)."""
        self._status_text = " ".join((text or "").split())
        self._show_status()

    def _show_status(self):
        t = self._status_text
        if not t:
            self.status.hide()
            return
        fm = QFontMetrics(self.theme.font)
        maxw = max(80, int(self.input_row.width() * 0.4))
        el = fm.elidedText(t, Qt.TextElideMode.ElideRight, maxw)
        self.status.setText(el)
        self.status.setToolTip(t)
        self.status.setFixedWidth(fm.horizontalAdvance(el) + 10)
        self.status.show()

    def info(self, text):
        for line in text.splitlines() or [""]:
            self._append([(line, "comment")])

    def error(self, text):
        self._append([("!  ", "error"), (text, "error")])

    # A command runs in the GUI thread and may freeze QGIS for long: before it
    # starts, its line is written with "running…" and painted at once; when it
    # returns, or opens a dialog and waits for the user in it, that line becomes
    # the ordinary command line.
    def _begin_running(self, parts):
        grouping = (self._last_plain, self._repeat)
        running = list(parts) + [("   " + tr("running…"), "comment")]
        self._append(running, group=False)
        anchor = QTextCursor(self.log.document().lastBlock())  # follows edits above it
        if self.mode == "overlay":
            self._update_mask()  # the new line must be inside the mask to be seen
        self.root.repaint()  # the event loop may not run again for a while
        return anchor, "".join(t for t, _k in running), grouping

    def _finish_running(self, token, parts):
        anchor, running_plain, grouping = token
        block = anchor.block()
        doc = self.log.document()
        if not block.isValid() or block.text().replace(" ", " ") != running_plain:
            self._append(parts)  # the log was cleared or trimmed meanwhile
        elif block == doc.lastBlock():
            # nothing was logged meanwhile: replace it, grouping as usual (×N)
            self._remove_last_line()
            self._last_plain, self._repeat = grouping
            self._append(parts)
        else:
            # the command logged something after it: rewrite the line in place
            cur = QTextCursor(block)
            cur.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            cur.insertHtml(self._html(parts))
            self._scroll_left()
        if self.mode == "overlay":
            self._mask_timer.start(0)

    def _command_parts(self, typed, cmd, repeat=False):
        alias = self._canonical_alias(typed, cmd.id)
        parts = [("» ", "keyword")]
        if repeat:
            parts.append((tr("Repeat") + ": ", "comment"))
        if alias:
            parts.append((alias.ljust(8), "keyword"))
        parts.append((cmd.title, "fg"))
        if cmd.kind != KIND_LOCATOR:
            parts.append(("   " + cmd.id, "comment"))
        return parts

    def _canonical_alias(self, typed, cid):
        """The alias as it is defined, not as it was typed: "ИГА" typed in the
        wrong keyboard layout is logged as BUF."""
        typed = (typed or "").strip()
        if not typed:
            return ""
        for variant in (typed, layout_swap(typed)):
            if variant and self.aliases.target(variant) == cid:
                return variant.upper()
        return ""

    def clear_log(self):
        self.log.clear()
        self._last_plain = None
        self._repeat = 1

    # ------------------------------------------------------------ activity
    def set_activity(self, state, text):
        """state: 'idle' | 'tool' | 'dialog'"""
        self._activity = (state, text)
        label = text or tr("idle")
        if state == "dialog":
            label = "⧉ " + label
        self.badge.setText(label)
        self.badge.setProperty("state", state)
        self.badge.style().unpolish(self.badge)
        self.badge.style().polish(self.badge)

    def on_tool_changed(self, name, is_idle):
        self.set_activity("idle" if is_idle else "tool", name)
        echoed = self._last_echo[0] == name and time.monotonic() - self._last_echo[1] < 1.0
        if not self._executing and not is_idle and name and not echoed:
            self._append([("» ", "comment"), (name, "comment")])
            self._last_tool_echo = (name, time.monotonic())

    def echo_command(self, cid, title):
        """A command started from the QGIS interface (menu, toolbar, shortcut)."""
        if self._executing or not self.echo_enabled:
            return
        aliases = self.registry.ordered_aliases(cid)
        # QGIS' own handler of a map tool action runs first, so the tool change
        # is already logged: replace that line with this richer one.
        name, at = self._last_tool_echo
        if name == title and time.monotonic() - at < 1.0 and self._last_plain == "» " + title:
            self._remove_last_line()
            self._last_plain = None
            self._last_tool_echo = ("", 0.0)
        parts = [("» ", "comment"), (title, "comment")]
        if aliases:
            parts.append(("   " + aliases[0], "keyword"))  # the alias, as a hint
        self._append(parts)
        self._last_echo = (title, time.monotonic())

    def echo_event(self, label, name, detail=""):
        """Something the interface did that is not a command (a project opened)."""
        if not self.echo_enabled:
            return
        parts = [("» ", "comment"), (label + ": ", "comment"), (name, "fg")]
        if detail and detail != name:
            parts.append(("   " + detail, "comment"))
        self._append(parts)

    # ----------------------------------------------------------- focusing
    def activate(self, text=""):
        if self.mode == "overlay":
            self.root.show()
            self.root.raise_()
            self.toggleViewAction().setChecked(True)
        else:
            if not self.isVisible():
                self.show()
            self.raise_()
        self.input.setFocus(Qt.FocusReason.ShortcutFocusReason)
        if text:
            self.input.setText(text)
            self._on_edited(text)

    def keep_focus(self):
        """After a command the focus stays in the command line, unless the
        command opened a window of its own (a dialog, the attribute table...)
        or closed the line."""
        if not self.is_open() or QApplication.activeModalWidget() is not None:
            return
        aw = QApplication.activeWindow()
        if aw is not None and aw not in (self.iface.mainWindow(), self.root.window()):
            return
        self.input.setFocus(Qt.FocusReason.OtherFocusReason)

    def on_focus_in(self):
        self.registry.ensure_fresh()
        self._update_emphasis()
        self._show_history()

    def on_focus_out(self):
        QTimer.singleShot(0, self._maybe_hide_popup)
        self._update_emphasis()
        if self.mode == "overlay":
            QTimer.singleShot(0, self._show_history)  # (re)starts the 7 s countdown

    def _maybe_hide_popup(self):
        if not self.input.hasFocus():
            self.hide_popup()

    # --------------------------------------------------------- suggestions
    def _on_edited(self, text):
        self._user_moved = False
        delay = 150 if text.startswith("?") else 25
        self._refresh_timer.start(delay)

    def hide_popup(self):
        self.popup.hide()
        self.locator.cancel()

    def refresh(self, show_recent=False):
        self._refresh_timer.stop()
        text = self.input.text()
        if text.startswith("?"):
            self.prompt.setText(tr("Search:"))
            q = text[1:].lstrip()
            if not q:
                rows = [Suggestion(None, header=f"{p:<6}{name}") for p, name in self.locator.prefixes()]
                self.popup.set_items([Suggestion(None, header=tr("QGIS search"))] + rows)
                self.popup.show_at(self.input_row)
                return
            if self.locator.search(q):
                self.popup.set_items([Suggestion(None, header=tr("searching…"))])
                self.popup.show_at(self.input_row)
            return
        self.prompt.setText(tr("Command:"))
        if not text.strip() and not show_recent:
            self.hide_popup()
            return
        results = self.registry.search(text)
        items = [Suggestion(c, aliases, s) for s, c, aliases in results]
        if not items and not text.strip():
            self.hide_popup()
            return
        if not items:
            items = [Suggestion(None, header=tr("Unknown command: {0}", text.strip()))]
        self.popup.set_items(items)
        self.popup.show_at(self.input_row)

    def _locator_results(self):
        if not self.input.text().startswith("?") or not self.input.hasFocus():
            return
        items = []
        last_group = None
        for group, cmd in self.locator.commands():
            if group != last_group:
                items.append(Suggestion(None, header=f"── {group}"))
                last_group = group
            items.append(Suggestion(cmd))
        if not items:
            items = [Suggestion(None, header=tr("searching…") if self.locator.is_running() else tr("no results"))]
        prev = self.popup.current()
        self.popup.set_items(items)
        if self._user_moved and prev is not None:
            for i, it in enumerate(items):
                if it.command is not None and it.command.id == prev.command.id:
                    self.popup.select_row(i)
                    break
        self.popup.show_at(self.input_row)

    # --------------------------------------------------------------- keys
    def handle_key(self, e):
        key = e.key()
        mods = e.modifiers()
        text = self.input.text()
        popup_on = self.popup.isVisible()

        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.submit()
            return True
        if key == Qt.Key.Key_Space and not (mods & Qt.KeyboardModifier.ControlModifier):
            # Space is Enter, as in CAD. Exception: the QGIS search ("?…") needs
            # real spaces for its prefixes and coordinates ("?go 52.3 104.3").
            # A leading "." turns Space into a plain space too, so a command can
            # be searched by its title with spaces (".new memory layer").
            if text.startswith("."):
                return False
            if text.startswith("?"):
                cur = self.popup.current() if popup_on and self._user_moved else None
                if cur is not None:
                    self.execute(cur.command, typed=None)
                    return True
                return False
            self.submit()
            return True
        if key == Qt.Key.Key_Escape:
            if self._activity[0] == "tool":
                # as in CAD: one Esc interrupts the running command at once,
                # whatever is typed or suggested
                self.hide_popup()
                self.input.clear()
                self.cancel_current()
            elif popup_on:
                self.hide_popup()
            elif text:
                self.input.clear()
            else:
                self.cancel_current()
            return True
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            step = -1 if key == Qt.Key.Key_Up else 1
            if not popup_on:
                self.refresh(show_recent=True)
                if not text and self.popup.isVisible() and step < 0:
                    self.popup.select_row(len(self.popup.items()) - 1)
            else:
                self.popup.move_selection(step)
            self._user_moved = True
            return True
        if key in (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown) and popup_on:
            self.popup.page(-1 if key == Qt.Key.Key_PageUp else 1)
            self._user_moved = True
            return True
        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            it = self.popup.current() if popup_on else None
            if it is not None and it.command.kind != KIND_LOCATOR:
                self.input.setText(it.aliases[0] if it.aliases else it.command.title)
                self.refresh()
            return True
        if key == Qt.Key.Key_F2:
            it = self.popup.current() if popup_on else None
            if it is not None:
                self.assign_alias(it.command)
            return True
        if key == Qt.Key.Key_F1:
            self.run_meta("cli:help")
            return True
        return False

    # ------------------------------------------------------------ running
    def submit(self, prefer_alias=False):
        text = self.input.text()
        if self._refresh_timer.isActive() and not text.startswith("?"):
            self.refresh()
        if not text.strip():
            self.repeat_last()
            return
        if text.startswith("?"):
            it = self.popup.current() if self.popup.isVisible() else None
            if it is not None:
                self.execute(it.command, typed=None)
            return
        if prefer_alias or not self._user_moved:
            cid, cmd = self.registry.resolve_alias(text)
            if cid and cmd is None:
                self.error(tr("Unknown command: {0}", f"{text.strip().upper()} → {cid}"))
                return
            if cmd is not None:
                self.execute(cmd, typed=text)
                return
        it = self.popup.current() if self.popup.isVisible() else None
        if it is not None:
            self.execute(it.command, typed=text)
            return
        self.error(tr("Unknown command: {0}", text.strip()))
        self.input.selectAll()

    def repeat_last(self):
        cmd = self.registry.get(self.last_command_id) if self.last_command_id else None
        if cmd is None:
            self.info(tr("Nothing to repeat"))
            return
        self.execute(cmd, repeat=True)

    def execute(self, cmd, typed=None, repeat=False):
        self._user_moved = False
        self.hide_popup()
        self.input.clear()
        self.prompt.setText(tr("Command:"))
        parts = self._command_parts(typed, cmd, repeat)
        if cmd.kind != KIND_LOCATOR:
            self.last_command_id = cmd.id
            self.registry.usage.bump(cmd.id)
        self._executing = True
        # The command runs in this (GUI) thread and may block it for long:
        # say so first (see _begin_running). `busy` (wait cursor, taskbar) is
        # held here: it outlives the dock if the command unloads the plugin.
        running = self._begin_running(parts)
        finished = False

        def finish_line():
            nonlocal finished
            if not finished:
                finished = True
                self._finish_running(running, parts)

        busy = self.busy
        busy.begin(on_wait=finish_line)
        try:
            cmd.run()
        except CommandUnavailable:
            if not sip.isdeleted(self):
                self.error(tr("Command is unavailable right now: {0}", cmd.title))
        except Exception as ex:  # keep the line alive whatever a command does
            QgsMessageLog.logMessage(traceback.format_exc(), LOG_TAG, Qgis.MessageLevel.Critical)
            if not sip.isdeleted(self):
                self.error(f"{cmd.title}: {ex}")
        finally:
            busy.end()
        # The command may have unloaded this plugin (Plugin Manager, a reloader):
        # the dock is then already deleted, and must not be touched any more.
        if sip.isdeleted(self):
            return
        finish_line()
        self._executing = False
        self.command_executed.emit(cmd.id)
        QTimer.singleShot(0, self.keep_focus)

    def cancel_current(self):
        state, name = self._activity
        if state == "tool":
            # cancel the running tool; the focus stays here, as after any command
            self._append([("*", "error"), (tr("Cancelled"), "error"), ("*  " + name, "comment")])
            self._executing = True  # not an interface command: don't echo Pan
            try:
                self.iface.actionPan().trigger()
            finally:
                self._executing = False
            self.input.setFocus()
        else:
            # nothing to cancel: Esc is the keyboard way out, to the map
            self.iface.mapCanvas().setFocus()

    def run_meta(self, cid):
        cmd = self.registry.get(cid)
        if cmd is not None:
            cmd.run()

    # ------------------------------------------------------------ aliases
    def assign_alias(self, cmd):
        if cmd.kind == KIND_LOCATOR:
            return
        current = ",".join(self.aliases.aliases_for(cmd.id))
        alias, ok = QInputDialog.getText(
            self.iface.mainWindow(), tr("Assign alias"), tr("Alias for “{0}”:", cmd.title), text=current.split(",")[0]
        )
        alias = (alias or "").strip().upper()
        if not ok or not alias or " " in alias:
            return
        other = self.aliases.target(alias)
        if other and other != cmd.id:
            if QMessageBox.question(
                self.iface.mainWindow(), tr("Assign alias"), tr("Alias {0} is already used by {1}. Reassign?", alias, other)
            ) != QMessageBox.StandardButton.Yes:
                return
        self.aliases.assign(alias, cmd.id)
        self._append([("# ", "comment"), (tr("Alias {0} → {1}", alias, cmd.title), "keyword"), ("   " + cmd.id, "comment")])
        self.input.setFocus()
        self.refresh()

    def _popup_menu(self, item, global_pos):
        m = QMenu(self)
        if item.command.kind != KIND_LOCATOR:
            a = m.addAction(tr("Assign alias… (F2)"))
            a.setObjectName("mActionCommandLineAssignAlias")
            a.triggered.connect(lambda: self.assign_alias(item.command))
            c = m.addAction(tr("Copy command id"))
            c.setObjectName("mActionCommandLineCopyId")
            c.triggered.connect(lambda: QGuiApplication.clipboard().setText(item.command.id))
        if not m.isEmpty():
            m.exec(global_pos)

    def shutdown(self):
        self.busy.shutdown()
        self.set_mode("dock")
        self._refresh_timer.stop()
        self.popup.hide()
        self.popup.setParent(None)
        self.popup.deleteLater()
