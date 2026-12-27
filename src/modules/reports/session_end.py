"""Sends the session report when a session ends, even if the app is force-quit.

Nothing in the app can run once it is killed, so each session has a small helper process. The app holds the
other end of its input. If that closes without a goodbye, the app is gone and the helper sends the report.
"""
import os
import subprocess
import sys
import time

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
GOODBYE = b"ended"
SETTLE_SECONDS = 3  # lets the macro process save its last stats


def applySettings(logger, setdat):
    import modules.logging.log as logModule
    logger.enableWebhook = logModule.delivery_uses_webhook(setdat)
    logger.enableDiscordBot = logModule.delivery_uses_bot_messages(setdat)
    logger.webhookURL = logModule.get_default_delivery_route(setdat)
    logger.routeSettings = logModule.build_route_settings(setdat)
    logger.sendScreenshots = setdat.get("send_screenshot", True)
    logger.hourlyReportOnly = setdat.get("only_send_hourly_report", False)
    logger.discordUserID = setdat.get("discord_user_id", "")
    logger.webhookTimeFormat = setdat.get("webhook_time_format", 24)
    logger.pingSettings = {key: value for key, value in setdat.items() if str(key).startswith("ping_")}


def sendSessionReport(logger, setdat, stoppedAt, readScreen=True):
    from modules.logging import app_log, terminal
    from modules.misc.formatting import millify
    try:
        terminal.info("Generating final report...")
        from modules.reports.final import FinalReport

        finalReportObj = FinalReport()
        sessionStats = finalReportObj.generateFinalReport(setdat, stop_time=stoppedAt, readScreen=readScreen)
        try:
            from modules.reports.vicious import send_report
            send_report(logger, finalReportObj.hourlyReport, session=True)
        except Exception as exc:
            terminal.warn(f"Error sending Vic Hop session report: {exc}")

        if sessionStats and os.path.exists("finalReport.png"):
            sessionTime = sessionStats.get("total_session_time", 0)
            hours = int(sessionTime / 3600)
            minutes = int((sessionTime % 3600) / 60)
            seconds = int(sessionTime % 60)
            if hours > 0:
                timeStr = f"{hours}h {minutes}m {seconds}s"
            elif minutes > 0:
                timeStr = f"{minutes}m {seconds}s"
            else:
                timeStr = f"{seconds}s"

            totalHoney = sessionStats.get("total_honey", 0)
            avgHoneyPerHour = sessionStats.get("avg_honey_per_hour", 0)

            # Add "Estimated" label if session was less than 1 hour
            avgLabel = "Est. Avg/Hour" if sessionTime < 3600 else "Avg/Hour"
            description = f"Runtime: {timeStr}\nTotal Honey: {millify(totalHoney)}\n{avgLabel}: {millify(avgHoneyPerHour)}"

            logger.finalReport("Session Complete", description, "purple", fields=getattr(finalReportObj, "lastEmbedFields", None))
            terminal.info("Final report sent successfully")

            item_path = getattr(finalReportObj, "lastItemReportPath", None)
            if item_path and os.path.exists(item_path):
                logger.itemReport(
                    "Item Monitor",
                    "",
                    "purple",
                    fields=getattr(finalReportObj, "lastItemEmbedFields", None),
                    imagePath=item_path,
                )
                terminal.info("Item monitor report sent successfully")
        else:
            terminal.warn("Failed to generate final report - no data available")
            app_log.tell("Session report", "There was not enough data to make one.", "orange")

    except Exception:
        terminal.exception("Could not create the final report")
        app_log.tell("Session report", f"It could not be made. The reason is in {app_log.detailsPlace()}.", "red")


def sendBotMessages(logger, setdat, messages, timeout):
    """Send what was queued for the Discord bot when the bot isn't running. Returns whether none ran out of time."""
    deadline = time.monotonic() + timeout
    finished = True
    from modules.logging.webhook import sendAsBot
    while not messages.empty():
        data = messages.get()
        try:
            finished = sendAsBot(str(setdat.get("discord_bot_token") or "").strip(), data, deadline) and finished
        finally:
            logger._cleanup_temp_image(data.get("_temporaryImage"))
    return finished


class SessionWatch:
    """The helper for one session. end() sends it away; without that, it sends the report when the app is gone."""

    def __init__(self):
        self.active = False  # a session is open and its report isn't made yet
        self._goodbye = None

    @property
    def reportQueued(self):
        """Stop has made the report, but it may not have gone out yet."""
        return self._goodbye is not None and not self.active

    def begin(self):
        self.end()
        self.active = True
        # The first process starts the helper and exits, so closing the app's process tree doesn't include it.
        # The hidden console keeps it open when the app's own console window is closed.
        starter = subprocess.Popen(
            [sys.executable, "-m", __name__, "start"], cwd=SRC, stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self._starter, self._goodbye = starter, starter.stdin

    def end(self):
        self.active = False
        if self._goodbye is None:
            return
        try:
            self._goodbye.write(GOODBYE)
            self._goodbye.close()
            self._starter.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass  # the helper is already gone
        self._goodbye = None


def _sendAfterAppClosed():
    closedAt = time.time()
    time.sleep(SETTLE_SECONDS)
    import queue
    import modules.logging.log as logModule
    import modules.misc.settingsManager as settingsManager
    setdat = settingsManager.loadAllSettings()
    botMessages = queue.Queue()  # the bot went with the app
    logger = logModule.log(queue.Queue(), False, None, False, discordMessageQueue=botMessages)
    applySettings(logger, setdat)
    # Reading the screen would bring Roblox to the front and make it fullscreen, which nobody asked for by now.
    sendSessionReport(logger, setdat, closedAt, readScreen=False)
    logModule.finishMessages(600)
    sendBotMessages(logger, setdat, botMessages, 600)  # Discord can ask for waits of over a minute


if __name__ == "__main__":
    if sys.argv[1:] == ["start"]:
        subprocess.Popen([sys.executable, "-m", "modules.reports.session_end"], cwd=SRC, stdin=sys.stdin,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    elif sys.stdin.buffer.read() != GOODBYE:
        _sendAfterAppClosed()
