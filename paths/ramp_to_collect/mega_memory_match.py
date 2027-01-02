# Starts at the foot of the hive ramp. Go through the 15 Bee Gate, then left into the Badge Bearers Guild and turn to face the machine.
self.runPath("ramp_to_midway/15 bee gate")
self.keyboard.tileWalk("w", 35.5)
self.keyboard.tileWalk("a", 34)
self.keyboard.tileWalk("s", 15.5)
self.keyboard.tileWalk("w", 2.5)
self.keyboard.tileWalk("a", 13.5)
for _ in range(2):
    self.keyboard.press(",")
