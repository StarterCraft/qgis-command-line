"""Alias storage: a plain text file in the QGIS profile, acad.pgp style."""

import os
import re
import shutil

from qgis.core import QgsApplication

PLUGIN_DIR = os.path.dirname(__file__)
DEFAULT_FILE = os.path.join(PLUGIN_DIR, "default_aliases.txt")

# Russian ЙЦУКЕН → US QWERTY, so that "ИГА" typed in the wrong layout means "BUF".
_RU = "йцукенгшщзхъфывапролджэячсмитьбю.ё"
_EN = "qwertyuiop[]asdfghjkl;'zxcvbnm,./`"
RU_TO_EN = str.maketrans(_RU + _RU.upper(), _EN + _EN.upper())
EN_TO_RU = str.maketrans(_EN + _EN.upper(), _RU + _RU.upper())


def layout_swap(text):
    """Return the text re-typed in the other keyboard layout, or None if unchanged."""
    if re.search("[а-яё]", text, re.IGNORECASE):
        out = text.translate(RU_TO_EN)
    else:
        out = text.translate(EN_TO_RU)
    return out if out != text else None


def user_file():
    folder = os.path.join(QgsApplication.qgisSettingsDirPath(), "command_line")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "aliases.txt")


# The id runs to the end of the line: act: and page: ids contain menu texts with spaces.
_LINE = re.compile(r"^\s*([^\s,;#]+)\s*[,\s]\s*\*?(\S.*?)\s*$")


def parse(text):
    """Parse alias file text → list of (ALIAS, command_id) preserving order."""
    out = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line[0] in ";#":
            continue
        m = _LINE.match(line)
        if m:
            out.append((m.group(1).upper(), m.group(2)))
    return out


def pair_order(pair):
    """Sort key for (ALIAS, command id): by command, so that all aliases of one
    command (PAN, ПАН) sit together; Latin aliases before Cyrillic ones."""
    alias, cid = pair
    return (cid.casefold(), bool(re.search("[А-ЯЁ]", alias)), len(alias), alias)


class AliasStore:
    def __init__(self):
        self.path = user_file()
        self._aliases = {}  # ALIAS -> command id
        self.load()

    # -- persistence -----------------------------------------------------
    def load(self):
        if not os.path.exists(self.path):
            shutil.copyfile(DEFAULT_FILE, self.path)
        with open(self.path, encoding="utf-8") as f:
            pairs = parse(f.read())
        self._aliases = {}
        for alias, cid in pairs:
            self._aliases[alias] = cid

    def save(self):
        """Rewrite the file keeping the header comment of the current file."""
        header = []
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as f:
                for line in f:
                    if line.strip().startswith((";", "#")) or not line.strip():
                        header.append(line.rstrip("\n"))
                    else:
                        break
        width = max([len(a) for a in self._aliases] + [6]) + 2
        body = [f"{a.ljust(width)}{c}" for a, c in sorted(self._aliases.items(), key=pair_order)]
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("\n".join(header + body) + "\n")

    def reset_defaults(self):
        shutil.copyfile(DEFAULT_FILE, self.path)
        self.load()

    # -- queries ---------------------------------------------------------
    def items(self):
        return list(self._aliases.items())

    def set_all(self, pairs):
        self._aliases = {a.upper(): c for a, c in pairs if a and c}

    def target(self, alias):
        return self._aliases.get(alias.upper())

    def lookup(self, typed):
        """Exact alias match, tolerating a wrong keyboard layout."""
        typed = typed.strip()
        if not typed or " " in typed:
            return None
        cid = self.target(typed)
        if cid is None:
            swapped = layout_swap(typed)
            if swapped:
                cid = self.target(swapped)
        return cid

    def aliases_for(self, cid):
        return [a for a, c in self._aliases.items() if c == cid]

    def assign(self, alias, cid):
        self._aliases[alias.upper()] = cid
        self.save()

    def remove(self, alias):
        self._aliases.pop(alias.upper(), None)
        self.save()
