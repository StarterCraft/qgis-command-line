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
    "Find an alias or a command…": "Найти псевдоним или команду…",
    "By command": "по командам",
    "By alias": "по псевдонимам",
    "Sort:": "Сортировка:",
    "Enter: change the command of {0} (now {1})": "Enter — изменить команду псевдонима {0} (сейчас: {1})",
    "Enter: create alias {0}": "Enter — создать псевдоним {0}",
    "Commands without an alias are at the bottom: type an alias in the first column":
        "Команды без псевдонима — внизу таблицы: впишите псевдоним в первый столбец",
    "Type an alias for this command": "Впишите псевдоним для этой команды",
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
    "running…": "выполняется…",
    "Type in… . for space key suppress. ? searches QGIS. F1 help.":
        "Команда… . вначале — вставка пробела. ? — поиск QGIS. F1 — справка.",
    "Typing anywhere in the main window goes to the command line. QGIS shortcuts, text fields and dialogs keep their keys.":
        "Набор текста в любом месте главного окна попадает в командную строку. Сочетания клавиш QGIS, текстовые поля и диалоги сохраняют свои клавиши.",
    "Settings…": "Настройки…",
    "Command Line Settings": "Настройки командной строки",
    "Panel (classic)": "Панель (классическая)",
    "Over the map (light)": "Поверх карты (лёгкая)",
    "Display": "Отображение",
    "Show notifications in the command line": "Показывать уведомления в командной строке",
    "Show status bar messages in the command line": "Показывать сообщения статус-бара в командной строке",
    "Project opened": "Открыт проект",
    "Scroll the history back to the left on a new message": "Прокручивать историю к началу строк при новом сообщении",
    "Wrap long lines in the history": "Переносить длинные строки в истории",
    "Log commands started from menus, toolbars and shortcuts": "Записывать в историю команды, запущенные из меню, панелей и сочетаниями клавиш",
    "HELP_TEXT": (
        "Командная строка QGIS (бета)\n"
        "  просто печатайте — набор в главном окне попадает сюда\n"
        "               (сочетания клавиш QGIS, текстовые поля и диалоги — в приоритете)\n"
        "  Enter        выполнить: точный псевдоним или выбранную подсказку\n"
        "  Пробел       то же, что Enter (в поиске «?» — обычный пробел)\n"
        "  .текст       точка в начале: Пробел вводит пробел (.временный слой)\n"
        "  Enter/Пробел на пустой строке — повторить последнюю команду\n"
        "  Пробелы в названиях можно не набирать: временныйслой = временный слой\n"
        "  ↑ ↓          подсказки / история ввода\n"
        "  Tab          подставить псевдоним выбранной подсказки\n"
        "  F2           назначить псевдоним выбранной подсказке\n"
        "  Esc          прервать текущую команду; иначе закрыть подсказки → очистить → на карту\n"
        "  ?текст       поиск по локатору QGIS (слои, объекты, закладки, ?go, ?= …)\n"
        "  ALIASES      редактор псевдонимов, HELP — эта справка, CLS — очистить\n"
        "  Цвет названия: действие QGIS · алгоритм · страница настроек · команда строки · поиск QGIS"
    ),
}

_EN = {
    "HELP_TEXT": (
        "QGIS Command Line (beta)\n"
        "  just type — typing in the main window lands here\n"
        "               (QGIS shortcuts, text fields and dialogs come first)\n"
        "  Enter        run: exact alias or the highlighted suggestion\n"
        "  Space        same as Enter (in the '?' search: a plain space)\n"
        "  .text        leading dot: Space types a space (.new memory layer)\n"
        "  Enter/Space on empty input — repeat the last command\n"
        "  Spaces in names are optional: newmemorylayer = new memory layer\n"
        "  Up Down      suggestions / input history\n"
        "  Tab          complete the alias of the highlighted suggestion\n"
        "  F2           assign an alias to the highlighted suggestion\n"
        "  Esc          cancel the current command; otherwise close suggestions → clear → to the map\n"
        "  ?text        search the QGIS locator (layers, features, bookmarks, ?go, ?= …)\n"
        "  ALIASES      alias editor, HELP — this text, CLS — clear the log\n"
        "  Title colour: QGIS action · algorithm · settings page · command line · QGIS search"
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


def is_russian():
    return _language() == "ru"


def tr(text, *args):
    table = _RU if _language() == "ru" else _EN
    out = table.get(text, text)
    return out.format(*args) if args else out
