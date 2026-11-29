"""Tiny dictionary-based i18n (English base, Russian translation).

Alpha shortcut: no .ts/.qm toolchain, the UI language follows QGIS' locale.
"""

from qgis.core import QgsSettings

_RU = {
    "Command Line": "Командная строка",
    "Command:": "Команда:",
    "Search:": "Поиск:",
    "idle": "ожидание",
    "Unknown command: {0}": "Неизвестная команда: {0}",
    "Command is unavailable right now: {0}": "Команда сейчас недоступна: {0}",
    "Nothing to repeat": "Нечего повторять",
    "Repeat": "Повтор",
    "Cancelled": "Отменено",
    "Edit aliases…": "Редактировать псевдонимы…",
    "Command Line Aliases": "Псевдонимы командной строки",
    "Alias": "Псевдоним",
    "Command id": "ID команды",
    "Resolves to": "Команда",
    "Add": "Добавить",
    "Remove": "Удалить",
    "Open file": "Открыть файл",
    "Reset to defaults": "Сбросить к стандартным",
    "Reset all aliases to the defaults shipped with the plugin?": "Сбросить все псевдонимы к стандартным?",
    "not found": "не найдена",
    "Assign alias": "Назначить псевдоним",
    "Alias for “{0}”:": "Псевдоним для «{0}»:",
    "Alias {0} → {1}": "Псевдоним {0} → {1}",
    "Alias {0} is already used by {1}. Reassign?": "Псевдоним {0} уже занят командой {1}. Переназначить?",
    "Assign alias… (F2)": "Назначить псевдоним… (F2)",
    "Copy command id": "Копировать ID команды",
    "Show command line": "Показать командную строку",
    "Focus command line": "Перейти в командную строку",
    "Hide search bar from status bar": "Убрать строку поиска из статус-бара",
    "Return focus to map after command": "Возвращать фокус на карту после команды",
    "Help": "Справка",
    "Edit command aliases": "Редактировать псевдонимы команд",
    "Show command line help": "Справка по командной строке",
    "Clear command history window": "Очистить окно истории",
    "Rebuild command list": "Перестроить список команд",
    "Open aliases file": "Открыть файл псевдонимов",
    "Command list rebuilt: {0} commands": "Список команд перестроен: {0} команд",
    "Options": "Параметры",
    "Command line": "Командная строка",
    "Processing": "Обработка",
    "QGIS search": "Поиск QGIS",
    "searching…": "поиск…",
    "no results": "ничего не найдено",
    "Dialog": "Диалог",
    "Opened: {0}": "Открыто: {0}",
    "Type a command or alias. / on the map focuses this line. ? searches QGIS. F1 help.":
        "Введите команду или псевдоним. / на карте — фокус сюда. ? — поиск QGIS. F1 — справка.",
    "HELP_TEXT": (
        "Командная строка QGIS (альфа)\n"
        "  /            на карте — перейти в строку (Ctrl+K — отовсюду)\n"
        "  Enter        выполнить: точный псевдоним или выбранную подсказку\n"
        "  Пробел       выполнить, если введён точный псевдоним\n"
        "  Enter/Пробел на пустой строке — повторить последнюю команду\n"
        "  ↑ ↓          подсказки / история ввода\n"
        "  Tab          подставить псевдоним выбранной подсказки\n"
        "  F2           назначить псевдоним выбранной подсказке\n"
        "  Esc          закрыть подсказки → очистить → прервать текущую команду\n"
        "  ?текст       поиск по локатору QGIS (слои, объекты, закладки, ?go, ?= …)\n"
        "  ALIASES      редактор псевдонимов, HELP — эта справка, CLS — очистить"
    ),
}

_EN = {
    "HELP_TEXT": (
        "QGIS Command Line (alpha)\n"
        "  /            on the map — focus this line (Ctrl+K from anywhere)\n"
        "  Enter        run: exact alias or the highlighted suggestion\n"
        "  Space        run if the input is an exact alias\n"
        "  Enter/Space on empty input — repeat the last command\n"
        "  Up Down      suggestions / input history\n"
        "  Tab          complete the alias of the highlighted suggestion\n"
        "  F2           assign an alias to the highlighted suggestion\n"
        "  Esc          close suggestions → clear → cancel current command\n"
        "  ?text        search the QGIS locator (layers, features, bookmarks, ?go, ?= …)\n"
        "  ALIASES      alias editor, HELP — this text, CLS — clear the log"
    ),
}

_lang = None


def _language():
    global _lang
    if _lang is None:
        loc = QgsSettings().value("locale/userLocale", "") or ""
        if not loc:
            from qgis.PyQt.QtCore import QLocale

            loc = QLocale.system().name()
        _lang = "ru" if str(loc).lower().startswith("ru") else "en"
    return _lang


def tr(text, *args):
    table = _RU if _language() == "ru" else _EN
    out = table.get(text, text)
    return out.format(*args) if args else out
