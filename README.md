<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: light)" srcset=".github/fuzzy-light.png">
    <img src=".github/fuzzy.png" width="220" alt="Fuzzy Macro">
  </picture>
</h1>

<p align="center">
  <b>Keeps your hive busy while you're away.</b><br>
  A free, open source Bee Swarm Simulator macro for macOS and Windows.
</p>

<p align="center">
  <a href="https://github.com/Fuzzy-Team/Fuzzy-Macro/releases/latest"><img src="https://img.shields.io/github/v/release/Fuzzy-Team/Fuzzy-Macro?label=release&color=b08060" alt="Latest release"></a>
  <a href="https://discord.gg/rGRVG8Rpsb"><img src="https://img.shields.io/badge/discord-join-5865F2?logo=discord&logoColor=white" alt="Discord"></a>
  <a href="https://github.com/Fuzzy-Team/Fuzzy-Macro"><img src="https://img.shields.io/github/stars/Fuzzy-Team/Fuzzy-Macro?style=flat&label=stars&color=f2c94c" alt="GitHub stars"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-BSD--3--Clause-555" alt="BSD 3-Clause license"></a>
</p>

<p align="center">
  <a href="https://www.fuzzymacro.com/download"><b>Download</b></a> ·
  <a href="https://www.fuzzymacro.com/docs">Docs</a> ·
  <a href="https://demo.fuzzymacro.com/">Try the demo</a> ·
  <a href="https://discord.gg/rGRVG8Rpsb">Discord</a> ·
  <a href="https://fuzzymacro.com">Website</a>
</p>

<p align="center">
  <img src=".github/readme/home.webp" width="820" alt="The Home tab, with the task list, live logs and three planter timers">
</p>

