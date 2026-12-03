"""The command line panel: history log + prompt + input, CAD style."""

import html
import traceback

from qgis.core import Qgis, QgsMessageLog, QgsSettings
from qgis.gui import QgsDockWidget
from qgis.PyQt.QtCore import QEvent, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFontMetrics, QGuiApplication, QLinearGradient, QPainter, QTextCursor
from qgis.PyQt.QtWidgets import (
    QApplication, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu, QMessageBox,
    QPlainTextEdit, QSizePolicy, QVBoxLayout, QWidget,
)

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


class HistoryFrame(QWidget):
    """Holds the log. In the light (overlay) mode it paints a translucent
    background that fades out towards the top, so the map shows through."""

    def __init__(self, theme, parent=None):
        super().__init__(parent)
        self.setObjectName("CmdLineHistory")
        self.theme = theme
        self.fade = False

    def set_fade(self, on):
        self.fade = on
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, on)
        self.update()

    def paintEvent(self, e):
        if not self.fade:
            return
        p = QPainter(self)
        g = QLinearGradient(0, 0, 0, self.height())
        top = QColor(self.theme.c["bg"])
        top.setAlphaF(0.0)
        mid = QColor(self.theme.c["bg"])
        mid.setAlphaF(0.55)
        bottom = QColor(self.theme.c["bg"])
        bottom.setAlphaF(0.85)
        g.setColorAt(0.0, top)
        g.setColorAt(0.55, mid)
        g.setColorAt(1.0, bottom)
        p.fillRect(self.rect(), g)
        p.end()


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

        self.history = HistoryFrame(theme, root)
        hl = QVBoxLayout(self.history)
        hl.setContentsMargins(0, 0, 0, 0)
        self.log = QPlainTextEdit(self.history)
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
        self.input.setPlaceholderText(tr("Type a command or alias. / or \\ focuses this line. ? searches QGIS. F1 help."))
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
            self.history.set_fade(True)
            self.toggleViewAction().setVisible(False)
            self.hide()
            self.root.show()
        else:
            canvas.removeEventFilter(self)
            self.history.set_fade(False)
            self.setWidget(self.root)
            if self._placeholder is not None:
                self._placeholder.deleteLater()
                self._placeholder = None
            self.toggleViewAction().setVisible(True)
            self.root.show()
            self.show()
        self.apply_theme()

    def _place_overlay(self):
        canvas = self.iface.mapCanvas()
        fm = QFontMetrics(self.theme.font)
        m = self.OVERLAY_MARGIN
        h = fm.lineSpacing() * self.OVERLAY_LINES + 8 + self.input_row.height()
        w = max(200, canvas.width() - 2 * m)
        self.root.setGeometry(m, max(0, canvas.height() - h - m), w, h)
        self.root.raise_()

    def eventFilter(self, obj, ev):
        if self.mode == "overlay" and obj is self.iface.mapCanvas() and ev.type() == QEvent.Type.Resize:
            self._place_overlay()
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
        out = []
        for text, key in parts:
            t = html.escape(text).replace(" ", "&nbsp;")
            out.append(f'<span style="color:{self.theme.hex(key)}">{t}</span>' if key else t)
        self.log.appendHtml("".join(out))
        sb = self.log.verticalScrollBar()
        sb.setValue(sb.maximum())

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

    def log_command(self, typed, cmd, repeat=False):
        alias = (typed or "").strip().upper() if typed else ""
        parts = [("» ", "keyword")]
        if repeat:
            parts.append((tr("Repeat") + ": ", "comment"))
        if alias and self.aliases.lookup(alias) == cmd.id:
            parts.append((alias.ljust(8), "keyword"))
        parts.append((cmd.title, "fg"))
        if cmd.kind != KIND_LOCATOR:
            parts.append(("   " + cmd.id, "comment"))
        self._append(parts)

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
        if not self._executing and not is_idle and name:
            self._append([("» ", "comment"), (name, "comment")])

    # ----------------------------------------------------------- focusing
    def activate(self, text=""):
        if self.mode == "overlay":
            self.root.show()
            self.root.raise_()
        else:
            if not self.isVisible():
                self.show()
            self.raise_()
        self.input.setFocus(Qt.FocusReason.ShortcutFocusReason)
        if text:
            self.input.setText(text)
            self._on_edited(text)

    def return_focus(self):
        if not QgsSettings().value("command_line/return_focus", True, type=bool):
            return
        fw = QApplication.focusWidget()
        if fw is None or fw is self.input:
            self.iface.mapCanvas().setFocus()

    def on_focus_in(self):
        self.registry.ensure_fresh()

    def on_focus_out(self):
        QTimer.singleShot(0, self._maybe_hide_popup)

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
            # A suggestion chosen with the arrow keys is applied by Space as well.
            cur = self.popup.current() if popup_on and self._user_moved else None
            if cur is not None:
                self.execute(cur.command, typed=None if text.startswith("?") else text)
                return True
            if not text.strip():
                self.repeat_last()
                return True
            if " " not in text and not text.startswith("?") and self.aliases.lookup(text):
                self.submit(prefer_alias=True)
                return True
            return False
        if key == Qt.Key.Key_Escape:
            if popup_on:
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
        self.log_command(typed, cmd, repeat)
        if cmd.kind != KIND_LOCATOR:
            self.last_command_id = cmd.id
            self.registry.usage.bump(cmd.id)
        self._executing = True
        try:
            cmd.run()
        except CommandUnavailable:
            self.error(tr("Command is unavailable right now: {0}", cmd.title))
        except Exception as ex:  # keep the line alive whatever a command does
            self.error(f"{cmd.title}: {ex}")
            QgsMessageLog.logMessage(traceback.format_exc(), LOG_TAG, Qgis.MessageLevel.Critical)
        finally:
            self._executing = False
        self.command_executed.emit(cmd.id)
        QTimer.singleShot(0, self.return_focus)

    def cancel_current(self):
        state, name = self._activity
        if state == "tool":
            self._append([("*", "error"), (tr("Cancelled"), "error"), ("*  " + name, "comment")])
            self.iface.actionPan().trigger()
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
            m.addAction(tr("Assign alias… (F2)")).triggered.connect(lambda: self.assign_alias(item.command))
            m.addAction(tr("Copy command id")).triggered.connect(
                lambda: QGuiApplication.clipboard().setText(item.command.id))
        if not m.isEmpty():
            m.exec(global_pos)

    def shutdown(self):
        self.set_mode("dock")
        self._refresh_timer.stop()
        self.popup.hide()
        self.popup.setParent(None)
        self.popup.deleteLater()
