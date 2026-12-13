"""Busy signals while a command blocks the QGIS main thread.

A command (QAction.trigger, a Processing dialog …) runs in the GUI thread, so
while it works the event loop is stopped and nothing can be repainted or
animated. The command line writes a "running…" line before the command starts
(see CommandLineDock.execute); on top of it this module gives:

* a wait cursor, set through the OS at once;
* on Windows, the busy (indeterminate) progress on the QGIS taskbar button:
  Explorer draws and animates it, so it keeps moving while QGIS is frozen.

A command that opens a dialog may also not return until the dialog is closed,
but then it is waiting for the user, not working: an event loop of its own runs
inside the command. That is true of modal dialogs and of Processing algorithm
dialogs, which are not modal but still block their caller (exec()). Both
signals are put away meanwhile and come back if the command goes on working
afterwards. A command that only pumps events (processEvents) starts no event
loop and still counts as working.

The indicator does not belong to the dock: a command may unload the plugin
(and delete the dock) while it runs, and the cursor and the taskbar must
still be restored afterwards.
"""

import sys

from qgis.PyQt.QtCore import QObject, Qt, QThread, QTimer
from qgis.PyQt.QtWidgets import QApplication


class BusyIndicator(QObject):
    POLL_MS = 150

    def __init__(self, main_window):
        super().__init__()  # no parent: it must outlive the dock, see above
        self._commands = []  # running commands, innermost last: [loop level, on_wait]
        self._shown = False
        self._taskbar = WinTaskbar(main_window)
        self._timer = QTimer(self)
        self._timer.setInterval(self.POLL_MS)
        self._timer.timeout.connect(self._sync)

    @property
    def active(self):
        return bool(self._commands)

    @property
    def shown(self):
        return self._shown

    def begin(self, on_wait=None):
        """on_wait is called once if the command turns out to wait for the
        user in an event loop of its own (an open dialog)."""
        self._commands.append([self._loop_level(), on_wait])
        if len(self._commands) == 1:  # a command running a command: one indicator
            QApplication.instance().focusChanged.connect(self._on_focus)
            self._timer.start()
        self._sync()

    def end(self):
        if not self._commands:
            return
        self._commands.pop()
        if self._commands:
            self._sync()  # the outer command may be waiting in its dialog
        else:
            self._stop()

    def _stop(self):
        self._timer.stop()
        try:
            QApplication.instance().focusChanged.disconnect(self._on_focus)
        except Exception:
            pass
        self._apply(False)

    def shutdown(self):
        if self._commands:
            self._commands.clear()
            self._stop()
        self._taskbar.release()

    # ------------------------------------------------------------------
    def _on_focus(self, _old, _now):
        # a dialog takes the focus when it opens and gives it back
        self._sync()

    def _sync(self):
        if not self._commands:
            return
        command = self._commands[-1]
        level, on_wait = command
        waiting = self._loop_level() > level
        self._apply(not waiting and QApplication.activeModalWidget() is None)
        if waiting and on_wait is not None:
            command[1] = None
            on_wait()

    @staticmethod
    def _loop_level():
        return QThread.currentThread().loopLevel()

    def _apply(self, show):
        if show == self._shown:
            return
        self._shown = show
        if show:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        else:
            QApplication.restoreOverrideCursor()
        self._taskbar.set_busy(show)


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
