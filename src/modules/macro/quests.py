import os
import sys
import cv2
import re
import fuzzywuzzy.process
from modules.misc.imageManipulation import average_hash
import numpy as np
from concurrent.futures import ThreadPoolExecutor
from PIL import Image
from difflib import SequenceMatcher
import modules.controls.mouse as mouse
import modules.misc.settingsManager as settingsManager
from modules.misc.settings_defaults import hotbar_slot_for
import modules.screen.ocr as ocr
from modules import bitmap_matcher
from modules.controls.sleep import InterruptRequested, is_stopped, pause_aware_time as time, sleep, wait_while_paused
from modules.macro import game_data
from modules.macro.game_data import HAND_IN_DECLINED, quest_data, fieldTripFields, MAIN_GAME_PLACE_ID
from modules.quest_planning import (BEESMAS_LINE_QUESTS, BEESMAS_QUESTS, PETAL_FIELDS, QUEST_GIVERS, make_quest_objectives, objective_matches_text, objective_allowed, quest_giver_order,
                                    quest_item, FIXED_LINE_GIVERS, QUEST_ITEMS)
from modules.screen.imageSearch import locateImageOnScreen
from modules.screen.screenshot import mssScreenshot, mssScreenshotPillowRGBA
from modules.logging import terminal


# What the OCR tends to read in place of the number at the end of a numbered title ("Star Journey 3").
DIGIT_LOOKALIKES = {"l": "1", "i": "1", "|": "1", "!": "1", "j": "1", "7": "1", "z": "2", "8": "3",
                    "s": "5", "b": "6", "g": "6"}


def screenshotQuest(window):
    return mssScreenshotPillowRGBA(window.mx, window.my+150, 300, window.mh-150)


def findLogEnd(scanScreen):
    """Return the y offset where the quest log ends and the game world starts, or None when no log is on screen."""
    height = scanScreen.shape[0]
    if not height:
        return None
    pixels = scanScreen[:, :, :3]
    # BGR: the log's background and its title bars, then a Beesmas card's body and title bar
    masks = []
    for color in ([222, 195, 150], [247, 240, 229], BEESMAS_BODY_BGR, BEESMAS_TITLE_BGR):
        lower = np.array([max(0, c - 10) for c in color], dtype=np.uint8)
        upper = np.array([min(255, c + 10) for c in color], dtype=np.uint8)
        masks.append(cv2.inRange(pixels, lower, upper) > 0)
    background, title, redBody, greenTitle = masks
    normal = np.mean(background | title, axis=1) > 0.005
    body = np.mean(redBody, axis=1) > 0.005
    green = np.mean(greenTitle, axis=1) > 0.005
    hasLog = normal | body | green
    if not hasLog.any():
        return None
    greenBar = np.mean(greenTitle, axis=1) > 0.5
    titleBar = greenBar | (np.mean(title, axis=1) > 0.5)
    scale = pixels.shape[1] / 300  # the log is 300 points wide
    solidRows = int(5 * scale)
    # The game world shows behind the "Quest Menu" header, so a stray matching row or two is not the log's start
    solid = np.convolve(hasLog, np.ones(solidRows), "valid") == solidRows
    start = int(np.argmax(solid)) if solid.any() else int(np.argmax(hasLog))
    # A card read from partway down has no title to tell its kind by
    normalCard = beesmasCard = False
    gap = 0
    for row in range(start, height):
        matched = hasLog[row]
        # Only a Beesmas card is red behind its rows, so under a normal card that red, and its title
        # green anywhere but on a solid bar, are the game world
        if matched and not normal[row] and not greenBar[row] and normalCard and not beesmasCard:
            matched = False
        if not matched:
            gap += 1
            # Cards are about 10 see-through pixels apart at 1x
            if gap > 14 * scale:
                return row - gap + 1
            continue
        if gap > 3 * scale:
            # Past a gap only another card carries the log on, and a card starts with its title bar
            if not titleBar[row:row + solidRows].any():
                return row - gap
            normalCard = beesmasCard = False
        if titleBar[row] and not greenBar[row]:
            beesmasCard = False  # a normal card can follow with the gap filled by something red
        beesmasCard = beesmasCard or bool(greenBar[row])
        normalCard = normalCard or bool(normal[row])
        gap = 0
    return height


# Beesmas quest cards: a green title bar, and a solid red body behind the red and green rows
BEESMAS_TITLE_BGR = np.array([88, 176, 59], dtype=np.int16)
BEESMAS_BODY_BGR = np.array([29, 47, 208], dtype=np.int16)


def beesmasCardBody(pixels):
    """Pixels of a Beesmas card's body, which is as red as an unfinished row but is not one."""
    return np.all(np.abs(pixels - BEESMAS_BODY_BGR) <= 8, axis=2)


def findTitleBars(scanScreen):
    """The (top, bottom) of every whole quest title bar on screen, or None when no quest log is on screen."""
    logEnd = findLogEnd(scanScreen)
    if logEnd is None:
        return None
    pixels = scanScreen[:logEnd, :, :3]
    isTitle = np.zeros(pixels.shape[:2], dtype=bool)
    for color in (np.array([247, 240, 229]), BEESMAS_TITLE_BGR):
        isTitle |= cv2.inRange(pixels, np.clip(color - 10, 0, 255).astype(np.uint8), np.clip(color + 10, 0, 255).astype(np.uint8)) > 0
    # A long title leaves little of the bar's own color in the rows its text runs through
    isBar = np.concatenate(([False], np.mean(isTitle, axis=1) > 0.1, [False]))
    edges = np.flatnonzero(isBar[1:] != isBar[:-1])
    # A bar is 30 points tall. One cut off by the edge of the log is whole on the next or previous screen.
    minHeight = 25 * pixels.shape[1] / 300
    return [(int(top), int(bottom)) for top, bottom in zip(edges[::2], edges[1::2]) if bottom - top >= minHeight]


def listText(screen):
    """Where the quest log's dark text is, squeezed to 60 columns. Unlike its colors, the text doesn't
    change while the list stands still: finished rows pulse between shades of green."""
    pixels = cv2.cvtColor(np.array(screen), cv2.COLOR_RGBA2BGR)
    # Only the quest log counts: the game world below it changes all the time.
    pixels = cv2.cvtColor(pixels[:findLogEnd(pixels) or 100], cv2.COLOR_BGR2GRAY)
    dark = cv2.inRange(pixels, 0, 90)
    return cv2.resize(dark, (60, dark.shape[0]), interpolation=cv2.INTER_AREA)


