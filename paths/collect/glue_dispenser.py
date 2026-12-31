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
    # Step off the snow ledge onto Gummy Bee's east wing and center on top without drifting off the north edge
    self.keyboard.walk("a", 1.5)
    time.sleep(0.3)
    if slot:
        self.pressHotbarSlot(slot)
    else:
        self.useItemInInventory("gumdrops", itemCoords[0], itemCoords[1])
    self.canDetectNight = False #dont let night be detected inside gummy bear's lair
    try:
        # 2 seconds may be too short on Windows, and walking before the teleport steps off Gummy Bee
        time.sleep(3.5)
        self.keyboard.walk("w", 2.5)
        time.sleep(0.5)
    finally:
        self.canDetectNight = True

