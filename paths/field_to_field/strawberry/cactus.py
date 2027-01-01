# Starts at the center of Strawberry facing north and ends in Cactus.
# South against the side of the ramp, which lines up the start, and a jump onto it. West up the ramp to the wall,
# then north.
self.keyboard.tileWalk("s", 15)
self.keyboard.press("space")
self.keyboard.tileWalk("s", 3)
self.keyboard.tileWalk("a", 18)
self.keyboard.tileWalk("w", 32)
self.keyboard.multiTileWalk(["w", "d"], 10)
self.keyboard.tileWalk("d", 5)