def listShift(before, after):
    """How many pixels the list went down between two listText results. Swap them for a list that went up:
    cards that look alike can match the wrong way round, so the direction has to be known."""
    height = min(len(before), len(after))
    # A strip thinner than a fifth of the log can match the wrong card by chance.
    minOverlap = min(height, max(20, height // 5))
    return int(np.argmin([cv2.mean(cv2.absdiff(before[offset:height], after[:height - offset]))[0]
                          for offset in range(height - minOverlap + 1)]))


# Field nouns that make a bloom-petal sentence field-specific. Colours do not:
# "Catch 470 Blue Bloom Petals" is still the field-less total.
PETAL_FIELD_WORDS = {"clover", "spider", "bamboo", "cactus", "coconut", "dandelion", "mushroom",
                    "pepper", "pineapple", "pumpkin", "rose", "strawberry", "stump", "sunflower",
                    "pine", "tree", "mountain", "top", "flower",
                    # OCR can drop the field noun but keep the sentence: "... from the Field"
                    # or "... in the Patch" still names a field, not the running total.
                    "field", "fields", "patch"}


def isFieldlessPetalTotal(text):
    """True for a bloom-petal objective that names no field (the quest's running total)."""
    words = set(re.findall(r"[a-z]+", text.lower()))
    return ("petal" in words or "petals" in words) and not words & PETAL_FIELD_WORDS


def isPetalPool(actions):
    """True when every row is a bloom-petal field (or the running total); only that catalog may absent rows."""
    return bool(actions) and all(action.startswith("gatherpetal_") or action == "petaltotal" for action in actions)


def objectiveLabel(action):
    if action == "petaltotal":
        return "Bloom Petals (any field)"
    if action.startswith("gatherpetal_"):
        field = action[len("gatherpetal_"):].replace("_", " ")
        if field in PETAL_FIELDS:
            return "Catch Bloom Petals" if field == "any" else f"Catch {field.title()} Bloom Petals"
        if field:
            return f"Gather Petals in {field.title()} Field"
    return action


def formatQuestReport(completed, incomplete, unread):
    """The Discord body. A row that was never read is reported as unread, never as work to do."""
    body = ["**Completed Objectives:**\n" + ("\n".join(map(objectiveLabel, completed)) if completed else "None"),
            "**Incomplete Objectives:**\n" + ("\n".join(map(objectiveLabel, incomplete)) if incomplete else "None")]
    if unread:
        body.append("**Unread Objectives:**\n" + "\n".join(map(objectiveLabel, unread)))
    return "\n\n".join(body)


def misreadPattern(word):
    """A pattern for the word with up to one letter wrong, missing or extra."""
    wrongOrMissing = [f"{word[:i]}.?{word[i + 1:]}" for i in range(len(word))]
    extra = [f"{word[:i]}.{word[i:]}" for i in range(1, len(word))]
    return "|".join(wrongOrMissing + extra)


def readsAs(text, phrase):
    """Whether OCR text holds the phrase, allowing lost spaces and one letter that is wrong, missing or extra."""
    text, phrase = (re.sub(r"[^a-z0-9]", "", part.lower()) for part in (text, phrase))
    return bool(re.search(misreadPattern(phrase), text))


# "Complete 1 Polar Bear Quest" is the one objective worded with "complete". The OCR can read its 1 as l, i, | or !.
COMPLETE_OBJECTIVE = re.compile(
    rf"(?:{misreadPattern('complete')})[0-9li|!]*(?=(?:{misreadPattern('polarbearquest')}))")


def saysComplete(text):
    """Whether a row's text has the "Complete!" label, and not only an objective to complete something."""
    return readsAs(COMPLETE_OBJECTIVE.sub("", re.sub(r"[^a-z0-9|!]", "", text.lower())), "complete")


# How often a finished Beesmas quest that didn't hand in is tried, and how long to wait between tries
BEESMAS_HAND_IN_TRIES, BEESMAS_HAND_IN_WAIT = 3, 60 * 60


def isCutSeasonalTitle(giver, line):
    """A Beesmas title starts with the giver's name, which only a normal title like "Mother Bear's Midterm" does too.
    Cut off, a line is the Beesmas one unless it is closer to the start of a normal title."""
    if not re.match(re.escape(giver) + r"['\u2019]?s\b", line):
        return False

    def closest(beesmas):
        return max((SequenceMatcher(None, line, title[:len(line)]).ratio() for title in quest_data[giver]
                    if (title in BEESMAS_QUESTS) == beesmas), default=0)
    return closest(True) >= closest(False)


def matchQuestTitle(giver, text, seasonal=BEESMAS_QUESTS):
    """The giver's quest title closest to the OCR text; a lone misread character at the end is read as its digit first."""
    titles = quest_data[giver]
    head, _, last = text.rpartition(" ")
    if head and last in DIGIT_LOOKALIKES and f"{head} {DIGIT_LOOKALIKES[last]}" in titles:
        return f"{head} {DIGIT_LOOKALIKES[last]}"
    # Only the Beesmas titles hold the giver's name, so a normal title cut down to that name would match them
    for title in titles:
        name = title.split("'s ", 1)[-1]
        if title in seasonal and len(text) >= len(name) and fuzzywuzzy.fuzz.partial_ratio(name, text) >= 75:
            return title
    # Brown Bear's normal titles are read off the card, so none are listed to match against
    normal = [title for title in titles if title not in BEESMAS_QUESTS]
    return fuzzywuzzy.process.extractOne(text, normal)[0] if normal else text


class QuestMixin:
    questNotch = None  # pixels one scroll notch moves the quest list, once a scroll has been measured
    questMostNotches = 1  # the most to scroll at once, doubled by every scroll of that many

    def recordQuestObjectives(self, giver, title, actions, statuses, remaining=None):
        if not hasattr(self, "questObservations"):
            self.questObservations = {}
        # Rows the read never identified are not work: keep them out of the observation
        # so gathering is not sent to a field that may not even be on the card.
        identified = [row for row, status in enumerate(statuses) if status in ("complete", "incomplete")]
        petalQuest = isPetalPool(actions)
        keep = identified if petalQuest and identified else list(range(len(actions)))
        actions = list(actions)
        # A field-less petal total stays the only blocker while its own count is short,
        # but once every field row is done it must keep one field row alive or the macro
        # stops gathering at 30/470; it then reports through that field's own action.
        totalRow = next((row for row in keep if actions[row] == "petaltotal" and statuses[row] == "incomplete"), None)
        if totalRow is not None and not any(
                actions[row].startswith("gatherpetal_") and statuses[row] == "incomplete" for row in keep):
            resolved = next((actions[row] for row in keep if actions[row].startswith("gatherpetal_")
                             and statuses[row] in ("complete", "incomplete")), None)
            if resolved is not None:
                actions[totalRow] = resolved
        # Build with the full lists so every objective's catalog row index, and hence its
        # (giver, title, row) id, stays stable for deferred/attempted/short bookkeeping.
        observations = make_quest_objectives(giver, title, actions, statuses, remaining)
        if petalQuest and identified:
            observations = [observations[row] for row in identified]
        # A hotbar press can't show that the slot is empty, but a count that didn't move does
        hotbarUses = getattr(self, "questHotbarUses", {})
        for row in observations:
            if row["id"] not in hotbarUses or (row["status"] != "complete" and row["remaining"] is None):
                continue
            if hotbarUses.pop(row["id"]) == row["remaining"] and row["status"] == "incomplete":
                self.questItemShort[row["id"]] = time.time()
        self.questObservations[giver] = observations
        if giver in ("brown bear", "black bear") and title not in BEESMAS_QUESTS:
            # Brown Bear's titles are only read as text, so their objectives tell the quests apart
            self.noteTimedBearQuest(giver, ",".join(actions) if giver == "brown bear" else title)
        # A fresh read replaces what we counted ourselves, but only for the card that was read.
        for key in [key for key in self.questItemUses if key[0] == giver
                    and (key[1] in BEESMAS_QUESTS) == (title in BEESMAS_QUESTS)]:
            del self.questItemUses[key]
        pending = [actions[row] for row in keep if statuses[row] != "complete"]
        # An unread row is not a gather, but it must still stop a hand-in: the caller
        # treats an empty list as "every objective complete".
        return pending + [action for action, status in zip(actions, statuses)
                          if status == "unknown" and action not in pending]

    def noteTimedBearQuest(self, giver, quest):
        """Start the bear's hour for a quest the macro didn't take itself, from when it is first seen."""
        key = giver.replace(" ", "_")
        seen = self.getTiming(f"{key}_quest_seen")
        if seen == quest:
            return
        if giver == "brown bear":
            old, new = (set(str(objectives).split(",")) for objectives in (seen, quest))
            if old <= new or new <= old:  # the same title, with an objective lost to a misread
                return
        taken = self.getTiming(f"{key}_quest_cd")
        if not isinstance(taken, (int, float)) or time.time() - taken >= 60 * 60:
            self.saveTiming(f"{key}_quest_cd")
        settingsManager.saveSettingFile(f"{key}_quest_seen", quest, settingsManager.getUserDataPath("timings.txt"))

    def questItemsLeft(self, objective):
        """How many more of a row's item the quest asks for, counting what we used since the last read."""
        # An unread count could be anything, so spend one and look again rather than the whole amount.
        left = objective["remaining"] if objective["remaining"] is not None else 1
        return max(0, left - self.questItemUses.get(objective["id"], 0))

    def questItemIsShort(self, objectiveId):
        """The inventory ran out recently; the row stays the user's for half an hour, then we look again."""
        return time.time() - self.questItemShort.get(objectiveId, 0) < 30 * 60

    def pendingQuestObjectives(self, kind):
        """Rows of a kind the quest log shows as incomplete, in giver order, that the user's settings let the macro do."""
        return [objective for giver in quest_giver_order(self.setdat)
                for objective in (getattr(self, "questObservations", {}).get(giver) or [])
                if objective["kind"] == kind and objective["status"] == "incomplete"
                and objective_allowed(objective, self.setdat) and not self.questItemIsShort(objective["id"])
                and self.questItemsLeft(objective) > 0]

    def questWantsCollect(self, name):
        """True when a quest row needs this collect even though its own setting is off."""
        if time.time() - self.questCollectBackoff.get(name, 0) < 30 * 60:
            return False
        if name == "wind_shrine":
            return bool(self.pendingQuestObjectives("donate"))
        if name in ("memory_match", "mega_memory_match", "extreme_memory_match"):
            return bool(self.pendingQuestObjectives("pairs"))
        return False

    def backOffFailedQuestCollect(self, name):
        """A collect only a quest asked for that left its cooldown unsaved did not happen; leave it alone for half an hour."""
        if not self.setdat.get(name, False) and self.hasRespawned(name, self.collectCooldowns[name]):
            self.questCollectBackoff[name] = time.time()

    def memoryMatchRewards(self, mmType):
        """(high-priority, disabled) rewards for the solver on one board.

        Disabled is the global list plus the board's own list, and always applies, quest pairs included.
        High-priority only ranks what is not disabled, and is empty while a quest needs pairs so the solver
        matches as many as it can.
        """
        disabled = list(self.setdat.get("memory_match_disabled_rewards", [])) + list(self.setdat.get(f"memory_match_disabled_rewards_{mmType}", []))
        task = "collect_memory_match" if mmType == "normal" else f"collect_{mmType}_memory_match"
        drops = [action.split("_", 2)[2] for _, action in getattr(self, "questTaskWatchers", {}).get(task, ())
                 if action.startswith("loot_")]
        priority = [] if self.pendingQuestObjectives("pairs") else drops + list(self.setdat.get("memory_match_rewards", []))
        return priority, disabled

    def useQuestItems(self, moment):
        """Use the inventory items quests still need at this point of a run ('gather' or 'convert')."""
        for objective in self.pendingQuestObjectives("use"):
            name, _, when = QUEST_ITEMS[quest_item(objective)]
            if when != moment:
                continue
            used = 0
            for _ in range(self.questItemsLeft(objective)):
                if not self.useItem(name):
                    self.questItemShort[objective["id"]] = time.time()
                    break
                used += 1
            if used and objective["remaining"] is not None and hotbar_slot_for(self.setdat, name):
                self.questHotbarUses.setdefault(objective["id"], objective["remaining"])
            self.questItemUses[objective["id"]] = self.questItemUses.get(objective["id"], 0) + used
            if used:
                self.logger.webhook("", f"Used {used} {name} for {objective['giver'].title()}", "bright green",
                                    route_category="quests")

    def pendingJellyBeanRows(self):
        return [objective for objective in self.pendingQuestObjectives("use")
                if QUEST_ITEMS[quest_item(objective)][2] == "hub"]

    def shareJellyBeans(self):
        """One trip to a public Hive Hub server for every Jelly Bean row, using beans until each row is done."""
        rows = self.pendingJellyBeanRows()
        if not rows:
            return
        # Always public: a private server has nobody to share with.
        if not self.goToField("hive hub", usePrivateServer=False):
            # Leave these rows alone for a while instead of travelling again on the next pass.
            for objective in rows:
                self.questItemShort[objective["id"]] = time.time()
            if not is_stopped():
                self.logger.webhook("", "Could not reach the Hive Hub; returning to the main game", "red", "screen")
                self.rejoin(placeId=MAIN_GAME_PLACE_ID, claimHive=True)
            return
        outOfBeans = False
        # A long row (hundreds of beans) must not keep the macro in the hub for hours.
        deadline = time.time() + 15 * 60
        for row in rows:
            # Beans shared for one quest count for the others too, so look again before starting a row.
            objective = self.readQuestObjective(row)
            idle = 0
            while (objective and objective["status"] == "incomplete" and objective["remaining"] is not None and idle < 5
                   and time.time() < deadline and not is_stopped()):
                batch = max(1, min(15, objective["remaining"]))
                if hotbar_slot_for(self.setdat, QUEST_ITEMS["jellybean"][0]):
                    for _ in range(batch):
                        if not self.useItem(QUEST_ITEMS["jellybean"][0]):
                            break
                else:
                    # Find the beans once and use a batch, so each bean skips the inventory search.
                    with self.inventoryInteraction():
                        spot = self._findItemInInventory(QUEST_ITEMS["jellybean"][0])
                        if spot:
                            for _ in range(batch):
                                if not self.useItemInInventory(x=spot[0], y=spot[1], closeInventoryAfter=False):
                                    break
                        # The search opens the inventory and leaves it open when no beans were found.
                        self.toggleInventory("close")
                    if not spot:
                        outOfBeans = True
                        break
                time.sleep(2)
                before = objective["remaining"]
                objective = self.readQuestObjective(objective)
                if objective and objective["status"] == "incomplete":
                    idle = 0 if objective["remaining"] is not None and objective["remaining"] < before else idle + 1
            if outOfBeans:
                break
            # Nobody picked them up, the count could not be read or the time ran out: leave the row for later.
            if not objective or objective["status"] == "incomplete":
                self.questItemShort[row["id"]] = time.time()
        if outOfBeans:
            for objective in rows:
                self.questItemShort[objective["id"]] = time.time()
        if not is_stopped():
            self.rejoin(placeId=MAIN_GAME_PLACE_ID, claimHive=True)

    def readsBeesmasQuest(self, giver):
        """Whether this giver can hold a Beesmas quest beside their normal one right now."""
        on = game_data.BEESMAS_ON or bool(getattr(self, "setdat", {}).get("beesmas_override"))
        return on and any(title in BEESMAS_QUESTS for title in quest_data.get(giver, {}))

    def findQuest(self, questGiver, questScreens=None, keepQuestMenuOpen=False, logDetection=True, ocrCache=None,
                  beesmas=None, wholeList=True):
        """The rows left in the giver's quests: [] when one is ready to hand in, None when none was found.

        A giver can hold a normal and a Beesmas quest. beesmas=None reads both, True or False
        only that one, leaving what was last read of the other.
        wholeList=False: questScreens is only the part of the list on screen.
        """
        self.prepareQuestCards()
        if not hasattr(self, "questObservations"):
            self.questObservations = {}
        options = {"questScreens": questScreens, "keepQuestMenuOpen": keepQuestMenuOpen,
                   "logDetection": logDetection, "ocrCache": ocrCache}
        if not self.readsBeesmasQuest(questGiver):
            found = self.readQuestCard(questGiver, beesmas=None, wholeList=wholeList, **options)
            self.questCards[questGiver] = (found, None)
            return found
        if beesmas is None:
            return self.readBothQuestCards(questGiver, **options)

        others = [row for row in (self.questObservations.get(questGiver) or [])
                  if (row["title"] in BEESMAS_QUESTS) != beesmas]
        found = self.readQuestCard(questGiver, beesmas=beesmas, wholeList=wholeList, **options)
        read = (self.questObservations.get(questGiver) or []) if found is not None else []
        self.questObservations[questGiver] = (others + read if beesmas else read + others) or None
        return found

    def prepareQuestCards(self):
        if not hasattr(self, "declinedQuests"):
            self.questCards = getattr(self, "questCards", {})
            self.beesmasHandInFails = {}  # giver -> (tries, time of the last)
            self.declinedQuests = set()  # (giver, is the Beesmas one) left to the player for this run

    def needsQuestScan(self, giver):
        """Whether reading this giver live would have to search the whole list."""
        self.prepareQuestCards()
        return self.readsBeesmasQuest(giver) and not any(card is not None for card in self.questCards.get(giver, ()))

    def forgetQuestCards(self, giver):
        """A talk can give or take a card, so the next read looks for both again."""
        self.prepareQuestCards()
        self.questCards.pop(giver, None)

    def beesmasHandInDue(self, giver):
        tries, last = self.beesmasHandInFails.get(giver, (0, 0))
        return (giver, True) not in self.declinedQuests and (
            not tries or tries < BEESMAS_HAND_IN_TRIES and time.time() - last >= BEESMAS_HAND_IN_WAIT)

    def beesmasHandInWaiting(self, giver):
        """A finished quest that is not to be taken back to its giver yet, or at all."""
        self.prepareQuestCards()
        normal, beesmas = self.questCards.get(giver, (None, None))
        return (beesmas == [] and not self.beesmasHandInDue(giver)) or (normal == [] and (giver, False) in self.declinedQuests)

    def noteBeesmasHandIn(self, giver):
        """Count the visit that just ended against a finished Beesmas quest that is still there."""
        if self.questCards.get(giver, (None, None))[1] == [] and self.beesmasHandInDue(giver):
            self.beesmasHandInFails[giver] = (self.beesmasHandInFails.get(giver, (0, 0))[0] + 1, time.time())

    def setAsideDeclinedQuest(self, giver):
        """After a declined hand-in, leave only the quest that asked, when the log shows which one it was."""
        self.prepareQuestCards()
        if not self.readsBeesmasQuest(giver) or any((giver, card) in self.declinedQuests for card in (False, True)):
            return False
        self.forgetQuestCards(giver)
        self.findQuest(giver, logDetection=False)
        normal, beesmas = self.questCards.get(giver, (None, None))
        if beesmas == [] and normal:
            self.declinedQuests.add((giver, True))
        elif normal == [] and beesmas:
            self.declinedQuests.add((giver, False))
        else:
            return False
        rows = [row for row in (self.questObservations.get(giver) or [])
                if (giver, row["title"] in BEESMAS_QUESTS) not in self.declinedQuests]
        self.questObservations[giver] = rows or None
        return True

    def readBothQuestCards(self, questGiver, questScreens, keepQuestMenuOpen, logDetection, ocrCache):
        live = questScreens is None
        previous = self.questObservations.get(questGiver)
        found, rows, titles = [None, None], [], []

        def readCard(beesmas, **options):
            self.questObservations[questGiver] = None
            self.questCardSeen = False
            result = self.readQuestCard(questGiver, logDetection=logDetection, beesmas=beesmas, **options)
            found[beesmas] = result
            if result is not None:
                rows.extend(self.questObservations.get(questGiver) or [])
                titles.append(self._last_quest_title[questGiver])
            return result

        # Only a successful full read can supply the next pass with known cards.
        known = self.questCards.pop(questGiver, ())
        present = [index for index, card in enumerate(known) if card is not None]
        if live and present:
            for card in present:
                if is_stopped():
                    return None
                if readCard(bool(card), keepQuestMenuOpen=keepQuestMenuOpen or card != present[-1]) is None:
                    # A card moved. Discard the partial result and search for both.
                    found, rows, titles = [None, None], [], []
                    break

        if not titles:
            if live:
                if is_stopped():
                    return None
                self.closeQuestMenu()
                questScreens = self.captureQuestScreenshots(keepOpen=keepQuestMenuOpen)
            if ocrCache is None:
                ocrCache = {}
            for beesmas in (False, True):
                if is_stopped():
                    return None
                result = readCard(beesmas, questScreens=questScreens, ocrCache=ocrCache)
                if result is None and self.questCardSeen:
                    if not live:
                        self.questObservations[questGiver] = previous
                        return None
                    readCard(beesmas, keepQuestMenuOpen=keepQuestMenuOpen)
        if is_stopped():
            return None

        if titles:
            self._last_quest_title[questGiver] = titles[0]
        self.questCards[questGiver] = tuple(found)
        rows = [row for row in rows if (questGiver, row["title"] in BEESMAS_QUESTS) not in self.declinedQuests]
        self.questObservations[questGiver] = (rows or None) if titles or live else previous
        # A row the read missed says nothing about whether the last hand-in worked
        if any(row["title"] in BEESMAS_QUESTS and row["status"] == "incomplete" for row in rows):
            self.beesmasHandInFails.pop(questGiver, None)
        pending = self.pendingQuestRows(questGiver)

        if live and keepQuestMenuOpen and self.questMenuOpen:
            step = self.questGiverSteps.get(questGiver if found[0] is not None else (questGiver, True))
            if pending is None:
                # As a read of one card does: the menu closes when nothing was found
                self.toggleQuest()
                self.moveMouseToDefault()
            elif step is not None:
                mouse.moveTo(self.robloxWindow.mx+(312), self.robloxWindow.my+(200))
                self.scrollQuestListTo(step)
                self.moveMouseToDefault()
        return pending

    def pendingQuestRows(self, questGiver):
        """What findQuest returns for the two quests last read from this giver."""
        normal, beesmas = (None if (questGiver, card) in self.declinedQuests else rows
                           for card, rows in enumerate(self.questCards[questGiver]))
        # A finished Beesmas quest that just failed to hand in does not send us straight back
        if normal == [] or (beesmas == [] and self.beesmasHandInDue(questGiver)):
            return []
        return list(dict.fromkeys((normal or []) + (beesmas or []))) or None

    def talkUntilBothQuestsSettled(self, questGiver):
        """One talk may hand in or give only one of two quests: read the log and talk again while it helps.

        False when a hand-in asked for items and was declined.
        """
        before = None
        for _ in range(3):
            self.forgetQuestCards(questGiver)
            self.findQuest(questGiver, logDetection=False)
            cards = getattr(self, "questCards", {}).get(questGiver)
            # Nothing ready or missing, or the last talk changed nothing
            if is_stopped() or cards is None or cards == before or not (None in cards or [] in cards):
                break
            before = cards
            if wait_while_paused() or is_stopped():
                break
            self.keyboard.press("e")
            if self.clickdialog() is False or is_stopped():
                break
            sleep(1)
            if self.handInDeclined(questGiver):
                return False
        return True

    def readQuestObjective(self, objective):
        """Re-read the quest log and return this row as it now stands, or None if it couldn't be read."""
        self.findQuest(objective["giver"], logDetection=False, beesmas=objective["title"] in BEESMAS_QUESTS)
        return next((row for row in (self.questObservations.get(objective["giver"]) or [])
                     if row["id"] == objective["id"]), None)

    def readWatchedQuestObjective(self, objective, reposition=False):
        previous = self.questObservations.get(objective["giver"]) or []
        if reposition:
            # findQuest scrolls the open panel back to this giver's quest.
            found = self.findQuest(objective["giver"], keepQuestMenuOpen=True, logDetection=False,
                                   beesmas=objective["title"] in BEESMAS_QUESTS)
            if not is_stopped():
                if found is None:
                    # It closed the panel; the watch keeps reading, so open it again.
                    self.toggleQuest()
                self.moveMouseToDefault()
        else:
            found = self.findQuest(objective["giver"], questScreens=[self.captureQuestWatchScreen()], logDetection=False,
                                   wholeList=False, beesmas=objective["title"] in BEESMAS_QUESTS)
        if found is None:
            self.questObservations[objective["giver"]] = [{**row, "status": "unknown"} for row in previous]
            return "unknown"
        observed = next((row for row in (self.questObservations.get(objective["giver"]) or [])
                         if row["id"] == objective["id"]), None)
        return observed["status"] if observed else "unknown"

    def startQuestTaskWatch(self, taskKey):
        """Open and publish the quest tied to a non-gather quest task."""
        if not self.setdat.get("quest_progress_watch", False):
            return None

        normalizedTask = str(taskKey).replace("-", "_").replace(" ", "_").strip().lower()
        watchers = (getattr(self, "questTaskWatchers", {}) or {}).get(normalizedTask, [])
        if not watchers:
            return None

        completedObjectives = self.completedQuestWatchObjectives
        for questGiver, objective in watchers:
            identity = (normalizedTask, questGiver, objective)
            if identity in completedObjectives:
                continue

            try:
                visibleObjectives = self.findQuest(
                    questGiver,
                    keepQuestMenuOpen=True,
                    logDetection=False,
                )
                if visibleObjectives is None:
                    # findQuest closes the menu when the quest cannot be located.
                    return None
                rows = [row for row in (self.questObservations.get(questGiver) or []) if row["action"] == objective]
                if rows and all(row["status"] == "complete" for row in rows):
                    self.toggleQuest()
                    self.moveMouseToDefault()
                    completedObjectives.add(identity)
                    continue
                watchedObjective = next((row for row in rows if row["status"] != "complete"
                                         and row["id"] not in self.deferredQuestObjectives), None)
                if watchedObjective is None:
                    self.toggleQuest()
                    self.moveMouseToDefault()
                    continue

                if watchedObjective["title"] in BEESMAS_QUESTS:
                    # The menu was left at the normal quest
                    self.readWatchedQuestObjective(watchedObjective, reposition=True)
                startedAt = time.time()
                report = self.createLiveQuestProgressReport() if self.liveQuestProgressReportEnabled() else None
                if report:
                    report.start(
                        questGiver,
                        objective,
                        lambda: time.time() - startedAt,
                        lambda: self.run is not None and self.run.value == 6,
                        activity="Quest Progress",
                    )
                self.moveMouseToDefault()
                self.logger.webhook(
                    "Live Quest Progress",
                    f"Watching {questGiver.title()}: {objective.replace('_', ' ').title()}",
                    "light blue",
                )
                return {
                    "task": normalizedTask,
                    "quest_giver": questGiver,
                    "objective": objective,
                    "watched_objective": watchedObjective,
                    "report": report,
                }
            except InterruptRequested:
                raise
            except Exception:
                terminal.exception("Could not start watching a quest")
                if self.questMenuOpen and not is_stopped():
                    self.toggleQuest()
                    self.moveMouseToDefault()
                return None

        self.completedQuestWatchTasks.add(normalizedTask)
        return {"skip_task": True, "task": normalizedTask}

    def markQuestTaskWatchCompleted(self, context):
        """Mark one objective done and skip the task only when no quest still needs it."""
        taskKey = context["task"]
        identity = (taskKey, context["quest_giver"], context["objective"])
        self.completedQuestWatchObjectives.add(identity)
        watchers = (getattr(self, "questTaskWatchers", {}) or {}).get(taskKey, [])
        allComplete = bool(watchers) and all(
            (taskKey, questGiver, objective) in self.completedQuestWatchObjectives
            for questGiver, objective in watchers
        )
        if allComplete:
            self.completedQuestWatchTasks.add(taskKey)
            self.logger.webhook(
                "Quest Task Complete",
                f"Skipping remaining {taskKey.replace('_', ' ').title()} runs; no watched quest still needs them.",
                "light green",
                "screen",
                route_category="quests",
            )
        else:
            self.logger.webhook(
                "Quest Objective Complete",
                f"{context['quest_giver'].title()} no longer needs {taskKey.replace('_', ' ').title()}; continuing for another active quest.",
                "light green",
                route_category="quests",
            )

    def finishQuestTaskWatch(self, context, checkCompletion=True):
        """Close a task watcher and report whether its objective just completed."""
        if not context:
            return False

        report = context.get("report")
        if report:
            report.stop()

        # A reset can close the panel under the watcher, so trust the tracked state.
        completed = False
        try:
            if checkCompletion and self.questMenuOpen:
                time.sleep(0.5)
                completed = self.readWatchedQuestObjective(context["watched_objective"]) == "complete"
        except InterruptRequested:
            raise
        except Exception:
            terminal.exception("Could not check a watched quest")
        finally:
            if not is_stopped():
                if self.questMenuOpen:
                    self.toggleQuest()
                self.moveMouseToDefault()

        return completed

    def toggleQuest(self):
        #click quest icon
        mouse.moveTo(self.robloxWindow.mx+(80), self.robloxWindow.my+(113))
        time.sleep(0.1)
        mouse.moveBy(0,3)
        time.sleep(0.1)
        mouse.click()
        # The scroll position is only known while the menu stays open.
        self.questMenuOpen = not self.questMenuOpen
        self.questMenuStep = None
        self.questGiverSteps = {}
        time.sleep(0.3)
        mouse.moveTo(self.robloxWindow.mx+(312), self.robloxWindow.my+(200))
        mouse.click()

    def closeQuestMenu(self):
        """Close a quest menu a scan or watcher left open, from whatever tab state it is in."""
        if self.questMenuOpen:
            self.toggleInventory("open")
            self.questMenuOpen = True  # the panel is still up until the second click lands
            self.toggleInventory("close")

    def captureQuestScreenshots(self, maxScreens=150, keepOpen=False):
        """
        Capture the quest list from top to bottom once.
        Returned RGBA screenshots can be reused by findQuest for multiple
        quest givers without reopening and rescrolling the quest UI.
        keepOpen leaves the menu open at the bottom of the list for the work that follows.
        """
        self.toggleInventory("close")
        if is_stopped():
            return []
        # Loaded here so the text models don't first download on the scan's worker, and so a
        # failed load can't leave the quest menu open.
        ocr.loadOcrEngine()
        self.toggleQuest()

        self._scrollQuestsToTop()

        sleep(0.4)
        screens = []
        step = 0
        self.questNotch, self.questMostNotches = None, 1  # measured again by the first scrolls of every scan
        self.questScanSteps = []  # how many pixels down the list each screen was taken
        # Read each screen while the scan carries on, so findQuest finds the text waiting
        self.questReads = {}  # id(screen) -> (screen, its read); holding the screen keeps its id from being reused
        reader = ThreadPoolExecutor(max_workers=1)
        try:
            screen = screenshotQuest(self.robloxWindow)
            for _ in range(maxScreens):
                if is_stopped():
                    break
                screens.append(screen)
                self.questScanSteps.append(step)
                self.questReads[id(screen)] = (screen, reader.submit(self.readQuestTitles, screen))
                screen, moved = self.scrollQuestList(screen, self.questScrollStep(screen))
                if not moved:
                    break
                step += moved
        finally:
            # Reading on past the scan would only compete with the work that follows
            for _, read in self.questReads.values():
                read.cancel()
            reader.shutdown(wait=False)

        if is_stopped():
            return screens
        if keepOpen:
            self.questMenuStep = step
        else:
            self.toggleQuest()
        self.moveMouseToDefault()
        return screens

    def scrollQuestList(self, screen, notches):
        """Scroll the quest list down by a number of notches, or up when negative, and wait until it rests.
        screen: the list before the scroll. Returns the list after it and how many pixels down it moved,
        which is 0 at the end of the list and when the macro is stopped."""
        direction = 1 if notches > 0 else -1
        before = last = listText(screen)
        scrolled = moved = 0
        # Movement left over from a scroll that was still gliding would count as this one's
        restedBefore, self.questListRested = getattr(self, "questListRested", True), False
        # The game can miss a scroll, so the list has only ended when one more notch doesn't move it either
        for retry in (False, True):
            turns = 1 if retry else abs(notches)
            for left in range(turns, 0, -1):
                if wait_while_paused():
                    return screen, 0
                # One event per notch: an app can scale a single event of several notches differently
                mouse.scroll(-direction, left == 1)
            scrolled += turns
            # The list glides to its place, and a screenshot can still show it from before the scroll.
            # It rests once two in a row match. If it moved less than it should have, it is at its end
            # or the screenshots are behind, so a few more have to match. One that hasn't moved at all
            # gets the whole wait, before the retry and after it: the game can stop drawing for a moment.
            matches, rested = 0, False
            for _ in range(25 if retry else 20):
                if is_stopped():
                    return screen, 0
                time.sleep(0.04)
                screen = screenshotQuest(self.robloxWindow)
                text = listText(screen)
                matches = 0 if listShift(*(last, text)[::direction]) else matches + 1
                last = text
                moved = listShift(*(before, text)[::direction])
                rested = matches >= 3 or matches and moved > 0.75 * scrolled * (self.questNotch or 0)
                if rested and moved:
                    break
            if moved:
                self.questListRested = rested
                if rested and restedBefore:  # a list that was still gliding doesn't tell how far a notch goes
                    self.questNotch = max(self.questNotch or 0, moved / scrolled)
                    # One scroll can measure short, so don't trust it with a much longer one right away
                    self.questMostNotches = min(8, max(self.questMostNotches, 2 * abs(notches)))
                break
        else:
            self.questListRested = rested
        return screen, moved * direction

    def scrollQuestListTo(self, step):
        """Scroll to a place in the list, in pixels from its top. Each scroll is measured on the screen:
        counting notches instead drifts further off the longer the list is."""
        screen = screenshotQuest(self.robloxWindow)
        closest, misses = None, 0
        for _ in range(150):
            distance = step - self.questMenuStep
            if is_stopped() or abs(distance) <= (self.questNotch or 0) / 2:
                return
            # A late screenshot makes a scroll go too far, and the way back can go too far as well.
            # Two in a row that get no closer would go on like that, so stay near the place instead.
            if closest is None or abs(distance) < closest:
                closest, misses = abs(distance), 0
            else:
                misses += 1
                if misses == 2:
                    return
            most = self.questScrollStep(screen)
            notches = round(distance / self.questNotch) if self.questNotch else distance
            screen, moved = self.scrollQuestList(screen, max(-most, min(most, notches)))
            if not moved:
                return
            self.questMenuStep += moved

    def questScrollStep(self, screen):
        """How many notches to scroll so that every title and row is whole on at least one screen."""
        if self.questNotch is None:
            return 1
        logHeight = findLogEnd(cv2.cvtColor(np.array(screen), cv2.COLOR_RGBA2BGR)) or 0
        return max(1, min(self.questMostNotches, int(0.4 * logHeight / self.questNotch)))

    def readQuestTitles(self, screen):
        """The text of the title bars on a quest screen. Reading only those takes a small part of the
        time the whole screen does, and a bar that was read before is not read again."""
        bars = findTitleBars(cv2.cvtColor(np.array(screen), cv2.COLOR_RGBA2BGR))
        if not hasattr(self, "questTitleReads"):
            self.questTitleReads = {}  # title bar pixels -> what was read from them
        if not bars and (bars is None or not self.questTitleReads):
            return ocr.ocrRead(screen)  # the log's colors are not recognised here, so look for titles everywhere
        found = []
        for top, bottom in bars:
            bar = screen.crop((0, top, screen.width, bottom))
            key = bar.tobytes()
            lines = self.questTitleReads.get(key)
            if lines is None:
                lines = [(box, line) for box, line in ocr.ocrRead(bar) if line[0]]
                if lines:
                    if len(self.questTitleReads) >= 100:
                        self.questTitleReads.clear()
                    self.questTitleReads[key] = lines
            found += [([(x, y + top) for x, y in box], line) for box, line in lines]
        return found

    def readQuestScreen(self, screen):
        """The titles on a quest screen, from the scan's background read if that one was started."""
        _, read = getattr(self, "questReads", {}).pop(id(screen), (None, None))
        return self.readQuestTitles(screen) if read is None or read.cancelled() else read.result()

    def _scrollQuestsToTop(self):
        """Scroll until the quest list stops moving. Returns False if a stop was requested first."""
        last, still = None, 0
        for _ in range(200):
            if is_stopped():
                return False
            mouse.scroll(100)
            sleep(0.08)
            text = listText(screenshotQuest(self.robloxWindow))
            still = still + 1 if last is not None and not listShift(text, last) else 0
            last = text
            # A run of near-identical rows can look unchanged for one scroll, and the game can stop
            # drawing for a moment, so the list has to stay in place for about a second
            if still == 12:
                break
        return True

    def captureQuestWatchScreen(self):
        """Capture the visible quest section without scrolling or toggling its UI."""
        screenshotHeight = max(1, self.robloxWindow.mh - 150)
        return mssScreenshotPillowRGBA(
            self.robloxWindow.mx,
            self.robloxWindow.my + 150,
            300,
            screenshotHeight,
        )

    def readQuestCard(self, questGiver, questScreens=None, keepQuestMenuOpen=False, logDetection=True,
                      ocrCache=None, beesmas=False, wholeList=True):
        """Read one quest card of the giver's: their Beesmas quest, or their normal one.

        beesmas=None, for a giver who has only one card now: the normal one, or a Beesmas one when there is no other.
        """
        if not hasattr(self, "beesmasOnlyGivers"):
            self.beesmasOnlyGivers = set()  # givers whose only card, at the last whole search, was the Beesmas one
        seasonal = BEESMAS_LINE_QUESTS if beesmas is None else BEESMAS_QUESTS
        usedBeesmas = False
        stepKey = (questGiver, True) if beesmas else questGiver
        if not hasattr(self, "questObservations"):
            self.questObservations = {}
        # A captured-screen read is passive: wiping the observation here throws away
        # the live read handleQuest just recorded, so runQuestGathers loses the quest
        # and loops back to the hive forever.
        if questScreens is None:
            self.questObservations[questGiver] = None
        # Lines that name the giver but are no quest of theirs that is read
        questTitleBlacklistedPhrases = {
            "polar bear": ["beesmas", "feast", "beesmas feast"],
            "bucko bee": ["snow machine"],
            "riley bee": ["honeyday", "honeyday candles"],
            "honey bee": ["honey wr", "sticker"],
            "brown bear": ["stockings"],
            "black bear": ["honey wreath"],
            "panda bear": ["ornament"],
            "science bear": ["ornament"],
            "mother bear": ["gingerbread house", "ornament"],
            "onett": ["lid art", "ornament"],
            "spirit bear": ["galentine", "ornament"]
        }

        def parseBrownBearTitleObjectives(titleText):
            text = self.convertCyrillic(titleText.lower())
            text = re.sub(r"^.*brown\s+bear[:\-\s]*", "", text).strip()

            abbrevToField = {
                "sun": "sunflower",
                "dand": "dandelion",
                "mush": "mushroom",
                "bluf": "blue flower",
                "clov": "clover",
                "clove": "clover",
                "bamb": "bamboo",
                "spide": "spider",
                "straw": "strawberry",
                "pinap": "pineapple",
                "stump": "stump",
                "cact": "cactus",
                "pump": "pumpkin",
                "pine": "pine tree",
                "rose": "rose",
                "mount": "mountain top",
                "coco": "coconut",
                "pepp": "pepper"
            }
            colorTokens = {"white", "blue", "red"}

            objectives = []
            for token in [t for t in re.split(r"[^a-z]+", text) if t]:
                if token in colorTokens:
                    objective = f"pollen_{token}"
                else:
                    field = abbrevToField.get(token)
                    if not field:
                        continue
                    objective = f"gather_{field}"
                if objective not in objectives:
                    objectives.append(objective)

            return objectives

        def findQuestSectionEnd(scanScreen, minOffset=0):
            """
            Return the y offset where the current quest card ends.
            The quest menu uses a full-width blue-gray divider before the next
            quest, followed by the pale title bar. Treat either as a hard stop
            so objective OCR cannot bleed into the next quest.
            """
            if scanScreen is None or scanScreen.size == 0:
                return None

            height = scanScreen.shape[0]
            minOffset = max(0, min(int(minOffset), height))
            minBandHeight = max(6, int(8*self.robloxWindow.multi))
            titleTargetColor = np.array([247, 240, 229], dtype=np.int16)
            titleTolerance = 5
            rows = scanScreen[minOffset:, :, :3].astype(np.int16)
            if rows.size == 0:
                return None

            titleMask = np.all(np.abs(rows - titleTargetColor) <= titleTolerance, axis=2)
            # Beesmas quests have a green title bar
            titleMask |= np.all(np.abs(rows - BEESMAS_TITLE_BGR) <= titleTolerance, axis=2)
            titleFractions = np.mean(titleMask, axis=1)

            rowMeans = np.mean(rows, axis=1)
            rowStds = np.mean(np.std(rows, axis=1), axis=1)
            rowChannelSpread = np.max(rowMeans, axis=1) - np.min(rowMeans, axis=1)
            rowBrightness = np.mean(rowMeans, axis=1)
            rowMax = np.max(rowMeans, axis=1)
            rowMin = np.min(rowMeans, axis=1)

            # Blue-gray separator bars are broad, fairly flat rows. Objective
            # backgrounds are also broad rows, so exclude strongly red/green
            # regions before accepting a gray divider.
            blue, green, red = rowMeans[:, 0], rowMeans[:, 1], rowMeans[:, 2]
            stronglyGreen = (green > red + 35) & (green > blue + 35)
            stronglyRed = (red > green + 35) & (red > blue + 35)
            grayBarRows = (
                (rowStds < 28) &
                (rowChannelSpread < 75) &
                (rowBrightness > 75) &
                (rowBrightness < 230) &
                (rowMax - rowMin > 8) &
                ~stronglyGreen &
                ~stronglyRed
            )
            titleRows = titleFractions > 0.45

            def findRuns(mask):
                runs = []
                runStart = None
                for idx, value in enumerate(mask):
                    if value and runStart is None:
                        runStart = idx
                    elif not value and runStart is not None:
                        if idx - runStart >= minBandHeight:
                            runs.append((runStart, idx))
                        runStart = None
                if runStart is not None and len(mask) - runStart >= minBandHeight:
                    runs.append((runStart, len(mask)))
                return runs

            titleRuns = findRuns(titleRows)
            directTitleBoundary = titleRuns[0][0] if titleRuns else None

            grayBoundary = None
            titleLookahead = max(minBandHeight, int(80*self.robloxWindow.multi))
            for grayStart, grayEnd in findRuns(grayBarRows):
                lookaheadEnd = min(len(titleRows), grayEnd + titleLookahead)
                titleRunsAfterGray = findRuns(titleRows[grayEnd:lookaheadEnd])
                if not titleRunsAfterGray:
                    continue

                titleStart = grayEnd + titleRunsAfterGray[0][0]
                betweenRows = rows[grayEnd:titleStart, :, :]
                if betweenRows.size:
                    blue, green, red = betweenRows[:, :, 0], betweenRows[:, :, 1], betweenRows[:, :, 2]
                    objectiveMask = (
                        ((green > 120) & (green > red + 20) & (green > blue + 20)) |
                        ((red > 120) & (red > green + 20) & (red > blue + 20))
                    )
                    objectiveRowsBetween = np.mean(objectiveMask, axis=1) > 0.30
                    if np.any(objectiveRowsBetween):
                        continue

                grayBoundary = grayStart
                break

            candidates = [x for x in (grayBoundary, directTitleBoundary) if x is not None]
            return minOffset + min(candidates) if candidates else None

        def regionHasIncompleteRed(region):
            if region is None or region.size == 0:
                return False

            rows = region[:, :, :3].astype(np.int16)
            blue, green, red = rows[:, :, 0], rows[:, :, 1], rows[:, :, 2]
            redMask = (red > 120) & (red > green + 20) & (red > blue + 20) & ~beesmasCardBody(rows)
            redScore = float(np.mean(redMask))
            redRows = np.mean(redMask, axis=1)
            redCols = np.mean(redMask, axis=0)

            edgeWidth = max(8, int(24*self.robloxWindow.multi))
            leftEdge = redMask[:, :edgeWidth]
            rightEdge = redMask[:, max(0, redMask.shape[1] - edgeWidth):]
            edgeScore = max(float(np.mean(leftEdge)), float(np.mean(rightEdge)))

            return (
                redScore > 0.012 or
                np.any(redRows > 0.06) or
                np.any(redCols > 0.35) or
                edgeScore > 0.015
            )

        def detectObjectivePanels(scanScreen, minPanelHeight=max(18, int(28*self.robloxWindow.multi))):
            """Find objective rows by their red/green background panels."""
            if scanScreen is None or scanScreen.size == 0:
                return []

            rows = scanScreen[:, :, :3].astype(np.int16)
            blue, green, red = rows[:, :, 0], rows[:, :, 1], rows[:, :, 2]
            greenMask = (green > 120) & (green > red + 20) & (green > blue + 20)
            redMask = (red > 120) & (red > green + 20) & (red > blue + 20) & ~beesmasCardBody(rows)
            greenFractions = np.mean(greenMask, axis=1)
            redFractions = np.mean(redMask, axis=1)

            panelRows = (greenFractions > 0.30) | (redFractions > 0.30)
            maxGap = 1

            runs = []
            runStart = None
            gap = 0
            for row, isPanel in enumerate(panelRows):
                if isPanel:
                    if runStart is None:
                        runStart = row
                    gap = 0
                elif runStart is not None:
                    gap += 1
                    if gap > maxGap:
                        runEnd = row - gap + 1
                        if runEnd - runStart >= minPanelHeight:
                            runs.append((runStart, runEnd))
                        runStart = None
                        gap = 0
            if runStart is not None and len(panelRows) - runStart >= minPanelHeight:
                runs.append((runStart, len(panelRows)))

            panels = []
            for y1, y2 in runs:
                region = scanScreen[y1:y2, :, :3]
                status = "incomplete" if regionHasIncompleteRed(region) else "complete"
                panels.append({
                    "y": y1,
                    "bbox": (0, y1, scanScreen.shape[1], y2 - y1),
                    "status": status,
                })
            return panels

        def extractQuestObjectiveChunks(screen, questTitleYPos, readChunks=True):
            screenBgr = cv2.cvtColor(np.array(screen), cv2.COLOR_RGBA2BGR)
            screenCropped = screenBgr[questTitleYPos:, :]

            def findTitleBarColor(scanScreen, maxHeight):
                scan = scanScreen[:maxHeight, :]
                if scan.size == 0:
                    return None
                bestStd = None
                bestMean = None
                for row in range(scan.shape[0]):
                    rowPixels = scan[row]
                    rowStd = float(np.std(rowPixels, axis=0).mean())
                    if bestStd is None or rowStd < bestStd:
                        bestStd = rowStd
                        bestMean = np.mean(rowPixels, axis=0)
                return [int(c) for c in bestMean]

            cropTargetColor = [247, 240, 229]
            cropColorTolerance = 3
            lower = np.array([c - cropColorTolerance for c in cropTargetColor], dtype=np.uint8)
            upper = np.array([c + cropColorTolerance for c in cropTargetColor], dtype=np.uint8)

            cropMask = cv2.inRange(screenCropped, lower, upper)
            cropRows = np.any(cropMask > 0, axis=1)
            startIndex = None
            endIndex = 0

            maxHeight = 20*self.robloxWindow.multi
            for i, hasColor in enumerate(cropRows):
                if i > maxHeight and startIndex is None:
                    break
                if hasColor and startIndex is None:
                    startIndex = i
                elif not hasColor and startIndex is not None:
                    endIndex = i
                    break

            if startIndex is None:
                # Fallback to a dynamically sampled title bar color.
                dynamicColor = findTitleBarColor(screenCropped, int(40*self.robloxWindow.multi))
                if dynamicColor:
                    cropColorTolerance = 6
                    lower = np.array([c - cropColorTolerance for c in dynamicColor], dtype=np.uint8)
                    upper = np.array([c + cropColorTolerance for c in dynamicColor], dtype=np.uint8)
                    cropMask = cv2.inRange(screenCropped, lower, upper)
                    cropRows = np.any(cropMask > 0, axis=1)
                    for i, hasColor in enumerate(cropRows):
                        if i > maxHeight and startIndex is None:
                            break
                        if hasColor and startIndex is None:
                            startIndex = i
                        elif not hasColor and startIndex is not None:
                            endIndex = i
                            break

            if endIndex:
                screenCropped = screenCropped[endIndex:, :]

            titleHeight = endIndex if endIndex else int(40*self.robloxWindow.multi)
            titleScreen = screenBgr[questTitleYPos:questTitleYPos+titleHeight, :]

            parseScreen = screenCropped
            displayScreen = screenCropped
            sectionEnd = findQuestSectionEnd(screenCropped, 20*self.robloxWindow.multi)
            if sectionEnd:
                parseScreen = screenCropped[:sectionEnd, :]
            parseScreen = parseScreen[:findLogEnd(parseScreen), :]

            if not readChunks:
                return titleScreen, displayScreen, parseScreen, [], bool(sectionEnd)

            screenGray = cv2.cvtColor(parseScreen, cv2.COLOR_BGR2GRAY)
            img = cv2.inRange(screenGray, 0, 50)
            img = cv2.GaussianBlur(img, (5, 5), 0)

            kernelSize = 10 if self.robloxWindow.isRetina else 7
            kernel = np.ones((kernelSize, kernelSize), np.uint8)
            img = cv2.dilate(img, kernel, iterations=1)

            contours, _ = cv2.findContours(img, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

            minArea = 4000*self.robloxWindow.multi
            maxArea = 40000*self.robloxWindow.multi
            maxHeight = 75*self.robloxWindow.multi

            chunks = []
            for contour in contours:
                x, y, w, h = cv2.boundingRect(contour)
                area = w*h
                if area < minArea or area > maxArea or h > maxHeight:
                    continue

                textImg = Image.fromarray(parseScreen[y:y+h, x:x+w])
                textChunk = []
                for line in ocr.ocrRead(textImg, bgr=True):
                    textChunk.append(self.convertCyrillic(line[1][0].strip().lower()))
                textChunk = ' '.join(textChunk).strip()
                if textChunk:
                    chunks.append({"y": y, "text": textChunk, "bbox": (x, y, w, h)})

            chunks.sort(key=lambda item: item["y"])
            return titleScreen, displayScreen, parseScreen, chunks, bool(sectionEnd)

        #sanity check
        if questGiver not in QUEST_GIVERS:
            raise Exception(f"Unknown Quest Giver: {questGiver}")
        
        # What the title search read, so a miss can say how close it came.
        titleSearch = {"lines": 0, "score": 0.0, "text": ""}

        seasonalName = next((title.split("'s ", 1)[1] for title in quest_data.get(questGiver, {})
                             if title in seasonal), None)
        hasBeesmasQuest = seasonalName is not None

        def isEventTitle(line):
            return any(readsAs(line, phrase) for phrase in questTitleBlacklistedPhrases.get(questGiver, []))

        def isBeesmasTitle(line):
            title = line.split(":", 1)[1].strip() if ":" in line else line
            return (hasBeesmasQuest and len(title) >= len(seasonalName)
                    and fuzzywuzzy.fuzz.partial_ratio(seasonalName, title) >= 75)

        def isExcludedTitle(line):
            """A line that names the giver but is no title of the card being read."""
            phrased = isEventTitle(line)
            if beesmas is None:
                return phrased
            if isBeesmasTitle(line):
                return False
            # A Beesmas title cut too short to be told is no normal quest either
            return phrased or (hasBeesmasQuest and isCutSeasonalTitle(questGiver, line))

        def ocrQuestTitleFromScreen(screen):
            """The best title match on the screen for the giver's normal card, then for their Beesmas one."""
            bestMatches = [None, None]

            def keepMatch(score, line, bbox):
                kind = int(isBeesmasTitle(line))
                if bestMatches[kind] is None or score > bestMatches[kind][0]:
                    bestMatches[kind] = (score, line, int(min(point[1] for point in bbox)))
            questTitleNoise = ["talk", "complete", "compete", "competer", "collect", "field", "pollen", "tokens", "defeat", "catch"]
            observations = []
            cacheKey = id(screen)
            if ocrCache is not None and not manageQuestUi and cacheKey in ocrCache:
                ocrResults = ocrCache[cacheKey]
            else:
                ocrResults = list(self.readQuestScreen(screen))
                if ocrCache is not None and not manageQuestUi:
                    ocrCache[cacheKey] = ocrResults
            for bbox, (text, _conf) in ocrResults:
                line = self.convertCyrillic(text.lower().strip())
                if not line:
                    continue
                observations.append((bbox, line))
                titleSearch["lines"] += 1
            # A short title can come back as two boxes on one row, e.g. "QR" and "Quest", so the
            # row is read as a title too, without counting it as a line the search read.
            rows = []
            for bbox, line in sorted(observations, key=lambda item: min(point[1] for point in item[0])):
                top = min(point[1] for point in bbox)
                bottom = max(point[1] for point in bbox)
                center = (top + bottom) / 2
                for row in rows:
                    if abs(center - row["center"]) <= 0.5 * min(bottom - top, row["height"]):
                        row["boxes"].append((min(point[0] for point in bbox), bbox, line))
                        break
                else:
                    rows.append({"center": center, "height": bottom - top, "boxes": [(min(point[0] for point in bbox), bbox, line)]})
            lines = []
            for row in rows:
                if len(row["boxes"]) < 2:
                    continue
                row["boxes"].sort(key=lambda item: item[0])
                mergedBbox = [point for _x, bbox, _line in row["boxes"] for point in bbox]
                mergedLine = " ".join(line for _x, _bbox, line in row["boxes"])
                lines.append((mergedBbox, mergedLine))
                if isBeesmasTitle(mergedLine) or isExcludedTitle(mergedLine):
                    # "Black Bear's" is no quest of the giver's own when "Honey Wreath" is next to it
                    halves = [(bbox, line) for _x, bbox, line in row["boxes"]]
                    observations = [observation for observation in observations if observation not in halves]
            # Whole rows first: "Bucko Bee:" on its own scores as well as "Bucko Bee: Medley" but names no quest.
            for bbox, line in lines + observations:
                shortTitles = quest_data[questGiver] if questGiver in FIXED_LINE_GIVERS or questGiver == "black bear" else []
                # Honey Bee's Beesmas title may show without their name; Black Bear's cut off does not start with "h"
                if questGiver == "honey bee" and beesmas is not None and line.startswith("h"):
                    shortTitles = ["honey wreath", "honey bee's honey wreath"]
                if shortTitles and questGiver not in line:
                    # A short title loses too much to one misread character, so it may have one.
                    score = 0.0
                    accepted = False
                    for title in shortTitles:
                        if beesmas is None and title in BEESMAS_QUESTS and title not in seasonal:
                            continue  # not read out of season, so it must not pick the line either
                        ratio = SequenceMatcher(None, line, title).ratio()
                        score = max(score, ratio)
                        if ratio >= min(0.9, (len(title) - 1) / len(title)):
                            accepted = True
                    if score > titleSearch["score"]:
                        titleSearch.update(score=score, text=line)
                    # Too cut off to be told, Honey Bee's line would pass for their Honey Hunt
                    if accepted and (questGiver != "honey bee" or isBeesmasTitle(line)):
                        keepMatch(score, line, bbox)
                        continue
                if isExcludedTitle(line):
                    continue
                hasColon = ":" in line
                # The end of a wrapped row, e.g. "science bear. 0/1" from "...to give to Science Bear. 0/1", is not a title
                if not hasColon and (re.search(r"\d/\d", line) or (hasBeesmasQuest and line.startswith(questGiver)
                                                                   and not re.search("[a-z]{2}", line[len(questGiver):]))):
                    continue
                if any(noise in line for noise in questTitleNoise) and not hasColon:
                    continue
                if questGiver in line:
                    if not hasColon and not line.startswith(questGiver):
                        continue
                    score = 1.0 if hasColon else 0.7
                else:
                    score = SequenceMatcher(None, questGiver, line).ratio()
                if score < 0.65:
                    continue
                keepMatch(score, line, bbox)
            return bestMatches
        
        manageQuestUi = questScreens is None
        if manageQuestUi and is_stopped():
            return None  # a caller can try again right after a stop, and must not move the mouse
        # A scan or watcher may have left the menu open; only open it when it is not.
        reuseMenu = manageQuestUi and self.questMenuOpen
        if manageQuestUi and not reuseMenu:
            #open inventory to ensure quest page is closed
            self.toggleInventory("close")
            if is_stopped():
                return None
            self.toggleQuest()
        elif reuseMenu:
            # The last read parked the mouse outside the panel; scrolling needs it over the list.
            mouse.moveTo(self.robloxWindow.mx+(312), self.robloxWindow.my+(200))

        def scrollToTop():
            if self._scrollQuestsToTop():
                self.questMenuStep = 0

        # Return to the step where this giver's quest was last seen. The title match below
        # confirms it, and a miss rescrolls from the top with the menu still open.
        recordedStep = self.questGiverSteps.get(stepKey) if reuseMenu and self.questMenuStep is not None else None
        positioned = recordedStep is not None
        if manageQuestUi and not positioned:
            scrollToTop()
        if positioned:
            self.scrollQuestListTo(recordedStep)
        #scroll down, note the best match
        if manageQuestUi:
            sleep(0.4)
        questTitle = None
        questTitleYPos = None

        def buildScaledTemplates(image, scales, label):
            templates = []
            for scale in scales:
                if scale == 1.0:
                    templates.append((scale, image, label))
                    continue
                width = max(1, int(image.size[0] * scale))
                height = max(1, int(image.size[1] * scale))
                templates.append((scale, image.resize((width, height), Image.LANCZOS), label))
            return templates

        primaryScales = [1.0, 1.2, 1.1, 0.9, 0.8, 0.7, 1.3]

        questGiverTemplates = []
        # The title image is only a fallback for OCR, so a giver without one just reads by OCR.
        try:
            titleFile = f"./images/quest/{questGiver}-{self.robloxWindow.display_type}.png"
            # Windows draws some of these names larger than the macOS 1x files, so it has its own crops
            if sys.platform == "win32" and os.path.exists(f"./images/quest/{questGiver}-windows.png"):
                titleFile = f"./images/quest/{questGiver}-windows.png"
            questGiverImg = Image.open(titleFile).convert('RGBA')
            questGiverTemplates.extend(buildScaledTemplates(questGiverImg, primaryScales, self.robloxWindow.display_type))
        except FileNotFoundError:
            pass

        fallbackDisplayType = "built-in" if self.robloxWindow.display_type == "retina" else "retina"
        fallbackScales = primaryScales if fallbackDisplayType == "built-in" else [0.7]
        try:
            fallbackImg = Image.open(f"./images/quest/{questGiver}-{fallbackDisplayType}.png").convert('RGBA')
            questGiverTemplates.extend(buildScaledTemplates(fallbackImg, fallbackScales, fallbackDisplayType))
        except Exception:
            pass
        nextScreen = None  # the screen the last scroll brought up
        screenSource = questScreens if questScreens is not None else range(150)
        # Before two cards: a Beesmas card can sit above the normal one, so it is only used when the list has
        # no other. At a recorded place the list above is not searched, so it only counts there when the
        # search that recorded the place found no other.
        beesmasFound = None
        beesmasCounts = not positioned or questGiver in self.beesmasOnlyGivers
        for i, screenEntry in enumerate(screenSource):
            if is_stopped():
                break
            if questScreens is not None:
                screen = screenEntry
            elif nextScreen is not None:
                screen = nextScreen
            else:
                screen = screenshotQuest(self.robloxWindow)

            matches = ocrQuestTitleFromScreen(screen)
            ocrMatch = matches[bool(beesmas)]
            if beesmas is None and matches[1] and beesmasFound is None and beesmasCounts:
                beesmasFound = (i, screen, matches[1][1], matches[1][2], self.questMenuStep if manageQuestUi else None)
            if ocrMatch:
                _score, questTitleRaw, questTitleYPos = ocrMatch
                if ":" in questTitleRaw:
                    questTitleRaw = questTitleRaw.split(":", 1)[1].strip()
                if questGiver == "brown bear" and not beesmas:
                    questTitle = questTitleRaw
                else:
                    questTitle = matchQuestTitle(questGiver, questTitleRaw, seasonal)
                if logDetection:
                    self.logger.webhook("", f"Quest Title: {questTitle}", "light blue")
                break

            res = None
            matchedTemplate = None
            for scale, template, label in questGiverTemplates:
                res = bitmap_matcher.find_bitmap_cython(screen, template, variance=7, h=300, w=template.size[0]) #searching only the top 300 pixels to avoid false matches in the quest description, since the quest giver is always above that. variance is set to 7 to allow for some minor color differences but not too much to cause false positives, since the template is a solid color image of the quest giver's name.
                if res:
                    matchedTemplate = template
                    break
            if res:
                rx, ry = res
                rw, rh = matchedTemplate.size
                img = cv2.cvtColor(np.array(screen), cv2.COLOR_RGBA2GRAY) 
                img = img[max(ry-10, 0):ry+rh+20, max(rx-5, 0):]
                img = cv2.threshold(img, 150, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
                img = cv2.GaussianBlur(img, (5, 5), 0)
                img = Image.fromarray(img)
                
                ocrRes = ocr.ocrRead(img)
                text = self.convertCyrillic(''.join([x[1][0].strip().lower() for x in ocrRes]))
                if not isExcludedTitle(text):
                    if beesmas is None and questGiver != "brown bear" and isBeesmasTitle(text):
                        if beesmasFound is None and beesmasCounts:
                            beesmasFound = (i, screen, text, ry, self.questMenuStep if manageQuestUi else None)
                    elif beesmas is None or isBeesmasTitle(text) == beesmas:
                        questTitleYPos = ry
                        if logDetection:
                            terminal.debug(f"Quest title at y {questTitleYPos}")
                        if questGiver == "brown bear" and not beesmas:
                            questTitle = text
                        else:
                            questTitle = matchQuestTitle(questGiver, text, seasonal)
                        if logDetection:
                            self.logger.webhook("", f"Quest Title: {questTitle}", "light blue")
                        break

            if manageQuestUi and positioned:
                if beesmasFound:
                    break
                positioned, beesmasCounts = False, True
                scrollToTop()
                sleep(0.4)
            elif manageQuestUi:
                if is_stopped():
                    break
                nextScreen, moved = self.scrollQuestList(screen, self.questScrollStep(screen))
                if not moved:
                    break
                self.questMenuStep += moved

        searchedList = wholeList or questGiver in self.beesmasOnlyGivers
        if beesmas is None and questTitle is None and beesmasFound and searchedList and not is_stopped():
            usedBeesmas = True
            i, screen, titleText, questTitleYPos, step = beesmasFound
            if manageQuestUi and not positioned:
                # From the top, since the scrolls that found the end of the list did not all move it
                scrollToTop()
                if not is_stopped():
                    self.scrollQuestListTo(step)
                sleep(0.4)
            if not is_stopped():
                questTitle = matchQuestTitle(questGiver, titleText.split(":", 1)[-1].strip(), seasonal)
                if logDetection:
                    self.logger.webhook("", f"Quest Title: {questTitle}", "light blue")
        if beesmas is None and wholeList and not is_stopped():
            (self.beesmasOnlyGivers.add if usedBeesmas else self.beesmasOnlyGivers.discard)(questGiver)

        self.questCardSeen = questTitle is not None

        if questTitle is None:
            # A stop ends the scan early, so the quest was not looked for and is not missing.
            if logDetection and beesmas is not True and not is_stopped():
                closest = (f"closest title read: '{titleSearch['text']}' ({titleSearch['score']:.2f})"
                           if titleSearch["text"] else f"read {titleSearch['lines']} lines of text")
                self.logger.webhook("", f"Could not find {questGiver} quest ({closest})", "orange")
            if manageQuestUi and not is_stopped():
                self.toggleQuest()
                self.moveMouseToDefault()
            return None

        # A scan shows many screens; a single watch screen is read where this giver was already recorded.
        scanSteps = getattr(self, "questScanSteps", [])
        step = self.questMenuStep if manageQuestUi else (scanSteps[i] if len(questScreens) == len(scanSteps) > 1 else None)
        if step is not None:
            self.questGiverSteps[stepKey] = step
        # The screens after the title's, for a quest that runs past the bottom of the screen it was found on.
        screensAfterTitle = questScreens[i + 1:] if questScreens is not None else []

        def objectiveTextShowsIncompleteProgress(textChunk):
            normalized = textChunk.replace(",", "").replace(" ", "")
            for currentRaw, totalRaw in re.findall(r"(\d+)\s*/\s*(\d+)", normalized):
                if int(currentRaw) < int(totalRaw):
                    return True
            return False
        
        if questGiver == "brown bear" and not beesmas:
            titleObjectives = parseBrownBearTitleObjectives(questTitle)
            titleScreen, objectiveScreen, parseScreen, objectiveChunks, questEnded = extractQuestObjectiveChunks(screen, questTitleYPos, readChunks=False)

            def rowsCutOff():
                fullRows = [panel for panel in detectObjectivePanels(parseScreen)
                            if panel["y"] + panel["bbox"][3] < parseScreen.shape[0]]
                return not questEnded and len(fullRows) < len(titleObjectives)

            # Rows below the bottom of the quest log are off screen, so scroll (or move on to the next captured screen) until they are in view.
            followingScreens = iter(screensAfterTitle)
            for _ in range(10):
                if not rowsCutOff() or is_stopped():
                    break
                if manageQuestUi:
                    mouse.scroll(-1, True)
                    time.sleep(0.06)
                    scrolledScreen = screenshotQuest(self.robloxWindow)
                else:
                    scrolledScreen = next(followingScreens, None)
                    if scrolledScreen is None:
                        break
                scrolledMatch = ocrQuestTitleFromScreen(scrolledScreen)[bool(beesmas) or usedBeesmas]
                if not scrolledMatch or scrolledMatch[2] >= questTitleYPos:
                    break  # the list is at its end or the title scrolled out of view
                if manageQuestUi:
                    self.questMenuStep += questTitleYPos - scrolledMatch[2]
                    self.questGiverSteps[stepKey] = self.questMenuStep
                screen, questTitleYPos = scrolledScreen, scrolledMatch[2]
                titleScreen, objectiveScreen, parseScreen, objectiveChunks, questEnded = extractQuestObjectiveChunks(screen, questTitleYPos, readChunks=False)
            if not manageQuestUi and rowsCutOff():
                return None  # the captured screens never showed all the rows; the caller reads this giver on its own
            titleScreen, objectiveScreen, parseScreen, objectiveChunks, questEnded = extractQuestObjectiveChunks(screen, questTitleYPos, readChunks=True)
            incompleteObjectives = []
            completedObjectives = []
            observedStatuses = {}

            annotatedScreen = np.copy(objectiveScreen)

            def cleanBrownObjectiveText(textChunk):
                # Brown Bear objectives are detected from title-like bitmaps in
                # Natro. For OCR, remove status words before mapping the action.
                return re.split(r'\bcomplete\b', textChunk, maxsplit=1, flags=re.IGNORECASE)[0].strip()

            def brownObjectivesNamedInText(textChunk):
                """Return title objectives explicitly identified by an OCR row.

                Brown Bear quest titles encode the exact objectives in order. OCR
                can miss an entire panel, so a shortened detection list must not
                be used to shift later panels onto earlier title objectives.
                """
                normalized = self.convertCyrillic(textChunk.lower())
                plain = re.sub(r"[^a-z]+", " ", normalized)
                words = set(plain.split())
                # "Blue Flower Field" names a field, not blue pollen
                colorWords = set(plain.replace("blue flower", "").split())
                matches = []
                for objective in titleObjectives:
                    kind, target = objective.split("_", 1)
                    if kind == "pollen":
                        if target in colorWords and "pollen" in words:
                            matches.append(objective)
                    elif kind == "gather" and all(word in words for word in target.replace("_", " ").split()):
                        matches.append(objective)
                return matches

            def getBrownPanelStatus(panel, textChunk):
                if objectiveTextShowsIncompleteProgress(textChunk):
                    return "incomplete"

                x, y, w, h = panel["bbox"]
                region = parseScreen[y:y+h, x:x+w, :3]
                if region.size:
                    if regionHasIncompleteRed(region):
                        return "incomplete"
                    rows = region.astype(np.int16)
                    blue, green, red = rows[:, :, 0], rows[:, :, 1], rows[:, :, 2]
                    greenMask = (green > 120) & (green > red + 20) & (green > blue + 20)
                    greenScore = float(np.mean(greenMask))
                    if greenScore > 0.25:
                        return "complete"

                if saysComplete(textChunk):
                    return "complete"
                return panel["status"]

            brownPanels = detectObjectivePanels(parseScreen)
            brownItems = []

            if brownPanels:
                for panel in brownPanels[:4]:
                    x, y, w, h = panel["bbox"]
                    textImg = Image.fromarray(parseScreen[y:y+h, x:x+w])
                    textChunk = []
                    for line in ocr.ocrRead(textImg, bgr=True):
                        textChunk.append(self.convertCyrillic(line[1][0].strip().lower()))
                    textChunk = ' '.join(textChunk).strip()
                    brownItems.append({
                        "text": textChunk,
                        "bbox": panel["bbox"],
                        "status": getBrownPanelStatus(panel, textChunk),
                    })
            else:
                # Fallback for unusual themes or OCR captures where colored
                # panels were not found.
                for chunk in objectiveChunks:
                    textChunk = chunk["text"]
                    x, y, w, h = chunk["bbox"]
                    padY = max(8, int(12*self.robloxWindow.multi))
                    y1 = max(0, y - padY)
                    y2 = min(parseScreen.shape[0], y + h + padY)
                    status = getBrownPanelStatus(
                        {"bbox": (0, y1, parseScreen.shape[1], y2 - y1), "status": "incomplete"}, textChunk)
                    brownItems.append({
                        "text": textChunk,
                        "bbox": chunk["bbox"],
                        "status": status,
                    })

            for item in brownItems:
                textChunk = item["text"]
                x, y, w, h = item["bbox"]
                isComplete = item["status"] == "complete"
                itemIndex = len(incompleteObjectives) + len(completedObjectives)

                # Skip standalone completion labels so they don't register as objectives.
                if itemIndex >= len(titleObjectives) and isComplete and len(textChunk.split()) < 5:
                    continue

                # Identify the objective by the field/color named in its own
                # panel.  Position is only a safe fallback when no panels were
                # missed, otherwise a missing middle row shifts every later row.
                mappedObjectives = brownObjectivesNamedInText(textChunk)
                if not mappedObjectives and len(brownItems) == len(titleObjectives):
                    mappedObjectives = [titleObjectives[itemIndex]]
                elif not mappedObjectives and len(brownItems) != len(titleObjectives):
                    parseText = cleanBrownObjectiveText(textChunk)
                    parsedObjective = self.parseQuestObjective(parseText)
                    mappedObjectives = [
                        objective for objective in self.mapObjectiveToMacroAction(parsedObjective, parseText)
                        if objective in titleObjectives
                    ]

                # The log can end right under its last row, so a finished one is trusted when its text says so
                saidComplete = isComplete and saysComplete(textChunk)
                if len(mappedObjectives) == 1 and (saidComplete or y + h < parseScreen.shape[0]):
                    observedStatuses[mappedObjectives[0]] = item["status"]
                if not isComplete:
                    for objective in mappedObjectives:
                        if objective not in incompleteObjectives:
                            incompleteObjectives.append(objective)
                else:
                    for objective in mappedObjectives:
                        if objective not in completedObjectives:
                            completedObjectives.append(objective)

                label = ", ".join(mappedObjectives) if mappedObjectives else textChunk
                color = (0, 255, 0) if isComplete else (0, 0, 255)
                cv2.rectangle(annotatedScreen, (x, y), (x+w, y+h), color, 2)
                cv2.putText(annotatedScreen, label, (x, max(0, y-5)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)

            # A title objective with no positively identified panel is treated as
            # incomplete. This is conservative, but it prevents OCR loss from
            # assigning another row's completion state to it.
            for objective in titleObjectives:
                if objective not in incompleteObjectives and objective not in completedObjectives:
                    incompleteObjectives.append(objective)

            questImgPath = "latest-quest.png"
            screenshotStack = annotatedScreen
            if titleScreen is not None and titleScreen.size:
                screenshotStack = np.vstack([titleScreen, annotatedScreen])
            if logDetection:
                cv2.imwrite(questImgPath, screenshotStack)
                self.logger.webhook(
                    f"Detected Brown Bear Quest: {questTitle.title()}",
                    "**Completed Objectives:**\n{}\n\n**Incomplete Objectives:**\n{}".format(
                        '\n'.join(completedObjectives) if completedObjectives else "None",
                        '\n'.join(incompleteObjectives) if incompleteObjectives else "None"
                    ),
                    "light blue",
                    imagePath=questImgPath
                )
            # record the detected quest title for external callers
            if not hasattr(self, '_last_quest_title'):
                self._last_quest_title = {}
            self._last_quest_title[questGiver] = questTitle

            if manageQuestUi and not keepQuestMenuOpen and not is_stopped():
                self.toggleQuest()
                self.moveMouseToDefault()
            if not titleObjectives:
                if manageQuestUi and keepQuestMenuOpen and not is_stopped():
                    self.toggleQuest()
                return None
            return self.recordQuestObjectives(questGiver, questTitle, titleObjectives,
                [observedStatuses.get(objective, "unknown") for objective in titleObjectives])

        #quest title found, now find the objectives
        # record the detected quest title for external callers
        if not hasattr(self, '_last_quest_title'):
            self._last_quest_title = {}
        self._last_quest_title[questGiver] = questTitle

        objectives = list(quest_data[questGiver][questTitle])
        maxObjectiveScanHeight = int(((len(objectives) * 110) + 60) * self.robloxWindow.multi)

        #merge the texts into chunks. Using those chunks, compare it with the known objectives
        #assume that the merging is done properly, so 1st chunk = 1st objective
        titleScreenFull = screen
        screen = cv2.cvtColor(np.array(screen), cv2.COLOR_RGBA2BGR)
        #crop it just above the quest title
        screen = screen[questTitleYPos: , : ]
        screenOriginal = np.copy(screen)

        #crop it below the quest title, to the first objective
        #this is done by detecting the color of the title bar, since relying on ocr's bounding box can cause it to overcrop
        cropTargetColor = [247, 240, 229]
        cropColorTolerance = 3
        lower = np.array([c - cropColorTolerance for c in cropTargetColor], dtype=np.uint8)
        upper = np.array([c + cropColorTolerance for c in cropTargetColor], dtype=np.uint8)

        cropMask = cv2.inRange(screen, lower, upper)
        # A Beesmas title bar is green, so left in place it would read as a finished row
        cropMask |= cv2.inRange(screen, np.clip(BEESMAS_TITLE_BGR - 5, 0, 255).astype(np.uint8),
                                np.clip(BEESMAS_TITLE_BGR + 5, 0, 255).astype(np.uint8))
        cropRows = np.any(cropMask > 0, axis=1)
        startIndex = None
        endIndex = 0

        #start searching for the start and end y points of the quest title
        #if it can't find the title bar in the first y pixels, stop the search
        #in some cases, the questTitleYPos already crops below the quest title
        maxHeight = 20*self.robloxWindow.multi
        for i, hasColor in enumerate(cropRows):
            if i > maxHeight and startIndex is None:
                break
            if hasColor and startIndex is None:
                #found the starting point of the first quest title area
                startIndex = i
            elif not hasColor and startIndex is not None:
                #found the ending point of the quest title area
                endIndex = i
                break
        
        # Found with the title still on: a title at the bottom edge leaves only the game world after it.
        screen = screen[:findLogEnd(screen), :]
        if endIndex:
            screen = screen[endIndex:, :]
        # A title bar that runs right to the bottom of the screen has no end to find.
        titleCutOff = screen.shape[0] <= 3*self.robloxWindow.multi or (startIndex is not None and not endIndex)
        sectionEnd = findQuestSectionEnd(screen, 60*self.robloxWindow.multi)
        if sectionEnd:
            screen = screen[:sectionEnd, :]
        screen = screen[:min(screen.shape[0], maxObjectiveScanHeight), :]
        # Rows touching the bottom edge may be cut off, unless that edge is where the quest ends.
        bottomIsQuestEnd = bool(sectionEnd) or screen.shape[0] >= maxObjectiveScanHeight

        objectivePanels = detectObjectivePanels(screen)
        # Where a row cut off by the bottom edge starts, however little of it shows. It is read whole
        # from the next screen.
        cutOffTop = None
        lastPanel = detectObjectivePanels(screen, 1)[-1:]
        if lastPanel and not bottomIsQuestEnd and lastPanel[0]["y"] + lastPanel[0]["bbox"][3] >= screen.shape[0] - 3*self.robloxWindow.multi:
            cutOffTop = lastPanel[0]["y"]
        observedStatuses = ["unknown"] * len(objectives)
        observedRemaining = [None] * len(objectives)

        titleScreenRows = set()  # objective rows already drawn on the title's screen

        def itemsLeft(text):
            """How many a row still asks for, from its "49/50", or None."""
            progress = re.search(r"(\d[\d,.]*)\s*/\s*(\d[\d,.]*)", text)
            if not progress:
                return None
            done, total = (int(re.sub(r"\D", "", part)) for part in progress.groups())
            return max(0, total - done)

        def observeRow(index, text, status, fullRow=True):
            """Record a row's status and return the objective it belongs to, or None when it could not be told."""
            if not fullRow:
                return None
            matches = [row for row, action in enumerate(objectives) if objective_matches_text(action, text)]
            if len(matches) == 1:
                row = matches[0]
            elif isPetalPool(objectives) and isFieldlessPetalTotal(text):
                # The quest's running-petal total is not in the catalog; give it its
                # own non-gathering row so its status is neither lost nor credited
                # to a field the card does not have.
                if "petaltotal" not in objectives:
                    objectives.append("petaltotal")
                    observedStatuses.append("unknown")
                    observedRemaining.append(None)
                row = objectives.index("petaltotal")
            elif not isPetalPool(objectives) and index is not None and len(objectivePanels) >= len(objectives):
                # Keep the old positional fallback for every non-petal-pool card: one
                # OCR misread must not leave a row unread and hold up the hand-in.
                row = index
            else:
                return None
            observedStatuses[row] = status
            left = itemsLeft(text)
            if left is not None:
                observedRemaining[row] = left
                if objectives[row].startswith("feed_"):
                    _, amount, item = objectives[row].split("_", 2)
                    # A row below the title's screen would otherwise feed the whole amount in the catalog.
                    if amount.isdigit() and 0 < left < int(amount):
                        objectives[row] = f"feed_{left}_{item}"
            if index is not None:
                # A call carrying the panel's position comes from the title's screen;
                # rows read below it pass index=None.
                titleScreenRows.add(row)
            return row

        def screensBelowTitle():
            """Scroll on from the title's screen until the list stops moving."""
            if questScreens is not None:
                yield from screensAfterTitle
                return
            scrolledScreen = titleScreenFull
            for _ in range(60):
                scrolledScreen, moved = self.scrollQuestList(scrolledScreen, self.questScrollStep(scrolledScreen))
                if not moved:
                    return
                self.questMenuStep += moved
                yield scrolledScreen

        rowsRead = {}  # objective row -> (pixels, status), rows read from other screens, shown under the title screen in the debug image
        unidentifiedPanels = 0
        cardEndSeen = bottomIsQuestEnd
        wholeTitle = None  # the title from the next screen, when the bottom edge cuts it off on its own
        # Every whole row of the quest from the top down, by how far it is below the title. Some rows
        # ("Catch 50 Green Bloom Petals") name no field, so only their place tells which they are.
        cardRows = []

        def addCardRow(position, height, row, status, text, pixels):
            """Returns whether this is the quest's next row, not one that was already read."""
            if cardRows:
                last = cardRows[-1]
                if position < last["position"] + last["height"] / 2:
                    return False
            cardRows.append({"position": position, "height": height, "row": row, "status": status,
                             "left": itemsLeft(text), "pixels": pixels})
            return True

        def placeRowsByOrder():
            """Tell rows whose text names no objective by their place, when every row of the quest was read."""
            if isPetalPool(objectives) or len(cardRows) != len(objectives):
                return
            if any(card["row"] not in (None, place) for place, card in enumerate(cardRows)):
                return
            # Only rows right under each other count by place: a gap is a missed row or the next
            # quest's title, and an overlap is one row read twice.
            multi = self.robloxWindow.multi
            if cardRows[0]["position"] > 60*multi:
                return
            for above, card in zip(cardRows, cardRows[1:]):
                if not -5*multi <= card["position"] - above["position"] - above["height"] <= 25*multi:
                    return
            for place, card in enumerate(cardRows):
                if card["row"] is None and observedStatuses[place] == "unknown":
                    observedStatuses[place] = card["status"]
                    observedRemaining[place] = card["left"]
                    if card["pixels"] is None:
                        titleScreenRows.add(place)
                    else:
                        rowsRead[place] = (card["pixels"], card["status"])

        def readRowsBelow():
            """A long quest runs past the bottom of the screen: scroll on and read the rows below by their text."""
            nonlocal cardEndSeen, unidentifiedPanels, wholeTitle
            seen = set()
            rowsTop = questTitleYPos + endIndex  # where the quest's rows start on the title's screen
            previousText, titleY = listText(titleScreenFull), questTitleYPos
            screensWithoutNewRows = 0
            for nextScreen in screensBelowTitle():
                nextText = listText(nextScreen)
                shift = listShift(previousText, nextText)
                previousText = nextText
                titleY = titleY - shift if titleY is not None and titleY > shift else None
                rowsTop -= shift
                if wholeTitle is None and titleY is not None and titleCutOff:
                    titleBar = cv2.cvtColor(np.array(nextScreen), cv2.COLOR_RGBA2BGR)[titleY:]
                    # A Beesmas title bar is green like a finished row, so a panel at the very top is the title
                    firstRow = next((panel["y"] for panel in detectObjectivePanels(titleBar) if panel["y"]), None)
                    wholeTitle = titleBar[:firstRow] if firstRow else None
                below = cv2.cvtColor(np.array(nextScreen), cv2.COLOR_RGBA2BGR)
                # Under the log is the game world, which can look like rows or like the card's end.
                logTop = max(rowsTop, 0)
                below = below[:logTop + (findLogEnd(below[logTop:]) or 0), :]
                # Above the rows are the quests before this one, and below them the next quest.
                end = findQuestSectionEnd(below, rowsTop + int(60*self.robloxWindow.multi) if rowsTop > 0 else 0)
                if end is not None:
                    cardEndSeen = True
                addedRow = False
                for panel in detectObjectivePanels(below):
                    x, y, w, h = panel["bbox"]
                    # Rows cut off by the screen's edge are read whole on a neighbouring screen.
                    atBottom = end is None and y + h >= below.shape[0]
                    if y == 0 or (end is not None and y >= end) or y < rowsTop - 2*self.robloxWindow.multi:
                        continue
                    if not cardRows and y - rowsTop > 60*self.robloxWindow.multi:
                        break  # the first row sits right under the title, so this is another quest
                    if cardRows and y - rowsTop > cardRows[-1]["position"] + 2.5*cardRows[-1]["height"]:
                        # Rows sit right under each other; past a gap this wide is another quest.
                        break
                    panelPixels = below[y:y+h, x:x+w]
                    rowKey = panelPixels.tobytes()
                    if rowKey in seen:
                        continue
                    lines = [self.convertCyrillic(line[1][0].strip().lower()) for line in ocr.ocrRead(Image.fromarray(panelPixels), bgr=True)]
                    text = ' '.join(lines)
                    status = panel["status"]
                    if saysComplete(text):
                        status = "complete"
                    if objectiveTextShowsIncompleteProgress(''.join(lines)):
                        status = "incomplete"
                    # The list may end right under this row, so it is only read here if it says it is complete
                    if atBottom and not (status == "complete" and saysComplete(text)):
                        continue
                    # Only now: a row skipped above must still be read when the next screen shows it whole
                    seen.add(rowKey)
                    row = observeRow(None, text, status)
                    if addCardRow(y - rowsTop, h, row, status, text, panelPixels):
                        addedRow = True
                    if row is None:
                        unidentifiedPanels += 1
                    if row is not None:
                        if row not in rowsRead:
                            addedRow = True
                        rowsRead[row] = (panelPixels, status)
                if end is not None or "unknown" not in observedStatuses or len(cardRows) > len(objectives):
                    return
                # A quest's rows are contiguous and its card ends right after them. Two
                # screens past the title that add no row mean the card has ended even when
                # the divider was not read; without this the scan scrolls every following
                # quest in the list looking for rows that belong to this one.
                # A title at the bottom of the screen takes a few notches to show its first row.
                screensWithoutNewRows = 0 if addedRow or (not cardRows and rowsTop > 0) else screensWithoutNewRows + 1
                if screensWithoutNewRows >= 2:
                    return

        if objectivePanels:
            # A petal card can carry one row the catalog does not (the running total),
            # so allow one panel beyond the catalog. Identity still comes from text.
            for i, panel in enumerate(objectivePanels[:len(objectives) + (1 if isPetalPool(objectives) else 0)]):
                x, y, w, h = panel["bbox"]
                textImg = Image.fromarray(screen[y:y+h, x:x+w])
                textChunk = []
                for line in ocr.ocrRead(textImg, bgr=True):
                    textChunk.append(self.convertCyrillic(line[1][0].strip().lower()))
                completionText = ' '.join(textChunk)
                textChunk = ''.join(textChunk)
                if logDetection:
                    terminal.debug(f"Quest row reads: {textChunk}")

                # A missed panel shifts the later rows up, so only read a feed
                # quantity from the row this panel's text identifies (or from
                # the position when every panel was detected).
                matchedRows = [row for row, action in enumerate(objectives) if objective_matches_text(action, completionText)]
                panelRow = matchedRows[0] if len(matchedRows) == 1 else (
                    i if not matchedRows and not isPetalPool(objectives) and len(objectivePanels) >= len(objectives) else None)
                objectiveData = objectives[panelRow].split("_") if panelRow is not None else []
                if objectiveData and objectiveData[0] == "feed":
                    amount = 0
                    #"99/100" feeds the 1 left, not the total
                    progress = re.search(r"([\d,.]*)\s*/\s*([\d,.]+)", textChunk)
                    if progress:
                        done, total = (int(re.sub(r"\D", "", part) or 0) for part in progress.groups())
                        amount = total - done if 0 < done < total else total
                    if not amount:
                        words = textChunk.split(" ")
                        for word in words:
                            if word.isdigit():
                                amount = int(word)
                                break
                    if amount:
                        objectiveData[1] = str(min(int(amount), 50))
                        objectives[panelRow] = "_".join(objectiveData)

                saidComplete = saysComplete(completionText)
                if saidComplete:
                    panel["status"] = "complete"
                if objectiveTextShowsIncompleteProgress(textChunk):
                    panel["status"] = "incomplete"
                    saidComplete = False

                # A row at the bottom edge may be cut off, but not one that already says it is complete
                if cutOffTop is not None and y >= cutOffTop and not saidComplete:
                    continue
                observedRow = observeRow(i, completionText, panel["status"],
                                         saidComplete or bottomIsQuestEnd or y + h < screen.shape[0])
                if cutOffTop is not None and y >= cutOffTop:
                    cutOffTop = y + h  # the quest picture must not crop this row off
                addCardRow(y, h, observedRow, panel["status"], completionText, None)
                if observedRow is None:
                    unidentifiedPanels += 1
                label = objectives[observedRow] if observedRow is not None else completionText
                color = (0, 255, 0) if panel["status"] == "complete" else (0, 0, 255)

                drawY = y+endIndex
                cv2.rectangle(screenOriginal, (x, drawY), (x+w, drawY+h), color, 2)
                cv2.putText(screenOriginal, label, (x, max(0, drawY-10)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)
        elif not titleCutOff:
            screenGray = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY)
            img = cv2.inRange(screenGray, 0, 50)
            img = cv2.GaussianBlur(img, (5, 5), 0)
            kernelSize = 10 if self.robloxWindow.isRetina else 7
            kernel = np.ones((kernelSize, kernelSize), np.uint8)
            img = cv2.dilate(img, kernel, iterations=1)

            contours, _ = cv2.findContours(img, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

            minArea = 4000*self.robloxWindow.multi
            maxArea = 40000*self.robloxWindow.multi
            maxHeight = 75*self.robloxWindow.multi

            indexedContours = []
            for contour in contours:
                x, y, w, h = cv2.boundingRect(contour)
                indexedContours.append((y, x, w, h))
            indexedContours.sort(key=lambda item: item[0])

            contourReadings = []
            objectiveTextChunks = []
            for y, x, w, h in indexedContours:
                area = w*h
                if area < minArea or area > maxArea or h > maxHeight:
                    contourReadings.append((x, y, w, h, None, None))
                    continue
                textImg = Image.fromarray(screen[y:y+h, x:x+w])
                textParts = [
                    self.convertCyrillic(line[1][0].strip().lower())
                    for line in ocr.ocrRead(textImg, bgr=True)
                ]
                completionText = ' '.join(textParts)
                textChunk = ''.join(textParts)
                if textChunk:
                    objectiveTextChunks.append(textChunk)
                contourReadings.append((x, y, w, h, completionText, textChunk))

            i = 0
            for x, y, w, h, completionText, textChunk in contourReadings:
                if completionText is None:
                    cv2.rectangle(screen, (x, y), (x+w, y+h), (0, 255, 255), 1)
                    continue
                if cutOffTop is not None and y >= cutOffTop:
                    continue
                if logDetection:
                    terminal.debug(f"Quest row reads: {textChunk}")

                #detect amount of items to feed
                # A missing row shifts the later contours up, so only read a feed
                # quantity from the row this contour's text identifies (or from
                # the position when every row was detected).
                matchedRows = [row for row, action in enumerate(objectives) if objective_matches_text(action, completionText)]
                panelRow = matchedRows[0] if len(matchedRows) == 1 else (
                    i if not matchedRows and len(objectiveTextChunks) == len(objectives) else None)
                objectiveData = objectives[panelRow].split("_") if panelRow is not None else []
                if objectiveData and objectiveData[0] == "feed":
                    amount = 0
                    #start by trying to get the text from the progression, ie 0/x
                    if "/" in textChunk: 
                        split = textChunk.split("/")[1].replace(",","").replace(".", "")
                        amount = int(split) if split.isdigit() else 0
                    #find it via words, ie feed x bluberries
                    if not amount:
                        words = textChunk.split(" ")
                        for word in words:
                            if word.isdigit():
                                amount = int(word)
                                break
                    if amount:
                        objectiveData[1] = str(min(int(amount), 50))
                        objectives[panelRow] = "_".join(objectiveData)

                if not objectiveTextShowsIncompleteProgress(textChunk) and saysComplete(completionText):
                    observeRow(i, completionText, "complete")
                    color = (0, 255, 0)  #green
                elif objectiveTextShowsIncompleteProgress(textChunk):
                    observeRow(i, completionText, "incomplete")
                    color = (0, 0, 255)  #red
                else:
                    color = (0, 0, 255)  #red
                
                #draw bounding boxes and add the quest text
                drawY = y+endIndex
                cv2.rectangle(screenOriginal, (x, drawY), (x+w, drawY+h), color, 2)
                cv2.putText(screenOriginal, objectives[i], (x, drawY-10), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)

                i += 1

                if i == len(objectives):
                    break

        # Rows below the bottom of the quest log are off screen, so scroll on and read them
        # before deciding that an unread catalog row is not on the card at all.
        if not bottomIsQuestEnd and "unknown" in observedStatuses:
            readRowsBelow()
            placeRowsByOrder()

        # Only Bucko/Riley -petals lists a pool of candidate fields while the card shows
        # a subset; every other quest has mandatory rows that must never be absented.
        # Require a real card-end signal, every full panel identified, a read petaltotal
        # and at least one identified field row before dropping unread candidates.
        petalCandidates = isPetalPool(objectives)
        totalSeen = ("petaltotal" in objectives
                     and observedStatuses[objectives.index("petaltotal")] in ("complete", "incomplete"))
        fieldSeen = any(action.startswith("gatherpetal_") and status in ("complete", "incomplete")
                        for action, status in zip(objectives, observedStatuses))
        if cardEndSeen and not unidentifiedPanels and petalCandidates and totalSeen and fieldSeen:
            observedStatuses = ["absent" if action.startswith("gatherpetal_") and status == "unknown" else status
                                for action, status in zip(objectives, observedStatuses)]

        if questScreens is not None and "unknown" in observedStatuses:
            if usedBeesmas and wholeList:
                # The caller's own read has to look for a normal card again: this one may have missed its title
                self.beesmasOnlyGivers.discard(questGiver)
                self.questGiverSteps.pop(questGiver, None)
                self.questGiverSteps.pop((questGiver, True), None)
            return None  # the captured screens never showed all the rows; the caller reads this giver on its own

        completedObjectives = [action for action, status in zip(objectives, observedStatuses) if status == "complete"]
        incompleteObjectives = [action for action, status in zip(objectives, observedStatuses) if status == "incomplete"]
        unreadObjectives = [action for action, status in zip(objectives, observedStatuses) if status == "unknown"]

        questImgPath = "latest-quest.png"
        if logDetection:
            # Only the quest log of the title's screen, then each row read below it once, in order.
            screenOriginal = screenOriginal[:findLogEnd(screenOriginal) or screenOriginal.shape[0]]
            if wholeTitle is not None:
                screenOriginal = wholeTitle
            elif rowsRead and cutOffTop is not None:
                screenOriginal = screenOriginal[:endIndex + cutOffTop]
            for objectiveRow, (pixels, status) in sorted(rowsRead.items()):
                if objectiveRow in titleScreenRows:
                    # Already drawn on the title's screen: stacking the scrolled copy
                    # is what duplicated this row in latest-quest.png.
                    continue
                color = (0, 255, 0) if status == "complete" else (0, 0, 255)
                row = np.full((pixels.shape[0], screenOriginal.shape[1], 3), 255, np.uint8)
                row[:, :pixels.shape[1]] = pixels[:, :screenOriginal.shape[1]]
                cv2.rectangle(row, (0, 0), (row.shape[1] - 1, row.shape[0] - 1), color, 2)
                screenOriginal = np.vstack([screenOriginal, row])
            cv2.imwrite(questImgPath, screenOriginal)
            self.logger.webhook(f"Detected {questGiver.title()} Quest: {questTitle.title()}",
                                formatQuestReport(completedObjectives, incompleteObjectives, unreadObjectives),
                                "light blue", imagePath=questImgPath)
        if manageQuestUi and not keepQuestMenuOpen and not is_stopped():
            self.toggleQuest()
            self.moveMouseToDefault()
        return self.recordQuestObjectives(questGiver, questTitle, objectives, observedStatuses, observedRemaining)

    def goToQuestGiver(self, questGiver, reason):
        for _ in range(3):
            if is_stopped():
                return False
            # Mother Bear's path walks from the hive instead of the cannon.
            if questGiver == "mother bear":
                if not self.reset(convert=False):
                    return False
            elif not self.travelToField(fieldTripFields.get(questGiver, ""), questGiver.title()):
                return False
            if is_stopped():
                return False
            self.logger.webhook("",f"Travelling: {questGiver} ({reason}) ","light blue")
            self.runPath(f"quests/{questGiver}")
            if is_stopped():
                return False
            self.location = "quest"
            time.sleep(0.5)
            if is_stopped():
                return False

            #check if player reached the quest giver. The prompt can take a moment to show after the last step.
            reached = self.isBesideE(["talk"] + questGiver.lower().split(" "), log=True)
            for _ in range(3):
                if reached or is_stopped():
                    break
                time.sleep(0.6)
                reached = self.isBesideE(["talk"] + questGiver.lower().split(" "), log=True)
            if reached:
                self.logger.webhook("",f"Reached {questGiver}","light green", "screen")
                if is_stopped():
                    return False
                # Set before the giver is spoken to: its box can open while a timer is about to press Yes
                self.talkingToQuestGiver = True
                self.keyboard.press("e")
                sleep(0.2)
                if is_stopped():
                    return False
                self.keyboard.press("e")
                return True
            else:
                if is_stopped():
                    return False
                self.logger.webhook("",f"Failed to reach {questGiver}","orange", "screen")
                self.reset()
        return False

    def findTalkChoice(self):
        """Look for the "Give Present" / "Talk to" choice a quest giver can open. Returns where to
        click "Talk to", False if the choice is up but that line can't be read, or None without one.
        "Give Present" uses up the player's item, so it is never clicked."""
        # wider on big screens, never wider than the window
        w, h = min(self.robloxWindow.mw, max(600, self.robloxWindow.mw // 3)), self.robloxWindow.mh // 2
        x = self.robloxWindow.mx + self.robloxWindow.mw // 2 - w // 2
        y = self.robloxWindow.my + self.robloxWindow.mh // 2
        img = mssScreenshot(x, y, w, h)
        give, talks = None, []
        for box, (text, _) in ocr.ocrRead(img):
            line = re.sub("[^a-z]", "", text.lower())
            # some readers turn the bullet into a letter or two
            if re.match(".{0,2}givepresent", line):
                give = box
            elif re.match(".{0,2}talkto", line):
                talks.append(box)
        if not give:
            return None
        # "Talk to" is the button right under "Give Present", whatever order the lines were read in
        reach = 3 * (give[2][1] - give[0][1])
        talk = min((box for box in talks if 0 < box[0][1] - give[0][1] <= reach),
                   key=lambda box: box[0][1], default=None)
        if talk is None:
            return False
        scale = w / img.width  # retina captures have two pixels per point
        return (x + int((talk[0][0] + talk[2][0]) / 2 * scale),
                y + int((talk[0][1] + talk[2][1]) / 2 * scale))

    def clickdialog(self, mustFindDialog=False):
        if is_stopped():
            return
        # Find dialog image and compute a click/sample location
        dialogImgRef = self.adjustImage("./images/menu", "dialog")
        x = self.robloxWindow.mw // 2
        y = int(self.robloxWindow.mh * 2 / 3)
        a = locateImageOnScreen(dialogImgRef, self.robloxWindow.mx + (x), self.robloxWindow.my + (y), 300, self.robloxWindow.mh // 3, 0.8 if mustFindDialog else 0.5, prescreen=mustFindDialog)
        if a:
            _, loc = a
            xr, yr = [j // self.robloxWindow.multi for j in loc]
        else:
            if mustFindDialog:
                return
            terminal.warn("Could not find the dialog's Click to Continue line, clicking where it usually is")
            # fast-mode OCR can misread the line completely ("Cllck to ccfitlrxjg"). The dialog box
            # always sits at the same place, with that line at 83% of the window height, so aim there
            xr = 0
            yr = int(self.robloxWindow.mh * 0.83) - y - 12

        # Adaptive sample size based on window size (try both small and larger samples)
        sample_w = max(40, min(160, int(self.robloxWindow.mw * 0.06)))
        sample_h = max(40, min(160, int(self.robloxWindow.mh * 0.06)))

        sx = self.robloxWindow.mx + x + xr - sample_w // 2
        sy = self.robloxWindow.my + y + yr - sample_h // 2

        def clamp_region(px, py, w, h):
            px = max(self.robloxWindow.mx, min(px, self.robloxWindow.mx + self.robloxWindow.mw - w))
            py = max(self.robloxWindow.my, min(py, self.robloxWindow.my + self.robloxWindow.mh - h))
            return px, py, w, h

        def screenshotDialog():
            px, py, w, h = clamp_region(sx, sy, sample_w, sample_h)
            try:
                return average_hash(mssScreenshot(px, py, w, h))
            except Exception:
                # fallback to a very small safe capture
                try:
                    return average_hash(mssScreenshot(self.robloxWindow.mx + self.robloxWindow.mw // 2, self.robloxWindow.my + self.robloxWindow.mh // 2, 10, 10))
                except Exception:
                    return average_hash(mssScreenshot(self.robloxWindow.mx, self.robloxWindow.my, 1, 1))

        def startClicking():
            # Move cursor away before taking baseline to avoid cursor overlay affecting the hash
            mouse.moveTo(self.robloxWindow.mx + 10, self.robloxWindow.my + 10)
            time.sleep(0.12)
            baseline = screenshotDialog()
            mouse.moveTo(self.robloxWindow.mx + (self.robloxWindow.mw // 2), self.robloxWindow.my + (y + yr - 20))
            return baseline

        # Move to dialog click point and click repeatedly until a stable visible change is detected
        baseline = startClicking()
        change_threshold = 30
        checkChoice = True
        for clicks in range(80):
            if is_stopped():
                break
            if checkChoice or clicks % 5 == 0:
                checkChoice = False
                talk = self.findTalkChoice()
                if talk is False:
                    terminal.warn("A Give Present choice is open and \"Talk to\" can't be read; not clicking it")
                    return False
                if is_stopped():
                    break
                if talk:
                    terminal.info("Give Present choice: picking Talk to")
                    # not a Yes click, which can be refused while a quest giver is talking
                    mouse.moveTo(*talk)
                    time.sleep(0.2)
                    mouse.moveBy(2, 2)
                    time.sleep(0.1)
                    if is_stopped():
                        break
                    mouse.click()
                    time.sleep(1)
                    baseline = startClicking()
                    checkChoice = True  # still open if the click didn't take
                    continue
            mouse.click()
            time.sleep(0.12)
            img = screenshotDialog()
            diff = abs(img - baseline)
            if diff > change_threshold:
                # confirm the change with a second sample to avoid transient false positives
                time.sleep(0.05)
                if abs(screenshotDialog() - baseline) > change_threshold:
                    # the choice opening changes the box too
                    if self.findTalkChoice() is None:
                        break
                    checkChoice = True

    def giveHandIn(self, questGiver):
        """Press Yes on a hand-in box when the player allows quests to take items."""
        # "Bears" only: Onett and the bees never get the player's items
        if not (self.setdat.get("quest_give_items") and questGiver.endswith("bear") and self.acceptHandIn(questGiver)):
            return False
        self.logger.webhook(f"{questGiver.title()}: items handed in",
                            "The quest asked to take your stickers or items. Answered Yes.",
                            "light blue", "screen", ping_category="ping_quests", route_category="quests")
        sleep(1)
        self.clickdialog(mustFindDialog=True)  # the giver carries on talking
        return True

    def declineHandIn(self, questGiver):
        """Answer No when a quest asks to take stickers or items. Those are the player's to hand in."""
        # Any No is safe to press while talking to a giver, so look for nothing else
        if not self.clickNo():
            return False
        self.logger.webhook(f"{questGiver.title()}: hand-in needs you",
                            "The quest asks to take your stickers or items. Answered No; hand it in yourself. "
                            "That quest is left for this run.",
                            "orange", "screen", ping_category="ping_quests", route_category="quests")
        return True

    def handInDeclined(self, questGiver):
        """Answer a hand-in box. True when it was declined and the visit should end there."""
        if self.giveHandIn(questGiver) or not self.declineHandIn(questGiver):
            return False
        self.declinedThisVisit = True
        # A quest already set aside asks again on every talk: the other one carries on past the No
        self.prepareQuestCards()
        return not any((questGiver, card) in self.declinedQuests for card in (False, True))

    def getNewQuest(self, questGiver, submitQuest):
        try:
            return self._visitQuestGiver(questGiver, submitQuest)
        finally:
            self.talkingToQuestGiver = False

    def _visitQuestGiver(self, questGiver, submitQuest):
        self.declinedThisVisit = False
        cards = getattr(self, "questCards", {}).get(questGiver)
        submittedNormal = submitQuest and (not cards or cards[0] == [])

        def resetAfterTalking():
            # The reset converts, which can use items: their Yes boxes aren't the giver's
            self.talkingToQuestGiver = False
            self.reset()

        # False: never reached the giver. None: reached, but no quest came out of it.
        if not self.goToQuestGiver(questGiver, "Submit Quest" if submitQuest else "Get New Quest"):
            return False
        talkedAt = time.time()
        if is_stopped():
            return False
        if self.handInDeclined(questGiver):
            resetAfterTalking()
            return HAND_IN_DECLINED
        answered = self.clickdialog()
        # When submitting, the first dialog click hands in the completed quest.
        # If Stop lands before it finishes, the submission may not have
        # completed, so report failure.
        if is_stopped():
            return False
        if answered is False:
            # The talk never got past the present choice, so nothing was handed in
            self.reset(convert=False)
            return False
        #player submitted a quest, then get a new one
        sleep(1)
        if is_stopped(): return
        if self.handInDeclined(questGiver):
            resetAfterTalking()
            return HAND_IN_DECLINED
        self.keyboard.press("e")
        sleep(0.2)
        if is_stopped(): return
        self.keyboard.press("e")
        self.clickdialog()
        if is_stopped(): return
        sleep(1)  # the box can finish appearing after the last click
        if self.handInDeclined(questGiver):
            resetAfterTalking()
            return HAND_IN_DECLINED
        seen_key = f"{questGiver.replace(' ', '_')}_quest_seen"
        # Read before the log is, which remembers whatever quest it finds
        seenBefore = self.getTiming(seen_key) if questGiver in ["brown bear", "black bear"] else None
        if self.readsBeesmasQuest(questGiver):
            if not self.talkUntilBothQuestsSettled(questGiver):
                resetAfterTalking()
                return HAND_IN_DECLINED
            if is_stopped(): return
        resetAfterTalking()
        self.forgetQuestCards(questGiver)
        if hasattr(self, "beesmasOnlyGivers"):
            self.beesmasOnlyGivers.discard(questGiver)
        questObjective = self.findQuest(questGiver)
        if is_stopped(): return
        if self.readsBeesmasQuest(questGiver) and questGiver in self.questCards:
            self.noteBeesmasHandIn(questGiver)
            questObjective = self.pendingQuestRows(questGiver)
            # Both quests asked for items: the second No leaves nothing to come back for
            if self.declinedThisVisit and questObjective == []:
                return HAND_IN_DECLINED

        def normalQuestMissing():
            cards = getattr(self, "questCards", {}).get(questGiver)
            return (cards[0] if cards else questObjective) is None
        # Timed bear quests: when the bear has no quest to give after talking to it
        # (whether we just submitted one or were only asking for a new one), start the
        # 1-hour timer. Otherwise the bear is visited and scanned again every cycle.
        if questGiver in ["brown bear", "black bear"]:
            # One missed title read must not skip the bear for an hour, so read again
            # before treating the quest as absent.
            if normalQuestMissing():
                self.forgetQuestCards(questGiver)  # search for both cards, not just the ones found
                questObjective = self.findQuest(questGiver)
                if is_stopped(): return
            state_key = f"{questGiver.replace(' ', '_')}_quest_state"
            timing_key = f"{questGiver.replace(' ', '_')}_quest_cd"
            cards = getattr(self, "questCards", {}).get(questGiver)
            try:
                # The hour runs from when the quest was taken, so its time is saved then
                if normalQuestMissing():
                    taken = self.getTiming(timing_key)
                    # With no recent quest to count from, wait an hour from this visit
                    if not isinstance(taken, (int, float)) or talkedAt - taken >= 60 * 60:
                        self.saveTiming(timing_key)
                    # A Beesmas quest is still worked on, so only asking for a new normal one waits
                    holdsBeesmas = bool(cards) and cards[1] is not None
                    settingsManager.saveSettingFile(state_key, 0 if holdsBeesmas else 1,
                                                    settingsManager.getUserDataPath("timings.txt"))
                    if submittedNormal:  # handed in, so the next quest is new even with the same title
                        settingsManager.saveSettingFile(seen_key, "", settingsManager.getUserDataPath("timings.txt"))
                else:
                    # Without a hand-in, the quest already in the log was not taken on this visit
                    if (cards[0] if cards else questObjective) and (submittedNormal or self.getTiming(seen_key) != seenBefore):
                        self.saveTiming(timing_key)
                    settingsManager.saveSettingFile(state_key, 0, settingsManager.getUserDataPath("timings.txt"))
            except Exception:
                pass
        return questObjective
