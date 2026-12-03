"""Plugin settings (QgsSettings) and the settings dialog."""

import json

from qgis.core import QgsSettings
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox, QHBoxLayout,
    QKeySequenceEdit, QListWidget, QPushButton, QVBoxLayout,
)

from .i18n import tr

PREFIX = "command_line/"
DEFAULT_KEYS = ["/", "\\", "Ctrl+K"]
DEFAULTS = {
    "display_mode": "dock",
    "hide_statusbar_search": True,
    "return_focus": True,
    "intercept_messages": True,
    "mirror_status": True,
}


def get(key):
    default = DEFAULTS[key]
    return QgsSettings().value(PREFIX + key, default, type=type(default))


def put(key, value):
    QgsSettings().setValue(PREFIX + key, value)


def focus_keys():
    raw = QgsSettings().value(PREFIX + "focus_keys", "", type=str)
    try:
        keys = json.loads(raw) if raw else list(DEFAULT_KEYS)
    except Exception:
        keys = list(DEFAULT_KEYS)
    return [k for k in keys if isinstance(k, str) and k.strip()]


def set_focus_keys(keys):
    QgsSettings().setValue(PREFIX + "focus_keys", json.dumps(list(keys)))


class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Command Line Settings"))
        self.resize(460, 440)

        # focus keys ---------------------------------------------------------
        keys_box = QGroupBox(tr("Keys that focus the command line"))
        self.keys = QListWidget()
        for k in focus_keys():
            self.keys.addItem(k)
        self.key_edit = QKeySequenceEdit()
        if hasattr(self.key_edit, "setMaximumSequenceLength"):
            self.key_edit.setMaximumSequenceLength(1)
        add = QPushButton(tr("Add"))
        add.clicked.connect(self._add_key)
        rem = QPushButton(tr("Remove"))
        rem.clicked.connect(lambda: [self.keys.takeItem(self.keys.row(i)) for i in self.keys.selectedItems()])
        reset = QPushButton(tr("Reset to defaults"))
        reset.clicked.connect(self._reset_keys)
        row = QHBoxLayout()
        row.addWidget(self.key_edit, 1)
        row.addWidget(add)
        row.addWidget(rem)
        kl = QVBoxLayout(keys_box)
        kl.addWidget(self.keys)
        kl.addLayout(row)
        kl.addWidget(reset)

        # display / behaviour ------------------------------------------------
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
            ("return_focus", tr("Return focus to map after command")),
        ):
            c = QCheckBox(label)
            c.setChecked(get(key))
            self.cb[key] = c
            form.addRow(c)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(keys_box, 1)
        lay.addLayout(form)
        lay.addWidget(bb)

    def _add_key(self):
        seq = self.key_edit.keySequence().toString()
        if seq and not self.keys.findItems(seq, self._exact()):
            self.keys.addItem(seq)
        self.key_edit.clear()

    @staticmethod
    def _exact():
        from qgis.PyQt.QtCore import Qt
        return Qt.MatchFlag.MatchExactly

    def _reset_keys(self):
        self.keys.clear()
        for k in DEFAULT_KEYS:
            self.keys.addItem(k)

    def accept(self):
        set_focus_keys([self.keys.item(i).text() for i in range(self.keys.count())])
        put("display_mode", self.mode.currentData())
        for key, c in self.cb.items():
            put(key, c.isChecked())
        super().accept()
