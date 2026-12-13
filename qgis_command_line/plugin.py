"""QGIS Command Line — plugin entry point."""

import os

from qgis.PyQt.QtCore import Qt, QTimer, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QIcon
from qgis.PyQt.QtWidgets import QMenu

from .alias_dialog import AliasDialog
from .aliases import AliasStore
from .commands import KIND_META, Command, CommandRegistry
from .compat import QAction
from .dock import CommandLineDock
from .i18n import tr
from . import settings
from .integration import (
    ActionEcho, ActivityTracker, MessageBarInterceptor, StatusBarTakeover, StatusMessageMirror, TypeToFocus,
)
from .settings import SettingsDialog
from .locator_bridge import LocatorBridge
from .theme import Theme

HERE = os.path.dirname(__file__)


class CommandLinePlugin:
    def __init__(self, iface):
        self.iface = iface
        self.dock = None
        self.messages = None
        self.status_mirror = None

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
        self.type_to_focus = TypeToFocus(iface, self.dock, mw)
        self.echo = ActionEcho(self.registry, self.dock, mw)
        self.takeover = StatusBarTakeover(iface, mw)

        # Menu-only action: there are no focus keys, typing anywhere goes to the line.
        self.focus_action = QAction(self.icon, tr("Focus command line"), mw)
        self.focus_action.setObjectName("mActionFocusCommandLine")
        self.focus_action.triggered.connect(lambda: self.dock.activate())

        # Plugins ▸ Command Line menu
        self.menu = QMenu(tr("Command Line"), mw)
        self.menu.setIcon(self.icon)
        # the menu's own name: ribbon editors list a submenu's commands only if it has one
        self.menu.setObjectName("mCommandLineMenu")
        self.menu.menuAction().setObjectName("mActionCommandLineMenu")
        tva = self.dock.toggleViewAction()
        tva.setObjectName("mActionToggleCommandLine")
        tva.setIcon(self.icon)
        self.menu.addAction(tva)
        self.menu.addAction(self.focus_action)
        a = self.menu.addAction(tr("Edit aliases…"))
        a.setObjectName("mActionCommandLineAliases")
        a.triggered.connect(self.edit_aliases)
        s_ = self.menu.addAction(tr("Settings…"))
        s_.setObjectName("mActionCommandLineSettings")
        s_.triggered.connect(self.edit_settings)
        self.menu.addSeparator()
        h = self.menu.addAction(tr("Help"))
        h.setObjectName("mActionCommandLineHelp")
        h.triggered.connect(lambda: (self.dock.activate(), self.dock.run_meta("cli:help")))
        iface.pluginMenu().addMenu(self.menu)

        self.apply_settings()
        # Plugins loaded after us may add actions/filters: refresh once QGIS is ready.
        iface.initializationCompleted.connect(self._on_init_completed)
        # build the registry soon, so that interface commands are echoed from the start
        QTimer.singleShot(0, self.registry.ensure_fresh)

    def _on_init_completed(self):
        self.registry.invalidate()
        self.locator.invalidate()
        self.registry.ensure_fresh()
        if settings.get("hide_statusbar_search"):
            self.takeover.restore()
            self.takeover.apply()

    def apply_settings(self):
        takeover = settings.get("hide_statusbar_search")
        if takeover:
            self.takeover.apply()
        else:
            self.takeover.restore()

        if settings.get("intercept_messages") and self.messages is None:
            self.messages = MessageBarInterceptor(self.iface, self.dock, self.iface.mainWindow())
        elif not settings.get("intercept_messages") and self.messages is not None:
            self.messages.shutdown()
            self.messages = None

        if settings.get("mirror_status") and self.status_mirror is None:
            self.status_mirror = StatusMessageMirror(self.iface, self.dock, self.iface.mainWindow())
        elif not settings.get("mirror_status") and self.status_mirror is not None:
            self.status_mirror.shutdown()
            self.status_mirror = None

        self.dock.echo_enabled = settings.get("echo_ui_commands")
        self.dock.scroll_left_on_message = settings.get("log_scroll_left")
        self.dock.set_log_wrap(settings.get("log_wrap"))
        self.dock.set_mode(settings.get("display_mode"))

    def edit_settings(self):
        dlg = SettingsDialog(self.iface.mainWindow())
        if dlg.exec():
            self.apply_settings()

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
        for part in (self.messages, self.status_mirror):
            if part is not None:
                part.shutdown()
        self.messages = self.status_mirror = None
        self.takeover.restore()
        self.type_to_focus.shutdown()
        self.echo.shutdown()
        self.tracker.shutdown()
        self.locator.shutdown()
        self.iface.pluginMenu().removeAction(self.menu.menuAction())
        self.menu.deleteLater()
        self.dock.shutdown()
        self.iface.removeDockWidget(self.dock)
        self.dock.deleteLater()
        self.dock = None
