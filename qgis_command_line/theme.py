"""Code-editor look: colors and font from QGIS' own code editor color scheme."""

from qgis.PyQt.QtGui import QColor, QFont, QFontDatabase
from qgis.PyQt.QtWidgets import QApplication


class Theme:
    def __init__(self):
        self.reload()

    def reload(self):
        pal = QApplication.palette()
        fallback = {
            "bg": pal.base().color(), "fg": pal.text().color(),
            "keyword": QColor("#8959a8"), "comment": QColor("#8e908c"),
            "number": QColor("#c82829"), "method": QColor("#4271ae"),
            "error": QColor("#e31a1c"), "margin_bg": pal.alternateBase().color(),
            "margin_fg": pal.mid().color(), "sel_bg": pal.highlight().color(),
            "sel_fg": pal.highlightedText().color(), "caret": pal.alternateBase().color(),
            "string": QColor("#718c00"), "cursor": pal.text().color(),
        }
        self.c = dict(fallback)
        try:
            from qgis.gui import QgsCodeEditor, QgsCodeEditorColorScheme

            R = QgsCodeEditorColorScheme.ColorRole
            roles = {
                "bg": R.Background, "fg": R.Default, "keyword": R.Keyword, "comment": R.Comment,
                "number": R.Number, "method": R.Method, "error": R.Error,
                "margin_bg": R.MarginBackground, "margin_fg": R.MarginForeground,
                "sel_bg": R.SelectionBackground, "sel_fg": R.SelectionForeground,
                "caret": R.CaretLine, "string": R.DoubleQuote, "cursor": R.Cursor,
            }
            for k, role in roles.items():
                col = QgsCodeEditor.color(role)
                if col.isValid():
                    self.c[k] = col
            self.font = QgsCodeEditor.getMonospaceFont()
        except Exception:
            self.font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        if not isinstance(self.font, QFont):
            self.font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        self.font.setStyleHint(QFont.StyleHint.TypeWriter)

    def hex(self, key):
        return self.c[key].name()

    def stylesheet(self):
        c = self.hex
        return f"""
#CmdLineRoot {{ background: {c('bg')}; }}
#CmdLineLog {{
    background: {c('bg')}; color: {c('comment')}; border: none;
    selection-background-color: {c('sel_bg')}; selection-color: {c('sel_fg')};
}}
#CmdLineInputRow {{ background: {c('caret')}; border-top: 1px solid {c('margin_bg')}; }}
#CmdLinePrompt {{ color: {c('keyword')}; background: transparent; padding-left: 4px; }}
#CmdLineBadge {{
    color: {c('bg')}; background: {c('method')}; border-radius: 3px; padding: 0px 6px;
}}
#CmdLineBadge[state="idle"] {{ background: {c('margin_bg')}; color: {c('margin_fg')}; }}
#CmdLineBadge[state="dialog"] {{ background: {c('number')}; color: {c('bg')}; }}
#CmdLineInput {{
    background: transparent; color: {c('fg')}; border: none; padding: 2px 2px;
    selection-background-color: {c('sel_bg')}; selection-color: {c('sel_fg')};
}}
#CmdLinePopup {{
    background: {c('bg')}; color: {c('fg')}; border: 1px solid {c('margin_fg')};
    outline: none;
}}
"""
