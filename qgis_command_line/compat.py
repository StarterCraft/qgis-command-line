"""Qt5/Qt6 compatibility helpers (QGIS 3.40+ and QGIS 4.x share one code base)."""

from qgis.PyQt import QtCore, QtGui, QtWidgets

try:  # Qt6: QAction / QShortcut live in QtGui
    QAction = QtGui.QAction
    QShortcut = QtGui.QShortcut
except AttributeError:  # pragma: no cover - Qt5
    QAction = QtWidgets.QAction
    QShortcut = QtWidgets.QShortcut

QWidgetAction = QtWidgets.QWidgetAction

QT6 = QtCore.QT_VERSION >= 0x060000


def enum_value(e):
    """Integer value of a Qt enum member regardless of PyQt flavour."""
    if hasattr(e, "value"):
        return e.value
    return int(e)
