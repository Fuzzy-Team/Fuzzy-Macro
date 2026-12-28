"""Entry point of the Discord bot process."""

from modules.logging import app_log, terminal, terminal_log


def startDiscordBot(*args, logQueue=None):
    app_log.setQueue(logQueue)
    terminal.setSource("discord")
    terminal_log.join()
    # Imported here so a missing or damaged discord.py only stops the bot, not the whole app.
    try:
        from modules.discord_bot.discordBot import discordBot
    except ImportError as exc:
        terminal.error(f"Discord bot could not start: {exc}. Run the dependency installer again to repair it.")
        app_log.tell("Discord bot", "It could not start because part of it is missing. Run the dependency installer again.", "red", every=3600)
        return
    discordBot(*args)
