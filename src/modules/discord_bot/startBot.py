"""Entry point of the Discord bot process."""


def startDiscordBot(*args):
    # Imported here so a missing or damaged discord.py only stops the bot, not the whole app.
    try:
        from modules.discord_bot.discordBot import discordBot
    except ImportError as exc:
        print(f"Discord bot could not start: {exc}. Run the dependency installer again to repair it.")
        return
    discordBot(*args)
