from modules.screen import virtual_display
import os
import re
import random
import sys
import threading
import unicodedata
import requests
from datetime import datetime, timezone
from types import SimpleNamespace
import modules.controls.mouse as mouse
import modules.misc.appManager as appManager
import modules.misc.settingsManager as settingsManager
import modules.screen.ocr as ocr
from modules.misc.docs import guide
from modules.misc.roblox_log import JoinLog
from modules.controls.keyboard import keyboard
from modules.controls.sleep import InterruptRequested, heartbeat, is_stopped, paused_seconds, pause_aware_time as time, wait_while_paused
from modules.hive_acquisition import acquire_hive
from modules.logging.log import finishMessages
from modules import server_list
from modules.logging import terminal
from modules.macro.game_data import (
    LOADING_SCREEN_COLOR,
    LOADING_SCREEN_PERCENT,
    LOADING_SCREEN_TOLERANCE,
    MAIN_GAME_PLACE_ID,
)
from modules.screen.color_check import percent_pixels_similar_to_color
from modules.screen.imageSearch import locateImageOnScreen
from modules.screen.screenshot import mssScreenshot

HIVE_CLAIM_MISS_LIMIT = 5
HIVE_CLAIM_BACKOFF_SECS = 300

INTERNET_CHECK_URLS = ("https://games.roblox.com/", "https://www.roblox.com/")
OFFLINE_CHECK_SECS = 10
SIGN_IN_SECS = 10 * 60 #how long one try waits for the user to sign in
OFFLINE_JOIN_SECS = 300 #try a join this often even so, in case only the check is blocked
CHECK_DEADLINE_SECS = 15 #a DNS lookup has no timeout of its own
_check = None #(thread, result) of the latest connection check


def robloxReachable():
    """False only when no connection to any Roblox address can be made. The requests carry no cookies or user data."""
    for url in INTERNET_CHECK_URLS:
        try:
            requests.head(url, timeout=5, allow_redirects=False, auth=lambda request: request) # no netrc login
        except requests.exceptions.SSLError:
            return True # something answered, such as a filter whose certificate only Roblox trusts
        except (requests.ConnectionError, requests.Timeout):
            continue
        except Exception:
            return True # a broken check must not hold up a rejoin
        return True
    return False


def _checkRoblox():
    """robloxReachable with a deadline, without holding up Stop. No answer in time counts as unreachable.
    A check that is still waiting is picked up again, so hung lookups don't pile up."""
    global _check
    if _check is None or not _check[0].is_alive():
        result = []
        thread = threading.Thread(target=lambda: result.append(robloxReachable()), daemon=True)
        thread.start()
        _check = (thread, result)
    thread, result = _check
    for _ in range(int(CHECK_DEADLINE_SECS * 10)):
        if not thread.is_alive() or is_stopped():
            break
        thread.join(0.1)
    return result[0] if result else False


def waitOutOffline(macro):
    """Call after a failure. False when Roblox can be reached and no outage was going on, so the failure counts.

    Otherwise waits until Roblox can be reached, or until it is time to try anyway, and returns True.
    Without a run state (/finditem) nothing can stop a wait, so nothing waits.
    """
    if macro.run is None:
        return False
    if is_stopped():
        return True
    reachable = _checkRoblox()
    if is_stopped():
        return True
    if reachable and not macro.offline:
        return False
    if not reachable:
        if not macro.offline:
            macro.offline = True
            macro.logger.webhook("", "Can't reach Roblox. Waiting for the internet to come back before rejoining.", "orange")
        nextJoin = time.time() + OFFLINE_JOIN_SECS
        pausedBefore = paused_seconds()
        while not reachable:
            time.sleep(OFFLINE_CHECK_SECS)
            if is_stopped() or time.time() - (paused_seconds() - pausedBefore) >= nextJoin:
                return True
            reachable = _checkRoblox()
    backOnline(macro)
    return True


def backOnline(macro):
    """End an outage: the check, a join or a server list got through."""
    if macro.offline:
        macro.offline = False
        macro.logger.webhook("", "Roblox can be reached again. Rejoining.", "dark brown")


def joinTargets(macro, attempts, returnOnSaving=False, extendOnSaving=False):
    """The rejoin's tries as (index, target, again). The caller sets macro.joinFailed for a try that didn't get into the game.

    A try that failed while offline is handed out again with again=True, so it isn't counted. The players open
    when a try failed are left in macro.stuckPlayers, to be closed before the next join link is opened, in this
    rejoin or a later one. Server Hop and the Mondo hop decide for themselves whether to retry a saving kick.
    """
    for i, target in enumerate(attempts):
        again = False
        while True:
            macro.joinFailed = False
            macro.joinFailedSaving = False # each try says for itself whether it was kicked for saving
            yield i, target, again
            if not macro.joinFailed or is_stopped():
                break
            if macro.skipServer is not None:
                macro.skipServer.value = 0 # no join is in progress, so /skipserver is refused rather than lost
            macro.stuckPlayers = appManager.robloxPlayers()
            if macro.joinFailedSaving and returnOnSaving:
                return
            # Use the configured backups and public fallback first. A save can outlast that
            # whole list, so only the last public try needs extending, one kick at a time.
            again = waitOutOffline(macro) or (macro.joinFailedSaving and extendOnSaving and i == len(attempts) - 1)
            if not again:
                break


def _closeStuckRoblox(macro):
    """Close a Roblox left by a failed try, since one stuck on an error box takes every later join."""
    players, macro.stuckPlayers = macro.stuckPlayers, set()
    if not players:
        return
    appManager.quitRobloxPlayers(players, wait_while_paused, is_stopped)
    if virtual_display.active() and not is_stopped():
        #the app may be checking an error from the closing window; a new Roblox during that check stops the macro
        time.sleep(2)
        if is_stopped():
            return
        try:
            virtual_display.prepare_window() # a new command also clears that error
        except virtual_display.DisplayError:
            pass # the join reports it


def _joinScreenshot(macro):
    """Rejoins report problems while the user can be in another app, so only Roblox is ever attached."""
    if macro.signInPending.value:
        return None # the user can switch apps before the picture is taken
    if virtual_display.active():
        return "screen"
    if sys.platform == "darwin":
        # Unlike the idle keepalive, a picture needs a positive focus result.
        focused = appManager.isRobloxPlayerFocused(False)
    else:
        focused = appManager.isRobloxPlayerFocused()
    return "screen" if focused else None


def _askToSignIn(macro):
    screenshot = _joinScreenshot(macro)
    macro.signInPending.value = 1
    macro.joinFailed = False # the user needs this client to sign in
    macro.logger.webhook("", "Not logged into the Roblox app. Please sign in to continue rejoining via deeplink.",
                         "red", screenshot, ping_category="ping_disconnects")


def _bringRobloxForward():
    """Whether Roblox really is in front. openApp also succeeds on macOS before it is, or when macOS refuses."""
    if not appManager.openApp("Roblox"):
        return False
    for _ in range(12):
        if is_stopped():
            return False
        if appManager.isRobloxPlayerFocused():
            return True
        time.sleep(0.25)
    return False


