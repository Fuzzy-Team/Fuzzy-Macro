# Starts at the foot of the hive ramp. Walk to the ledge beside Clover, then left to the Wealth Clock and turn to face it.
self.runPath("ramp_to_midway/clover ledge")
self.keyboard.tileWalk("a", 53)
self.keyboard.tileWalk("w", 13)
self.keyboard.tileWalk("a", 2)
self.keyboard.tileWalk("s", 10.5)
self.keyboard.tileWalk("a", 10)
for _ in range(2):
    self.keyboard.press(",")
