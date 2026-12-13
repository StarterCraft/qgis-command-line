"""Glue with the QGIS main window: current-command tracking, type-to-focus,
status-bar takeover, message bar / status message interception."""

import re
import html as _html

from qgis.PyQt.QtCore import QEvent, QObject, Qt, QTimer
from qgis.PyQt.QtGui import QKeyEvent, QKeySequence
from qgis.PyQt.QtWidgets import QAbstractItemView, QApplication, QLineEdit, QProgressBar, QSizePolicy, QWidget

from functools import partial

from qgis.core import QgsProject

from .commands import KIND_ACTION, clean_text, split_camel
from .compat import QShortcut
from .i18n import tr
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
# commands run from the QGIS interface are echoed in the log
# ---------------------------------------------------------------------------
class ActionEcho(QObject):
    """Every QAction the registry knows (menus, toolbars, drop-downs, the
    shortcuts manager) reports its `triggered` to the command line, so a
    command started from the interface shows up in the history, like in CAD,
    with its alias as a hint. Commands run from the line itself are logged
    by the line and not echoed twice.

    Opening a project is reported from QgsProject itself, whatever opened it
    (recent list, Ctrl+O, a dropped file): QGIS rebuilds the recent projects
    menu while loading, deleting the action before its `triggered` reaches us.

    Processing's menu copies of algorithms (the Vector and Raster menus, the
    ribbon of QGIS Studio Themes) are echoed as the algorithm they run, and
    so are the tools of QGIS's tool buttons that switch between tools.

    Not covered: other things that are not QActions (double-clicking an
    algorithm in the Processing toolbox, dropping a layer on the map, the
    browser panel)."""

    def __init__(self, registry, dock, parent=None):
        super().__init__(parent)
        self.registry = registry
        self.dock = dock
        self.hooked = {}  # id(action) -> (action, slot)
        registry.listeners.append(self.hook)
        self.project = QgsProject.instance()
        self.project.readProject.connect(self._project_read)

    def _project_read(self, *_args):
        p = self.project
        self.dock.echo_event(tr("Project opened"), p.baseName() or p.title(), p.fileName())

    def hook(self, commands, echo_only=()):
        by_id = {c.id: c for c in commands}
        pairs = [(c.payload, c) for c in commands if c.kind == KIND_ACTION]
        pairs += [(a, by_id[cid]) for a, cid in echo_only]
        for a, c in pairs:
            if a is None or id(a) in self.hooked:
                continue
            slot = partial(self._fired, c.id, c.title)
            try:
                a.triggered.connect(slot)
            except (RuntimeError, TypeError):
                continue
            self.hooked[id(a)] = (a, slot)

    def _fired(self, cid, title, *_args):
        self.dock.echo_command(cid, title)

    def shutdown(self):
        try:
            self.registry.listeners.remove(self.hook)
        except ValueError:
            pass
        try:
            self.project.readProject.disconnect(self._project_read)
        except (RuntimeError, TypeError):
            pass
        for a, slot in self.hooked.values():
            try:
                a.triggered.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self.hooked = {}


# ---------------------------------------------------------------------------
# typing anywhere goes to the command line
# ---------------------------------------------------------------------------
_TEXT_INPUT_CLASSES = ("QLineEdit", "QTextEdit", "QPlainTextEdit", "QAbstractSpinBox", "QComboBox",
                       "QKeySequenceEdit", "QsciScintillaBase")


def is_text_input(w):
    """Widgets that take typed text themselves. Uses QObject.inherits() (C++
    class names), because sip doesn't resolve every QGIS subclass."""
    if w is None:
        return False
    if any(w.inherits(c) for c in _TEXT_INPUT_CLASSES):
        return True
    if w.inherits("QAbstractItemView"):
        # an editable attribute table starts editing on any key: leave it alone
        try:
            return bool(w.editTriggers() & QAbstractItemView.EditTrigger.AnyKeyPressed)
        except Exception:
            return False
    if w.inherits("QGraphicsView"):  # the map canvas
        return False
    return w.testAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled)


