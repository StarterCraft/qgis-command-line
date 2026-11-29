# QGIS Command Line (alpha)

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
│ cmd   ZE      Zoom Full        View ▸ Zoom               mActionZoomFullExt…│  ← suggestions
│ alg           Buffer           Processing ▸ Vector geo…  native:buffer      │
├────────────────────────────────────────────────────────────────────────────┤
│ [Add Feature]  Command: ze▌                                                │
└────────────────────────────────────────────────────────────────────────────┘
```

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
| `/` on the map | focus the command line (works on the RU layout too: same physical key) |
| `Ctrl+K` | focus the command line from anywhere (taken over from the old locator; rebindable) |
| `Enter` | run the exact alias, or the highlighted suggestion |
| `Space` | run when the input is an exact alias (`ZE␣`), like in CAD |
| `Enter` / `Space` on empty input | repeat the last command |
| `↑` `↓` `PgUp` `PgDn` | move through suggestions; `↑` on empty input shows recent commands |
| `Tab` | complete the highlighted suggestion's alias |
| `F2` | assign an alias to the highlighted suggestion (also on right-click) |
| `Esc` | close suggestions → clear input → cancel the running map tool (back to Pan) |
| `F1` | help |
| `?text` | QGIS locator search: layers, features, bookmarks, `?go 55.7 37.6`, `?= 2*pi` … |

Meta commands: `ALIASES` (alias editor), `HELP`, `CLS`. Everything else is in
*Plugins ▸ Command Line*.

Typing in the wrong keyboard layout is forgiven: `ИГА` is understood as `BUF`.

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

Edit the file, use `ALIASES`, or press `F2` on a suggestion. ~90 defaults ship with the plugin
(`qgis_command_line/default_aliases.txt`); *Reset to defaults* is in the editor.

## Design decisions (alpha)

1. **Own command registry and the QGIS locator, side by side.** Commands need stable ids for
   aliases and synchronous, instant ranking, so the plugin keeps its own registry built from:
   menu bar actions (with the menu path as context), toolbar actions and drop-downs,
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
5. **CAD ergonomics.** Space = Enter for aliases, empty Enter repeats, Esc cancels down to Pan,
   focus goes back to the map after a command (so the tool gets keyboard input), and MRU plus
   frequency boost the ranking.
6. **Looks like a code editor.** Font and all colors are taken from QGIS' *Code Editor* color
   scheme (`QgsCodeEditor.color()`), so the line matches the Python console and follows the
   light/dark theme. Suggestions are drawn as aligned mono columns: `kind  alias  title  context  id`.
7. **Suggestions overlay instead of a popup window.** The list is a child of the main window
   with `NoFocus`, so it never steals keyboard focus and avoids popup/grab issues.
8. **Status bar.** The `QgsLocatorWidget` is hidden and its `Ctrl+K` shortcut is disabled while
   the plugin is active, and both are restored on unload. You can switch this off in the plugin menu.
9. **Locator safety.** `?` runs a private `QgsLocator` filled with *clones* of the app's filters.
   It never blocks on cancel, because a Python filter running in a worker thread needs the GIL,
   and it copies `QgsLocatorResult` signal arguments, which are temporaries.

## Known limitations / ideas

- `/` is caught on the map canvas only (by design); other places use `Ctrl+K`.
- If the dock is floated as its own window, the suggestion list is clipped to that window.
- Plugin actions without an objectName get path-based ids, which change if the plugin renames its menu.
- No argument prompts (by design). An idea for later: "transparent" commands and a per-tool prompt
  line (for example, showing the Advanced Digitizing state).

## Development

```powershell
& "C:\Program Files\QGIS 4.2.3\bin\python-qgis.bat" tests\smoke_test.py shot.png
```

This runs the plugin in an offscreen `QgsApplication` with a fake `iface`: 36 checks covering
registry, ranking, aliases, the `/` hook, keys, current-command badge, status bar takeover,
`?` locator mode, the alias editor, and unload.
