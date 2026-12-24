"""What the macro does with Linked Macros: handing finds off and running the ones handed to it."""
from datetime import datetime, timezone

import modules.controls.mouse as mouse
from modules.controls.sleep import is_stopped, pause_aware_time as time, sleep

SCOUT_SECONDS = 6  # how long a hopper looks for Mondo's health bar before looting as usual
RETRY_SECONDS = 30  # between tries at getting a hive back
# these run long and never stop for a linked job, so a find would expire waiting
LONG_FIGHTS = ("attacking", "coconut_crab")
UNINTERRUPTIBLE = LONG_FIGHTS + ("converting",)
KIND_NAMES = {"vicious": "Vicious Bee", "mondo": "Mondo Chick"}


class LinkMixin:
    link = None  # a macroLink.Link while Linked Macros is on
    linkJob = None  # the handed-off find being run
    viciousFighting = False
    linkAway = False  # still in another macro's server
    linkHiveless = False  # the last linked join ended without a claimed hive
    currentServerId = None  # the public server the last join loaded into, if it was asked for by id

    def startLink(self):
        try:
            from modules.submacros import macroLink
            config = macroLink.load_config()
            if not config["enabled"]:
                return
            problem = macroLink.config_problem(config)
            if problem:
                self.logger.webhook("Linked Macros", f"Not started. {problem}.", "orange", route_category="system")
                return
            run = self.run
            self.link = macroLink.Link(config, lambda: run is None or run.value not in (0, 3), self.linkDescribe,
                                       self.linkStuck)
            self.link.start()
        except Exception as error:  # a broken link must never stop the macro
            self.link = None
            print(f"Could not start Linked Macros: {type(error).__name__}: {error}")

    def linkDescribe(self):
        """(what this macro is doing, whether it can take a job now). Read from the link's thread."""
        if self.run is not None and self.run.value == 6:
            return "paused", False
        doing = str(self.status.value or "")
        # a fight can outlast a find, so don't take one in the middle of it
        busy = (self.linkJob or self.viciousFighting or doing == "mondo_buff" or doing in UNINTERRUPTIBLE
                or self.mondoHopped or self.questVicHopped
                or getattr(self, "location", "") == "hive hub"  # there is no hive there to reset to
                or self.setdat.get("macro_mode") == "night" or doing.startswith("alt_waiting"))
        return doing, not busy

    def linkStuck(self, job):
        """Whether to give back a job that's waiting to start. Read from the link's thread."""
        doing = self.status.value
        # converting is often short, so only give the job up if another macro can take it now
        # the host never offers a find back to the macro that sent it, so that one doesn't count
        return doing in LONG_FIGHTS or (doing == "converting"
                                        and self.link.peer.has_fighter(job["kind"], job["sender"]))

    def linkJobWaiting(self):
        return bool(self.link and self.link.peer.job_waiting())

    def linkHandOff(self, kind, field=""):
        """Offer this server's find to another macro. True when someone else has it."""
        if not (self.link and self.link.config["hand_off"] and self.currentServerId and not self.linkJob):
            return False
        # only hops hand off: a Stinger Hunt is in your own server, and a quest hop needs the kill itself
        if kind == "vicious" and (self.setdat.get("macro_mode") != "vic" or self.questVicHopped):
            return False
        if kind == "mondo" and not (self.mondoHopped and self.isMondoHopOn()):
            return False
        answer, name = self.link.peer.offer(kind, self.currentServerId, field)
        if answer == "none":
            return False
        who = name if answer == "assigned" else "another macro"
        self.logger.webhook("Linked Macros", f"{KIND_NAMES[kind]} handed to {who}, moving on", "light blue")
        return True

    def linkScoutMondo(self):
        """While Mondo hopping, look for Mondo and give this server away if a macro is free for it."""
        if not (self.link and self.link.config["hand_off"] and self.currentServerId and self.mondoHopped
                and not self.linkJob and self.link.peer.has_fighter("mondo")):
            return False
        until = time.time() + SCOUT_SECONDS
        seen = 0
        while time.time() < until and not is_stopped():
            if self.checkPauseAndWait():
                return False
            seen = seen + 1 if self.mondoHealthBar(self.mondoFrame(), True) else 0
            if seen >= 2:  # one matching pixel run can be scenery
                return self.linkHandOff("mondo")
            sleep(0.3)
        return False

    def runLinkJobs(self):
        """Run what was handed to this macro, then go back to its own server. True if it did anything.

        Only returns once there is a claimed hive again, unless the macro stops or Vic Hop takes over.
        """
        if not self.link or self.linkJob:
            return False
        ran = False
        while not is_stopped():
            if not (self.linkAway or self.link.peer.job_waiting()):
                break
            if not ran:
                self.closeQuestMenu()  # can raise on Skip or Reset, so before a job is taken
                ran = True
            job = self.link.peer.next_job()
            if job is None and not self.linkAway:
                break
            if job is not None:
                self.linkAway = True
                self.runLinkJob(job)
                continue
            private = self._getRejoinServerLinks(True)
            # Vic Hop claims a hive on its next hop. Otherwise stay put if the hive is claimed and
            # there is no private server to go back to.
            if self.setdat.get("macro_mode") == "vic" or not (private or self.linkHiveless):
                self.linkAway = self.linkHiveless = False
            # without a private server this joins a public one
            elif self.rejoin(rejoinMsg="Linked Macros: back to your server" if private
                             else "Linked Macros: joining a server to claim a hive", allowPublicFallback=False):
                self.linkAway = self.linkHiveless = False
            else:
                sleep(RETRY_SECONDS)
                self.checkPauseAndWait()
        return ran

    def runLinkJob(self, job):
        name = KIND_NAMES[job["kind"]]
        outcome = "failed"
        self.linkJob = job
        try:
            now = datetime.now(timezone.utc)
            if job["kind"] == "mondo" and now.minute + now.second / 60 >= 14.75:
                outcome = "stale"
                return
            self.logger.webhook("Linked Macros", f"{job['sender']} found a {name}, joining", "yellow")
            self.linkHiveless = True  # leaving this server, and the hive with it
            joined = self.rejoin(rejoinMsg=f"Linked Macros: {name}", usePrivateServer=False,
                                 nightOnly=job["kind"] == "vicious", serverId=job["server"])
            if not joined:
                # loaded but not joined means it's day there now, unless the hive claim missed
                if self.lastJoinLoaded and not self.hiveClaimMisses:
                    outcome = "gone"
                return
            self.linkHiveless = False
            outcome = self.linkFightVicious(job["field"]) if job["kind"] == "vicious" else self.linkLootMondo()
        finally:
            self.linkJob = None
            self.night = False
            self._viciousAttackTarget = None
            self.link.peer.finish(job, outcome)
            if not is_stopped():
                self.logger.webhook("Linked Macros", {
                    "done": f"{name} finished", "gone": f"The {name} was gone",
                    "stale": f"The {name} find was too old", "failed": f"Couldn't get to the {name}",
                }[outcome], "light green" if outcome == "done" else "orange", "screen")

    def linkFightVicious(self, field):
        self.viciousField = field
        self._viciousOpenedChat = None
        try:
            result = self.viciousTravelAndFight(field)
        finally:
            point, self._viciousOpenedChat = self._viciousOpenedChat, None
            if not is_stopped():
                if point is not None:
                    mouse.moveTo(*point)
                    mouse.click()
                self.ensure_shift_lock_off(reason="Linked Vicious Bee cleanup")
        if result is None:
            return "failed"
        return "done" if result else "gone"

    def linkLootMondo(self):
        self.mondoSeen = self.mondoDefeated = False
        result = self.collectMondoBuff()
        if self.setdat.get("mondo_buff_damage"):
            done = self.mondoSeen
        elif self.setdat.get("mondo_buff_loot"):
            done = self.mondoDefeated  # seeing it isn't enough to loot it
        else:
            done = True  # idling never looks for Mondo
        return "done" if result and done else "gone"
