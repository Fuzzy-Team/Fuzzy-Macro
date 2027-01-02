# Starts at the foot of the hive ramp. Climb to the edge of Clover, where walking left leads to the wall beside Brown Bear.
# Walk back and left, then left to the wall of the terrace under Clover, then forward to the brick wall beside it.
self.keyboard.multiTileWalk(["s", "a"], 38.5)
self.keyboard.tileWalk("a", 43)
self.keyboard.tileWalk("w", 8)
# From that corner, step back to the middle of the first ladder and climb it. Climbing is slower than walking.
self.keyboard.tileWalk("d", 2.5)
self.keyboard.tileWalk("s", 9.5)
self.keyboard.tileWalk("a", 13)
# Back to the wall at the far end, then forward to the middle of the second ladder and climb it.
self.keyboard.tileWalk("s", 16)
self.keyboard.tileWalk("w", 4)
self.keyboard.tileWalk("a", 15)
