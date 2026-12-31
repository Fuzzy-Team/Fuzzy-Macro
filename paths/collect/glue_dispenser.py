self.keyboard.slowPress("e")
sleep(0.52)
self.keyboard.keyDown("w")
self.keyboard.slowPress("space")
self.keyboard.slowPress("space")
sleep(5.35)
self.keyboard.keyUp("w")
time.sleep(2.2)
# Center the north walk on Gummy Bee's east wing instead of its back edge so Windows 11 doesn't drop behind it
self.keyboard.walk("w", 2.45)

# Allow using the gumdrop quickslot instead of searching the inventory
from modules.misc.settings_defaults import hotbar_slot_for
use_slot = False
try:
    use_slot = bool(self.setdat.get("glue_dispenser_use_gumdrop_slot", False))
except Exception:
    use_slot = False

slot = self.setdat.get("goo_slot", 2) if use_slot else hotbar_slot_for(self.setdat, "gumdrops")
itemCoords = None if slot else self.findItemInInventory("gumdrops")
if slot or itemCoords is not None:
    # Step off the snow ledge onto Gummy Bee, stopping when the game says it wants Gumdrops
    self.keyboard.walk("a", 1.5, until=self.gummyBeeWantsGumdrops)
    onGummyBee = self.touchingGummyBee()
    # Missed it. North from the 2500 pad runs into Gummy Bee. From anywhere else, line up against the green
    # building behind Gummy Bee and come back south into it.
    for key, duration in (("w", 0.5), ("a", 0.5), ("s", 1.5)):
        if onGummyBee:
            break
        self.keyboard.walk(key, duration, until=self.gummyBeeWantsGumdrops)
        onGummyBee = self.touchingGummyBee()

    if onGummyBee:
        time.sleep(0.3)
        if slot:
            self.pressHotbarSlot(slot)
        else:
            self.useItemInInventory("gumdrops", itemCoords[0], itemCoords[1])
        self.canDetectNight = False #dont let night be detected inside gummy bear's lair
        try:
            time.sleep(2)
            self.keyboard.walk("w", 2.5)
            time.sleep(0.5)
        finally:
            self.canDetectNight = True
    elif not is_stopped():
        if itemCoords is not None:
            self.toggleInventory("close")
        self.logger.webhook("", "Missed Gummy Bee, keeping the Gumdrops", "orange", "screen")
