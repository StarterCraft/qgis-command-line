"""Command registry: collects runnable commands from QGIS and ranks them for a query.

Command ids are stable strings so they can be used as alias targets:
    mActionAddFeature          QAction object name
    act:<menu path>/<text>     QAction without an object name (mostly plugins)
    native:buffer              Processing algorithm id
    options:<page objectName>  Options dialog page (hidden, alias targets only)
    project:<page objectName>  Project properties page (hidden, alias targets only)
    page:<title>               Settings page found live by the QGIS "optionpages" locator filter
    cli:<name>                 Command line meta command
"""

import json
import re
import time
import unicodedata

from qgis.core import QgsApplication, QgsFeedback, QgsLocatorContext, QgsLocatorResult, QgsProject, QgsSettings
from qgis.gui import QgsGui
from qgis.PyQt.QtWidgets import QMenu, QToolBar, QToolButton

from .compat import QAction, QWidgetAction
from .aliases import layout_swap
from .i18n import tr

KIND_ACTION = "cmd"
KIND_ALG = "alg"
KIND_PAGE = "set"
KIND_META = "cli"
KIND_LOCATOR = "loc"

# Toolbars made of other toolbars' commands, skipped when collecting: QGIS
# Studio Themes' ribbon shows QGIS's own actions (collected from their hidden
# toolbars and menus, so a click on the ribbon is echoed as theirs) next to
# stand-ins of its own that would only list them twice. Only its own copies of
# Processing algorithms are collected, to be echoed as the algorithm.
FOREIGN_TOOLBARS = {"studioRibbonHost"}


# ---------------------------------------------------------------------------
# text helpers
# ---------------------------------------------------------------------------
def clean_text(text):
    """'&Add Feature...\tCtrl+.' -> 'Add Feature'"""
    text = (text or "").split("\t")[0]
    text = text.replace("&&", "\0").replace("&", "").replace("\0", "&")
    text = re.sub(r"(\.\.\.|…)\s*$", "", text)
    return " ".join(text.split())


def norm(text):
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.casefold().replace("ё", "е")


_WORD = re.compile(r"[^\W_]+", re.UNICODE)


