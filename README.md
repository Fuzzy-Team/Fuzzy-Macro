<div align="center">

<!-- logo banner -->
<picture>
  <source width="200" height="200" media="(prefers-color-scheme: dark)"
          srcset="https://raw.githubusercontent.com/Fuzzy-Team/Fuzzy-Macro/refs/heads/main/.github/fuzzy.png">
  <source width="200" height="200" media="(prefers-color-scheme: light)"
          srcset="https://raw.githubusercontent.com/Fuzzy-Team/Fuzzy-Macro/refs/heads/main/.github/fuzzy-light.png">
  <img width="200" height="200" alt="Fuzzy Macro logo"
       src="https://raw.githubusercontent.com/Fuzzy-Team/Fuzzy-Macro/refs/heads/main/.github/fuzzy.png">
</picture>

<!-- shields and contents -->
![Discord](https://img.shields.io/discord/1462647649021853912?label=Discord&color=7289da&logo=discord&logoColor=white&link=https://discord.gg/rGRVG8Rpsb)
![Repo Stars](https://img.shields.io/github/stars/Fuzzy-Team/Fuzzy-Macro?style=flat&label=Stars&color=fff240&logo=github&logocolor=white&link=https://github.com/Fuzzy-Team/Fuzzy-Macro/stargazers)
![Version](https://img.shields.io/github/v/release/Fuzzy-Team/Fuzzy-Macro)
<br>
Roblox Bee Swarm Simulator macro for macOS 10.12+ (macOS 13+ on Apple Silicon), Windows 10+ & Linux (through Sober). Free, open source, and actively maintained!<br>
<br>
[Discord](https://discord.gg/rGRVG8Rpsb) - [Existance vs. Fuzzy Macro Comparison](https://www.fuzzymacro.com/docs/about/fuzzy-vs-existance) - [Docs](https://www.fuzzymacro.com/docs) - [Our Website](https://fuzzymacro.com)
</div>

## Getting Started

Follow our [installation guide](https://www.fuzzymacro.com/docs/getting-started/how-to-install) to get started, if you have any questions or need help feel free to [join our discord](https://discord.gg/rGRVG8Rpsb).

### Linux

Roblox runs on Linux through [Sober](https://sober.vinegarhq.org), so install that first and sign in. Then open a terminal in the macro's folder:

```sh
./install_dependencies.sh
./run_macro.sh
```

The installer supports Fedora, Debian, Ubuntu, Arch and openSUSE. It asks for your password to add a rule that lets your account press keys and read the keyboard for hotkeys. Every program you run gets that access too. To take it back, delete `/etc/udev/rules.d/70-fuzzy-macro.rules` and `/etc/modules-load.d/fuzzy-macro.conf`, then restart.

- Use one monitor and play in fullscreen (F11 in Sober).
- On Wayland, your desktop asks which screen to share the first time the macro opens. Choose the one Roblox is on.

## Contributing

[Set up local checks](CONTRIBUTING.md) or [trace how the macro runs a task](ARCHITECTURE.md).

## Features

### Field Management & Gathering
- Automated field gathering with customizable patterns
- Multiple pattern support (E_lol, Cornerxe_lol, Diamond, Skillet, Kettle, etc.)
- Field drift compensation and Haste compensation
- Shift lock support
- Customizable gather duration and backpack percentage

### Planter System
- **Manual Planters**: Up to 5 cycles with 3 planters each
- **Auto Planters**: Smart planter placement based on nectar priorities
- Harvest timing based on planter type or custom intervals
- Field and nectar-specific planter ranking
- Auto gather in planter fields (Both Auto and Manual Planters Mode)

### Mob & Boss Combat
- **Regular Mobs**: Ladybugs, Rhino Beetles, Scorpions, Mantises, Spiders, Werewolf
- **Boss Mobs**:  Stump Snail, Coconut Crab, King Beetle, and Tunnel Bear
- **Stinger Hunt**: Automated Vicious Bee hunting during night
- Respawn time tracking with bonuses (Gifted Vicious, Stick Bug Amulet, Icicles Beequip)
- Automatic looting patterns
- Mob detection across multiple fields

### Collectibles & Dispensers
- Wealth Clock
- Blueberry & Strawberry Dispensers
- Coconut Dispenser
- Royal Jelly Dispenser (Free)
- Treat Dispenser
- Ant Pass Dispenser (Free)
- Glue Dispenser
- Honey Storm summoning
- Beesmas items (Stockings, Feast, Samovar, Snow Machine, Lid Art, Candles, Wreath)

### Quest System
- **Supported NPCs**: Polar Bear, Honey Bee, Bucko Bee, Riley Bee, Brown Bear, Black Bear (More to come)
- Automatic quest detection and completion
- Separate gather settings for each pollen, goo, petal, or token objective, shared across all quest givers
- Auto enables goo for goo objectives and BloomsAI for petal objectives; per-objective choices override those defaults
- Choose a field, pattern, and any gather setting per objective without changing the Gather tab; required quest fields stay fixed
- Choose quest-giver priority or share field work across quests to reduce repeat visits
- Keep the quest menu open and check completion at a chosen interval or after each pattern iteration
- Unreadable progress stays unfinished, and time or backpack limits still end a gather session
- Gumdrop support for goo gathering
- Smart field selection for quest requirements
- Quest feed bee automation

### Boost & Buff Management
- Field Dice support (Field Dice, Smooth Dice, Loaded Dice)
- Glitter automation with rebuff timing
- Mondo Buff collection with configurable wait time
- Blue/Red/Mountain Field Boosters

### Additional Features
- **Sticker Printer**: Automated sticker printing with egg selection
- **Blender**: Item crafting automation (extracts, wax, items)
- **Ant Challenge**: Automated ant challenge completion
- **Memory Match**: Support for all memory match variants
- **Cannon**: Automated cannon usage from hive (Canon access required to use Macro)

### Utility Features
- Private server support
- Automatic rejoin with configurable intervals
- Discord webhook integration
- Discord bot for remote control
- Web-based GUI for configuration
- Profile system for multiple configurations
- Task priority system with drag-and-drop ordering
- Pause/Resume functionality
- Hourly reports with statistics
- Death detection and recovery
- Screen resolution detection (See [Display Settings](https://www.fuzzymacro.com/docs/setup/display-settings))

## Credits
### Macro Inspiration:
- <a href="https://github.com/existancepy/bss-macro-py" target="_blank">Existance Macro</a>
- Developers: [Logan](https://github.com/LaganYT)
  - Based off code written by: [Existance](https://github.com/existancepy/)
- Pattern Makers: Existance, NatroTeam, tvojamamkajenic, sev, dully176, chillketchup, Electro

## Preview
<img width="1312" height="1022" alt="image" src="https://github.com/user-attachments/assets/1cfc3c25-f51e-4ec9-9470-35636af1583e" />


## Notes

- Fuzzy Macro is built on top of Existance Macro (macOS), meaning you can easily transitition to Fuzzy Macro. The settings and config works the same, think of Fuzzy Macro as a continuation project of Existance Macro.
