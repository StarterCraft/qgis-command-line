r"""Offscreen smoke test: runs the plugin inside a real QgsApplication with a fake iface.

Run with the QGIS Python (Windows):
    "C:\Program Files\QGIS 4.x\bin\python-qgis.bat" tests\smoke_test.py [screenshot.png]
Set QT_QPA_FONTDIR=C:/Windows/Fonts for readable text in the screenshot.
"""
import os, sys, tempfile, traceback
os.environ["QT_QPA_PLATFORM"] = "offscreen"
SHOT = sys.argv[1] if len(sys.argv) > 1 else None
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from qgis.core import QgsApplication
app = QgsApplication([], True, tempfile.mkdtemp())  # isolated profile dir
app.initQgis()
from qgis.analysis import QgsNativeAlgorithms
QgsApplication.processingRegistry().addProvider(QgsNativeAlgorithms())

from qgis.PyQt.QtCore import Qt, QEvent, pyqtSignal, QObject
from qgis.PyQt.QtGui import QKeyEvent, QAction
from qgis.PyQt.QtWidgets import QMainWindow, QMenu, QToolBar, QApplication, QStatusBar
from qgis.gui import QgsMapCanvas, QgsMapToolPan, QgsMapToolZoom, QgsLocatorWidget


class FakeIface(QObject):
    initializationCompleted = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.mw = QMainWindow()
        self.mw.resize(1200, 800)
        self.canvas = QgsMapCanvas(self.mw)
        self.mw.setCentralWidget(self.canvas)
        self.loc = QgsLocatorWidget(self.mw)
        self.mw.statusBar().addPermanentWidget(self.loc)
        m = self.mw.menuBar().addMenu("&View")
        self.pan = QAction("&Pan Map", self.mw); self.pan.setObjectName("mActionPan"); self.pan.setCheckable(True)
        self.zin = QAction("Zoom &In", self.mw); self.zin.setObjectName("mActionZoomIn"); self.zin.setCheckable(True)
        self.opts = QAction("&Options…", self.mw); self.opts.setObjectName("mActionOptions")
        sub = m.addMenu("Zoom")
        sub.addAction(self.zin)
        m.addAction(self.pan)
        m.addAction(self.opts)
        dis = QAction("Add Feature", self.mw); dis.setObjectName("mActionAddFeature"); dis.setEnabled(False)
        tb = QToolBar("Digitizing", self.mw); tb.addAction(dis); self.mw.addToolBar(tb)
        self.pan_tool = QgsMapToolPan(self.canvas); self.pan_tool.setAction(self.pan)
        self.zoom_tool = QgsMapToolZoom(self.canvas, False); self.zoom_tool.setAction(self.zin)
        self.pan.triggered.connect(lambda: self.canvas.setMapTool(self.pan_tool))
        self.zin.triggered.connect(lambda: self.canvas.setMapTool(self.zoom_tool))
        self.opened = []
        self.opts.triggered.connect(lambda: self.opened.append("options"))
        self.plugin_menu = self.mw.menuBar().addMenu("&Plugins")
        self.registered = []

    def mainWindow(self): return self.mw
    def mapCanvas(self): return self.canvas
    def actionPan(self): return self.pan
    def pluginMenu(self): return self.plugin_menu
    def addDockWidget(self, area, dock): self.mw.addDockWidget(area, dock)
    def removeDockWidget(self, dock): self.mw.removeDockWidget(dock)
    def registerMainWindowAction(self, a, s): self.registered.append(a); a.setShortcut(s); return True
    def unregisterMainWindowAction(self, a): self.registered.remove(a); return True
    def showOptionsDialog(self, parent=None, currentPage=""): self.opened.append("options:" + currentPage)
    def showProjectPropertiesDialog(self, currentPage=""): self.opened.append("project:" + currentPage)


ok = True
def check(cond, msg):
    global ok
    print(("PASS " if cond else "FAIL ") + msg)
    ok = ok and bool(cond)

