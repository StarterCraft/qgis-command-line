"""QGIS Command Line — plugin entry point."""

import os

from qgis.core import QgsSettings
from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QIcon
from qgis.PyQt.QtWidgets import QMenu

from .alias_dialog import AliasDialog
from .aliases import AliasStore
from .commands import KIND_META, Command, CommandRegistry
from .compat import QAction
from .dock import CommandLineDock
from .i18n import tr
from .integration import ActivityTracker, SlashHook, StatusBarTakeover
from .locator_bridge import LocatorBridge
from .theme import Theme

HERE = os.path.dirname(__file__)


class CommandLinePlugin:
    SETTING_TAKEOVER = "command_line/hide_statusbar_search"
    SETTING_FOCUS = "command_line/return_focus"

    def __init__(self, iface):
        self.iface = iface
        self.dock = None
        self._actions = []

    # ------------------------------------------------------------------
    def initGui(self):
        iface = self.iface
        mw = iface.mainWindow()
        self.icon = QIcon(os.path.join(HERE, "icon.svg"))
        self.theme = Theme()
        self.aliases = AliasStore()
        self.locator = LocatorBridge(iface, mw)
        self.registry = CommandRegistry(iface, self.aliases, self._meta_commands)
        self.registry.set_page_filter(self.locator.page_filter)

        self.dock = CommandLineDock(iface, self.registry, self.aliases, self.locator, self.theme, mw)
        iface.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.dock)

        self.tracker = ActivityTracker(iface, self.dock, mw)
        self.slash = SlashHook(iface, self.dock, mw)
        self.takeover = StatusBarTakeover(iface)

        # Focus action (Ctrl+K, rebindable in Settings ▸ Keyboard Shortcuts)
        self.focus_action = QAction(self.icon, tr("Focus command line"), mw)
        self.focus_action.setObjectName("mActionFocusCommandLine")
        self.focus_action.triggered.connect(lambda: self.dock.activate())
        mw.addAction(self.focus_action)
        iface.registerMainWindowAction(self.focus_action, "Ctrl+K")

        # Plugins ▸ Command Line menu
        self.menu = QMenu(tr("Command Line"), mw)
        self.menu.setIcon(self.icon)
        tva = self.dock.toggleViewAction()
        tva.setIcon(self.icon)
        self.menu.addAction(tva)
        self.menu.addAction(self.focus_action)
        a = self.menu.addAction(tr("Edit aliases…"))
        a.triggered.connect(self.edit_aliases)
        self.menu.addSeparator()
        self.takeover_action = self.menu.addAction(tr("Hide search bar from status bar"))
        self.takeover_action.setCheckable(True)
        self.takeover_action.setChecked(QgsSettings().value(self.SETTING_TAKEOVER, True, type=bool))
        self.takeover_action.toggled.connect(self._set_takeover)
        self.focus_back_action = self.menu.addAction(tr("Return focus to map after command"))
        self.focus_back_action.setCheckable(True)
        self.focus_back_action.setChecked(QgsSettings().value(self.SETTING_FOCUS, True, type=bool))
        self.focus_back_action.toggled.connect(lambda on: QgsSettings().setValue(self.SETTING_FOCUS, on))
        self.menu.addSeparator()
        h = self.menu.addAction(tr("Help"))
        h.triggered.connect(lambda: (self.dock.activate(), self.dock.run_meta("cli:help")))
        iface.pluginMenu().addMenu(self.menu)

        self._set_takeover(self.takeover_action.isChecked())
        # Plugins loaded after us may add actions/filters: refresh once QGIS is ready.
        iface.initializationCompleted.connect(self._on_init_completed)

    def _on_init_completed(self):
        self.registry.invalidate()
        if self.takeover_action.isChecked():
            self.takeover.restore()
            self.takeover.apply()

    def _set_takeover(self, on):
        QgsSettings().setValue(self.SETTING_TAKEOVER, on)
        if on:
            self.takeover.apply()
            self.focus_action.setShortcut("Ctrl+K")
        else:
            self.takeover.restore()
            self.focus_action.setShortcut("")

    # ------------------------------------------------------------------
    def _meta_commands(self):
        def help_():
            self.dock.info(tr("HELP_TEXT"))
            prefixes = self.locator.prefixes()
            if prefixes:
                self.dock.info("  " + "  ".join(f"?{p} {n}" for p, n in prefixes))
            self.dock.info("  " + self.aliases.path)

        def refresh():
            n = self.registry.rebuild()
            self.dock.info(tr("Command list rebuilt: {0} commands", n))

        ctx = tr("Command line")
        return [
            Command("cli:aliases", tr("Edit command aliases"), KIND_META, self.edit_aliases, ctx, self.icon),
            Command("cli:help", tr("Show command line help"), KIND_META, help_, ctx, self.icon),
            Command("cli:cls", tr("Clear command history window"), KIND_META, lambda: self.dock.clear_log(), ctx),
            Command("cli:refresh", tr("Rebuild command list"), KIND_META, refresh, ctx),
            Command("cli:aliasfile", tr("Open aliases file"), KIND_META,
                    lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.aliases.path)), ctx),
        ]

    def edit_aliases(self):
        dlg = AliasDialog(self.registry, self.aliases, self.theme, self.iface.mainWindow())
        dlg.exec()

    # ------------------------------------------------------------------
    def unload(self):
        try:
            self.iface.initializationCompleted.disconnect(self._on_init_completed)
        except Exception:
            pass
        self.takeover.restore()
        self.slash.shutdown()
        self.tracker.shutdown()
        self.locator.shutdown()
        self.iface.unregisterMainWindowAction(self.focus_action)
        self.iface.mainWindow().removeAction(self.focus_action)
        self.iface.pluginMenu().removeAction(self.menu.menuAction())
        self.menu.deleteLater()
        self.dock.shutdown()
        self.iface.removeDockWidget(self.dock)
        self.dock.deleteLater()
        self.dock = None