class TypeToFocus(QObject):
    """Typing text anywhere in the main window moves the focus to the command
    line, with the typed character.

    * Shortcuts win. Qt matches shortcuts before it delivers a KeyPress, so a
      QGIS shortcut on a single letter runs as usual and never reaches us.
    * Text fields keep their keys (line edits, the Python console, spin boxes,
      combo boxes, an editable attribute table…), and so do dialogs and menus:
      only the main window and its floating panels are watched.
    * Only text: no Ctrl/Alt/Meta (AltGr, i.e. Ctrl+Alt with text, is text).
      Space is left to QGIS, which pans the map while it's held.
    * While Advanced Digitizing is on, the map keeps its letter keys (D, A, X, Y…).
    """

    def __init__(self, iface, dock, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.dock = dock
        self.enabled = True
        QApplication.instance().installEventFilter(self)

    @staticmethod
    def _is_text(ev):
        txt = ev.text()
        if not txt or not txt.isprintable() or txt.isspace():
            return False
        mods = ev.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        if mods & Qt.KeyboardModifier.MetaModifier:
            return False
        return not (ctrl or alt) or (ctrl and alt)  # AltGr types text

    def _in_main_window(self, w):
        mw = self.iface.mainWindow()
        win = w.window()
        if win is mw:
            return True
        return win.inherits("QDockWidget") and win.parentWidget() is mw  # floating panel

    def _cad_active(self):
        try:
            cad = self.iface.cadDockWidget()
            return cad is not None and cad.cadEnabled()
        except Exception:
            return False

    def eventFilter(self, obj, ev):
        if not self.enabled or ev.type() != QEvent.Type.KeyPress or not self.dock.is_open():
            return False  # a closed command line stays closed
        fw = QApplication.focusWidget()
        target = fw if fw is not None else self.iface.mainWindow()
        if obj is not target or not isinstance(obj, QWidget):
            return False  # act once, on the first delivery
        if not self._is_text(ev) or is_text_input(fw):
            return False
        if QApplication.activeModalWidget() is not None or QApplication.activePopupWidget() is not None:
            return False
        if not self._in_main_window(obj):
            return False
        if obj.inherits("QGraphicsView") or (obj.parentWidget() is not None and obj.parentWidget().inherits("QGraphicsView")):
            if self._cad_active():
                return False
        self.dock.activate()
        if not self.dock.input.hasFocus():
            return False
        QApplication.sendEvent(self.dock.input, QKeyEvent(QEvent.Type.KeyPress, ev.key(), ev.modifiers(), ev.text()))
        return True

    def shutdown(self):
        self.enabled = False
        try:
            QApplication.instance().removeEventFilter(self)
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
        self.growers = []  # [(widget, (max width, stretch, alignment, size policy))]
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

    def _progress_widgets(self):
        """The progress bar (rendering, algorithms) and the background task
        indicator (project and layer loading, tasks), whose fixed 210 px looked
        squeezed next to the spacer."""
        out = []
        pb = self.sb.findChild(QProgressBar, "mProgressBar")
        if pb is not None:
            out.append(pb)
        for w in self.sb.findChildren(QWidget, "", Qt.FindChildOption.FindDirectChildrenOnly):
            if w.metaObject().className() == "QgsTaskManagerStatusBarWidget":
                out.append(w)
        return out

    def _fill_gap(self):
        """The message field had all the stretch. Without it the remaining widgets
        spread over the whole bar, so an empty spacer takes its place (coordinates,
        scale etc. stay on the right) and the progress indicators grow over that
        gap while something is running."""
        lay = self.sb.layout()
        if lay is None or not hasattr(lay, "insertWidget"):
            return
        idx = lay.indexOf(self.edit)
        self.spacer = QWidget(self.sb)
        self.spacer.setObjectName("CmdLineStatusSpacer")
        self.spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lay.insertWidget(idx + 1 if idx >= 0 else 0, self.spacer, 1)
        for w in self._progress_widgets():
            i = lay.indexOf(w)
            if i < 0:
                continue
            self.growers.append((w, (w.maximumWidth(), lay.stretch(i), lay.itemAt(i).alignment(), w.sizePolicy())))
            w.setMaximumWidth(16777215)
            sp = QSizePolicy(w.sizePolicy())
            sp.setHorizontalPolicy(QSizePolicy.Policy.Expanding)
            w.setSizePolicy(sp)
            lay.setStretch(i, self.PROGRESS_STRETCH)
            # QgsStatusBar adds widgets with an alignment, and an aligned layout
            # item never grows past its size hint, whatever the stretch.
            lay.setAlignment(w, Qt.AlignmentFlag(0))

    def _changed(self, text):
        self.dock.set_status(text)

    def shutdown(self):
        if self.edit is None:
            return
        try:
            self.edit.textChanged.disconnect(self._changed)
            lay = self.sb.layout()
            if self.spacer is not None:
                lay.removeWidget(self.spacer)
                self.spacer.setParent(None)
                self.spacer.deleteLater()
                self.spacer = None
            for w, (maxw, stretch, align, policy) in self.growers:
                try:
                    w.setMaximumWidth(maxw)
                    w.setSizePolicy(policy)
                    i = lay.indexOf(w)
                    if i >= 0:
                        lay.setStretch(i, stretch)
                        lay.setAlignment(w, align)
                except RuntimeError:
                    pass
            self.growers = []
            if self.was_visible:
                self.edit.show()
        except RuntimeError:
            pass
        self.dock.set_status("")