Fuzzy Macro gathers pollen, does quests, grows planters, fights mobs and collects dispensers in the order you choose. It picks up where [Existance Macro](https://github.com/existancepy/bss-macro-py) left off, adding Windows support, AI gathering and [a lot more](https://www.fuzzymacro.com/docs/about/fuzzy-vs-existance).

## Highlights

- **AI Gathering.** Chases the tokens you rank instead of walking a fixed shape, with separate rankings for red, blue and white hives.
- **Planters that plan ahead.** Auto mode places planters by nectar priority and forecasts each nectar after the coming harvests.
- **Eleven quest givers.** Reads your quest log, then gathers, fights or feeds bees to finish the objectives it supports.
- **Your order, your rules.** Drag tasks into place, then limit most of them by time of day, cooldown or runs per hour.
- **Alt accounts that follow your main.** Up to three alts can move to your boosted field.
- **Check in from Discord.** Get hourly reports, watch a live stream and control the macro with bot commands.

## Install

| Computer | Supported versions |
| --- | --- |
| **Windows** | Windows 10 or newer |
| **Mac with Apple silicon** | macOS 13 or newer |
| **Mac with Intel** | macOS 10.12 or newer |

1. Download the [Fuzzy Macro Launcher](https://github.com/Fuzzy-Team/Fuzzy-Macro-Launcher/releases/latest). Get the `.dmg` on macOS or `Windows-Setup.exe` on Windows.
2. Open it, press **New Instance**, choose a version and press **Create**.
3. Press **Launch** when the install finishes.

The [installation guide](https://www.fuzzymacro.com/docs/getting-started/how-to-install) covers permissions and the warnings macOS and Windows show the first time. Before your first run, set up your [display](https://www.fuzzymacro.com/docs/setup/display-settings) and check the [important settings](https://www.fuzzymacro.com/docs/first-run/important-settings).

> [!TIP]
> Already use another macro? You can [move over from Existance Macro](https://www.fuzzymacro.com/docs/getting-started/migrating-from-existance-macro) or [import your Natro Macro settings](https://www.fuzzymacro.com/docs/using-the-macro/importing-a-profile).

<details>
<summary><b>Install without the launcher</b></summary>
<br>

Use the [command-line installer](https://www.fuzzymacro.com/docs/getting-started/command-line-installer), or download the source from the [latest release](https://github.com/Fuzzy-Team/Fuzzy-Macro/releases/latest) and run these two files in order:

| System | Install once | Start the macro |
| --- | --- | --- |
| **Windows** | `install_dependencies.bat` | `run_macro.bat` |
| **macOS** | `install_dependencies.command` | `run_macro.command` |

</details>

## Start at login and restart after a crash (macOS only)

The Discord bot only runs while the app is running, so after a restart or a crash nothing can start the macro from your phone. `install_keepalive.command` adds a launch agent, macOS's own scheduler entry for your user, that starts the macro when you log in and starts it again within a minute after it crashes. A normal close, such as Discord's `/close`, is not undone; the macro then starts again at your next login.

1. Install the macro first, then double-click `install_keepalive.command`. The app starts right away, and a macro that is already open is closed first, as when you start the macro by hand. It opens stopped, so press Start or use `/start`.
2. The Mac must stay on and awake: it keeps itself awake while the macro runs, and Discord's `/standby` keeps it awake while the macro is stopped.
3. Output from these starts is saved to `~/Library/Logs/FuzzyMacro/keepalive.log`. macOS may ask again for Accessibility and Screen Recording permission the first time the macro starts this way.

This also works for a macro installed with the Fuzzy Macro Launcher: drag the Launcher's folder for that macro onto `install_keepalive.command`, or pass that folder to the script in Terminal. It is the folder that holds `run_macro.command`.

If you move the macro's folder, run `install_keepalive.command` again so the launch agent points at the new place. Starting the app by hand stops the copy the launch agent started, so the restart-after-crash protection is off until you log in again or run `install_keepalive.command` again.

To remove it, open Terminal, drag `install_keepalive.command` into the window, type ` --uninstall` and press Return. Windows has no equivalent yet.

## What it can do

| Area | What you get |
| --- | --- |
| **[Gather](https://www.fuzzymacro.com/docs/using-the-macro/gathering-and-converting)** | AI Gathering, BloomsAI for petals, and dozens of movement patterns. Each visit has its own time and backpack limits. You can import Python and AutoHotkey patterns. |
| **[Quests](https://www.fuzzymacro.com/docs/using-the-macro/quests)** | Polar, Brown, Black, Panda, Science, Mother and Spirit Bear, Honey, Bucko and Riley Bee, and Onett. Can share field work across quests to save trips. |
| **[Planters](https://www.fuzzymacro.com/docs/using-the-macro/planters)** | Auto mode by nectar, or manual mode with up to 5 cycles of 3 planters. Slot rules, harvest schedules and bonus drop ranking. |
| **[Mobs and bosses](https://www.fuzzymacro.com/docs/using-the-macro/mobs-and-bosses)** | Ladybugs, Rhino Beetles, Mantises, Scorpions, Spider, Werewolf, Stump Snail, Coconut Crab, King Beetle, Tunnel Bear, Mondo Chick and Vicious Bee. |
| **[Collect](https://www.fuzzymacro.com/docs/using-the-macro/collect)** | Wealth Clock, dispensers, Honey Storm, Memory Match, Wind Shrine, Ant Challenge, Sticker Printer, sprouts, badges and Beesmas activities. |
| **[Craft](https://www.fuzzymacro.com/docs/using-the-macro/blender-craft-queue)** | A blender queue with up to 20 items. |
| **[Boost](https://www.fuzzymacro.com/docs/using-the-macro/boosts-and-hotbar)** | Field boosters, dice, Glitter, Sticker Stack, and hotbar slots that wait for a buff or a moment you choose. |
| **[Alt accounts](https://www.fuzzymacro.com/docs/using-the-macro/multiple-accounts)** | Sends alts to a field over Discord and can start their patterns together. |
| **[Reports](https://www.fuzzymacro.com/docs/guides/reading-hourly-reports)** | Hourly and session reports, plus an interactive page with statistics and CSV or JSON export. |
| **[Discord](https://www.fuzzymacro.com/docs/discord-setup/discord-bot-setup)** | Bot commands, webhooks, screenshots and a live stream. |
| **[Tools](https://www.fuzzymacro.com/docs/tools/standalone-tools)** | Server Hop, Alarms, Auto Clicker, Hotbar Buff, Auto Gifted Basic Bee, SSA Roller, and bond and ticket calculators. |

It also rejoins after a disconnect, supports private servers, and saves separate profiles for different setups. Pick from 13 themes, including one you color yourself.

<table>
  <tr>
    <td width="50%"><img src=".github/readme/gather.webp" alt="The Gather tab, with field and pattern settings for Pine Tree"></td>
    <td width="50%"><img src=".github/readme/planters.webp" alt="The Planters tab in Auto mode, with harvest and loot settings"></td>
  </tr>
  <tr>
    <td align="center">Gather settings for each visit</td>
    <td align="center">Auto planters</td>
  </tr>
</table>

## Get help

Start with the [troubleshooting guides](https://www.fuzzymacro.com/docs/troubleshooting/getting-support). If you're still stuck, ask in [Discord](https://discord.gg/rGRVG8Rpsb) or [open an issue](https://github.com/Fuzzy-Team/Fuzzy-Macro/issues/new/choose).

## Privacy

Fuzzy Macro has no ads, analytics or tracking. Your settings, logs and reports stay on your computer unless you set up Discord, a live stream or Fuzzy Remote. It contacts GitHub for updates, AI models and whether Beesmas is running, and Roblox to rejoin and find servers. The [privacy policy](https://www.fuzzymacro.com/privacy) lists everything it sends and where.

## Contribute

Bug reports, patterns and pull requests are welcome.

- [CONTRIBUTING.md](CONTRIBUTING.md) sets up the local checks, which run without launching the macro.
- [ARCHITECTURE.md](ARCHITECTURE.md) follows a setting from the interface to the task it changes.
- The [pattern guide](https://www.fuzzymacro.com/docs/dev-docs/pattern-creation-guide) shows how to write your own gather pattern.

## Credits

Fuzzy Macro is developed by [Logan](https://github.com/LaganYT) and [contributors](https://github.com/Fuzzy-Team/Fuzzy-Macro/graphs/contributors). It is built on [Existance Macro](https://github.com/existancepy/bss-macro-py) by [Existance](https://github.com/existancepy).

Patterns by Existance, NatroTeam, tvojamamkajenic, sev, dully176, chillketchup and Electro.

## License

[BSD 3-Clause](LICENSE). Portions from Existance Macro are under the BSD 4-Clause license.
