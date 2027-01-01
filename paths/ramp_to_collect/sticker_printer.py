# Starts at the foot of the hive ramp. Walk to Mountain Top, then back and left to the Sticker Printer and turn to face it.
self.runPath("ramp_to_field/mountain top")
self.keyboard.tileWalk("s", 5)
self.keyboard.tileWalk("a", 32)
self.keyboard.tileWalk("s", 7)
self.keyboard.tileWalk("w", 1)
for _ in range(4):
    self.keyboard.press(",")