def _readJoinScreen(read, *args):
    """What read finds, or None when the screen can't be read, which is neither a match nor a miss."""
    try:
        return read(*args)
    except InterruptRequested:
        raise
    except virtual_display.DisplayError as error:
        if not virtual_display.active() or isinstance(error, virtual_display.DisplayWaitStopped):
            raise
        # The window goes away for a moment while Roblox recreates it. This raises any other display error.
        _noWindowWhileJoining()
        return None
    except Exception:
        return None


def _imageShowing(*args):
    return bool(locateImageOnScreen(*args, prescreen=True))


def _signUpShowing(macro, image):
    w = macro.robloxWindow
    return _imageShowing(image, w.mx + w.mw / 4, w.my + w.mh / 3, w.mw / 2, w.mh * 2 / 3, 0.7)


def _sprinklerShowing(macro, image):
    w = macro.robloxWindow
    return _imageShowing(image, w.mx, w.my + w.mh * 3 / 4, w.mw, w.mh / 4, 0.75)


def _disconnectShowing(macro, image):
    w = macro.robloxWindow
    # Roblox centres the box and its title is at the top. Searching the whole of a retina window takes over two seconds.
    return _imageShowing(image, w.mx + w.mw / 4, w.my + w.mh / 8, w.mw / 2, w.mh / 2, 0.75)


def _signedIn(macro, signUpImage, sprinklerImage):
    """The sign-up page also goes away for the password and the code, so look for what comes after those."""
    return not _signUpShowing(macro, signUpImage) and bool(
        macro._loadingScreenShowing() or _sprinklerShowing(macro, sprinklerImage) or macro._robloxHomeShowing())


def _noWindowWhileJoining():
    """True while Fuzzy Display has no Roblox window for a join. A Roblox that closed mid-join fails that
    attempt, which reopens it, even if the helper kept an error from reading the closing window."""
    if not virtual_display.active():
        return False
    try:
        return not virtual_display.state().get("window_ready")
    except virtual_display.DisplayError:
        if not virtual_display.roblox_closed():
            raise
        return True


def _readingFold(text):
    # OCR splits words across boxes and confuses rn/m, i/l/1 and o/0. Preserve
    # the punctuation that identifies a chat line (Name: or [Name]).
    text = unicodedata.normalize("NFKD", text.lower())
    text = re.sub(r"[^a-z0-9:\[]", "", text)
    return text.replace("rn", "m").replace("1", "l").replace("0", "o").replace("i", "l")


def _savingKick(text):
    # Vision can return the code between message rows and the marker after them.
    # Bound the message by the kick and Leave, not by the order of those rows.
    reading = _readingFold(text).rsplit(_readingFold("disconnected"), 1)[-1]
    reading = reading.partition("leave")[0].rstrip("[")
    # The full stop after one of the dialog's own sentences can be read as a colon. That isn't a speaker.
    reading = re.sub(r"(orl[ts]{1,2}moderato[a-z]{0,2}|prevlousserver|fewmlnutes):", r"\1", reading)
    saving = _readingFold("still saving")
    # A quoted label can hide the speaker if we discard the header first.
    if saving not in reading or "ban" in reading or "removed" in reading or "[" in reading:
        return False
    prefix, kick, reading = reading.rpartition(_readingFold("you have been kick"))
    header, moderators, body = reading.partition("moderators")
    if ":" in prefix or (moderators and ":" in header):
        return False
    if moderators and saving not in header:
        reading = body
    marker = _readingFold("moderation message")
    before, found, after = reading.partition(marker)
    if before.endswith(":") or (found and ":" in before and (kick or saving not in before)):
        return False
    # A damaged label still owns its colon, unlike a player name.
    label, colon, body = reading.partition(":")
    partial = label.startswith(_readingFold("moderation")) or label.endswith("message")
    if colon and partial and abs(len(label) - len(marker)) <= 1:
        message = body
    else:
        message = after.lstrip(":") or before
    if ":" in message or saving not in message or _readingFold("previously") in message:
        return False

    # A damaged kick or moderation row can run into the sentence. Only the
    # distinctive file wording can stand on its own behind an unknown prefix.
    previous = _readingFold("previous")
    starts = (saving, previous, _readingFold("this file"), _readingFold("moderation"))
    if not found and not message.startswith(starts) and _readingFold("this file is still saving on") not in message:
        return False
    # At small sizes the end of the first row (including 'previous') can disappear.
    return previous in message or (_readingFold("file is still saving on") in message and _readingFold("rejoin in") in message)


# What the text reader makes of "Your position in line: 4", which Roblox writes at the bottom of its
# loading screen while a full private server queues the player. One of the three words may be misread;
# with two, ordinary loading text would get through.
_QUEUE_TEXT = re.compile(
    r"\bposition in line"
    r"|\b[a-z0-9]{6,9} in line"
    r"|\bposition [a-z0-9]{1,4} line"
    r"|\bposition in [a-z0-9]{2,6}"
)
_QUEUE_POSITION = re.compile(r"[:;. ]*\s*([0-9]{1,4})")
# Roblox's loading screen shows the game's card while it loads, full or not. The colour check in
# _loadingScreenShowing knows an older, plain blue loading screen and misses this one.
LOADING_CARD_TEXT = "bee swarm simulator"


