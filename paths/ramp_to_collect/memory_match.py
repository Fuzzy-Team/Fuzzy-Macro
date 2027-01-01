# Starts at the foot of the hive ramp. Go through the 5 Bee Gate, turn right, line up against the block beside Bamboo and take the ramp behind it up to the shops, then forward and left to the Memory Match.
self.runPath("ramp_to_midway/5 bee gate")
for _ in range(2):
    self.keyboard.press(".")
self.keyboard.tileWalk("w", 13)
self.keyboard.tileWalk("a", 6.5)
self.keyboard.tileWalk("w", 14)
self.keyboard.tileWalk("d", 14)
self.keyboard.tileWalk("a", 7.5)
self.keyboard.tileWalk("w", 32)
self.keyboard.tileWalk("s", 0.7)
self.keyboard.tileWalk("d", 18.5)
self.keyboard.tileWalk("w", 6)
for _ in range(2):
    self.keyboard.press(",")
self.keyboard.tileWalk("w", 37.5)
self.keyboard.tileWalk("a", 30)
self.keyboard.tileWalk("d", 2)
