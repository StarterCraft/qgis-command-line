# QGIS Command Line (beta)

An experimental rethink of the QGIS search bar: a **CAD-style command line**.
The search bar leaves the status bar and becomes a dockable, code-styled panel
(the status bar keeps only status). Commands run by **alias** (`BUF`, `ZE`, `L`, `M`…)
or by **name**. The panel always shows **what is running right now**.

```
┌ Command Line ──────────────────────────────────────────────────────────────┐
│ » ZI      Zoom In   mActionZoomIn                                          │
│ » BUF     Buffer    native:buffer                                          │
│ *Cancelled*  Zoom In                                                       │
├────────────────────────────────────────────────────────────────────────────┤
│ ZE      Zoom Full        View ▸ Zoom               mActionZoomFullExtent   │  ← suggestions
│ BUF     Buffer           Processing ▸ Vector geo…  native:buffer           │    (colour = kind)
├────────────────────────────────────────────────────────────────────────────┤
│ [Add Feature]  Command: ze▌                          Rendering map…        │  ← status text
└────────────────────────────────────────────────────────────────────────────┘
```

Two display modes (*Plugins ▸ Command Line ▸ Settings…*):

- **Panel (classic):** a regular dock widget.
- **Over the map (light):** the line floats at the bottom of the map canvas. Only the input row
  has a solid box. Each history line gets a background only behind its text, like subtitles, and
  older lines are more transparent. While the line is hovered or focused, all lines become nearly
  opaque. The mouse wheel scrolls the history over the lines, and everywhere else (beside and
  between the lines) clicks, drags and the wheel reach the map. The history disappears 7 s after
  the line loses focus and comes back with the focus; a new message shows it for another 7 s.
  *View ▸ Panels ▸ Command Line* (or that command typed into the line) hides and shows the
  floating line, as it does the panel.

History fills bottom-up in both modes: the newest line is always next to the input.

Target: QGIS 4.x (Qt6). Written to also run on QGIS 3.40+ (Qt5), which has not been tested.
Developed and smoke-tested against QGIS 4.2.3.

## Install for testing

```powershell
.\install.ps1            # links qgis_command_line/ into %APPDATA%\QGIS\QGIS4\profiles\default\python\plugins
```

Then enable **Command Line** in *Plugins ▸ Manage and Install Plugins ▸ Installed*
(make sure "Show also experimental plugins" is on). `.\install.ps1 -Uninstall` removes the link.

## Using it

| Key | Action |
|---|---|
| just type | typing anywhere in the main window (map, layer tree, panels) moves the focus to the line, with the typed character. QGIS shortcuts win: a single-letter shortcut runs as usual. Text fields, dialogs and menus keep their keys; Space and Ctrl/Alt combinations are not text. A closed line stays closed |
| `Enter` / `Space` | run the exact alias, or the highlighted suggestion. Space is Enter, like in CAD; only in the `?` search does it type a space |
| `Enter` / `Space` on empty input | repeat the last command |
| `↑` `↓` `PgUp` `PgDn` | move through suggestions; `↑` on empty input shows recent commands |
| `Tab` | complete the highlighted suggestion's alias |
| `F2` | assign an alias to the highlighted suggestion (also on right-click) |
| `Esc` | cancel the running map tool at once (back to Pan), even with text typed or suggestions open; with no tool running: close suggestions → clear input → move the focus to the map |
| `F1` | help |
| `?text` | QGIS locator search: layers, features, bookmarks, `?go 55.7 37.6`, `?= 2*pi` … |

Meta commands: `ALIASES` (alias editor), `HELP`, `CLS`. Everything else is in
*Plugins ▸ Command Line*.

After a command the focus stays in the line, unless the command opened a window of its own.

Typing in the wrong keyboard layout is forgiven: `ИГА` is understood as `BUF`, and the history
shows `BUF`, not what was typed. Since Space runs the
command, spaces and punctuation in names are optional: `временныйслой`, `.временный слой` and
`временный слой` all find *Создать временный слой*.

When a command has several aliases, the list shows the one that best matches what you typed. A
Cyrillic query shows the Russian alias (`ВИД`), and a Latin query, or Cyrillic typed in the wrong
layout (`МШУЦ`), shows the Latin one (`VIEW`). The tooltip lists all aliases.

Title colours follow the code editor scheme. Default text means a QGIS action, method colour an
algorithm, string colour a settings page, class colour a command-line command, and number
colour a QGIS search result.