class RejoinMixin:
    signInPending = SimpleNamespace(value=0) #the app shares its own, so that a resume leaves the user to sign in
    offline = False #an outage is being waited out
    _loadingCard = False #the last read of the middle of the window showed the game's loading card
    stuckPlayers = frozenset() #Roblox players open at a failed join, until the next link closes them
    _loadWatchFinished = threading.Event() #replaced by each join attempt, and set by every exit from a rejoin

    def _loadingScreenShowing(self):
        w = self.robloxWindow
        percent = percent_pixels_similar_to_color(
            w.mx, w.my, w.mw, w.mh, LOADING_SCREEN_COLOR,
            tolerance=LOADING_SCREEN_TOLERANCE, return_none_on_error=True,
        )
        return None if percent is None else percent >= LOADING_SCREEN_PERCENT

    def _robloxHomeShowing(self):
        """True when the Roblox app is on its home screen instead of a game.

        A failed deeplink join shows the loading splash and then drops to the
        home screen, which looks like a finished load. The home menu sits in
        the top-left: its house icon, or its Home / Charts / Me / Chat labels.
        """
        w = self.robloxWindow
        region = (w.mx, w.my, w.mw / 2, w.mh / 2.5)
        if locateImageOnScreen(self.adjustImage("./images/menu", "robloxhome"), *region, 0.8):
            return True
        text = "\n".join(x[1][0].lower() for x in ocr.ocrRead(mssScreenshot(*region)))
        # whole words: an error box's "internet connection", often cut off, and "Connecting" are not the home menu
        return bool(re.search(r"\b(connect(ions)?|charts)\b", text))

    def _watchLoadingScreen(self, loaded, stop_event, joinLog):
        """Set `loaded` once the loading screen has been up and is gone, and keep joinLog up to date."""
        seen = False
        goneChecks = 0
        while not stop_event.wait(0.5):
            joinLog.read()
            # Fuzzy Display captures its own screen, so Roblox need not be the
            # frontmost app there; the join loop skips the focus check for the
            # same reason.
            if not virtual_display.active() and not appManager.isAppFocused("Roblox"):
                goneChecks = 0
                continue
            showing = self._loadingScreenShowing()
            if showing:
                seen = True
                goneChecks = 0
            elif showing is None:
                goneChecks = 0
            elif seen:
                goneChecks += 1
                if goneChecks >= 2:
                    loaded.set()
                    return

    def _parseRejoinAtTime(self):
        value = str(self.setdat.get("rejoin_at_time", "00:00")).strip()
        match = re.fullmatch(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", value)
        if not match:
            return None

        hour = int(match.group(1))
        minute = int(match.group(2))
        second = int(match.group(3) or 0)
        if hour > 23 or minute > 59 or second > 59:
            return None

        return hour, minute, second

    def hasScheduledRejoinArrived(self):
        scheduleType = str(self.setdat.get("rejoin_schedule_type", "hours")).strip().lower()
        if scheduleType == "daily":
            rejoinTime = self._parseRejoinAtTime()
            if rejoinTime is None:
                terminal.warn(f"Invalid rejoin_at_time setting: {self.setdat.get('rejoin_at_time')}")
                return False

            timeZone = str(self.setdat.get("rejoin_timezone", "local")).strip().lower()
            now = datetime.now(timezone.utc)
            nowStamp = now.timestamp()
            localTime = timeZone != "utc"
            if localTime:
                now = datetime.fromtimestamp(nowStamp)
            # For Local, let the OS resolve the target's offset, not the poll's.
            # A repeated wall time is due from its first occurrence (fold=0).
            target = now.replace(
                hour=rejoinTime[0],
                minute=rejoinTime[1],
                second=rejoinTime[2],
                microsecond=0,
                fold=0,
            )
            lastRejoin = self.getTiming("rejoin_every")
            if isinstance(lastRejoin, bool) or not isinstance(lastRejoin, (int, float)):
                lastRejoin = 0
            targetStamp = target.timestamp()
            if localTime and datetime.fromtimestamp(targetStamp) != target:
                # A skipped time round-trips to after the jump with fold=0,
                # and before it with fold=1. Only a success between those
                # bounds needs a wall-clock comparison to the skipped time.
                beforeGap = target.replace(fold=1).timestamp()
                return now >= target and (
                    lastRejoin < beforeGap
                    or (lastRejoin < targetStamp and datetime.fromtimestamp(lastRejoin) < target)
                )
            return lastRejoin < targetStamp <= nowStamp

        rejoinEvery = self.setdat.get("rejoin_every", 0)
        return bool(rejoinEvery) and self.hasRespawned("rejoin_every", rejoinEvery*60*60)

    def _getRejoinServerLinks(self, usePrivateServer):
        """Return unique private-server links in their configured failover order."""
        if not usePrivateServer:
            return []

        keys = (
            "private_server_link",
            "fallback_private_server_link_1",
            "fallback_private_server_link_2",
            "fallback_private_server_link_3",
        )
        links = []
        seen = set()
        for key in keys:
            link = str(self.setdat.get(key, "") or "").strip()
            normalized = link.casefold()
            if link and normalized not in seen:
                links.append((key, link))
                seen.add(normalized)
        return links

    def _hopTitle(self):
        if os.environ.get("FUZZY_SERVER_HOP"):
            return "Server Hop"
        return "Night Hop"

    def _publicServerDeeplink(self, placeId):
        """Consume random Bee Swarm instance IDs, keeping the last five out."""
        plainLink = f"roblox://placeID={placeId}"
        if str(placeId) != str(MAIN_GAME_PLACE_ID):
            return plainLink
        if not hasattr(self, "_publicServerIds"):
            self._publicServerIds = []
            self._publicRecentServers = []
            self._publicJoinAttempts = 0
            self._publicFetchFailures = 0
        if not self._publicServerIds or self._publicJoinAttempts >= 15:
            self._publicServerIds = []
            try:
                response = server_list.requestServerPage(placeId)
                response.raise_for_status()
                rows = response.json()["data"]
                self._publicServerIds = list(dict.fromkeys(
                    row["id"] for row in rows
                    if isinstance(row, dict) and isinstance(row.get("id"), str)
                    and row["id"] and row["id"] not in self._publicRecentServers
                ))
                if not self._publicServerIds:
                    raise ValueError("No unused public servers returned")
                self._publicJoinAttempts = 0
            except (requests.RequestException, ValueError, KeyError, TypeError):
                self._publicFetchFailures += 1
                delay = (15, 30, 60)[min(self._publicFetchFailures - 1, 2)]
                self.logger.webhook(self._hopTitle(), f"Could not fetch public servers; waiting {delay}s before a normal public join", "orange")
                time.sleep(delay)
                return plainLink
        serverId = random.choice(self._publicServerIds)
        self._publicServerIds.remove(serverId)
        self._publicRecentServers.append(serverId)
        self._publicRecentServers = self._publicRecentServers[-5:]
        self._publicJoinAttempts += 1
        self._publicFetchFailures = 0
        return f"roblox://placeId={placeId}&gameInstanceId={serverId}"

    def _privateServerDeeplink(self, placeId, privateServerLink):
        """Convert Roblox private and share links into a Roblox deeplink."""
        from urllib.parse import parse_qs, urlparse

        parsed = urlparse(privateServerLink)
        query = {key.lower(): values for key, values in parse_qs(parsed.query).items()}
        code = None
        is_share_link = "share" in parsed.path.lower()
        for key in ("code", "privateserverlinkcode", "privateserverlink", "linkcode"):
            if query.get(key):
                code = query[key][0]
                is_share_link = is_share_link or key == "code"
                break
        if not code and "=" in privateServerLink:
            code = privateServerLink.rsplit("=", 1)[-1].split("&", 1)[0]
        if not code:
            return None
        if is_share_link:
            link_type = query.get("type", ["Server"])[0]
            return f"roblox://navigation/share_links?code={code}&type={link_type}"
        return f"roblox://placeID={placeId}&linkCode={code}"

    @staticmethod
    def _joinErrorFromText(rawText, requireCode = False):
        """Classify OCR text from a Roblox join-error dialog.

        requireCode drops the phrase-only fallbacks below, which invent a code.
        """
        text = " ".join(str(rawText or "").lower().split())
        codeMatch = re.search(r"error\s*code\s*[:;]?\s*([0-9s]+)", text)
        code = codeMatch.group(1).replace("s", "5") if codeMatch else ""
        if not code and re.search(r"\bid\s*=\s*17\b", text):
            code = "279"
        if requireCode and not code:
            return None

        errors = {
            "279": ("connection failure", "retry"),
            "524": ("permission denied", "fallback"),
            "267": ("kicked or banned by the game", "abort"),
            "256": ("server data failure or active ban", "retry"),
            "429": ("too many requests", "cooldown"),
        }
        if code == "267" and _savingKick(text[:codeMatch.start()].rstrip("[ ") + text[codeMatch.end():]):
            return {"code": code, "reason": "your game still saving on the last server", "action": "saving"}
        if code in errors:
            reason, action = errors[code]
            return {"code": code, "reason": reason, "action": action}
        if "permission to join" in text or "do not have permission" in text:
            return {"code": "524", "reason": "permission denied", "action": "fallback"}
        if "join error" in text:
            return {"code": code, "reason": "join error", "action": "retry"}
        return None

    def _captureJoinDialog(self):
        """The central area where Roblox draws its dialogs."""
        width = max(1, int(self.robloxWindow.mw * 0.7))
        height = max(1, int(self.robloxWindow.mh * 0.55))
        x = int(self.robloxWindow.mx + (self.robloxWindow.mw - width) / 2)
        y = int(self.robloxWindow.my + (self.robloxWindow.mh - height) / 2)
        return mssScreenshot(x, y, width, height)

    def _detectJoinError(self):
        """OCR the central Roblox dialog area for invalid-server errors. The same reading tells whether the
        loading card is showing, which costs nothing extra."""
        text = " ".join(result[1][0] for result in ocr.ocrRead(self._captureJoinDialog()))
        self._loadingCard = LOADING_CARD_TEXT in text.lower()
        return self._joinErrorFromText(text)

    def _queuePosition(self):
        """Where a full private server has queued the player: Roblox keeps its loading screen up and writes
        "Your position in line: N" along the bottom. Only the middle half of that strip is read: the line is
        centred there, and the reader misses text this small in a strip as wide as the window.
        The number as text, "" when it was not read, or None when the strip shows no queue."""
        w = self.robloxWindow
        strip = mssScreenshot(w.mx + w.mw * 0.25, w.my + w.mh * 0.9, w.mw * 0.5, w.mh * 0.1)
        text = " ".join(" ".join(str(line[1][0]) for line in ocr.ocrRead(strip) or []).lower().split())
        match = _QUEUE_TEXT.search(text)
        if not match:
            return None
        number = _QUEUE_POSITION.match(text, match.end())
        return number.group(1) if number else ""

    def _joinErrorFromDialog(self, dialog):
        """Read a join error from OCR boxes near the centre of the crop.

        _joinErrorFromText matches its phrases anywhere, and player chat sits in
        this crop, so only lines whose box centre is near the middle - where a
        Roblox error dialog draws - count, and a match needs a real error code.
        """
        lines = ocr.ocrRead(dialog)
        width, height = dialog.size
        kept = []
        for line in lines or []:
            try:
                points = line[0]
                if len(points) != 4:
                    continue
                xs = [float(point[0]) for point in points]
                ys = [float(point[1]) for point in points]
                text = str(line[1][0])
            except (IndexError, KeyError, TypeError, ValueError):
                continue
            centreX, centreY = sum(xs) / 4, sum(ys) / 4
            if not 0.30 * width <= centreX <= 0.70 * width:
                continue
            if not 0.25 * height <= centreY <= 0.75 * height:
                continue
            kept.append(text)
        return self._joinErrorFromText(" ".join(kept), requireCode = True)

    def _applyJoinError(self, joinError, joinPS, psLink, invalidServerLinks):
        """Report a detected join error and apply its retry policy.

        Shared by the join loop and the post-load re-check so both invalidate
        servers and count attempts the same way. Returns True when rejoining
        must stop here: an abort, or a stop during either wait.
        """
        code = joinError["code"] or "unknown"
        action = joinError["action"]
        if action == "fallback" and joinPS:
            invalidServerLinks.add(psLink)
            nextStep = "trying the next configured server"
        elif action == "cooldown":
            nextStep = "waiting 30 seconds before retrying"
        elif action == "saving":
            nextStep = "waiting 2 minutes before retrying"
        elif action == "abort":
            nextStep = "stopping rejoin attempts"
        else:
            nextStep = "retrying the connection"
        self.logger.webhook(
            f"Join error {code}",
            f"Detected {joinError['reason']}; {nextStep}.",
            "red",
            _joinScreenshot(self),
            ping_category="ping_disconnects",
        )
        mouse.mouseUp()
        keyboard.releaseMovement()
        if action == "abort":
            if self.run is not None:
                finishMessages()
                self.run.value = 0
            return True
        if action in ("cooldown", "saving"):
            self.joinWasSaving = self.joinFailedSaving = action == "saving"
            if joinPS and self.skipServer is not None and self.skipServer.value == 0:
                self.skipServer.value = -1  # a check after loading has already ended skipping
            for _ in range(30 if action == "cooldown" else 120):
                time.sleep(1)
                if is_stopped():
                    return True
                if joinPS and self.skipServer is not None and self.skipServer.value == 1:
                    self.skipServer.value = 0
                    self.joinFailedSaving = False  # /skipserver requests the next link even on a Mondo return
                    invalidServerLinks.add(psLink)
                    self.logger.webhook("", "Private-server join skipped by Discord command; trying the next configured server", "orange")
                    break
        return False

    def _finish_rejoin(self, result, keepStatus = False):
        # Every exit path restores the rejoin-owned state, so a stopped or
        # failed rejoin cannot leave night detection disabled.
        if self.skipServer is not None:
            self.skipServer.value = 0
        self._loadWatchFinished.set()
        self.signInPending.value = 0
        self.canDetectNight = True
        if not keepStatus:
            self.clear_task_status()
        return result

    def rejoin(self, rejoinMsg = "Rejoining", placeId = MAIN_GAME_PLACE_ID, claimHive = True, usePrivateServer = True, nightOnly = False, allowPublicFallback = True, serverId = None, forced_convert_balloon = False, returnOnSaving = False):
        """serverId makes one attempt at that public server. lastJoinLoaded tells a daytime server from a failed join,
        and joinWasSaving a failed join that says nothing bad about the server. With returnOnSaving the caller
        can check its own deadline after the wait."""
        self.lastJoinLoaded = self.joinWasSaving = False
        try:
            return self._rejoin(rejoinMsg, placeId, claimHive, usePrivateServer, nightOnly, allowPublicFallback,
                                serverId, forced_convert_balloon, returnOnSaving)
        except BaseException:
            self._finish_rejoin(False)
            raise

    def _rejoin(self, rejoinMsg, placeId, claimHive, usePrivateServer, nightOnly, allowPublicFallback,
                serverId=None, forced_convert_balloon=False, returnOnSaving=False):
        if self.skipServer is not None:
            self.skipServer.value = 0
        self.canDetectNight = False
        self.signInPending.value = 0
        self.questMenuOpen = False
        self.location = "spawn"
        self.cannonFromHive = False
        # Until a hive is claimed, resets only count as missing one when this join is meant to claim it.
        self.resetsWithoutHive = 0 if claimHive else None
        placeId = str(placeId or MAIN_GAME_PLACE_ID)
        privateServerLinks = self._getRejoinServerLinks(usePrivateServer)
        self.logger.webhook("",rejoinMsg, "dark brown")
        self.set_task_status("rejoining", activity="rejoining")
        # Guiding Stars and taps belong to the old server. Scans are blocked from here on, and any that began earlier are dropped.
        with self.serverLock:
            self.serverGeneration += 1
            self.guidingStarLastAnnounced.clear()
            self.tappedAt.clear()
        mouse.mouseUp()
        keyboard.releaseMovement()

        # Loading the text engine can take most of a minute: Apple Vision runs its
        # self-test on the first read and waits up to 120 seconds for it, and Windows and
        # older Intel Macs may download their text models. Done here, before the deeplink is
        # opened and before the load timeout starts. Left to the join loop's first read, it
        # uses up the load time limit and the loading screen passes unseen.
        if ocr.visionLevel is None:
            self.logger.webhook("", "Loading the text engine before rejoining", "dark brown")
        # Give the 180 s hang watchdog a fresh deadline for the load, including the
        # model download, which runs before the probe's own heartbeat.
        heartbeat()
        ocr.loadOcrEngine()
        if is_stopped():
            return self._finish_rejoin(False)

        # Retry each configured private server in failover order, then use a
        # public server. Skipping one link invalidates only that link, allowing
        # the next configured backup to begin immediately.
        try:
            privateAttempts = max(1, int(self.setdat.get("rejoin_attempts", 5)))
        except (TypeError, ValueError):
            privateAttempts = 5
        # The setting budgets attempts per private server. Public fallback
        # attempts are a separate phase, so they no longer inflate the private
        # progress count (which made N read as N + 5).
        privateAttemptBudget = len(privateServerLinks) * privateAttempts
        attempts = [server for server in privateServerLinks for _ in range(privateAttempts)]
        if allowPublicFallback or not privateServerLinks:
            attempts.extend([("public", "")] * (5 if privateServerLinks else 10))
        if serverId:
            attempts = [("public", "")]
        firstPublicAttempt = privateAttemptBudget
        invalidServerLinks = set()
        shareLinkSkipped = False
        privateLinkTried = False
        fullServerFallback = False
        launchedAttempts = 0
        privateLaunchedAttempts = 0
        # Public hops have their own budgets, and /finditem has no Stop button.
        extendOnSaving = usePrivateServer and allowPublicFallback and not nightOnly and self.run is not None
        for i, (serverKey, psLink), again in joinTargets(self, attempts, returnOnSaving or bool(serverId), extendOnSaving):
            if is_stopped():
                return self._finish_rejoin(False)
            joinPS = bool(psLink)
            if joinPS and psLink in invalidServerLinks:
                continue

            def skipRequested():
                return joinPS and self.skipServer is not None and self.skipServer.value == 1

            if self.skipServer is not None and not skipRequested():
                # -1 advertises /skipserver. Don't overwrite a new request that
                # arrived after we consumed the previous one.
                self.skipServer.value = -1 if joinPS else 0
            launchedAttempts += not again
            if serverKey != "public":
                privateLaunchedAttempts += not again
                serverName = "primary private server" if serverKey == "private_server_link" else serverKey.replace("_", " ")
                self.logger.webhook("", f"Rejoin attempt {privateLaunchedAttempts}/{privateAttemptBudget}: {serverName}", "dark brown")
            elif privateServerLinks and i == firstPublicAttempt and not again and not fullServerFallback and (privateLinkTried or not shareLinkSkipped):
                self.logger.webhook("", "Private-server reconnects failed; falling back to a public server", "red", _joinScreenshot(self), ping_category="ping_disconnects")
            
            # A Roblox deeplink can teleport an already-running client and
            # launches the client itself when Roblox is not open. Keeping
            # the process alive avoids a full restart on every rejoin.
            deeplink = f"roblox://placeID={placeId}"
            if joinPS:
                deeplink = self._privateServerDeeplink(placeId, psLink)
                if not deeplink:
                    if self.skipServer is not None:
                        self.skipServer.value = 0
                    invalidServerLinks.add(psLink)
                    self.logger.webhook("", f"Invalid {serverKey.replace('_', ' ')}; trying the next server.", "red", _joinScreenshot(self), ping_category="ping_critical_errors")
                    continue
                onLinux = sys.platform.startswith("linux")
                if (onLinux or placeId != str(MAIN_GAME_PLACE_ID)) and deeplink.startswith("roblox://navigation/share_links"):
                    # A share link always opens the main game, so the macro would gather there thinking it was in the Hive Hub.
                    # Sober only opens the Roblox home page for one.
                    if self.skipServer is not None:
                        self.skipServer.value = 0
                    invalidServerLinks.add(psLink)
                    shareLinkSkipped = True
                    reason = "does not work on Linux" if onLinux else "can't open the Hive Hub"
                    self.logger.webhook("", f"The {serverKey.replace('_', ' ')} is a share link, which {reason}. Open it in a browser and paste the full link it changes to. Trying the next server.", "orange")
                    continue
                privateLinkTried = True
            elif serverId:
                deeplink = f"roblox://placeId={placeId}&gameInstanceId={serverId}"
            elif not usePrivateServer:
                deeplink = self._publicServerDeeplink(placeId)
            # don't close Roblox or send the link while paused
            if wait_while_paused():
                return self._finish_rejoin(False)
            _closeStuckRoblox(self)
            if wait_while_paused():
                return self._finish_rejoin(False)
            clientAlreadyOpen = appManager.isAppOpen("roblox")
            joinLog = JoinLog(placeId)
            appManager.openDeeplink(deeplink, cancelled=lambda: is_stopped() or skipRequested())
            if is_stopped():
                return self._finish_rejoin(False)
            if skipRequested():
                self.skipServer.value = 0
                invalidServerLinks.add(psLink)
                self.logger.webhook("", "Private-server join skipped by Discord command; trying the next configured server", "orange")
                continue
            self.joinFailed = True
            sprinklerImg = self.adjustImage("./images/menu", "sprinkler")
            loadStartTime = time.time()
            # A deeplink is asynchronous, so ignore the old join-error dialog
            # briefly while Roblox starts processing this new request.
            joinErrorScanAfter = loadStartTime + 5
            signUpImage = self.adjustImage("./images/menu", "signup")
            disconnectImage = self.adjustImage("./images/menu", "disconnect")
            rejoinSuccess = True
            robloxOpenTime = 0
            gameLoaded = False
            lastJoinErrorScan = 0
            # The game counts as loaded once the loading screen has been up and
            # is gone. Needing to see it first also covers a client that was
            # already in Bee Swarm, where the old server stays visible until the
            # deeplink teleport starts.
            sawLoadingScreen = False
            loadingGoneChecks = 0
            queueReads = 0
            # Backup for a join too fast to catch the loading screen: the hotbar
            # sprinkler counts, but an already-open client must see it disappear
            # first, since the old server's sprinkler is still up after launch.
            sawSprinklerGap = not clientAlreadyOpen
            # One pass of the loop below can take 14 seconds while Roblox loads, and the
            # loading screen can be up for only 2, so it is also watched on its own thread.
            watchedLoad = threading.Event()
            watchFinished = self._loadWatchFinished = threading.Event()
            threading.Thread(target=self._watchLoadingScreen, args=(watchedLoad, watchFinished, joinLog), daemon=True).start()

            def serverFull():
                # Only a join that has a public server to fall back on leaves the queue.
                return joinPS and allowPublicFallback and joinLog.queued()

            def look(read, *args):
                """_readJoinScreen, or None without the slow read once the watching thread knows how the join went."""
                return None if watchedLoad.is_set() or serverFull() else _readJoinScreen(read, *args)

            # Joins from a closed Roblox have taken up to 43 seconds on Windows, and a slow Mac took
            # longer than 36 seconds.
            loadTimeout = 60 if sys.platform == "darwin" else 90
            self.signInPending.value = 0
            while not is_stopped() and time.time() - loadStartTime < loadTimeout and not watchedLoad.is_set():
                if skipRequested():
                    break
                # Roblox can recreate its window during launch, so refresh bounds
                # before every round of visual checks.
                if appManager.isAppOpen("roblox"):
                    if not robloxOpenTime:
                        robloxOpenTime = time.time()
                    try:
                        self.setRobloxWindowInfo(setYOffset=False)
                    except InterruptRequested:
                        raise
                    except virtual_display.DisplayError:
                        if not virtual_display.roblox_closed():
                            raise
                    except Exception:
                        pass
                else:
                    robloxOpenTime = 0
                if _noWindowWhileJoining():
                    time.sleep(0.25)
                    continue
                if self.signInPending.value and not virtual_display.active() and not appManager.isRobloxPlayerFocused():
                    pausedBefore = paused_seconds()
                    time.sleep(1) # the user may be reading a sign-in code in another app
                    pausedFor = paused_seconds() - pausedBefore
                    if pausedFor > 0:
                        # A pause here must not use up the load timeout or the join-error delay.
                        loadStartTime += pausedFor
                        joinErrorScanAfter += pausedFor
                        if robloxOpenTime:
                            robloxOpenTime += pausedFor
                        if lastJoinErrorScan:
                            lastJoinErrorScan += pausedFor
                    continue
                # In the game, a kick shows the disconnect picture below, so the text reads can be left out.
                if (
                    robloxOpenTime
                    and not joinLog.inGame
                    and time.time() >= joinErrorScanAfter
                    and time.time() - lastJoinErrorScan >= 2
                ):
                    lastJoinErrorScan = time.time()
                    joinError = look(self._detectJoinError)
                    if joinError:
                        if self._applyJoinError(joinError, joinPS, psLink, invalidServerLinks):
                            return self._finish_rejoin(False)
                        rejoinSuccess = False
                        break
                try:
                    if robloxOpenTime:
                        # The check reads the screen, so Roblox has to be on top.
                        # Fuzzy Display captures its own screen, so it needs no focus.
                        if not self.signInPending.value and not virtual_display.active() and not appManager.isAppFocused("Roblox"):
                            if is_stopped():
                                return self._finish_rejoin(False)
                            appManager.openApp("Roblox")
                            if is_stopped():
                                return self._finish_rejoin(False)
                        loadingScreen = look(self._loadingScreenShowing)
                        if loadingScreen is None:
                            # A failed capture is not evidence the loading screen is gone.
                            loadingGoneChecks = 0
                        elif loadingScreen:
                            sawLoadingScreen = True
                            loadingGoneChecks = 0
                        elif sawLoadingScreen:
                            # Two checks in a row so a flicker does not count.
                            loadingGoneChecks += 1
                            if loadingGoneChecks >= 2:
                                gameLoaded = True
                                break
                        # A full private server keeps the loading screen up and queues the player instead
                        # of loading. Roblox's log says so first. The screen is the backup, read only while the
                        # loading screen is up: by its colour, or by the card the join-error scan last read in
                        # the middle of the window.
                        if serverFull():
                            queuePosition = joinLog.queuePosition
                        elif joinPS and allowPublicFallback and not joinLog.inGame and (loadingScreen or self._loadingCard):
                            queuePosition = look(self._queuePosition)
                        else:
                            queuePosition = None
                        # Two passes in a row, so one noisy frame cannot end the join.
                        queueReads = queueReads + 1 if queuePosition is not None else 0
                        if queueReads >= 2 or serverFull():
                            position = f" (position in line: {queuePosition})" if queuePosition else ""
                            self.logger.webhook("", f"The private server is full{position}; joining a public server", "orange", _joinScreenshot(self))
                            # A backup private link can be full as well, so this rejoin goes straight to a
                            # public server. The next rejoin tries the private links again.
                            invalidServerLinks.update(link for _, link in privateServerLinks)
                            fullServerFallback = True
                            rejoinSuccess = False
                            break
                        sprinklerVisible = look(_sprinklerShowing, self, sprinklerImg)
                        if sprinklerVisible is False:
                            sawSprinklerGap = True
                        elif sprinklerVisible and sawSprinklerGap:
                            gameLoaded = True
                            break
                    # Check if the user is stuck on the sign-up screen. Rejoining
                    # always uses the Roblox app deeplink, so prompt them to sign in.
                    signUpShowing = robloxOpenTime and look(_signUpShowing, self, signUpImage)
                    if signUpShowing and not self.signInPending.value:
                        _askToSignIn(self)
                        if self.run is None:
                            return self._finish_rejoin(False) # nothing could stop the wait, as in waitOutOffline
                        loadTimeout += SIGN_IN_SECS
                    if robloxOpenTime and signUpShowing is False and not joinLog.inGame and time.time() - robloxOpenTime > 5:
                        if look(self._robloxHomeShowing):
                            self.logger.webhook("", "Roblox Home Page is open", "brown", _joinScreenshot(self))
                            rejoinSuccess = False
                            break

                    if time.time() >= joinErrorScanAfter and _readJoinScreen(
                        _disconnectShowing, self, disconnectImage,
                    ):
                        # The dialog may have opened after the read above, and its message decides what to do.
                        joinError = _readJoinScreen(self._detectJoinError)
                        if joinError:
                            if self._applyJoinError(joinError, joinPS, psLink, invalidServerLinks):
                                return self._finish_rejoin(False)
                            rejoinSuccess = False
                            break
                        self.logger.webhook("", "Roblox disconnected while loading; retrying rejoin", "orange", _joinScreenshot(self))
                        rejoinSuccess = False
                        break
                except virtual_display.DisplayError:
                    # Fuzzy Display drops window_ready for a moment while Roblox
                    # recreates its window during a deeplink. state() without
                    # allow_error still raises real helper errors.
                    if _noWindowWhileJoining():
                        time.sleep(0.25)
                        continue
                    raise

                pausedBefore = paused_seconds()
                time.sleep(1)
                pausedFor = paused_seconds() - pausedBefore
                if pausedFor > 0:
                    # Pause time must not count toward the load timeout, the
                    # or the join-error delay.
                    loadStartTime += pausedFor
                    joinErrorScanAfter += pausedFor
                    if robloxOpenTime:
                        robloxOpenTime += pausedFor
                    if lastJoinErrorScan:
                        lastJoinErrorScan += pausedFor

            watchFinished.set()
            if is_stopped():
                return self._finish_rejoin(False)
            if watchedLoad.is_set() and rejoinSuccess:
                gameLoaded = True

            # The loading screen can be replaced by the sign-up page, or the sprinkler by
            # it, between two of the loop's reads, so a loop that ended on a load verdict
            # can be looking at a sign-in screen. That is not a game the macro can play.
            if gameLoaded and rejoinSuccess:
                # A watcher verdict must not cancel or renew the loop's sign-in allowance.
                signInAllowanceEnd = loadStartTime + loadTimeout
                signedInReads = forwardTries = 0
                while not skipRequested() and not is_stopped():
                    focused = virtual_display.active() or appManager.isRobloxPlayerFocused()
                    if is_stopped():
                        return self._finish_rejoin(False)
                    if not focused and not self.signInPending.value:
                        focused = _bringRobloxForward()
                        if is_stopped():
                            return self._finish_rejoin(False)
                        # Windows can refuse this while the user is in another window. Closing a loaded game over that
                        # would only repeat it, and Roblox may still be in view, so after a few tries read the screen as
                        # it is. startDetect clicks Roblox to the front.
                        forwardTries += 1
                        focused = focused or forwardTries >= 5
                    if focused:
                        _readJoinScreen(self.setRobloxWindowInfo, False)
                        if not self.signInPending.value:
                            if not _readJoinScreen(_signUpShowing, self, signUpImage):
                                break  # a failed first capture is not evidence of sign-in
                            _askToSignIn(self)
                            if self.run is None:
                                # /finditem has no run state to stop the wait.
                                return self._finish_rejoin(False)
                            signInAllowanceEnd = time.time() + SIGN_IN_SECS
                        # Two checks in a row so a flicker does not count.
                        elif _readJoinScreen(_signedIn, self, signUpImage, sprinklerImg):
                            signedInReads += 1
                            if signedInReads >= 2:
                                break
                        else:
                            signedInReads = 0
                    if (self.signInPending.value and time.time() >= signInAllowanceEnd) or skipRequested() or is_stopped():
                        break
                    pausedBefore = paused_seconds()
                    time.sleep(1) # the user may be reading a sign-in code in another app
                    signInAllowanceEnd += paused_seconds() - pausedBefore
                if self.signInPending.value:
                    gameLoaded = rejoinSuccess = False  # only a new try can confirm the join
            if gameLoaded and rejoinSuccess:
                terminal.info("The game has loaded")

            # A failed join shows the loading screen and then the Roblox home
            # screen, so a confirmed load is only trusted once the home screen
            # has stayed away for a few seconds. Roblox's log can rule the home
            # screen out, but being in the server doesn't mean the game is ready:
            # its loading screen has to be gone before and after those seconds.
            detectStarted = False
            if gameLoaded and rejoinSuccess and not skipRequested() and not is_stopped():
                if not virtual_display.active() and not appManager.isAppFocused("Roblox") and not is_stopped():
                    appManager.openApp("Roblox")
                clearChecks = 0
                checksStart = time.time() - paused_seconds()
                for _ in range(loadTimeout):
                    if clearChecks >= 3 or is_stopped() or skipRequested():
                        break
                    joinLog.read() # the watching thread has ended, and the player can still be sent home
                    loadingScreen = None
                    try:
                        self.setRobloxWindowInfo(setYOffset=False)
                        loadingScreen = self._loadingScreenShowing()
                        homeShowing = loadingScreen is False and not joinLog.inGame and self._robloxHomeShowing()
                    except InterruptRequested:
                        raise
                    except Exception:
                        # A failed capture is not evidence of the home screen.
                        homeShowing = False
                    if loadingScreen is not False:
                        # A failed capture is not evidence the loading screen is gone. With Fuzzy Display it can take seconds.
                        if (time.time() - paused_seconds() - checksStart >= loadTimeout
                                or loadingScreen is None and virtual_display.active() and virtual_display.roblox_closed(wait=0)):
                            gameLoaded = False
                            break
                        # Three seconds again. The last check has no wait after it once startDetect has run.
                        clearChecks = -1 if detectStarted else 0
                        time.sleep(1)
                        continue
                    if homeShowing:
                        self.logger.webhook("", "Roblox Home Page is open", "brown", _joinScreenshot(self))
                        gameLoaded = False
                        rejoinSuccess = False
                        break
                    if joinLog.inGame and not detectStarted and not _noWindowWhileJoining():
                        # Its three seconds of waiting are needed anyway, so they replace the wait between the checks.
                        self.setRobloxWindowInfo(setYOffset=True)
                        self.startDetect()
                        detectStarted = True
                        clearChecks = 2
                        continue
                    clearChecks += 1
                    if not detectStarted or clearChecks < 3:
                        time.sleep(1)
                else:
                    gameLoaded = clearChecks >= 3 # the loading screen came back and stayed

            # The watcher can finish in the same poll as a skip. Consume it before
            # closing the command slot, even when a sign-in wait ended that poll.
            if is_stopped():
                return self._finish_rejoin(False)
            if skipRequested():
                self.skipServer.value = 0
                invalidServerLinks.add(psLink)
                self.joinFailed = False
                self.logger.webhook("", "Private-server join skipped by Discord command; trying the next configured server", "orange")
                continue
            if self.skipServer is not None:
                self.skipServer.value = 0

            # Both load paths skip the loop's join-error and disconnect checks.
            # Only re-check when no hive claim follows to catch a dialog instead. A night
            # hop can leave before its claim, because a dialog hides the sky like daytime does.
            if gameLoaded and rejoinSuccess and not claimHive and not is_stopped():
                # A deeplink is asynchronous, so an old join-error dialog can
                # still be up; wait out the loop's own settle window first,
                # letting pauses push the deadline out rather than count.
                while time.time() < joinErrorScanAfter and not is_stopped():
                    pausedBefore = paused_seconds()
                    time.sleep(0.25)
                    pausedFor = paused_seconds() - pausedBefore
                    if pausedFor > 0:
                        joinErrorScanAfter += pausedFor
                joinError = None
                # The captures below read the screen, so Roblox has to be on
                # top; a finished deeplink load can leave another app there.
                if (
                    not is_stopped()
                    and not virtual_display.active()
                    and not appManager.isAppFocused("Roblox")
                ):
                    appManager.openApp("Roblox")
                for attempt in range(9):
                    if is_stopped():
                        break
                    try:
                        # Roblox can recreate its window while loading, so take
                        # the bounds again just before reading the screen.
                        try:
                            self.setRobloxWindowInfo(setYOffset=False)
                        except (virtual_display.DisplayError, InterruptRequested):
                            raise
                        except Exception:
                            pass
                        joinError = self._joinErrorFromDialog(self._captureJoinDialog())
                        break
                    except InterruptRequested:
                        raise
                    except virtual_display.DisplayError:
                        # Fuzzy Display drops window_ready while Roblox recreates
                        # its window; the loop waits the same way and retries.
                        if (
                            attempt >= 8
                            or is_stopped()
                            or not virtual_display.active()
                            or virtual_display.state().get("window_ready")
                        ):
                            raise
                        time.sleep(0.25)
                    except Exception:
                        # A failed capture is not evidence of a join error.
                        joinError = None
                        break
                if joinError:
                    if self._applyJoinError(joinError, joinPS, psLink, invalidServerLinks):
                        return self._finish_rejoin(False)
                    rejoinSuccess = False
                elif not is_stopped():
                    # Focus can be taken while the dialog scan above runs.
                    if not virtual_display.active() and not appManager.isAppFocused("Roblox"):
                        appManager.openApp("Roblox")
                    disconnected = False
                    for attempt in range(9):
                        if is_stopped():
                            break
                        try:
                            disconnected = _disconnectShowing(self, disconnectImage)
                            break
                        except InterruptRequested:
                            raise
                        except virtual_display.DisplayError:
                            # Fuzzy Display drops window_ready while Roblox
                            # recreates its window; wait it out and retry.
                            if (
                                attempt >= 8
                                or is_stopped()
                                or not virtual_display.active()
                                or virtual_display.state().get("window_ready")
                            ):
                                raise
                            time.sleep(0.25)
                        except Exception:
                            # A failed capture is not evidence of a disconnect.
                            disconnected = False
                            break
                    if disconnected:
                        # The dialog may have opened after the read above, and its message decides what to do.
                        try:
                            joinError = self._joinErrorFromDialog(self._captureJoinDialog())
                        except (virtual_display.DisplayError, InterruptRequested):
                            raise
                        except Exception:
                            joinError = None
                        if joinError:
                            if self._applyJoinError(joinError, joinPS, psLink, invalidServerLinks):
                                return self._finish_rejoin(False)
                            continue
                        self.logger.webhook("", "Roblox disconnected while loading; retrying rejoin", "orange", _joinScreenshot(self))
                        rejoinSuccess = False

            if self.skipServer is not None:
                self.skipServer.value = 0

            if is_stopped():
                return self._finish_rejoin(False)

            if not gameLoaded and rejoinSuccess:
                self.logger.webhook(
                    "",
                    f"Game load was not confirmed within {loadTimeout} seconds; trying the next rejoin target ({launchedAttempts}/{len(attempts)})." + guide("troubleshooting/rejoining"),
                    "red",
                    _joinScreenshot(self),
                    ping_category="ping_disconnects",
                )
                rejoinSuccess = False
            if not rejoinSuccess:
                continue
            appManager.openApp("Roblox")
            # Match the normal-join path: once the client has loaded, make sure
            # it is fullscreen and read its bounds.
            self.setRobloxWindowInfo(setYOffset=True)
            self.lastJoinLoaded = True
            backOnline(self)

            if not detectStarted:
                self.startDetect()
            night = True
            # A kick can open after the pop-up was read above, and it hides the sky like daytime does. Look again
            # before leaving or keeping this server.
            if nightOnly or serverId: # Night Hop and Server Hop
                disconnected, joinError = False, None
                while True:
                    pausedBefore = paused_seconds()
                    if nightOnly:
                        if self.checkPauseAndWait():
                            return self._finish_rejoin(False)
                        night = self.viciousSkyIsNight()
                    # This join already loaded, so a screen that can't be read must not end the hop.
                    for _ in range(3):
                        try:
                            if _disconnectShowing(self, disconnectImage):
                                disconnected = True
                                joinError = self._joinErrorFromDialog(self._captureJoinDialog())
                            break
                        except InterruptRequested:
                            raise
                        except Exception:
                            time.sleep(0.25)
                    if self.checkPauseAndWait():
                        return self._finish_rejoin(False)
                    if paused_seconds() == pausedBefore: # a box can open during a pause
                        break
                if disconnected:
                    self.lastJoinLoaded = False
                    if not joinError:
                        self.logger.webhook("", "Roblox disconnected after loading; retrying rejoin", "orange", _joinScreenshot(self))
                    elif self._applyJoinError(joinError, joinPS, psLink, invalidServerLinks):
                        return self._finish_rejoin(False)
                    continue
            if nightOnly:
                if not night:
                    self.logger.webhook(self._hopTitle(), "Daytime, moving to the next server", "light blue", "screen")
                    return self._finish_rejoin(False)
            if not claimHive:
                if not is_stopped():
                    mouse.click()
                return self._finish_rejoin(True)
            # Every successful join lands at spawn. Always walk the hive route
            # from there — do not treat the player as already on a hive pad.
            self.location = "spawn"
            mouse.click()
            time.sleep(0.35)
            if is_stopped():
                return self._finish_rejoin(False)
            self.setRobloxWindowInfo()
            preferredHiveSlot = self.setdat.get("preferred_hive_slot", 1)
            try:
                preferredHiveSlot = max(1, min(6, int(preferredHiveSlot)))
            except (TypeError, ValueError):
                preferredHiveSlot = 1

            excludedHiveSlots = set()
            if joinPS:
                excludedHiveSlotsRaw = self.setdat.get("hive_exclude_slot", [])
                if not isinstance(excludedHiveSlotsRaw, (list, tuple, set)):
                    excludedHiveSlotsRaw = [] if excludedHiveSlotsRaw in (None, "", 0, "0") else [excludedHiveSlotsRaw]
                for slot in excludedHiveSlotsRaw:
                    try:
                        slot = int(slot)
                    except (TypeError, ValueError):
                        continue
                    if 1 <= slot <= 6:
                        excludedHiveSlots.add(slot)

                # The preferred slot always takes priority over private-server
                # exclusions.
                excludedHiveSlots.discard(preferredHiveSlot)

            newHiveNumber, reason = acquire_hive(
                str(self.setdat.get("hive_claim_method", "detect")).strip().lower(),
                preferredHiveSlot,
                excludedHiveSlots,
                detect=self.claimHiveByDetectMethod,
                check=self.claimHiveByCheckMethod,
                stopped=lambda: self._hiveAcquisitionControlStatus() == "stopped",
                fatal_exceptions=(InterruptRequested, virtual_display.DisplayError),
            )
            if not newHiveNumber:
                if reason == "stopped":
                    return self._finish_rejoin(False)
                # The app leaves pop-ups to the rejoin, and one can open just as the loading screen goes.
                try:
                    joinError = self._joinErrorFromDialog(self._captureJoinDialog())
                except (virtual_display.DisplayError, InterruptRequested):
                    raise
                except Exception:
                    joinError = None
                if joinError:
                    if self._applyJoinError(joinError, joinPS, psLink, invalidServerLinks):
                        return self._finish_rejoin(False)
                    continue
                self.hiveClaimMisses += 1
                self.logger.webhook("", f"Failed to claim hive ({reason}); retrying rejoin", "orange", "screen")
                if self.hiveClaimMisses >= HIVE_CLAIM_MISS_LIMIT:
                    # Retrying forever hammers the servers and hides a real problem (full server, wrong
                    # window, lost focus). Tell the user, wait, then try again.
                    self.hiveClaimMisses = 0
                    self.logger.webhook(
                        "Hive claim failing",
                        f"Missed the hive {HIVE_CLAIM_MISS_LIMIT} times in a row (last: {reason}). "
                        f"Waiting {HIVE_CLAIM_BACKOFF_SECS // 60} minutes before trying again." + guide("troubleshooting/rejoining"),
                        "red", "screen", ping_category="ping_critical_errors")
                    backoffEnd = time.time() + HIVE_CLAIM_BACKOFF_SECS
                    while time.time() < backoffEnd:
                        if is_stopped():
                            return self._finish_rejoin(False)
                        time.sleep(1)
                self.joinFailed = False # the game loaded, so this Roblox works
                continue

            self.hiveClaimMisses = 0
            self.resetsWithoutHive = 0
            self.logger.webhook("", f"Claimed hive {newHiveNumber}", "bright green", "screen", ping_category="ping_critical_errors")
            self.setdat["hive_number"] = newHiveNumber
            settingsManager.saveGeneralSetting("hive_number", newHiveNumber)
            # The status stays "rejoining" until the convert or reset below, but the player has arrived
            self.set_task_status("rejoining", activity="rejoining", state="At the hive", details="Joined the server")
            if is_stopped():
                return self._finish_rejoin(False)
            honeyAtClaim = self.readHoney()
            for _ in range(8):
                self.keyboard.press("o")
            self.moveMouseToDefault()
            time.sleep(1)
            if is_stopped():
                return self._finish_rejoin(False)
            # The convert itself can travel (Auto Field Boost), and it starts on the claimed pad. Without
            # this, Windows walked to the cannon as if the hive had never been found, and missed it.
            if sys.platform != "darwin":
                self.cannonFromHive = True
            self.convert(bypass=True, forced_convert_balloon=forced_convert_balloon, honeyAtClaim=honeyAtClaim)
            self.cannonFromHive = True
            return self._finish_rejoin(True)
        # Server Hop picks its next server with this one's pop-up still open, and the app would restart the macro for it.
        return self._finish_rejoin(False, keepStatus = bool(serverId))
