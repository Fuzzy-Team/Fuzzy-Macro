# Starts at the foot of the hive ramp. Go through the 5 Bee Gate, left and back to the fence, then left up to the wall behind the 15 Bee Gate and turn the corner onto its ramp.
self.runPath("ramp_to_midway/5 bee gate")
self.keyboard.tileWalk("a", 11)
self.keyboard.tileWalk("s", 18)
self.keyboard.tileWalk("a", 57)
self.keyboard.multiTileWalk(["w", "d"], 5.5)
