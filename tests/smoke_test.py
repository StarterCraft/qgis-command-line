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
from qgis.PyQt.QtWidgets import QMainWindow, QMenu, QToolBar, QApplication, QStatusBar, QDockWidget, QTreeView, QLineEdit, QWidget, QVBoxLayout
from qgis.gui import QgsMapCanvas, QgsMapToolPan, QgsMapToolZoom, QgsLocatorWidget, QgsMessageBar, QgsStatusBar
from qgis.core import Qgis


class FakeIface(QObject):
    initializationCompleted = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.mw = QMainWindow()
        self.mw.resize(1200, 800)
        self.canvas = QgsMapCanvas(self.mw)
        central = QWidget(self.mw)
        cl = QVBoxLayout(central)
        self.bar = QgsMessageBar(central)
        cl.addWidget(self.bar)
        cl.addWidget(self.canvas)
        self.mw.setCentralWidget(central)
        self.sbar = QgsStatusBar(self.mw.statusBar())
        self.sbar.setParentStatusBar(self.mw.statusBar())
        self.mw.statusBar().addPermanentWidget(self.sbar, 10)
        self.loc = QgsLocatorWidget(self.mw)
        self.sbar.addPermanentWidget(self.loc)
        ltd = QDockWidget("Layers", self.mw)
        self.ltv = QTreeView(ltd)
        ltd.setWidget(self.ltv)
        self.mw.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, ltd)
        self.text_field = QLineEdit(ltd)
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
    def messageBar(self): return self.bar
    def statusBarIface(self): return self.sbar
    def layerTreeView(self): return self.ltv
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
    keys = [sc.key().toString() for sc in plugin.focus_keys.shortcuts]
    check(set(keys) == {"/", "\\", "Ctrl+K"}, "default focus keys: %s" % keys)
    from qgis_command_line.locator_bridge import find_locator_widget
    check(find_locator_widget(iface) is not None, "locator widget found")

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


    # --- (2) Space applies a suggestion chosen with the arrows ---
    iface.canvas.setMapTool(iface.pan_tool)
    inp.setFocus(); inp.setText("zoom"); dock._on_edited("zoom"); dock.refresh()
    titles = [i.command.title for i in dock.popup.items() if i.command]
    target = "Zoom In"
    idx = titles.index(target)
    for _ in range(idx + 1):  # first Down only marks "moved" when popup already open
        key(Qt.Key.Key_Down, target=inp)
    while dock.popup.current() and dock.popup.current().command.title != target:
        key(Qt.Key.Key_Down, target=inp)
    key(Qt.Key.Key_Space, " ", target=inp)
    check(iface.canvas.mapTool() is iface.zoom_tool, "Space runs the suggestion chosen with arrows")
    iface.canvas.setMapTool(iface.pan_tool)

    # --- (4/5) alias order follows the language of the query ---
    plugin.aliases.assign("VIEW", "mActionZoomIn")
    plugin.aliases.assign("ВИД", "mActionZoomIn")
    reg = plugin.registry
    def top_alias(q):
        for _s, c, al in reg.search(q):
            if c.id == "mActionZoomIn":
                return al[0] if al else None
    r = reg.search("view")
    check(r[0][1].id == "mActionZoomIn" and r[0][2][0] == "VIEW", "'view' -> command with alias VIEW first, shows VIEW: %s" % r[0][2])
    r = reg.search("вид")
    check(r[0][1].id == "mActionZoomIn" and r[0][2][0] == "ВИД", "'вид' -> shows ВИД first: %s" % r[0][2])
    check(top_alias("мшуц") == "VIEW", "wrong layout 'мшуц' -> Latin alias VIEW: %s" % top_alias("мшуц"))
    check(top_alias("ВИ") == "ВИД", "Cyrillic prefix shows Cyrillic alias")
    check(top_alias("zoom") == "VIEW" or top_alias("zoom") in ("ZI", "ZZ"), "Latin title query shows a Latin alias: %s" % top_alias("zoom"))

    # --- (3) message bar notifications go to the command line ---
    iface.bar.pushWarning("Layer", "Something <b>odd</b> happened")
    for _ in range(5): app.processEvents()
    check("Layer: Something odd happened" in dock.log.toPlainText(), "warning shown in the command line")
    check(len(iface.bar.items()) == 0, "warning removed from the message bar")
    from qgis.PyQt.QtWidgets import QProgressBar
    iface.bar.pushWidget(QProgressBar(), Qgis.MessageLevel.Info)
    for _ in range(5): app.processEvents()
    check(len(iface.bar.items()) == 1, "message bar items with widgets stay in the bar")
    iface.bar.clearWidgets()

    # --- (11) identical messages are grouped ---
    dock.clear_log()
    dock.info("same thing"); dock.info("same thing"); dock.info("same thing")
    lines = dock.log.toPlainText().splitlines()
    check(lines == ["same thing  ×3"], "identical lines grouped: %s" % lines)
    dock.info("other"); dock.info("same thing")
    check(dock.log.toPlainText().splitlines()[-1] == "same thing", "grouping only for consecutive lines")

    # --- (10) status bar text mirrored ---
    iface.mw.statusBar().showMessage("Rendering map…")
    app.processEvents()
    check(dock.status.isVisible() and "Rendering" in dock.status.toolTip(), "status message shown in the command line")
    check(plugin.status_mirror.edit.isHidden(), "status bar message field hidden")
    iface.mw.statusBar().clearMessage(); app.processEvents()
    check(not dock.status.isVisible(), "status cleared")

    # --- (6/7) focus keys anywhere: '\' on canvas, '/' as shortcut, '/' still types in text fields ---
    from qgis.PyQt.QtTest import QTest
    iface.mw.activateWindow(); QTest.qWaitForWindowActive(iface.mw, 2000)
    iface.canvas.setFocus(); app.processEvents()
    key(Qt.Key.Key_Backslash, "\\", target=iface.canvas)
    check(inp.hasFocus(), "'\\' on the canvas focuses the command line")
    iface.ltv.setFocus(); app.processEvents()
    QTest.keyClick(iface.ltv, Qt.Key.Key_Slash); app.processEvents()
    check(inp.hasFocus(), "'/' in the layer tree focuses the command line")
    iface.text_field.setFocus(); app.processEvents()
    QTest.keyClick(iface.text_field, Qt.Key.Key_Slash, Qt.KeyboardModifier.NoModifier); app.processEvents()
    check(iface.text_field.text() == "/" and not inp.hasFocus(), "'/' still types into text fields")
    from qgis_command_line import settings as cl_settings
    cl_settings.set_focus_keys(["F9", "Ctrl+Shift+Space"])
    plugin.apply_settings()
    check([sc.key().toString() for sc in plugin.focus_keys.shortcuts] == ["F9", "Ctrl+Shift+Space"], "several custom focus keys")
    iface.ltv.setFocus(); app.processEvents()
    QTest.keyClick(iface.ltv, Qt.Key.Key_F9); app.processEvents()
    check(inp.hasFocus(), "custom key F9 focuses the command line")
    cl_settings.set_focus_keys(cl_settings.DEFAULT_KEYS); plugin.apply_settings()

    # --- (12) light overlay mode ---
    cl_settings.put("display_mode", "overlay"); plugin.apply_settings(); app.processEvents()
    check(dock.root.parentWidget() is iface.canvas and dock.root.isVisible(), "overlay: line lives over the map")
    check(not dock.isVisible(), "overlay: dock hidden")
    g = dock.root.geometry()
    check(g.bottom() <= iface.canvas.height() and g.width() > 100, "overlay placed at bottom of canvas: %s" % (g.getRect(),))
    check(dock.history.fade and dock.history.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents), "overlay history fades and lets mouse through")
    dock.activate(); app.processEvents()
    check(inp.hasFocus(), "overlay: activate focuses the input")
    if SHOT:
        dock.info("overlay history line 1"); dock.info("overlay history line 2")
        iface.mw.grab().save(SHOT.replace(".png", "_overlay.png"))
    cl_settings.put("display_mode", "dock"); plugin.apply_settings(); app.processEvents()
    check(dock.widget() is dock.root and dock.isVisible(), "back to dock mode")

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
    check(not plugin.focus_keys.shortcuts, "unload removes focus keys")
    check(not plugin.status_mirror and iface.sbar.findChildren(QLineEdit)[0].isVisibleTo(iface.sbar), "unload restores status message field")
except Exception:
    traceback.print_exc()
    ok = False

print("RESULT:", "OK" if ok else "FAILED")
sys.stdout.flush(); sys.stderr.flush()
try:
    app.exitQgis()
except Exception: pass
os._exit(0 if ok else 1)

