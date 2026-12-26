"""Entry point of the Discord bot process."""

from modules.logging import terminal


def startDiscordBot(*args):
    terminal.setSource("discord")
    # Imported here so a missing or damaged discord.py only stops the bot, not the whole app.
    try:
        from modules.discord_bot.discordBot import discordBot
    except ImportError as exc:
        terminal.error(f"Discord bot could not start: {exc}. Run the dependency installer again to repair it.")
        return
    discordBot(*args)
