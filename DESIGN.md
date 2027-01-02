# Design

Rules for the app UI in `src/webapp` and the hourly and session reports.

## Surfaces

- **Build new app UI from the existing parts: `.standard-container` cards, the setting rows in `scripts/ui-builder.js`, the theme variables and `--font-ui`. Never bring in another app's look.** Use a custom layout only when asked for one, and keep the theme's colors and font in it.
  Why: new UI should feel integrated, like it belongs in the macro.
- **Show a tag or status only when it tells the user something they need to know.** Leave out a tag that would appear on every item or that covers every option, and leave out idle states such as "Stopped".
  Why: labels that carry no information make the UI cluttered.
- **Lists that users manage or reorder follow the Presets & Accounts tab: a title bar with its action on the right, a filter with a count, and bordered rows.**
  Why: similar lists should look and work the same way.
- **Build hourly and session reports around large charts and large text. Never add decorative styling, and never offer a recolor of an existing style as a new design.**
  Why: reports are functional first, and bigger charts and text are easier to read.

## Color

- **Text, icon and surface colors in the app come from the theme variables in `styles/style.css`, never a fixed hex value. Check new UI on a light custom theme.** Reports take their colors from the palette in `src/modules/reports/theme.py`. The hotbar on Boost and Hotbar Buff, and the small ones in slot settings, keep the game's own greys in every theme.
  Why: fixed light colors disappear on light themes.

## Spacing & layout

- **Before a redesign, list every page, control and stat. All of them must still be there afterwards unless the user approves removing one.**
  Why: a redesign changes how the app looks, not what users can do.
- **Tight bars, such as the run controls and the mini window, use icon-only buttons. Give each one a hover name (`title`) and an `aria-label`. The top nav's page tabs have their names under the icons, and drop them only when there is no room.**
  Why: icons save space, but pages are hard to find by icon alone.
- **Leave at least `0.75rem` between neighboring icons, and between an icon and its label.**
  Why: tight spacing looks cramped.
- **Every tab uses the same page padding and the same left and right content edges, and every tab fills the window. Never set page padding for one tab.**
  Why: content shouldn't jump when users switch tabs.

## Interaction

- **A page's main action, such as Start or Send, is a filled button in the theme color (`.purple-button`). Every other button is outlined in the theme color (`.bar-button`), and buttons that add an item have a dashed outline. Never make a button plain grey.** Small × and +/− controls stay as they are.
  Why: the main action stands out, and every button still looks like a button.
- **A setting that only matters when another one is on goes under it with `withSubSettings()` in `scripts/ui-builder.js`. It is indented, and hidden while the parent is off.** The settings search still finds it.
  Why: users see only the settings that do something, and which setting they belong to.
- **An on/off setting is a switch (`settingSwitch()`). A page's Enable Task switch sits in its header, and the page shows the task's name once.** Small checkboxes are only for tiles, chips and dialogs.
  Why: the same kind of setting should look the same on every page.
- **A list of two to five short options shows all of them as joined buttons. `settingRowHTML()` in `scripts/ui-builder.js` does this by itself. A choice that needs explaining uses cards (`settingCards()`), and a hotbar slot is picked from a small hotbar (`settingSlot()`), never from a list of numbers. Where to start in a field is picked on a pad of arrows (`settingStartLocation()`).** Longer lists stay dropdowns.
  Why: users see every option without opening a menu, and know which item is in which slot.
- **Put extra setup for an existing page behind a button that opens a `.modal-dialog`. Never rearrange the page to fit it.**
  Why: the main page stays uncluttered.
- **Users pick game items from a searchable list with real game icons (`itemIcon()` in `scripts/item-icons.js`), never by typing comma-separated names.** If an icon is missing, get it from the Bee Swarm Simulator wiki.
  Why: a list with icons is faster to scan and prevents typos.
- **Switching presets or themes never overwrites the user's edits. Only an explicit reset restores the defaults.**
  Why: users shouldn't lose their work.
