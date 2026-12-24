# Through the portal in the Blue HQ, which comes out beside the cannon. Starts facing the hives.
hiveSlot = int(self.setdat.get("hive_number", 3) or 3)

for _ in range(2):
    self.keyboard.press(",")
    time.sleep(0.1)
# Along the field's hedge, through the door, to the far wall and into the corner behind the portal
self.keyboard.tileWalk("d", 22)
self.keyboard.tileWalk("a", 8)
self.keyboard.tileWalk("w", 66)
self.keyboard.tileWalk("d", 10)
self.keyboard.tileWalk("s", 4)
result = False
for _ in range(6):
    if self.isBesideE(["portal"]):
        result = True
        self.keyboard.press("e")
        time.sleep(1.6)
        break
    self.keyboard.tileWalk("a", 1)

if not result:
    # The door is shut without 4 types of blue bees, and the walk below only works from the portal's exit
    if not is_stopped():
        self.logger.webhook("", "Can't find the Blue HQ portal, resetting", "orange", "screen")
        self.reset(forced_convert_balloon=True)
else:
    # From the cannon's platform down to the hives
    for _ in range(2):
        self.keyboard.press(".")
        time.sleep(0.1)
    self.keyboard.tileWalk("d", 5)
    self.keyboard.tileWalk("a", 2)
    self.keyboard.multiTileWalk(["s", "a"], 5)
    self.keyboard.tileWalk("a", 26)  # ends at the side of hive 1
    self.keyboard.tileWalk("s", 8)
    self.keyboard.tileWalk("a", 3)
    self.keyboard.tileWalk("w", 8)  # against the front of hive 1
    self.keyboard.tileWalk("s", 4)
    # Stop before the hive: the search for it only goes left
    if hiveSlot > 1:
        self.keyboard.tileWalk("a", 9.2 * hiveSlot - 12)
