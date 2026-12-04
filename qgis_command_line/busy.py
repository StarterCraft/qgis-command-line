"""'Running…' state while a command blocks the QGIS main thread.

A command (QAction.trigger, a Processing dialog …) runs in the GUI thread, so
while it works the event loop is stopped and nothing can be repainted or
animated. What can still be done:

* paint the running state (label + busy bar) *before* the command starts
  (a synchronous repaint), so the frozen window at least says what it is doing;
* a wait cursor, set through the OS at once;
* on Windows, the busy (indeterminate) progress on the QGIS taskbar button:
  Explorer draws and animates it, so it keeps moving while QGIS is frozen.

A command that opens a modal dialog also does not return until the dialog is
closed, but then the event loop runs (inside the dialog): the running state is
put away while a modal window is up and comes back if the command goes on
working after it was closed. If the command itself pumps events, the bar
animates normally.

The indicator does not belong to the dock: a command may unload the plugin
(and delete the dock) while it runs, and the cursor and the taskbar must
still be restored afterwards.
"""

import sys

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, Qt, QTimer
from qgis.PyQt.QtWidgets import QApplication


class BusyIndicator(QObject):
    POLL_MS = 150

    def __init__(self, main_window, label, bar):
        super().__init__()  # no parent: it must outlive the dock, see above
        self._label = label
        self._bar = bar
        self._depth = 0
        self._shown = False
        self._cursor = False
        self._taskbar = WinTaskbar(main_window)
        self._timer = QTimer(self)
        self._timer.setInterval(self.POLL_MS)
        self._timer.timeout.connect(self._sync)

    @property
    def active(self):
        return self._depth > 0

    def begin(self, title):
        self._depth += 1
        if self._depth > 1:  # a command running a command: one indicator
            return
        if self._alive(self._label):
            fm = self._label.fontMetrics()
            self._label.setText(fm.elidedText(title, Qt.TextElideMode.ElideRight,
                                              self._label.maximumWidth() - 8))
            self._label.setToolTip(title)
        QApplication.instance().focusChanged.connect(self._on_focus)
        self._timer.start()
        self._apply(QApplication.activeModalWidget() is None, paint=True)

    def end(self):
        if self._depth == 0:
            return
        self._depth -= 1
        if self._depth:
            return
        self._timer.stop()
        try:
            QApplication.instance().focusChanged.disconnect(self._on_focus)
        except Exception:
            pass
        self._apply(False)

    def shutdown(self):
        while self._depth:
            self.end()
        self._taskbar.release()

    # ------------------------------------------------------------------
    def _on_focus(self, _old, _now):
        # a modal dialog takes the focus when it opens and gives it back
        self._sync()

    def _sync(self):
        if self._depth:
            self._apply(QApplication.activeModalWidget() is None)

    def _apply(self, show, paint=False):
        if show == self._shown:
            return
        self._shown = show
        for w in (self._label, self._bar):
            if self._alive(w):
                w.setVisible(show)
        if show and not self._cursor:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            self._cursor = True
        elif not show and self._cursor:
            QApplication.restoreOverrideCursor()
            self._cursor = False
        self._taskbar.set_busy(show)
        if paint and show and self._alive(self._bar):
            # The command is about to block the event loop: paint now, the
            # frozen window then shows the running state instead of the line
            # as it was before the command.
            row = self._bar.parentWidget()
            if row is not None:
                row.repaint()

    @staticmethod
    def _alive(w):
        return w is not None and not sip.isdeleted(w)


class WinTaskbar:
    """ITaskbarList3 progress state of the main window's taskbar button
    (no Qt6 wrapper for it any more). Does nothing outside Windows or if
    anything about COM fails."""

    TBPF_NOPROGRESS = 0
    TBPF_INDETERMINATE = 1
    _SET_PROGRESS_STATE = 10  # vtable: IUnknown 0-2, ITaskbarList 3-7, ITaskbarList2 8, ITaskbarList3 9 ...
    _RELEASE = 2

    def __init__(self, main_window):
        self._window = main_window
        self._obj = None
        self._failed = sys.platform != "win32"
        self._busy = False

    def set_busy(self, busy):
        if busy == self._busy:
            return
        self._busy = busy
        obj = self._instance()
        if obj is None:
            return
        try:
            import ctypes
            from ctypes import wintypes
            hwnd = int(self._window.winId())
            fn = self._method(obj, self._SET_PROGRESS_STATE,
                              ctypes.HRESULT, wintypes.HWND, ctypes.c_int)
            fn(obj, hwnd, self.TBPF_INDETERMINATE if busy else self.TBPF_NOPROGRESS)
        except Exception:
            self._failed = True

    def release(self):
        if self._obj is None:
            return
        self.set_busy(False)
        try:
            import ctypes
            self._method(self._obj, self._RELEASE, ctypes.c_ulong)(self._obj)
        except Exception:
            pass
        self._obj = None

    def _instance(self):
        if self._obj is not None or self._failed:
            return self._obj
        try:
            import ctypes
            ole32 = ctypes.OleDLL("ole32")

            class GUID(ctypes.Structure):
                _fields_ = [("d1", ctypes.c_ulong), ("d2", ctypes.c_ushort),
                            ("d3", ctypes.c_ushort), ("d4", ctypes.c_ubyte * 8)]

            def guid(s):
                g = GUID()
                ole32.CLSIDFromString(ctypes.c_wchar_p(s), ctypes.byref(g))
                return g

            clsid = guid("{56FDF344-FD6D-11d0-958A-006097C9A090}")  # CLSID_TaskbarList
            iid = guid("{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF}")    # IID_ITaskbarList3
            obj = ctypes.c_void_p()
            # the GUI thread is already a COM apartment (Qt initialises OLE)
            ole32.CoCreateInstance(ctypes.byref(clsid), None, 1,  # CLSCTX_INPROC_SERVER
                                   ctypes.byref(iid), ctypes.byref(obj))
            self._method(obj, 3, ctypes.HRESULT)(obj)  # HrInit (raises on failure)
            self._obj = obj
        except Exception:
            self._failed = True
        return self._obj

    @staticmethod
    def _method(obj, index, restype, *argtypes):
        import ctypes
        vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[index])
