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

from qgis.PyQt.QtCore import Qt, QEvent, QPoint, QPointF, pyqtSignal, QObject
from qgis.PyQt.QtGui import QKeyEvent, QAction
from qgis.PyQt.QtWidgets import QMainWindow, QMenu, QToolBar, QApplication, QStatusBar, QDockWidget, QTreeView, QLineEdit, QWidget, QVBoxLayout, QProgressBar, QLabel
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
        self.progress = QProgressBar(self.sbar); self.progress.setObjectName("mProgressBar"); self.progress.setMaximumWidth(100)
        self.sbar.addPermanentWidget(self.progress, 1)
        self.coords = QLabel("12.3 45.6", self.sbar)
        self.sbar.addPermanentWidget(self.coords, 0, QgsStatusBar.Anchor.AnchorRight)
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

    # typing on the canvas goes to the line, with the typed letter
    iface.canvas.setFocus(); app.processEvents()
    key(Qt.Key.Key_Z, "z", target=iface.canvas)
    check(inp.hasFocus(), "typing on the canvas focuses the command line")
    check(inp.text() == "z", "the typed letter lands in the line: %r" % inp.text())

    # type ZI + space -> runs zoom tool (alias ZI)
    key(Qt.Key.Key_I, "i", target=inp)
    dock.refresh(); app.processEvents()
    check(dock.popup.isVisible(), "popup visible while typing")
    key(Qt.Key.Key_Space, " ", target=inp)
    app.processEvents()
    check(iface.canvas.mapTool() is iface.zoom_tool, "ZI + Space activates Zoom In tool")
    check(dock.badge.text() == "Zoom In", "badge shows current tool: " + dock.badge.text())
    check(dock.badge.property("state") == "tool", "badge state tool")
    check(inp.hasFocus(), "after a command the focus stays in the line")
    iface.canvas.setMapTool(iface.pan_tool)
    inp.setFocus(); inp.setText("ЯШ"); dock._on_edited("ЯШ")  # ZI typed in the Russian layout
    key(Qt.Key.Key_Return, target=inp)
    last = dock.log.toPlainText().splitlines()[-1]
    check(iface.canvas.mapTool() is iface.zoom_tool and "ZI" in last and "ЯШ" not in last,
          "wrong-layout alias logged as the real alias: %r" % last)

    # Esc on empty line cancels -> pan
    inp.setFocus(); app.processEvents()
    key(Qt.Key.Key_Escape, target=inp)
    check(iface.canvas.mapTool() is iface.pan_tool, "Esc on empty line cancels tool back to Pan")
    check(dock.badge.property("state") == "idle", "badge idle after cancel")
    check(inp.hasFocus(), "Esc cancelling a tool keeps the focus in the line")
    key(Qt.Key.Key_Escape, target=inp)
    check(iface.canvas.hasFocus(), "Esc with nothing to cancel goes to the map")

    # Esc with text typed and suggestions open: one press cancels the tool
    iface.canvas.setMapTool(iface.zoom_tool); app.processEvents()
    inp.setFocus(); inp.setText("bu"); dock._on_edited("bu"); dock.refresh(); app.processEvents()
    key(Qt.Key.Key_Escape, target=inp)
    check(iface.canvas.mapTool() is iface.pan_tool and inp.text() == "" and not dock.popup.isVisible()
          and inp.hasFocus(), "one Esc with text and suggestions cancels the tool at once")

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

    # commands started from the interface are echoed (with the alias as a hint)
    plugin.registry.ensure_fresh()
    iface.opts.trigger(); app.processEvents()
    last = dock.log.toPlainText().splitlines()[-1]
    check("Options" in last and "OP" in last, "menu command echoed with its alias: %r" % last)
    before = len(dock.log.toPlainText().splitlines())
    inp.setFocus(); inp.setText("OP"); dock._on_edited("OP"); key(Qt.Key.Key_Return, target=inp)
    new = dock.log.toPlainText().splitlines()[before:]
    check(len(new) == 1 and "Options" in new[0], "a command run from the line is logged once: %s" % new)
    iface.canvas.setMapTool(iface.pan_tool); app.processEvents()
    before = len(dock.log.toPlainText().splitlines())
    iface.zin.trigger(); app.processEvents()
    new = dock.log.toPlainText().splitlines()[before - 1:]
    check(sum("Zoom In" in l for l in new) == 1, "toolbar map tool echoed once, not twice: %s" % new)
    iface.canvas.setMapTool(iface.pan_tool); app.processEvents()
    # Processing's menu copy of an algorithm is echoed as the algorithm
    from qgis.PyQt.QtWidgets import QToolButton
    vec = iface.mw.menuBar().addMenu("Vector")
    buf_copy = QAction("Buffer…", iface.mw); buf_copy.setObjectName("mProcessingUserMenu_native:buffer")
    vec.addAction(buf_copy)
    # a tool button that switches between tools (its tools are its actions)
    shapes_tb = QToolBar("Shape Digitizing", iface.mw); iface.mw.addToolBar(shapes_tb)
    shapes = QToolButton(shapes_tb)
    circle = QAction("Circle by Radius", iface.mw); circle.setObjectName("mActionCircleProbe")
    arc = QAction("Arc by Radius", iface.mw)  # no object name
    shapes.addActions([circle, arc]); shapes.setDefaultAction(circle)
    shapes_tb.addWidget(shapes)
    # QGIS Studio Themes' ribbon: its stand-ins are not commands of their own
    ribbon = QToolBar("Ribbon", iface.mw); ribbon.setObjectName("studioRibbonHost"); iface.mw.addToolBar(ribbon)
    ribbon_btn = QToolButton(ribbon); ribbon_btn.setDefaultAction(QAction("Ribbon Stand-in", ribbon))
    ribbon.addWidget(ribbon_btn)
    # ...but its own copies of algorithms, on a button or in a drop-down, are echoed
    from qgis.PyQt.QtCore import QObject
    ribbon_owner = QObject()  # the ribbon's actions are not the main window's children
    ribbon_buf = QAction("Buffer…", ribbon_owner); ribbon_buf.setObjectName("mProcessingUserMenu_native:buffer")
    ribbon_alg_btn = QToolButton(ribbon); ribbon_alg_btn.setDefaultAction(ribbon_buf)
    ribbon.addWidget(ribbon_alg_btn)
    ribbon_clip = QAction("Clip…", ribbon_owner); ribbon_clip.setObjectName("mProcessingUserMenu_native:clip")
    ribbon_menu = QMenu(iface.mw); ribbon_menu.addAction(ribbon_clip)
    ribbon_menu.addAction(QAction("Ribbon Stand-in", ribbon_menu))
    ribbon_btn.setMenu(ribbon_menu)
    plugin.registry.rebuild()
    check(plugin.registry.get("mProcessingUserMenu_native:buffer") is None, "Processing menu copy is not listed")
    check(plugin.registry.get("mActionCircleProbe") is not None, "tool button's default tool is listed")
    check(plugin.registry.get("act:Shape Digitizing/Arc by Radius") is not None, "tool button's other tool is listed")
    check(not any(c.title == "Ribbon Stand-in" for c in plugin.registry.all()), "ribbon stand-ins are not listed")
    buf_copy.trigger(); app.processEvents()
    last = dock.log.toPlainText().splitlines()[-1]
    check("Buffer" in last and "BUF" in last, "Processing menu copy echoed as the algorithm: %r" % last)
    for a, title in ((ribbon_buf, "Buffer"), (ribbon_clip, "Clip")):
        dock.clear_log()
        a.trigger(); app.processEvents()
        last = dock.log.toPlainText().splitlines()[-1]
        check(title in last, "ribbon's own algorithm action echoed: %r" % last)
    arc.trigger(); app.processEvents()
    last = dock.log.toPlainText().splitlines()[-1]
    check("Arc by Radius" in last, "tool button's tool echoed: %r" % last)
    # opening a project is reported whatever opened it
    import tempfile
    from qgis.core import QgsProject
    qgs = os.path.join(tempfile.mkdtemp(), "echo_probe.qgs")
    QgsProject.instance().write(qgs)
    QgsProject.instance().read(qgs); app.processEvents()
    last = dock.log.toPlainText().splitlines()[-1]
    check("echo_probe" in last and qgs.replace("\\", "/") in last.replace("\\", "/"),
          "opened project reported: %r" % last)
    QgsProject.instance().clear()

    # takeover
    check(not iface.loc.isVisible(), "status-bar locator hidden")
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
    # act: ids are menu paths and may contain spaces
    spaced = "act:Plugins/Command Line/Settings"
    plugin.aliases.assign("ZSP", spaced)
    check(AliasStore().target("zsp") == spaced, "alias of a command id with spaces survives a reload")
    plugin.aliases.remove("ZSP")
    from qgis_command_line.aliases import parse
    check(parse("; c d\n  a ,  x:B c  \r\nBUF\tnative:buffer\n\nONLY\n") == [("A", "x:B c"), ("BUF", "native:buffer")],
          "alias lines parsed: separators, trailing space, comments")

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

    # --- Space is Enter; spaces in names are optional ---
    inp.setFocus(); inp.setText("options"); dock._on_edited("options"); dock.refresh()
    iface.opened.clear()
    key(Qt.Key.Key_Space, " ", target=inp)
    check(iface.opened == ["options"] and inp.text() == "", "Space = Enter: 'options' + Space runs the top suggestion")
    for q in ("zoomin", ".zoom in", "zoom-in"):
        r = plugin.registry.search(q)
        check(r and r[0][1].id == "mActionZoomIn", "%r finds Zoom In: %s" % (q, [c.id for _s, c, _a in r[:3]]))
    inp.setFocus(); inp.setText("?dl"); dock._on_edited("?dl")
    key(Qt.Key.Key_Space, " ", target=inp)
    check(inp.text() == "?dl ", "in QGIS search ('?') Space types a space: %r" % inp.text())
    key(Qt.Key.Key_Escape, target=inp); inp.clear()
    # a leading '.' makes Space a plain space too; Enter then runs the match
    inp.setFocus(); inp.setText(".zoom"); dock._on_edited(".zoom")
    iface.canvas.setMapTool(iface.pan_tool)
    key(Qt.Key.Key_Space, " ", target=inp)
    check(inp.text() == ".zoom " and iface.canvas.mapTool() is iface.pan_tool,
          "after '.' Space types a space: %r" % inp.text())
    inp.insert("in"); dock._on_edited(inp.text()); dock.refresh()
    key(Qt.Key.Key_Return, target=inp)
    check(iface.canvas.mapTool() is iface.zoom_tool and inp.text() == "", "'.zoom in' + Enter runs Zoom In")
    iface.canvas.setMapTool(iface.pan_tool)
    key(Qt.Key.Key_Escape, target=inp); inp.clear()

    # --- alias editor/file order: by command, Latin before Cyrillic ---
    from qgis_command_line.aliases import pair_order
    pairs = sorted([("ZI", "mActionZoomIn"), ("ПАН", "mActionPan"), ("PAN", "mActionPan"), ("P", "mActionPan")], key=pair_order)
    check([a for a, _c in pairs] == ["P", "PAN", "ПАН", "ZI"], "aliases sorted by command: %s" % pairs)
    plugin.aliases.assign("ПАН", "mActionPan"); plugin.aliases.assign("P", "mActionPan")
    d2 = AliasDialog(plugin.registry, plugin.aliases, plugin.theme, iface.mw)
    rows = [(d2.table.item(r, 0).text(), d2.table.item(r, 1).text()) for r in range(d2.table.rowCount())]
    check(rows == sorted(rows, key=pair_order), "alias table sorted by command")
    i_pan = [a for a, c in rows if c == "mActionPan"]
    j = [a for a, _c in rows].index(i_pan[0])
    check([a for a, _c in rows[j:j + len(i_pan)]] == i_pan and "ПАН" in i_pan, "PAN and ПАН are next to each other: %s" % i_pan)
    with open(plugin.aliases.path, encoding="utf-8") as f:
        body = [l.split() for l in f if l.strip() and not l.startswith((";", "#"))]
    check([tuple(b) for b in body] == sorted([tuple(b) for b in body], key=pair_order), "aliases file sorted by command")

    # --- alias editor: Enter/Tab to the command cell, search with offers, sort ---
    from qgis.PyQt.QtTest import QTest
    from qgis.PyQt.QtWidgets import QAbstractItemView
    from qgis_command_line.alias_dialog import alias_order
    d3 = AliasDialog(plugin.registry, plugin.aliases, plugin.theme, iface.mw)
    d3.show(); d3.activateWindow(); QTest.qWaitForWindowActive(d3, 2000); app.processEvents()
    def esc():
        w = QApplication.focusWidget()
        if w is not None:
            QTest.keyClick(w, Qt.Key.Key_Escape); app.processEvents()
    t = d3.table
    def editing():
        return t.state() == QAbstractItemView.State.EditingState
    for k in (Qt.Key.Key_Return, Qt.Key.Key_Tab):
        r = d3._new_row("", ""); d3._edit_cell(r, 0); app.processEvents()
        ed = QApplication.focusWidget()
        QTest.keyClicks(ed, "qq"); QTest.keyClick(ed, k); app.processEvents()
        check(t.item(r, 0).text() == "QQ" and t.currentRow() == r and t.currentColumn() == 1 and editing(),
              "alias + %s moves to the command cell" % ("Enter" if k == Qt.Key.Key_Return else "Tab"))
        esc()
        t.removeRow(r)
    d3.search.setText("zoom in"); app.processEvents()
    vis = [d3._rows()[r] for r in range(t.rowCount()) if not t.isRowHidden(r)]
    check(vis and all(c == "mActionZoomIn" for _a, c in vis), "search filters rows: %s" % vis)
    d3.search.setText("ZI")
    act = d3.enter_action()
    check(act and act[0] == "edit" and d3._rows()[act[1]][0] == "ZI", "Enter on an existing alias ZI: change it")
    d3.search.setText("ЯШ")
    check(d3.enter_action() and d3.enter_action()[0] == "edit", "alias in the wrong layout is found too")
    d3.search.setFocus(); QTest.keyClick(d3.search, Qt.Key.Key_Return); app.processEvents()
    check(editing() and t.currentColumn() == 1 and t.item(t.currentRow(), 0).text() == "ZI",
          "Enter in the search opens ZI's command")
    esc()
    check(d3.isVisible(), "Enter in the search doesn't close the dialog")
    d3.search.setText("буф")
    check(all("intersect" not in c for c in d3.candidates()), "no junk candidates for 'буф': %s" % d3.candidates())
    r = plugin.registry.search("буф")
    check(all("intersect" not in c.id for _s, c, _a in r), "'буф' doesn't match junk via the ',ea' layout swap")
    d3.search.setText("newal"); d3.search.setFocus()
    check(d3.enter_action() == ("create", "NEWAL") and "NEWAL" in d3.hint.text(), "hint: Enter creates NEWAL")
    QTest.keyClick(d3.search, Qt.Key.Key_Return); app.processEvents()
    check(t.item(t.currentRow(), 0).text() == "NEWAL" and t.currentColumn() == 1 and editing(), "Enter created NEWAL, editing its command")
    esc()
    # matching commands without an alias are rows at the bottom; several can get an alias
    d3.search.setText("cli:")
    cands = d3.candidates()
    check("cli:refresh" in cands and "cli:aliasfile" in cands and "cli:help" not in cands,
          "commands without an alias listed as rows: %s" % cands)
    rows_c = [r for r in range(t.rowCount()) if d3._is_candidate(r)]
    check(rows_c and rows_c == list(range(t.rowCount() - len(rows_c), t.rowCount())), "candidates at the bottom")
    for cid, al in (("cli:refresh", "rb"), ("cli:aliasfile", "af")):
        r = next(r for r in range(t.rowCount()) if d3._is_candidate(r) and d3._rows()[r][1] == cid)
        d3._edit_cell(r, 0); app.processEvents()
        QTest.keyClicks(QApplication.focusWidget(), al); QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Return)
        app.processEvents(); esc()
        check(t.item(r, 0).text() == al.upper() and not d3._is_candidate(r), "alias %s set on the %s row" % (al.upper(), cid))
    check({("RB", "cli:refresh"), ("AF", "cli:aliasfile")} <= set(d3.pairs()) and all(a and c for a, c in d3.pairs()),
          "both new aliases saved; untouched candidates are not")
    d3.search.setText("zoom")
    check("cli:refresh" not in d3.candidates() and ("RB", "cli:refresh") in d3._rows(), "filled candidates stay as rows")
    d3.search.clear()
    d3.sort.setCurrentIndex(d3.sort.findData("alias")); app.processEvents()
    rows = [p for p in d3._rows() if p[0] and p[1]]
    check(rows == sorted(rows, key=alias_order), "sorted by alias")
    t.horizontalHeader().sectionClicked.emit(1); app.processEvents()
    rows = [p for p in d3._rows() if p[0] and p[1]]
    check(d3.sort.currentData() == "command" and rows == sorted(rows, key=pair_order), "header click sorts by command")
    if SHOT:
        d3.search.setText("буф"); app.processEvents()
        d3.grab().save(SHOT.replace(".png", "_aliases.png"))
    d3.reject()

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
    sm = plugin.status_mirror
    lay = iface.sbar.layout()
    check(sm.spacer is not None and lay.indexOf(sm.spacer) >= 0, "spacer takes the message field's place")
    iface.mw.show(); iface.progress.show()
    for _ in range(3): app.processEvents()
    lay.activate(); app.processEvents()
    check(iface.progress.width() > 300, "progress bar stretched: %d px" % iface.progress.width())
    check(iface.coords.geometry().right() > iface.sbar.width() - 60, "right widgets stay on the right")
    iface.progress.hide(); app.processEvents()
    check(iface.coords.geometry().right() > iface.sbar.width() - 60 and sm.spacer.width() > 300,
          "without progress bar the spacer keeps them right-aligned")
    iface.mw.statusBar().clearMessage(); app.processEvents()
    check(not dock.status.isVisible(), "status cleared")

    # --- type-to-focus policy ---
    from qgis.PyQt.QtTest import QTest
    from qgis.PyQt.QtGui import QShortcut, QKeySequence
    iface.mw.activateWindow(); QTest.qWaitForWindowActive(iface.mw, 2000)
    def type_on(w, k, text, mods=Qt.KeyboardModifier.NoModifier):
        inp.clear(); w.setFocus(); app.processEvents()
        QTest.keyClick(w, k, mods); app.processEvents()
    type_on(iface.ltv, Qt.Key.Key_B, "b")
    check(inp.hasFocus() and inp.text() == "b", "typing in the layer tree goes to the line: %r" % inp.text())
    type_on(iface.canvas, Qt.Key.Key_Slash, "/")
    check(inp.hasFocus() and inp.text() == "/", "any printable key counts, '/' too")
    iface.text_field.clear()
    type_on(iface.text_field, Qt.Key.Key_Slash, "/")
    check(iface.text_field.text() == "/" and not inp.hasFocus(), "text fields keep their keys")
    type_on(iface.canvas, Qt.Key.Key_C, "c", Qt.KeyboardModifier.ControlModifier)
    check(not inp.hasFocus(), "Ctrl+letter is not text")
    hits = []
    sc = QShortcut(QKeySequence("Q"), iface.mw); sc.activated.connect(lambda: hits.append(1))
    type_on(iface.canvas, Qt.Key.Key_Q, "q")
    check(hits == [1] and not inp.hasFocus() and inp.text() == "", "a single-letter shortcut wins over the line")
    sc.setParent(None)
    type_on(iface.canvas, Qt.Key.Key_Space, " ")
    check(not inp.hasFocus(), "Space on the map stays with the map")
    dock.hide(); app.processEvents()
    type_on(iface.canvas, Qt.Key.Key_X, "x")
    check(not dock.isVisible() and not inp.hasFocus(), "a closed command line stays closed")
    dock.show(); app.processEvents()
    from qgis_command_line import settings as cl_settings

    # --- (13) history: scroll back to the left, optional line wrap ---
    dock.clear_log(); dock.info("x" * 400); app.processEvents()
    hsb = dock.log.horizontalScrollBar()
    hsb.setValue(hsb.maximum()); check(hsb.value() > 0, "long line scrolls horizontally")
    dock.info("short"); app.processEvents()
    check(hsb.value() == 0, "a new message scrolls the history to the left")
    dock.scroll_left_on_message = False
    hsb.setValue(hsb.maximum()); dock.info("short 2"); app.processEvents()
    check(hsb.value() > 0, "scroll-left can be turned off")
    dock.scroll_left_on_message = True
    dock.info("a  b"); app.processEvents()
    check(dock.log.document().lastBlock().text().replace(" ", " ") == "a  b", "runs of spaces are kept")
    cl_settings.put("log_wrap", True); plugin.apply_settings(); app.processEvents()
    dock.info(" ".join(["word%d" % i for i in range(80)])); app.processEvents()
    lay = dock.log.document().lastBlock().layout()
    check(lay.lineCount() > 1 and hsb.maximum() == 0, "wrap: a long line takes several lines (%d)" % lay.lineCount())
    check(all(lay.lineAt(i).textLength() > 0 and not lay.lineAt(i).textLength() < 4 for i in range(lay.lineCount())),
          "wrap: breaks between words")
    cl_settings.put("log_wrap", False); plugin.apply_settings(); app.processEvents()
    check(dock.log.document().lastBlock().layout().lineCount() == 1, "wrap off again")

    # --- (12) light overlay mode ---
    cl_settings.put("display_mode", "overlay"); plugin.apply_settings(); app.processEvents()
    check(dock.root.parentWidget() is iface.canvas and dock.root.isVisible(), "overlay: line lives over the map")
    check(not dock.isVisible(), "overlay: dock hidden")
    g = dock.root.geometry()
    check(g.bottom() <= iface.canvas.height() and g.width() > 100, "overlay placed at bottom of canvas: %s" % (g.getRect(),))
    check(dock.log.overlay, "overlay: log in light mode")
    dock.clear_log(); dock.info("overlay history line 1"); dock.info("✔ line 2"); app.processEvents()
    dock._update_mask()
    rects = dock.log.line_rects()
    vp = dock.log.viewport()
    check(len(rects) == 2 and abs(rects[-1].bottom() - vp.height()) <= 8,
          "history fills bottom-up: %s in %d" % ([r.getRect() for r in rects], vp.height()))
    from qgis.PyQt.QtGui import QTextCursor as _TC
    _x0 = dock.log.cursorRect(_TC(dock.log.document().lastBlock())).left()
    check(abs(rects[-1].left() + dock.log.PAD_X - _x0) <= 2, "overlay rect starts at the text: %d vs %d"
          % (rects[-1].left() + dock.log.PAD_X, _x0))
    cl_settings.put("log_wrap", True); plugin.apply_settings()
    dock.clear_log(); dock.info(" ".join(["word%d" % i for i in range(40)])); app.processEvents()
    n_lines = dock.log.document().lastBlock().layout().lineCount()
    wr = dock.log.line_rects()
    check(n_lines > 1 and len(wr) == n_lines and all(r.width() < dock.log.viewport().width() + 2 * dock.log.PAD_X for r in wr),
          "overlay: one rect per wrapped line: %d lines, %s" % (n_lines, [r.getRect() for r in wr]))
    cl_settings.put("log_wrap", False); plugin.apply_settings()
    dock.clear_log(); dock.info("overlay history line 1"); dock.info("✔ line 2"); app.processEvents()
    dock._update_mask()
    mask = dock.root.mask()
    far =dock.root.rect().topRight() + QPoint(-5, 5)
    on_line = vp.mapTo(dock.root, rects[-1].center())
    check(not mask.isEmpty() and not mask.contains(far) and mask.contains(on_line)
          and mask.contains(dock.input_row.geometry().center()),
          "mask: lines and input take the mouse, the rest goes to the map")
    canvas_hit = iface.canvas.childAt(dock.root.mapTo(iface.canvas, far))
    check(canvas_hit is iface.canvas.viewport(), "click beside the history reaches the map: %s" % canvas_hit)
    for i in range(20): dock.info("scroll line %d" % i)
    sb = dock.log.verticalScrollBar(); before = sb.value()
    from qgis.PyQt.QtGui import QWheelEvent
    pos = QPointF(vp.rect().center())
    we = QWheelEvent(pos, QPointF(vp.mapToGlobal(vp.rect().center())), QPoint(0, 0), QPoint(0, 120),
                     Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(vp, we)
    check(sb.value() < before, "wheel scrolls the history in light mode (%d -> %d)" % (before, sb.value()))
    iface.canvas.setFocus(); app.processEvents()
    check(not dock.log.emphasis, "history not emphasized when idle")
    QApplication.sendEvent(dock.root, QEvent(QEvent.Type.Enter))
    check(dock.log.emphasis, "hover emphasizes the history")
    QApplication.sendEvent(dock.root, QEvent(QEvent.Type.Leave))
    check(not dock.log.emphasis, "leaving removes the emphasis")
    dock.activate(); app.processEvents()
    check(inp.hasFocus() and dock.log.emphasis, "overlay: activate focuses the input and emphasizes history")
    # history hides 7 s after the focus leaves, comes back with it
    iface.canvas.setFocus(); app.processEvents(); app.processEvents()
    check(dock._history_timer.isActive() and dock._history_timer.interval() == 7000, "focus left: 7 s countdown runs")
    dock._history_timer.stop(); dock._hide_history(); dock._update_mask()
    check(dock.log.isHidden() and dock.root.mask().boundingRect().height() <= dock.input_row.height() + 1,
          "history hidden, only the input row remains")
    dock.info("new message while away")
    check(dock.log.isVisible() and dock._history_timer.isActive(), "a new message shows the history for a while")
    dock._hide_history()
    dock.activate(); app.processEvents()
    check(dock.log.isVisible() and not dock._history_timer.isActive(), "focus back: history back")
    check(all(x.objectName() for x in plugin.menu.actions() if not x.isSeparator()),
          "every plugin menu action has an object name")
    check(plugin.menu.objectName() == "mCommandLineMenu", "the plugin menu itself has an object name")
    # the panel toggle (View > Panels, a command) closes and reopens the floating line
    tva = dock.toggleViewAction()
    tva.trigger(); app.processEvents()
    check(not dock.root.isVisible() and not dock.isVisible(), "toggle closes the light line (panel stays hidden)")
    tva.trigger(); app.processEvents()
    check(dock.root.isVisible() and not dock.isVisible() and inp.hasFocus(), "toggle reopens it and focuses it")
    if SHOT:
        dock.clear_log()
        for line in ("» ZI      Zoom In   mActionZoomIn", "i Rendering finished", "✔ Algorithm finished", "» ZE      Zoom Full"):
            dock.info(line)
        iface.canvas.setFocus(); app.processEvents()
        iface.mw.grab().save(SHOT.replace(".png", "_overlay.png"))
        dock.activate(); app.processEvents()
        iface.mw.grab().save(SHOT.replace(".png", "_overlay_focus.png"))
    cl_settings.put("display_mode", "dock"); plugin.apply_settings(); app.processEvents()
    check(dock.widget() is dock.root and dock.isVisible(), "back to dock mode")
    check(dock.root.mask().isEmpty() and not dock.log.overlay, "dock mode: no mask")
    dock.clear_log(); dock.info("one line"); app.processEvents()
    check(dock.log._top_margin > 0, "dock mode fills bottom-up too (top margin %d)" % dock.log._top_margin)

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

    # --- running state while a command blocks the main thread ---
    from qgis_command_line.commands import Command, KIND_META
    from qgis.PyQt.QtWidgets import QDialog
    from qgis.PyQt.QtCore import QTimer
    import time
    seen = {}
    def last_lines(n=3):
        return [b.replace(" ", " ") for b in dock.log.toPlainText().splitlines()[-n:]]
    def blocking():
        seen["line"] = last_lines(1)[0]
        c = QApplication.overrideCursor()
        seen["cursor"] = c is not None and c.shape() == Qt.CursorShape.WaitCursor
        seen["taskbar"] = dock.busy._taskbar._busy
        if os.environ.get("BUSY_SHOT"):
            iface.mw.grab().save(os.environ["BUSY_SHOT"])
    dock.execute(Command("test:block", "Long job", KIND_META, blocking))
    running = qgis_command_line.i18n.tr("running…")
    check("Long job" in seen.get("line", "") and seen["line"].rstrip().endswith(running),
          "running: '… running…' line written before the command: %r" % seen.get("line"))
    check(seen.get("cursor") and seen.get("taskbar"), "running: wait cursor + taskbar busy during the command")
    check(QApplication.overrideCursor() is None and not dock.busy._taskbar._busy, "busy state cleared after the command")
    ll = last_lines(2)
    check("Long job" in ll[-1] and running not in ll[-1] and running not in ll[-2],
          "running line replaced by the command line: %r" % ll)
    dock.execute(Command("test:block", "Long job", KIND_META, lambda: None))
    ll = last_lines(2)
    check(ll[-1].endswith("×2") and "Long job" not in ll[-2], "repeated command groups as ×2: %r" % ll)
    def chatty():
        dock.info("inner message")
    dock.execute(Command("test:chatty", "Chatty job", KIND_META, chatty))
    ll = last_lines(2)
    check("Chatty job" in ll[0] and running not in ll[0] and ll[1] == "inner message",
          "running line rewritten in place when the command logged after it: %r" % ll)

    def modal_then_work():
        dlg = QDialog(iface.mw); dlg.setModal(True)
        def inside():
            seen["modal_busy"] = dock.busy.shown
            seen["modal_cursor"] = QApplication.overrideCursor()
            dlg.accept()
        def later():  # give the poll timer a chance inside the dialog's loop
            QTimer.singleShot(dock.busy.POLL_MS + 100, inside)
        QTimer.singleShot(0, later)
        dlg.exec()
        t0 = time.time()
        while time.time() - t0 < 0.5:  # the command goes on working, pumping events
            app.processEvents(); time.sleep(0.02)
        seen["after_busy"] = dock.busy.shown
    dock.execute(Command("test:modal", "Modal job", KIND_META, modal_then_work))
    check(seen.get("modal_busy") is False and seen.get("modal_cursor") is None,
          "busy state off under a modal dialog (no wait cursor over it)")
    check(seen.get("after_busy") is True, "busy state back when the dialog closes and the command goes on")
    check(QApplication.overrideCursor() is None, "no wait cursor left after a modal command")

    # a Processing algorithm dialog is not modal, but exec() blocks its caller
    def algorithm_dialog():
        from qgis.PyQt.QtCore import QEventLoop
        dlg = QDialog(iface.mw); loop = QEventLoop()
        def look(k):
            seen[k] = (dock.busy.shown, QApplication.overrideCursor(), dock.busy._taskbar._busy,
                       any(running in l for l in last_lines(2)))
        def inside():
            look("alg")
            dock.execute(Command("test:meanwhile", "Meanwhile", KIND_META, lambda: look("alg_inner")))
            look("alg_after_inner")
            loop.quit()
        QTimer.singleShot(dock.busy.POLL_MS + 100, inside)
        dlg.show(); loop.exec(); dlg.close()
        dock.busy._sync()
        seen["alg_closed"] = dock.busy.shown
    dock.execute(Command("test:alg", "Algorithm dialog", KIND_META, algorithm_dialog))
    idle = (False, None, False, False)
    check(seen.get("alg") == idle, "non-modal algorithm dialog: no running state while it is open: %r" % (seen.get("alg"),))
    inner = seen.get("alg_inner")
    check(inner and inner[0] and inner[1] is not None and inner[2] and inner[3],
          "a command run while the dialog is open has its own running state: %r" % (inner,))
    check(seen.get("alg_after_inner") == idle, "and none is left after it: %r" % (seen.get("alg_after_inner"),))
    check(seen.get("alg_closed") is True, "busy state back when the dialog closes and the command goes on")
    ll = last_lines(2)
    check("Algorithm dialog" in ll[0] and "Meanwhile" in ll[1], "each command logged once, in order: %r" % ll)
    check(QApplication.overrideCursor() is None and not dock.busy.active, "nothing left after the algorithm dialog")

    def nested():
        dock.execute(Command("test:inner", "Inner", KIND_META, lambda: None))
        seen["nested_busy"] = dock.busy.shown
    dock.execute(Command("test:outer", "Outer", KIND_META, nested))
    ll = last_lines(2)
    check(seen.get("nested_busy") and QApplication.overrideCursor() is None
          and not any(running in l for l in ll), "command inside a command: one busy state, both lines finished: %r" % ll)
    def boom():
        raise RuntimeError("boom")
    dock.execute(Command("test:boom", "Boom", KIND_META, boom))
    ll = last_lines(2)
    check(QApplication.overrideCursor() is None and not dock.busy.active and "Boom" in ll[0]
          and running not in ll[0] and "boom" in ll[1], "failing command: line finished, error after it: %r" % ll)

    # --- screenshot ---
    dock.log.clear(); dock.info(qgis_command_line.i18n.tr("HELP_TEXT").splitlines()[0])
    iface.zin.trigger(); app.processEvents()
    inp.setFocus(); inp.setText("zo"); dock._on_edited("zo"); dock.refresh(); app.processEvents()
    iface.mw.grab().save(SHOT) if SHOT else None

    # unload from inside a running command, as Plugin Manager / a reloader does:
    # the dock is deleted (deferred deletes flushed, as by a modal dialog's loop)
    # before execute() returns, and execute() must not touch it afterwards
    from qgis.PyQt import sip
    def unload_now():
        plugin.unload()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    dock.execute(Command("test:unload", "Unload", KIND_META, unload_now))
    app.processEvents()
    check(sip.isdeleted(dock), "unload from a running command: dock deleted, no crash")
    check(QApplication.overrideCursor() is None, "unload from a running command: wait cursor restored")
    check(iface.loc.isVisible(), "unload restores status-bar locator")
    check(not plugin.type_to_focus.enabled, "unload stops type-to-focus")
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

