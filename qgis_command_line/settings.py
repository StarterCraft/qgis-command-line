"""Plugin settings (QgsSettings) and the settings dialog."""

from qgis.core import QgsSettings
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QVBoxLayout,
)

from .i18n import tr

PREFIX = "command_line/"
DEFAULTS = {
    "display_mode": "dock",
    "hide_statusbar_search": True,
    "intercept_messages": True,
    "mirror_status": True,
    "echo_ui_commands": True,
    "log_scroll_left": True,
    "log_wrap": False,
}


def get(key):
    default = DEFAULTS[key]
    return QgsSettings().value(PREFIX + key, default, type=type(default))


def put(key, value):
    QgsSettings().setValue(PREFIX + key, value)


class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Command Line Settings"))
        self.resize(460, 260)

        self.mode = QComboBox()
        self.mode.addItem(tr("Panel (classic)"), "dock")
        self.mode.addItem(tr("Over the map (light)"), "overlay")
        self.mode.setCurrentIndex(max(0, self.mode.findData(get("display_mode"))))
        self.cb = {}
        form = QFormLayout()
        form.addRow(tr("Display"), self.mode)
        for key, label in (
            ("hide_statusbar_search", tr("Hide search bar from status bar")),
            ("intercept_messages", tr("Show notifications in the command line")),
            ("mirror_status", tr("Show status bar messages in the command line")),
            ("echo_ui_commands", tr("Log commands started from menus, toolbars and shortcuts")),
            ("log_scroll_left", tr("Scroll the history back to the left on a new message")),
            ("log_wrap", tr("Wrap long lines in the history")),
        ):
            c = QCheckBox(label)
            c.setChecked(get(key))
            self.cb[key] = c
            form.addRow(c)

        note = QLabel(tr("Typing anywhere in the main window goes to the command line. "
                         "QGIS shortcuts, text fields and dialogs keep their keys."))
        note.setWordWrap(True)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(note)
        lay.addStretch(1)
        lay.addWidget(bb)

    def accept(self):
        put("display_mode", self.mode.currentData())
        for key, c in self.cb.items():
            put(key, c.isChecked())
        super().accept()
