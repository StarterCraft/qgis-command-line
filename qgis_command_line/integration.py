"""Glue with the QGIS main window: current-command tracking, '/' on the map,
status-bar search takeover."""

import sys

from qgis.PyQt.QtCore import QEvent, QObject, Qt
from qgis.PyQt.QtGui import QKeySequence
from qgis.PyQt.QtWidgets import QApplication

from .commands import clean_text, split_camel
from .compat import QShortcut
from .locator_bridge import find_locator_widget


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
# '/' on the map canvas
# ---------------------------------------------------------------------------
# Physical '/' key, layout-independent (on the Russian layout it types '.').
if sys.platform.startswith("win"):
    _SLASH_SCANCODES = {0x35, 0x135, 0xE035}
elif sys.platform.startswith("linux"):
    _SLASH_SCANCODES = {61, 106}  # xkb keycodes: slash, KP_Divide
else:
    _SLASH_SCANCODES = set()

_BLOCKING_MODS = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier


def is_slash(ev):
    if ev.modifiers() & _BLOCKING_MODS:
        return False
    return ev.text() == "/" or ev.key() == Qt.Key.Key_Slash or ev.nativeScanCode() in _SLASH_SCANCODES


class SlashHook(QObject):
    def __init__(self, iface, dock, parent=None):
        super().__init__(parent)
        self.dock = dock
        self.canvas = iface.mapCanvas()
        self.targets = [self.canvas, self.canvas.viewport()]
        for t in self.targets:
            t.installEventFilter(self)

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.Type.ShortcutOverride and is_slash(ev):
            ev.accept()  # make sure no global shortcut eats it
            return True
        if t == QEvent.Type.KeyPress and is_slash(ev) and not ev.isAutoRepeat():
            self.dock.activate()
            return True
        return False

    def shutdown(self):
        for t in self.targets:
            try:
                t.removeEventFilter(self)
            except Exception:
                pass


# ---------------------------------------------------------------------------
# status bar: remove the locator, take over Ctrl+K
# ---------------------------------------------------------------------------
class StatusBarTakeover:
    LOCATOR_KEY = QKeySequence("Ctrl+K")

    def __init__(self, iface):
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
            self.was_visible = self.widget.isVisible()
            self.widget.hide()
        for sc in self.iface.mainWindow().findChildren(QShortcut):
            if sc.isEnabled() and sc.key() == self.LOCATOR_KEY:
                sc.setEnabled(False)
                self.disabled_shortcuts.append(sc)
        self.active = True

    def restore(self):
        if not self.active:
            return
        if self.widget is not None and self.was_visible:
            self.widget.show()
        for sc in self.disabled_shortcuts:
            try:
                sc.setEnabled(True)
            except RuntimeError:
                pass
        self.disabled_shortcuts = []
        self.widget = None
        self.active = False