def split_camel(ident):
    """'mActionAddFeature' -> 'add feature', 'native:buffer' -> 'buffer'"""
    ident = ident.split(":")[-1]
    ident = re.sub(r"^m?Action", "", ident)
    return " ".join(re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", ident)).lower() or ident.lower()


class Command:
    __slots__ = (
        "id", "title", "kind", "context", "icon", "shortcut", "hidden",
        "_run", "_enabled", "n_title", "n_words", "n_initials", "n_id", "n_id_words", "n_ctx",
        "n_tails",
        "payload",
    )

    def __init__(self, cid, title, kind, run, context="", icon=None, shortcut="",
                 enabled=None, hidden=False, payload=None):
        self.id = cid
        self.title = title
        self.kind = kind
        self.context = context
        self.icon = icon
        self.shortcut = shortcut
        self.hidden = hidden
        self.payload = payload
        self._run = run
        self._enabled = enabled
        self.n_title = norm(title)
        self.n_words = _WORD.findall(self.n_title)
        self.n_initials = "".join(w[0] for w in self.n_words)
        # the title without spaces, starting at each word: "временныйслой" finds
        # "Новый временный слой" (Space runs the command, so it can't be typed)
        self.n_tails = ["".join(self.n_words[i:]) for i in range(len(self.n_words))]
        self.n_id = norm(cid)
        self.n_id_words = norm(split_camel(cid))
        self.n_ctx = norm(context)

    def is_enabled(self):
        try:
            return self._enabled() if self._enabled else True
        except Exception:
            return True

    def run(self):
        return self._run()

    def __repr__(self):
        return f"<Command {self.id} {self.title!r}>"


# ---------------------------------------------------------------------------
# scoring
# ---------------------------------------------------------------------------
def is_cyrillic(text):
    return bool(re.search("[а-яё]", text or "", re.IGNORECASE))


def _subsequence(q, s):
    it = iter(s)
    return all(c in it for c in q)


def score_token(t, c):
    """Score a single normalized query token against a command (0 = no match)."""
    if c.n_title == t:
        return 900
    if c.n_title.startswith(t):
        return 800
    for i, w in enumerate(c.n_words):
        if w.startswith(t):
            return 700 - min(i, 10) * 10
    if len(t) >= 2 and c.n_initials.startswith(t):
        return 650
    if len(t) >= 4:
        for i, tail in enumerate(c.n_tails):
            if tail.startswith(t):
                return 680 - min(i, 10) * 10
    if c.n_id == t or c.n_id.split(":")[-1] == t:
        return 640
    compact_id = c.n_id_words.replace(" ", "")
    if compact_id.startswith(t) or c.n_id_words.startswith(t):
        return 600
    if t in c.n_title:
        return 500
    if t in c.n_id:
        return 400
    if len(t) >= 3 and t in c.n_ctx:
        return 200
    if len(t) >= 3 and _subsequence(t, c.n_title.replace(" ", "")):
        return 100
    return 0


def score(tokens, c):
    total = 0
    for t in tokens:
        s = score_token(t, c)
        if not s:
            return 0
        total += s
    return total


# ---------------------------------------------------------------------------
# usage statistics (MRU + frequency)
# ---------------------------------------------------------------------------
class Usage:
    KEY = "command_line/usage"

    def __init__(self):
        try:
            self.data = json.loads(QgsSettings().value(self.KEY, "{}") or "{}")
        except Exception:
            self.data = {}

    def bump(self, cid):
        n, _ = self.data.get(cid, (0, 0))
        self.data[cid] = (n + 1, time.time())
        if len(self.data) > 400:  # trim the long tail
            for k, _v in sorted(self.data.items(), key=lambda kv: kv[1][1])[:100]:
                self.data.pop(k, None)
        QgsSettings().setValue(self.KEY, json.dumps(self.data))

    def bonus(self, cid):
        n, last = self.data.get(cid, (0, 0))
        if not n:
            return 0
        age_h = (time.time() - last) / 3600.0
        return min(n, 20) * 6 + (60 if age_h < 1 else 30 if age_h < 24 else 0)

    def recent(self, limit=15):
        return [k for k, _v in sorted(self.data.items(), key=lambda kv: -kv[1][1])[:limit]]


# ---------------------------------------------------------------------------
# registry
# ---------------------------------------------------------------------------
OPTIONS_PAGES = [
    "mOptionsPageGeneral", "mOptionsPageSystem", "mOptionsPageCRS", "mOptionsPageTransformations",
    "mOptionsPageDataSources", "mOptionsPageGDAL", "mOptionsPageMapCanvas", "mOptionsPageMapTools",
    "mOptionsPageDigitizing", "mOptionsPageColors", "mOptionsPageComposer", "mOptionsPageVariables",
    "mOptionsPageAuth", "mOptionsPageNetwork", "mOptionsPageAcceleration",
]
PROJECT_PAGES = ["mProjOptsGeneral", "mProjOptsCRS", "mProjOptsSymbols", "mProjOptsOWS", "mProjOptsMacros"]


class CommandRegistry:
    STALE_SECONDS = 5.0

    def __init__(self, iface, aliases, meta_commands):
        self.iface = iface
        self.aliases = aliases
        self.usage = Usage()
        self.meta_commands = meta_commands  # callable -> list[Command]
        self._commands = {}
        self._built_at = 0.0
        self._dirty = True
        self._page_filter = None  # -> clone of QGIS' "optionpages" locator filter
        self.listeners = []  # callables(commands, echo_only) run after each rebuild
        # [(QAction, command id)]: actions that run a listed command without
        # being one (Processing's menu copies of algorithms), echoed as it
        self.echo_only = []
        reg = QgsApplication.processingRegistry()
        for sig in ("providerAdded", "providerRemoved", "algorithmsLoaded"):
            if hasattr(reg, sig):
                getattr(reg, sig).connect(self.invalidate)

    def invalidate(self, *args):
        self._dirty = True

    # -- building --------------------------------------------------------
    def ensure_fresh(self):
        if self._dirty or time.time() - self._built_at > self.STALE_SECONDS:
            self.rebuild()

    def rebuild(self):
        cmds = {}
        self._echo_only = []
        for c in self._collect_actions():
            cmds.setdefault(c.id, c)
        for c in self._collect_algorithms():
            cmds.setdefault(c.id, c)
        for c in self._collect_pages():
            cmds.setdefault(c.id, c)
        for c in self.meta_commands():
            cmds[c.id] = c
        self._commands = cmds
        self.echo_only = [(a, cid) for a, cid in self._echo_only if cid in cmds]
        self._built_at = time.time()
        self._dirty = False
        for fn in list(self.listeners):
            try:
                fn(list(cmds.values()), self.echo_only)
            except Exception:
                pass
        return len(cmds)

    def _collect_actions(self):
        seen = set()
        keep = []  # keep wrappers alive so id() values stay unique
        out = []
        used_ids = set()

        def add(action, path, copies_only=False):
            if action is None or id(action) in seen:
                return
            if action.isSeparator() or isinstance(action, QWidgetAction):
                return
            sub = action.menu()
            if sub is not None:
                walk_menu(sub, path + [clean_text(action.text())], copies_only)
                return
            title = clean_text(action.text())
            name = action.objectName()
            if not title or (copies_only and not name.startswith("mProcessingUserMenu_")):
                return
            seen.add(id(action))
            keep.append(action)
            if name.startswith("mProcessingUserMenu_"):
                # Processing's menu copy of an algorithm: the algorithm itself
                # is listed, the copy only reports that it ran
                self._echo_only.append((action, name[len("mProcessingUserMenu_"):]))
                return
            cid = name if name and not name.startswith("qt_") else "act:" + "/".join(path + [title])
            if cid in used_ids:
                return
            used_ids.add(cid)
            sc = action.shortcut().toString() if not action.shortcut().isEmpty() else ""
            out.append(Command(
                cid, title, KIND_ACTION, run=_action_runner(action),
                context=" ▸ ".join(p for p in path if p), icon=action.icon(), shortcut=sc,
                enabled=action.isEnabled, payload=action,
            ))

        def walk_menu(menu, path, copies_only=False):
            if id(menu) in seen or len(path) > 6:
                return
            seen.add(id(menu))
            keep.append(menu)
            for a in menu.actions():
                add(a, path, copies_only)

        mw = self.iface.mainWindow()
        for top in mw.menuBar().actions():
            if top.menu() is not None:
                walk_menu(top.menu(), [clean_text(top.text())])
        foreign = []
        for tb in mw.findChildren(QToolBar):
            if tb.objectName() in FOREIGN_TOOLBARS:
                foreign.append(tb)
                continue
            tbname = clean_text(tb.windowTitle())
            for a in tb.actions():
                if isinstance(a, QWidgetAction):
                    continue
                add(a, [tbname])
            # tool buttons that switch between tools (select, measure, shape
            # digitizing…): their tools are the button's actions or its menu
            for btn in tb.findChildren(QToolButton):
                add(btn.defaultAction(), [tbname])
                for a in btn.actions():
                    add(a, [tbname])
                if btn.menu() is not None:
                    walk_menu(btn.menu(), [tbname])
        try:
            for a in QgsGui.shortcutsManager().listActions():
                add(a, [])
        except Exception:
            pass
        # last: they share menus with QGIS's own buttons, which must be walked
        # in full first
        for tb in foreign:
            for btn in tb.findChildren(QToolButton):
                for a in [btn.defaultAction()] + btn.actions():
                    add(a, [], copies_only=True)
                if btn.menu() is not None:
                    walk_menu(btn.menu(), [], copies_only=True)
        return out

    def _collect_algorithms(self):
        out = []
        try:
            from qgis.core import Qgis
            hide_flag = Qgis.ProcessingAlgorithmFlag.HideFromToolbox
        except Exception:
            hide_flag = None
        for alg in QgsApplication.processingRegistry().algorithms():
            try:
                if hide_flag is not None and alg.flags() & hide_flag:
                    continue
                prov = alg.provider().name() if alg.provider() else ""
                ctx = " ▸ ".join(x for x in (tr("Processing"), prov, alg.group()) if x)
                out.append(Command(
                    alg.id(), alg.displayName(), KIND_ALG,
                    run=_algorithm_runner(alg.id()), context=ctx, icon=alg.icon(),
                ))
            except Exception:
                continue
        return out

    def _collect_pages(self):
        """Stable, hidden page ids (usable as alias targets, not listed in suggestions)."""
        iface = self.iface
        out = []
        for page in OPTIONS_PAGES:
            out.append(Command(
                "options:" + page, split_camel(page.replace("mOptionsPage", "")).title(), KIND_PAGE,
                run=(lambda p=page: iface.showOptionsDialog(iface.mainWindow(), p)),
                context=tr("Options"), hidden=True,
            ))
        for page in PROJECT_PAGES:
            out.append(Command(
                "project:" + page, split_camel(page.replace("mProjOpts", "")).title(), KIND_PAGE,
                run=(lambda p=page: iface.showProjectPropertiesDialog(p)),
                context="Project", hidden=True,
            ))
        return out

    # -- live settings pages via QGIS' own locator filter -----------------
    def set_page_filter(self, provider):
        """provider: callable returning a QgsLocatorFilter (or None) — resolved lazily."""
        self._page_filter = provider

    def _live_pages(self, query):
        flt = self._page_filter() if self._page_filter else None
        if flt is None or len(query) < 2:
            return []
        results = []

        def collect(r):
            results.append(QgsLocatorResult(r))  # copy: the signal argument is a temporary

        try:
            flt.resultFetched.connect(collect)
            ctx = make_locator_context(self.iface)
            flt.fetchResults(query, ctx, QgsFeedback())
        except Exception:
            return []
        finally:
            try:
                flt.resultFetched.disconnect(collect)
            except Exception:
                pass
        out = []
        for r in results:
            title = r.displayString
            ctx = " ▸ ".join(x for x in (r.group, r.description) if x)
            out.append(Command(
                "page:" + title, title, KIND_PAGE,
                run=(lambda res=r, f=flt: f.triggerResult(res)), context=ctx or tr("Options"),
                icon=r.icon,
            ))
        return out

    # -- lookup ----------------------------------------------------------
    def get(self, cid):
        self.ensure_fresh()
        c = self._commands.get(cid)
        if c is None and cid.startswith("page:"):
            title = cid[5:]
            for p in self._live_pages(title):
                if p.title == title:
                    return p
        return c

    def all(self):
        self.ensure_fresh()
        return list(self._commands.values())

    def resolve_alias(self, typed):
        cid = self.aliases.lookup(typed)
        return (cid, self.get(cid)) if cid else (None, None)

    def search(self, query, limit=60):
        """Return [(score, Command, aliases)] best first.

        Aliases are ordered by relevance to what was typed: exact match, then
        prefix match, then aliases in the same script (Cyrillic/Latin) as the
        effective query. The effective query is the variant that actually found
        the command: if the command was only found through the keyboard-layout
        swap ("мшуц" -> "view"), the user typed in the wrong layout and Latin
        aliases come first.
        """
        self.ensure_fresh()
        query = query.strip()
        if not query:
            return self._recent(limit)
        variants = [query]
        swapped = layout_swap(query)
        # A layout swap that turns letters into punctuation ("буф" -> ",ea") is
        # not a word typed in the wrong layout; its leftovers would match junk.
        if swapped and "".join(_WORD.findall(swapped)) == "".join(swapped.split()):
            variants.append(swapped)

        best = {}
        for vi, q in enumerate(variants):
            # words only: spaces and punctuation don't matter (".временный слой")
            tokens = _WORD.findall(norm(q))
            if not tokens:
                continue
            penalty = 0 if vi == 0 else 150
            uq = q.upper()
            # aliases first
            for alias, cid in self.aliases.items():
                if alias == uq or (len(tokens) == 1 and alias.startswith(uq)):
                    c = self._commands.get(cid) or (self.get(cid) if cid.startswith("page:") else None)
                    if c is None:
                        continue
                    s = (5000 if alias == uq else 3000 - len(alias) * 10) - penalty
                    self._keep(best, c, s, q)
            pool = list(self._commands.values())
            if vi == 0:
                pool += self._live_pages(q)
            for c in pool:
                if c.hidden:
                    continue
                s = score(tokens, c)
                if s:
                    s += self.usage.bonus(c.id) - penalty
                    if not c.is_enabled():
                        s -= 150
                    self._keep(best, c, s, q)

        ranked = sorted(best.values(), key=lambda sc: (-sc[0], sc[1].title))
        return [(s, c, self.ordered_aliases(c.id, q)) for s, c, q in ranked[:limit]]

    def ordered_aliases(self, cid, query=""):
        aliases = self.aliases.aliases_for(cid)
        if len(aliases) < 2:
            return aliases
        uq = (query or "").strip().upper()
        if uq:
            want_cyr = is_cyrillic(uq)
        else:
            from .i18n import is_russian
            want_cyr = is_russian()

        def key(a):
            return (
                0 if uq and a == uq else 1 if uq and a.startswith(uq) else 2,
                0 if is_cyrillic(a) == want_cyr else 1,
                len(a),
                a,
            )
        return sorted(aliases, key=key)

    @staticmethod
    def _keep(best, c, s, q):
        cur = best.get(c.id)
        if cur is None or cur[0] < s:
            best[c.id] = (s, c, q)

    def _recent(self, limit):
        out = []
        for cid in self.usage.recent(limit):
            c = self.get(cid)
            if c is not None:
                out.append((0, c, self.ordered_aliases(cid)))
        return out


# ---------------------------------------------------------------------------
# runners
# ---------------------------------------------------------------------------
def _action_runner(action):
    def run():
        if not action.isEnabled():
            raise CommandUnavailable()
        action.trigger()
    return run


def _algorithm_runner(alg_id):
    def run():
        # Same code path as double-clicking in the Processing Toolbox.
        try:
            from qgis.utils import plugins
            proc = plugins.get("processing")
        except Exception:
            proc = None
        if proc is not None and hasattr(proc, "executeAlgorithm"):
            from qgis.utils import iface
            proc.executeAlgorithm(alg_id, iface.mainWindow())
            return
        import processing
        dlg = processing.createAlgorithmDialog(alg_id)
        if dlg is not None:
            dlg.show()
    return run


class CommandUnavailable(Exception):
    pass


def make_locator_context(iface):
    ctx = QgsLocatorContext()
    try:
        canvas = iface.mapCanvas()
        ctx.targetExtent = canvas.mapSettings().visibleExtent()
        ctx.targetExtentCrs = canvas.mapSettings().destinationCrs()
        ctx.transformContext = QgsProject.instance().transformContext()
    except Exception:
        pass
    return ctx
