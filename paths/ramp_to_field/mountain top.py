# Starts at the foot of the hive ramp. Go through the 15 Bee Gate, then right and back up the mountain to the center.
self.runPath("ramp_to_midway/15 bee gate")
self.keyboard.tileWalk("w", 85)
self.keyboard.tileWalk("d", 45)
self.keyboard.tileWalk("s", 50)
self.keyboard.tileWalk("d", 60)
self.keyboard.multiTileWalk(["w", "a"], 15.75)
self.keyboard.tileWalk("w", 13.5)
for _ in range(4):
    self.keyboard.press(".")
