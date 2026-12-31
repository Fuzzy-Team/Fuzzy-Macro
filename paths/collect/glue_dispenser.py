self.keyboard.slowPress("e")
sleep(0.52)
self.keyboard.keyDown("w")
self.keyboard.slowPress("space")
self.keyboard.slowPress("space")
sleep(5.35)
self.keyboard.keyUp("w")
time.sleep(2.2)
self.keyboard.walk("w", 1.7)


self.keyboard.walk("w",1.037)
if True:
    # Allow using the gumdrop quickslot instead of searching the inventory
    from modules.misc.settings_defaults import hotbar_slot_for
    use_slot = False
    try:
        use_slot = bool(self.setdat.get("glue_dispenser_use_gumdrop_slot", False))
    except Exception:
        use_slot = False

    slot = self.setdat.get("goo_slot", 2) if use_slot else hotbar_slot_for(self.setdat, "gumdrops")
    if slot:
        # perform approach movements then press the gumdrop slot
        self.keyboard.walk("a",1.4)
        self.keyboard.walk("w",0.15)
        self.keyboard.walk("a",0.3)
        time.sleep(0.3)
        self.keyboard.walk("w",0.1)
        self.pressHotbarSlot(slot)
        self.canDetectNight = False #dont let night be detected inside gummy bear's lair
        time.sleep(2)
        self.keyboard.walk("w",2.5)
        time.sleep(0.5)
        self.canDetectNight = True
    else:
        itemCoords = self.findItemInInventory("gumdrops")
        if itemCoords is not None:
            self.keyboard.walk("a",1.4)
            self.keyboard.walk("w",0.15)
            self.keyboard.walk("a",0.3)
            time.sleep(0.3)
            self.keyboard.walk("w",0.1)
            self.useItemInInventory("gumdrops", itemCoords[0], itemCoords[1])
            self.canDetectNight = False #dont let night be detected inside gummy bear's lair
            time.sleep(2)
            self.keyboard.walk("w",2.5)
            time.sleep(0.5)
            self.canDetectNight = True