**Notifications and status.** Plain message-bar notifications ("Algorithm finished", warnings…)
go into the command-line log with a glyph (`i ✔ ⚠ ✖`) and no longer pop up over the map. Items
that carry their own widgets (progress bars, buttons) stay in the message bar. Status-bar texts
("Rendering map…", "Running algorithm…") appear at the right of the input row. Coordinates,
scale, rotation, CRS and the progress bar stay in the status bar. A spacer takes the place of the
hidden message field, so they stay on the right. The progress bar and the background task
indicator (project and layer loading) stretch over the freed space while something runs. Identical consecutive log lines
are grouped as `line  ×N`. Every interception can be switched off in Settings.

**Commands from the interface.** A command started from a menu, a toolbar or a shortcut is echoed
into the log as `» Zoom Full   ZE`, with its alias as a hint, as in CAD. A command run from the
line is logged once, not echoed again. Opening a project is reported however it was opened
(recent list, `Ctrl+O`, a dropped `.qgs`): `» Project opened: Irkutsk   D:/…/Irkutsk.qgs`.
Processing algorithms in the Vector and Raster menus are echoed as the algorithm, with its alias
(`» Buffer   BUF`), and so are commands clicked on the ribbon of QGIS Studio Themes.
Things that are not `QAction`s are not reported: double-clicking an algorithm in the Processing
toolbox, dropping a layer on the map, the Browser panel. Switch it off in Settings.

## Aliases

Stored as a plain text file in the profile: `<profile>/command_line/aliases.txt`,
in the spirit of AutoCAD's `acad.pgp`:

```
BUF     native:buffer
ZE      mActionZoomFullExtent
OPD     options:mOptionsPageDigitizing
```

Command ids:

| id | what |
|---|---|
| `mAction…` / any objectName | QGIS action from a menu, toolbar or the shortcuts manager |
| `act:<menu path>/<text>` | action without an objectName (mostly plugins) |
| `provider:algorithm` | Processing algorithm, e.g. `native:buffer`, `gdal:cliprasterbymasklayer` |
| `options:<page>` | Options dialog page (`mOptionsPageDigitizing`, `mOptionsPageCRS`, …) |
| `project:<page>` | Project properties page (`mProjOptsCRS`, …) |
| `page:<title>` | any settings page found by the QGIS search, as shown in the list (localized!) |
| `cli:<name>` | command line meta commands |

The alias editor (`ALIASES`):

- **Search** filters by alias, command id or command name, also in the wrong keyboard layout.
  `Enter` in the search field acts on the typed text as an alias: an existing alias opens its
  command cell for a change, a new one is created (`ЖЖЖ` → a row `ЖЖЖ` with the cursor in the
  command cell). A hint under the field says which it will be.
- **Commands without an alias** that match the search appear at the bottom of the table as dimmed
  rows (up to 12). Type an alias into the first column of one or several of them; filled rows
  become ordinary aliases, untouched ones are not saved.
- **Enter or Tab** after typing an alias moves to that row's command cell.
- **Sort** by command (default), so all aliases of one command (`P`, `PAN`, `ПАН`) sit together,
  Latin first, or by alias. Clicking a column header switches too. The file is always written
  sorted by command.

Edit the file, use `ALIASES`, or press `F2` on a suggestion. ~90 defaults ship with the plugin
(`qgis_command_line/default_aliases.txt`); *Reset to defaults* is in the editor.

## Design decisions

1. **Own command registry and the QGIS locator, side by side.** Commands need stable ids for
   aliases and synchronous, instant ranking, so the plugin keeps its own registry built from:
   menu bar actions (with the menu path as context), toolbar actions and drop-downs
   (including the tools of buttons that switch between tools, such as shape digitizing),
   `QgsShortcutsManager` actions, and Processing algorithms. Everything that isn't a command
   (layers, features, bookmarks, coordinates, calculator) stays with the QGIS locator, reached
   with the `?` prefix. That way the existing locator ecosystem (including plugin filters) keeps working.
2. **Settings pages come live from QGIS' own `optionpages` locator filter.** That gives every
   Options, Project and Layer Properties page, in the UI language, with no hard-coded list.
   A few stable `options:`/`project:` ids are hard-coded only so they can be alias targets.
3. **Run things exactly as QGIS does.** Actions are `trigger()`ed. Algorithms go through the
   Processing plugin's own `executeAlgorithm()`, the same path as double-clicking in the
   toolbox, so no argument handling is needed (and none was wanted).
4. **"Current command" = whatever holds the user right now.** The active map tool comes from
   `QgsMapCanvas.mapToolSet`, and modal dialogs from `QApplication.activeModalWidget()`. Processing
   dialogs are non-modal, so they never show up there, as specified. Pan counts as "idle".
   Tool changes made from toolbars are also echoed into the log, like AutoCAD does.
