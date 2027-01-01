# Starts at the foot of the hive ramp. Walk to Clover, left to the wall and forward up the slope, then around the corner to the Wealth Clock and turn to face it.
self.runPath("ramp_to_midway/clover ledge")
self.keyboard.tileWalk("a", 53)
self.keyboard.tileWalk("w", 14)
self.keyboard.tileWalk("a", 1.75)
self.keyboard.tileWalk("s", 11.5)
self.keyboard.tileWalk("a", 10.25)
for _ in range(2):
    self.keyboard.press(",")
