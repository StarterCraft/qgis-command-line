"""Bridge to the QGIS locator: '?text' searches layers, features, bookmarks, …

The status-bar QgsLocatorWidget is hidden by the plugin, so we run our *own*
QgsLocator populated with clones of the app's filters (the locator itself
clones filters for its worker threads, so this is a supported operation).
QgsLocator.registerFilter() restores the user's prefix/enabled settings.
"""

from qgis.core import QgsLocator, QgsLocatorResult
from qgis.gui import QgsLocatorWidget
from qgis.PyQt.QtCore import QObject, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QWidget

from .commands import KIND_LOCATOR, Command, make_locator_context

try:
    from qgis.PyQt import sip
except ImportError:  # pragma: no cover
    import sip


def find_locator_widget(iface):
    """The status-bar QgsLocatorWidget of the main window.

    In real QGIS (4.2.3 verified) sip does not resolve the app's locator widget to
    its Python class, so findChild(QgsLocatorWidget) returns None and the widget is
    seen as a plain QWidget named "LocatorWidget". Match on the C++ class name and
    cast instead.
    """
    mw = iface.mainWindow()
    w = mw.findChild(QgsLocatorWidget)
    if w is not None:
        return w
    for scope in (mw.statusBar(), mw):
        if scope is None:
            continue
        for c in scope.findChildren(QWidget):
            if c.metaObject().className() == "QgsLocatorWidget":
                return sip.cast(c, QgsLocatorWidget)
    return None


class LocatorBridge(QObject):
    results_changed = pyqtSignal()
    finished = pyqtSignal()

    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.locator = None
        self._source_names = None
        self._results = []
        self._running = False
        self._emit_timer = QTimer(self)
        self._emit_timer.setSingleShot(True)
        self._emit_timer.setInterval(40)
        self._emit_timer.timeout.connect(self.results_changed.emit)
        self._page_filter = None
        self._clones = []
        self._retired = []  # locators still finishing their threads

    # -- setup -------------------------------------------------------------
    def app_filters(self):
        w = find_locator_widget(self.iface)
        if w is None or w.locator() is None:
            return []
        return list(w.locator().filters())

    def _ensure(self):
        filters = self.app_filters()
        names = tuple(f.name() for f in filters)
        if self.locator is not None and names == self._source_names:
            return self.locator is not None
        self._teardown()
        if not filters:
            return False
        loc = QgsLocator(self)
        # Keep Python references: a clone of a *Python* filter loses its
        # overrides if its wrapper is garbage-collected.
        self._clones = []
        for f in filters:
            try:
                cl = f.clone()
            except Exception:
                cl = None
            if cl is not None:
                self._clones.append(cl)
                loc.registerFilter(cl)
        loc.foundResult.connect(self._found)
        loc.finished.connect(self._finished)
        self.locator = loc
        self._source_names = names
        return True

    def _teardown(self):
        """Retire the current locator without ever blocking the GUI thread.

        QgsLocator.cancel() waits for worker threads; a Python filter running in
        such a thread needs the GIL held by us → deadlock. So we cancel without
        blocking and delete the locator (and release its filter clones) only
        once its threads have finished.
        """
        loc = self.locator
        if loc is None:
            return
        self.locator = None
        clones = self._clones
        self._clones = []
        self._results = []
        try:
            loc.foundResult.disconnect(self._found)
            loc.finished.disconnect(self._finished)
        except Exception:
            pass
        if loc.isRunning():
            self._retired.append((loc, clones))

            def done(loc=loc):
                self._retired[:] = [x for x in self._retired if x[0] is not loc]
                loc.deleteLater()

            loc.finished.connect(done)
            loc.cancelWithoutBlocking()
        else:
            loc.deleteLater()

    def invalidate(self):
        """Forget cached filters (plugins may have registered new ones)."""
        self._source_names = None
        self._page_filter = None

    def page_filter(self):
        """A private clone of the 'optionpages' filter for synchronous use."""
        if self._page_filter is None:
            for f in self.app_filters():
                if f.name() == "optionpages":
                    try:
                        self._page_filter = f.clone()
                    except Exception:
                        self._page_filter = None
                    break
        return self._page_filter

    def prefixes(self):
        if not self._ensure():
            return []
        out = []
        for f in self.locator.filters():
            if f.enabled() and f.activePrefix():
                out.append((f.activePrefix(), f.displayName()))
        return sorted(out)

    # -- search ------------------------------------------------------------
    def search(self, text):
        if not self._ensure():
            return False
        if self.locator.isRunning():
            self.locator.cancelWithoutBlocking()
        self._results = []
        self._running = True
        ctx = make_locator_context(self.iface)
        self.locator.fetchResults(text, ctx)
        self._emit_timer.start()
        return True

    def cancel(self):
        if self.locator is not None and self.locator.isRunning():
            self.locator.cancelWithoutBlocking()
        self._running = False

    def is_running(self):
        return self._running

    def _found(self, result):
        # The signal argument is a temporary owned by Qt: copy it, never keep the wrapper.
        self._results.append(QgsLocatorResult(result))
        if not self._emit_timer.isActive():
            self._emit_timer.start()

    def _finished(self):
        self._running = False
        self._emit_timer.start()
        self.finished.emit()

    def commands(self, limit=80):
        """Results as (group title, Command) sorted by filter priority, then score."""
        rows = []
        for r in self._results:
            flt = r.filter
            if flt is None:
                continue
            try:
                prio = int(getattr(flt.priority(), "value", flt.priority()))
            except Exception:
                prio = 2
            group = flt.displayName()
            ctx = " ▸ ".join(x for x in (r.group, r.description) if x)
            cmd = Command(
                "loc:" + flt.name() + ":" + r.displayString, r.displayString, KIND_LOCATOR,
                run=(lambda res=r, f=flt: f.triggerResult(res)), context=ctx, icon=r.icon,
            )
            rows.append((prio, group, -r.score, cmd))
        rows.sort(key=lambda x: (x[0], x[1], x[2]))
        return [(g, c) for _p, g, _s, c in rows[:limit]]

    def shutdown(self):
        self._emit_timer.stop()
        self._teardown()
        self._page_filter = None