5. **CAD ergonomics.** Space = Enter, empty Enter repeats, Esc cancels down to Pan, the focus
   stays in the line after a command, and MRU plus frequency boost the ranking.
6. **Looks like a code editor.** Font and all colors are taken from QGIS' *Code Editor* color
   scheme (`QgsCodeEditor.color()`), so the line matches the Python console and follows the
   light/dark theme. Suggestions are drawn as aligned mono columns: `kind  alias  title  context  id`.
7. **Suggestions overlay instead of a popup window.** The list is a child of the main window
   with `NoFocus`, so it never steals keyboard focus and avoids popup/grab issues.
8. **Status bar.** The `QgsLocatorWidget` is hidden and its `Ctrl+K` shortcut is disabled while
   the plugin is active, and both are restored on unload. The widget is re-hidden if QGIS shows it
   again. You can switch this off in Settings.
   *Gotcha:* in the real app, sip cannot resolve the widget's class, so
   `findChildren(QgsLocatorWidget)` returns nothing. It shows up as a plain `QWidget` named
   `LocatorWidget`. The plugin finds it by `metaObject().className()` and uses `sip.cast` on it.
   `QgsMessageBar.widgetAdded` has the same problem: it delivers a plain `QWidget`, so the typed
   item is found by pointer in `bar.items()`.
9. **Locator safety.** `?` runs a private `QgsLocator` filled with *clones* of the app's filters.
   It never blocks on cancel, because a Python filter running in a worker thread needs the GIL,
   and it copies `QgsLocatorResult` signal arguments, which are temporaries.
10. **Type to focus.** An application-wide event filter looks at `KeyPress` only. Qt matches
    shortcuts *before* it delivers a `KeyPress`, so a QGIS shortcut on a single letter wins with
    no extra code. Text inputs are recognised with `QObject.inherits()` (C++ class names, since sip
    doesn't resolve every QGIS class). An attribute table that starts editing on any key counts as
    a text input. While Advanced Digitizing is on, the map keeps its letter keys. The earlier
    configurable focus keys (`/`, `\`, `Ctrl+K`) are gone. The locator's `Ctrl+K` stays disabled
    while its widget is hidden.
11. **Status text is transient, notifications are history.** A status message is shown in a label,
    not appended to the log. Rendering alone would otherwise flood the log. Notifications are events,
    so they go to the log.
12. **Light mode is a masked widget.** `QWidget.setMask()` with the input row plus the line
    rectangles: Qt then neither paints nor takes mouse events outside them, so the map works
    around the history without forwarding events by hand.
13. **Progress bar stretch.** QgsStatusBar adds its widgets with an alignment, and an aligned
    layout item never grows past its size hint. To stretch the progress bar, the plugin clears
    that alignment as well as raising its maximum width and stretch.

## Known limitations / ideas

- From a text field (Python console, a search box) the line can only be reached with the mouse or
  *Plugins ▸ Command Line ▸ Focus command line*.
- QGIS 4.2 ships single-letter shortcuts `S` (snapping), `T` (tracing) and `R` (stream
  digitizing). On the map they win, so commands starting with these letters must be started
  from inside the line, or the shortcuts unbound in *Settings ▸ Keyboard Shortcuts*.
- QGIS itself drops identical message-bar pushes in the same event-loop tick, so these never reach the `×N` grouping.
- If the dock is floated as its own window, the suggestion list is clipped to that window.
- Plugin actions without an objectName get path-based ids, which change if the plugin renames its menu.
- The ribbon of QGIS Studio Themes builds its tabs and drop-downs lazily. An algorithm placed there
  that is in none of QGIS's own menus is echoed only once the command list has been rebuilt after
  its button appeared (on the next use of the line).
- No argument prompts (by design). An idea for later: "transparent" commands and a per-tool prompt
  line (for example, showing the Advanced Digitizing state).

## Development

```powershell
& "C:\Program Files\QGIS 4.2.3\bin\python-qgis.bat" tests\smoke_test.py shot.png
```

This runs the plugin in an offscreen `QgsApplication` with a fake `iface`. About 120 checks cover the registry, ranking, alias ordering by script, type-to-focus
(shortcut priority, text fields, closed line), Space = Enter, the current-command badge, the status bar
takeover, message bar and status interception, interface command echo, grouping, overlay mode (mask, wheel, history auto-hide, toggle), `?` locator mode, the
alias editor, and unload.
