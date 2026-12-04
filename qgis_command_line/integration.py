"""Glue with the QGIS main window: current-command tracking, focus keys,
status-bar takeover, message bar / status message interception."""

import re
import sys
import html as _html

from qgis.PyQt.QtCore import QEvent, QObject, Qt, QTimer
from qgis.PyQt.QtGui import QKeySequence
from qgis.PyQt.QtWidgets import QApplication, QLineEdit, QProgressBar, QSizePolicy, QWidget

from .commands import clean_text, split_camel
from .compat import QShortcut
from .locator_bridge import find_locator_widget, sip


# ---------------------------------------------------------------------------
# current command
# ---------------------------------------------------------------------------
def map_tool_name(tool):
    if tool is None:
        return ""
    act = tool.action()
    if act is not None and clean_text(act.text()):
        return clean_text(act.text())
    try:
        if tool.toolName():
            return tool.toolName()
    except Exception:
        pass
    name = type(tool).__name__
    for p in ("QgsMapTool", "QgsAppMapTool", "Qgs"):
        if name.startswith(p) and len(name) > len(p):
            name = name[len(p):]
            break
    return split_camel(name).title()


class ActivityTracker(QObject):
    """Shows what currently 'owns' the user: a map tool or a modal dialog.

    Processing algorithm dialogs are non-modal and therefore never appear here.
    """

    def __init__(self, iface, dock, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.dock = dock
        self._modal = None
        self._tool = (None, True)
        self.canvas = iface.mapCanvas()
        self.canvas.mapToolSet.connect(self._on_tool)
        QApplication.instance().focusChanged.connect(self._on_focus)
        self._on_tool(self.canvas.mapTool(), None)

    def _is_idle(self, tool):
        if tool is None:
            return True
        pan = self.iface.actionPan()
        return pan is not None and tool.action() is pan

    def _on_tool(self, new, old=None):
        self._tool = (map_tool_name(new), self._is_idle(new))
        if self._modal is None:
            self.dock.on_tool_changed(*self._tool)

    def _on_focus(self, old, now):
        modal = QApplication.activeModalWidget()
        if modal is not None and modal is not self._modal:
            self._modal = modal
            self.dock.set_activity("dialog", clean_text(modal.windowTitle()))
        elif modal is None and self._modal is not None:
            self._modal = None
            name, idle = self._tool
            self.dock.set_activity("idle" if idle else "tool", name)

    def shutdown(self):
        try:
            self.canvas.mapToolSet.disconnect(self._on_tool)
        except Exception:
            pass
        try:
            QApplication.instance().focusChanged.disconnect(self._on_focus)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# focus keys
# ---------------------------------------------------------------------------
# Physical keys, layout-independent: on the Russian layout the '/' key types '.'.
if sys.platform.startswith("win"):
    _SCANCODES = {"/": {0x35, 0x135, 0xE035}, "\\": {0x2B, 0x56}}
elif sys.platform.startswith("linux"):
    _SCANCODES = {"/": {61, 106}, "\\": {51, 94}}  # xkb keycodes
else:
    _SCANCODES = {}

_BLOCKING_MODS = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier


class FocusKeys(QObject):
    """Every configured key sequence focuses the command line.

    * Each sequence becomes a QShortcut on the main window. Qt itself lets text
      fields (line edits, the Python console, spin boxes, cell editors) keep
      printable keys, so '/' still types '/' wherever text is being edited.
    * Single-character keys ('/' and '\\') are additionally recognised by their
      physical key on the map canvas and the layer tree, so they work in any
      keyboard layout.
    """

    def __init__(self, iface, dock, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.dock = dock
        self.shortcuts = []
        self.physical = set()
        self.targets = []
        canvas = iface.mapCanvas()
        candidates = [canvas, canvas.viewport()]
        try:
            ltv = iface.layerTreeView()
            if ltv is not None:
                candidates.append(ltv)
        except Exception:
            pass
        for t in candidates:
            t.installEventFilter(self)
            self.targets.append(t)

    def set_keys(self, sequences):
        for sc in self.shortcuts:
            sc.setEnabled(False)
            sc.setParent(None)
            sc.deleteLater()
        self.shortcuts = []
        self.physical = set()
        mw = self.iface.mainWindow()
        for s in sequences:
            s = s.strip()
            if not s:
                continue
            seq = QKeySequence(s)
            if seq.isEmpty():
                continue
            sc = QShortcut(seq, mw)
            sc.setContext(Qt.ShortcutContext.WindowShortcut)
            sc.activated.connect(lambda: self.dock.activate())
            sc.activatedAmbiguously.connect(lambda: self.dock.activate())
            self.shortcuts.append(sc)
            if s in _SCANCODES:
                self.physical.add(s)

    def _is_focus_key(self, ev):
        if ev.modifiers() & _BLOCKING_MODS:
            return False
        txt = ev.text()
        if txt and txt in self.physical:
            return True
        code = ev.nativeScanCode()
        return any(code in _SCANCODES[k] for k in self.physical)

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            return False
        if not self._is_focus_key(ev):
            return False
        if t == QEvent.Type.ShortcutOverride:
            ev.accept()  # deliver as KeyPress to us, no shortcut / type-ahead
            return True
        if not ev.isAutoRepeat():
            self.dock.activate()
        return True

    def shutdown(self):
        self.set_keys([])
        for t in self.targets:
            try:
                t.removeEventFilter(self)
            except Exception:
                pass


# ---------------------------------------------------------------------------
# status bar: remove the locator, take over Ctrl+K
# ---------------------------------------------------------------------------
class StatusBarTakeover(QObject):
    LOCATOR_KEY = QKeySequence("Ctrl+K")

    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.widget = None
        self.was_visible = False
        self.disabled_shortcuts = []
        self.active = False

    def apply(self):
        if self.active:
            return
        self.widget = find_locator_widget(self.iface)
        if self.widget is not None:
            self.was_visible = self.widget.isVisible() or not self.widget.isHidden()
            self.widget.hide()
            self.widget.installEventFilter(self)  # QGIS may show it again later
        for sc in self.iface.mainWindow().findChildren(QShortcut):
            if sc.isEnabled() and sc.key() == self.LOCATOR_KEY:
                sc.setEnabled(False)
                self.disabled_shortcuts.append(sc)
        self.active = True

    def eventFilter(self, obj, ev):
        if self.active and obj is self.widget and ev.type() == QEvent.Type.Show:
            QTimer.singleShot(0, self._rehide)
        return False

    def _rehide(self):
        if self.active and self.widget is not None:
            self.widget.hide()

    def restore(self):
        if not self.active:
            return
        self.active = False
        if self.widget is not None:
            try:
                self.widget.removeEventFilter(self)
                if self.was_visible:
                    self.widget.show()
            except RuntimeError:
                pass
        for sc in self.disabled_shortcuts:
            try:
                sc.setEnabled(True)
            except RuntimeError:
                pass
        self.disabled_shortcuts = []
        self.widget = None


# ---------------------------------------------------------------------------
# message bar notifications → command line
# ---------------------------------------------------------------------------
_TAG = re.compile(r"<[^>]+>")


def plain(text):
    text = re.sub(r"<br\s*/?>", " ", text or "", flags=re.IGNORECASE)
    return " ".join(_html.unescape(_TAG.sub("", text)).split())


class MessageBarInterceptor(QObject):
    """Plain notifications (title + text) go to the command line instead of the
    top message bar. Items with their own widgets (progress bars, buttons, links
    that need clicking) are left in the bar."""

    def __init__(self, iface, dock, parent=None):
        super().__init__(parent)
        self.dock = dock
        self.bar = iface.messageBar()
        self.bar.widgetAdded.connect(self._added)

    def _typed_item(self, widget):
        """widgetAdded delivers a plain QWidget wrapper; find the typed item."""
        ptr = sip.unwrapinstance(widget)
        for it in self.bar.items():
            if sip.unwrapinstance(it) == ptr:
                return it
        return None

    def _added(self, widget):
        item = self._typed_item(widget)
        if item is None:
            return
        try:
            if item.widget() is not None:
                return
            title, text, level = plain(item.title()), plain(item.text()), item.level()
        except RuntimeError:
            return
        self.dock.notify(level, title, text)
        QTimer.singleShot(0, lambda it=item: self._pop(it))

    def _pop(self, item):
        try:
            if item in self.bar.items():
                self.bar.popWidget(item)
        except RuntimeError:
            pass

    def shutdown(self):
        try:
            self.bar.widgetAdded.disconnect(self._added)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# status bar text ("Rendering…", "Running algorithm…") → command line
# ---------------------------------------------------------------------------
class StatusMessageMirror(QObject):
    """QGIS writes status texts into a read-only QLineEdit inside QgsStatusBar
    (QMainWindow.statusBar().showMessage() is forwarded there too). We hide that
    field and show its text in the command line; coordinates, scale, progress bar
    etc. stay in the status bar."""

    PROGRESS_STRETCH = 100

    def __init__(self, iface, dock, parent=None):
        super().__init__(parent)
        self.dock = dock
        self.edit = None
        self.spacer = None
        self.progress = None
        sb = iface.statusBarIface()
        if sb is None:
            return
        edits = sb.findChildren(QLineEdit, "", Qt.FindChildOption.FindDirectChildrenOnly)
        if not edits:
            return
        self.sb = sb
        self.edit = edits[0]
        self.was_visible = not self.edit.isHidden()
        self.edit.textChanged.connect(self._changed)
        self.edit.hide()
        self._fill_gap()
        self._changed(self.edit.text())

    def _fill_gap(self):
        """The message field had all the stretch. Without it the remaining widgets
        spread over the whole bar, so an empty spacer takes its place (coordinates,
        scale etc. stay on the right) and the progress bar, normally capped at
        100 px, grows over that gap while something is running."""
        lay = self.sb.layout()
        if lay is None or not hasattr(lay, "insertWidget"):
            return
        idx = lay.indexOf(self.edit)
        self.spacer = QWidget(self.sb)
        self.spacer.setObjectName("CmdLineStatusSpacer")
        self.spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lay.insertWidget(idx + 1 if idx >= 0 else 0, self.spacer, 1)
        self.progress = self.sb.findChild(QProgressBar, "mProgressBar")
        if self.progress is not None:
            pidx = lay.indexOf(self.progress)
            if pidx < 0:
                self.progress = None
                return
            self._progress_state = (self.progress.maximumWidth(), lay.stretch(pidx), lay.itemAt(pidx).alignment())
            self.progress.setMaximumWidth(16777215)
            lay.setStretch(pidx, self.PROGRESS_STRETCH)
            # QgsStatusBar adds widgets with an alignment, and an aligned layout
            # item never grows past its size hint, whatever the stretch.
            lay.setAlignment(self.progress, Qt.AlignmentFlag(0))

    def _changed(self, text):
        self.dock.set_status(text)

    def shutdown(self):
        if self.edit is None:
            return
        try:
            self.edit.textChanged.disconnect(self._changed)
            if self.spacer is not None:
                self.sb.layout().removeWidget(self.spacer)
                self.spacer.setParent(None)
                self.spacer.deleteLater()
                self.spacer = None
            if self.progress is not None:
                maxw, stretch, align = self._progress_state
                self.progress.setMaximumWidth(maxw)
                lay = self.sb.layout()
                pidx = lay.indexOf(self.progress)
                if pidx >= 0:
                    lay.setStretch(pidx, stretch)
                    lay.setAlignment(self.progress, align)
                self.progress = None
            if self.was_visible:
                self.edit.show()
        except RuntimeError:
            pass
        self.dock.set_status("")
