import json
import os
import requests
import time as clock
from discord_webhook import DiscordEmbed, DiscordWebhook
from modules.logging import app_log, terminal
from modules.misc.formatting import timestampedEmbedText
from modules.misc.settingsManager import getMacroVersion

# Channel of the last sent message, used for pinning
last_channel_id = None


def response_footer():
    return f"Fuzzy Macro - Version {getMacroVersion()}"

def webhook(url, title, desc, time, color, imagePath = None, ping_user_id = None, time_format=24, fields = None):
    global last_channel_id

    if not url or not url.strip():
        terminal.warn(f"Webhook URL is empty. Skipping webhook message: {title} {desc}")
        return None

    webhook = DiscordWebhook(url = url,rate_limit_retry=True,timeout=10)

    if ping_user_id:
        webhook.content = f"<@{ping_user_id}>"

    embedTitle, embedDesc = timestampedEmbedText(title, desc, time, time_format)
    embed = DiscordEmbed(title=embedTitle, description=embedDesc, color=color)
    embed.set_footer(text=response_footer())

    # Add embed fields (for hourly/session report text summaries)
    if fields:
        for f in fields:
            embed.add_embed_field(name=f["name"], value=f["value"], inline=f.get("inline", False))

    try:
        if imagePath:
            with open(imagePath, "rb") as f:
                webhook.add_file(file=f.read(), filename= "screenshot.png")
            embed.set_image(url='attachment://screenshot.png')
        webhook.add_embed(embed)
        response = webhook.execute()
        if response is not None and not response.ok:
            terminal.warn(f"Webhook error: Discord rejected the message (HTTP {response.status_code}). Check the webhook URL.")
            advice = " Check the webhook URL in Config." if response.status_code in (401, 403, 404) else ""
            app_log.tell("Discord", f"Discord refused a message (error {response.status_code}).{advice}", "orange", every=3600)
            return None
        # Store the channel ID for potential pinning
        if response and hasattr(response, 'json'):
            response_data = response.json()
            last_channel_id = response_data.get('channel_id')
        return response
    except Exception as e:
        # Connection errors embed the webhook URL (and its token) in their text.
        terminal.warn(f"Webhook error: {type(e).__name__ if isinstance(e, requests.RequestException) else e}")
        if isinstance(e, requests.RequestException):
            app_log.tell("Discord", "Could not reach Discord, so a message was not sent. The macro keeps running.", "orange", every=3600)
        return None


def sendAsBot(token, data, deadline):
    """Post a message queued for the Discord bot when the bot isn't running. Returns False if Discord's rate
    limit lasts past the deadline (monotonic time)."""
    if not token:
        return True
    embedTitle, embedDesc = timestampedEmbedText(data["title"], data["desc"], data["time"], data["time_format"])
    embed = DiscordEmbed(title=embedTitle, description=embedDesc, color=data["color"])
    embed.set_footer(text=response_footer())
    for field in data.get("fields") or []:
        embed.add_embed_field(name=field["name"], value=field["value"], inline=field.get("inline", False))
    files = {}
    if data.get("imagePath") and os.path.exists(data["imagePath"]):
        with open(data["imagePath"], "rb") as image:
            files["files[0]"] = ("screenshot.png", image.read())
        embed.set_image(url="attachment://screenshot.png")
    payload = {"embeds": [{key: value for key, value in vars(embed).items() if value}]}
    if data.get("ping_user_id"):
        payload["content"] = f"<@{data['ping_user_id']}>"
    try:
        while True:
            response = requests.post(f"https://discord.com/api/v10/channels/{data['channel_id']}/messages",
                                     headers={"Authorization": f"Bot {token}"},
                                     data={"payload_json": json.dumps(payload)}, files=files or None, timeout=20)
            if response.status_code != 429:
                break
            wait = max(float(response.headers.get("Retry-After", 1)), 0.5)
            if clock.monotonic() + wait > deadline:
                terminal.warn(f"Discord bot message error: rate limited for {wait:g} more seconds")
                return False
            clock.sleep(wait)
    except requests.RequestException as error:
        terminal.warn(f"Discord bot message error: {type(error).__name__}")
        return True
    if response.status_code in (403, 404) and data.get("fallback_webhook"):
        webhook(data["fallback_webhook"], data["title"], data["desc"], data["time"], data["color"], data.get("imagePath"),
                data.get("ping_user_id"), data["time_format"], data.get("fields"))
    elif not response.ok:
        terminal.warn(f"Discord bot message error: HTTP {response.status_code}")
    return True