try:
    iface = FakeIface()
    import qgis.utils
    qgis.utils.iface = iface
    iface.mw.show()
    iface.canvas.setMapTool(iface.pan_tool)

    import qgis_command_line
    plugin = qgis_command_line.classFactory(iface)
    plugin.initGui()
    dock = plugin.dock
    app.processEvents()

    reg = plugin.registry
    n = reg.rebuild()
    check(n > 100, f"registry built: {n} commands")
    check(reg.get("mActionZoomIn") is not None, "action in submenu collected")
    check(reg.get("mActionZoomIn").context == "View ▸ Zoom", "menu path context: " + reg.get("mActionZoomIn").context)
    check(reg.get("mActionOptions").title == "Options", "title cleaned of & and …")
    check(reg.get("native:buffer") is not None, "processing algorithm collected")

    r = reg.search("buf")
    check(r and r[0][1].id == "native:buffer", "BUF alias ranks buffer first: " + (r[0][1].id if r else "-"))
    r = reg.search("ИГА")
    check(r and r[0][1].id == "native:buffer", "Cyrillic layout ИГА -> BUF")
    r = reg.search("zoom in")
    check(r and r[0][1].id == "mActionZoomIn", "multi-word title search")
    r = reg.search("buffer")
    check(any(c.id == "native:buffer" for _s, c, _a in r[:3]), "full name search")
    r = reg.search("ref")  # "reprojectlayer"? fixgeometries? just make sure it returns
    check(isinstance(r, list), "search returns list")
    check(reg.resolve_alias("ze")[0] == "mActionZoomFullExtent", "alias resolve (case-insensitive)")

    # keyboard flow
    inp = dock.input
    def key(k, text="", mods=Qt.KeyboardModifier.NoModifier, target=None):
        target = target or QApplication.focusWidget() or inp
        ev = QKeyEvent(QEvent.Type.KeyPress, k, mods, text)
        QApplication.sendEvent(target, ev)
        app.processEvents()

    # '/' on canvas focuses the line
    iface.canvas.setFocus(); app.processEvents()
    key(Qt.Key.Key_Slash, "/", target=iface.canvas)
    check(inp.hasFocus(), "'/' on the canvas focuses the command line")
    check(inp.text() == "", "'/' itself is not typed into the line")

    # type ZI + space -> runs zoom tool (alias ZI)
    for ch in "zi":
        key(getattr(Qt.Key, "Key_" + ch.upper()), ch, target=inp)
    dock.refresh(); app.processEvents()
    check(dock.popup.isVisible(), "popup visible while typing")
    key(Qt.Key.Key_Space, " ", target=inp)
    app.processEvents()
    check(iface.canvas.mapTool() is iface.zoom_tool, "ZI + Space activates Zoom In tool")
    check(dock.badge.text() == "Zoom In", "badge shows current tool: " + dock.badge.text())
    check(dock.badge.property("state") == "tool", "badge state tool")

    # Esc on empty line cancels -> pan
    inp.setFocus(); app.processEvents()
    key(Qt.Key.Key_Escape, target=inp)
    check(iface.canvas.mapTool() is iface.pan_tool, "Esc on empty line cancels tool back to Pan")
    check(dock.badge.property("state") == "idle", "badge idle after cancel")

    # repeat last with Enter on empty
    inp.setFocus(); app.processEvents()
    key(Qt.Key.Key_Return, target=inp)
    check(iface.canvas.mapTool() is iface.zoom_tool, "Enter on empty line repeats last command")

    # full-name search + Enter executes top suggestion
    inp.setFocus(); inp.setText("options"); dock._on_edited("options"); dock.refresh()
    key(Qt.Key.Key_Return, target=inp)
    check("options" in iface.opened, "typing 'options' + Enter triggers the Options action")

    # hidden alias target options:page
    inp.setFocus(); inp.setText("OPD"); dock._on_edited("OPD")
    key(Qt.Key.Key_Return, target=inp)
    check("options:mOptionsPageDigitizing" in iface.opened, "OPD alias opens options digitizing page")

    # disabled action
    inp.setFocus(); inp.setText("L"); dock._on_edited("L")
    key(Qt.Key.Key_Return, target=inp)
    log = dock.log.toPlainText()
    check("Add Feature" in log and "!" in log, "disabled command reports unavailable")

    # unknown
    inp.setFocus(); inp.setText("QQQZZZ"); dock._on_edited("QQQZZZ")
    key(Qt.Key.Key_Return, target=inp)
    check("QQQZZZ" in dock.log.toPlainText(), "unknown command logged")

    # takeover
    check(not iface.loc.isVisible(), "status-bar locator hidden")
    check(plugin.focus_action.shortcut().toString() == "Ctrl+K", "Ctrl+K bound to command line")

    # locator bridge
    check(plugin.locator._ensure() is not None, "locator bridge ensures (filters: %d)" % len(plugin.locator.app_filters()))

    # meta commands
    inp.setFocus(); inp.setText("CLS"); dock._on_edited("CLS")
    key(Qt.Key.Key_Return, target=inp)
    check(dock.log.toPlainText().strip().startswith("»") or dock.log.toPlainText().strip() == "", "CLS clears log")

    # Up on empty shows recent
    inp.setFocus(); inp.clear()
    key(Qt.Key.Key_Up, target=inp)
    check(dock.popup.isVisible() and len(dock.popup.items()) >= 2, "Up on empty shows recent commands (%d)" % len(dock.popup.items()))
    key(Qt.Key.Key_Escape, target=inp)

    # alias assign persistence
    plugin.aliases.assign("ZZ", "mActionZoomIn")
    from qgis_command_line.aliases import AliasStore
    check(AliasStore().target("zz") == "mActionZoomIn", "alias saved to file and reloaded")

    # popup painting (offscreen grab exercises the delegate)
    inp.setFocus(); inp.setText("zoom"); dock.refresh()
    pm = dock.popup.grab()
    check(not pm.isNull(), "popup renders")
    dock.grab()

    # alias dialog construct
    from qgis_command_line.alias_dialog import AliasDialog
    d = AliasDialog(plugin.registry, plugin.aliases, plugin.theme, iface.mw)
    check(d.table.rowCount() > 50, "alias dialog lists aliases: %d" % d.table.rowCount())
    unresolved = [d.table.item(r, 0).text() for r in range(d.table.rowCount()) if "⚠" in d.table.item(r, 2).text()]
    print("     unresolved in fake env (expected for mAction* absent here):", len(unresolved))


    # --- '?' locator mode with a python filter (exercises clone + async) ---
    from qgis.core import QgsLocatorFilter, QgsLocatorResult
    class Demo(QgsLocatorFilter):
        hits = []
        def clone(self): return Demo()
        def name(self): return "demo"
        def displayName(self): return "Demo layers"
        def prefix(self): return "dl"
        def fetchResults(self, s, ctx, fb):
            for t in ("roads", "rivers", "rail"):
                if s.lower() in t:
                    r = QgsLocatorResult(); r.displayString = t; r.score = 1.0; r.filter = self
                    self.resultFetched.emit(r)
        def triggerResult(self, r): Demo.hits.append(r.displayString)
    demo_filter = Demo(); iface.loc.locator().registerFilter(demo_filter)
    plugin.locator._source_names = None
    inp.setFocus(); inp.setText("?ri"); dock._on_edited("?ri"); dock.refresh()
    import time
    t0 = time.time()
    while time.time() - t0 < 3 and not any(i.command for i in dock.popup.items()):
        app.processEvents(); time.sleep(0.02)
    names = [i.command.title for i in dock.popup.items() if i.command]
    check("rivers" in names, "?ri finds locator results: %s" % names)
    key(Qt.Key.Key_Return, target=inp)
    check(Demo.hits == ["rivers"], "Enter triggers locator result: %s" % Demo.hits)

    # --- screenshot ---
    dock.log.clear(); dock.info(qgis_command_line.i18n.tr("HELP_TEXT").splitlines()[0])
    iface.zin.trigger(); app.processEvents()
    inp.setFocus(); inp.setText("zo"); dock._on_edited("zo"); dock.refresh(); app.processEvents()
    iface.mw.grab().save(SHOT) if SHOT else None

    plugin.unload()
    app.processEvents()
    check(iface.loc.isVisible(), "unload restores status-bar locator")
    check(plugin.focus_action not in iface.registered, "unload unregisters action")
except Exception:
    traceback.print_exc()
    ok = False

print("RESULT:", "OK" if ok else "FAILED")
sys.stdout.flush(); sys.stderr.flush()
try:
    app.exitQgis()
except Exception: pass
os._exit(0 if ok else 1)

