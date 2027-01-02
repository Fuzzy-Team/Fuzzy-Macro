# Starts at the foot of the hive ramp. Go through the 15 Bee Gate, turn back to the hives, then left to the center.
self.runPath("ramp_to_midway/15 bee gate")
self.keyboard.tileWalk("w", 35.5)
for _ in range(4):
    self.keyboard.press(".")
self.keyboard.tileWalk("a", 13.5)
